"""
Fenêtre « Compatibilités EveryParts » (menu Site) : ce qu'il y a dans la file d'attente,
l'envoi par l'API (src/utils/everyparts/), le quota du mois et le référentiel des modèles.

- En-tête : quatre tuiles, une par état de la file, qui servent d'onglets :
  « Prêtes à partir » (fiches importées par EveryParts, ou reprises du site),
  « Après l'import de cette nuit » (fiches ajoutées depuis minuit), « Envoyées »
  (dont celles à la réponse coupée, à confirmer dans le panel) et « Refusées » ;
  à droite, la jauge du quota du mois.
- Corps : les fiches de l'onglet, et le détail de la fiche choisie (état expliqué,
  actions, répartition par marque, liste complète des modèles).
- Pied : le référentiel (mise à jour, chargement complet et export SQL dans « Plus… »),
  le résumé de l'envoi (appels, durée) et « Envoyer ».

Un modèle refusé par EveryParts (« inconnu ») repart, comme à la création d'une fiche,
dans le CSV EveryParts habituel : sa ligne d'appareil a été gardée à la mise en file.

Non bloquant : show() + callbacks, jamais exec_() ; chargements et envoi dans un thread
sans parent, gardé par le module : la fenêtre peut se fermer pendant un chargement complet,
une fenêtre rouverte le retrouve.
"""

import os
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional

from PyQt5.QtCore import (QAbstractTableModel, QItemSelectionModel, QModelIndex, QSortFilterProxyModel, Qt, QThread, QTimer, QUrl,
                          pyqtSignal)
from PyQt5.QtGui import QColor, QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QShortcut, QSplitter, QStackedWidget, QTableView,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from src.core.logger import app_logger
from src.utils.boites import choisir_fichier_a_ouvrir
from src.utils.everyparts.base import (ATTENTE, ENVOYEE, MODELE_INCONNU, PREFIXE_COUPEE, REFUSEES,
                                       REQUETE_EXPORT, REPRISE, BaseEveryParts)
from src.utils.everyparts.client import (TAILLE_LOT, URL_PAR_DEFAUT, ConfigAbsente, lire_config,
                                         quota_configure)
from src.utils.everyparts.envoi import (RESERVE, a_envoyer, appels_estimes, attente_estimee, client_compte,
                                        a_verifier, debut_du_jour, envoyer_file, verifier_envois)
from src.utils.everyparts.referentiel import (QuotaInsuffisant, appels_chargement_complet,
                                              charger_complet, maj_recente, mettre_a_jour)
from .everyparts_suivi import ENVOI, EXPORT, REFERENTIEL, VERIFICATION, duree as _duree, suivi
from .menu_contextuel import Entree, ouvrir_menu, position_globale
from .style_manager import StyleManager
from src.utils.pluriel import accorder, forme

PRETS, NUIT, ENVOYEES, REFUS = 'prets', 'nuit', 'envoyees', 'refusees'
ONGLETS = (PRETS, NUIT, ENVOYEES, REFUS)
_TITRES = {PRETS: "Prêtes à partir", NUIT: "Après l'import de cette nuit", ENVOYEES: "Envoyées",
           REFUS: "Refusées"}
_EXPLICATIONS = {
    PRETS: "EveryParts connaît ces produits (importés la nuit dernière, ou repris du site) : leurs "
           "compatibilités peuvent partir. Les fiches passent avant le rattrapage, qui garde "
           f"{RESERVE} appels de réserve pour les fiches du mois.",
    NUIT: "EveryParts importe les produits de PrestaShop chaque nuit à minuit. Ces fiches, ajoutées "
          "depuis, ne lui sont pas encore connues : elles partiront demain, ou tout de suite par une "
          "synchro forcée (1 appel de plus par fiche).",
    ENVOYEES: "« À confirmer » : EveryParts a mis plus de 100 s à enregistrer le lot, la réponse a été "
              "coupée mais l'enregistrement s'est poursuivi. L'outil le relit chez EveryParts 10 minutes "
              "après (à l'ouverture de cette fenêtre, ou avant l'envoi suivant) : présentes, les "
              "compatibilités sont confirmées ; absentes, elles repartent. « Vérifier » "
              "le fait tout de suite.",
    REFUS: "Modèles qu'EveryParts ne connaît plus (supprimés chez lui depuis la lecture du référentiel) : "
           "leurs appareils partent dans le CSV EveryParts habituel, pour un import manuel. "
           "Le reste de la fiche est parti.",
}
_STATUTS_ONGLET = {PRETS: (ATTENTE,), NUIT: (ATTENTE,), ENVOYEES: (ENVOYEE,), REFUS: REFUSEES}
_COLONNES = ("Fiche", "Libellé", "Compatibilités", "Date", "État")
MARQUES_AFFICHEES = 6
GROS_ENVOI = 5 * TAILLE_LOT          # au-delà, l'attente est signalée dans le détail

_TACHES = set()
_CHARGEMENT = {'tache': None, 'dernier': (0, 0, ''), 'arret': None}   # chargement complet en cours


class _Tache(QThread):
    progression = pyqtSignal(int, int, str)
    lot = pyqtSignal(int)                    # un lot part : son attente s'affiche
    termine = pyqtSignal(object, str)

    def __init__(self, fonction: Callable):
        super().__init__()
        self.fonction = fonction

    def run(self):
        try:
            def avancer(i, n, t):
                self.progression.emit(i, n, t)
            avancer.lot = self.lot.emit          # appelé juste avant l'envoi d'un lot
            self.termine.emit(self.fonction(avancer), '')
        except QuotaInsuffisant as e:
            self.termine.emit(None, str(e))
        except Exception as e:
            app_logger.error(f"[EveryParts] {type(e).__name__} : {e}", exc_info=True)
            self.termine.emit(None, f"{type(e).__name__} : {e}")


def _date(texte: str) -> str:
    """« 2026-12-10 12:52:03 » → « 10/12/2026 12:52 »."""
    if len(texte or '') < 16:
        return texte or ''
    return f"{texte[8:10]}/{texte[5:7]}/{texte[:4]} {texte[11:16]}"


def _date_courte(texte: str) -> str:
    """« 2026-12-10 12:52:03 » → « 10/12 à 12:52 »."""
    if len(texte or '') < 16:
        return texte or ''
    return f"{texte[8:10]}/{texte[5:7]} à {texte[11:16]}"


def _nombre(n: int) -> str:
    return f"{n:,}".replace(',', ' ')


def duree_envoi(nb_compats: int) -> float:
    """Attente prévue pour envoyer nb compatibilités, lot par lot."""
    return sum(attente_estimee(min(TAILLE_LOT, nb_compats - debut))
               for debut in range(0, max(0, nb_compats), TAILLE_LOT))


def _vivant(widget) -> bool:
    from PyQt5 import sip
    return widget is not None and not sip.isdeleted(widget)


def classer(produits: List[Dict], maintenant: Optional[datetime] = None) -> Dict[str, List[Dict]]:
    """Fiches de chaque onglet (une fiche peut être dans plusieurs : en partie envoyée,
    en partie refusée…). Même règle que `a_envoyer` : prête si reprise ou ajoutée avant minuit."""
    minuit = debut_du_jour(maintenant).strftime('%Y-%m-%d %H:%M:%S')
    onglets = {o: [] for o in ONGLETS}
    for p in produits:
        if p['attente']:
            onglets[PRETS if p['origine'] == REPRISE or p['ajoute_le'] < minuit else NUIT].append(p)
        if p['envoyees']:
            onglets[ENVOYEES].append(p)
        if p['refusees']:
            onglets[REFUS].append(p)
    for o, cle in ((PRETS, 'ajoute_le'), (NUIT, 'ajoute_le'), (ENVOYEES, 'envoye_le'), (REFUS, 'refuse_le')):
        onglets[o].sort(key=lambda p: p.get(cle) or '', reverse=True)
    return onglets


def nb_onglet(onglet: str, p: Dict) -> int:
    """Compatibilités d'une fiche comptées dans l'onglet."""
    return p['attente'] if onglet in (PRETS, NUIT) else p['envoyees'] if onglet == ENVOYEES else p['refusees']


def etat_fiche(onglet: str, p: Dict) -> str:
    """Clé de pastille et d'encadré de la fiche dans l'onglet."""
    if onglet == ENVOYEES and p.get('a_confirmer'):
        return 'a_confirmer'
    return onglet


def libelle_depuis_base(db, p: Dict) -> str:
    """Libellé d'une fiche mise en file avant qu'il ne soit gardé : la pièce du produit
    repris du site, sinon la référence la plus longue qui termine le code produit
    (code = préfixe fournisseur + référence de la pièce)."""
    try:
        rows = db.execute_query(
            "SELECT p.description FROM produits_site s JOIN pieces p ON p.ref_piece = s.ref_piece "
            "WHERE s.id_product = ? AND COALESCE(p.description, '') != '' LIMIT 1", [int(p['id_product'])])
        if rows:
            return rows[0][0]
        code = (p.get('code') or '').strip()
        suffixes = [code[i:] for i in range(len(code)) if len(code) - i >= 5]
        # Référence enregistrée avec ses zéros de tête (00778368 pour GAU778368)
        suffixes += ['0' * k + x for x in list(suffixes) if x.isdigit() for k in (1, 2)]
        if not suffixes:
            return ''
        rows = db.execute_query(
            f"SELECT ref_piece, description FROM pieces WHERE ref_piece IN ({','.join('?' * len(suffixes))}) "
            "AND COALESCE(description, '') != ''", suffixes)
        return max(rows, key=lambda r: len(r[0]))[1] if rows else ''
    except Exception as e:
        app_logger.debug(f"[EveryParts] libellé de {p.get('code')} introuvable : {e}")
        return ''


def copier(valeurs: List[str]) -> str:
    """Copie les valeurs (une par ligne, sans doublon ni vide) ; renvoie le message à afficher."""
    valeurs = [v for v in dict.fromkeys(str(v).strip() for v in valeurs) if v]
    if not valeurs:
        return ''
    QApplication.clipboard().setText('\n'.join(valeurs))
    return f"Copié : {valeurs[0]}" if len(valeurs) == 1 else f"{len(valeurs)} valeurs copiées (une par ligne)"


def brancher_copie(vue, menu: Callable[[], List[tuple]], copier_defaut: Callable[[], None]):
    """Cmd+C sur la vue (valeur par défaut) et clic droit : les autres valeurs à copier.
    `menu()` donne les entrées (libellé, fonction)."""
    raccourci = QShortcut(QKeySequence.Copy, vue)
    raccourci.setContext(Qt.WidgetShortcut)
    raccourci.activated.connect(copier_defaut)
    vue.setContextMenuPolicy(Qt.CustomContextMenu)

    def _ouvrir(position):
        entrees = menu()
        if not entrees:
            return
        # Première entrée : rappel de la touche, déclenchée par la vue
        ouvrir_menu(vue, [[Entree(libelle, fonction, raccourci=QKeySequence.Copy if i == 0 else None)
                           for i, (libelle, fonction) in enumerate(entrees)]],
                    position_globale(vue, position))
    vue.customContextMenuRequested.connect(_ouvrir)
    return raccourci


# --- Liste complète des modèles d'une fiche --------------------------------------------------
class _ModeleListe(QAbstractTableModel):
    ENTETES = ("Marque", "Type", "Référence", "Nom commercial", "N° EveryParts", "État")

    def __init__(self, lignes: List[Dict]):
        super().__init__()
        self.lignes = lignes

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.lignes)

    def columnCount(self, parent=QModelIndex()):
        return len(self.ENTETES)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.ENTETES[section]
        return None

    @staticmethod
    def etat(m: Dict) -> str:
        if m['statut'] == ATTENTE:
            return "En attente"
        if m['statut'] == ENVOYEE:
            if m['message'].startswith(PREFIXE_COUPEE):
                return "Confirmée" if m['confirme_le'] else "À confirmer"
            return "Envoyée"
        return "Refusée" if m['statut'] == MODELE_INCONNU else "Erreur"

    def data(self, index, role=Qt.DisplayRole):
        m = self.lignes[index.row()]
        if role == Qt.DisplayRole:
            return (m['constructeur'], m['type'], m['reference'], m['commercial'], str(m['id_modele']),
                    self.etat(m))[index.column()]
        if role == Qt.ToolTipRole and m['message']:
            return m['message']
        return None


class ListeModelesDialog(QDialog):
    """Compatibilités d'une fiche, modèle par modèle, avec un filtre (non modale)."""

    def __init__(self, parent, base: BaseEveryParts, produit: Dict, filtre: str = ''):
        super().__init__(parent)
        self.setWindowTitle(f"Modèles EveryParts de {produit['code']}")
        self.resize(820, 560)
        l = QVBoxLayout(self)
        self.modele = _ModeleListe(base.modeles_du_produit(produit['id_product']))
        titre = QLabel(f"<b>{produit.get('libelle') or produit['code']}</b> · {produit['code']} · "
                       f"{accorder(len(self.modele.lignes), 'compatibilité', affiche=_nombre(len(self.modele.lignes)))}")
        l.addWidget(titre)
        self.filtre = QLineEdit(filtre)
        self.filtre.setPlaceholderText("Filtrer : marque, type, référence, nom commercial, n°, état…")
        self.filtre.setClearButtonEnabled(True)
        l.addWidget(self.filtre)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.modele)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.vue = QTableView()
        self.vue.setModel(self.proxy)
        self.vue.setSortingEnabled(True)
        self.vue.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.vue.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.vue.verticalHeader().setVisible(False)
        self.vue.horizontalHeader().setStretchLastSection(True)
        self.vue.setColumnWidth(0, 150)
        self.vue.setColumnWidth(1, 120)
        self.vue.setColumnWidth(2, 170)
        self.vue.setColumnWidth(3, 170)
        StyleManager.appliquer_selection_tableau(self.vue)
        l.addWidget(self.vue, 1)
        self._copie = brancher_copie(self.vue, self._entrees_copie, lambda: self.copier_colonne(2))
        self.compte = QLabel()
        self.compte.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        self.message = QLabel("Cmd+C copie les références sélectionnées, clic droit pour le reste")
        self.message.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        pied = QHBoxLayout()
        pied.addWidget(self.compte)
        pied.addWidget(self.message, 1)
        fermer = QPushButton("Fermer")
        fermer.clicked.connect(self.close)
        pied.addWidget(fermer)
        l.addLayout(pied)
        self.filtre.textChanged.connect(self._filtrer)
        self._filtrer(filtre)

    def selection(self) -> List[Dict]:
        lignes = sorted({i.row() for i in self.vue.selectionModel().selectedIndexes()})
        return [self.modele.lignes[self.proxy.mapToSource(self.proxy.index(i, 0)).row()] for i in lignes]

    def _entrees_copie(self):
        if not self.selection():
            return []
        return [("Copier la référence", lambda: self.copier_colonne(2)),
                ("Copier le nom commercial", lambda: self.copier_colonne(3)),
                ("Copier le n° EveryParts", lambda: self.copier_colonne(4)),
                ("Copier les lignes (marque, type, réf., nom, n°)", lambda: self.copier_colonne(None))]

    def copier_colonne(self, colonne: Optional[int]):
        """Valeur d'une colonne des modèles sélectionnés ; None : la ligne entière (tabulations)."""
        cles = ('constructeur', 'type', 'reference', 'commercial', 'id_modele')
        valeurs = [str(m[cles[colonne]]) if colonne is not None
                   else '\t'.join(str(m[c]) for c in cles) for m in self.selection()]
        message = copier(valeurs)
        if message:
            self.message.setText(message)

    def _filtrer(self, texte: str):
        self.proxy.setFilterFixedString(texte.strip())
        n, total = self.proxy.rowCount(), self.modele.rowCount()
        self.compte.setText(f"{_nombre(n)} sur {_nombre(total)}" if n != total
                            else accorder(total, 'modèle', affiche=_nombre(total)))


# --- Fenêtre principale ------------------------------------------------------------------
class _Tuile(QPushButton):
    """Tuile-onglet de l'en-tête : titre, nombre de compatibilités, détail."""

    def __init__(self, onglet: str):
        super().__init__()
        self.onglet = onglet
        couleur = StyleManager.COULEURS_ONGLETS_EP[onglet]
        self.setCheckable(True)
        self.setStyleSheet(StyleManager.tuile_everyparts(couleur))
        self.setMinimumSize(170, 74)
        self.setCursor(Qt.PointingHandCursor)
        l = QVBoxLayout(self)
        l.setContentsMargins(12, 8, 12, 8)
        l.setSpacing(1)
        self.titre = QLabel(_TITRES[onglet].upper())
        self.titre.setStyleSheet(f"{StyleManager.EN_TETE_TUILE_EP} color: {couleur};")
        self.chiffre = QLabel()
        self.chiffre.setStyleSheet(StyleManager.CHIFFRE_TUILE_EP)
        self.sous = QLabel()
        self.sous.setStyleSheet(StyleManager.SOUS_TUILE_EP)
        for w in (self.titre, self.chiffre, self.sous):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            l.addWidget(w)

    def afficher(self, nb: int, sous: str):
        self.chiffre.setText(_nombre(nb))
        self.sous.setText(sous)
        self.setAccessibleName(f"{_TITRES[self.onglet]} : {_nombre(nb)} compatibilités, {sous}")


class EveryPartsDialog(QDialog):
    """File d'attente, envoi, quota et référentiel des compatibilités EveryParts."""

    def __init__(self, main_window=None, base: Optional[BaseEveryParts] = None):
        super().__init__(main_window)
        self.main_window = main_window
        self.base = base or BaseEveryParts()
        self.produits: List[dict] = []           # toutes les fiches de la file
        self.lignes: List[dict] = []             # fiches de l'onglet affiché
        self.onglets: Dict[str, List[dict]] = {o: [] for o in ONGLETS}
        self.onglet: Optional[str] = None
        self._listes = []                        # listes complètes ouvertes (gardées en vie)
        self._confirmer_complet = False
        self.jeton, self.quota = False, quota_configure()
        self.setWindowTitle("Compatibilités EveryParts")
        self.resize(1180, 760)
        self._construire()
        self.charger()
        self._rattacher_chargement()
        self._rattacher_tache()
        QTimer.singleShot(0, self._verifier_a_l_ouverture)

    # --- Construction -----------------------------------------------------------------
    def _construire(self):
        l = QVBoxLayout(self)
        l.setSpacing(8)

        # En-tête : quatre tuiles-onglets, puis la jauge du quota
        entete = QHBoxLayout()
        entete.setSpacing(10)
        self.groupe = QButtonGroup(self)
        self.groupe.setExclusive(True)
        self.tuiles: Dict[str, _Tuile] = {}
        for onglet in ONGLETS:
            tuile = _Tuile(onglet)
            tuile.clicked.connect(lambda _=False, o=onglet: self.choisir_onglet(o))
            self.groupe.addButton(tuile)
            self.tuiles[onglet] = tuile
            entete.addWidget(tuile, 1)
        quota = QFrame()
        quota.setObjectName("quotaEveryParts")
        quota.setStyleSheet("QFrame#quotaEveryParts { background: #f8f9fa; border-radius: 8px; }")
        quota.setFixedWidth(200)
        lq = QVBoxLayout(quota)
        lq.setContentsMargins(12, 8, 12, 8)
        lq.setSpacing(3)
        self.titre_quota = QLabel()
        self.titre_quota.setStyleSheet(f"{StyleManager.EN_TETE_TUILE_EP} color: #6c757d;")
        self.restants_quota = QLabel()
        self.jauge = QProgressBar()
        self.jauge.setTextVisible(False)
        self.jauge.setFixedHeight(6)
        self.texte_quota = QLabel()
        self.texte_quota.setWordWrap(True)
        for w in (self.titre_quota, self.restants_quota, self.jauge, self.texte_quota):
            lq.addWidget(w)
        entete.addWidget(quota)
        l.addLayout(entete)

        self.explication = QLabel()
        self.explication.setWordWrap(True)
        self.explication.setStyleSheet(StyleManager.EXPLICATION_EP)
        l.addWidget(self.explication)

        # Corps : les fiches de l'onglet | le détail de la fiche choisie
        separateur = QSplitter(Qt.Horizontal)
        separateur.setChildrenCollapsible(False)
        self.table = QTableWidget(0, len(_COLONNES))
        self.table.setHorizontalHeaderLabels(_COLONNES)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        entetes = self.table.horizontalHeader()
        for col in range(len(_COLONNES)):
            entetes.setSectionResizeMode(col, QHeaderView.Stretch if col == 1 else QHeaderView.ResizeToContents)
        StyleManager.appliquer_selection_tableau(self.table)
        self.table.itemSelectionChanged.connect(self._selection_changee)
        self._copie = brancher_copie(self.table, self._entrees_copie, lambda: self.copier('code'))
        self.vide = QLabel()
        self.vide.setAlignment(Qt.AlignCenter)
        self.vide.setWordWrap(True)
        self.vide.setStyleSheet("color: #6c757d; font-size: 13px; padding: 40px;")
        self.pile_liste = QStackedWidget()
        self.pile_liste.addWidget(self.table)
        self.pile_liste.addWidget(self.vide)
        separateur.addWidget(self.pile_liste)
        separateur.addWidget(self._construire_detail())
        separateur.setStretchFactor(0, 3)
        separateur.setStretchFactor(1, 2)
        separateur.setSizes([700, 440])
        l.addWidget(separateur, 1)

        # Messages et progression des opérations
        self.barre = QProgressBar()             # style global : bleu, bien visible pendant l'envoi
        self.barre.setVisible(False)
        l.addWidget(self.barre)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        l.addWidget(self.etat)

        # Pied : référentiel à gauche, envoi à droite
        pied = QHBoxLayout()
        pied.setSpacing(8)
        self.point_referentiel = QLabel()
        self.point_referentiel.setFixedSize(9, 9)
        pied.addWidget(self.point_referentiel)
        self.texte_referentiel = QLabel()
        self.texte_referentiel.setStyleSheet("font-size: 11px; color: #495057;")
        pied.addWidget(self.texte_referentiel)
        self.bouton_maj = QPushButton("Mettre à jour")
        self.bouton_maj.setToolTip("Lit dans l'API les modèles créés depuis la dernière lecture "
                                   "(1 appel en général ; fait aussi avant chaque envoi)")
        self.bouton_maj.clicked.connect(self.mettre_a_jour)
        self.bouton_plus = QPushButton("Plus…")
        self.bouton_plus.setAccessibleName("Autres actions du référentiel")
        menu = QMenu(self.bouton_plus)
        self.action_complet = menu.addAction("Chargement complet…", self.chargement_complet)
        menu.addSeparator()
        menu.addAction("Copier la requête SQL (secours)", self.copier_requete)
        menu.addAction("Charger un export SQL… (secours)", self.choisir_export)
        self.menu_plus = menu                      # ouvert sous le bouton, sans flèche de menu
        self.bouton_plus.clicked.connect(
            lambda: menu.popup(self.bouton_plus.mapToGlobal(self.bouton_plus.rect().bottomLeft())))
        # Second temps du chargement complet (coût affiché), et son arrêt pendant qu'il tourne
        self.bouton_complet = QPushButton("Chargement complet…")
        self.bouton_complet.clicked.connect(self.chargement_complet)
        self.bouton_complet.setVisible(False)
        self.bouton_arreter = QPushButton("Interrompre")
        self.bouton_arreter.setToolTip("Arrête le chargement après la page en cours ; il reprendra là")
        self.bouton_arreter.clicked.connect(self.interrompre)
        self.bouton_arreter.setVisible(False)
        for b in (self.bouton_maj, self.bouton_plus, self.bouton_complet, self.bouton_arreter):
            b.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
            pied.addWidget(b)
        pied.addStretch(1)
        self.resume = QLabel()
        self.resume.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.resume.setStyleSheet("font-size: 11px; color: #495057;")
        pied.addWidget(self.resume)
        fermer = QPushButton("Fermer")
        fermer.setAutoDefault(False)
        fermer.clicked.connect(self.close)
        self.bouton_envoyer = QPushButton("Envoyer")
        self.bouton_envoyer.setToolTip("Fiches importées par EveryParts, et fiches reprises du site")
        self.bouton_envoyer.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton_envoyer.clicked.connect(lambda: self.envoyer(forcer=False))
        pied.addWidget(fermer)
        pied.addWidget(self.bouton_envoyer)
        l.addLayout(pied)

    def _construire_detail(self) -> QWidget:
        panneau = QWidget()
        panneau.setObjectName("detailEveryParts")
        panneau.setStyleSheet(StyleManager.PANNEAU_DETAIL_EP)
        panneau.setMinimumWidth(380)
        self.pile_detail = QStackedWidget(panneau)
        externe = QVBoxLayout(panneau)
        externe.setContentsMargins(0, 0, 0, 0)
        externe.addWidget(self.pile_detail)
        rien = QLabel("Choisissez une fiche pour voir ce qu'elle contient.")
        rien.setAlignment(Qt.AlignCenter)
        rien.setStyleSheet("color: #6c757d; font-size: 12px;")
        self.pile_detail.addWidget(rien)

        contenu = QWidget()
        l = QVBoxLayout(contenu)
        l.setContentsMargins(14, 10, 14, 10)
        l.setSpacing(10)
        self.detail_origine = QLabel()
        self.detail_origine.setStyleSheet("font-size: 11px; color: #6c757d;")
        self.detail_titre = QLabel()
        self.detail_titre.setWordWrap(True)
        self.detail_titre.setStyleSheet("font-size: 16px; font-weight: 700; color: #212529;")
        self.detail_sous = QLabel()
        self.detail_sous.setWordWrap(True)
        self.detail_sous.setStyleSheet("font-size: 12px; color: #495057;")
        self.detail_sous.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.bouton_copier = QPushButton("Copier le code")
        self.bouton_copier.setToolTip("Code produit de la fiche, pour la retrouver dans le panel EveryParts "
                                      "(dans la liste : Cmd+C, clic droit pour le n° de produit ou le libellé)")
        self.bouton_copier.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        self.bouton_copier.clicked.connect(lambda: self.copier('code'))
        ligne_code = QHBoxLayout()
        ligne_code.addWidget(self.detail_sous, 1)
        ligne_code.addWidget(self.bouton_copier)
        entete = QVBoxLayout()
        entete.setSpacing(1)
        entete.addWidget(self.detail_origine)
        entete.addWidget(self.detail_titre)
        entete.addLayout(ligne_code)
        l.addLayout(entete)
        self.detail_etat = QLabel()
        self.detail_etat.setWordWrap(True)
        self.detail_etat.setTextFormat(Qt.RichText)
        l.addWidget(self.detail_etat)
        self.detail_gros = QLabel()
        self.detail_gros.setWordWrap(True)
        self.detail_gros.setTextFormat(Qt.RichText)
        self.detail_gros.setStyleSheet(StyleManager.encadre_everyparts('a_confirmer'))
        l.addWidget(self.detail_gros)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.bouton_forcer = QPushButton("Envoyer maintenant (synchro forcée)")
        self.bouton_forcer.setToolTip("Pour la sélection, même ajoutée aujourd'hui : EveryParts relit le "
                                      "produit dans PrestaShop (1 appel de plus par fiche), puis l'envoi suit")
        self.bouton_forcer.clicked.connect(lambda: self.envoyer(forcer=True))
        self.bouton_confirmer = QPushButton("Marquer comme confirmée")
        self.bouton_confirmer.setToolTip("Vérifié dans le panel EveryParts : les compatibilités à la réponse "
                                         "coupée de la sélection ne sont plus « à confirmer »")
        self.bouton_confirmer.clicked.connect(self.confirmer)
        self.bouton_verifier = QPushButton("Vérifier")
        self.bouton_verifier.setToolTip("Relit chez EveryParts les compatibilités à la réponse coupée de la "
                                        "sélection (1 appel par fiche) : présentes, elles sont confirmées ; "
                                        "absentes, elles repartent en file")
        self.bouton_verifier.clicked.connect(lambda: self.verifier([p['id_product'] for p in self.selection()
                                                                    if p['a_confirmer']]))
        self.bouton_panel = QPushButton("Ouvrir le panel EveryParts")
        self.bouton_panel.clicked.connect(self.ouvrir_panel)
        self.bouton_csv = QPushButton("Générer le CSV")
        self.bouton_csv.setToolTip("Appareils des modèles refusés de la sélection, dans le CSV EveryParts "
                                   "habituel (dossier d'export), pour un import manuel")
        self.bouton_csv.clicked.connect(self.generer_csv)
        self.bouton_remettre = QPushButton("Remettre en file")
        self.bouton_remettre.setToolTip("Compatibilités en erreur de la sélection repassées en attente")
        self.bouton_remettre.clicked.connect(self.remettre)
        self.bouton_retirer = QPushButton("Retirer de la file")
        self.bouton_retirer.setToolTip("Retire de la file ce qui n'est pas encore envoyé pour la sélection")
        self.bouton_retirer.clicked.connect(self.retirer)
        for b in (self.bouton_forcer, self.bouton_verifier, self.bouton_confirmer, self.bouton_panel, self.bouton_csv,
                  self.bouton_remettre):
            b.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
            actions.addWidget(b)
        self.bouton_retirer.setStyleSheet(StyleManager.DANGER_COMPACT_BUTTON)
        actions.addWidget(self.bouton_retirer)
        actions.addStretch(1)
        l.addLayout(actions)

        titre_marques = QHBoxLayout()
        lbl = QLabel("Modèles EveryParts concernés")
        lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #212529;")
        self.nb_marques = QLabel()
        self.nb_marques.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        titre_marques.addWidget(lbl)
        titre_marques.addStretch(1)
        titre_marques.addWidget(self.nb_marques)
        l.addLayout(titre_marques)
        self.grille_marques = QGridLayout()
        self.grille_marques.setHorizontalSpacing(8)
        self.grille_marques.setVerticalSpacing(5)
        self.grille_marques.setColumnStretch(1, 1)
        self._lignes_marques = []
        for i in range(MARQUES_AFFICHEES):
            nom, barre, nb = QLabel(), QProgressBar(), QLabel()
            nom.setStyleSheet("font-size: 12px;")
            nom.setFixedWidth(150)
            barre.setTextVisible(False)
            barre.setFixedHeight(8)
            barre.setStyleSheet(StyleManager.BARRE_REPARTITION_EP)
            nb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            nb.setStyleSheet("font-size: 12px; color: #495057;")
            nb.setMinimumWidth(52)
            for col, w in enumerate((nom, barre, nb)):
                self.grille_marques.addWidget(w, i, col)
            self._lignes_marques.append((nom, barre, nb))
        l.addLayout(self.grille_marques)
        self.autres_marques = QLabel()
        self.autres_marques.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        l.addWidget(self.autres_marques)

        recherche = QHBoxLayout()
        self.champ_modele = QLineEdit()
        self.champ_modele.setPlaceholderText("Chercher un modèle (marque, réf., nom commercial)…")
        self.champ_modele.setClearButtonEnabled(True)
        self.champ_modele.returnPressed.connect(self.liste_complete)
        self.bouton_liste = QPushButton("Liste complète…")
        self.bouton_liste.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        self.bouton_liste.clicked.connect(self.liste_complete)
        recherche.addWidget(self.champ_modele, 1)
        recherche.addWidget(self.bouton_liste)
        l.addLayout(recherche)
        l.addStretch(1)
        self.pile_detail.addWidget(contenu)
        return panneau

    # --- Affichage ----------------------------------------------------------------------
    def charger(self):
        self._maj_referentiel()
        self.produits = self.base.produits_en_file()
        self._completer_libelles()
        self.onglets = classer(self.produits)
        if self.onglet is None:                  # à l'ouverture : le premier onglet utile
            self.onglet = next((o for o in (PRETS, NUIT, REFUS) if self.onglets[o]), ENVOYEES)
        self._maj_quota()
        self._maj_tuiles()
        self._afficher_onglet()

    def _completer_libelles(self):
        """Fiches mises en file avant que le libellé soit gardé : retrouvé une fois, puis gardé."""
        db = getattr(self.main_window, 'db_manager', None)
        if db is None:
            return
        for p in self.produits:
            if not p['libelle']:
                libelle = libelle_depuis_base(db, p)
                if libelle:
                    p['libelle'] = libelle
                    self.base.definir_libelle(p['id_product'], libelle)

    def _maj_tuiles(self):
        o = self.onglets
        nb = {k: sum(nb_onglet(k, p) for p in o[k]) for k in ONGLETS}
        a_confirmer = sum(p['a_confirmer'] for p in o[ENVOYEES])
        sans_csv = sum(p['sans_csv'] for p in o[REFUS])
        sous = {
            PRETS: (f"{accorder(len(o[PRETS]), 'fiche')} · environ "
                    f"{accorder(appels_estimes(nb[PRETS], nb_produits=len(o[PRETS])), 'appel')}"
                    if o[PRETS] else "aucune fiche"),
            NUIT: (f"{accorder(len(o[NUIT]), 'fiche ajoutée')} depuis minuit" if o[NUIT] else "aucune fiche"),
            ENVOYEES: (accorder(len(o[ENVOYEES]), 'fiche')
                       + (f" · {_nombre(a_confirmer)} à confirmer" if a_confirmer else "")),
            REFUS: ((accorder(len(o[REFUS]), 'fiche') + (" · CSV à générer" if sans_csv else ""))
                    if o[REFUS] else "aucune"),
        }
        for k, tuile in self.tuiles.items():
            tuile.afficher(nb[k], sous[k])
            tuile.setChecked(k == self.onglet)

    def choisir_onglet(self, onglet: str):
        self.onglet = onglet
        self.tuiles[onglet].setChecked(True)
        self._afficher_onglet()

    def _afficher_onglet(self):
        onglet = self.onglet
        garder = {p['id_product'] for p in self.selection()}
        self.explication.setText(_EXPLICATIONS[onglet])
        couleur = StyleManager.ENCADRES_EP['a_confirmer' if onglet == ENVOYEES else onglet][0]
        self.explication.setStyleSheet(f"{StyleManager.EXPLICATION_EP} background: {couleur}; border-radius: 4px;"
                                       " padding: 6px 10px;")
        self.lignes = self.onglets[onglet]
        self.table.setHorizontalHeaderItem(3, QTableWidgetItem(
            "Ajoutée le" if onglet in (PRETS, NUIT) else "Envoyée le" if onglet == ENVOYEES else "Refusée le"))
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(self.lignes))
        for i, p in enumerate(self.lignes):
            etat = etat_fiche(onglet, p)
            date = p['ajoute_le'] if onglet in (PRETS, NUIT) else p['envoye_le'] if onglet == ENVOYEES \
                else p['refuse_le']
            n = nb_onglet(onglet, p)
            pastille = {PRETS: "Prête", NUIT: "Demain matin", 'a_confirmer': "À confirmer",
                        ENVOYEES: "Envoyée", REFUS: "CSV à générer" if p['sans_csv'] else
                        "CSV généré" if p['csv_le'] else "Refusée"}[etat]
            valeurs = (p['code'], p['libelle'] or "(libellé inconnu)", _nombre(n), _date(date), pastille)
            fond, texte = StyleManager.PASTILLES_EP[etat]
            for col, valeur in enumerate(valeurs):
                item = QTableWidgetItem(valeur)
                item.setToolTip(f"Produit n° {p['id_product']}" + (f"\n{p['erreur']}" if p['erreur'] else ''))
                if col == 2:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 4:
                    item.setBackground(QColor(fond))
                    item.setForeground(QColor(texte))
                if col == 1 and not p['libelle']:
                    item.setForeground(QColor('#adb5bd'))
                self.table.setItem(i, col, item)
        self.table.blockSignals(False)
        vide = not self.lignes
        self.pile_liste.setCurrentIndex(1 if vide else 0)
        self.vide.setText(self._texte_vide(onglet))
        lignes = [i for i, p in enumerate(self.lignes) if p['id_product'] in garder] or ([0] if self.lignes else [])
        modele = self.table.selectionModel()
        self.table.blockSignals(True)
        for i in lignes:
            modele.select(self.table.model().index(i, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        self.table.blockSignals(False)
        if lignes:
            self.table.scrollToItem(self.table.item(lignes[0], 0))
        self._selection_changee()

    def _texte_vide(self, onglet: str) -> str:
        if onglet == PRETS and self.onglets[NUIT]:
            n = len(self.onglets[NUIT])
            return (f"Rien n'est prêt pour l'instant. {accorder(n, 'fiche ajoutée')} depuis minuit "
                    f"{forme(n, 'attend', 'attendent')} l'import de cette nuit (onglet voisin).")
        return {PRETS: "Rien n'attend d'être envoyé.", NUIT: "Aucune fiche ajoutée depuis minuit.",
                ENVOYEES: "Aucun envoi pour l'instant.", REFUS: "Aucun modèle refusé."}[onglet]

    def _maj_referentiel(self):
        nb, b = self.base.nb_modeles(), self.base
        if not nb:
            texte = "<b>Référentiel vide</b> : « Plus… » → « Chargement complet »"
            infobulle = ("Sans référentiel, rien n'entre dans la file et la fiche garde son CSV complet. "
                         "En secours : un export SQL de la boutique.")
            couleur = '#c0392b'
        else:
            api = b.meta('source') == 'API'
            source = "l'API EveryParts" if api else f"un export SQL ({b.meta('export_fichier') or ''})"
            charge = _date(b.meta('charge_le') or b.meta('export_le') or '')
            texte = (f"Référentiel : <b>{_nombre(nb)}</b> modèles, chargés depuis "
                     + ("l'API EveryParts" if api else "un export SQL"))
            if b.meta('maj_le'):
                texte += f", à jour le {_date_courte(b.meta('maj_le'))}"
            infobulle = f"Chargé depuis {source} le {charge}"
            couleur = '#27ae60' if maj_recente(b) else '#e67e22'
        if b.meta('charge_position') is not None and _CHARGEMENT['tache'] is None:
            texte += " · <b>chargement complet interrompu</b>"
            infobulle += (f"\nChargement complet interrompu à {_nombre(int(b.meta('charge_position') or 0))} "
                          "modèles : « Plus… » → « Reprendre le chargement » le reprend.")
        self.texte_referentiel.setText(texte)
        self.texte_referentiel.setToolTip(infobulle)
        self.point_referentiel.setStyleSheet(f"background: {couleur}; border-radius: 4px;")

    def _maj_quota(self):
        try:
            _, _, quota = lire_config()
            jeton = True
        except ConfigAbsente:
            quota, jeton = quota_configure(), False
        appels = self.base.appels_du_mois()
        restants = max(0, quota - appels)
        self.quota, self.jeton = quota, jeton
        from .quotas_barre_etat import niveau
        couleur = StyleManager.COULEURS_QUOTA[niveau(restants, RESERVE)]
        self.titre_quota.setText(f"QUOTA DE {datetime.now().strftime('%m/%Y')}")
        self.restants_quota.setText(f"<span style='font-size:17px'><b>{_nombre(restants)}</b></span> "
                                    f"{forme(restants, 'appel restant')}")
        self.jauge.setRange(0, max(1, quota))
        self.jauge.setValue(min(appels, quota))
        self.jauge.setStyleSheet(StyleManager.jauge_quota(couleur))
        texte = f"{appels} {forme(appels, 'utilisé')} sur {quota}"
        style = StyleManager.TEXTE_AVERTISSEMENT if appels >= 0.8 * quota else StyleManager.TEXTE_SECONDAIRE
        if not jeton:
            texte = "<b>jeton absent</b> (data/everyparts.env : EP_TOKEN=…)"
            style = StyleManager.TEXTE_AVERTISSEMENT
        self.texte_quota.setText(texte)
        self.texte_quota.setStyleSheet(style)

    def selection(self) -> List[dict]:
        lignes = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.lignes[i] for i in lignes if i < len(self.lignes)]

    def _selection_changee(self):
        self._maj_detail()
        self._activer()

    def _maj_detail(self):
        sel = self.selection()
        if not sel:
            self.pile_detail.setCurrentIndex(0)
            return
        self.pile_detail.setCurrentIndex(1)
        onglet, p = self.onglet, sel[0]
        n = nb_onglet(onglet, p)
        origine = "fiche reprise du site (rattrapage)" if p['origine'] == REPRISE else "fiche créée sur le site"
        self.detail_origine.setText(f"Produit n° {p['id_product']} · {origine}"
                                    + (f" · {len(sel)} fiches sélectionnées" if len(sel) > 1 else ""))
        self.detail_titre.setText(p['libelle'] or p['code'])
        self.detail_sous.setText(f"{p['code']} · {accorder(n, 'compatibilité', affiche=_nombre(n))}")
        etat = etat_fiche(onglet, p)
        self.detail_etat.setStyleSheet(StyleManager.encadre_everyparts(etat))
        self.detail_etat.setText(self._texte_etat(onglet, p))
        gros = onglet in (PRETS, NUIT) and n > GROS_ENVOI
        self.detail_gros.setVisible(gros)
        if gros:
            lots = -(-n // TAILLE_LOT)
            self.detail_gros.setText(
                f"<b>Gros envoi</b> : {accorder(lots, 'lot')} de {_nombre(TAILLE_LOT)}, environ "
                f"{accorder(lots, 'appel')} et "
                f"{_duree(duree_envoi(n))} d'attente : EveryParts enregistre chaque compatibilité pendant "
                "l'appel. Gardez la fenêtre ouverte jusqu'à la fin.")
        repartition = self.base.repartition(p['id_product'], _STATUTS_ONGLET[onglet])
        maxi = max((c for _, c in repartition), default=1)
        for i, (nom, barre, nb) in enumerate(self._lignes_marques):
            visible = i < len(repartition)
            for w in (nom, barre, nb):
                w.setVisible(visible)
            if visible:
                marque, compte = repartition[i]
                nom.setText(marque)
                nom.setToolTip(marque)
                barre.setRange(0, maxi)
                barre.setValue(max(compte, maxi // 50))
                nb.setText(_nombre(compte))
        autres = repartition[MARQUES_AFFICHEES:]
        self.autres_marques.setVisible(bool(autres))
        self.autres_marques.setText(f"+ {accorder(len(autres), 'autre marque')} "
                                    f"({_nombre(sum(c for _, c in autres))})")
        self.nb_marques.setText(accorder(len(repartition), 'marque'))

    def _texte_etat(self, onglet: str, p: Dict) -> str:
        if onglet == PRETS:
            return ("Fiche reprise du site, déjà connue d'EveryParts : part avec le prochain envoi, "
                    "avec le quota qui reste." if p['origine'] == REPRISE else
                    f"Ajoutée le {_date_courte(p['ajoute_le'])} et importée par EveryParts cette nuit : "
                    "part avec le prochain envoi.")
        if onglet == NUIT:
            return (f"Ajoutée le {_date_courte(p['ajoute_le'])}. EveryParts ne la connaît pas encore : "
                    "elle partira demain matin avec « Envoyer », sans rien faire de plus.")
        if onglet == ENVOYEES:
            texte = f"Envoyée le {_date_courte(p['envoye_le'])}."
            if p['a_confirmer']:
                texte += (f" Réponse coupée après 100 s pour {_nombre(p['a_confirmer'])} "
                          f"{forme(p['a_confirmer'], 'compatibilité')} : EveryParts a poursuivi "
                          "l'enregistrement. <b>À confirmer</b> : vérifiée chez EveryParts 10 minutes "
                          "après l'envoi, ou par « Vérifier ».")
            else:
                texte += " Confirmée par EveryParts."
            return texte
        morceaux = []
        if p['inconnus']:
            ids = [str(m['id_modele']) for m in self.base.modeles_du_produit(p['id_product'])
                   if m['statut'] == MODELE_INCONNU]
            morceaux.append(f"{accorder(p['inconnus'], 'modèle inconnu', 'modèles inconnus')} d'EveryParts "
                            f"(n° {', '.join(ids[:8])}{'…' if len(ids) > 8 else ''}), "
                            f"{forme(p['inconnus'], 'refusé')} le {_date_courte(p['refuse_le'])}.")
            if p['sans_csv']:
                morceaux.append(f"<b>{accorder(p['sans_csv'], 'appareil')} à mettre dans le CSV</b> "
                                "EveryParts pour un import manuel.")
            elif p['csv_le']:
                morceaux.append(f"Appareils mis dans le CSV EveryParts le {_date_courte(p['csv_le'])}.")
            if p['sans_ligne']:
                morceaux.append(f"{accorder(p['sans_ligne'], 'refus')} d'avant cette version : ligne "
                                "d'appareil non gardée, à reprendre à la main.")
        if p['en_erreur']:
            morceaux.append(f"{accorder(p['en_erreur'], 'compatibilité')} en erreur : {p['erreur']}. "
                            "« Remettre en file » les renvoie au prochain envoi.")
        return '<br>'.join(morceaux)

    def _activer(self):
        sel = self.selection()
        onglet = self.onglet
        charge = _CHARGEMENT['tache'] is not None
        libre = not self._occupe and not charge
        prets, reportes, nb = a_envoyer(self.base)
        self.bouton_envoyer.setText(f"Envoyer {accorder(nb, 'compatibilité', affiche=_nombre(nb))}" if nb
                                    else "Envoyer")
        self.bouton_envoyer.setEnabled(libre and self.jeton and nb > 0)
        visibles = {
            self.bouton_forcer: onglet == NUIT,
            self.bouton_confirmer: onglet == ENVOYEES,
            self.bouton_verifier: onglet == ENVOYEES,
            self.bouton_panel: onglet == ENVOYEES,
            self.bouton_csv: onglet == REFUS,
            self.bouton_remettre: onglet == REFUS,
            self.bouton_retirer: onglet in (PRETS, NUIT, REFUS),
        }
        for b, v in visibles.items():
            b.setVisible(v)
        self.bouton_forcer.setEnabled(libre and self.jeton and any(p['attente'] for p in sel))
        self.bouton_forcer.setText(f"Envoyer maintenant (synchro forcée, +{len(sel) or 1} "
                                   f"{forme(len(sel) or 1, 'appel')})")
        self.bouton_confirmer.setEnabled(libre and any(p['a_confirmer'] for p in sel))
        self.bouton_verifier.setEnabled(libre and self.jeton and any(p['a_confirmer'] for p in sel))
        self.bouton_csv.setEnabled(libre and any(p['sans_csv'] for p in sel)
                                   and getattr(self.main_window, 'export_manager', None) is not None)
        self.bouton_retirer.setEnabled(libre and any(p['attente'] or p['refusees'] for p in sel))
        self.bouton_remettre.setEnabled(libre and any(p['en_erreur'] for p in sel))
        self.bouton_liste.setEnabled(bool(sel))
        self.bouton_maj.setEnabled(libre and self.jeton and self.base.nb_modeles() > 0)
        self.bouton_plus.setEnabled(libre)
        self.action_complet.setEnabled(libre and self.jeton)
        self.bouton_arreter.setVisible(charge)
        if charge:
            self.bouton_complet.setVisible(False)
        if not self._confirmer_complet:
            self.bouton_complet.setVisible(False)
            reprise = self.base.meta('charge_position') is not None
            self.action_complet.setText("Reprendre le chargement…" if reprise else "Chargement complet…")
            self.action_complet.setToolTip(
                f"Relit toute la liste des modèles dans l'API : environ {appels_chargement_complet(self.base)} "
                f"appels et 2 h 20, en arrière-plan (la fenêtre peut se fermer)")
        if nb:
            restants = max(0, self.quota - self.base.appels_du_mois())
            appels = appels_estimes(nb, nb_produits=len(prets))
            self.resume.setText(f"{accorder(len(prets), 'fiche')} · environ {accorder(appels, 'appel')} "
                                f"sur les {restants} {forme(restants, 'restant')}<br>"
                                f"<span style='color:#6c757d'>environ {_duree(duree_envoi(nb))}"
                                + (f" · {accorder(len(reportes), 'fiche')} demain" if reportes else "")
                                + "</span>")
        elif reportes:
            self.resume.setText("Rien ne peut partir avant l'import de cette nuit<br>"
                                f"<span style='color:#6c757d'>{accorder(len(reportes), 'fiche ajoutée')} "
                                f"depuis minuit : demain matin, ou synchro forcée</span>")
        else:
            self.resume.setText("Rien à envoyer pour l'instant.")

    def _signaler(self, texte: str, style=StyleManager.TEXTE_SECONDAIRE):
        self.etat.setText(texte)
        self.etat.setStyleSheet(style)

    def _historique(self, texte: str):
        historique = getattr(self.main_window, 'user_interaction_service', None)
        if historique is not None:
            historique.add_to_history(texte)

    # --- Référentiel par l'API ---------------------------------------------------------------
    def mettre_a_jour(self):
        base, quota = self.base, self.quota
        self._signaler("Mise à jour du référentiel…")
        self._lancer(lambda avancer: mettre_a_jour(base, client_compte(base), quota, avancer),
                     self._suite(REFERENTIEL), nature=REFERENTIEL)

    def chargement_complet(self):
        """Premier appel (menu « Plus… ») : le coût affiché et « Confirmer » ; second : c'est parti."""
        if not self._confirmer_complet:
            self._confirmer_complet = True
            appels = appels_chargement_complet(self.base)
            self.bouton_complet.setText(f"Confirmer ({appels} appels)")
            self.bouton_complet.setVisible(True)
            self._signaler(f"Chargement complet : environ {accorder(appels, 'appel')} sur les "
                           f"{self.quota - self.base.appels_du_mois()} qui restent ce mois-ci, et 2 h 20 environ, "
                           "en arrière-plan. Le référentiel actuel reste utilisé jusqu'à la fin. "
                           "Cliquez sur « Confirmer » pour lancer.", StyleManager.TEXTE_AVERTISSEMENT)
            return
        self._confirmer_complet = False
        self.bouton_complet.setVisible(False)
        base, quota = self.base, self.quota
        arret = threading.Event()
        _CHARGEMENT['arret'] = arret
        app_logger.info("[EveryParts] chargement complet du référentiel")
        tache = self._lancer(lambda avancer: charger_complet(base, client_compte(base), quota, avancer,
                                                             arret.is_set),
                             self._complet_fini, garder=False)
        _CHARGEMENT['tache'] = tache
        _CHARGEMENT['dernier'] = (0, 0, "Chargement complet du référentiel…")
        tache.progression.connect(lambda i, n, t: _CHARGEMENT.__setitem__('dernier', (i, n, t)))
        tache.finished.connect(lambda: _CHARGEMENT.update(tache=None, arret=None))
        self._activer()                         # le reste de la fenêtre reste utilisable en lecture

    def interrompre(self):
        if _CHARGEMENT['arret'] is not None:
            _CHARGEMENT['arret'].set()
            self._signaler("Arrêt demandé : le chargement s'arrête après la page en cours (jusqu'à 2 minutes).")

    def _rattacher_chargement(self):
        """Fenêtre rouverte pendant un chargement complet : sa progression s'affiche ici."""
        tache = _CHARGEMENT['tache']
        if tache is None:
            return
        self._suivre(tache, self._complet_fini)
        i, n, texte = _CHARGEMENT['dernier']
        self._progresser(i, n, texte)
        self._activer()

    def _complet_fini(self, res, erreur: str):
        _CHARGEMENT.update(tache=None, arret=None)
        self._referentiel_fini(res, erreur, complet=True)

    def _referentiel_fini(self, res, erreur: str, complet: bool):
        self.charger()
        if erreur:
            self._signaler(f"Référentiel non {'chargé' if complet else 'mis à jour'} : {erreur}",
                           StyleManager.TEXTE_ERREUR_SOMBRE)
        else:
            resume = res.resume(complet)
            app_logger.info(f"[EveryParts] {resume}")
            self._historique(f"EveryParts : {resume}")
            self._signaler(resume, StyleManager.TEXTE_SUCCES if res.termine else StyleManager.TEXTE_AVERTISSEMENT)

    # --- Référentiel par export SQL (secours) ------------------------------------------------
    def copier_requete(self):
        QApplication.clipboard().setText(REQUETE_EXPORT)
        self._signaler("Requête copiée : exécutez-la sur la base de la boutique, puis enregistrez "
                       "le résultat en CSV (en-têtes en première ligne) et chargez-le ici.")

    def choisir_export(self):
        choisir_fichier_a_ouvrir(self, "Export des modèles EveryParts", os.path.expanduser('~'),
                                 "Fichiers CSV (*.csv *.txt)", self.charger_export, natif=False)

    def charger_export(self, chemin: str):
        if not chemin:
            return
        self._signaler(f"Chargement de {os.path.basename(chemin)}…")
        self._lancer(lambda avancer: self.base.charger_export(
                         chemin, lambda n: avancer(n, 0, f"{_nombre(n)} modèles lus")),
                     self._suite(EXPORT), nature=EXPORT)

    def _export_charge(self, nb, erreur: str):
        self.charger()
        if erreur:
            self._signaler(f"Export non chargé : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
        else:
            self._signaler(f"{_nombre(nb)} modèles EveryParts chargés depuis l'export SQL.", StyleManager.TEXTE_SUCCES)
            self._historique(f"EveryParts : référentiel de {_nombre(nb)} modèles chargé depuis un export SQL")

    # --- File -----------------------------------------------------------------------------
    def retirer(self):
        n = sum(self.base.retirer(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{accorder(n, 'compatibilité retirée')} de la file.")

    def remettre(self):
        n = sum(self.base.remettre_en_file(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{accorder(n, 'compatibilité remise')} en file.")

    # --- Vérification des envois à la réponse coupée -------------------------------------------
    def _verifier_a_l_ouverture(self):
        """Envois coupés depuis plus de 10 minutes : vérifiés tout seuls à l'ouverture."""
        if not _vivant(self) or not self.jeton or suivi().en_cours or _CHARGEMENT['tache'] is not None:
            return
        try:
            ids = a_verifier(self.base)
        except Exception as e:
            app_logger.warning(f"[EveryParts] produits à vérifier illisibles : {e}")
            return
        if ids:
            self.verifier(ids)

    def verifier(self, ids):
        if not ids:
            return
        base, quota = self.base, self.quota
        self._signaler(f"Vérification chez EveryParts de {accorder(len(ids), 'fiche')} à confirmer…")
        app_logger.info(f"[EveryParts] vérification des envois coupés : {ids}")
        self._lancer(lambda avancer: verifier_envois(base, client_compte(base), quota, ids=ids,
                                                     progression=avancer),
                     self._suite(VERIFICATION), nature=VERIFICATION)

    def _verifie(self, res, erreur: str):
        self.charger()
        if erreur:
            self._signaler(f"Vérification impossible : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
            return
        resume = res.resume()
        app_logger.info(f"[EveryParts] {resume}")
        self._historique(f"EveryParts : {resume}" + ''.join(f"\n[!] {e}" for e in res.erreurs[:5]))
        self._signaler(resume, StyleManager.TEXTE_ERREUR_SOMBRE if res.erreurs
                       else StyleManager.TEXTE_AVERTISSEMENT if (res.remises or res.inconnus or res.restants)
                       else StyleManager.TEXTE_SUCCES)

    def confirmer(self):
        n = sum(self.base.confirmer(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{accorder(n, 'compatibilité confirmée', affiche=_nombre(n))} dans le panel EveryParts.",
                       StyleManager.TEXTE_SUCCES)

    def _entrees_copie(self):
        if not self.selection():
            return []
        return [("Copier le code produit", lambda: self.copier('code')),
                ("Copier le n° de produit", lambda: self.copier('id_product')),
                ("Copier le libellé", lambda: self.copier('libelle'))]

    def copier(self, cle: str):
        """Code, n° ou libellé des fiches sélectionnées, une par ligne (contrôle dans le panel)."""
        message = copier([p[cle] for p in self.selection()])
        if message:
            self._signaler(message)

    def ouvrir_panel(self):
        try:
            url = lire_config()[0]
        except ConfigAbsente:
            url = URL_PAR_DEFAUT
        QDesktopServices.openUrl(QUrl(url))

    def generer_csv(self, produits: Optional[List[dict]] = None) -> int:
        """Appareils des modèles refusés (sans CSV) dans le CSV EveryParts habituel, un fichier par
        fiche, comme à la création d'une fiche. Renvoie le nombre d'appareils mis en CSV."""
        export = getattr(self.main_window, 'export_manager', None)
        cibles = [p for p in (self.selection() if produits is None else produits) if p['sans_csv']]
        if export is None or not cibles:
            return 0
        total, fiches, echecs = 0, [], []
        for p in cibles:
            lignes = self.base.lignes_refusees(p['id_product'])
            try:
                ok = lignes and export.exporter_csv_lignes(lignes, p['code'], p['id_product'])
            except Exception as e:
                app_logger.error(f"[EveryParts] CSV des refus de {p['code']} en échec : {e}", exc_info=True)
                ok = False
            if ok:
                total += self.base.marquer_csv(p['id_product'])
                fiches.append(p['code'])
            else:
                echecs.append(p['code'])
        if fiches:
            texte = (f"EveryParts : {accorder(total, 'appareil refusé')} mis dans le CSV pour "
                     f"{', '.join(fiches)} (import manuel)")
            app_logger.info(f"[EveryParts] {texte}")
            self._historique(texte)
        if produits is None:
            self.charger()
            if echecs:
                self._signaler(f"CSV non généré pour {', '.join(echecs)} (voir le journal).",
                               StyleManager.TEXTE_ERREUR_SOMBRE)
            else:
                self._signaler(f"{accorder(total, 'appareil')} dans le CSV EveryParts (dossier d'export).",
                               StyleManager.TEXTE_SUCCES)
        return total

    def liste_complete(self):
        sel = self.selection()
        if not sel:
            return
        fenetre = ListeModelesDialog(self, self.base, sel[0], self.champ_modele.text())
        self._listes = [f for f in self._listes if _vivant(f) and f.isVisible()] + [fenetre]
        fenetre.show()

    def envoyer(self, forcer: bool):
        """Le référentiel est d'abord mis à jour s'il ne l'a pas été depuis 12 heures."""
        ids = [p['id_product'] for p in self.selection() if p['attente']] if forcer else []
        base, quota = self.base, self.quota
        self._signaler("Envoi à EveryParts…")
        app_logger.info(f"[EveryParts] envoi de la file{' (synchro forcée : ' + str(ids) + ')' if ids else ''}")

        def envoi(avancer):
            client = client_compte(base)
            if base.nb_modeles() and not maj_recente(base):
                try:
                    mettre_a_jour(base, client, quota, avancer)
                except Exception as e:
                    app_logger.warning(f"[EveryParts] mise à jour du référentiel avant l'envoi : {e}")
            verification = None
            if a_verifier(base):                 # envois coupés : relus d'abord, les absentes repartent
                verification = verifier_envois(base, client, quota, progression=avancer)
            res = envoyer_file(base, client, quota, forcer=ids, progression=avancer,
                               debut_lot=getattr(avancer, 'lot', None))
            res.verification = verification
            return res
        self._lancer(envoi, self._suite(ENVOI), nature=ENVOI)

    def _envoye(self, res, erreur: str):
        if erreur:
            self._signaler(f"Envoi impossible : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
            self.charger()
            return
        resume = res.resume()
        # Modèles refusés pendant l'envoi : leurs appareils dans le CSV, comme à la création
        en_csv = self.generer_csv([p for p in self.base.produits_en_file() if p['sans_csv']]) \
            if res.modeles_inconnus else 0
        if en_csv:
            resume += f" · {accorder(en_csv, 'appareil refusé')} dans le CSV EveryParts"
        app_logger.info(f"[EveryParts] {resume}")
        self._historique(f"EveryParts : {resume}" + ''.join(f"\n[!] {e}" for e in res.erreurs[:5]))
        self.charger()
        self._signaler(resume, StyleManager.TEXTE_ERREUR_SOMBRE if (res.erreurs or res.arret)
                       else StyleManager.TEXTE_AVERTISSEMENT if (res.coupees or res.modeles_inconnus)
                       else StyleManager.TEXTE_SUCCES)

    # --- Tâche de fond ------------------------------------------------------------------------
    @property
    def _occupe(self) -> bool:
        """Une tâche qui écrit tourne (lancée ici ou depuis une fenêtre fermée depuis)."""
        return suivi().en_cours

    def _suite(self, nature: str) -> Optional[Callable]:
        """Ce que fait cette fenêtre à la fin d'une tâche de cette nature."""
        return {ENVOI: self._envoye,
                REFERENTIEL: lambda res, erreur: self._referentiel_fini(res, erreur, complet=False),
                EXPORT: self._export_charge, VERIFICATION: self._verifie}.get(nature)

    def _fin_tache(self, suite: Optional[Callable]) -> Callable:
        def _fin(resultat, erreur):
            if not _vivant(self):
                return
            self.barre.setVisible(False)
            if suite is not None:
                suite(resultat, erreur)
            else:
                self.charger()
        return _fin

    def _rattacher_tache(self):
        """Fenêtre rouverte pendant un envoi (ou une mise à jour) : la barre reprend ici, les
        boutons restent grisés et la fin (historique, CSV) passe par cette fenêtre."""
        s = suivi()
        s.progression.connect(self._progresser)
        if not s.en_cours:
            return
        s.rattacher(self._fin_tache(self._suite(s.nature)))
        self._progresser(*s.dernier)
        self._activer()

    def _progresser(self, i, n, texte):
        if not _vivant(self):
            return
        self.barre.setVisible(True)
        if n:
            self.barre.setRange(0, n)
            self.barre.setValue(min(i, n))
        else:
            self.barre.setRange(0, 0)
        self.etat.setText(texte)

    def _suivre(self, tache: QThread, suite: Callable):
        """Chargement complet : suivi par `_CHARGEMENT`, la fenêtre reste utilisable."""
        def _fin(resultat, erreur):
            if not _vivant(self):
                return
            self.barre.setVisible(False)
            suite(resultat, erreur)
        tache.progression.connect(self._progresser)
        tache.termine.connect(_fin)

    def _lancer(self, fonction: Callable, suite: Optional[Callable], garder: bool = True,
                nature: str = '') -> QThread:
        """`garder` : tâche qui écrit, une seule à la fois, suivie hors de la fenêtre
        (`everyparts_suivi`) ; sinon (chargement complet) suivie par cette fenêtre."""
        tache = _Tache(fonction)
        if garder:
            suivi().demarrer(tache, nature, self.etat.text(), self._fin_tache(suite))
        else:
            self._progresser(0, 0, self.etat.text())
            self._suivre(tache, suite)
        self._activer()
        tache.finished.connect(lambda: _TACHES.discard(tache))
        _TACHES.add(tache)
        tache.start()
        return tache
