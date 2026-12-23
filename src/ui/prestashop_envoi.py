"""
« Envoyer sur PrestaShop » : la dernière étape avant d'écrire une fiche sur le site,
depuis la fenêtre « Fiche PrestaShop et Cogilog » (src/ui/agora_fiche.py).

Une carte par champ, en création comme en mise à jour :
  - en-tête : nom de la fiche, code, n° du produit, mode et environnement (pastille
    PRODUCTION rouge) ; le bouton nomme l'action et l'environnement, sans autre
    confirmation ;
  - mise à jour : différences mot à mot avec la fiche en ligne (relue à l'ouverture),
    cartes modifiées cochées d'office (bordure verte : sera envoyé ; décochée : reste
    tel quel sur le site), cartes identiques regroupées sur une ligne dépliable. Un prix
    vide dans l'outil ou une catégorie inconnue du site ne partent jamais : carte
    « Conservé » avec la raison. Jamais de changement d'activation, d'URL, d'images
    ni de stock ;
  - création : récapitulatif de tout ce qui part ; sans prix, la fiche est créée à 0 €
    (elle l'est toujours désactivée) et la carte Prix le signale en orange.
Pendant chaque échange avec le site (lecture de la fiche en ligne, création, mise à
jour) : roue sur le bouton, barre animée, curseur d'attente et secondes écoulées
(src/ui/indicateur_traitement.py), et les cases ne se cochent plus.
Non bloquant : show() + callbacks, threads pour le réseau (conventions du projet).
"""

import html
from typing import Callable, Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel,
    QProgressBar, QPushButton, QScrollArea, QShortcut, QTextBrowser, QVBoxLayout, QWidget,
)

from src.core.logger import app_logger
from src.utils.diff_mots import cote_a_cote, en_ligne
from .fiche_site_widgets import LONGUEURS_META, JaugeLongueur
from .indicateur_traitement import IndicateurTraitement
from .style_manager import StyleManager

LIBELLES_PASTILLE = {'modifie': "Modifié", 'identique': "Identique", 'nouveau': "Nouveau",
                     'conserve': "Conservé", 'sans_prix': "Sans prix", 'envoye': "Envoyé"}


def _env_texte(env: str) -> str:
    return "en production" if env == 'production' else f"en {env}"


def _euros_ttc(prix_ht: Optional[float]) -> str:
    if not prix_ht:
        return ''
    return f"{prix_ht * 1.2:.2f} € TTC ({prix_ht:.2f} € HT)".replace('.', ',')


def _metas(texte: str):
    """« title\\ndescription » (BlocMaj 'metas') → (title, description)."""
    title, _, description = (texte or '').partition('\n')
    return title, description


class TexteAjuste(QTextBrowser):
    """Texte riche en lecture seule, à la hauteur de son contenu (plafonnée, puis
    défilement) : une description courte ne laisse pas de vide, une longue n'est pas coupée."""

    MAXI = 340

    def __init__(self, style: str, parent=None):
        super().__init__(parent)
        self.setStyleSheet(style)
        self.setOpenLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().contentsChanged.connect(self._ajuster)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._ajuster()

    def _ajuster(self):
        self.document().setTextWidth(self.viewport().width())
        hauteur = int(self.document().size().height()) + 2 * self.frameWidth() + 6
        self.setFixedHeight(max(36, min(hauteur, self.MAXI)))


def _ligne(texte_html: str, style: str = None) -> QLabel:
    etiquette = QLabel(texte_html)
    etiquette.setTextFormat(Qt.RichText)
    etiquette.setWordWrap(True)
    etiquette.setTextInteractionFlags(Qt.TextSelectableByMouse)
    etiquette.setStyleSheet(style or StyleManager.VALEUR_ENVOI)
    return etiquette


def _pastille(cle: str) -> QLabel:
    p = QLabel(LIBELLES_PASTILLE.get(cle, cle))
    p.setStyleSheet(StyleManager.PASTILLES_BLOC[cle])
    return p


class CarteBloc(QFrame):
    """Un champ envoyé (ou non) sur le site : case ou titre, pastille, sort du champ
    (« sera envoyé », « reste tel quel sur le site », raison), puis le contenu."""

    def __init__(self, cle: str, titre: str, pastille: str, cochable: bool = True,
                 coche: bool = False, raison: str = '', parent=None):
        super().__init__(parent)
        self.cle, self.titre, self.raison = cle, titre, raison
        self.setObjectName('carteEnvoi')
        racine = QVBoxLayout(self)
        racine.setContentsMargins(12, 9, 12, 12)
        racine.setSpacing(6)
        entete = QHBoxLayout()
        entete.setSpacing(8)
        if cochable:
            self.case = QCheckBox(titre)
            self.case.setStyleSheet(StyleManager.TITRE_CARTE_ENVOI)
            self.case.setChecked(coche and not raison)
            self.case.setEnabled(not raison)
            self.case.toggled.connect(self.rafraichir)
            entete.addWidget(self.case)
        else:
            self.case = None
            etiquette = QLabel(titre)
            etiquette.setStyleSheet(StyleManager.TITRE_CARTE_ENVOI)
            entete.addWidget(etiquette)
        entete.addStretch(1)
        self.outils = QHBoxLayout()
        entete.addLayout(self.outils)
        self.pastille = _pastille(pastille)
        entete.addWidget(self.pastille)
        self.sort = QLabel()
        self.sort.setStyleSheet(StyleManager.SORT_BLOC)
        entete.addWidget(self.sort)
        racine.addLayout(entete)
        self.corps_widget = QWidget()
        self.corps_widget.setStyleSheet(StyleManager.TRANSPARENT)
        self.corps = QVBoxLayout(self.corps_widget)
        self.corps.setContentsMargins(24 if cochable else 0, 0, 0, 0)
        self.corps.setSpacing(6)
        racine.addWidget(self.corps_widget)
        self.envoye = False
        self.rafraichir()

    def choisie(self) -> bool:
        return bool(self.case is not None and self.case.isEnabled() and self.case.isChecked())

    def etat(self) -> str:
        if self.envoye:
            return 'envoye'
        if self.case is None:
            return 'fixe'
        return 'on' if self.choisie() else 'off'

    def rafraichir(self, *_):
        etat = self.etat()
        self.setStyleSheet(StyleManager.CARTES_ENVOI[etat])
        if etat == 'envoye':
            self.sort.setText("envoyé sur le site")
        elif etat == 'on':
            self.sort.setText("sera envoyé")
        elif etat == 'off':
            self.sort.setText(self.raison or "reste tel quel sur le site")
        else:
            self.sort.setText('')
        self.sort.setStyleSheet(StyleManager.SORT_BLOC_ENVOYE if etat == 'envoye' else StyleManager.SORT_BLOC)
        # Carte non envoyée : contenu estompé (toujours lisible et sélectionnable)
        if etat == 'off':
            effet = QGraphicsOpacityEffect(self.corps_widget)
            effet.setOpacity(0.55)
            self.corps_widget.setGraphicsEffect(effet)
        else:
            self.corps_widget.setGraphicsEffect(None)

    def marquer_envoyee(self):
        self.envoye = True
        if self.case is not None:
            self.case.setEnabled(False)
        self.pastille.setText(LIBELLES_PASTILLE['envoye'])
        self.pastille.setStyleSheet(StyleManager.PASTILLES_BLOC['envoye'])
        self.rafraichir()


class EnvoiFicheDialog(QDialog):
    """Cadre commun : en-tête, barre de résumé, cartes défilantes, pied (état + boutons)."""

    MODE = ''

    def __init__(self, parent, site, fiche, sous_titre: str):
        super().__init__(parent)
        self.site, self.fiche = site, fiche
        self.env = site.client.environnement
        self.cartes: List[CarteBloc] = []
        self.setObjectName('envoiFiche')
        self.setStyleSheet(StyleManager.FOND_ENVOI)
        self.setWindowTitle(f"Envoyer sur PrestaShop — {fiche.code}")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(980, 720)
        racine = QVBoxLayout(self)
        racine.setContentsMargins(0, 0, 0, 0)
        racine.setSpacing(0)
        racine.addWidget(self._entete(sous_titre))
        self.resume = QFrame()
        self.resume.setObjectName('resumeEnvoi')
        self.resume.setStyleSheet(StyleManager.RESUME_ENVOI)
        self.ligne_resume = QHBoxLayout(self.resume)
        self.ligne_resume.setContentsMargins(18, 8, 18, 8)
        self.ligne_resume.setSpacing(8)
        racine.addWidget(self.resume)
        self.zone = QScrollArea()
        self.zone.setWidgetResizable(True)
        self.zone.setFrameShape(QFrame.NoFrame)
        self.zone.setObjectName('defilementEnvoi')
        self.zone.setStyleSheet("QScrollArea#defilementEnvoi, QScrollArea#defilementEnvoi > QWidget > QWidget"
                                " { background: transparent; }")
        contenu = QWidget()
        self.liste = QVBoxLayout(contenu)
        self.liste.setContentsMargins(18, 14, 18, 14)
        self.liste.setSpacing(10)
        self.liste.addStretch(1)
        self.zone.setWidget(contenu)
        racine.addWidget(self.zone, 1)
        # Échange avec le site : barre animée au-dessus du pied (place gardée : rien ne saute)
        self.barre_traitement = QProgressBar()
        politique = self.barre_traitement.sizePolicy()
        politique.setRetainSizeWhenHidden(True)
        self.barre_traitement.setSizePolicy(politique)
        racine.addWidget(self.barre_traitement)
        racine.addWidget(self._pied())
        self.traitement = IndicateurTraitement(
            self, self.bouton, self.etat, self.barre_traitement,
            StyleManager.PRODUCTION_ACTION_BUTTON_EN_COURS if self.env == 'production'
            else StyleManager.PRIMARY_ACTION_BUTTON_EN_COURS)
        for touche in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(touche), self, activated=self._valider_clavier, context=Qt.WindowShortcut)

    # --- Cadre ------------------------------------------------------------------------------
    def _entete(self, sous_titre: str) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName('enteteEnvoi')
        cadre.setStyleSheet(StyleManager.ENTETE_ENVOI)
        ligne = QHBoxLayout(cadre)
        ligne.setContentsMargins(18, 12, 18, 12)
        ligne.setSpacing(10)
        bloc = QVBoxLayout()
        bloc.setSpacing(2)
        nom = QLabel(self.fiche.nom or self.fiche.code)
        nom.setStyleSheet(StyleManager.TITRE_FICHE_SITE.replace('18px', '15px'))
        nom.setWordWrap(True)
        self.sous_titre = QLabel(sous_titre)
        self.sous_titre.setStyleSheet(StyleManager.AIDE_CHAMP)
        bloc.addWidget(nom)
        bloc.addWidget(self.sous_titre)
        ligne.addLayout(bloc, 1)
        mode = QLabel(self.MODE)
        mode.setStyleSheet(StyleManager.PASTILLES_BLOC['mode'])
        env = QLabel(self.env.upper())
        env.setToolTip("Site sur lequel la fiche sera écrite")
        env.setStyleSheet(StyleManager.PASTILLES_ENVIRONNEMENT.get(self.env, StyleManager.PASTILLES_ENVIRONNEMENT['dev']))
        ligne.addWidget(mode, 0, Qt.AlignVCenter)
        ligne.addWidget(env, 0, Qt.AlignVCenter)
        return cadre

    def _pied(self) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName('piedEnvoi')
        cadre.setStyleSheet(StyleManager.PIED_ENVOI)
        ligne = QHBoxLayout(cadre)
        ligne.setContentsMargins(18, 10, 18, 10)
        ligne.setSpacing(10)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        self.etat.setTextFormat(Qt.RichText)
        self.etat.setStyleSheet(StyleManager.AIDE_CHAMP)
        ligne.addWidget(self.etat, 1)
        annuler = QPushButton("Annuler")
        annuler.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        annuler.clicked.connect(self.close)
        self.bouton_annuler = annuler
        self.bouton = QPushButton()
        self.bouton.setToolTip("⌘ Entrée")
        self.bouton.setStyleSheet(StyleManager.PRODUCTION_ACTION_BUTTON if self.env == 'production'
                                  else StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton.setEnabled(False)
        self.bouton.clicked.connect(self._valider)
        for b in (annuler, self.bouton):
            b.setAutoDefault(False)
            b.setDefault(False)
            ligne.addWidget(b, 0, Qt.AlignVCenter)
        return cadre

    def _signaler(self, texte: str, erreur: bool = False):
        self.etat.setText(texte)
        self.etat.setStyleSheet(StyleManager.ERREUR_CHAMP if erreur else StyleManager.AIDE_CHAMP)

    def _ajouter(self, widget: QWidget):
        self.liste.insertWidget(self.liste.count() - 1, widget)

    def _ajouter_carte(self, carte: CarteBloc) -> CarteBloc:
        self.cartes.append(carte)
        self._ajouter(carte)
        return carte

    def _compte(self, texte: str, cle: str = 'compte') -> QLabel:
        p = QLabel(texte)
        p.setStyleSheet(StyleManager.PASTILLES_BLOC[cle])
        self.ligne_resume.addWidget(p)
        return p

    def _avis(self, texte: str, neutre: bool = False) -> QLabel:
        avis = QLabel(texte)
        avis.setWordWrap(True)
        avis.setTextFormat(Qt.RichText)
        avis.setStyleSheet(StyleManager.AVIS_NEUTRE if neutre else StyleManager.AVIS_ENVOI)
        return avis

    def _demarrer(self, texte_bouton: str, message: str):
        """Échange avec le site : indicateur en marche, choix figés."""
        self._signaler('')
        self._figer(True)
        self.traitement.demarrer(texte_bouton, message)

    def _arreter(self):
        self.traitement.arreter()
        self._figer(False)

    def _figer(self, fige: bool):
        for carte in self.cartes:
            if carte.case is not None and not carte.raison and not carte.envoye:
                carte.case.setEnabled(not fige)

    def _valider_clavier(self):
        if self.bouton.isEnabled():
            self.bouton.click()

    def _valider(self):
        raise NotImplementedError

    # --- Contenus des cartes ----------------------------------------------------------------
    @staticmethod
    def _panneau(legende: str, style: str) -> Tuple[QWidget, TexteAjuste]:
        boite = QWidget()
        boite.setStyleSheet(StyleManager.TRANSPARENT)
        v = QVBoxLayout(boite)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        titre = QLabel(legende.upper())
        titre.setStyleSheet(StyleManager.LEGENDE_PANNEAU)
        texte = TexteAjuste(style)
        v.addWidget(titre)
        v.addWidget(texte)
        return boite, texte

    def _description(self, carte: CarteBloc, avant: Optional[str], apres: str):
        """Description rendue (avant / après côte à côte en mise à jour) ; « Code HTML »
        montre les balises. Les différences sont marquées mot à mot dans les deux vues."""
        ligne = QHBoxLayout()
        ligne.setSpacing(10)
        panneaux = []
        if avant is not None:
            boite, texte_avant = self._panneau("Sur le site", StyleManager.PANNEAU_AVANT)
            ligne.addWidget(boite, 1, Qt.AlignTop)
            panneaux.append(texte_avant)
            boite, texte_apres = self._panneau("Version de l'outil", StyleManager.PANNEAU_APRES)
            ligne.addWidget(boite, 1, Qt.AlignTop)
        else:
            texte_apres = TexteAjuste(StyleManager.PANNEAU_APRES)
            ligne.addWidget(texte_apres, 1)
        panneaux.append(texte_apres)
        carte.corps.addLayout(ligne)

        def afficher(code: bool):
            ajout, retrait = StyleManager.DIFF_AJOUT, StyleManager.DIFF_RETRAIT
            if avant is None:
                textes = [html.escape(apres) if code else apres]
            else:
                textes = list(cote_a_cote(avant, apres, ajout, retrait, rendu_html=not code))
            for zone, contenu in zip(panneaux, textes):
                zone.setHtml(f'<div style="{StyleManager.CODE_HTML_ENVOI}">{contenu}</div>' if code else contenu)

        groupe = QButtonGroup(carte)
        for i, (texte, code) in enumerate((("Aperçu", False), ("Code HTML", True))):
            b = QPushButton(texte)
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setAutoDefault(False)
            b.setStyleSheet(StyleManager.SEGMENTED_BUTTON)
            b.clicked.connect(lambda _=False, c=code: afficher(c))
            groupe.addButton(b)
            carte.outils.addWidget(b)
        carte.boutons_vue = groupe.buttons()
        carte.panneaux = panneaux
        afficher(False)

    def _metas(self, carte: CarteBloc, avant: Optional[str], apres: str):
        """Title et description, chacun sur sa ligne avec sa jauge de longueur Google."""
        grille = QGridLayout()
        grille.setHorizontalSpacing(10)
        grille.setVerticalSpacing(4)
        nouveaux = _metas(apres)
        anciens = _metas(avant) if avant is not None else (None, None)
        for i, (nom, cle) in enumerate((("Title", 'title'), ("Description", 'description'))):
            legende = QLabel(nom)
            legende.setStyleSheet(StyleManager.LIBELLE_CHAMP)
            texte = (html.escape(nouveaux[i]) if anciens[i] is None else
                     en_ligne(anciens[i], nouveaux[i], StyleManager.DIFF_AJOUT, StyleManager.DIFF_RETRAIT))
            jauge = JaugeLongueur(LONGUEURS_META[cle])
            jauge.regler(len(nouveaux[i]))
            grille.addWidget(legende, 2 * i, 0, Qt.AlignTop)
            grille.addWidget(_ligne(texte or "<i>vide</i>"), 2 * i, 1)
            grille.addWidget(jauge, 2 * i + 1, 1)
        grille.setColumnStretch(1, 1)
        carte.corps.addLayout(grille)

    def _caracteristiques(self, carte: CarteBloc, avant: Optional[str], apres: str, note: str = ''):
        """Une caractéristique par ligne (« Nom : valeurs »), avant et après confondus :
        ajout en vert, retrait en rouge."""
        def lire(texte):
            return dict(ligne.partition(' : ')[::2] for ligne in (texte or '').split('\n') if ligne)
        nouvelles = lire(apres)
        anciennes = nouvelles if avant is None else lire(avant)
        grille = QGridLayout()
        grille.setHorizontalSpacing(12)
        grille.setVerticalSpacing(4)
        for i, nom in enumerate(dict.fromkeys([*nouvelles, *anciennes])):
            legende = QLabel(nom)
            legende.setStyleSheet(StyleManager.LIBELLE_CHAMP)
            grille.addWidget(legende, i, 0, Qt.AlignTop)
            grille.addWidget(_ligne(en_ligne(anciennes.get(nom, ''), nouvelles.get(nom, ''),
                                             StyleManager.DIFF_AJOUT, StyleManager.DIFF_RETRAIT)), i, 1)
        grille.setColumnStretch(1, 1)
        carte.corps.addLayout(grille)
        if not (nouvelles or anciennes):
            carte.corps.addWidget(_ligne("<i>vide</i>"))
        if note:
            carte.corps.addWidget(self._avis(html.escape(note)))


class MiseAJourFicheDialog(EnvoiFicheDialog):
    """Fiche déjà en ligne : avant / après champ par champ ; seuls les champs cochés
    sont écrits, la fiche étant relue juste avant l'écriture."""

    MODE = "Mise à jour"

    def __init__(self, parent, site, id_produit: int, fiche, id_categorie: Optional[int],
                 historique=None, apres=None):
        """`apres(resume)` : appelée une fois la mise à jour faite (export CSV,
        historique et fermeture, src/ui/agora_fiche.py) ; sinon `historique(texte)`."""
        super().__init__(parent, site, fiche, f"{fiche.code} · produit n° {id_produit} · lecture de la fiche en ligne…")
        self.id_produit, self.id_categorie = id_produit, id_categorie
        self.historique, self.apres = historique, apres
        self.par_cle: Dict[str, CarteBloc] = {}
        self.tout = QPushButton("Tout cocher")
        self.rien = QPushButton("Tout décocher")
        for b, valeur in ((self.tout, True), (self.rien, False)):
            b.setStyleSheet(StyleManager.LIEN_ACTION)
            b.setAutoDefault(False)
            b.setEnabled(False)
            b.clicked.connect(lambda _=False, v=valeur: self._cocher_tout(v))
        self.bouton.setText("Mettre à jour")
        self._demarrer("Lecture…", "Lecture de la fiche en ligne…")
        from .agora_fiche import lancer_tache
        lancer_tache(lambda: site.comparer_fiche(id_produit, fiche), self._compare, self)

    def _raison(self, b) -> str:
        """Pourquoi un champ modifié ne peut pas partir ('' s'il peut)."""
        if b.cle == 'categorie' and not self.id_categorie:
            return "catégorie inconnue du site : celle du site est conservée"
        if b.cle == 'prix' and not getattr(self.fiche, 'prix_ht', None):
            return "prix vide dans l'outil : le prix du site est conservé"
        return ''

    def _contenu(self, carte: CarteBloc, b, identique: bool):
        avant = None if identique else b.avant
        if b.cle == 'description':
            self._description(carte, avant, b.apres)
        elif b.cle == 'metas':
            self._metas(carte, avant, b.apres)
        elif b.cle == 'caracteristiques':
            self._caracteristiques(carte, avant, b.apres, '' if identique else b.note)
        else:
            texte = (html.escape(b.apres) if identique else
                     en_ligne(b.avant, b.apres, StyleManager.DIFF_AJOUT, StyleManager.DIFF_RETRAIT))
            carte.corps.addWidget(_ligne(texte or "<i>vide</i>"))

    def _compare(self, blocs, erreur: str):
        self._arreter()
        if erreur:
            self.sous_titre.setText(f"{self.fiche.code} · produit n° {self.id_produit}")
            self._signaler(f"Fiche en ligne illisible : {html.escape(erreur)}", erreur=True)
            return
        self.sous_titre.setText(f"{self.fiche.code} · produit n° {self.id_produit} · fiche en ligne relue")
        modifies = [b for b in blocs if b.different]
        identiques = [b for b in blocs if not b.different]
        for b in modifies:
            raison = self._raison(b)
            # Contenu à envoyer différent du site : coché d'office (sauf s'il ne peut pas partir)
            carte = CarteBloc(b.cle, b.libelle, 'conserve' if raison else 'modifie', coche=True, raison=raison)
            carte.case.toggled.connect(self._maj_bouton)
            self._contenu(carte, b, identique=False)
            self.par_cle[b.cle] = self._ajouter_carte(carte)
        if identiques:
            self._groupe_identiques(identiques)
        self._ajouter(self._avis("Jamais modifiés par cette fenêtre : activation, adresse de la page, "
                                 "images, stock.", neutre=True))
        self._compte(f"<b>{len(modifies)}</b> champ{'s' if len(modifies) > 1 else ''} "
                     f"modifié{'s' if len(modifies) > 1 else ''}", 'compte_modifie' if modifies else 'compte')
        self._compte(f"<b>{len(identiques)}</b> identique{'s' if len(identiques) > 1 else ''}")
        self.ligne_resume.addStretch(1)
        self.ligne_resume.addWidget(self.tout)
        self.ligne_resume.addWidget(self.rien)
        self.tout.setEnabled(bool(modifies))
        self.rien.setEnabled(bool(modifies))
        self._maj_bouton()

    def _groupe_identiques(self, identiques):
        groupe = QFrame()
        groupe.setObjectName('groupeIdentiques')
        groupe.setStyleSheet(StyleManager.GROUPE_IDENTIQUES)
        ligne = QHBoxLayout(groupe)
        ligne.setContentsMargins(12, 8, 12, 8)
        ligne.addWidget(_pastille('identique'))

        def court(b):
            valeur = ' '.join((b.apres or '').split())
            if b.cle in ('description', 'metas', 'caracteristiques') or len(valeur) > 40:
                return html.escape(b.libelle)
            return f"{html.escape(b.libelle)} <span style='color:#495057'>{html.escape(valeur) or '—'}</span>"
        resume = QLabel(' · '.join(court(b) for b in identiques))
        resume.setWordWrap(True)
        resume.setStyleSheet(StyleManager.SORT_BLOC.replace('11px', '12px'))
        ligne.addWidget(resume, 1)
        voir = QPushButton("Afficher")
        voir.setStyleSheet(StyleManager.LIEN_ACTION)
        voir.setAutoDefault(False)
        ligne.addWidget(voir, 0, Qt.AlignVCenter)
        self._ajouter(groupe)
        detail = QWidget()
        detail.setStyleSheet(StyleManager.TRANSPARENT)
        v = QVBoxLayout(detail)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        for b in identiques:
            carte = CarteBloc(b.cle, b.libelle, 'identique', coche=False, raison="identique au site")
            self._contenu(carte, b, identique=True)
            v.addWidget(carte)
        detail.setVisible(False)
        self._ajouter(detail)
        self.groupe_identiques, self.detail_identiques, self.voir_identiques = groupe, detail, voir

        def basculer():
            detail.setVisible(not detail.isVisible())
            voir.setText("Masquer" if detail.isVisible() else "Afficher")
        voir.clicked.connect(basculer)

    def _cocher_tout(self, valeur: bool):
        for carte in self.par_cle.values():
            if carte.case.isEnabled():
                carte.case.setChecked(valeur)

    def _choisis(self) -> List[str]:
        return [cle for cle, carte in self.par_cle.items() if carte.choisie()]

    def _maj_bouton(self, *_):
        choisis = self._choisis()
        n = len(choisis)
        self.bouton.setEnabled(n > 0)
        self.bouton.setText(f"Mettre à jour {n} champ{'s' if n > 1 else ''} {_env_texte(self.env)}"
                            if n else "Mettre à jour")
        if n:
            noms = ', '.join(self.par_cle[c].titre for c in choisis)
            self._signaler(f"Seront envoyés : <b>{html.escape(noms)}</b>")
        elif self.par_cle:
            self._signaler("Aucun champ coché : rien ne sera envoyé.")
        else:
            self._signaler("La fiche en ligne est identique à celle de l'outil : rien à envoyer.")

    def _valider(self):
        blocs = self._choisis()
        if not blocs:
            return
        from .agora_fiche import lancer_tache
        self.tout.setEnabled(False)
        self.rien.setEnabled(False)
        self._demarrer("Mise à jour…", "Mise à jour de la fiche sur le site…")
        site, ident, fiche, cat = self.site, self.id_produit, self.fiche, self.id_categorie
        lancer_tache(lambda: site.mettre_a_jour_fiche(ident, fiche, blocs, cat), self._ecrit, self)

    def _ecrit(self, ecrits, erreur: str):
        self._arreter()
        if erreur:
            app_logger.warning(f"[Site] mise à jour du produit n° {self.id_produit} refusée : {erreur}")
            self._maj_bouton()
            self._signaler(f"Mise à jour refusée : {html.escape(erreur)}", erreur=True)
            self.tout.setEnabled(True)
            self.rien.setEnabled(True)
            return
        for cle in ecrits:
            if cle in self.par_cle:
                self.par_cle[cle].marquer_envoyee()
        for carte in self.par_cle.values():
            if carte.case is not None:
                carte.case.setEnabled(False)
        resume = ', '.join(self.par_cle[c].titre if c in self.par_cle else c for c in ecrits)
        self._signaler(f"Fiche n° {self.id_produit} ({self.env}) mise à jour : {html.escape(resume)}.")
        self.bouton.setText("Mise à jour faite")
        self.bouton.setEnabled(False)
        self.bouton_annuler.setText("Fermer")
        if self.apres is not None:
            self.apres(resume)
        elif self.historique is not None:
            self.historique(f"Fiche mise à jour sur PrestaShop ({self.env}) : {self.fiche.code}, "
                            f"produit n° {self.id_produit}\n==> {resume}")


class CreationFicheDialog(EnvoiFicheDialog):
    """Nouvelle fiche : récapitulatif de tout ce qui part, puis création (désactivée)."""

    MODE = "Création"

    def __init__(self, parent, site, fiche, classement: Dict[str, str], avec_cover: bool,
                 creer: Callable[[], None], note: str = ''):
        """`classement` : libellé → valeur (catégorie, fabricant, types, poids, EAN) ;
        `note` : valeurs de caractéristiques à ajouter au site ;
        `creer()` lance la création (src/ui/agora_fiche.py), qui répond par `refusee`
        ou `creee`."""
        super().__init__(parent, site, fiche, f"{fiche.code} · nouveau produit, absent du site")
        self.creer = creer
        f = fiche
        self._ajouter_carte(self._carte_simple('nom', "Nom", html.escape(f.nom)))
        sans_prix = not f.prix_ht
        prix = CarteBloc('prix', "Prix", 'sans_prix' if sans_prix else 'nouveau', cochable=False)
        prix.corps.addWidget(_ligne("0,00 € TTC" if sans_prix else html.escape(_euros_ttc(f.prix_ht))))
        if sans_prix:
            prix.corps.addWidget(self._avis("La fiche sera créée <b>sans prix</b>. Elle est créée désactivée : "
                                            "renseignez le prix avant de l'activer."))
        self._ajouter_carte(prix)
        description = CarteBloc('description', "Description", 'nouveau', cochable=False)
        self._description(description, None, f.description)
        self._ajouter_carte(description)
        metas = CarteBloc('metas', "Méta title et description", 'nouveau', cochable=False)
        self._metas(metas, None, f"{f.meta_title}\n{f.meta_description}")
        self._ajouter_carte(metas)
        self._ajouter_carte(self._carte_classement(classement))
        if note:
            self.cartes[-1].corps.addWidget(self._avis(html.escape(note)))
        self._ajouter(self._avis(
            "Créée <b>désactivée</b>, avec la cover par défaut. Le stock reste géré par Cogilog." if avec_cover else
            "Créée <b>désactivée</b>, <b>sans cover</b> (data/cover_par_defaut.jpg introuvable) : à ajouter dans "
            "le back-office. Le stock reste géré par Cogilog.", neutre=avec_cover))
        n = len(self.cartes)
        self._compte(f"<b>{n}</b> blocs envoyés")
        if sans_prix:
            self._compte("<b>1</b> à surveiller : sans prix", 'compte_alerte')
        self.ligne_resume.addStretch(1)
        self.bouton.setText(f"Créer {_env_texte(self.env)} (désactivée)")
        self.bouton.setEnabled(True)
        self._signaler("Tout est envoyé à la création · ⌘ Entrée pour valider")

    @staticmethod
    def _carte_simple(cle: str, titre: str, texte_html: str) -> CarteBloc:
        carte = CarteBloc(cle, titre, 'nouveau', cochable=False)
        carte.corps.addWidget(_ligne(texte_html or "<i>vide</i>"))
        return carte

    @staticmethod
    def _carte_classement(classement: Dict[str, str]) -> CarteBloc:
        carte = CarteBloc('classement', "Classement et caractéristiques", 'nouveau', cochable=False)
        grille = QGridLayout()
        grille.setHorizontalSpacing(12)
        grille.setVerticalSpacing(4)
        for i, (libelle, valeur) in enumerate(classement.items()):
            nom = QLabel(libelle)
            nom.setStyleSheet(StyleManager.LIBELLE_CHAMP)
            grille.addWidget(nom, i // 2, (i % 2) * 2)
            grille.addWidget(_ligne(html.escape(valeur) if valeur else
                                    "<span style='color:#adb5bd'>non renseigné</span>"), i // 2, (i % 2) * 2 + 1)
        grille.setColumnStretch(1, 1)
        grille.setColumnStretch(3, 1)
        carte.corps.addLayout(grille)
        return carte

    def _valider(self):
        self._demarrer("Création…", "Création de la fiche sur le site…")
        self.creer()

    def refusee(self, erreur: str):
        self._arreter()
        self.bouton.setEnabled(True)
        self._signaler(f"Fiche non créée : {html.escape(erreur)}", erreur=True)

    def creee(self, id_produit: int, erreur_cover: str = ''):
        self._arreter()
        for carte in self.cartes:
            carte.marquer_envoyee()
        self.sous_titre.setText(f"{self.fiche.code} · produit n° {id_produit} · créé désactivé")
        self.bouton.setText(f"Créée : n° {id_produit}")
        self.bouton.setEnabled(False)
        self.bouton_annuler.setText("Fermer")
        self._signaler(f"Fiche créée {_env_texte(self.env)}, produit n° {id_produit}"
                       + (f", sans cover : {html.escape(erreur_cover)}." if erreur_cover else "."))


__all__ = ['EnvoiFicheDialog', 'MiseAJourFicheDialog', 'CreationFicheDialog', 'CarteBloc']
