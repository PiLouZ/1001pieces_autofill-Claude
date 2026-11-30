"""
Liste déroulante modifiable filtrée à la frappe (sous-chaîne, sans casse).

Utilisée par les filtres Type et Marque du tableau principal et par les listes
Catégorie, Fabricant et Type de pièce de la fiche PrestaShop et Cogilog.
"""

from ..utils.qt_imports import QComboBox, QCompleter, Qt


class ComboFiltreColonne(QComboBox):
    """Liste de filtre (Type, Marque) : toutes les valeurs en base, filtrées à la frappe.

    `charger_valeurs` est appelée à l'ouverture de la liste et à la prise de focus,
    pour que les types/marques ajoutés depuis le lancement apparaissent sans relancer.
    Le texte saisi est conservé lors du rechargement (sinon Qt sélectionnerait
    le 1er élément et appliquerait un filtre non voulu).
    """

    def __init__(self, charger_valeurs, parent=None):
        super().__init__(parent)
        self._charger_valeurs = charger_valeurs
        self.setEditable(True)
        # Entrée ne doit pas ajouter la saisie comme nouvel élément de la liste
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(25)
        # Complétion sur le modèle de la liste elle-même : une seule source de valeurs.
        # Filtrage par sous-chaîne, cohérent avec la requête LIKE '%text%' du filtre.
        completer = QCompleter(self.model(), self)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setMaxVisibleItems(20)
        self.setCompleter(completer)

    def rafraichir_valeurs(self):
        """Recharger la liste depuis la base en conservant le texte saisi."""
        valeurs = self._charger_valeurs() or []
        if valeurs == [self.itemText(i) for i in range(self.count())]:
            return
        texte = self.currentText()
        self.blockSignals(True)
        try:
            self.clear()
            self.addItems(valeurs)
            self.setCurrentIndex(-1)
            self.setEditText(texte)
        finally:
            self.blockSignals(False)
        # La liste prend par défaut la largeur du champ (alignée sur la colonne) et
        # tronquait les libellés (« Cent…sage ») : largeur calée sur le plus long.
        if valeurs:
            largeur = max(self.view().fontMetrics().horizontalAdvance(v) for v in valeurs) + 40
            self.view().setMinimumWidth(largeur)
            self.completer().popup().setMinimumWidth(largeur)

    def vider_saisie(self):
        """Vider le texte du filtre (setCurrentIndex(0) ne vide pas une liste modifiable)."""
        self.setCurrentIndex(-1)
        self.setEditText("")

    def showPopup(self):
        self.rafraichir_valeurs()
        super().showPopup()

    def focusInEvent(self, event):
        self.rafraichir_valeurs()
        super().focusInEvent(event)
