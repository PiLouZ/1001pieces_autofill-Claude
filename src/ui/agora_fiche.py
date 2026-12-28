"""
« Fiche PrestaShop et Cogilog » : la fiche de la pièce recherchée, créée sur le
site en un clic (désactivée, cover par défaut) et/ou ajoutée aux fichiers
d'import du jour (Cogilog, PrestaShop).

Tout vient des générateurs existants, sur la recherche en cours, comme les
boutons Titre, Fiche complète, Méta Title et Méta Desc (gabarits au choix) ;
code produit et prix viennent de l'import Agora de la pièce (src/ui/agora_import.py).
Le site (webservice, src/utils/prestashop/) donne les catégories, les fabricants
et les caractéristiques, et dit si une référence de la famille y est déjà.
Tout reste modifiable. Non bloquant : show() + callbacks, threads pour le réseau,
jamais exec_() (conventions du projet).
"""

import html
import os
from typing import Callable, List, Optional

from PyQt5.QtCore import QSettings, QThread, QTimer, QUrl, Qt, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QShortcut, QSplitter,
    QVBoxLayout, QWidget,
)
import qtawesome as qta

from src.core.logger import app_logger
from src.utils.agora.conversion import code_emg_propose, prix_emg
from src.utils.agora.fiche import (FABRICANTS_SITE, CategoriesSite, FicheSite,
                                   ajouter_aux_fichiers_du_jour, erreur_ean, fabricant_site)
from src.utils.agora.stockage import BaseAgora
from src.utils.calcul import est_un_calcul, evaluer
from src.utils.ouverture_modale import ouvrir_modal
from src.utils.text_utils import cle_tri_naturel
from .apercu_modifiable import ApercuModifiable
from .champ_modele_html import ZoneDescriptionHtml
from .bouton_gabarit import BoutonGabarit
from .caracteristiques_fiche import ChampValeurs, PanneauCaracteristiques
from .combo_recherche import ComboFiltreColonne
from .fiche_site_widgets import LONGUEURS_META, JaugeLongueur, TexteMeta
from .champ_second_libelle import LigneSecondLibelle
from .style_manager import StyleManager
from src.utils.pluriel import accorder
from .user_interaction_service import (ETIQUETTE_EVERYPARTS, ETIQUETTE_MIS_A_JOUR,
                                       ligne_etiquetee)


def _prix(texte: str) -> Optional[float]:
    """Prix TTC saisi, nombre ou calcul (« 10*1,2 », « 10/1,2 »), au centime."""
    valeur = evaluer(texte)
    return (round(valeur, 2) or None) if valeur is not None and valeur > 0 else None


def _poids(texte: str) -> Optional[float]:
    """Poids saisi en kg, nombre ou calcul, au gramme ; None si vide ou nul."""
    valeur = evaluer(texte)
    return (round(valeur, 3) or None) if valeur is not None and valeur > 0 else None


def _kilos(valeur: Optional[float]) -> str:
    """Poids en kg pour le champ de saisie (« 0,35 »), '' sans poids."""
    return f"{valeur:g}".replace('.', ',') if valeur else ''


def _euros(valeur: float) -> str:
    return f"{valeur:.2f}".replace('.', ',')


def _depuis_le_cache(base: BaseAgora, reference: str) -> dict:
    """Pièce importée avant que l'import ne retienne code et prix : on les
    recalcule d'après la réponse d'Agora gardée en cache (aucun appel)."""
    trouve = base.info_en_cache(reference)
    if not trouve:
        return {}
    constructeur, info = trouve
    p = prix_emg(info, constructeur)
    return {'constructeur': constructeur, 'code': code_emg_propose(reference, constructeur) or '',
            'prix_ttc': p.vente, 'regle_prix': p.regle}


class TacheFond(QThread):
    """Une fonction hors du thread principal (appels au site)."""
    termine = pyqtSignal(object, str)          # résultat, erreur

    def __init__(self, fonction: Callable, parent=None):
        super().__init__(parent)
        self.fonction = fonction

    def run(self):
        try:
            resultat, erreur = self.fonction(), ''
        except Exception as e:
            app_logger.warning(f"[Site] {type(e).__name__} : {e}")
            resultat, erreur = None, str(e) or type(e).__name__
        self.termine.emit(resultat, erreur)


# Tâches en cours, gardées ici et sans parent : fermer la fenêtre pendant un appel ne
# détruit pas le thread (« QThread: Destroyed while thread is still running » arrête
# l'application) ; la suite n'est pas appelée si la fenêtre n'existe plus.
_TACHES = set()


def lancer_tache(fonction: Callable, suite: Callable, fenetre=None) -> TacheFond:
    from PyQt5 import sip
    tache = TacheFond(fonction)

    def _suite(resultat, erreur):
        if fenetre is not None and sip.isdeleted(fenetre):
            return
        try:
            suite(resultat, erreur)
        except Exception:                      # jamais d'exception hors d'un slot (arrêt de l'appli)
            app_logger.error("[Site] suite d'une tâche en échec", exc_info=True)

    tache.termine.connect(_suite)
    tache.finished.connect(lambda: _TACHES.discard(tache))
    _TACHES.add(tache)
    tache.start()
    return tache


def _famille(main_window, reference: str) -> List[str]:
    """La référence, ses anciennes références et ses équivalentes (base de l'outil)."""
    refs = [reference]
    db = getattr(main_window, 'db_manager', None)
    for lire in ('get_all_predecessors', 'get_equivalents'):
        try:
            refs += [r for r in (getattr(db, lire)(reference) or []) if r not in refs]
        except Exception as e:
            app_logger.warning(f"[Site] {lire}({reference}) : {e}")
    return refs


def ouvrir_fiche_site(main_window):
    """Prépare la fiche de la recherche en cours ; les refus (pas de recherche,
    libellé manquant…) sont signalés par les services, comme pour les boutons."""
    from PyQt5 import sip
    en_attente = getattr(main_window, '_fiche_en_attente', None)
    if en_attente is not None and not sip.isdeleted(en_attente) and en_attente.attend_le_site:
        return en_attente                       # 2e clic pendant la lecture du site : la même
    relancer = lambda: ouvrir_fiche_site(main_window)
    terme = getattr(getattr(main_window, 'search_input', None), 'text', lambda: '')()
    app_logger.info(f"[Fiche site] ouverture pour « {terme} »")
    ctx_titre = main_window.titre_produit_service.contexte(interactif=True, relancer=relancer)
    if not ctx_titre:
        app_logger.info(f"[Fiche site] titre refusé : {getattr(main_window.seo_service, 'raison_refus', '')}")
        return None
    ctx_fiche = main_window.fiche_produit_service.contexte(interactif=True)
    if not ctx_fiche:
        app_logger.info(f"[Fiche site] fiche refusée : {getattr(main_window.seo_service, 'raison_refus', '')}")
        return None
    donnees = ctx_titre['donnees']
    seo = main_window.seo_service
    reference = donnees['reference']
    base = BaseAgora()
    agora = base.fiche(reference) or _depuis_le_cache(base, reference)
    code = agora.get('code') or code_emg_propose(reference, -1) or ''
    fiche = FicheSite(
        code=code,
        nom=main_window.titre_produit_service.rendre(ctx_titre, None)['html'],
        libelle=donnees.get('description') or '',
        reference=reference,
        prix_ttc=agora.get('prix_ttc'),
        categorie=CategoriesSite().proposer(donnees.get('description') or '',
                                            donnees.get('type_appareil') or ''),
        fabricant=fabricant_site(code, agora.get('constructeur')),
        description=main_window.fiche_produit_service.rendre(ctx_fiche, None)['html'],
        meta_title=seo.calculer_meta_title(donnees)['title'],
        meta_description=seo.calculer_meta_description(donnees)['description'],
    )
    dialogue = FicheSiteDialog(main_window, fiche, agora, ctx_titre, ctx_fiche,
                               type_appareil=donnees.get('type_appareil') or '',
                               famille=_famille(main_window, reference), recherche=terme,
                               marques=donnees.get('fabricants') or [])
    main_window._fiche_en_attente = dialogue
    dialogue.montrer_une_fois_lue()
    app_logger.info(f"[Fiche site] fenêtre préparée pour {reference} (code {code or '—'})")
    return dialogue


class FicheSiteDialog(QDialog):
    def __init__(self, main_window, fiche: FicheSite, agora: dict, ctx_titre=None, ctx_fiche=None,
                 type_appareil: str = '', famille: Optional[List[str]] = None, site=None,
                 recherche: str = '', marques: Optional[List[str]] = None):
        super().__init__(main_window)
        self.main_window, self.fiche, self.agora = main_window, fiche, agora
        self.ctx_titre, self.ctx_fiche = ctx_titre, ctx_fiche
        self.type_appareil = type_appareil
        self.famille = famille or [fiche.reference]
        self.site = site
        self.recherche = recherche          # recherche à l'ouverture : périmètre de l'export CSV
        self.marques = [m for m in (marques or []) if m and m != 'multi-marques']   # des appareils
        self._valeurs = {}                  # valeurs des listes à recherche (catégorie, fabricant, type)
        self.referentiels = None
        self.doublons = []
        self.cible_maj = None               # fiche déjà en ligne à mettre à jour (doublon)
        # Fiches du site liées à la main (« Chercher une fiche… ») : retenues d'une fois sur
        # l'autre (agora.db), retenues après une mise à jour réussie
        self._code_ouverture = fiche.code
        self.ids_lies = set()               # liées lors d'une mise à jour précédente
        self.ids_choisis = set()            # choisies à la main dans cette fenêtre
        self._prix_propose = fiche.prix_ttc  # prix d'Agora (ou saisi) à l'ouverture, pour comparer
        self._poids_ean_repris = {}          # champ → (texte d'avant, texte repris du site)
        # Description : celle du gabarit, et si elle a été retouchée à la main depuis
        self._description_gabarit = fiche.description
        self._description_retouchee = False
        self.id_cree: Optional[int] = None
        self.dossier = ''
        self.setWindowTitle(f"Fiche PrestaShop et Cogilog — {fiche.reference}")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.finished.connect(lambda *_: app_logger.info(f"[Fiche site] fenêtre fermée pour {fiche.reference}"))
        self._construire()
        self._charger_site()

    # --- Affichage une fois le site lu ----------------------------------------------
    # La lecture du site (environ 1 s) remplit code, prix, fabricant, types et
    # caractéristiques : affichée avant, la fenêtre se remplissait et se décalait sous les
    # yeux, et écrasait une saisie commencée. Site lent : elle s'ouvre quand même.
    DELAI_AFFICHAGE_MAX = 2500                  # ms
    lecture_en_cours = False
    attend_le_site = False

    def montrer_une_fois_lue(self):
        """Affiche la fiche complète, dès que le site a répondu (ou après le délai)."""
        if not self.lecture_en_cours:
            self._montrer()
            return
        self.attend_le_site = True
        QApplication.setOverrideCursor(Qt.BusyCursor)
        QTimer.singleShot(self.DELAI_AFFICHAGE_MAX, self._fin_attente)

    def _fin_attente(self):
        if self.attend_le_site:
            self.attend_le_site = False
            QApplication.restoreOverrideCursor()
            self._montrer()

    def _montrer(self):
        self.show()
        self.raise_()
        self.activateWindow()

    # --- Interface ------------------------------------------------------------------
    # Cartes blanches sur fond gris, formulaire à gauche (défilant à la taille minimale),
    # aperçus à droite, séparateur redimensionnable ; taille, position et séparateur
    # mémorisés. Les noms des champs (champ_*, apercu_*, bouton_creer, etat…) ne changent
    # pas : la logique site et métier les lit directement.
    TAILLE_DEFAUT = (1320, 840)
    TAILLE_MINIMALE = (1100, 720)
    CLE_GEOMETRIE = "fiche_site/geometrie"
    CLE_SEPARATEUR = "fiche_site/separateur"
    # Récents des choix de gabarit, propres à la fiche (pas ceux des boutons d'export)
    CLE_RECENTS_TITRE = "fiche_site/recents/gabarit_nom"
    CLE_RECENTS_FICHE = "fiche_site/recents/gabarit_description"

    @staticmethod
    def _reglages() -> QSettings:
        fichier = os.environ.get('AUTOFILL_REGLAGES_INI')    # tests : fichier à part
        if fichier:
            return QSettings(fichier, QSettings.IniFormat)
        return QSettings("1001pieces", "autofill")

    def _restaurer_disposition(self):
        reglages = self._reglages()
        geometrie = reglages.value(self.CLE_GEOMETRIE)
        if not (geometrie and self.restoreGeometry(geometrie)):
            largeur, hauteur = self.TAILLE_DEFAUT
            ecran = QApplication.primaryScreen()
            if ecran is not None:
                dispo = ecran.availableGeometry()
                largeur, hauteur = min(largeur, dispo.width() - 40), min(hauteur, dispo.height() - 40)
            self.resize(max(largeur, self.minimumWidth()), max(hauteur, self.minimumHeight()))
        etat = reglages.value(self.CLE_SEPARATEUR)
        if not (etat and self.separateur.restoreState(etat)):
            self.separateur.setSizes([46, 54])

    def closeEvent(self, event):
        try:
            reglages = self._reglages()
            reglages.setValue(self.CLE_GEOMETRIE, self.saveGeometry())
            reglages.setValue(self.CLE_SEPARATEUR, self.separateur.saveState())
        except Exception as e:                   # jamais bloquant
            app_logger.warning(f"[Fiche site] disposition non mémorisée : {e}")
        super().closeEvent(event)

    @staticmethod
    def _carte(titre: str, icone: str, droite: Optional[QWidget] = None):
        """Carte blanche à en-tête (icône + titre) ; rend (carte, disposition)."""
        carte = QFrame()
        carte.setObjectName("carteSection")
        carte.setStyleSheet(StyleManager.CARTE_SECTION)
        pose = QVBoxLayout(carte)
        pose.setContentsMargins(14, 8, 14, 10)
        pose.setSpacing(6)
        entete = QHBoxLayout()
        entete.setSpacing(8)
        pictogramme = QLabel()
        pictogramme.setPixmap(qta.icon(icone, color=StyleManager.COULEUR_ICONE_SECTION).pixmap(15, 15))
        pictogramme.setStyleSheet(StyleManager.TRANSPARENT)
        libelle = QLabel(titre)
        libelle.setStyleSheet(StyleManager.TITRE_SECTION)
        entete.addWidget(pictogramme)
        entete.addWidget(libelle)
        entete.addStretch(1)
        if droite is not None:
            entete.addWidget(droite)
        pose.addLayout(entete)
        return carte, pose

    def _champ(self, libelle: str, widget, aide: Optional[QWidget] = None) -> QWidget:
        """Libellé au-dessus du champ, aide éventuelle, puis la ligne d'erreur du champ
        (cachée tant qu'il n'y a rien à corriger)."""
        bloc = QWidget()
        pose = QVBoxLayout(bloc)
        pose.setContentsMargins(0, 0, 0, 0)
        pose.setSpacing(2)
        titre = QLabel(libelle)
        titre.setStyleSheet(StyleManager.LIBELLE_CHAMP)
        pose.addWidget(titre)
        pose.addWidget(widget)
        if aide is not None:
            pose.addWidget(aide)
        erreur = QLabel()
        erreur.setStyleSheet(StyleManager.ERREUR_CHAMP)
        erreur.setWordWrap(True)
        erreur.setVisible(False)
        pose.addWidget(erreur)
        self._erreurs_en_ligne[id(widget)] = erreur
        return bloc

    @staticmethod
    def _grille() -> QGridLayout:
        grille = QGridLayout()
        grille.setHorizontalSpacing(14)
        grille.setVerticalSpacing(6)
        grille.setAlignment(Qt.AlignTop)
        return grille

    @staticmethod
    def _note(texte: str = '') -> QLabel:
        note = QLabel(texte)
        note.setStyleSheet(StyleManager.AIDE_CHAMP)
        return note

    def _construire(self):
        f = self.fiche
        self._erreurs_en_ligne = {}
        self.setObjectName("ficheSite")
        self.setStyleSheet(StyleManager.FOND_FICHE_SITE)
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)

        haut = QVBoxLayout()
        haut.setContentsMargins(20, 14, 20, 8)
        haut.setSpacing(8)
        ligne = QHBoxLayout()
        ligne.setSpacing(10)
        titre = QLabel("Fiche PrestaShop et Cogilog")
        titre.setStyleSheet(StyleManager.TITRE_FICHE_SITE)
        reference = QLabel(f.reference)
        reference.setStyleSheet(StyleManager.PASTILLE_REFERENCE)
        reference.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.pastille_env = QLabel()
        self.pastille_env.setToolTip("Site sur lequel la fiche sera créée ou mise à jour")
        self.pastille_env.setVisible(False)
        for w in (titre, reference, self.pastille_env):
            ligne.addWidget(w)
        ligne.addStretch(1)
        if not self.agora:
            info = QLabel("Non importée d'Agora : code et prix à saisir")
            info.setStyleSheet(StyleManager.PASTILLE_AVERTISSEMENT)
            ligne.addWidget(info)
        haut.addLayout(ligne)
        haut.addWidget(self._construire_bandeau())
        racine.addLayout(haut)

        self.separateur = QSplitter(Qt.Horizontal)
        self.separateur.setHandleWidth(10)
        self.separateur.setChildrenCollapsible(False)
        defilement = QScrollArea()
        defilement.setObjectName("defilementFiche")
        defilement.setWidgetResizable(True)
        defilement.setFrameShape(QFrame.NoFrame)
        defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        defilement.setStyleSheet(StyleManager.DEFILEMENT_TRANSPARENT)
        gauche = QWidget()
        gauche.setLayout(self._construire_formulaire())
        defilement.setWidget(gauche)
        # Le formulaire ne se tasse jamais sous sa largeur utile (EAN, listes) : la zone
        # défile verticalement seulement
        defilement.setMinimumWidth(gauche.minimumSizeHint().width() + 12)
        droite = QWidget()
        droite.setLayout(self._construire_apercu())
        self.separateur.addWidget(defilement)
        self.separateur.addWidget(droite)
        self.separateur.setStretchFactor(0, 46)
        self.separateur.setStretchFactor(1, 54)
        corps = QHBoxLayout()
        corps.setContentsMargins(20, 4, 20, 12)
        corps.addWidget(self.separateur)
        racine.addLayout(corps, 1)

        for champ in (self.champ_nom, self.champ_meta_title, self.champ_meta_description):
            champ.setCursorPosition(0)          # le début du texte visible, pas la fin
        for champ in (self.champ_code, self.champ_nom, self.champ_meta_title, self.champ_meta_description,
                      self.champ_prix):
            champ.textChanged.connect(self._maj_apercu)
        for champ in (self.champ_categorie, self.champ_fabricant, self.champ_type_piece,
                      self.champ_type_appareil):
            champ.currentTextChanged.connect(lambda *_: self._maj_apercu())
            champ.currentTextChanged.connect(lambda *_, c=champ: self._demarquer(c))
        for champ in (self.champ_code, self.champ_nom, self.champ_prix, self.champ_poids, self.champ_ean):
            champ.textChanged.connect(lambda *_, c=champ: self._demarquer(c))
        self._maj_ht()
        self._maj_resume()
        self._maj_apercu()

        pied = QFrame()
        pied.setObjectName("piedFiche")
        pied.setStyleSheet(StyleManager.PIED_FICHE_SITE)
        pose_pied = QHBoxLayout(pied)
        pose_pied.setContentsMargins(20, 10, 20, 10)
        pose_pied.setSpacing(10)
        self.icone_etat = QLabel()
        self.icone_etat.setStyleSheet(StyleManager.TRANSPARENT)
        self.etat = QLabel("La fiche est créée désactivée, avec la cover par défaut, en attendant les photos.")
        self.etat.setWordWrap(True)
        self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE + StyleManager.TRANSPARENT)
        self._icone_etat(False)
        pose_pied.addWidget(self.icone_etat, 0, Qt.AlignVCenter)
        pose_pied.addWidget(self.etat, 1)
        pose_pied.addLayout(self._construire_pied())
        racine.addWidget(pied)

        self.setMinimumSize(*self.TAILLE_MINIMALE)
        self._restaurer_disposition()
        self._raccourcis()

    def _construire_bandeau(self) -> QFrame:
        """État du site (connexion, doublon, erreur) : icône + phrase, jamais la couleur seule."""
        self.bandeau = QFrame()
        self.bandeau.setObjectName("bandeauEtat")
        pose = QHBoxLayout(self.bandeau)
        pose.setContentsMargins(10, 6, 10, 6)
        # Icône, 1re ligne du texte et contrôles de droite alignés en haut, puis centrés
        # sur une même ligne par _aligner_bandeau : un QLabel centre son texte dans sa
        # hauteur (celle de la liste de droite) et l'icône, collée en haut, dépassait
        self.icone_etat_site = QLabel()
        self.icone_etat_site.setAlignment(Qt.AlignCenter)
        pose.addWidget(self.icone_etat_site, 0, Qt.AlignTop)
        self.etat_site = QLabel()
        self.etat_site.setWordWrap(True)
        self.etat_site.setTextFormat(Qt.RichText)
        self.etat_site.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.etat_site.setOpenExternalLinks(True)          # liens vers les fiches déjà en ligne
        pose.addWidget(self.etat_site, 1)
        # Contrôles de droite centrés entre eux, leur rangée collée en haut du bandeau
        droite = QHBoxLayout()
        pose.addLayout(droite)
        pose.setAlignment(droite, Qt.AlignTop)
        # Fiches déjà en ligne : celle à mettre à jour, ou une nouvelle (visible s'il y en a)
        self.choix_cible = QComboBox()
        self.choix_cible.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.choix_cible.setToolTip("Fiche du site à mettre à jour, ou création d'une nouvelle fiche")
        self.choix_cible.setVisible(False)
        self.choix_cible.currentIndexChanged.connect(self._cible_choisie)
        droite.addWidget(self.choix_cible, 0, Qt.AlignVCenter)
        # Fiche que l'anti-doublon n'a pas trouvée : la chercher soi-même pour la mettre à jour
        self.bouton_chercher = QPushButton("Chercher une fiche…")
        self.bouton_chercher.setIcon(qta.icon('fa5s.search', color='#495057'))
        self.bouton_chercher.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_chercher.setToolTip("Chercher sur le site, par n°, référence ou nom, "
                                        "une fiche à mettre à jour que l'outil n'a pas trouvée")
        self.bouton_chercher.setAutoDefault(False)
        self.bouton_chercher.setVisible(False)
        self.bouton_chercher.clicked.connect(self._chercher_fiche)
        droite.addWidget(self.bouton_chercher, 0, Qt.AlignVCenter)
        self.bouton_reessayer = QPushButton("Réessayer")
        self.bouton_reessayer.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_reessayer.setAutoDefault(False)
        self.bouton_reessayer.setVisible(False)
        self.bouton_reessayer.clicked.connect(self._reessayer)
        droite.addWidget(self.bouton_reessayer, 0, Qt.AlignVCenter)
        self._afficher_etat_site('attente', "Site : connexion…")
        return self.bandeau

    def _afficher_etat_site(self, niveau: str, texte: str, reessayer: bool = False):
        fond, couleur, icone = StyleManager.BANDEAUX_ETAT[niveau]
        self.bandeau.setStyleSheet(StyleManager.bandeau_etat(niveau))
        self.icone_etat_site.setPixmap(qta.icon(icone, color=couleur).pixmap(16, 16))
        self.etat_site.setStyleSheet(f"color: {couleur}; font-size: 12px; background: transparent;")
        self.etat_site.setText(texte)
        self.etat_site.setToolTip('')
        self.bouton_reessayer.setVisible(reessayer)
        self.bouton_chercher.setVisible(niveau in ('ok', 'doublon'))   # site lu
        self._aligner_bandeau()
        self._maj_pastille_env()

    def _aligner_bandeau(self):
        """Centre l'icône et la 1re ligne du texte sur les contrôles visibles de droite
        (liste des fiches, boutons), tous collés en haut : alignés sur une ligne comme
        sur plusieurs (« 3 fiches » suivies de leur liste)."""
        self.etat_site.ensurePolished()                 # police de la feuille de style appliquée
        ligne = max(16, self.etat_site.fontMetrics().lineSpacing())
        controles = [w for w in (self.choix_cible, self.bouton_chercher, self.bouton_reessayer)
                     if not w.isHidden()]
        hauteur = max((w.sizeHint().height() for w in controles), default=ligne)
        decalage = max(0, (hauteur - ligne) // 2)
        self.icone_etat_site.setContentsMargins(0, decalage, 0, 0)
        self.icone_etat_site.setFixedHeight(decalage + ligne)
        self.etat_site.setContentsMargins(0, decalage, 0, 0)

    def _maj_pastille_env(self):
        """DEV / PRODUCTION en permanence dans l'en-tête dès que le site est configuré."""
        client = getattr(getattr(self, 'site', None), 'client', None)
        env = getattr(client, 'environnement', '') if client is not None else ''
        pastille = getattr(self, 'pastille_env', None)
        if pastille is None:
            return
        pastille.setVisible(bool(env))
        if env:
            pastille.setText(env.upper())
            pastille.setStyleSheet(StyleManager.PASTILLES_ENVIRONNEMENT.get(
                env, StyleManager.PASTILLES_ENVIRONNEMENT['dev']))

    def _reessayer(self):
        self._afficher_etat_site('attente', "Site : connexion…")
        self._charger_site()

    def _construire_formulaire(self) -> QVBoxLayout:
        f = self.fiche
        colonne = QVBoxLayout()
        colonne.setContentsMargins(0, 0, 6, 0)
        colonne.setSpacing(8)
        self.champ_code = QLineEdit(f.code)
        self.champ_code.setPlaceholderText("ex. SCS866459")
        self.champ_code.setToolTip("Référence PrestaShop = code Cogilog (Données → Règles des codes produit)")
        self.champ_nom = QLineEdit(f.nom)
        self._construire_second_libelle()
        config = getattr(self.main_window, 'export_config_service', None)
        self.gabarit_titre = self._choix_gabarit(
            config.get_titre_profile_names() if config else [],
            config.get_default_titre_profile_name() if config else '', self._maj_titre,
            self.CLE_RECENTS_TITRE, "Gabarit du nom")
        self.gabarit_fiche = self._choix_gabarit(
            config.get_fiche_profile_names() if config else [],
            config.get_default_fiche_profile_name() if config else '', self._maj_description,
            self.CLE_RECENTS_FICHE, "Gabarit de la description")
        self._gabarit_fiche_retenu = self.gabarit_fiche.currentText()   # celui de la description
        self._rendus_titre, self._rendus_fiche = {}, {}                 # aperçus en direct
        self.gabarit_titre.apercuDemande.connect(self._apercu_gabarit_titre)
        self.gabarit_fiche.apercuDemande.connect(self._apercu_gabarit_fiche)
        self.champ_categorie = self._choix_libre(CategoriesSite().categories, f.categorie)
        self.champ_categorie.currentTextChanged.connect(lambda *_: self._proposer_type_piece())
        self.champ_fabricant = self._choix_libre(sorted(set(FABRICANTS_SITE.values())), f.fabricant)
        self.champ_type_piece = self._choix_libre([], '')
        self.champ_type_piece.setToolTip("Caractéristique « Type de pièce » du site (proposée d'après la catégorie)")
        self.types_piece = ChampValeurs(self.champ_type_piece, "Type de pièce")
        self.types_piece.modifie.connect(self._type_piece_modifie)
        self.champ_type_appareil = self._choix_libre([], self.type_appareil)
        self.champ_type_appareil.setToolTip("Caractéristique « Type d'appareil » du site (d'après la recherche)")
        self.types_appareil = ChampValeurs(self.champ_type_appareil, "Type d'appareil")
        self.champ_prix = QLineEdit(_euros(f.prix_ttc) if f.prix_ttc else '')
        self.champ_prix.setPlaceholderText("ou un calcul : 10*1,2")
        self.champ_prix.setToolTip("Prix TTC, ou un calcul : 10*1,2 · 10/1,2 · (12+3)*2 — "
                                   "le résultat remplace le calcul avec Entrée ou en quittant le champ")
        self.champ_prix.textChanged.connect(self._maj_ht)
        self.champ_prix.editingFinished.connect(self._calculer_prix)
        self.prix_ht = self._note()
        self.prix_ht.setWordWrap(True)              # la note n'élargit pas « Prix » aux dépens de « Poids »
        self.champ_poids = QLineEdit(_kilos(f.poids))
        self.champ_poids.setPlaceholderText("0,35 ou 350/1000")
        self.champ_poids.setToolTip("Poids en kg (0,35), ou un calcul : 350/1000 — "
                                    "le résultat remplace le calcul avec Entrée ou en quittant le champ")
        self.champ_poids.editingFinished.connect(self._calculer_poids)
        self.champ_ean = QLineEdit(f.ean or '')
        self.champ_ean.setMaxLength(13)
        # 13 chiffres visibles en entier (marge du cadre comprise)
        self.champ_ean.setMinimumWidth(self.champ_ean.fontMetrics().horizontalAdvance('0' * 13) + 24)
        self.champ_ean.setPlaceholderText("facultatif")
        self.champ_ean.setToolTip("Code EAN (8 ou 13 chiffres, ou UPC 12 chiffres), clé de contrôle vérifiée")
        self.note_ean = self._note()                # EAN en ligne invalide, donc pas repris
        self.note_ean.setWordWrap(True)
        self.champ_meta_title = QLineEdit(f.meta_title)
        self.champ_meta_description = TexteMeta(f.meta_description)
        self.compteur_meta_title = JaugeLongueur(LONGUEURS_META['title'])
        self.compteur_meta_description = JaugeLongueur(LONGUEURS_META['description'])

        carte, pose = self._carte("Identité", 'fa5s.id-card')
        g = self._grille()
        g.addWidget(self._champ("Code produit  (PrestaShop = Cogilog)", self.champ_code), 0, 0, Qt.AlignTop)
        g.addWidget(self._champ("Gabarit du nom", self.gabarit_titre), 0, 1, Qt.AlignTop)
        g.addWidget(self._champ("Nom de la fiche", self.champ_nom), 1, 0, 1, 2)
        g.addWidget(self.ligne_second_libelle, 2, 0, 1, 2)
        g.setColumnStretch(0, 3)
        g.setColumnStretch(1, 2)
        pose.addLayout(g)
        colonne.addWidget(carte)

        carte, pose = self._carte("Classement sur le site", 'fa5s.sitemap')
        g = self._grille()
        g.addWidget(self._champ("Catégorie", self.champ_categorie), 0, 0, Qt.AlignTop)
        g.addWidget(self._champ("Fabricant", self.champ_fabricant), 0, 1, Qt.AlignTop)
        g.addWidget(self._champ("Type de pièce", self.types_piece), 1, 0, Qt.AlignTop)
        self.note_type_appareil = self._note()
        self.note_type_appareil.setWordWrap(True)
        self.note_type_appareil.setVisible(False)
        g.addWidget(self._champ("Type d'appareil", self.types_appareil, self.note_type_appareil),
                    1, 1, Qt.AlignTop)
        for champ in (self.types_piece, self.types_appareil):      # l'erreur vise la liste elle-même
            self._erreurs_en_ligne[id(champ.combo)] = self._erreurs_en_ligne[id(champ)]
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        pose.addLayout(g)
        colonne.addWidget(carte)

        # Remplie et affichée une fois le site lu (_site_lu)
        self.panneau_carac = PanneauCaracteristiques(self._choix_libre, self._remplacer_valeurs)
        self.carte_caracteristiques, pose = self._carte("Caractéristiques", 'fa5s.list-ul',
                                                        self.panneau_carac.bouton_replier)
        pose.addWidget(self.panneau_carac)
        self.carte_caracteristiques.setVisible(False)
        colonne.addWidget(self.carte_caracteristiques)

        carte, pose = self._carte("Prix, poids et EAN", 'fa5s.euro-sign')
        g = self._grille()
        g.addWidget(self._champ("Prix TTC (€)", self.champ_prix, self.prix_ht), 0, 0, Qt.AlignTop)
        g.addWidget(self._champ("Poids (kg)", self.champ_poids), 0, 1, Qt.AlignTop)
        g.addWidget(self._champ("Code EAN", self.champ_ean, self.note_ean), 0, 2, Qt.AlignTop)
        for c in range(3):
            g.setColumnStretch(c, 1)
        pose.addLayout(g)
        colonne.addWidget(carte)

        carte, pose = self._carte("Référencement", 'fa5s.search')
        pose.addWidget(self._champ("Méta title", self.champ_meta_title, self.compteur_meta_title))
        pose.addWidget(self._champ("Méta description", self.champ_meta_description,
                                   self.compteur_meta_description))
        colonne.addWidget(carte)
        colonne.addStretch(1)
        return colonne

    def _construire_apercu(self) -> QVBoxLayout:
        """Ce que donnera la fiche : carte produit, extrait Google, description rendue."""
        colonne = QVBoxLayout()
        colonne.setContentsMargins(6, 0, 0, 0)
        colonne.setSpacing(12)

        carte, pose = self._carte("Aperçu sur le site", 'fa5s.store')
        ligne = QHBoxLayout()
        ligne.setSpacing(14)
        cover = QLabel()
        cover.setAlignment(Qt.AlignCenter)
        cover.setFixedSize(104, 104)
        cover.setPixmap(qta.icon('fa5s.image', color="#ced4da").pixmap(34, 34))
        cover.setStyleSheet(StyleManager.COVER_APERCU)
        cover.setToolTip("Cover par défaut, en attendant les photos")
        ligne.addWidget(cover, 0, Qt.AlignTop)
        texte = QVBoxLayout()
        texte.setSpacing(4)
        self.apercu_nom = QLabel()
        self.apercu_nom.setWordWrap(True)
        self.apercu_nom.setTextFormat(Qt.RichText)
        self.apercu_nom.setStyleSheet(StyleManager.APERCU_NOM)
        self.apercu_classement = self._note()
        self.apercu_classement.setTextFormat(Qt.RichText)
        self.apercu_prix = QLabel()
        self.apercu_prix.setTextFormat(Qt.RichText)
        self.apercu_prix.setStyleSheet(StyleManager.TRANSPARENT)
        # Retour à la ligne : un texte long (fabricant à rallonge) passe à la ligne au lieu
        # d'élargir l'aperçu, qui sinon tasserait le formulaire à chaque saisie
        self.apercu_classement.setWordWrap(True)
        self.apercu_prix.setWordWrap(True)
        self.apercu_statut = QLabel("Sera créée désactivée, avec la cover par défaut")
        self.apercu_statut.setStyleSheet(StyleManager.TEXTE_AVERTISSEMENT + StyleManager.TRANSPARENT)
        self.apercu_statut.setWordWrap(True)
        for w in (self.apercu_nom, self.apercu_classement, self.apercu_prix, self.apercu_statut):
            texte.addWidget(w)
        texte.addStretch(1)
        ligne.addLayout(texte, 1)
        self.bandeau_apercu_nom = self._bandeau_apercu()
        pose.addWidget(self.bandeau_apercu_nom)
        pose.addLayout(ligne)
        colonne.addWidget(carte)

        carte, pose = self._carte("Aperçu Google", 'fa5b.google')
        pose.setSpacing(2)
        self.apercu_url = QLabel("www.1001pieces.com")
        self.apercu_url.setStyleSheet(StyleManager.GOOGLE_URL)
        # Texte échappé : affiché en texte riche, sinon « d&#x27; » au lieu de « d' »
        self.apercu_meta_title = QLabel()
        self.apercu_meta_title.setTextFormat(Qt.RichText)
        self.apercu_meta_title.setWordWrap(True)
        self.apercu_meta_title.setStyleSheet(StyleManager.GOOGLE_TITRE)
        self.apercu_meta_description = QLabel()
        self.apercu_meta_description.setTextFormat(Qt.RichText)
        self.apercu_meta_description.setWordWrap(True)
        self.apercu_meta_description.setStyleSheet(StyleManager.GOOGLE_DESCRIPTION)
        for w in (self.apercu_url, self.apercu_meta_title, self.apercu_meta_description):
            pose.addWidget(w)
        colonne.addWidget(carte)

        choix = QWidget()
        pose_choix = QHBoxLayout(choix)
        pose_choix.setContentsMargins(0, 0, 0, 0)
        pose_choix.setSpacing(6)
        libelle = QLabel("Gabarit")
        libelle.setStyleSheet(StyleManager.LIBELLE_CHAMP)
        libelle.setBuddy(self.gabarit_fiche)          # libellé du bouton pour VoiceOver
        pose_choix.addWidget(libelle)
        pose_choix.addWidget(self.gabarit_fiche)
        # Bascule Aperçu (rendu, texte modifiable sur place) / Code HTML : le HTML retouché part
        # tel quel, sans passer par celui de Qt (son toHtml() réécrirait toutes les balises)
        self.bouton_modifier_description = QPushButton()
        self.bouton_modifier_description.setCheckable(True)
        self.bouton_modifier_description.setAutoDefault(False)
        self.bouton_modifier_description.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_modifier_description.toggled.connect(self._basculer_edition_description)
        pose_choix.addWidget(self.bouton_modifier_description)
        carte, pose = self._carte("Description", 'fa5s.align-left', choix)
        self.apercu_description = ApercuModifiable()
        self.apercu_description.sourceModifiee.connect(self._prendre_retouche)
        self.apercu_description.setFrameShape(QFrame.NoFrame)
        self.apercu_description.setStyleSheet(StyleManager.DESCRIPTION_SANS_CADRE)
        self.editeur_description = ZoneDescriptionHtml()      # coloré et indenté, comme les gabarits
        self.editeur_description.setVisible(False)
        self.editeur_description.textChanged.connect(self._description_saisie)
        self.resume_description = self._note()
        self.resume_description.setTextFormat(Qt.RichText)
        self.resume_description.linkActivated.connect(lambda *_: self._revenir_au_gabarit())
        self.bandeau_apercu_description = self._bandeau_apercu()
        pose.addWidget(self.bandeau_apercu_description)
        pose.addWidget(self.apercu_description, 1)
        pose.addWidget(self.editeur_description, 1)
        pose.addWidget(self.resume_description)
        self._maj_bouton_modifier()
        colonne.addWidget(carte, 1)
        return colonne

    def _construire_pied(self) -> QHBoxLayout:
        """Boutons du pied. Aucun bouton par défaut : Entrée dans un champ (calcul du prix)
        ne doit jamais déclencher Fermer ni Créer (raccourci ⌘ Entrée pour Créer)."""
        pied = QHBoxLayout()
        pied.setSpacing(10)
        fermer = QPushButton("Fermer")
        fermer.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        fermer.setToolTip("Échap")
        fermer.clicked.connect(self.close)
        self.bouton_dossier = QPushButton("Ouvrir le dossier")
        self.bouton_dossier.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_dossier.setVisible(False)
        self.bouton_dossier.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.dossier)))
        fichiers = QPushButton(qta.icon('fa5s.file-csv', color="#343a40"), " Ajouter aux fichiers d'import du jour")
        fichiers.setToolTip("Ajoute la fiche aux fichiers d'import Cogilog et PrestaShop du jour (⌘ I)")
        fichiers.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        fichiers.clicked.connect(self.ajouter)
        self.bouton_creer = QPushButton(qta.icon('fa5s.cloud-upload-alt', color="white"), " Créer sur PrestaShop")
        self.bouton_creer.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton_creer.setToolTip("⌘ Entrée")
        self.bouton_creer.setEnabled(False)
        self.bouton_creer.clicked.connect(self._action_site)
        for b in (fermer, self.bouton_dossier, fichiers, self.bouton_creer):
            b.setAutoDefault(False)
            b.setDefault(False)
            pied.addWidget(b, 0, Qt.AlignVCenter)
        return pied

    def _raccourcis(self):
        """⌘ Entrée : Créer / Mettre à jour (si le bouton est actif) ; ⌘ I : fichiers
        d'import du jour. Échap ferme déjà (QDialog)."""
        def creer():
            if self.bouton_creer.isEnabled():
                self.bouton_creer.click()
        for touche in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(touche), self, activated=creer, context=Qt.WindowShortcut)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self.ajouter, context=Qt.WindowShortcut)

    def _icone_etat(self, erreur: bool):
        self.icone_etat.setPixmap(qta.icon('fa5s.exclamation-circle' if erreur else 'fa5s.info-circle',
                                           color="#c0392b" if erreur else "#6c757d").pixmap(14, 14))

    def _maj_apercu(self):
        """Aperçus recalculés à chaque frappe : carte produit, extrait Google, jauges."""
        nom = self.champ_nom.text().strip()
        self.apercu_nom.setText(f"<b>{html.escape(nom)}</b>" if nom else "<i>nom à saisir</i>")
        classement = [html.escape(t) for t in (self.champ_categorie.currentText().strip(),
                                               self.champ_fabricant.currentText().strip(),
                                               self.champ_type_piece.currentText().strip()) if t]
        code = self.champ_code.text().strip()
        self.apercu_classement.setText("  ·  ".join(classement + [f"Code {html.escape(code)}" if code else "code à saisir"]))
        ttc = _prix(self.champ_prix.text())
        self.apercu_prix.setText(
            f"<span style='{StyleManager.APERCU_PRIX_TTC}'>{_euros(ttc)} € TTC</span>"
            f"&nbsp;&nbsp;<span style='color:#6c757d'>{_euros(ttc / 1.2)} € HT</span>"
            if ttc else "<span style='color:#b45309'>prix à saisir</span>")
        titre, desc = self.champ_meta_title.text().strip(), self.champ_meta_description.text().strip()
        self.apercu_meta_title.setText(html.escape(titre) or "méta title à saisir")
        self.apercu_meta_description.setText(html.escape(desc) or "méta description à saisir")
        self.compteur_meta_title.regler(len(titre))
        self.compteur_meta_description.regler(len(desc))

    def _choix_libre(self, valeurs, courant: str) -> QComboBox:
        """Liste modifiable filtrée à la frappe, comme les filtres Type et Marque de la
        fenêtre principale ; ses valeurs sont remplacées par celles du site une fois lu."""
        choix = ComboFiltreColonne(lambda: self._valeurs.get(id(choix), []))
        self._valeurs[id(choix)] = list(valeurs)
        choix.setMinimumContentsLength(14)
        choix.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        choix.rafraichir_valeurs()
        choix.setEditText(courant or '')
        return choix

    def _remplacer_valeurs(self, choix: ComboFiltreColonne, valeurs) -> None:
        self._valeurs[id(choix)] = list(valeurs)
        choix.rafraichir_valeurs()          # garde le texte saisi

    def _choix_gabarit(self, noms, defaut, rappel, cle_recents, nom_accessible) -> BoutonGabarit:
        """Gabarit par défaut en tête (étoile), puis les autres par ordre alphanumérique
        (comme la fenêtre d'aperçu Fiche complète) ; filtre et récents (BoutonGabarit)."""
        choix = BoutonGabarit(noms, defaut, self._reglages, cle_recents, nom_accessible)
        choix.currentTextChanged.connect(lambda *_: rappel())
        return choix

    # ─── Aperçu en direct des gabarits (parcours du menu, rien n'est appliqué) ──

    @staticmethod
    def _bandeau_apercu() -> QLabel:
        bandeau = QLabel()
        bandeau.setStyleSheet(StyleManager.BANDEAU_APERCU_GABARIT)
        bandeau.setWordWrap(True)
        bandeau.setVisible(False)
        return bandeau

    @staticmethod
    def _texte_bandeau(nom: str) -> str:
        return f"Aperçu : {nom} · Entrée ou clic pour appliquer, Échap pour revenir"

    def _rendu_en_cache(self, cache: dict, service, ctx, nom: str) -> str:
        """Rendu d'un gabarit, calculé une fois par fenêtre (le contexte ne change pas)."""
        if nom not in cache:
            cache[nom] = service.rendre(ctx, nom)['html']
        return cache[nom]

    def _afficher_description(self, texte: str, modifiable: bool = True):
        """Description telle que sur le site (CSS des aperçus), à corriger sur place sauf pour
        un gabarit survolé ; fiche.description ne change pas."""
        config = getattr(self.main_window, 'export_config_service', None)
        afficher = self.apercu_description.charger if modifiable else self.apercu_description.montrer
        afficher(texte, config.get_css_apercu() if config else '')

    def _apercu_gabarit_fiche(self, nom: str):
        """Description rendue avec le gabarit survolé, à l'écran seulement : ni la fiche,
        ni la description du gabarit retenu, ni les retouches ne changent. Désactivé en
        mode Modifier (le code HTML retouché reste sous les yeux)."""
        bandeau = self.bandeau_apercu_description
        if not nom or self.ctx_fiche is None or self.bouton_modifier_description.isChecked():
            if bandeau.isVisible():
                bandeau.setVisible(False)
                self._afficher_description(self.fiche.description)
            return
        self._afficher_description(self._rendu_en_cache(
            self._rendus_fiche, self.main_window.fiche_produit_service, self.ctx_fiche, nom), modifiable=False)
        bandeau.setText(self._texte_bandeau(nom))
        bandeau.setVisible(True)

    def _apercu_gabarit_titre(self, nom: str):
        """Nom rendu avec le gabarit survolé, dans la carte « Aperçu sur le site » ;
        le champ Nom de la fiche ne change pas."""
        bandeau = self.bandeau_apercu_nom
        if not nom or self.ctx_titre is None:
            if bandeau.isVisible():
                bandeau.setVisible(False)
                self._maj_apercu()
            return
        titre = self._rendu_en_cache(
            self._rendus_titre, self.main_window.titre_produit_service, self.ctx_titre, nom)
        self.apercu_nom.setText(f"<b>{html.escape(titre)}</b>")
        bandeau.setText(self._texte_bandeau(nom))
        bandeau.setVisible(True)

    # ─── 2ᵉ libellé : titre de la description et méta description ────────────

    def _donnees_fiche(self) -> dict:
        """Données de la pièce ({} si la fenêtre est ouverte sans contexte)."""
        return (self.ctx_fiche or {}).get('donnees') or {}

    def _construire_second_libelle(self):
        """La fiche s'ouvre déjà variée : sans 2ᵉ libellé, la variante automatique est
        en place et s'affiche sur la ligne repliée. Écrire dans le champ la remplace."""
        donnees = self._donnees_fiche()
        self._second_libelle = donnees.get('second_libelle') or ''      # celui des textes affichés
        self._second_enregistre = self._second_libelle                  # celui de la base
        self._meta_description_generee = self.fiche.meta_description
        self._textes_gardes = []
        self.ligne_second_libelle = LigneSecondLibelle(
            self._second_libelle, donnees.get('libelle_auto') or '')
        self.ligne_second_libelle.setVisible(bool(donnees))
        self.champ_second_libelle = self.ligne_second_libelle.champ
        # Textes refaits pendant la frappe, base écrite à la sortie du champ
        self._attente_second = QTimer(self)
        self._attente_second.setSingleShot(True)
        self._attente_second.setInterval(350)
        self._attente_second.timeout.connect(self._varier_textes)
        self.champ_second_libelle.textChanged.connect(lambda *_: self._attente_second.start())
        self.champ_second_libelle.editingFinished.connect(self._appliquer_second_libelle)

    def _varier_textes(self):
        """Description et méta description refaites avec le 2ᵉ libellé saisi (vide : la
        variante automatique). Un texte retouché à la main n'est jamais remplacé."""
        self._attente_second.stop()
        texte = " ".join(self.champ_second_libelle.text().split())
        donnees = self._donnees_fiche()
        if not donnees or texte == self._second_libelle:
            return
        self._second_libelle = texte
        for ctx in (self.ctx_titre, self.ctx_fiche):
            if ctx and ctx.get('donnees'):
                ctx['donnees']['second_libelle'] = texte
        self._rendus_fiche.clear()
        self._description_gabarit = self.main_window.fiche_produit_service.rendre(
            self.ctx_fiche, self.gabarit_fiche.currentText() or None)['html']
        self._textes_gardes = []
        if self._description_retouchee:
            self._textes_gardes.append("la description")
            self._maj_resume(apercu=False)
        else:
            self._remplacer_description(self._description_gabarit)
        generee = self.main_window.seo_service.calculer_meta_description(donnees)['description']
        if self.champ_meta_description.text().strip() == (self._meta_description_generee or '').strip():
            self.champ_meta_description.setText(generee)
            self.champ_meta_description.setCursorPosition(0)
        else:
            self._textes_gardes.append("la méta description")
        self._meta_description_generee = generee

    def _appliquer_second_libelle(self):
        """2ᵉ libellé validé : textes à jour, et retenu pour la pièce."""
        self._varier_textes()
        texte, avant = self._second_libelle, self._second_enregistre
        if texte == avant:
            return
        reference = self._donnees_fiche()['reference']
        if not self.main_window.db_manager.set_second_libelle([reference], texte):
            self._signaler("2ᵉ libellé non enregistré pour la pièce (il vaut pour cette fiche).",
                           StyleManager.TEXTE_ERREUR_SOMBRE)
            return
        self._second_enregistre = texte
        self._historique(f"Pièce modifiée:\n==> référence: {reference}\n"
                         f"==> 2ᵉ libellé: '{avant or '(vide)'}' → '{texte or '(vide)'}'")
        gardes = self._textes_gardes
        self._signaler("2ᵉ libellé enregistré pour la pièce." + (
            f" Retouché à la main, non refait : {' et '.join(gardes)}." if gardes else ''))

    def _maj_titre(self):
        if self.ctx_titre is not None:
            self.champ_nom.setText(self.main_window.titre_produit_service.rendre(
                self.ctx_titre, self.gabarit_titre.currentText() or None)['html'])
            self.champ_nom.setCursorPosition(0)

    def _maj_description(self):
        """Autre gabarit choisi. Une description retouchée à la main n'est remplacée
        qu'après confirmation ; sinon le gabarit d'avant revient dans la liste."""
        if self._description_retouchee:
            self._confirmer_perte_retouches(self._appliquer_gabarit, self._garder_retouches)
            return
        self._appliquer_gabarit()

    def _appliquer_gabarit(self):
        if self.ctx_fiche is not None:
            self._description_gabarit = self.main_window.fiche_produit_service.rendre(
                self.ctx_fiche, self.gabarit_fiche.currentText() or None)['html']
        self._gabarit_fiche_retenu = self.gabarit_fiche.currentText()
        self._remplacer_description(self._description_gabarit)

    def _garder_retouches(self):
        """Changement de gabarit refusé : la liste revient au gabarit des retouches."""
        self.gabarit_fiche.blockSignals(True)
        self.gabarit_fiche.setCurrentText(self._gabarit_fiche_retenu)
        self.gabarit_fiche.blockSignals(False)

    def _revenir_au_gabarit(self):
        if self._description_retouchee:
            self._confirmer_perte_retouches(
                lambda: self._remplacer_description(self._description_gabarit), lambda: None)

    def _confirmer_perte_retouches(self, sur_oui: Callable, sur_non: Callable):
        """Oui/Non non bloquant, sur la fiche (jamais exec_) ; Entrée et Échap gardent les retouches."""
        boite = QMessageBox(self)
        boite.setWindowTitle("Description retouchée")
        boite.setIcon(QMessageBox.Question)
        boite.setText("La description a été modifiée à la main.")
        boite.setInformativeText("Reprendre la description du gabarit ? Les retouches seront perdues.")
        oui = boite.addButton("Reprendre le gabarit", QMessageBox.AcceptRole)
        non = boite.addButton("Garder mes retouches", QMessageBox.RejectRole)
        boite.setDefaultButton(non)
        boite.setEscapeButton(non)
        ouvrir_modal(boite, sur_fin=lambda *_: sur_oui() if boite.clickedButton() is oui else sur_non())

    def _remplacer_description(self, texte: str):
        """Description du gabarit (ou retouches abandonnées) : aperçu et éditeur à jour."""
        self.fiche.description = texte
        self._description_retouchee = False
        if self.editeur_description.isVisible():
            self.editeur_description.blockSignals(True)
            self.editeur_description.setText(texte)
            self.editeur_description.blockSignals(False)
        self._maj_resume()

    def _description_saisie(self):
        """Frappe dans le code HTML : la fiche prend le texte tel quel (l'aperçu est
        recalculé au retour en mode Aperçu)."""
        self._prendre_retouche(self.editeur_description.text())   # sans les retraits ajoutés

    def _prendre_retouche(self, texte: str):
        """Description corrigée à la main, dans l'aperçu ou dans le code HTML."""
        self.fiche.description = texte
        self._description_retouchee = texte != self._description_gabarit
        self._maj_resume(apercu=False)

    def _basculer_edition_description(self, edition: bool):
        if edition:
            self.editeur_description.blockSignals(True)
            self.editeur_description.setText(self.fiche.description)
            self.editeur_description.blockSignals(False)
        self.apercu_description.setVisible(not edition)
        self.editeur_description.setVisible(edition)
        self._maj_bouton_modifier()
        if edition:
            self.editeur_description.setFocus()
        else:
            self._maj_resume()

    def _maj_bouton_modifier(self):
        edition = self.bouton_modifier_description.isChecked()
        self.bouton_modifier_description.setText(" Aperçu" if edition else " Code HTML")
        self.bouton_modifier_description.setIcon(
            qta.icon('fa5s.eye' if edition else 'fa5s.code', color="#343a40"))
        self.bouton_modifier_description.setToolTip(
            "Revenir à la description rendue, modifiable sur place" if edition
            else "Modifier le code HTML de la description (pour cette fiche seulement)")

    def _maj_resume(self, apercu: bool = True):
        regle = f" · prix : {html.escape(self.agora['regle_prix'])}" if self.agora.get('regle_prix') else ''
        retouche = (" · <b>modifiée à la main</b> · <a href='gabarit'>Revenir au gabarit</a>"
                    if self._description_retouchee else '')
        if apercu:
            self._afficher_description(self.fiche.description)
        aide = ''
        if not self._description_retouchee and not self.bouton_modifier_description.isChecked():
            aide = (" · cliquez dans le texte pour le corriger" if self.apercu_description.modifiable()
                    else " · texte à corriger dans le code HTML")
        self.resume_description.setText(
            f"{len(self.fiche.description)} caractères{regle}{retouche}{aide}")

    def _maj_ht(self):
        texte = self.champ_prix.text()
        ttc = _prix(texte)
        if not ttc:
            valeur = evaluer(texte) if texte.strip() else None
            self.prix_ht.setText("sans prix : possible à la création seulement" if valeur == 0 or not texte.strip()
                                 else "calcul incompréhensible")
            return
        resultat = f"= {_euros(ttc)} € TTC, " if est_un_calcul(texte) else ''
        self.prix_ht.setText(f"{resultat}soit {_euros(ttc / 1.2)} € HT{self._autre_prix(ttc)}")

    def _autre_prix(self, ttc: float) -> str:
        """Fiche en ligne choisie : l'autre prix, pour comparer (celui du site si le champ
        en diffère, sinon celui d'Agora s'il n'est pas le même)."""
        cible = getattr(self, 'cible_maj', None)
        site = cible.prix_ttc if cible is not None else None
        if not site:
            return ''
        if round(ttc, 2) != site:
            return f" · prix du site : {_euros(site)} €"
        propose = self._prix_propose
        if propose and round(propose, 2) != site:
            return f" · {'prix Agora' if self.agora else 'prix d’avant'} : {_euros(propose)} €"
        return ''

    def _calculer_poids(self):
        texte = self.champ_poids.text()
        poids = _poids(texte)
        if poids and est_un_calcul(texte):
            self.champ_poids.setText(_kilos(poids))

    def _calculer_prix(self):
        """Le résultat remplace le calcul (Entrée ou sortie du champ)."""
        texte = self.champ_prix.text()
        ttc = _prix(texte)
        if ttc and est_un_calcul(texte):
            self.champ_prix.setText(_euros(ttc))

    def _lancer(self, fonction: Callable, suite: Callable):
        lancer_tache(fonction, suite, self)

    # --- Site : référentiels et anti-doublon -----------------------------------------------
    def _charger_site(self):
        try:
            if self.site is None:
                from src.utils.prestashop.site import SitePrestaShop
                self.site = SitePrestaShop()
        except Exception as e:
            self._afficher_etat_site('nonconf',
                                     f"Site non configuré : {e}. Seuls les fichiers d'import sont possibles.")
            return
        from src.utils.agora.codes import code_produit
        constructeur = self.agora.get('constructeur')
        refs = list(self.famille)
        # Code de la fiche d'abord, puis ceux que donnerait chaque référence
        codes = [self.fiche.code] + [c for c in (code_produit(r, constructeur) for r in refs) if c]
        site, env, base, cles = self.site, self.site.client.environnement, self._base_agora(), self._cles_liaison()
        code = self.fiche.code

        def lire():
            referentiels = site.referentiels()
            doublons = site.produits_existants(refs, codes=codes)
            fiches_liees = self._fiches_liees(site, env, base, cles, doublons)
            lies = [p.id for p in fiches_liees]
            doublons = doublons + [p for p in fiches_liees if all(p.id != d.id for d in doublons)]
            # Caractéristiques de la fiche qui sera proposée : lues d'avance, pour que la
            # fenêtre se remplisse en une seule fois
            valeurs, proposee = {}, self._fiche_proposee(doublons, lies, code)
            if proposee is not None and referentiels.caracteristiques:
                try:
                    valeurs[proposee.id] = site.caracteristiques_fiche(proposee.id)
                except Exception as e:           # relues, et l'échec signalé, au choix de la fiche
                    app_logger.warning(f"[Site] caractéristiques de la fiche n° {proposee.id} : {e}")
            return referentiels, doublons, lies, valeurs
        self.lecture_en_cours = True
        self._lancer(lire, self._site_repondu)

    def _site_repondu(self, resultat, erreur: str):
        self.lecture_en_cours = False
        try:
            self._site_lu(resultat, erreur)
        finally:
            self._fin_attente()

    @staticmethod
    def _fiche_proposee(doublons, ids_lies, code: str):
        """Fiche en ligne proposée d'office : celle liée à la main (choisie la dernière
        fois), sinon celle du même code, sinon la seule trouvée ; None = à choisir."""
        from src.utils.prestashop.site import cle
        return next((p for p in doublons if p.id in ids_lies),
                    next((p for p in doublons if cle(p.reference) == cle(code)),
                         doublons[0] if len(doublons) == 1 else None))

    # --- Fiches liées à la main ------------------------------------------------------------
    base_agora = None                       # BaseAgora (tests : base temporaire)

    def _base_agora(self):
        if self.base_agora is None:
            try:
                self.base_agora = BaseAgora()
            except Exception as e:
                app_logger.warning(f"[Site] agora.db illisible, fiches liées ignorées : {e}")
        return self.base_agora

    def _cles_liaison(self, toutes: bool = True) -> List[str]:
        """Référence de la pièce et code d'ouverture (où la liaison est écrite), plus la
        famille à la lecture : ouverte depuis une autre référence, la fiche est retrouvée."""
        cles = [self.fiche.reference, self._code_ouverture] + (list(self.famille) if toutes else [])
        return [c for c in dict.fromkeys(cles) if c]

    @staticmethod
    def _fiches_liees(site, env: str, base, cles: List[str], doublons) -> list:
        """Fiches liées à ces clés, relues sur le site (hors du thread Qt) ; une fiche
        disparue du site est oubliée. agora.db en échec : rien, la lecture du site continue."""
        if base is None:
            return []
        try:
            ids = base.fiches_site_liees(env, cles)
        except Exception as e:
            app_logger.warning(f"[Site] fiches liées illisibles : {e}")
            return []
        deja = {p.id: p for p in doublons}
        lus, absents = site.produits_par_id([i for i in ids if i not in deja])
        for ident in absents:
            app_logger.info(f"[Site] fiche liée n° {ident} absente du site ({env}) : liaison oubliée")
            base.oublier_fiche_site(env, ident)
        return [deja[i] for i in ids if i in deja] + lus

    def _retenir_liaison(self, produit):
        """Après une mise à jour réussie : la fiche choisie à la main (ou qui remplace une
        fiche liée) est retenue pour la référence et le code de la pièce."""
        if not (self.ids_choisis or self.ids_lies):
            return
        base = self._base_agora()
        if base is None:
            return
        env = self.site.client.environnement
        try:
            base.lier_fiche_site(env, self._cles_liaison(toutes=False), produit.id, produit.reference)
            app_logger.info(f"[Site] fiche n° {produit.id} liée à {', '.join(self._cles_liaison(False))} ({env})")
        except Exception as e:
            app_logger.warning(f"[Site] liaison de la fiche n° {produit.id} non retenue : {e}")

    def _site_lu(self, resultat, erreur: str):
        env = self.site.client.environnement if self.site else ''
        if erreur:
            self._afficher_etat_site('erreur', f"Site ({env}) injoignable : {erreur}. "
                                               "Seuls les fichiers d'import sont possibles.", reessayer=True)
            return
        self.referentiels, self.doublons = resultat[:2]
        self.ids_lies = set(resultat[2]) if len(resultat) > 2 else set()
        self._carac_d_avance = dict(resultat[3]) if len(resultat) > 3 else {}
        self.__dict__.pop('_fiches_en_ligne', None)     # nouvelle lecture : liens à recalculer
        r = self.referentiels
        for champ, valeurs in ((self.champ_categorie, sorted(r.categories, key=cle_tri_naturel)),
                               (self.champ_fabricant, sorted(r.fabricants, key=cle_tri_naturel)),
                               (self.champ_type_piece, sorted(r.types_piece, key=cle_tri_naturel)),
                               (self.champ_type_appareil, sorted(r.types_appareil, key=cle_tri_naturel))):
            self._remplacer_valeurs(champ, valeurs)
        # Fabricant : la correspondance sur le site, sinon vide (à choisir soi-même)
        self.champ_fabricant.setEditText(
            r.fabricant_correspondant(self.champ_fabricant.currentText().strip(), self.marques))
        type_site = next((v for v, i in r.types_appareil.items()
                          if i == r.id_type_appareil(self.type_appareil)), '')
        if self.champ_type_appareil.currentText().strip() == self.type_appareil:     # pas retouché
            self.champ_type_appareil.setEditText(type_site)
        absent = bool(self.type_appareil and not type_site)
        self.note_type_appareil.setText(f"« {self.type_appareil} » : absent du site" if absent else '')
        self.note_type_appareil.setVisible(absent)
        self._preparer_caracteristiques(r)
        if self.doublons:
            proposee = self._fiche_proposee(self.doublons, self.ids_lies, self.fiche.code)
            # Bandeau affiché par _cible_choisie : sa consigne suit le choix de la liste
        else:
            proposee = None
            self._afficher_etat_site('ok', f"Site ({env}) : aucune fiche pour "
                                           f"{html.escape(', '.join(self.famille[:6]))}"
                                           f"{'…' if len(self.famille) > 6 else ''}.")
        self._remplir_choix_cible(proposee)
        self._maj_apercu()
        self._proposer_type_piece()

    def _afficher_doublons(self, valeur):
        """Bandeau « Déjà sur le site » : les fiches (une par ligne s'il y en a plusieurs),
        avec une consigne qui suit le choix de la liste."""
        env = self.site.client.environnement if self.site else ''
        if valeur == self.CIBLE_A_CHOISIR:
            consigne = "Choisissez à droite la fiche à mettre à jour, ou d'en créer une nouvelle."
        elif self.cible_maj is not None:
            consigne = f"La fiche n° {self.cible_maj.id} sera mise à jour : vérifiez avant d'envoyer."
        else:
            consigne = "Une nouvelle fiche sera créée : vérifiez qu'elle ne fait pas doublon."
        if not hasattr(self, '_fiches_en_ligne'):        # liens calculés une fois par lecture du site
            self._fiches_en_ligne = [self._doublon_avec_liens(p) for p in self.doublons]
        fiches = self._fiches_en_ligne
        if len(fiches) == 1:
            texte = f"<b>Déjà sur le site ({env})</b> : {fiches[0]}. {consigne}"
        else:                                           # plusieurs fiches : une par ligne
            texte = (f"<b>Déjà sur le site ({env})</b> : {len(fiches)} fiches. {consigne}"
                     + ''.join(f"<br>• {f}" for f in fiches))
        self._afficher_etat_site('doublon', texte)
        if any(not p.actif for p in self.doublons):
            self.etat_site.setToolTip("Fiche désactivée : sa page n'est visible sur le site "
                                      "qu'une fois connecté au back-office.")

    def _doublon_avec_liens(self, produit) -> str:
        """« Code (n° id, active) — site · back-office » : liens pour consulter la fiche
        en ligne (back-office seulement si PS_ADMIN est renseigné)."""
        from src.utils.prestashop.client import lire_dossier_admin
        from src.utils.prestashop.site import liens_fiche
        if not hasattr(self, '_dossier_admin'):
            try:
                self._dossier_admin = lire_dossier_admin()
            except Exception as e:
                app_logger.warning(f"[Site] dossier du back-office illisible : {e}")
                self._dossier_admin = ''
        liee = ", liée à la main" if produit.id in self.ids_lies | self.ids_choisis else ""
        texte = (f"{html.escape(produit.reference)} "
                 f"(n° {produit.id}, {'active' if produit.actif else 'désactivée'}{liee})")
        url_site = getattr(self.site.client, 'url', '') if self.site else ''
        if not url_site:
            return texte
        # liens_fiche donne le back-office (s'il est connu) puis la boutique : boutique d'abord ici
        liens = [f"<a href=\"{html.escape(url, quote=True)}\" style=\"color: inherit;\">"
                 f"{'back-office' if 'AdminProducts' in url else 'voir sur le site'}</a>"
                 for url, *_ in reversed(liens_fiche(url_site, produit.id, self._dossier_admin))]
        return f"{texte} — {' · '.join(liens)}"

    # Valeurs du choix de la fiche (données des entrées de choix_cible, sinon l'id du produit)
    CIBLE_A_CHOISIR, CIBLE_NOUVELLE = -1, 0

    def _remplir_choix_cible(self, proposee):
        """Liste des fiches déjà en ligne (mise à jour) + « Créer une nouvelle fiche ».
        Sans proposition parmi plusieurs fiches, l'entrée « Choisir la fiche… » reste
        sélectionnée et le bouton grisé : jamais de doublon créé par mégarde."""
        choix = self.choix_cible
        choix.blockSignals(True)
        choix.clear()
        if self.doublons:
            if proposee is None:
                choix.addItem("Choisir la fiche…", self.CIBLE_A_CHOISIR)
            for p in self.doublons:
                choix.addItem(f"Mettre à jour n° {p.id} — {p.reference} "
                              f"({'active' if p.actif else 'désactivée'})", p.id)
                if p.nom:
                    choix.setItemData(choix.count() - 1, p.nom, Qt.ToolTipRole)
            choix.addItem("Créer une nouvelle fiche", self.CIBLE_NOUVELLE)
            choix.setCurrentIndex(choix.findData(proposee.id if proposee is not None else self.CIBLE_A_CHOISIR))
        choix.blockSignals(False)
        choix.setVisible(bool(self.doublons))
        self._aligner_bandeau()
        self._cible_choisie()

    def _chercher_fiche(self):
        """Fenêtre de recherche d'une fiche du site (n°, référence ou nom)."""
        from .chercher_fiche_site import ChercherFicheDialog
        dialogue = ChercherFicheDialog(self, self.site, self._fiche_cherchee,
                                       texte=self.fiche.reference or self.fiche.code)
        ouvrir_modal(dialogue)

    def _fiche_cherchee(self, produit):
        """Fiche choisie dans la recherche : ajoutée à la liste du bandeau et choisie pour
        la mise à jour (code, prix, fabricant, poids et EAN repris du site, comme une fiche trouvée)."""
        self.ids_choisis.add(produit.id)
        self.__dict__.pop('_fiches_en_ligne', None)         # liens et mention à recalculer
        if all(p.id != produit.id for p in self.doublons):
            self.doublons = list(self.doublons) + [produit]
            app_logger.info(f"[Site] fiche n° {produit.id} ({produit.reference}) choisie à la main "
                            f"pour {self.fiche.code}")
        self._remplir_choix_cible(next(p for p in self.doublons if p.id == produit.id))

    def _cible_choisie(self, *_):
        """Applique le choix de la liste : cible de la mise à jour, code produit, bouton."""
        env = self.site.client.environnement if self.site else ''
        valeur = self.choix_cible.currentData() if self.doublons else self.CIBLE_NOUVELLE
        self.cible_maj = next((p for p in self.doublons if p.id == valeur), None)
        if self.cible_maj is not None:
            self._reprendre_code_du_site(self.cible_maj)
            self._reprendre_prix_du_site(self.cible_maj)
            self._reprendre_fabricant_du_site(self.cible_maj)
            self._reprendre_poids_ean_du_site(self.cible_maj)
            self.bouton_creer.setText(f"Mettre à jour la fiche n° {self.cible_maj.id} ({env})")
            self.apercu_statut.setText("Fiche déjà en ligne : mise à jour bloc par bloc, "
                                       "activation, images et stock inchangés")
        else:
            self._rendre_code_d_origine()
            self._rendre_prix_d_origine()
            self._rendre_fabricant_d_origine()
            self._rendre_poids_ean_d_origine()
            self._rendre_caracteristiques()
            if valeur == self.CIBLE_A_CHOISIR:
                self.bouton_creer.setText("Choisissez la fiche à mettre à jour")
                self.apercu_statut.setText("Plusieurs fiches déjà en ligne : choisissez celle à mettre "
                                           "à jour, ou d'en créer une nouvelle (bandeau du haut)")
            else:
                self.bouton_creer.setText(f"Créer sur PrestaShop ({env})")
                self.apercu_statut.setText("Sera créée désactivée, avec la cover par défaut")
        self.bouton_creer.setEnabled(valeur != self.CIBLE_A_CHOISIR)
        if self.cible_maj is not None:
            self._reprendre_caracteristiques(self.cible_maj)
        if self.doublons:
            self._afficher_doublons(valeur)
        self._maj_ht()                                # note sous le prix : l'autre prix à comparer

    def _reprendre_code_du_site(self, produit):
        """Fiche déjà en ligne : son code produit (référence PrestaShop = Cogilog) fait foi.
        Le code d'avant est gardé, pour revenir dessus si l'on choisit une autre fiche : il
        est rendu avant chaque reprise, rien ne reste de la fiche choisie juste avant."""
        self._rendre_code_d_origine()
        code_site = (produit.reference or '').strip()
        code = self.champ_code.text().strip()
        if not code_site or code_site == code:
            return
        if getattr(self, '_code_repris', None) != code:      # code saisi ou proposé, pas repris
            self._code_d_origine = code
        app_logger.info(f"[Site] code produit repris de la fiche n° {produit.id} : {code or '—'} → {code_site}")
        self.champ_code.setText(code_site)
        self.fiche.code = self._code_repris = code_site

    def _rendre_code_d_origine(self):
        """Retour à « nouvelle fiche » : le code d'avant la reprise revient, sauf s'il a été
        modifié à la main depuis."""
        repris = getattr(self, '_code_repris', None)
        if repris is None or self.champ_code.text().strip() != repris:
            return
        self.champ_code.setText(self._code_d_origine)
        self.fiche.code = self._code_d_origine
        self._code_repris = None

    def _reprendre_prix_du_site(self, produit):
        """Fiche déjà en ligne : son prix (HT sur le site, mis en TTC) remplit le champ Prix,
        sauf s'il est nul. Le prix d'avant est gardé et rendu, comme le code produit."""
        self._rendre_prix_d_origine()
        ttc = produit.prix_ttc
        texte = self.champ_prix.text().strip()
        if not ttc or _prix(texte) == ttc:
            return
        if getattr(self, '_prix_repris', None) != texte:     # prix saisi ou d'Agora, pas repris
            self._prix_d_origine = texte
        app_logger.info(f"[Site] prix repris de la fiche n° {produit.id} : {texte or '—'} → {_euros(ttc)} € TTC")
        self._prix_repris = _euros(ttc)
        self.champ_prix.setText(self._prix_repris)

    def _rendre_prix_d_origine(self):
        """Retour à « nouvelle fiche » : le prix d'avant la reprise revient, sauf s'il a été
        modifié à la main depuis."""
        repris = getattr(self, '_prix_repris', None)
        if repris is None or self.champ_prix.text().strip() != repris:
            return
        self.champ_prix.setText(self._prix_d_origine)
        self._prix_repris = None

    def _reprendre_fabricant_du_site(self, produit):
        """Fiche déjà en ligne : son fabricant remplit le champ Fabricant, sauf si elle
        n'en a pas (ou un inconnu des référentiels). Celui d'avant est gardé et rendu, comme
        le prix."""
        self._rendre_fabricant_d_origine()
        nom = self.referentiels.nom_fabricant(produit.id_fabricant) if self.referentiels else ''
        texte = self.champ_fabricant.currentText().strip()
        if not nom or nom == texte:
            return
        if getattr(self, '_fabricant_repris', None) != texte:   # saisi ou proposé, pas repris
            self._fabricant_d_origine = texte
        app_logger.info(f"[Site] fabricant repris de la fiche n° {produit.id} : {texte or '—'} → {nom}")
        self._fabricant_repris = nom
        self.champ_fabricant.setEditText(nom)

    def _rendre_fabricant_d_origine(self):
        """Retour à « nouvelle fiche » : le fabricant d'avant la reprise revient, sauf s'il
        a été modifié à la main depuis."""
        repris = getattr(self, '_fabricant_repris', None)
        if repris is None or self.champ_fabricant.currentText().strip() != repris:
            return
        self.champ_fabricant.setEditText(self._fabricant_d_origine)
        self._fabricant_repris = None

    def _reprendre_poids_ean_du_site(self, produit):
        """Fiche déjà en ligne : son poids et son EAN remplissent leur champ, sauf s'ils sont
        vides. Les valeurs reprises d'une autre fiche sont d'abord rendues : l'EAN d'une
        fiche ne doit jamais partir sur une autre. Un EAN en ligne invalide n'est pas repris
        (il bloquerait la mise à jour) : une note le signale."""
        self._rendre_poids_ean_d_origine()
        faute = erreur_ean(produit.ean)
        if faute:
            self.note_ean.setText("EAN du site invalide")      # une seule ligne : la carte ne bouge pas
            self.note_ean.setToolTip(f"{html.escape(produit.ean)} non repris : {faute}. "
                                     "Sans saisie, il reste tel quel sur le site.")
        poids = _kilos(round(produit.poids, 3)) if produit.poids else ''
        for champ, valeur in ((self.champ_poids, poids), (self.champ_ean, '' if faute else produit.ean)):
            avant = champ.text().strip()
            if not valeur or valeur == avant:
                continue
            self._poids_ean_repris[champ] = (avant, valeur)
            champ.setText(valeur)
            nom = 'poids' if champ is self.champ_poids else 'EAN'
            app_logger.info(f"[Site] {nom} repris de la fiche n° {produit.id} : {avant or '—'} → {valeur}")

    def _rendre_poids_ean_d_origine(self):
        """Le poids et l'EAN d'avant la reprise reviennent, sauf s'ils ont été modifiés à la
        main depuis."""
        for champ, (avant, repris) in self._poids_ean_repris.items():
            if champ.text().strip() == repris:
                champ.setText(avant)
        self._poids_ean_repris.clear()
        self.note_ean.setText('')
        self.note_ean.setToolTip('')

    # --- Caractéristiques ---------------------------------------------------------------------
    # État pour la fiche à écrire : lues ou à saisir (True), lecture en cours ou ratée (False,
    # elles ne partent pas et restent telles quelles sur le site)
    carac_pretes = False
    _carac_d_avance: dict = {}                 # n° de fiche → valeurs lues avec le site
    _carac_cible: Optional[int] = None         # fiche en ligne dont les valeurs sont affichées
    _carac_avant: Optional[dict] = None        # saisie d'une nouvelle fiche, pour y revenir

    def _preparer_caracteristiques(self, referentiels):
        """Site lu : la carte montre ses caractéristiques (rien si le site n'en donne pas)."""
        self.panneau_carac.regler_referentiels(referentiels)
        self._erreurs_en_ligne.update(self.panneau_carac.erreurs)
        for champ in self.panneau_carac.champs.values():
            if not champ.property('suivi'):
                champ.setProperty('suivi', True)
                champ.combo.currentTextChanged.connect(lambda *_, c=champ.combo: self._demarquer(c))
        self.panneau_carac.proposer_marques(self.marques)
        from src.utils.prestashop.lecture_libelle import caracteristiques_du_libelle
        self.panneau_carac.proposer_du_libelle(
            caracteristiques_du_libelle([self.fiche.libelle, self._second_libelle]))
        self.carte_caracteristiques.setVisible(bool(self.panneau_carac.champs))
        self._type_piece_modifie()
        self.carac_pretes = True

    def _type_piece_modifie(self):
        self.panneau_carac.suivre_type_piece(' '.join(self.types_piece.valeurs()))

    def _valeurs_caracteristiques(self) -> dict:
        """Numéro → valeurs saisies, types de pièce et d'appareil compris."""
        from src.utils.prestashop.site import CARACTERISTIQUE_TYPE_APPAREIL, CARACTERISTIQUE_TYPE_PIECE
        return {CARACTERISTIQUE_TYPE_PIECE: self.types_piece.valeurs(),
                CARACTERISTIQUE_TYPE_APPAREIL: self.types_appareil.valeurs(),
                **self.panneau_carac.toutes()}

    def _afficher_caracteristiques(self, valeurs: dict, en_ligne: bool):
        from src.utils.prestashop.caracteristiques import MARQUE
        from src.utils.prestashop.site import CARACTERISTIQUE_TYPE_APPAREIL, CARACTERISTIQUE_TYPE_PIECE
        avant = self._carac_avant or {}
        for champ, ident in ((self.types_piece, CARACTERISTIQUE_TYPE_PIECE),
                             (self.types_appareil, CARACTERISTIQUE_TYPE_APPAREIL)):
            # Fiche en ligne sans type : la proposition de l'outil est gardée
            champ.regler(valeurs.get(ident) or avant.get(ident) or [])
        # De même sans marque, ou sans une valeur lue dans le libellé (sauf si elle a été retirée)
        proposees = {i: [v for v in avant.get(i) or [] if v in lues]
                     for i, lues in self.panneau_carac.du_libelle.items()}
        self.panneau_carac.regler(valeurs, en_ligne, {**proposees, MARQUE: avant.get(MARQUE) or []})
        self._proposer_type_piece()

    def _reprendre_caracteristiques(self, produit):
        """Fiche déjà en ligne : ses caractéristiques remplissent la carte. Lues à part ;
        d'ici là, elles ne se modifient pas et le bouton de mise à jour attend."""
        if self.referentiels is None or not self.referentiels.caracteristiques or self._carac_cible == produit.id:
            return
        if self._carac_cible is None:                    # on quitte la saisie d'une nouvelle fiche
            self._carac_avant = self._valeurs_caracteristiques()
        self._carac_cible, self.carac_pretes = produit.id, False
        d_avance = self._carac_d_avance.pop(produit.id, None)       # une fois : relues ensuite
        if d_avance is not None:
            self._caracteristiques_lues(produit.id, d_avance, '')
            return
        self._figer_caracteristiques(True, "Lecture des caractéristiques de la fiche en ligne…")
        self.bouton_creer.setEnabled(False)
        site, ident = self.site, produit.id
        self._lancer(lambda: site.caracteristiques_fiche(ident),
                     lambda valeurs, erreur: self._caracteristiques_lues(ident, valeurs, erreur))

    def _caracteristiques_lues(self, ident: int, valeurs, erreur: str):
        if self._carac_cible != ident:                   # une autre fiche a été choisie entre-temps
            return
        self.bouton_creer.setEnabled(True)
        if erreur or valeurs is None:
            self._figer_caracteristiques(
                True, f"Caractéristiques illisibles ({erreur or 'réponse vide'}) : elles resteront telles "
                      "quelles sur le site, types de pièce et d'appareil compris.")
            return
        self._afficher_caracteristiques(valeurs, en_ligne=True)
        self._figer_caracteristiques(False)
        self.carac_pretes = True

    def _rendre_caracteristiques(self):
        """Retour à « nouvelle fiche » : la saisie d'avant le choix d'une fiche en ligne."""
        if self._carac_cible is None:
            return
        avant, self._carac_cible = self._carac_avant or {}, None
        self._afficher_caracteristiques(avant, en_ligne=False)
        self._figer_caracteristiques(False)
        self.carac_pretes = True

    def _figer_caracteristiques(self, fige: bool, message: str = ''):
        self.panneau_carac.signaler(message)
        for champ in [self.types_piece, self.types_appareil, *self.panneau_carac.champs.values()]:
            champ.setEnabled(not fige)
        self.panneau_carac.bouton_ajouter.setEnabled(not fige)
        self.panneau_carac.bouton_marques.setEnabled(not fige)

    def _proposer_type_piece(self):
        if self.referentiels is None or self.types_piece.valeurs():
            return
        from src.utils.prestashop.site import cle
        mot = cle((self.fiche.libelle or '').split(' ')[0])
        selon_libelle = next((v for v in self.referentiels.types_piece if mot and cle(v) == mot), None) or \
            next((v for v in self.referentiels.types_piece if mot and len(mot) >= 4 and cle(v).startswith(mot)), None)
        if selon_libelle:
            self.champ_type_piece.setCurrentText(selon_libelle)
            return
        id_cat = self.referentiels.id_categorie(self.champ_categorie.currentText().strip())
        if id_cat:
            site = self.site
            self._lancer(lambda: site.type_piece_propose(id_cat),
                         lambda valeur, err: (not err and valeur and not self.champ_type_piece.currentText()
                                              and self.champ_type_piece.setCurrentText(valeur)))

    # --- Fiche saisie ---------------------------------------------------------------------
    def _relever(self) -> FicheSite:
        # Sur Mac, un clic sur un bouton ne fait pas quitter le champ : pris en compte ici
        self._appliquer_second_libelle()
        f = self.fiche
        f.code = self.champ_code.text().strip()
        f.nom = self.champ_nom.text().strip()
        f.categorie = self.champ_categorie.currentText().strip()
        f.fabricant = self.champ_fabricant.currentText().strip()
        f.prix_ttc = _prix(self.champ_prix.text())
        f.poids = _poids(self.champ_poids.text())
        f.ean = self.champ_ean.text().strip()
        f.meta_title = self.champ_meta_title.text().strip()
        f.meta_description = self.champ_meta_description.text().strip()
        # Fiche en ligne : None tant que ses caractéristiques n'ont pas été lues
        lues = self.carac_pretes and (self.cible_maj is None or self._carac_cible == self.cible_maj.id)
        f.caracteristiques = self._valeurs_caracteristiques() if lues else None
        return f

    def _signaler(self, texte: str, style=None):
        self.etat.setText(texte)
        self.etat.setStyleSheet((style or StyleManager.TEXTE_SECONDAIRE) + StyleManager.TRANSPARENT)
        self._icone_etat(style == StyleManager.TEXTE_ERREUR_SOMBRE)

    def _historique(self, texte: str):
        historique = getattr(self.main_window, 'user_interaction_service', None)
        if historique is not None:
            historique.add_to_history(texte)

    # --- Création ou mise à jour sur le site ----------------------------------------------------
    def _action_site(self):
        if self.cible_maj is not None:
            self.mettre_a_jour()
        else:
            self.creer()

    def mettre_a_jour(self):
        """Fiche déjà en ligne : avant / après champ par champ (src/ui/prestashop_envoi.py)."""
        f, r = self._relever(), self.referentiels
        if r is None or self.cible_maj is None:
            return
        if not self._verifier(f, pour_maj=True):
            return
        from .prestashop_envoi import MiseAJourFicheDialog
        cible = self.cible_maj
        ident = cible.id
        self.dialogue_envoi = MiseAJourFicheDialog(
            self, self.site, ident, f, r.id_categorie(f.categorie),
            apres=lambda resume: self._retenir_liaison(cible) or self._apres_ecriture(
                f, ident, f"{f.code} mise à jour{self._suffixe_env()} · produit n° {ident}\n"
                          f"{self._nom_historique(f)}\n{ligne_etiquetee(ETIQUETTE_MIS_A_JOUR, resume)}"))
        self.dialogue_envoi.show()

    def creer(self):
        """Nouvelle fiche : récapitulatif de ce qui part (src/ui/prestashop_envoi.py), dont
        le bouton « Créer en … » lance la création ; il remplace toute autre confirmation."""
        f, r = self._relever(), self.referentiels
        if r is None:
            return
        if not self._verifier(f):
            return
        id_cat = r.id_categorie(f.categorie)
        from src.utils.agora.fiche import poids_texte
        from .prestashop_envoi import CreationFicheDialog
        from src.utils.prestashop import caracteristiques as carac
        from src.utils.prestashop.site import note_valeurs_creees
        valeurs = {i: carac.SEPARATEUR.join(v) for i, v in (f.caracteristiques or {}).items()}
        classement = {
            "Catégorie": f.categorie,
            "Fabricant": f.fabricant if r.id_fabricant(f.fabricant) else '',
            "Type d'appareil": valeurs.get(carac.TYPE_APPAREIL, ''),
            "Type de pièce": valeurs.get(carac.TYPE_PIECE, ''),
            "Poids": f"{poids_texte(f.poids).replace('.', ',')} kg" if f.poids else '',
            "Code EAN": f.ean,
            **{r.caracteristiques[i].nom: v for i, v in valeurs.items()
               if v and i not in (carac.TYPE_PIECE, carac.TYPE_APPAREIL) and i in r.caracteristiques},
        }
        self.dialogue_envoi = CreationFicheDialog(self, self.site, f, classement,
                                                  avec_cover=os.path.exists(self._chemin_cover()),
                                                  creer=lambda: self._creer(f, id_cat),
                                                  note=note_valeurs_creees(r, f.caracteristiques))
        self.dialogue_envoi.show()

    @staticmethod
    def _chemin_cover() -> str:
        return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            'data', 'cover_par_defaut.jpg')

    def _dialogue_envoi(self):
        """Fenêtre « Envoyer sur PrestaShop » encore ouverte, sinon None."""
        from PyQt5 import sip
        d = getattr(self, 'dialogue_envoi', None)
        return d if d is not None and not sip.isdeleted(d) else None

    def _creer(self, f: FicheSite, id_cat: int):
        r = self.referentiels
        chemin_cover = self._chemin_cover()
        cover = open(chemin_cover, 'rb').read() if os.path.exists(chemin_cover) else None
        site, id_fab = self.site, r.id_fabricant(f.fabricant)
        self.bouton_creer.setEnabled(False)
        self.choix_cible.setEnabled(False)        # la cible ne change plus pendant l'écriture
        self.bouton_chercher.setEnabled(False)
        self._signaler("Création de la fiche…")
        app_logger.info(f"[Site] création de la fiche {f.code} ({self.site.client.environnement})")
        self._lancer(lambda: site.creer_fiche(f, id_cat, id_fab, None, cover),
                     lambda resultat, err: self._cree(f, resultat, err))

    def _cree(self, f: FicheSite, resultat, erreur: str):
        env = self.site.client.environnement
        envoi = self._dialogue_envoi()
        if erreur:
            self.bouton_creer.setEnabled(True)
            self.choix_cible.setEnabled(True)
            self.bouton_chercher.setEnabled(True)
            self._signaler(f"Fiche non créée : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
            self._marquer_selon_erreur(erreur)
            if envoi is not None and hasattr(envoi, 'refusee'):
                envoi.refusee(erreur)
            return
        id_produit, erreur_cover = resultat
        if envoi is not None and hasattr(envoi, 'creee'):
            envoi.creee(id_produit, erreur_cover)
        self.id_cree = id_produit
        self.bouton_creer.setText(f"Créée : n° {id_produit}")
        self._signaler(f"Fiche {f.code} créée sur le site ({env}), produit n° {id_produit}, désactivée"
                       + (f", sans cover : {erreur_cover}." if erreur_cover else " avec la cover par défaut."))
        # Sans cover : pas bloquant, signalé dans l'historique (à ajouter dans le back-office)
        self._apres_ecriture(f, id_produit,
                             f"{f.code} créée{self._suffixe_env()} · produit n° {id_produit}\n{self._nom_historique(f)}"
                             + (f"\n[!] Sans cover ({erreur_cover}) : à ajouter dans le back-office"
                                if erreur_cover else ""))

    @staticmethod
    def _nom_historique(f: FicheSite) -> str:
        """Nom de la fiche pour l'historique, sans la référence finale « - CODE » que le
        titre de la carte donne déjà."""
        nom = f.nom or ''
        suffixe = f" - {f.code}" if f.code else ''
        return nom[:-len(suffixe)].rstrip() if suffixe and nom.endswith(suffixe) else nom

    def _suffixe_env(self) -> str:
        """« en dev » dans l'historique quand le site visé n'est pas la production."""
        env = getattr(getattr(self.site, 'client', None), 'environnement', '') or ''
        return '' if env in ('', 'production') else f" en {env}"

    # --- Après l'écriture sur le site : export CSV, historique, fermeture --------------------
    def _apres_ecriture(self, f: FicheSite, id_produit: int, texte_historique: str):
        """« Exporter CSV » avec le code de la fiche en première colonne, puis l'historique
        (boutons back-office et boutique, ligne « CSV généré »). Tout va bien : les fenêtres se ferment et
        ramènent à la principale ; sinon la fiche reste ouverte avec la raison."""
        from src.utils.prestashop.client import lire_dossier_admin
        from src.utils.prestashop.site import liens_fiche
        try:
            admin = lire_dossier_admin()
        except Exception as e:
            app_logger.warning(f"[Site] dossier du back-office illisible : {e}")
            admin = ''
        liens = liens_fiche(self.site.client.url, id_produit, admin)
        from src.services.export_manager import (
            CSV_FICHE_ECHEC, CSV_FICHE_GENERE, CSV_FICHE_SANS_APPAREIL)
        export = getattr(self.main_window, 'export_manager', None)
        issue, note_everyparts = self._exporter_compatibilites(export, f, id_produit)
        # Après l'export : la carte de la fiche (boutons back-office / site) passe au-dessus
        # de l'entrée « Export CSV », et dit ce qu'il en est du fichier everyparts
        historique = getattr(self.main_window, 'user_interaction_service', None)
        if historique is not None:
            from .user_interaction_service import (
                LIGNE_CSV_EVERYPARTS, LIGNE_CSV_NON_GENERE, LIGNE_CSV_SANS_APPAREIL)
            # Tout parti par l'API EveryParts : pas de CSV, la note le dit
            ligne = {CSV_FICHE_GENERE: LIGNE_CSV_EVERYPARTS,
                     CSV_FICHE_SANS_APPAREIL: LIGNE_CSV_SANS_APPAREIL,
                     self.COMPATIBILITES_EN_FILE: ''}.get(issue, LIGNE_CSV_NON_GENERE)
            historique.add_to_history(texte_historique
                                      + (f"\n{note_everyparts}" if note_everyparts else "")
                                      + (f"\n{ligne}" if ligne else ""),
                                      liens=liens, type_action='prestashop')
        # Pièce sans appareil : pas de fichier everyparts, et c'est normal ; les
        # fenêtres se ferment comme après un export réussi
        if issue == CSV_FICHE_ECHEC:
            self._signaler(f"Fiche {f.code} écrite sur le site (produit n° {id_produit}), mais « Exporter CSV » "
                           f"n'a rien produit pour la recherche « {self.recherche} » (voir l'historique). "
                           "Lancez-le depuis la fenêtre principale.", StyleManager.TEXTE_ERREUR_SOMBRE)
            return
        app_logger.info(f"[Site] fiche {f.code} (produit n° {id_produit}) écrite et exportée : fenêtres fermées")
        envoi = self._dialogue_envoi()
        if envoi is not None:
            envoi.close()
        self.close()
        for fenetre in (self.main_window,):
            if fenetre is not None and hasattr(fenetre, 'raise_'):
                fenetre.raise_()
                fenetre.activateWindow()

    # Issue de _exporter_compatibilites quand toutes les compatibilités partent par
    # l'API EveryParts : pas de CSV, et ce n'est pas un échec
    COMPATIBILITES_EN_FILE = 'file_everyparts'

    def _exporter_compatibilites(self, export, f: FicheSite, id_produit: int):
        """(issue, ligne d'historique EveryParts). Issue : CSV_FICHE_GENERE,
        CSV_FICHE_SANS_APPAREIL, CSV_FICHE_ECHEC ou COMPATIBILITES_EN_FILE.

        En production, avec le référentiel EveryParts chargé, les appareils retrouvés entrent
        dans la file d'attente de l'API (menu Site → Compatibilités EveryParts) et seules les
        autres lignes partent dans le CSV. Sinon, ou en cas de souci, le CSV complet habituel
        (pièce sans appareil : sans objet, pas un échec)."""
        from src.services.export_manager import CSV_FICHE_ECHEC, CSV_FICHE_GENERE
        if export is None:
            return CSV_FICHE_ECHEC, ''
        try:
            env = getattr(getattr(self.site, 'client', None), 'environnement', '')
            from src.utils.everyparts.base import BaseEveryParts, chemin_par_defaut
            if env == 'production' and os.path.exists(chemin_par_defaut()):
                base = BaseEveryParts()
                lignes = export.donnees_recherche(self.recherche) if base.nb_modeles() else []
                if lignes:
                    from src.utils.everyparts.envoi import mettre_en_file
                    rapprochement, ajoutees = mettre_en_file(base, lignes, id_produit, f.code,
                                                              libelle=f.libelle or f.nom)
                    app_logger.info(f"[Site] {f.code} (produit n° {id_produit}) : EveryParts : "
                                    f"{rapprochement.resume()} ; "
                                    f"{accorder(ajoutees, 'nouvelle')} dans la file d'attente")
                    # Carte d'historique : une ligne par information, étiquette « EveryParts »
                    note = '\n'.join(ligne_etiquetee(ETIQUETTE_EVERYPARTS, ligne)
                                      for ligne in rapprochement.lignes_historique(ajoutees))
                    if not rapprochement.restantes:
                        return self.COMPATIBILITES_EN_FILE, note
                    genere = export.exporter_csv_lignes(rapprochement.restantes, f.code, id_produit)
                    return (CSV_FICHE_GENERE if genere else CSV_FICHE_ECHEC), note
        except Exception as e:
            app_logger.error(f"[Site] file EveryParts de {f.code} en échec, CSV complet : {e}", exc_info=True)
        try:
            return export.exporter_csv_fiche(self.recherche, f.code, id_produit), ''
        except Exception as e:
            app_logger.error(f"[Site] export CSV de {f.code} en échec : {e}", exc_info=True)
            return CSV_FICHE_ECHEC, ''

    # --- Champs à corriger ---------------------------------------------------------------
    def _verifier(self, f: FicheSite, pour_maj: bool = False) -> bool:
        """Champs manquants ou inconnus du site : bordure rouge + infobulle, curseur sur le
        premier ; False s'il y en a. Une valeur saisie absente du site (fabricant, type de
        pièce) serait ignorée sans le dire : elle est donc à corriger aussi."""
        r = self.referentiels
        fautes = []
        if not f.code:
            fautes.append((self.champ_code, "code produit à saisir"))
        if not f.nom:
            fautes.append((self.champ_nom, "nom à saisir"))
        # Prix facultatif à la création (fiche créée désactivée, à 0 €) ; une fiche en
        # ligne garde toujours un prix : jamais remis à zéro par une mise à jour
        texte_prix = self.champ_prix.text().strip()
        valeur_prix = evaluer(texte_prix) if texte_prix else None
        if texte_prix and (valeur_prix is None or valeur_prix < 0):
            fautes.append((self.champ_prix, "prix ou calcul incompréhensible"))
        elif pour_maj and not f.prix_ttc:
            fautes.append((self.champ_prix, "prix à saisir : une fiche en ligne garde toujours un prix"))
        if self.champ_poids.text().strip() and not f.poids:
            fautes.append((self.champ_poids, "poids incompréhensible (en kg, ex. 0,35)"))
        if erreur_ean(f.ean):
            fautes.append((self.champ_ean, f"code EAN : {erreur_ean(f.ean)}"))
        if not f.categorie:
            fautes.append((self.champ_categorie, "catégorie à choisir"))
        elif r is not None and not r.id_categorie(f.categorie):
            fautes.append((self.champ_categorie, f"catégorie « {f.categorie} » absente du site"))
        if r is not None and f.fabricant and not r.id_fabricant(f.fabricant):
            fautes.append((self.champ_fabricant, f"fabricant « {f.fabricant} » absent du site"))
        if r is not None and f.caracteristiques is not None:
            fautes += self._fautes_caracteristiques(r)
        if pour_maj:          # la mise à jour garde la catégorie du site si elle est inconnue
            fautes = [(c, m) for c, m in fautes if c is not self.champ_categorie]
        self._marquer(fautes)
        if fautes:
            n = len(fautes)
            self._signaler(f"<b>{n} champ{'s' if n > 1 else ''} à corriger</b> avant d'écrire sur le site "
                           "(encadré{} en rouge, raison sous le champ).".format('s' if n > 1 else ''),
                           StyleManager.TEXTE_ERREUR_SOMBRE)
        return not fautes

    def _fautes_caracteristiques(self, r):
        """Valeurs que le site n'a pas et que l'outil ne peut pas y ajouter ; celles que la
        fiche en ligne porte déjà passent toujours."""
        from src.utils.prestashop.site import CARACTERISTIQUE_TYPE_APPAREIL, CARACTERISTIQUE_TYPE_PIECE
        panneau, fautes = self.panneau_carac, []
        for champ, ident, nom in ((self.types_piece, CARACTERISTIQUE_TYPE_PIECE, "type de pièce"),
                                  (self.types_appareil, CARACTERISTIQUE_TYPE_APPAREIL, "type d'appareil")):
            deja = panneau._d_origine.get(ident, [])
            absent = next((v for v in champ.valeurs() if v not in deja and not r.valeur_connue(ident, v)), None)
            if absent:
                fautes.append((champ.combo, f"{nom} « {absent} » absent du site"))
        if not r.peut_creer_valeurs:
            for ident, champ in panneau.champs.items():
                absentes = panneau.a_creer(ident)
                if absentes:
                    fautes.append((champ.combo, f"« {absentes[0]} » absent de la liste du site, et la clé du "
                                                "webservice ne permet pas de l'ajouter"))
        return fautes

    def _marquer(self, fautes):
        for champ in self._champs_verifies():
            self._demarquer(champ)
        for champ, message in fautes:
            champ.setStyleSheet(StyleManager.CHAMP_A_CORRIGER)
            champ.setProperty('aide_avant', champ.property('aide_avant') if champ.property('a_corriger')
                              else champ.toolTip())
            champ.setProperty('a_corriger', True)
            champ.setToolTip(f"À corriger : {message}")
            ligne = getattr(self, '_erreurs_en_ligne', {}).get(id(champ))
            if ligne is not None:
                ligne.setText(message[:1].upper() + message[1:])
                ligne.setVisible(True)
        if any(champ is c.combo for champ, _m in fautes for c in self.panneau_carac.champs.values()):
            self.panneau_carac.replier(False)        # une erreur ne reste pas cachée
        if fautes:
            fautes[0][0].setFocus()

    def _demarquer(self, champ):
        if champ.property('a_corriger'):
            champ.setStyleSheet('')
            champ.setToolTip(champ.property('aide_avant') or '')
            champ.setProperty('a_corriger', False)
            ligne = getattr(self, '_erreurs_en_ligne', {}).get(id(champ))
            if ligne is not None:
                ligne.setVisible(False)

    def _champs_verifies(self):
        return (self.champ_code, self.champ_nom, self.champ_prix, self.champ_poids, self.champ_ean,
                self.champ_categorie, self.champ_fabricant, self.champ_type_piece, self.champ_type_appareil,
                *(c.combo for c in self.panneau_carac.champs.values()))

    def _marquer_selon_erreur(self, erreur: str):
        """Refus du site : le champ en cause est marqué quand le message le nomme."""
        bas = (erreur or '').lower()
        selon = (('reference', self.champ_code), ('code', self.champ_code), ('price', self.champ_prix),
                 ('prix', self.champ_prix), ('name', self.champ_nom), ('link_rewrite', self.champ_nom),
                 ('weight', self.champ_poids), ('poids', self.champ_poids), ('ean', self.champ_ean),
                 ('categor', self.champ_categorie), ('manufacturer', self.champ_fabricant))
        champs = []
        for mot, champ in selon:
            if mot in bas and champ not in champs:
                champs.append(champ)
        if champs:
            self._marquer([(c, f"refusé par le site : {erreur}") for c in champs])

    # --- Fichiers d'import ------------------------------------------------------------------
    def ajouter(self):
        f = self._relever()
        if not f.code:
            self._signaler("Le code produit est obligatoire : c'est lui qui relie Cogilog et PrestaShop.",
                           StyleManager.TEXTE_ERREUR_SOMBRE)
            return
        from src.services.export_config_service import resolve_output_dir
        self.dossier = resolve_output_dir(getattr(self.main_window, 'export_config_service', None))
        try:
            r = ajouter_aux_fichiers_du_jour(f, self.dossier)
        except OSError as e:
            app_logger.error(f"[Agora] fiche {f.code} non écrite : {e}")
            self._signaler(f"Écriture impossible : {e}", StyleManager.TEXTE_ERREUR_SOMBRE)
            return
        manques = f.manques()
        self._signaler(f"Fiche {f.code} ajoutée aux fichiers d'import ({accorder(r['fiches'], 'fiche')} aujourd'hui)"
                       + (f" — à compléter : {', '.join(manques)}" if manques else "") + ".",
                       StyleManager.TEXTE_AVERTISSEMENT if manques else None)
        self.bouton_dossier.setVisible(True)
        self._historique(f"Fiche PrestaShop / Cogilog : {f.code} ({f.reference})\n==> {f.nom}\n"
                         f"==> {r['prestashop']}\n==> {r['cogilog']}")
