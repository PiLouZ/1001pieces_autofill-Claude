"""
Pièces d'un import à une seule source (collage, PDF, CSV, fiche du site) :

- `PanneauPiece` : le formulaire d'UNE pièce (référence, réf. associée, libellé,
  2ᵉ libellé replié, obsolète) et la frise de ses liaisons ;
- `BarrePieces` : la liste des pièces ajoutées, une par bouton, avec son résumé ;
- `AlertesLiaisons` : contradictions qui bloquent l'import, et avertissements.

La fenêtre d'import (`ImportDialog`) les assemble et collecte leur contenu.
"""

from typing import List, Optional

import qtawesome as qta
from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

from .champ_libelle import ChampLibelle
from .champ_second_libelle import ChampSecondLibelle
from .flow_layout import FlowLayout
from .frise_liaisons import FriseLiaisons
from .style_manager import StyleManager
from ..core.import_manager import PieceImport
from ..utils.text_utils import decouper_refs
from src.utils.pluriel import accorder


def bouton_ajouter_piece() -> QPushButton:
    bouton = QPushButton(qta.icon('fa5s.plus', color='#0a58ca'), " Ajouter une pièce")
    bouton.setStyleSheet(StyleManager.AJOUT_PIECE)
    bouton.setIconSize(QSize(11, 11))
    bouton.setCursor(Qt.PointingHandCursor)
    bouton.setAutoDefault(False)
    bouton.setToolTip("Associer une autre référence de pièce aux mêmes appareils, "
                      "avec ses propres liaisons")
    return bouton


class PanneauPiece(QWidget):
    """Une pièce de l'import. `champ_ref` : référence saisie ; None quand elle vient du
    fichier (`etiquette_ref`). `champ_associee` est posé par la fenêtre (`poser_associee`)."""
    changed = pyqtSignal()                      # référence, libellé, obsolète ou liaison
    reference_changee = pyqtSignal(str)
    references_collees = pyqtSignal(list)       # plusieurs réf. collées dans « Réf. »
    _LARGEUR_ETIQUETTE = 60                     # « Réf. » et « Libellé » alignés

    def __init__(self, reference: str = '', editable: bool = True, parent=None,
                 lire_second=None, lire_libelle=None, libelle_propose: str = ''):
        super().__init__(parent)
        self._reference_fixe = reference or ''
        self._texte_precedent = reference or ''
        self.champ_associee = None
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(8)

        # Deux lignes, comme les cartes de plusieurs fichiers : la zone « Réf. associée »
        # apparaît et disparaît selon la référence, elle ne prend donc de place à aucun
        # champ (« Réf. » et « Libellé » gardent leur taille pendant la saisie)
        # Ligne 1 : référence, réf. associée (posée par la fenêtre)
        self.ligne = QHBoxLayout()
        self.ligne.setSpacing(8)
        etiquette = QLabel("Réf. :")
        etiquette.setStyleSheet(StyleManager.TEXTE_GRAS)
        etiquette.setFixedWidth(self._LARGEUR_ETIQUETTE)
        self.ligne.addWidget(etiquette)
        self.champ_ref: Optional[QLineEdit] = None
        self.etiquette_ref: Optional[QLabel] = None
        if editable:
            self.champ_ref = QLineEdit(reference or '')
            self.champ_ref.setPlaceholderText("Référence pièce (ex: AS6015830)")
            self.champ_ref.setStyleSheet("padding: 5px; border: 2px solid #0066cc; border-radius: 4px;")
            self.champ_ref.setFixedWidth(240)
            self.champ_ref.textChanged.connect(self._sur_reference)
            self.champ_ref.textEdited.connect(self._sur_saisie)
            self.ligne.addWidget(self.champ_ref)
        else:
            self.etiquette_ref = QLabel(f"→ Réf. : {reference or '—'}")
            self.etiquette_ref.setStyleSheet(
                "color: #0066cc; background-color: #f0f8ff; padding: 4px 8px;"
                " border: 1px solid #ddd; border-radius: 4px; font-weight: bold;")
            self.ligne.addWidget(self.etiquette_ref)
            etiquette.setVisible(False)
        self._place_associee = self.ligne.count()
        self.ligne.addStretch(1)
        disposition.addLayout(self.ligne)

        # Ligne 2 : libellé, 2ᵉ libellé, obsolète
        ligne_libelle = QHBoxLayout()
        ligne_libelle.setSpacing(8)
        etiquette = QLabel("Libellé :")
        etiquette.setStyleSheet(StyleManager.TEXTE_GRAS)
        etiquette.setFixedWidth(self._LARGEUR_ETIQUETTE)
        ligne_libelle.addWidget(etiquette)
        self.champ_libelle = ChampLibelle(lire_libelle, libelle_propose)
        self.champ_libelle.setPlaceholderText("Description optionnelle")
        self.champ_libelle.textChanged.connect(self._maj_frise)
        ligne_libelle.addWidget(self.champ_libelle, 1)
        self.second_libelle = ChampSecondLibelle(lire_second)
        ligne_libelle.addWidget(self.second_libelle.bouton)
        self.case_obsolete = QCheckBox("Obsolète")
        self.case_obsolete.setToolTip(
            "Cochez si cette pièce est obsolète (plus fabriquée).\n"
            "Elle restera visible mais sera marquée Obsolète.")
        self.case_obsolete.setStyleSheet(StyleManager.TEXTE_ERREUR_SOMBRE)
        self.case_obsolete.toggled.connect(self._maj_frise)
        ligne_libelle.addWidget(self.case_obsolete)
        disposition.addLayout(ligne_libelle)
        disposition.addWidget(self.second_libelle)
        self.second_libelle.definir_reference(self.reference())

        # Provenance de liaisons préremplies (fiche du site, Agora)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet(StyleManager.TEXTE_SECONDAIRE_ITALIQUE)
        self.info.setVisible(False)
        disposition.addWidget(self.info)

        self.frise = FriseLiaisons()
        self.frise.changed.connect(self.changed)
        disposition.addWidget(self.frise)
        self.champ_libelle.definir_reference(self.reference())
        self._maj_frise()

    def poser_associee(self, champ):
        """Réf. associée Whirlpool / Indesit / Beko, à droite de la référence."""
        self.champ_associee = champ
        self.ligne.insertWidget(self._place_associee, champ)
        if self.champ_ref is not None:
            self.champ_ref.textChanged.connect(champ.definir_reference)
        champ.definir_reference(self.reference())

    def definir_info(self, texte: str):
        self.info.setText(texte)
        self.info.setVisible(bool(texte))

    # --- Contenu ----------------------------------------------------------------------
    def reference(self) -> str:
        if self.champ_ref is not None:
            return self.champ_ref.text().strip()
        return self._reference_fixe

    def piece(self) -> PieceImport:
        """Contenu saisi, pour les contrôles et l'import."""
        return PieceImport(reference=self.reference(), libelle=self.champ_libelle.valeur(),
                           remplace=self.frise.remplace.refs(),
                           remplacee_par=next(iter(self.frise.remplacee_par.refs()), None),
                           equivalentes=self.frise.equivalentes.refs())

    def vide(self) -> bool:
        """Rien de saisi : la pièce est ignorée à l'import."""
        return not (self.reference() or self.champ_libelle.text().strip()
                    or self.second_libelle.texte() or self.frise.nombre())

    # --- Réactions ----------------------------------------------------------------------
    def _sur_reference(self, texte: str):
        self.champ_libelle.definir_reference(texte)
        self._maj_frise()
        self.second_libelle.definir_reference(texte)
        self.reference_changee.emit(texte.strip())

    def _sur_saisie(self, texte: str):
        """Plusieurs références COLLÉES : une pièce pour chacune. Un espace tapé au
        clavier ne déclenche rien (un seul caractère de plus)."""
        avant, self._texte_precedent = self._texte_precedent, texte
        refs = decouper_refs(texte)
        if len(refs) > 1 and len(texte) - len(avant) > 1 and not avant.strip():
            self.champ_ref.setText(refs[0])
            self._texte_precedent = refs[0]
            self.references_collees.emit(refs[1:])

    def _maj_frise(self, *_):
        self.frise.definir_piece(self.reference(), self.champ_libelle.text().strip(),
                                 self.case_obsolete.isChecked())
        self.changed.emit()


class BarrePieces(QWidget):
    """Les pièces de l'import, une par bouton ; masquée tant qu'il n'y en a qu'une."""
    selectionnee = pyqtSignal(int)
    retiree = pyqtSignal(int)
    ajout_demande = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._flux = FlowLayout(self, spacing=6)
        politique = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        politique.setHeightForWidth(True)
        self.setSizePolicy(politique)
        self.boutons: List[QPushButton] = []
        self.croix: List[Optional[QPushButton]] = []
        self._etat = None

    def definir(self, pieces: List[dict], active: int):
        """`pieces` : {'ref', 'liaisons', 'conflit', 'retirable'} de chaque pièce."""
        etat = (pieces, active)
        if etat == self._etat:
            return
        self._etat = etat
        avait_curseur = any(b.hasFocus() for b in self.boutons)
        while self._flux.count():
            widget = self._flux.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.boutons, self.croix = [], []
        for i, piece in enumerate(pieces):
            self._flux.addWidget(self._case(i, piece, i == active))
        plus = bouton_ajouter_piece()
        plus.clicked.connect(lambda: self.ajout_demande.emit())
        self._flux.addWidget(plus)
        if avait_curseur:
            self.boutons[active].setFocus()
        self.updateGeometry()

    def _case(self, i: int, piece: dict, active: bool) -> QWidget:
        case = QWidget()
        ligne = QHBoxLayout(case)
        ligne.setContentsMargins(0, 0, 0, 0)
        ligne.setSpacing(0)
        n = piece['liaisons']
        texte = (piece['ref'] or "Réf. à saisir") + "  ·  " + (
            accorder(n, 'liaison') if n else "sans liaison")
        bouton = QPushButton(texte)
        bouton.setCheckable(True)
        bouton.setChecked(active)
        bouton.setAutoDefault(False)
        bouton.setStyleSheet(StyleManager.ONGLET_PIECE)
        bouton.setCursor(Qt.PointingHandCursor)
        if piece['conflit']:
            bouton.setIcon(qta.icon('fa5s.exclamation-triangle', color='#c0392b'))
            bouton.setIconSize(QSize(12, 12))
            bouton.setToolTip("Contradiction dans les liaisons de cette pièce")
        bouton.clicked.connect(lambda _=False, k=i: self.selectionnee.emit(k))
        ligne.addWidget(bouton)
        croix = None
        if piece['retirable']:
            croix = QPushButton(qta.icon('fa5s.times', color='#6c757d'), '')
            croix.setIconSize(QSize(10, 10))
            croix.setFixedSize(22, 22)
            croix.setAutoDefault(False)
            croix.setStyleSheet(StyleManager.ICON_BUTTON)
            croix.setToolTip(f"Retirer {piece['ref'] or 'cette pièce'} de l'import")
            croix.clicked.connect(lambda _=False, k=i: self.retiree.emit(k))
            ligne.addWidget(croix)
        self.boutons.append(bouton)
        self.croix.append(croix)
        return case

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, largeur):
        return self._flux.heightForWidth(largeur)

    def sizeHint(self):
        largeur = self.width() if self.width() > 200 else 900
        return QSize(largeur, self._flux.heightForWidth(largeur))

    def minimumSizeHint(self):
        return QSize(200, self.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()


class AlertesLiaisons(QWidget):
    """Contradictions (l'import est bloqué, un bouton les résout) et avertissements."""
    resolution = pyqtSignal(list)               # liens (ancienne, nouvelle) à retirer
    gestionnaire_demande = pyqtSignal(str)
    fiche_demandee = pyqtSignal(str)            # chemin de la carte à montrer

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pile = QVBoxLayout(self)
        self._pile.setContentsMargins(0, 0, 0, 0)
        self._pile.setSpacing(6)
        self._etat = None
        self.boutons: List[QPushButton] = []
        self.setVisible(False)

    def definir(self, conflits, infos) -> bool:
        """Rend True si l'affichage a changé."""
        etat = (conflits, infos)
        if etat == self._etat:
            return False
        self._etat = etat
        while self._pile.count():
            widget = self._pile.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.boutons = []
        for conflit in conflits:
            self._pile.addWidget(self._cadre(conflit))
        for texte in infos:
            label = QLabel(texte)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setStyleSheet(StyleManager.AVIS_ENVOI)
            self._pile.addWidget(label)
        self.setVisible(bool(conflits or infos))
        return True

    def _cadre(self, conflit) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName('alerteLiaisons')
        cadre.setStyleSheet(StyleManager.ALERTE_LIAISONS)
        contenu = QVBoxLayout(cadre)
        contenu.setContentsMargins(10, 7, 10, 7)
        contenu.setSpacing(5)
        tete = QHBoxLayout()
        icone = QLabel()
        icone.setPixmap(qta.icon('fa5s.exclamation-triangle', color='#c0392b').pixmap(14, 14))
        tete.addWidget(icone, 0, Qt.AlignTop)
        texte = QLabel("Import bloqué. " + conflit.texte)
        texte.setTextFormat(Qt.PlainText)
        texte.setWordWrap(True)
        texte.setStyleSheet(StyleManager.TEXTE_ALERTE_LIAISONS)
        tete.addWidget(texte, 1)
        contenu.addLayout(tete)
        if conflit.choix or conflit.en_base or conflit.fiches:
            ligne = QHBoxLayout()
            ligne.setContentsMargins(20, 0, 0, 0)
            for libelle, liens in conflit.choix:
                bouton = self._bouton(libelle, StyleManager.SECONDARY_COMPACT_BUTTON)
                bouton.clicked.connect(lambda _=False, l=liens: self.resolution.emit(l))
                ligne.addWidget(bouton)
            if conflit.en_base:
                bouton = self._bouton(f"Ouvrir {conflit.en_base} dans le gestionnaire de pièces…",
                                      StyleManager.LIEN_ACTION)
                bouton.clicked.connect(
                    lambda _=False, r=conflit.en_base: self.gestionnaire_demande.emit(r))
                ligne.addWidget(bouton)
            for libelle, chemin in conflit.fiches:
                bouton = self._bouton(libelle, StyleManager.LIEN_ACTION)
                bouton.clicked.connect(lambda _=False, c=chemin: self.fiche_demandee.emit(c))
                ligne.addWidget(bouton)
            ligne.addStretch(1)
            contenu.addLayout(ligne)
        return cadre

    def _bouton(self, texte: str, style: str) -> QPushButton:
        bouton = QPushButton(texte)
        bouton.setStyleSheet(style)
        bouton.setAutoDefault(False)
        bouton.setCursor(Qt.PointingHandCursor)
        self.boutons.append(bouton)
        return bouton
