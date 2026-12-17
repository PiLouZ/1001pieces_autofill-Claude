"""
Panneau « Coller les références du fournisseur » de la fenêtre d'import
(plusieurs fichiers), au-dessus de la zone des relations.

On y colle le bloc d'un fournisseur (la pièce et sa réf. associée, ses anciennes
références, ses équivalentes) ; « Lire » montre une ligne par référence, cochée,
avec sa jumelle et son état. « Appliquer » émet le plan des lignes cochées : la
fenêtre ne fait que PRÉ-REMPLIR (champs « Réf. associée », lignée, groupe
d'équivalence, paires hors lot), rien n'est écrit avant « Importer ».

Un bloc sans en-tête ne dit pas si une référence est ancienne ou équivalente :
chacune de ces lignes a son choix, « Ancienne » par défaut.

Le panneau ne connaît ni la base ni les cartes : l'état de chaque ligne vient de
la fenêtre (`statut(ligne) -> (conflit, texte)`).
"""

from typing import Callable, Dict, List, Optional, Set, Tuple

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                             QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)
import qtawesome as qta

from src.utils.pluriel import accorder, forme
from src.utils.rapprochement_fiche.bloc_fournisseur import (
    A_CLASSER, COURANTE, EQUIVALENTES, LIBELLES_LIGNES, LIBELLES_ROLES, RAISONS_IGNOREE, REMPLACE,
    LigneBloc, PlanBloc, lignes_du_bloc, lire_bloc, planifier_bloc,
)
from src.utils.rapprochement_fiche.paires_fiche import RAISONS_SUITE
from .style_manager import StyleManager

Statut = Callable[[LigneBloc], Tuple[bool, str]]

AIDE_SAISIE = ("Collez ici : la référence et sa jumelle, puis « Remplace les références : » "
               "et une paire par ligne (« Références équivalentes : » au besoin)")


class PanneauBlocFournisseur(QFrame):
    """Collage, aperçu coché et « Appliquer » ; caché tant qu'on ne l'ouvre pas."""

    appliquer = pyqtSignal(object)          # PlanBloc
    ferme = pyqtSignal()
    lu = pyqtSignal()                       # aperçu reconstruit (la fenêtre peut grandir)

    def __init__(self, statut: Optional[Statut] = None, parent=None):
        super().__init__(parent)
        self._statut = statut
        self._lignes: List[LigneBloc] = []
        self._origines: Dict[str, str] = {}     # groupes déduits du bloc lu
        self._cases: Dict[str, QCheckBox] = {}
        self._choix_roles: Dict[str, QComboBox] = {}
        self.setObjectName("panneauCollage")
        self.setStyleSheet(StyleManager.PANNEAU_COLLAGE)
        # Jamais plus haut que son contenu : l'espace libre va sous le panneau
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        tete = QHBoxLayout()
        icone = QLabel()
        icone.setPixmap(qta.icon('fa5s.paste', color='#0d47a1').pixmap(13, 13))
        icone.setStyleSheet("background: transparent; border: none;")
        tete.addWidget(icone)
        titre = QLabel("Coller les références du fournisseur")
        titre.setStyleSheet(StyleManager.TITRE_COLLAGE)
        tete.addWidget(titre)
        tete.addStretch(1)
        fermer = QPushButton(qta.icon('fa5s.times', color='#546e7a'), '')
        fermer.setStyleSheet(StyleManager.PANEL_ICON_BUTTON)
        fermer.setToolTip("Fermer (rien n'est appliqué)")
        fermer.clicked.connect(self.fermer)
        tete.addWidget(fermer)
        lay.addLayout(tete)

        saisie = QHBoxLayout()
        self.saisie = QPlainTextEdit()
        self.saisie.setPlaceholderText(AIDE_SAISIE)
        self.saisie.setStyleSheet(StyleManager.SAISIE_COLLAGE)
        self.saisie.setFixedHeight(84)
        saisie.addWidget(self.saisie, 1)
        self.bouton_lire = QPushButton("Lire")
        self.bouton_lire.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        self.bouton_lire.setToolTip("Lire le bloc et montrer ce qui sera pré-rempli")
        self.bouton_lire.clicked.connect(self.lire)
        saisie.addWidget(self.bouton_lire, 0, Qt.AlignTop)
        lay.addLayout(saisie)

        self.titre_apercu = QLabel("Aperçu : ce qui sera pré-rempli (rien n'est écrit avant « Importer »)")
        self.titre_apercu.setStyleSheet(StyleManager.LIBELLE_PETIT_TRANSPARENT + ' font-weight: bold;')
        lay.addWidget(self.titre_apercu)
        self._contenu = QWidget()
        self._contenu.setStyleSheet(StyleManager.CONTENU_SANS_CADRE)
        self._lignes_lay = QVBoxLayout(self._contenu)
        self._lignes_lay.setContentsMargins(0, 0, 0, 0)
        self._lignes_lay.setSpacing(3)
        self.defilement = QScrollArea()
        self.defilement.setWidgetResizable(True)
        self.defilement.setFrameShape(QFrame.NoFrame)
        self.defilement.setWidget(self._contenu)
        lay.addWidget(self.defilement)

        pied = QHBoxLayout()
        self.recap = QLabel("")
        self.recap.setWordWrap(True)
        self.recap.setStyleSheet(StyleManager.LIBELLE_PETIT_TRANSPARENT)
        pied.addWidget(self.recap, 1)
        annuler = QPushButton("Annuler")
        annuler.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        annuler.clicked.connect(self.fermer)
        pied.addWidget(annuler)
        self.bouton_appliquer = QPushButton(qta.icon('fa5s.check', color='white'), " Appliquer")
        self.bouton_appliquer.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton_appliquer.setToolTip("Pré-remplir la fenêtre avec les lignes cochées")
        self.bouton_appliquer.clicked.connect(self._sur_appliquer)
        pied.addWidget(self.bouton_appliquer)
        lay.addLayout(pied)
        self._vider_apercu()
        self.setVisible(False)

    # --- Lecture -------------------------------------------------------------------
    def lire(self):
        """Lit le bloc collé et reconstruit l'aperçu."""
        self._lire()
        self.lu.emit()

    def _lire(self):
        self._vider_apercu()
        bloc = lire_bloc(self.saisie.toPlainText())
        self._lignes = lignes_du_bloc(bloc)
        self._origines = dict(bloc.origines_deduites)
        if not self._lignes:
            self._ajouter_texte("Aucune référence lue : collez le bloc du fournisseur, puis « Lire ».")
            self._ajuster_hauteur()
            self._maj_recap()
            return
        for ligne in self._lignes:
            self._lignes_lay.addWidget(self._ligne(ligne))
        for suite in bloc.non_liees:
            self._lignes_lay.addWidget(self._ligne_non_liee(
                ' '.join(suite.references), RAISONS_SUITE.get(suite.raison, suite.raison)))
        if bloc.ignorees:
            refs = ', '.join(r for r, _ in bloc.ignorees)
            self._ajouter_texte(f"{forme(len(bloc.ignorees), 'Non reprise')} "
                                f"({RAISONS_IGNOREE['deja_citee']}) : {refs}")
        self._lignes_lay.addStretch(1)
        self._ajuster_hauteur()
        self._maj_recap()

    _HAUTEUR_APERCU_MAX = 230
    _LARGEUR_ETAT = 300

    def _ajuster_hauteur(self):
        """L'aperçu réclame la hauteur de ses lignes (jusqu'à 230 px, puis il défile) :
        sans minimum, la zone des relations en dessous l'écrasait à 2 lignes."""
        # Somme des lignes : tout juste ajoutées, elles ne sont pas encore montrées
        # et le sizeHint du contenu les ignorerait
        lignes = [self._lignes_lay.itemAt(i).widget() for i in range(self._lignes_lay.count())]
        lignes = [w for w in lignes if w is not None]
        hauteur = (sum(w.sizeHint().height() for w in lignes)
                   + self._lignes_lay.spacing() * max(len(lignes) - 1, 0) + 4)
        # Toutes les lignes jusqu'à 230 px, puis défilement. La place existe : la
        # zone des lignées est repliée tant que le panneau est ouvert.
        hauteur = min(hauteur, self._HAUTEUR_APERCU_MAX)
        self.defilement.setMaximumHeight(hauteur)
        self.defilement.setMinimumHeight(hauteur)

    def _vider_apercu(self):
        self._lignes, self._cases, self._choix_roles = [], {}, {}
        while self._lignes_lay.count():
            item = self._lignes_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.titre_apercu.setVisible(False)
        self.defilement.setVisible(False)
        self.defilement.setMinimumHeight(0)
        self.defilement.setMaximumHeight(self._HAUTEUR_APERCU_MAX)
        self.recap.setText("")
        self.bouton_appliquer.setEnabled(False)

    def _ajouter_texte(self, texte: str):
        self.defilement.setVisible(True)
        label = QLabel(texte)
        label.setWordWrap(True)
        label.setStyleSheet(StyleManager.ETAT_COLLAGE)
        self._lignes_lay.addWidget(label)

    def _ligne(self, ligne: LigneBloc) -> QWidget:
        cadre = QWidget()
        cadre.setObjectName("ligneCollage")
        cadre.setAttribute(Qt.WA_StyledBackground, True)
        cadre.setStyleSheet(StyleManager.LIGNE_COLLAGE_COURANTE if ligne.role == COURANTE
                            else StyleManager.LIGNE_COLLAGE)
        lay = QHBoxLayout(cadre)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(8)
        case = QCheckBox()
        case.setChecked(True)
        case.setToolTip("Décochée : cette ligne n'apporte rien (ni relation, ni paire)")
        case.stateChanged.connect(self._maj_recap)
        self._cases[ligne.cle] = case
        lay.addWidget(case)
        if ligne.role == A_CLASSER:
            choix = QComboBox()
            choix.addItem(LIBELLES_LIGNES[REMPLACE], REMPLACE)
            choix.addItem(LIBELLES_LIGNES[EQUIVALENTES], EQUIVALENTES)
            choix.setToolTip("Le bloc ne le dit pas : ancienne (remplacée, obsolète) "
                             "ou équivalente (toujours valide) ?")
            choix.setStyleSheet(StyleManager.CHOIX_GROUPE)
            choix.currentIndexChanged.connect(self._maj_recap)
            self._choix_roles[ligne.cle] = choix
            lay.addWidget(choix)
        else:
            role = QLabel(LIBELLES_LIGNES[ligne.role])
            role.setStyleSheet(StyleManager.ROLE_COLLAGE
                               + (' font-weight: bold;' if ligne.role == COURANTE else ''))
            role.setFixedWidth(84)
            lay.addWidget(role)
        ref = QLabel(ligne.reference)
        ref.setStyleSheet(StyleManager.REF_COLLAGE)
        ref.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(ref)
        if ligne.jumelle:
            jumelle = QLabel(f"⇄ {ligne.jumelle}")
            jumelle.setStyleSheet(StyleManager.JUMELLE_COLLAGE)
            jumelle.setToolTip("Réf. associée (jumelle)")
            jumelle.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(jumelle)
        lay.addStretch(1)
        conflit, texte = self._statut(ligne) if self._statut is not None else (False, '')
        if texte:
            # Une seule ligne (hauteur sûre), le texte entier dans l'infobulle
            etat = QLabel()
            etat.setStyleSheet(StyleManager.ETAT_COLLAGE_CONFLIT if conflit else StyleManager.ETAT_COLLAGE)
            etat.setText(etat.fontMetrics().elidedText(texte, Qt.ElideRight, self._LARGEUR_ETAT))
            etat.setToolTip(texte)
            lay.addWidget(etat)
        self.titre_apercu.setVisible(True)
        self.defilement.setVisible(True)
        return cadre

    def _ligne_non_liee(self, refs: str, raison: str) -> QWidget:
        cadre = QWidget()
        cadre.setObjectName("ligneCollage")
        cadre.setAttribute(Qt.WA_StyledBackground, True)
        cadre.setStyleSheet(StyleManager.LIGNE_COLLAGE_NON_LUE)
        lay = QHBoxLayout(cadre)
        lay.setContentsMargins(6, 3, 6, 3)
        texte = QLabel(f"Sans paire : {refs}  ({raison})")
        texte.setWordWrap(True)
        texte.setStyleSheet(StyleManager.ETAT_COLLAGE)
        lay.addWidget(texte, 1)
        return cadre

    # --- Plan ----------------------------------------------------------------------
    def decochees(self) -> Set[str]:
        return {cle for cle, case in self._cases.items() if not case.isChecked()}

    def roles_choisis(self) -> Dict[str, str]:
        return {cle: choix.currentData() for cle, choix in self._choix_roles.items()}

    def plan(self) -> PlanBloc:
        return planifier_bloc(self._lignes, self.decochees(), self.roles_choisis(),
                              self._origines)

    def _maj_recap(self, *_):
        if not self._lignes:
            self.recap.setText("")
            self.bouton_appliquer.setEnabled(False)
            return
        plan = self.plan()
        parts = []
        if plan.paires:
            parts.append(accorder(len(plan.paires), "paire de réf. associées",
                                  "paires de réf. associées"))
        if plan.anciennes:
            parts.append(f"{plan.courante} remplace "
                         + accorder(len(plan.anciennes), "réf.", "réf."))
        if plan.equivalentes:
            parts.append(accorder(len(plan.equivalentes), "équivalente", "équivalentes"))
        if plan.remplacee_par:
            parts.append(f"{plan.courante} {LIBELLES_ROLES['remplacee_par'].lower()} "
                         f"{plan.remplacee_par[0]}")
        self.recap.setText(" · ".join(parts) if parts else "Rien de coché.")
        self.bouton_appliquer.setEnabled(bool(parts))

    def _sur_appliquer(self):
        plan = self.plan()
        self.appliquer.emit(plan)

    # --- Ouverture -----------------------------------------------------------------
    def ouvrir(self):
        self.setVisible(True)
        self.saisie.setFocus()

    def fermer(self):
        """Ferme sans rien appliquer (le texte collé est gardé pour une réouverture)."""
        self.setVisible(False)
        self.ferme.emit()
