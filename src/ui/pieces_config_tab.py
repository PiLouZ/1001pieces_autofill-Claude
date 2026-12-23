"""
Onglet « Pièces » de la configuration des exports

Autres noms des pièces : pour « joint de hublot », l'outil écrit « manchette »
dans la description et la méta description de la fiche, et le cite entre
parenthèses dans un méta title court. Une ligne par expression ; en dessous, un
essai sur un libellé au choix.
Le tableau n'est enregistré qu'avec « Enregistrer » (cf.
ExportConfigDialog._collect_config). Règles : src/utils/noms_pieces.py
"""

import html

from ..utils.qt_imports import (
    Qt, QSize, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QColor, QBrush,
)
from .style_manager import StyleManager
from src.utils.appellations_appareils import cle_type
from src.utils.noms_pieces import CONFIG_PAR_DEFAUT, NomsPieces, decouper_liste

import qtawesome as qta


COL_EXPRESSION, COL_NOMS, COL_TYPES, COL_PROPOSER, COL_TITLE = range(5)
_ORANGE = "#b06a00"


class PiecesConfigTab(QWidget):
    """Réglages des autres noms des pièces."""

    def __init__(self, dialog, parent=None):
        super().__init__(parent)
        self._dialog = dialog
        self._chargement = False
        self._build_ui()

    # ─── Construction ────────────────────────────────────────────────────────

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)

        card, _ = self._dialog._build_card(
            "Autres noms des pièces",
            "Sert à varier tout seul la description et la méta description d'une fiche : "
            "l'expression y est remplacée par son premier autre nom (« Manchette » pour « Joint "
            "de hublot »), adjectifs accordés ; en cas de doute, le libellé reste. Le 2ᵉ libellé "
            "saisi pour une pièce passe toujours avant. Méta title : "
            "le premier autre nom, entre parenthèses, quand le titre est court. Accents et "
            "majuscules ignorés ; l'expression la plus longue l'emporte.",
        )
        layout.addWidget(card)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Expression du libellé", "Autres noms (séparés par des virgules)",
             "Appareils (vide = tous)", "Varier la fiche", "Méta title"])
        entete = self.table.horizontalHeader()
        for col in (COL_EXPRESSION, COL_NOMS, COL_TYPES):
            entete.setSectionResizeMode(col, QHeaderView.Stretch)
        for col in (COL_PROPOSER, COL_TITLE):
            entete.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._cellule_modifiee)
        layout.addWidget(self.table, 1)

        boutons = QHBoxLayout()
        for texte, icone, couleur, action in (
                ("Ajouter une expression", 'fa5s.plus', '#495057', self._ajouter),
                ("Supprimer", 'fa5s.minus', '#dc3545', self._supprimer)):
            bouton = QPushButton(texte)
            bouton.setIcon(qta.icon(icone, color=couleur))
            bouton.setIconSize(QSize(10, 10))
            bouton.setAutoDefault(False)
            bouton.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
            bouton.clicked.connect(lambda _=False, a=action: a())
            boutons.addWidget(bouton)
        boutons.addStretch()
        layout.addLayout(boutons)

        # Essai sur un libellé au choix
        card, grid = self._dialog._build_card("Essayer un libellé")
        self.essai_libelle = QLineEdit("Joint de hublot")
        self.essai_type = QLineEdit("lave-linge")
        self.essai_type.setMaximumWidth(220)
        ligne = QHBoxLayout()
        ligne.addWidget(self.essai_libelle, 1)
        ligne.addWidget(QLabel("Appareil :"))
        ligne.addWidget(self.essai_type)
        self._dialog._add_grid_row(grid, "Libellé :", ligne)
        self.essai_resultat = QLabel()
        self.essai_resultat.setTextFormat(Qt.RichText)
        self.essai_resultat.setWordWrap(True)
        self._dialog._add_grid_row(grid, "", self.essai_resultat)
        layout.addWidget(card)
        for champ in (self.essai_libelle, self.essai_type):
            champ.textChanged.connect(self._update_preview)

    # ─── Chargement / collecte ───────────────────────────────────────────────

    def load(self, config: dict):
        """Tableau rempli avec la config chargée (déjà nettoyée par le service)."""
        self._chargement = True
        self.table.setRowCount(0)
        for ligne in (config or CONFIG_PAR_DEFAUT).get('noms', []):
            self._ajouter_ligne(ligne)
        self._chargement = False
        self._update_preview()

    def collect(self) -> dict:
        noms = []
        for i in range(self.table.rowCount()):
            noms.append({
                'expression': self._texte(i, COL_EXPRESSION),
                'noms': decouper_liste(self._texte(i, COL_NOMS)),
                'types': [cle_type(t) for t in decouper_liste(self._texte(i, COL_TYPES))],
                'proposer': self._cochee(i, COL_PROPOSER),
                'meta_title': self._cochee(i, COL_TITLE),
            })
        return {'noms': noms}

    def noms_pieces(self) -> NomsPieces:
        """Autres noms avec les réglages affichés."""
        return NomsPieces(self.collect())

    def _texte(self, ligne: int, col: int) -> str:
        item = self.table.item(ligne, col)
        return " ".join(item.text().split()) if item else ""

    def _cochee(self, ligne: int, col: int) -> bool:
        item = self.table.item(ligne, col)
        return item is not None and item.checkState() == Qt.Checked

    # ─── Lignes ──────────────────────────────────────────────────────────────

    def _ajouter_ligne(self, donnees: dict):
        ligne = self.table.rowCount()
        self.table.insertRow(ligne)
        for col, texte in ((COL_EXPRESSION, donnees.get('expression', '')),
                           (COL_NOMS, ", ".join(donnees.get('noms', []))),
                           (COL_TYPES, ", ".join(donnees.get('types', [])))):
            item = QTableWidgetItem(texte)
            item.setToolTip(texte)
            self.table.setItem(ligne, col, item)
        for col, cle in ((COL_PROPOSER, 'proposer'), (COL_TITLE, 'meta_title')):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setCheckState(Qt.Checked if donnees.get(cle) else Qt.Unchecked)
            self.table.setItem(ligne, col, item)
        self._signaler_types_inconnus(ligne)

    def _types_connus(self) -> set:
        """Types de l'onglet Appareils (copie de travail) ; vide = pas de contrôle."""
        onglet = getattr(self._dialog, 'appareils_tab', None)
        return {a['type'] for a in onglet.collect()['appareils']} if onglet is not None else set()

    def _signaler_types_inconnus(self, ligne: int, connus: set = None):
        """Type absent de l'onglet Appareils (faute de frappe ?) : en orange."""
        item = self.table.item(ligne, COL_TYPES)
        connus = self._types_connus() if connus is None else connus
        # « lave-linge top » : forme des métas, sans entrée propre dans l'onglet Appareils
        inconnus = [t for t in decouper_liste(item.text())
                    if connus and cle_type(t) not in connus | {"lave-linge top"}]
        item.setForeground(QBrush(QColor(_ORANGE)) if inconnus else QBrush())
        item.setToolTip(f"Type absent de l'onglet Appareils : {', '.join(inconnus)}"
                        if inconnus else item.text())

    def _cellule_modifiee(self, item):
        if self._chargement:
            return
        self._chargement = True
        if item.column() == COL_TYPES:
            self._signaler_types_inconnus(item.row())
        elif item.column() in (COL_EXPRESSION, COL_NOMS):
            item.setToolTip(item.text())
        self._chargement = False
        self._update_preview()

    def _ajouter(self):
        self._chargement = True
        self._ajouter_ligne({'proposer': True})
        self._chargement = False
        ligne = self.table.rowCount() - 1
        self.table.selectRow(ligne)
        self.table.scrollToBottom()
        self.table.editItem(self.table.item(ligne, COL_EXPRESSION))

    def _supprimer(self):
        for ligne in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(ligne)
        self._update_preview()

    # ─── Essai ───────────────────────────────────────────────────────────────

    def _update_preview(self):
        if self._chargement:
            return
        libelle = " ".join(self.essai_libelle.text().split())
        type_norm = cle_type(self.essai_type.text())
        noms = self.noms_pieces()
        propose = noms.proposer(libelle, type_norm)
        title = noms.enrichir_title(libelle, type_norm)
        rien = "<span style='color:#6c757d;'>aucun autre nom</span>"
        self.essai_resultat.setText(
            f"Description et méta description : {'<b>' + html.escape(propose) + '</b>' if propose else rien}<br>"
            f"Méta title court : {'<b>' + html.escape(title[0]) + '</b>' if title else rien}")
