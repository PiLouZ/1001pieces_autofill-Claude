"""
Advanced Search Service - Phase 2.3 Refactoring  
Centralise toute la logique de recherche avancée avec opérateurs && et ||
"""

from typing import Optional, Dict, Any
from ..utils.qt_imports import QTimer, QObject, pyqtSignal

from .search_service import SearchService
from .base_service import BaseService
from ..utils.error_handler import handle_search_errors

class AdvancedSearchService(QObject):
    """Service de recherche avancé avec support opérateurs && et ||, débounce et mise en évidence"""
    
    # Signaux pour communiquer avec l'interface
    search_started = pyqtSignal(str)  # Recherche commencée
    search_completed = pyqtSignal(object, str)  # Résultats, terme
    search_error = pyqtSignal(str)  # Erreur
    export_buttons_update = pyqtSignal(bool)  # État boutons export
    
    def __init__(self, search_service: SearchService, parent=None):
        super().__init__(parent)
        self.search_service = search_service
        self._base_service = BaseService(parent_window=parent)
        
        # Timer pour débounce (500ms)
        self.search_timer = QTimer()
        self.search_timer.setSingleShot(True)
        self.search_timer.timeout.connect(self._execute_search)
        
        # État de recherche
        self.pending_search_term = None
        self.current_search_term = None
        
        # Cache pour éviter les recherches répétées
        self._last_processed_term = None

    @handle_search_errors(return_value=None)
    def _safe_execute_search(self, search_term):
        """Ne charge rien : on_advanced_search_completed ignore les résultats et
        appelle table_controller.load_data(), seul chargement réel (pagination,
        anciennes réf., équivalents), qui affiche le total dans la barre d'état.

        Une recherche préalable sur le terme seul existait ici : son résultat
        n'était lu par personne, mais son « Recherche terminée : N résultats »
        restait affiché — 0 pour une réf. neuve qui en remplace d'autres.
        """
        return []
    
    def search_with_debounce(self, text: str, debounce_ms: int = 500):
        """Lancer une recherche avec débounce (attendre avant d'exécuter)"""
        search_term = text.strip()
        
        # CORRECTION FINALE: Ne plus parser ici, laisser le table_controller s'en charger
        # Passer le terme brut au table_controller qui fera le parsing avec SearchService
        self.pending_search_term = search_term
        
        # Émettre signal pour boutons export (basé sur détection référence pièce)
        is_piece_search = self.search_service.is_piece_reference_search(search_term)
        self.export_buttons_update.emit(is_piece_search)
        
        # Débounce : arrêter timer précédent et redémarrer
        self.search_timer.stop()
        if search_term:  # Seulement si pas vide
            self.search_timer.start(debounce_ms)
        else:
            # Recherche vide = afficher tout immédiatement
            self.pending_search_term = None
            self._execute_search()
    
    def rechercher_maintenant(self, text: str):
        """Comme search_with_debounce, sans délai et même si ce terme vient
        d'être cherché : les filtres ont pu changer entre-temps (loupe d'une
        pièce qui retire les filtres puis relance la recherche de sa réf.)."""
        search_term = text.strip()
        self.search_timer.stop()
        self.pending_search_term = search_term or None
        self.export_buttons_update.emit(self.search_service.is_piece_reference_search(search_term))
        self._last_processed_term = object()  # jamais égal : recherche forcée
        self._execute_search()

    def _execute_search(self):
        """Exécuter la recherche différée via SearchService"""
        if not hasattr(self, 'pending_search_term'):
            return
            
        search_term = self.pending_search_term
        
        # Éviter les recherches identiques répétées
        if search_term == self._last_processed_term:
            return
        self._last_processed_term = search_term
        
        # Émettre signal de début
        display_term = self.search_service.format_search_term_for_display(search_term)
        self.search_started.emit(display_term)

        # Exécuter la recherche avec gestion d'erreur centralisée
        results = self._safe_execute_search(search_term)

        if results is not None:
            # Stocker terme actuel et émettre résultats
            self.current_search_term = search_term
            # Convertir search_term en string pour le signal
            search_term_str = str(search_term) if isinstance(search_term, dict) else search_term
            self.search_completed.emit(results, search_term_str)
        else:
            # Erreur gérée par le décorateur, émettre signal d'erreur
            error_msg = f"Erreur recherche: {search_term}"
            self.search_error.emit(error_msg)
    
    def parse_advanced_search(self, text: str) -> Optional[Dict[str, Any]]:
        """
        Parser la recherche avancée avec opérateurs && et || 
        
        PHASE 6 CONSOLIDÉ - Délègue entièrement à SearchService
        """
        return self.search_service.parse_advanced_search(text)

    def get_current_search_term(self):
        """Obtenir le terme de recherche actuellement actif"""
        return self.current_search_term
        
    def get_current_search_term_with_fallback(self, main_window):
        """Récupérer le terme de recherche actuel avec fallback intelligent - SOURCE DE VÉRITÉ = champ de recherche visible"""
        
        # SOURCE DE VÉRITÉ: Le champ de recherche visible par l'utilisateur
        if hasattr(main_window, 'search_input') and main_window.search_input:
            visible_term = main_window.search_input.text().strip()
            if visible_term:
                return visible_term
        
        # Fallback 1: TableController car c'est lui qui gère les recherches
        if hasattr(main_window, 'table_controller') and hasattr(main_window.table_controller, 'pending_search_term'):
            term = main_window.table_controller.pending_search_term
            if term:
                return term
                
        # Fallback 2: AdvancedSearchService  
        term = self.get_current_search_term()
        if term:
            return term
        
        # Fallback 3: current_search_term de main_refactored
        term = getattr(main_window, 'current_search_term', None)
        return term
    
    def clear_search(self):
        """Nettoyer l'état de recherche"""
        self.search_timer.stop()
        self.pending_search_term = None
        self.current_search_term = None
        self._last_processed_term = None
        
    def effacer_recherche_puis_filtres(self, main_window) -> str:
        """Échap : 1er appui, recherche remplie → la vider (filtres gardés) ;
        appui suivant, recherche vide → vider les filtres de colonne.

        Returns: 'recherche', 'filtres' ou '' (rien à vider)."""
        champ = getattr(main_window, 'search_input', None)
        if champ is not None and champ.text().strip():
            # Comme le bouton × du champ : surtout pas clear_search() avant, qui
            # remettrait _last_processed_term à None — la recherche vide (None)
            # serait alors prise pour un doublon et le tableau jamais rechargé
            self.search_timer.stop()
            champ.clear()       # textChanged → recherche vide → tout s'affiche
            return 'recherche'
        controleur = getattr(main_window, 'table_controller', None)
        if controleur is not None and controleur._live_column_filters():
            controleur._clear_all_column_filters()
            return 'filtres'
        return ''
