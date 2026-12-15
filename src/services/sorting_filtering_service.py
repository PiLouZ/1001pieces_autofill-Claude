"""
Service des filtres de table : filtres de la barre d'état (lignes incomplètes,
suggestions, auto-complétés, types proposés : un seul actif à la fois) et remise
à zéro des filtres de colonne.

Le tri (clic sur un en-tête, flèches) est géré par TableController ; l'ancienne
version de ce service, qui le dupliquait, a été retirée.
"""

from ..utils.qt_imports import pyqtSignal, QTableWidget

from .base_service import BaseService, service_operation
from ..data.filtre_traitement import INCOMPLETES, LIBELLES

class SortingFilteringService(BaseService):
    """Filtres de table (lignes incomplètes, filtres de colonne)"""

    # Signal pour notifier les changements
    filter_applied = pyqtSignal(str)  # filter_description

    def __init__(self, table_widget: QTableWidget, table_controller, parent_window=None, parent=None):
        super().__init__(parent_window=parent_window, parent=parent)
        self.table = table_widget
        self.table_controller = table_controller

        # Services requis pour l'injection automatique
        self._required_services = ['advanced_search_service']

        # État des filtres
        self.active_column_filters = {}  # {column_index: filter_text}
        # Filtre de la barre d'état actif (genre de src/data/filtre_traitement.py)
        # ou None : un seul à la fois
        self.filtre_actif = None

    @property
    def incomplete_filter_active(self) -> bool:
        """Filtre « Lignes à traiter » (incomplètes) actif ? (API historique)"""
        return self.filtre_actif == INCOMPLETES

    @incomplete_filter_active.setter
    def incomplete_filter_active(self, actif: bool):
        if actif:
            self.filtre_actif = INCOMPLETES
        elif self.filtre_actif == INCOMPLETES:
            self.filtre_actif = None

    @service_operation("suppression_filtres")
    def clear_column_filters(self):
        """Nettoyer tous les filtres de colonnes"""
        if self.active_column_filters:
            self.active_column_filters.clear()
            self.log_operation("clear_column_filters", "Tous les filtres de colonnes supprimés", "debug")

            # Recharger sans filtres
            self._reload_with_current_filters()

            # Émettre le signal
            self.filter_applied.emit("Tous les filtres supprimés")

    @service_operation("basculement_filtre_incomplet")
    def toggle_incomplete_filter(self):
        """Activer/désactiver le filtre lignes incomplètes"""
        self.basculer_filtre(INCOMPLETES)

    @service_operation("basculement_filtre_traitement")
    def basculer_filtre(self, genre: str):
        """Activer le filtre `genre` (il remplace celui qui était actif), ou le
        désactiver s'il l'était déjà ; puis recharger le tableau."""
        self.filtre_actif = None if self.filtre_actif == genre else genre

        status = 'activé' if self.filtre_actif == genre else 'désactivé'
        self.log_operation("basculer_filtre", f"Filtre {genre}: {status}", "debug")

        # Recharger avec le nouveau filtre
        self._reload_with_current_filters()

        # Émettre le signal
        libelle = "lignes incomplètes" if genre == INCOMPLETES else LIBELLES.get(genre, genre)
        self.filter_applied.emit(f"Filtre {libelle} {status}")

    def desactiver_filtre(self, genre: str, recharger: bool = True) -> bool:
        """Désactiver le filtre `genre` s'il est actif (ex. plus aucune ligne à
        montrer). True si c'était le cas."""
        if self.filtre_actif != genre:
            return False
        self.filtre_actif = None
        if recharger:
            self._reload_with_current_filters()
        return True

    def _reload_with_current_filters(self):
        """Recharger les données avec les filtres et tri actuels"""
        try:
            # Obtenir le terme de recherche actuel depuis la fenêtre parent
            search_term = None
            if (hasattr(self.parent_window, 'advanced_search_service') and
                self.parent_window.advanced_search_service):
                search_term = self.parent_window.advanced_search_service.get_current_search_term_with_fallback(
                    self.parent_window)

            # Passer les filtres au TableController
            if hasattr(self.table_controller, 'load_data'):
                # Mettre à jour les filtres dans le contrôleur
                if hasattr(self.table_controller, 'column_filters'):
                    self.table_controller.column_filters = self.active_column_filters.copy()
                if hasattr(self.table_controller, 'incomplete_filter'):
                    self.table_controller.incomplete_filter = self.incomplete_filter_active

                # Charger les données
                self.table_controller.load_data(search_term, is_search=bool(search_term))

        except Exception as e:
            self.handle_error(e, "rechargement avec filtres")
