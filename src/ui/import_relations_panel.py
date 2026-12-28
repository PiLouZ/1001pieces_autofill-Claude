"""Panneau « par groupes » de déclaration des relations entre réfs importées (Lot 2).

Agencement QSplitter : cartes à gauche (libellé, Obsolète, « remplace [base] »),
zone groupes à droite, récap sticky en bas.

Zone groupes (drag-drop) : un réservoir « Non groupées » + deux sections de boîtes :
- **Lignées de succession** : Courante éditable (lot/base/à créer) + membres (anciennes
  versions) + checkbox « Équivalente ».
- **Groupes d'équivalence** : membres (tous valides) + checkbox « Équivalent aux
  lignées cochées ».
La checkbox relie les ancres des groupes cochés (cf. `cross_anchor`). États dérivés via `derive`.

Widget autonome (testable offscreen).
"""

from PyQt5.QtCore import Qt, pyqtSignal, QStringListModel, QSize
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QCheckBox, QPushButton, QScrollArea, QCompleter, QSplitter, QSizePolicy,
    QListWidget, QListWidgetItem, QAbstractItemView, QTreeWidget, QTreeWidgetItem,
)
import qtawesome as qta

from ..services.import_relations import (
    Group, CardData, derive, count_planned_relations, cross_anchors, cross_anchor,
    conflits_remplacement, arbre_remplacements, raccords_lignee, remplacantes_des_cartes,
    KIND_SUCCESSION, KIND_EQUIVALENCE,
)
from ..utils.text_utils import decouper_refs
from ..core.config import pluralize
from .style_manager import StyleManager
from .ref_chips_input import RefSaisieLineEdit
from src.utils.pluriel import accorder

# Couleurs alignées sur les bannières du tableau principal (table_controller.py) :
# succession = famille BLEUE (#E3F2FD/#64B5F6/#0D47A1), équivalence = famille VIOLETTE
# (#F3E5F5/#CE93D8/#6A1B9A). Nuances par index pour distinguer plusieurs groupes.
_SUCC_COLORS = ["#0D47A1", "#1565C0", "#1976D2", "#1E88E5", "#42A5F5", "#5C6BC0"]
_EQUIV_COLORS = ["#6A1B9A", "#8E24AA", "#9C27B0", "#AB47BC", "#7B1FA2", "#BA68C8"]
# Fonds/bordures pâles officiels, partagés par les boîtes et les cartes courantes.
_SUCC_BG, _SUCC_BORDER = "#E3F2FD", "#64B5F6"
_EQUIV_BG, _EQUIV_BORDER = "#F3E5F5", "#CE93D8"


def _succ_color(i):
    return _SUCC_COLORS[i % len(_SUCC_COLORS)]


def _equiv_color(i):
    return _EQUIV_COLORS[i % len(_EQUIV_COLORS)]


# Réf « hors lot » saisie dans un cadre (v3.91.0) : déjà en base, ou nouvelle —
# créée en fantôme à l'import par add_supersession / add_equivalence. Marquée
# sur l'item (rôle conservé au glisser entre listes) : elle ne retourne jamais
# dans « Non groupées », réservé aux réfs du lot.
_ROLE_HORS_LOT = Qt.UserRole + 1
_INFOBULLE_HORS_LOT = ("Réf. hors lot (saisie) : déjà en base, ou créée en fantôme à l'import.\n"
                       "Glisser vers « Non groupées » la retire.")


def _item_ref(ref, hors_lot=False):
    """Item de liste pour une réf ; en italique si elle est hors lot."""
    it = QListWidgetItem(ref)
    if hors_lot:
        it.setData(_ROLE_HORS_LOT, True)
        f = it.font()
        f.setItalic(True)
        it.setFont(f)
        it.setIcon(qta.icon('fa5s.plus', color='#78909c'))
        it.setToolTip(_INFOBULLE_HORS_LOT)
    return it


def _est_hors_lot(item):
    return bool(item.data(_ROLE_HORS_LOT))


def _lbl(text, size=11, color="#495057", width=None, bold=False):
    w = QLabel(text)
    w.setStyleSheet(f"font-size: {size}px; color: {color}; border: none;"
                    + (" font-weight: bold;" if bold else ""))
    if width:
        w.setFixedWidth(width)
    return w


# ── Carte d'une référence ─────────────────────────────────────────────────────

class RefCard(QFrame):
    changed = pyqtSignal()

    def __init__(self, ref, filename="", is_solo=False, ref_model=None, parent=None):
        super().__init__(parent)
        self.ref = ref
        self.filename = filename
        self.is_solo = is_solo
        self._ref_model = ref_model
        self.setObjectName("refCard")
        self._build()

    def _build(self):
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)

        row1 = QHBoxLayout()
        row1.addWidget(_lbl(self.ref, size=12, color="#212121", bold=True))
        if not self.is_solo and self.filename:
            f = _lbl(self.filename, color="#666")
            f.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row1.addWidget(f, 1)
        else:
            row1.addStretch(1)
        self.head_badge = QLabel("")
        self.head_badge.setStyleSheet(StyleManager.SANS_BORDURE)
        row1.addWidget(self.head_badge)
        self.equiv_badge = QLabel("")
        self.equiv_badge.setStyleSheet(StyleManager.SANS_BORDURE)
        row1.addWidget(self.equiv_badge)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(_lbl("Libellé :"))
        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Description (optionnel)")
        row2.addWidget(self.desc_input, 1)
        self.obsolete_check = QCheckBox("Obsolète")
        self.obsolete_check.setStyleSheet("font-size: 11px; color: #c0392b; border: none;")
        self.obsolete_check.stateChanged.connect(lambda *_: self.changed.emit())
        row2.addWidget(self.obsolete_check)
        lay.addLayout(row2)

        self.base_toggle = QPushButton("▸ Cette réf remplace une réf en base")
        self.base_toggle.setFlat(True)
        self.base_toggle.setCursor(Qt.PointingHandCursor)
        self.base_toggle.setStyleSheet(
            "QPushButton { color: #0066cc; font-size: 11px; text-align: left;"
            " border: none; background: transparent; padding: 2px; }"
            "QPushButton:hover { text-decoration: underline; }")
        self.base_toggle.clicked.connect(self._toggle_base)
        lay.addWidget(self.base_toggle)

        self.base_zone = QWidget()
        bz = QHBoxLayout(self.base_zone)
        bz.setContentsMargins(12, 0, 4, 2)
        bz.addWidget(_lbl("Remplace (réf base) :", width=150))
        self.replaces_input = QLineEdit()
        self.replaces_input.setPlaceholderText("Ancienne réf en base")
        self.replaces_input.textChanged.connect(lambda *_: self.changed.emit())
        bz.addWidget(self.replaces_input, 1)
        self.base_zone.setVisible(False)
        lay.addWidget(self.base_zone)

        self.obs_hint = QLabel("")
        self.obs_hint.setStyleSheet("color: #9e9e9e; font-size: 11px; border: none;")
        self.obs_hint.setVisible(False)
        lay.addWidget(self.obs_hint)

        if self._ref_model is not None:
            comp = QCompleter(self._ref_model, self.replaces_input)
            comp.setCaseSensitivity(Qt.CaseInsensitive)
            comp.setFilterMode(Qt.MatchContains)
            self.replaces_input.setCompleter(comp)

    def _toggle_base(self):
        vis = not self.base_zone.isVisible()
        self.base_zone.setVisible(vis)
        self.base_toggle.setText(("▾" if vis else "▸") + " Cette réf remplace une réf en base")

    def get_card(self):
        return CardData(ref=self.ref,
                        is_obsolete=self.obsolete_check.isChecked(),
                        base_replaces=(self.replaces_input.text().strip() or None))

    def apply_derived(self, is_courante, succ_gi, equiv_gi, obsolete_via_group):
        color = _succ_color(succ_gi) if succ_gi is not None else None
        border = f"border-left: 4px solid {color};" if color else ""
        self.setStyleSheet(
            f"#refCard {{ background: white; border: 1px solid #e9ecef; {border} border-radius: 4px; }}")
        if is_courante:
            self.head_badge.setPixmap(qta.icon('fa5s.crown', color='#1565C0').pixmap(12, 12))
            self.head_badge.setToolTip("Courante d'une lignée")
        else:
            self.head_badge.clear()
        if equiv_gi is not None:
            self.equiv_badge.setText("●")
            self.equiv_badge.setStyleSheet(f"color: {_equiv_color(equiv_gi)}; border: none; font-size: 14px;")
            self.equiv_badge.setToolTip("Membre d'un groupe d'équivalence")
        else:
            self.equiv_badge.setText("")
        if obsolete_via_group and not self.obsolete_check.isChecked():
            self.obs_hint.setText("→ deviendra obsolète (ancienne version)")
            self.obs_hint.setVisible(True)
        else:
            self.obs_hint.setVisible(False)


# ── Listes de pastilles drag-drop ─────────────────────────────────────────────

class _RefList(QListWidget):
    dropped = pyqtSignal()
    # Réfs déposées depuis HORS des listes (pastille d'un champ « Remplacée
    # par », v3.97.1) : traitées comme une saisie (cf. GroupsZone.ajouter_refs).
    refs_deposees = pyqtSignal(list)

    def __init__(self, parent=None, expanding=False):
        super().__init__(parent)
        self._accepte_texte_externe = expanding   # cadres oui, réservoir non
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setFlow(QListWidget.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.Adjust)
        if expanding:
            # Zone de dépôt d'une boîte de groupe : occupe toute la hauteur dispo
            self.setMinimumHeight(110)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        else:
            # Réservoir « Non groupées » : bandeau compact de pastilles
            self.setMaximumHeight(80)
        self.setSpacing(2)
        self.setIconSize(QSize(9, 9))   # « + » discret des réfs hors lot
        # Contour fin inchangé + léger fond translucide pour distinguer la zone ;
        # chaque réf est rendue comme un badge (pastille blanche arrondie).
        self.setStyleSheet(
            "QListWidget { border: 1px dashed #b0bec5; border-radius: 6px;"
            " background: rgba(96,125,139,0.07); }"
            "QListWidget::item { background: #ffffff; border: 1px solid #cfd8dc;"
            " border-radius: 10px; padding: 2px 9px; margin: 2px; color: #263238; }"
            "QListWidget::item:selected { background: #e3f2fd;"
            " border: 1px solid #64b5f6; color: #0d47a1; }")

    def _refs_externes(self, event):
        if (not self._accepte_texte_externe or isinstance(event.source(), QListWidget)
                or not event.mimeData().hasText()):
            return []
        return decouper_refs(event.mimeData().text())

    def dragEnterEvent(self, event):
        if self._refs_externes(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._refs_externes(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        refs = self._refs_externes(event)
        if refs:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.refs_deposees.emit(refs)
            return
        super().dropEvent(event)
        self.dropped.emit()

    def mimeData(self, items):
        # Enrichit le mime interne (déplacements liste→liste préservés) d'un
        # texte simple, pour que le champ « Courante » puisse lire la réf déposée.
        md = super().mimeData(items)
        if items:
            md.setText(items[0].text())
        return md

    def refs(self):
        return [self.item(i).text() for i in range(self.count())]


class _CouranteLineEdit(QLineEdit):
    """Champ de saisie de la courante acceptant le dépôt d'une réf (glisser)."""
    ref_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasText():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasText():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasText():
            txt = e.mimeData().text().strip()
            if txt:
                e.setDropAction(Qt.CopyAction)  # ne pas vider la liste source
                e.accept()
                self.ref_dropped.emit(txt)
                return
        super().dropEvent(e)


# ── Boîte d'un groupe ─────────────────────────────────────────────────────────

class GroupBox(QFrame):
    changed = pyqtSignal()
    remove_requested = pyqtSignal(object)
    empty_requested = pyqtSignal(object)
    refs_saisies = pyqtSignal(object, list)   # (boîte, réfs tapées dans le champ d'ajout)

    def __init__(self, kind, index, ref_model=None, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.index = index
        self._ref_model = ref_model
        self.setObjectName("groupBox")
        self._build()

    def _build(self):
        self.setFrameShape(QFrame.StyledPanel)
        is_succ = self.kind == KIND_SUCCESSION
        col = _succ_color(self.index) if is_succ else _equiv_color(self.index)
        bg = _SUCC_BG if is_succ else _EQUIV_BG
        border = _SUCC_BORDER if is_succ else _EQUIV_BORDER
        self.setStyleSheet(
            f"#groupBox {{ background: {bg}; border: 1px solid {border};"
            f" border-left: 4px solid {col}; border-radius: 4px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(3)

        is_succ = self.kind == KIND_SUCCESSION
        self.courante_input = None      # uniquement pour les lignées de succession
        self.cross_check = None         # « équivalente entre groupes » (lignées ET groupes)

        head = QHBoxLayout()
        name = "Lignée" if is_succ else "Groupe"
        head.addWidget(_lbl(f"{name} {self.index + 1}", color=col, bold=True))
        head.addStretch(1)
        # Actions en icônes discrètes (anciens liens texte « vider » / « suppr »)
        empty = QPushButton()
        empty.setIcon(qta.icon('fa5s.eraser', color='#6c757d'))
        empty.setIconSize(QSize(11, 11))
        empty.setToolTip("Vider : renvoyer les réfs vers « Non groupées »")
        empty.setStyleSheet(StyleManager.PANEL_ICON_BUTTON)
        empty.clicked.connect(lambda: self.empty_requested.emit(self))
        head.addWidget(empty)
        rem = QPushButton()
        rem.setIcon(qta.icon('fa5s.trash-alt', color='#c0392b'))
        rem.setIconSize(QSize(11, 11))
        rem.setToolTip("Supprimer ce cadre (ses réfs retournent dans « Non groupées »)")
        rem.setStyleSheet(StyleManager.PANEL_ICON_BUTTON)
        rem.clicked.connect(lambda: self.remove_requested.emit(self))
        head.addWidget(rem)
        lay.addLayout(head)

        if is_succ:
            # Courante = réf récente qui remplace les anciennes (notion propre à la succession)
            crow = QHBoxLayout()
            crow.addWidget(_lbl("Courante :", width=72))
            # QLineEdit simple (et non QComboBox éditable : dans le thème réel de
            # l'app, le sous-champ d'un combo éditable rend le texte illisible —
            # les QLineEdit ordinaires, eux, s'affichent correctement).
            self.courante_input = _CouranteLineEdit()
            self.courante_input.setPlaceholderText("réf récente (lot, base ou à créer)")
            self.courante_input.setToolTip("Saisir, choisir, ou glisser une réf ici.")
            self.courante_input.setStyleSheet(
                "background: #ffffff; color: #212121; padding: 3px 8px;")
            self.courante_input.textChanged.connect(lambda *_: self.changed.emit())
            self.courante_input.ref_dropped.connect(self._on_courante_dropped)
            crow.addWidget(self.courante_input, 1)
            lay.addLayout(crow)

            # Équivalence inter-lignées : sur sa propre ligne (libellé long)
            self.cross_check = QCheckBox("≡ Équivalente (inter-lignées)")
            self.cross_check.setToolTip(
                "Cochez cette case sur plusieurs lignées pour déclarer leurs courantes\n"
                "équivalentes entre elles (même appareil, marques différentes).\n"
                "Cochez-la aussi sur un groupe d'équivalence pour l'y rattacher.")
            hint = "Anciennes versions (glissez ici ; double-clic = courante) :"
        else:
            # Rattacher un groupe de réfs interchangeables à une lignée : sans
            # cette case, le groupe reste isolé de la chaîne de succession
            # (cas réel du 2026-10-08 : 758973779 ≡ 278449 sans lien vers C00273284).
            self.cross_check = QCheckBox("≡ Équivalent aux lignées cochées")
            self.cross_check.setToolTip(
                "Cochez cette case ET « Équivalente (inter-lignées) » sur une lignée :\n"
                "les réfs de ce groupe deviennent équivalentes à sa courante\n"
                "(et, par la chaîne, à ses anciennes versions).")
            hint = "Réfs interchangeables (glissez ici) :"
        self.cross_check.setStyleSheet(f"font-size: 11px; border: none; color: {_EQUIV_COLORS[0]};")
        self.cross_check.stateChanged.connect(lambda *_: self.changed.emit())
        lay.addWidget(self.cross_check)
        lay.addWidget(_lbl(hint, size=10, color="#607d8b"))

        self.members = _RefList(expanding=True)
        self.members.dropped.connect(self.changed)
        self.members.refs_deposees.connect(lambda refs: self.refs_saisies.emit(self, refs))
        if is_succ:
            # Double-clic sur une réf → la renseigne comme courante (visible dans
            # le champ). La réf RESTE dans la zone (l'app ne la traite pas comme
            # obsolète puisqu'elle est aussi la courante).
            self.members.itemDoubleClicked.connect(self._promote_member)
        lay.addWidget(self.members, 1)

        # Saisie de réfs hors lot (en base ou nouvelles → fantômes) : pour les
        # pièces connues sans liste d'appareils. Séparateur : espace.
        self.saisie_refs = RefSaisieLineEdit()
        self.saisie_refs.setPlaceholderText(
            "+ ajouter des réfs hors lot…")
        self.saisie_refs.setToolTip(
            "Ajouter des réfs absentes des fichiers importés : déjà en base,\n"
            "ou nouvelles (créées en fantôme à l'import). Espace ou Entrée pour valider.\n"
            "Une réf du lot tapée ici est simplement déplacée dans ce cadre.")
        self.saisie_refs.setStyleSheet(
            "background: #ffffff; color: #212121; padding: 3px 8px; font-size: 11px;")
        self.saisie_refs.refs_saisies.connect(lambda refs: self.refs_saisies.emit(self, refs))
        if self._ref_model is not None:
            comp_saisie = QCompleter(self._ref_model, self.saisie_refs)
            comp_saisie.setCaseSensitivity(Qt.CaseInsensitive)
            comp_saisie.setFilterMode(Qt.MatchContains)
            self.saisie_refs.setCompleter(comp_saisie)
        lay.addWidget(self.saisie_refs)

        if is_succ:
            # Complétion : réfs du lot (alimentées par set_courante_options) + base
            self._base_refs_list = (self._ref_model.stringList()
                                    if self._ref_model is not None else [])
            self._courante_model = QStringListModel(list(self._base_refs_list), self)
            comp = QCompleter(self._courante_model, self.courante_input)
            comp.setCaseSensitivity(Qt.CaseInsensitive)
            comp.setFilterMode(Qt.MatchContains)
            self.courante_input.setCompleter(comp)

    def set_courante_options(self, refs):
        """Met à jour les suggestions de complétion (réfs du lot d'abord, puis base).
        Ne touche pas au texte saisi."""
        if self.courante_input is None:
            return
        seen, combined = set(), []
        for r in list(refs) + list(getattr(self, '_base_refs_list', [])):
            if r and r not in seen:
                seen.add(r); combined.append(r)
        self._courante_model.setStringList(combined)

    def _on_courante_dropped(self, ref):
        """Réf glissée sur le champ Courante (la source n'est pas vidée)."""
        if self.courante_input is not None:
            self.courante_input.setText(ref)
            self.changed.emit()

    def _promote_member(self, item):
        """Double-clic sur une réf → la renseigne comme courante (visible dans le
        champ), SANS la retirer de la zone. La dérivation/application ne la traite
        pas comme obsolète puisqu'elle est aussi la courante. Réservé aux lignées."""
        if self.courante_input is None:
            return
        self.courante_input.setText(item.text())
        self.changed.emit()

    def nom(self):
        return f"{'lignée' if self.kind == KIND_SUCCESSION else 'groupe'} {self.index + 1}"

    def to_group(self):
        return Group(kind=self.kind,
                     courante=((self.courante_input.text().strip() or None)
                               if self.courante_input is not None else None),
                     members=self.members.refs(),
                     cross_equivalent=self.cross_check.isChecked())


# ── Zone des groupes ──────────────────────────────────────────────────────────

class GroupsZone(QWidget):
    changed = pyqtSignal()
    # Le dialogue d'import montre lui-même les contradictions : pas une 2ᵉ fois ici
    conflits_signales_ailleurs = False

    def __init__(self, refs, ref_model=None, parent=None):
        super().__init__(parent)
        self._all_refs = list(refs)
        self._ref_model = ref_model
        self._succ_boxes = []
        self._equiv_boxes = []
        # Cartes des fichiers (Obsolète, « Remplacée par ») : tenues par le
        # dialogue d'import, transmises par set_cards pour le récap et les alertes.
        self._cards = []
        self._build()

    _RESERVOIR_H_VIDE, _RESERVOIR_H_MAX = 30, 80

    def _ajuster_reservoir(self, *_):
        self.reservoir.setMaximumHeight(
            self._RESERVOIR_H_MAX if self.reservoir.count() else self._RESERVOIR_H_VIDE)

    def definir_courante(self, ref_fichier, courante):
        """Double-clic sur la remplaçante d'une carte (v3.97.2) : elle devient la
        courante de la lignée qui contient le fichier, à défaut de la première
        lignée sans courante. Rien si aucune ne convient. Renvoie la boîte."""
        cible = next((b for b in self._succ_boxes if ref_fichier in b.members.refs()), None)
        if cible is None:
            cible = next((b for b in self._succ_boxes
                          if not b.courante_input.text().strip()), None)
        if cible is None:
            return None
        cible.courante_input.setText(courante)
        return cible

    def set_cards(self, cards):
        """Données des cartes de fichiers (List[CardData]) ; rafraîchit le récap."""
        self._cards = list(cards or [])
        self.changed.emit()

    def cartes(self):
        return list(self._cards)

    def retirer_refs(self, box, refs):
        """Sort des réfs d'un cadre ; celles du lot reviennent dans « Non groupées »."""
        for i in reversed(range(box.members.count())):
            if box.members.item(i).text() in refs:
                item = box.members.takeItem(i)
                if not _est_hors_lot(item):
                    self.reservoir.addItem(QListWidgetItem(item.text()))
        self.changed.emit()

    def conflits(self):
        """Remplacements contradictoires (bloquants à la validation)."""
        return conflits_remplacement(self.groups(), self._cards)

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Filtrer une réf…")
        self._filter.addAction(qta.icon('fa5s.search', color='#888'), QLineEdit.LeadingPosition)
        self._filter.textChanged.connect(self._apply_filter)
        lay.addWidget(self._filter)

        # Réservoir « Non groupées » en ligne, pleine largeur, en haut
        tete_reservoir = QHBoxLayout()
        tete_reservoir.setContentsMargins(0, 0, 0, 0)
        tete_reservoir.addWidget(_lbl("Non groupées", bold=True))
        tete_reservoir.addWidget(_lbl("⌘ ou Maj + clic : plusieurs réfs, glissées ensemble",
                                      size=10, color="#90a4ae"))
        tete_reservoir.addStretch(1)
        lay.addLayout(tete_reservoir)
        self.reservoir = _RefList()
        for r in self._all_refs:
            self.reservoir.addItem(QListWidgetItem(r))
        # Avant `changed` : le récap ne doit pas compter une réf hors lot déposée ici.
        self.reservoir.dropped.connect(self._purger_hors_lot_reservoir)
        self.reservoir.dropped.connect(self.changed)
        lay.addWidget(self.reservoir)
        # Vide, le réservoir se réduit à une bande de dépôt : la hauteur revient
        # aux cadres des lignées (rognés sur un écran de portable, v3.97.2).
        self.changed.connect(self._ajuster_reservoir)

        # Deux colonnes côte à côte : succession (gauche) | équivalence (droite),
        # chacune avec son propre ascenseur vertical.
        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(6)

        # Checkbox « toutes les lignées équivalentes » : coche les lignées
        # existantes ET pré-coche les futures (cf add_group).
        self.all_equiv_check = QCheckBox("Toutes les lignées équivalentes entre elles")
        self.all_equiv_check.setStyleSheet("font-size: 11px; border: none;")
        self.all_equiv_check.setToolTip(
            "Coche « Équivalente (inter-lignées) » sur toutes les lignées,\n"
            "présentes et à venir (courantes de marques ≠ déclarées équivalentes).")
        self.all_equiv_check.stateChanged.connect(self._on_all_equiv_toggled)
        # La case est placée SOUS les deux colonnes et non dans celle des lignées :
        # sinon la colonne des lignées perdait sa hauteur et les cadres colorés
        # (lignée / groupe) n'étaient pas alignés.
        self._succ_lay, succ_col = self._build_group_column(
            "Lignées de succession", _SUCC_COLORS[1],
            "+ Nouvelle lignée", lambda: self.add_group(KIND_SUCCESSION))
        cols.addWidget(succ_col, 1)

        self._equiv_lay, equiv_col = self._build_group_column(
            "Groupes d'équivalence", _EQUIV_COLORS[0],
            "+ Nouveau groupe d'équivalence", lambda: self.add_group(KIND_EQUIVALENCE))
        cols.addWidget(equiv_col, 1)

        lay.addLayout(cols, 1)
        lay.addWidget(self.all_equiv_check)

        # Arbre des remplacements (v3.97.1) : ce que les lignées ET les
        # « Remplacée par » des cartes produiront, racine = courante finale.
        self.arbre_titre = _lbl("Arbre des remplacements", bold=True, color=_SUCC_COLORS[1])
        lay.addWidget(self.arbre_titre)
        self.arbre = QTreeWidget()
        self.arbre.setColumnCount(2)
        self.arbre.setHeaderHidden(True)
        self.arbre.setRootIsDecorated(True)
        self.arbre.setSelectionMode(QAbstractItemView.NoSelection)
        self.arbre.setFocusPolicy(Qt.NoFocus)
        # Hauteur ajustée au contenu (cf. _maj_arbre) : les cadres des lignées et
        # groupes gardent la priorité sur la hauteur disponible.
        self.arbre.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.arbre.setStyleSheet(
            "QTreeWidget { background: #ffffff; border: 1px solid #dee2e6;"
            " border-radius: 4px; font-size: 11px; color: #263238; }")
        lay.addWidget(self.arbre)
        self.arbre_titre.setVisible(False)
        self.arbre.setVisible(False)

        # Récap en direct : ce qui SERA réellement appliqué à l'import (successions /
        # équivalences / non groupées) + avertissements sur les déclarations sans effet
        # (case cochée mais aucune équivalence produite, lignée sans courante, etc.).
        # C'est le filet contre les « no-op silencieux » : sans lui, une case peut
        # rester cochée alors qu'elle ne produira rien.
        self.recap_label = QLabel("")
        self.recap_label.setWordWrap(True)
        self.recap_label.setStyleSheet(
            "background: #f1f3f5; border: 1px solid #dee2e6; border-radius: 4px;"
            " padding: 5px; font-size: 11px; color: #333;")
        lay.addWidget(self.recap_label)
        self.warnings_label = QLabel("")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.setStyleSheet(
            "background: #fff3e0; border: 1px solid #ffb74d; border-radius: 4px;"
            " padding: 5px; font-size: 11px; color: #e65100;")
        self.warnings_label.setVisible(False)
        lay.addWidget(self.warnings_label)
        self.changed.connect(self._update_recap)

        # Pré-création d'une lignée vide + un groupe d'équivalence vide, pour que
        # l'utilisateur puisse glisser directement des réfs sans cliquer sur « + »
        # au préalable. Une boîte vide reste retirable (croix) et est ignorée par
        # derive()/apply_relations() (aucun member ni courante).
        self.add_group(KIND_SUCCESSION)
        self.add_group(KIND_EQUIVALENCE)
        self._groupe_auto_cree = False   # groupe de « Toutes équivalentes » créé par la case
        self._update_recap()

    def _build_group_column(self, title, color, btn_text, on_add, extra_widget=None):
        """Construit une colonne (titre + zone scrollable de boîtes + bouton d'ajout).
        `extra_widget` = widget optionnel inséré avant le bouton d'ajout.
        Retourne (layout_d_ancrage_des_boîtes, widget_colonne)."""
        col = QWidget()
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        cl.addWidget(_lbl(title, bold=True, color=color))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Fond transparent + sans cadre : la zone d'ascenseur ne doit pas afficher
        # de rectangle gris bordé.
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet(StyleManager.ZONE_DEFILEMENT_NUE)
        scroll.viewport().setAutoFillBackground(False)
        anchor = QWidget()
        anchor.setStyleSheet(StyleManager.FOND_TRANSPARENT)
        anchor_lay = QVBoxLayout(anchor)
        anchor_lay.setContentsMargins(2, 2, 2, 2)
        anchor_lay.setSpacing(4)
        anchor_lay.setAlignment(Qt.AlignTop)
        scroll.setWidget(anchor)
        cl.addWidget(scroll, 1)

        if extra_widget is not None:
            cl.addWidget(extra_widget)

        btn = QPushButton(btn_text)
        btn.clicked.connect(on_add)
        cl.addWidget(btn)
        return anchor_lay, col

    def _on_all_equiv_toggled(self, *_):
        """Applique l'état de la checkbox à toutes les lignées existantes."""
        checked = self.all_equiv_check.isChecked()
        for b in self._succ_boxes:
            if b.cross_check is not None:
                b.cross_check.setChecked(checked)
        # Émettre même sans lignée : le récap et l'état des cases du dialogue
        # doivent réagir à la coche elle-même (cas « cochée mais sans effet »).
        self.changed.emit()

    def add_group(self, kind):
        boxes = self._succ_boxes if kind == KIND_SUCCESSION else self._equiv_boxes
        layout = self._succ_lay if kind == KIND_SUCCESSION else self._equiv_lay
        box = GroupBox(kind, len(boxes), ref_model=self._ref_model)
        box.changed.connect(self.changed)
        box.remove_requested.connect(self._remove_box)
        box.empty_requested.connect(self._empty_box)
        box.members.dropped.connect(self.changed)
        box.refs_saisies.connect(self.ajouter_refs)
        # Pré-coche « Équivalente » si la checkbox globale est active
        if (kind == KIND_SUCCESSION and box.cross_check is not None
                and getattr(self, 'all_equiv_check', None) is not None
                and self.all_equiv_check.isChecked()):
            box.cross_check.setChecked(True)
        boxes.append(box)
        layout.addWidget(box)
        self.changed.emit()
        return box

    def grouper_en_equivalence(self):
        """Réunit les réfs encore *non groupées* (réservoir) dans un groupe
        d'équivalence : le premier groupe vide (celui de l'ouverture), sinon un
        nouveau. Un groupe déjà commencé (réfs, ou case « Équivalent aux lignées
        cochées ») n'est jamais complété d'office.
        Retourne le groupe rempli (ou None si réservoir vide)."""
        refs = self.reservoir.refs()
        if not refs:
            return None
        box = next((b for b in self._equiv_boxes
                    if not b.members.refs() and not b.cross_check.isChecked()), None)
        self._groupe_auto_cree = box is None
        if box is None:
            box = self.add_group(KIND_EQUIVALENCE)
        self.reservoir.clear()
        for r in refs:
            box.members.addItem(QListWidgetItem(r))
        self.changed.emit()
        return box

    def defaire_equivalence_auto(self, box):
        """Case « Toutes équivalentes » décochée : les membres retournent au
        réservoir. Le groupe n'est retiré que si la case l'avait créé ; celui qui
        existait avant est seulement vidé, il reste une zone de dépôt."""
        if box is None or box not in self._equiv_boxes:
            return
        if self._groupe_auto_cree:
            self._remove_box(box)
        else:
            self._empty_box(box)

    def ajouter_refs(self, box, refs):
        """Ajoute au cadre `box` des réfs tapées dans son champ de saisie.

        - Réf du lot : DÉPLACÉE depuis là où elle est (réservoir ou autre cadre),
          comme un glisser — jamais dupliquée.
        - Réf hors lot (en base ou nouvelle) : ajoutée en italique ; si elle était
          déjà saisie dans un autre cadre, elle y est retirée (une réf, un cadre).
        """
        lot = set(self._all_refs)
        listes = [self.reservoir] + [b.members for b in self.all_boxes()]
        courante = (box.courante_input.text().strip()
                    if box.courante_input is not None else "")
        for ref in refs:
            if ref in box.members.refs():
                continue
            if ref == courante and ref not in lot:
                continue   # la courante n'est pas sa propre ancienne version
            for lst in listes:
                if lst is box.members:
                    continue
                for i in reversed(range(lst.count())):
                    if lst.item(i).text() == ref:
                        lst.takeItem(i)
            box.members.addItem(_item_ref(ref, hors_lot=ref not in lot))
        self.changed.emit()

    def refs_hors_lot(self):
        """Réfs hors lot saisies dans les cadres (ordre d'affichage, sans doublon)."""
        out = []
        for b in self.all_boxes():
            for i in range(b.members.count()):
                it = b.members.item(i)
                if _est_hors_lot(it) and it.text() not in out:
                    out.append(it.text())
        return out

    def _purger_hors_lot_reservoir(self):
        """« Non groupées » = réfs du lot uniquement : une réf hors lot qui y est
        glissée est retirée (elle n'a pas de fichier, elle n'existe que par le cadre)."""
        for i in reversed(range(self.reservoir.count())):
            if _est_hors_lot(self.reservoir.item(i)):
                self.reservoir.takeItem(i)

    def _rendre_au_reservoir(self, box):
        """Renvoie les réfs du lot d'un cadre vers « Non groupées » ; les réfs
        hors lot sont abandonnées (elles n'appartiennent à aucun fichier)."""
        for i in range(box.members.count()):
            it = box.members.item(i)
            if not _est_hors_lot(it):
                self.reservoir.addItem(QListWidgetItem(it.text()))

    def _empty_box(self, box):
        self._rendre_au_reservoir(box)
        box.members.clear()
        self.changed.emit()

    def _remove_box(self, box):
        self._rendre_au_reservoir(box)
        boxes = self._succ_boxes if box.kind == KIND_SUCCESSION else self._equiv_boxes
        if box in boxes:
            boxes.remove(box)
        box.setParent(None)
        # ré-indexer
        for i, b in enumerate(boxes):
            b.index = i
        self.changed.emit()

    def _apply_filter(self, text):
        text = (text or "").strip().lower()
        lists = [self.reservoir] + [b.members for b in self._succ_boxes + self._equiv_boxes]
        for lst in lists:
            for i in range(lst.count()):
                it = lst.item(i)
                it.setHidden(bool(text) and text not in it.text().lower())

    def groups(self):
        # Les boîtes vides pré-créées (une lignée + un groupe d'équivalence ouverts
        # à l'affichage pour que l'utilisateur dépose directement ses réfs) ne sont
        # PAS des relations réelles : on ne collecte que les groupes porteurs d'une
        # courante OU d'au moins un membre. (Cf. « zones vides ignorées au traitement ».)
        return [g for g in (b.to_group() for b in self._succ_boxes + self._equiv_boxes)
                if g.courante or g.members]

    def all_boxes(self):
        return self._succ_boxes + self._equiv_boxes

    def planned_counts(self):
        """Relations qui seront réellement appliquées à l'import (état courant)."""
        return count_planned_relations(self.groups(), self._cards)

    def warnings(self):
        """Déclarations actuellement sans effet ou contradictoires (liste de
        messages, vide si tout va bien). Les contradictions viennent en tête."""
        msgs = list(self.conflits())
        groups = self.groups()
        n_courantes = sum(1 for g in groups if g.kind == KIND_SUCCESSION and g.courante)
        cross = set(cross_anchors(groups))
        for g in groups:
            if g.kind == KIND_SUCCESSION and g.members and not g.courante:
                msgs.append(f"Une lignée contient {pluralize(len(g.members), 'réf')} mais "
                            "n'a pas de courante : aucune succession ne sera créée.")
            elif g.kind == KIND_EQUIVALENCE:
                effective = set(g.members) | ({g.courante} if g.courante else set())
                # Une seule réf mais cochée « Équivalent aux lignées cochées » avec au
                # moins une autre ancre : elle rejoint l'équivalence croisée, qui SERA
                # créée (le récap le compte) — l'alerte contredisait le récap.
                rejoint_croisee = (g.cross_equivalent and cross_anchor(g) in cross
                                   and len(cross) >= 2)
                if len(effective) == 1 and not rejoint_croisee:
                    msgs.append("Un groupe d'équivalence ne contient qu'une seule réf : "
                                "aucune équivalence ne sera créée.")
        cross_msg = self._cross_warning(cross)
        if cross_msg:
            msgs.append(cross_msg)
        elif self.all_equiv_check.isChecked() and n_courantes < 2:
            msgs.append("« Toutes les lignées équivalentes entre elles » est cochée mais "
                        "moins de deux lignées ont une courante : aucune équivalence "
                        "ne sera créée par cette case.")
        return msgs

    _ARBRE_LIGNES_MAX = 8      # au-delà, l'arbre défile

    def _maj_arbre(self):
        """Reconstruire l'arbre des remplacements (masqué s'il n'y a aucun lien)."""
        if not hasattr(self, 'arbre'):
            return
        foret = arbre_remplacements(self.groups(), self._cards)
        lot = set(self._all_refs)
        self.arbre.clear()

        def _item(parent, ref, enfants, racine=False):
            note = "courante" if racine else ""
            if ref not in lot:
                note = (note + " · " if note else "") + "hors lot"
            it = QTreeWidgetItem(parent, [ref, note])
            if racine:
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
                it.setForeground(0, Qt.darkBlue)
            it.setForeground(1, Qt.gray)
            for e, sous in enfants:
                _item(it, e, sous)
            return it

        for ref, enfants in foret:
            _item(self.arbre, ref, enfants, racine=True)
        self.arbre.expandAll()
        self.arbre.resizeColumnToContents(0)
        n_lignes, it = 0, self.arbre.topLevelItem(0)
        while it is not None:
            n_lignes += 1
            it = self.arbre.itemBelow(it)
        h_ligne = self.arbre.sizeHintForRow(0) if n_lignes else 0
        self.arbre.setFixedHeight(min(self._ARBRE_LIGNES_MAX, n_lignes) * max(h_ligne, 1)
                                  + 2 * self.arbre.frameWidth() + 4)
        visible = bool(foret)
        self.arbre_titre.setVisible(visible)
        self.arbre.setVisible(visible)

    def _marquer_raccords(self):
        """Dans les lignées, signaler les réfs déjà remplacées sur leur carte :
        leur chaîne est raccordée à la courante par sa fin (icône + infobulle)."""
        remplacantes = remplacantes_des_cartes(self._cards)
        for b in self._succ_boxes:
            g = b.to_group()
            raccords = raccords_lignee(g, remplacantes)
            for i in range(b.members.count()):
                it = b.members.item(i)
                if _est_hors_lot(it):
                    continue
                ref = it.text()
                if ref in raccords:
                    chaine, cur = [ref], ref
                    while cur in remplacantes and cur != raccords[ref]:
                        cur = remplacantes[cur]
                        chaine.append(cur)
                    if raccords[ref] != g.courante:
                        chaine.append(g.courante)
                    via = (f"direct ({ref} → {g.courante})" if len(chaine) == 2
                           else "via " + " → ".join(chaine[1:-1]))
                    it.setIcon(qta.icon('fa5s.link', color='#1565C0'))
                    it.setToolTip("Remplacée sur sa carte — raccordée à la courante "
                                  f"{via}.\n" + " → ".join(chaine))
                else:
                    it.setIcon(QIcon())
                    it.setToolTip("")

    def _cross_warning(self, cross):
        """Alerte « équivalence croisée sans effet », qui nomme la cause réelle.

        L'équivalence croisée relie UNE réf par cadre coché (son ancre : courante
        d'une lignée, 1re réf ou courante d'un groupe) ; il en faut au moins deux.
        Raisonne sur les CADRES (et non sur groups(), qui écarte les cadres vides) :
        un cadre coché mais vide est justement la cause la plus fréquente. L'ancien
        texte (« moins de deux lignées ou groupes sont cochés ») était faux à la
        lettre quand deux cadres étaient cochés dont un vide.
        """
        coches = [b for b in self.all_boxes()
                  if b.cross_check is not None and b.cross_check.isChecked()]
        if not coches or len(cross) >= 2:
            return None

        def nom(b):
            return f"« {'Lignée' if b.kind == KIND_SUCCESSION else 'Groupe'} {b.index + 1} »"

        vides, sans_courante, participants = [], [], []
        for b in coches:
            g = b.to_group()
            ancre = cross_anchor(g)
            if not g.members and not g.courante:
                vides.append(b)
            elif ancre is None:
                sans_courante.append(b)       # lignée avec réfs mais sans courante
            else:
                participants.append((b, ancre))

        causes = []
        if vides:
            noms = ", ".join(nom(b) for b in vides)
            if len(vides) == 1:
                accord = "cochée" if vides[0].kind == KIND_SUCCESSION else "coché"
                causes.append(f"{noms} est {accord} mais vide")
            else:
                causes.append(f"{noms} sont cochés mais vides")
        if sans_courante:
            noms = ", ".join(nom(b) for b in sans_courante)
            causes.append(f"{noms} {'est cochée mais n’a pas de courante' if len(sans_courante) == 1 else 'sont cochées mais sans courante'}")
        if len(participants) == 1:
            b, ancre = participants[0]
            seul = "seule" if b.kind == KIND_SUCCESSION else "seul"
            causes.append(f"{seul} {nom(b)} ({ancre}) participe")
        elif not participants:
            causes.append("aucun cadre coché ne porte de réf")

        if vides:
            conseil = "Glissez une réf dans le cadre vide ou cochez une autre lignée."
        elif sans_courante:
            conseil = "Renseignez la courante de la lignée."
        else:
            conseil = "Cochez une autre lignée ou un autre groupe."
        texte = " ; ".join(causes)
        return f"{texte[0].upper()}{texte[1:]} : aucune équivalence croisée ne sera créée. {conseil}"

    def _update_recap(self, *_):
        """Rafraîchir le récap (ce qui sera appliqué) + avertissements + grisage
        de la case « Toutes les lignées équivalentes » quand elle serait sans effet."""
        if not hasattr(self, 'recap_label'):
            return   # appelé pendant _build, avant la création du récap
        counts = self.planned_counts()
        parts = [
            f"Sera appliqué : {pluralize(counts['successions'], 'succession')}",
            pluralize(counts['equivalences'], 'équivalence'),
            pluralize(counts['obsoletes'], 'obsolète'),
        ]
        n_reservoir = self.reservoir.count()
        if n_reservoir:
            parts.append(f"{pluralize(n_reservoir, 'réf non groupée', 'réfs non groupées')}")
        n_hors_lot = len(self.refs_hors_lot())
        if n_hors_lot:
            parts.append(pluralize(n_hors_lot, 'réf hors lot', 'réfs hors lot'))
        self.recap_label.setText(" · ".join(parts))

        msgs = self.warnings()
        if self.conflits_signales_ailleurs:
            conflits = self.conflits()
            msgs = [m for m in msgs if m not in conflits]
        self.warnings_label.setText("\n".join(f"• {m}" for m in msgs))
        self.warnings_label.setVisible(bool(msgs))

        self._maj_arbre()
        self._marquer_raccords()

        # Case « Toutes les lignées équivalentes » : sans effet sous 2 lignées avec
        # courante → grisée (mais jamais verrouillée cochée : décochable en tout temps).
        n_courantes = sum(1 for b in self._succ_boxes
                          if b.courante_input is not None
                          and b.courante_input.text().strip())
        active = self.all_equiv_check.isChecked() or n_courantes >= 2
        self.all_equiv_check.setEnabled(active)
        if active:
            self.all_equiv_check.setToolTip(
                "Coche « Équivalente (inter-lignées) » sur toutes les lignées,\n"
                "présentes et à venir (courantes de marques ≠ déclarées équivalentes).")
        else:
            self.all_equiv_check.setToolTip(
                "Nécessite au moins deux lignées avec une courante renseignée\n"
                "(elle relie les courantes des lignées entre elles).")


# ── Panneau global ────────────────────────────────────────────────────────────

class RelationsPanel(QWidget):
    def __init__(self, refs, is_solo=False, base_refs=None, parent=None):
        super().__init__(parent)
        self._is_solo = is_solo
        self._base_set = set(base_refs or [])
        self._lot_refs = {r for r, _ in refs}
        self._ref_model = QStringListModel(sorted(self._base_set), self)
        self._suppress = False
        self.cards = []
        self._build(refs)
        self.recompute()

    def _build(self, refs):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        splitter = QSplitter(Qt.Horizontal)

        left = QScrollArea()
        left.setWidgetResizable(True)
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(6, 6, 6, 6)
        cl.setSpacing(6)
        cl.setAlignment(Qt.AlignTop)
        for ref, filename in refs:
            card = RefCard(ref, filename, is_solo=self._is_solo, ref_model=self._ref_model)
            card.changed.connect(self.recompute)
            self.cards.append(card)
            cl.addWidget(card)
        left.setWidget(content)
        splitter.addWidget(left)

        if not self._is_solo:
            self.groups_zone = GroupsZone([r for r, _ in refs], ref_model=self._ref_model)
            self.groups_zone.changed.connect(self.recompute)
            splitter.addWidget(self.groups_zone)
            splitter.setSizes([560, 440])
        else:
            self.groups_zone = None
        lay.addWidget(splitter, 1)

        self.recap = QLabel("")
        self.recap.setWordWrap(True)
        self.recap.setStyleSheet(
            "background: #f1f3f5; border: 1px solid #dee2e6; border-radius: 4px;"
            " padding: 6px; font-size: 11px; color: #333;")
        lay.addWidget(self.recap)

    def get_groups(self):
        return self.groups_zone.groups() if self.groups_zone else []

    def get_cards(self):
        return [c.get_card() for c in self.cards]

    def recompute(self):
        if self._suppress:
            return
        self._suppress = True
        try:
            groups = self.get_groups()
            cards = self.get_cards()
            d = derive(groups, cards, self._lot_refs, self._base_set)
            # Courantes proposées pour les combos (lot)
            lot_sorted = sorted(self._lot_refs)
            for box in (self.groups_zone.all_boxes() if self.groups_zone else []):
                box.set_courante_options(lot_sorted)
            for card in self.cards:
                card.apply_derived(
                    is_courante=(card.ref in d.courantes),
                    succ_gi=d.succ_group_of.get(card.ref),
                    equiv_gi=d.equiv_group_of.get(card.ref),
                    obsolete_via_group=(card.ref in d.obsoletes),
                )
        finally:
            self._suppress = False
        self._update_recap(groups, cards, d)

    def _update_recap(self, groups, cards, d):
        n = len(self.cards)
        n_succ = sum(1 for g in groups if g.kind == KIND_SUCCESSION)
        n_equiv = sum(1 for g in groups if g.kind == KIND_EQUIVALENCE)
        courantes = sorted({g.courante for g in groups
                            if g.kind == KIND_SUCCESSION and g.courante})
        n_obs = len(d.obsoletes)
        ungrouped = sum(1 for c in self.cards
                        if c.ref not in d.succ_group_of and c.ref not in d.equiv_group_of)
        parts = [pluralize(n, 'réf')]
        if n_succ:
            parts.append(f"{pluralize(n_succ, 'lignée')}" + (f" (courantes : {', '.join(courantes)})" if courantes else ""))
        if n_equiv:
            parts.append(pluralize(n_equiv, "groupe d'équiv.", "groupes d'équiv."))
        if d.cross_courantes:
            parts.append(f"équiv. croisée : {', '.join(d.cross_courantes)}")
        if n_obs:
            parts.append(pluralize(n_obs, 'obsolète'))
        if self.groups_zone and ungrouped:
            parts.append(accorder(ungrouped, 'non groupée'))
        if d.phantoms:
            parts.append(f"{pluralize(len(d.phantoms), 'fantôme')} : {', '.join(sorted(d.phantoms))}")
        self.recap.setText(" · ".join(parts))
