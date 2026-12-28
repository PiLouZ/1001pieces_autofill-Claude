"""
Application de gestion d'appareils - Version refactorisée
Architecture modulaire avec séparation des responsabilités
"""

import sys
from typing import Dict, Any

from ..utils.qt_imports import (
    QApplication,
    QMainWindow,
    QVBoxLayout,
    QWidget,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QMessageBox,
    QAction,
    QSplitter,
    QListWidgetItem,
    QKeySequence,
    QTextBrowser,
    QIcon,
    Qt,
    QEvent,
    QSizePolicy,
    QFrame,
    QSize
)
from PyQt5.QtWidgets import QToolButton, QWIDGETSIZE_MAX

# Imports Python standard consolidés
import os
from pathlib import Path

# Helpers et utilitaires refactorisés
from .message_helper import MessageHelper
from .message_annulation import (
    AFFICHE, HORS_TABLEAU, REFUSE, SUPPRIME, ResultatCellule, message_annulation,
)
from .menu_contextuel import Entree, abreger, entree_copier, ouvrir_menu, position_globale
from ..utils.apparence_claire import imposer_apparence_claire
from ..utils.traduction_qt import installer_traduction_francaise
from ..utils.ouverture_modale import ouvrir_modal
from ..utils.error_handler import (
    handle_database_errors,
    handle_ui_errors,
    handle_ui_column_errors,
    handle_database_operation_errors,
    handle_ui_operation_errors,
    handle_navigation_errors,
    handle_log_viewer_errors,
    handle_drag_operation_errors,
    handle_event_handler_errors
)
from ..core.constants import UIConfig, Messages, Paths

from ..services import SearchService
from ..services.advanced_search_service import AdvancedSearchService
from ..services.event_bus import event_bus
from ..core.constants import ExportFormat
from ..services.navigation_service import NavigationService
from ..services.cell_editing_service import CellEditingService
# PHASE 4 : Remplacement par ExportManagerService unifié
from ..services.export_manager import ExportManagerService, ExportType

# Imports des modules refactorisés
sys.path.append(os.path.join(os.path.dirname(__file__), '..', '..'))

from src.core.config import Config, pluralize
from src.core.logger import app_logger
from src.core.import_manager import ImportManager
from src.data.database_manager import DatabaseManager
from src.data.data_validator import DataValidator
from .style_manager import StyleManager
from .table_controller import TableController
from .paste_data_processor import PasteDataProcessor
from .data_management_service import DataManagementService
from .user_interaction_service import UserInteractionService
from .log_viewer import LogViewer
from .piece_management_service import PieceManagementService
from ..services.rafraichissement_tableau_service import RafraichissementTableauService, sans_relecture
from .seo_service import SEOService
from .titre_produit_service import TitreProduitService
from .fiche_produit_service import FicheProduitService
from .pieces_list_service import PiecesListService
from ..services.grouped_history_service import GroupedHistoryService
from ..services.history_service import HistoryService
from ..services.drag_handle_service import DragHandleService
from ..services.undo_manager import UndoRedoManager
from ..services.app_export_service import AppExportService
from ..services.event_handlers_service import EventHandlersService
from ..services.table_fill_service import TableFillService

import qtawesome as qta
from src.utils.pluriel import accorder, forme
from src.utils.reglages import reglages_application


class StatusLabel(QWidget):
    """
    Widget drop-in remplaçant QLabel dans la statusbar.
    Expose setText/setStyleSheet identiques à QLabel pour compatibilité totale.
    Affiche une icône qtawesome colorée à gauche du texte.

    `icone_seule` (v3.97.3) : seule l'icône est affichée, le texte passe dans
    l'infobulle (texte vide → infobulle d'origine). La couleur de l'icône suit
    toujours l'état (vert / orange).
    """

    def __init__(self, icon_name: str, text: str, color: str = 'green', parent=None,
                 icone_seule: bool = False):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)
        self._icon_name = icon_name
        self._icone_seule = icone_seule
        self._texte_initial = text
        self._icon_label = QLabel()
        self._text_label = QLabel(text)
        layout.addWidget(self._icon_label)
        layout.addWidget(self._text_label)
        if icone_seule:
            self._text_label.setVisible(False)
            self.setToolTip(text)
        self._update_icon(color)

    def setText(self, text: str) -> None:
        self._text_label.setText(text)
        if self._icone_seule:
            self.setToolTip(text or self._texte_initial)

    def setStyleSheet(self, style: str) -> None:
        self._text_label.setStyleSheet(style)
        if 'orange' in style:
            self._update_icon('orange')
        else:
            self._update_icon('green')

    def _update_icon(self, color: str) -> None:
        icon = qta.icon(self._icon_name, color=color)
        self._icon_label.setPixmap(icon.pixmap(12, 12))


class MainWindow(QMainWindow):
    """Fenêtre principale refactorisée"""
    
    def __init__(self):
        super().__init__()
        
        # Initialisation des composants
        self._init_components()
        self._init_column_visibility()
        self._init_ui()
        self._init_connections()

        # Panneau Historique : recharger les dernières entrées des sessions précédentes
        self.user_interaction_service.restaurer_historique()

        # Configuration du nettoyage automatique pour le champ de recherche (après init UI)
        self._setup_paste_cleanup_for_search_input()

        # Chargement initial des données
        self.table_controller.load_data()

        # S'assurer que les services d'indication sont mis à jour après l'initialisation
        self._update_incomplete_button_visibility()

        # Déclencher la détection initiale des doublons
        if hasattr(self, 'duplicate_indicator_service'):
            self.duplicate_indicator_service.schedule_update()

    @handle_database_errors("Erreur d'initialisation des composants")
    def _init_components(self):
        """Initialiser les composants principaux - Version refactorisée"""
        self._init_core_managers()
        self._init_search_services()
        self._init_import_export_services()
        self._init_business_services()
        self._init_ui_services()
        self._init_advanced_features()
        self._init_app_state()
    
    def _init_core_managers(self):
        """Initialiser les gestionnaires de base"""
        self.db_manager = DatabaseManager()
        self.validator = DataValidator()

        # Service de config des exports (doit être créé avant HtmlExportService)
        from ..services.export_config_service import ExportConfigService
        from ..services.html_export_service import HtmlExportService as _HtmlExportService
        self.export_config_service = ExportConfigService(self)
        _HtmlExportService.set_config_service(self.export_config_service)

        # Sauvegarde automatique avant opérations destructives (nettoyage, import)
        from ..services.backup_service import BackupService
        self.backup_service = BackupService(self)

    def _init_search_services(self):
        """Initialiser les services de recherche"""
        self.search_service = SearchService(self.db_manager)
        self.advanced_search_service = AdvancedSearchService(self.search_service, self)
        
        from ..services.autocompletion_service import AutoCompletionService
        self.autocompletion_service = AutoCompletionService(self.db_manager, self)

        # Saisie manuelle de Type/Marque alignée sur la base (v3.83.0), comme à
        # l'import : « DELTA » tapé dans le tableau devient « Delta »
        from ..services.casse_normalisation_service import CasseNormalisationService
        self.normalisation_casse = {
            colonne: CasseNormalisationService(self.db_manager, colonne, self)
            for colonne in ('manufacturer', 'type')
        }
    
    def _init_import_export_services(self):
        """Initialiser les services d'import/export - PHASE 4 : Service unifié"""
        # PHASE 4 : Nouveau service d'export unifié
        self.export_manager = ExportManagerService(self)

        # import_manager et file_processing_service créés en premier
        # car les initialize_services() suivants en ont besoin via parent_window
        self.import_manager = ImportManager(self.db_manager, parent_widget=self)

        from .file_processing_service import FileProcessingService
        self.file_processing_service = FileProcessingService(self)

        # PHASE 3.2 : Service unifié d'import/export
        from ..services.import_export_service import ImportExportService
        self.import_export_service = ImportExportService(self)
        self.import_export_service.initialize_services()
        app_logger.debug("ImportExportService initialisé")

        # PHASE 3.3 : Service unifié des opérations de base de données
        from ..services.database_operations_service import DatabaseOperationsService
        self.database_operations_service = DatabaseOperationsService(self)
        self.database_operations_service.initialize_services()

        # PHASE 3.5 : Service unifié des raccourcis clavier
        from ..services.keyboard_shortcut_service import KeyboardShortcutService
        self.keyboard_shortcut_service = KeyboardShortcutService(self)
        self.keyboard_shortcut_service.initialize_services()
    
    def _init_business_services(self):
        """Initialiser les services métier"""
        self.event_handlers_service = EventHandlersService(self)
        self.table_fill_service = TableFillService(self)
        
        # Processeurs de données
        self.paste_processor = PasteDataProcessor(self.db_manager, self.validator, self)
        self.data_management_service = DataManagementService(self.db_manager, self)
        
        # Services spécialisés
        self.user_interaction_service = UserInteractionService(self)
        self.grouped_history_service = GroupedHistoryService(self.user_interaction_service)
        self.history_service = HistoryService(self)
        self.piece_management_service = PieceManagementService(self)
        # Tableau relu après une écriture, et au retour sur la fenêtre si la base a bougé
        self.rafraichissement_tableau = RafraichissementTableauService(self)
        self.seo_service = SEOService(self)
        self.titre_produit_service = TitreProduitService(self)
        self.fiche_produit_service = FicheProduitService(self)
        self.pieces_list_service = PiecesListService(self)

        # Service de sauvegarde événementielle (Phase 4 - Factorisation)
        from ..services.event_driven_save_service import EventDrivenSaveService
        self.event_driven_save_service = EventDrivenSaveService(self)
    
    def _init_ui_services(self):
        """Initialiser les services d'interface utilisateur"""
        from .toolbar_service import ToolbarService
        self.toolbar_service = ToolbarService(self)
        self.app_export_service = AppExportService(self)

        from ..services.unified_dialog_service import UnifiedDialogService
        self.dialog_service = UnifiedDialogService(self)

        # Service optimisé pour le bouton des lignes incomplètes
        from ..services.incomplete_button_service import IncompleteButtonService
        self.incomplete_button_service = IncompleteButtonService(self.db_manager, self)

        # Service optimisé pour l'indication des doublons
        from ..services.duplicate_indicator_service import DuplicateIndicatorService
        self.duplicate_indicator_service = DuplicateIndicatorService(self.db_manager, self)

        from ..services.paste_cleanup_service import PasteCleanupService
        self.paste_cleanup_service = PasteCleanupService(self)

        # PHASE 3.1: Service de tri et filtrage
        self.sorting_filtering_service = None  # Sera initialisé après création de la table
        
        from .pieces_panel_service import PiecesPanelService
        self.pieces_panel_service = PiecesPanelService(self)
        
        from .ui_component_service import UIComponentService
        self.ui_component_service = UIComponentService(self)
        
        # PHASE 5: Services de navigation et édition centralisés
        # Imports déplacés vers le haut du fichier
    
    def _init_advanced_features(self):
        """Initialiser les fonctionnalités avancées"""
        self.drag_handle_service = DragHandleService()
        self.undo_manager = UndoRedoManager()
        
        # Configuration des signaux avancés
        self._connect_advanced_search_signals()
        
        # Contrôleur principal de table
        self.table_controller = TableController(self, self.db_manager)

        # Connecter le signal d'auto-désactivation du filtre après initialisation du table_controller
        if hasattr(self, 'incomplete_button_service'):
            self.incomplete_button_service.filter_auto_disabled.connect(self._on_incomplete_filter_auto_disabled)
            app_logger.info("✅ Signal filter_auto_disabled connecté après initialisation table_controller")

        # PHASE 5: Initialisation des services centralisés
        self.navigation_service = NavigationService(self.table_controller, self)
        self.cell_editing_service = CellEditingService(
            None,  # sera défini après _create_table_widget
            self.db_manager, 
            self.validator, 
            self
        )
        
        # Configuration des événements des services
        self._setup_service_events()
    
    def _init_app_state(self):
        """Initialiser l'état de l'application"""
        # Variables d'état
        self.previous_values = {}  # Tracker des valeurs précédentes (drag handle)
        self.drag_overlay_active = False  # État du drag&drop overlay
        self._piece_description_decisions = {}  # Cache des décisions de description import
        self.show_incomplete_only = False  # Filtre lignes incomplètes
        self.use_pagination = True  # Contrôle pagination
        self.modified_cells = set()
        self.log_viewer = None
            
    def _init_column_visibility(self):
        """Initialiser la configuration de visibilité des colonnes"""
        self.settings = reglages_application()
        
        # Charger les préférences de colonnes ou utiliser les valeurs par défaut
        self.visible_columns = {}
        for col in Config.COLUMN_CONFIG:
            # type=bool : un fichier .ini rend « true » / « false » en texte
            self.visible_columns[col['index']] = col['mandatory'] or self.settings.value(
                f"column_{col['index']}_visible", col['visible'], type=bool)


        # PHASE 2.3: Recherche gérée par AdvancedSearchService
        # Plus besoin de timer local - géré par le service

        # Timers de filtres maintenant dans TableController

        # Gestion débouncing des barres de progression
        self.last_progress_update = 0
        self.progress_update_interval = 100  # ms minimum entre les mises à jour

    def _init_ui(self):
        """Initialiser l'interface utilisateur moderne"""
        self.setWindowTitle(Config.WINDOW_TITLE)
        self.resize(Config.WINDOW_WIDTH, Config.WINDOW_HEIGHT)
        self.setAcceptDrops(True)  # Activer le glisser/déposer pour les fichiers CSV
        
        # Style moderne global (appliqué à l'application entière dans main())
        
        # Restaurer la géométrie
        geometry = self.settings.value("geometry", b"")
        if geometry:
            self.restoreGeometry(geometry)
        
        self._setup_central_widget()
        self._setup_toolbar()
        self._setup_statusbar()

    def _setup_central_widget(self):
        """Configurer le widget central"""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        # Splitter principal
        main_splitter = QSplitter(Qt.Horizontal)
        
        # Partie gauche - tableau principal
        left_widget = self._create_table_widget()
        
        # Partie droite - panneau des pièces
        right_widget = self._create_pieces_widget()
        
        # Configuration du splitter
        main_splitter.addWidget(left_widget)
        main_splitter.addWidget(right_widget)
        main_splitter.setSizes([800, 400])
        self._memoriser_separateur(main_splitter, "ui/separateur_tableau_panneau")

        # Layout principal
        main_layout = QVBoxLayout(central_widget)
        main_layout.addWidget(main_splitter)

    # Historique des opérations déplié ou replié, retenu par poste
    CLE_HISTORIQUE_DEPLIE = "ui/historique_deplie"

    def _historique_deplie_au_lancement(self) -> bool:
        """Déplié par défaut (premier lancement, réglage absent)."""
        settings = getattr(self, 'settings', None)
        if settings is None:
            return True
        return str(settings.value(self.CLE_HISTORIQUE_DEPLIE, "true")).lower() == "true"

    def _afficher_historique(self, deplie: bool) -> None:
        """Déplier / replier l'historique sous la liste des pièces.

        Replié : seule la ligne de titre reste, la liste prend la place. Les
        tailles du séparateur d'avant le repli sont reprises au dépli (elles ne
        sont pas réécrites dans les réglages : le repli ne déplace pas la poignée
        à la main, donc splitterMoved ne part pas)."""
        self.history_toggle.setArrowType(Qt.DownArrow if deplie else Qt.RightArrow)
        splitter = self._pieces_splitter
        if deplie:
            self._history_widget.setMaximumHeight(QWIDGETSIZE_MAX)
            self.history_list.setVisible(True)
            tailles = self._tailles_avant_repli
            if tailles and len(tailles) == 2 and tailles[1] > 0:
                splitter.setSizes(tailles)
            elif sum(splitter.sizes()) > 0:
                total = sum(splitter.sizes())
                splitter.setSizes([total // 2, total - total // 2])
        else:
            if not self.history_list.isHidden() or self._tailles_avant_repli is None:
                self._tailles_avant_repli = splitter.sizes()
            self.history_list.setVisible(False)
            self._history_widget.setMaximumHeight(self._history_header_widget.sizeHint().height())
        settings = getattr(self, 'settings', None)
        if settings is not None:
            settings.setValue(self.CLE_HISTORIQUE_DEPLIE, "true" if deplie else "false")

    def _memoriser_separateur(self, splitter, cle: str) -> None:
        """Position d'un séparateur reprise au lancement et retenue à chaque déplacement.

        Retenue au déplacement, pas à la fermeture : sur macOS, Cmd+Q ne passe pas
        toujours par closeEvent. Valeur illisible (autre version de Qt) → tailles par défaut."""
        settings = getattr(self, 'settings', None)
        if settings is None:
            return
        etat = settings.value(cle)
        if etat:
            try:
                splitter.restoreState(etat)
            except TypeError:
                app_logger.debug(f"Position du séparateur {cle} illisible, tailles par défaut")
        splitter.splitterMoved.connect(
            lambda *_: settings.setValue(cle, splitter.saveState()))

    def _setup_service_events(self):
        """Phase 4+5: Configuration des événements des services"""
        # Événements d'export
        event_bus.on('export.started', self.event_handlers_service.on_export_started)
        event_bus.on('export.completed', self.event_handlers_service.on_export_completed)
        event_bus.on('export.error', self.event_handlers_service.on_export_error)
        
        # PHASE 5: Événements des services centralisés
        if hasattr(self, 'navigation_service'):
            self.navigation_service.page_changed.connect(self._on_navigation_page_changed)
            self.navigation_service.page_size_changed.connect(self._on_navigation_page_size_changed)

    
    # PHASE 5: Callbacks pour les événements des services centralisés
    def _on_navigation_page_changed(self, page: int):
        """Callback pour changement de page — remet le scroll en haut du tableau."""
        table = self.table_controller.table
        if table is not None:
            table.scrollToTop()
        
    def _on_navigation_page_size_changed(self, new_size: int):
        """Callback pour changement de taille de page"""
        app_logger.debug(f"Taille de page changée: {new_size}")
        # Mettre à jour les variables d'état locales si nécessaire
        self.page_size = new_size
        
    def _connect_advanced_search_signals(self):
        """PHASE 2.3: Connecter les signaux du service de recherche avancé"""
        if hasattr(self, 'advanced_search_service'):
            self.advanced_search_service.search_started.connect(self.event_handlers_service.on_advanced_search_started)
            self.advanced_search_service.search_completed.connect(self.event_handlers_service.on_advanced_search_completed)
            self.advanced_search_service.search_error.connect(self.event_handlers_service.on_advanced_search_error)
            self.advanced_search_service.export_buttons_update.connect(self.event_handlers_service.on_export_buttons_update)
        
        # Événements d'import
        event_bus.on('import.started', self.event_handlers_service.on_import_started)
        event_bus.on('import.completed', self.event_handlers_service.on_import_completed)
        event_bus.on('import.error', self.event_handlers_service.on_import_error)

    def _create_table_widget(self) -> QWidget:
        """Créer le widget du tableau via TableController"""
        # Passer le service UI au TableController pour qu'il puisse ajouter les boutons d'export
        self.table_controller.ui_component_service = self.ui_component_service
        
        table_widget = self.table_controller.create_table_widget()
        
        # Garder des références pour la compatibilité
        self.table = self.table_controller.table
        self.search_input = self.table_controller.advanced_search_input  # Le vrai search input
        # self.incomplete_filter_btn est défini dans _setup_statusbar (groupe sous le tableau)

        # PHASE 5: Configuration des services centralisés
        self.cell_editing_service.table = self.table

        # PHASE 3.1: Initialiser le service de tri et filtrage
        if hasattr(self, 'sorting_filtering_service'):
            from ..services.sorting_filtering_service import SortingFilteringService
            self.sorting_filtering_service = SortingFilteringService(
                table_widget=self.table,
                table_controller=self.table_controller,
                parent=self
            )
        
        # Configurer le service de navigation avec les widgets de pagination
        if hasattr(self.table_controller, 'page_input'):
            self.navigation_service.set_pagination_widgets(
                self.table_controller.page_label,
                self.table_controller.prev_button,
                self.table_controller.next_button,
                self.table_controller.page_size_combo,
                first_button=getattr(self.table_controller, 'first_button', None),
                last_button=getattr(self.table_controller, 'last_button', None),
                page_input=self.table_controller.page_input,
                page_total_label=getattr(self.table_controller, 'page_total_label', None)
            )
            # Établir la liaison bidirectionnelle
            self.table_controller.set_navigation_service(self.navigation_service)

        # Appliquer la position de recherche mémorisée (défaut : sous le tableau)
        if hasattr(self, 'settings') and hasattr(self.table_controller, 'set_search_position'):
            if self.settings.value("ui/search_position", "bottom") == "top":
                self.table_controller.set_search_position("top")
        if hasattr(self, 'settings'):
            self._apply_row_height(self.settings.value("ui/row_height", UIConfig.DEFAULT_ROW_HEIGHT))
        
        # Connecter les signaux de sélection pour le panneau des pièces
        self.table_controller.connect_selection_signals(self._on_selection_changed)
        
        # Connecter cell_edited du modèle → handler de modification
        if self.table_controller.model is not None:
            self.table_controller.model.cell_edited.connect(self._on_cell_changed_model)
        
        # Configurer la poignée de duplication après création du tableau
        self._setup_drag_handle()
        
        # Configurer le menu contextuel du tableau
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_context_menu)
        
        # CRUCIAL: Connecter la barre de recherche à AdvancedSearchService pour activation des boutons
        self.search_input.textChanged.connect(self.advanced_search_service.search_with_debounce)
        
        return table_widget

    def _create_pieces_widget(self) -> QWidget:
        """Créer le widget des pièces"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        m = layout.contentsMargins()
        layout.setContentsMargins(0, 0, m.right(), 0)  # gauche : l'espace est la poignée (8 px)

        # Splitter vertical pour diviser en deux parties
        pieces_splitter = QSplitter(Qt.Vertical)

        # Partie haute - Onglets pour les pièces
        top_widget = QWidget()
        top_layout = QVBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)  # bas : l'espace est la poignée (8 px)
        top_layout.setSpacing(2)
        
        # ── En-tête : nom appareil + bouton rafraîchir ──────────────────────
        # Deux lignes : références en avant, puis type et marque en pastilles
        # (StyleManager.entete_appareil_html, posé par PiecesPanelService).
        header_widget = QWidget()
        header_widget.setFixedHeight(48)
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(2, 2, 0, 2)  # gauche/droite alignées sur la liste
        header_layout.setSpacing(4)

        self.pieces_header_label = QLabel("")
        self.pieces_header_label.setTextFormat(Qt.RichText)
        self.pieces_header_label.setWordWrap(False)
        self.pieces_header_label.setMinimumWidth(0)
        self.pieces_header_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        header_layout.addWidget(self.pieces_header_label, 1)

        self.pieces_count_label = QLabel("")
        self.pieces_count_label.setStyleSheet(StyleManager.ENTETE_APPAREIL_COMPTEUR)
        header_layout.addWidget(self.pieces_count_label)

        refresh_btn = QPushButton()
        refresh_btn.setIcon(qta.icon('fa5s.sync-alt', color='#6c757d'))
        refresh_btn.setIconSize(QSize(13, 13))
        refresh_btn.setToolTip("Rafraîchir la liste des pièces")
        refresh_btn.setStyleSheet(StyleManager.PANEL_ICON_BUTTON_CONFORT)
        refresh_btn.clicked.connect(lambda: self.pieces_panel_service.update_pieces_panel())
        header_layout.addWidget(refresh_btn)

        add_toggle_btn = QPushButton()
        add_toggle_btn.setIcon(qta.icon('fa5s.plus', color='#6c757d'))
        add_toggle_btn.setIconSize(QSize(13, 13))
        add_toggle_btn.setToolTip("Ajouter une pièce")
        add_toggle_btn.setStyleSheet(StyleManager.PANEL_ICON_BUTTON_CONFORT)
        header_layout.addWidget(add_toggle_btn)

        top_layout.addWidget(header_widget)

        # Carte « nouvelle pièce » en tête de liste (masquée, ouverte par ＋).
        # piece_input / piece_libelle_input restent les points d'accès lus par
        # PieceManagementService.add_piece.
        from .piece_add_card import PieceAddCard
        self.piece_add_card = PieceAddCard(on_submit=self._add_piece)
        self.piece_input = self.piece_add_card.ref_input
        self.piece_libelle_input = self.piece_add_card.libelle_input
        add_toggle_btn.clicked.connect(
            lambda: self.piece_add_card.toggle(len(self.pieces_panel_service._get_selected_rows()))
        )
        top_layout.addWidget(self.piece_add_card)

        # Liste des pièces directement (plus de QTabWidget)
        self.pieces_list = self.pieces_list_service.create_pieces_list_widget()
        top_layout.addWidget(self.pieces_list, 1)
        pieces_splitter.addWidget(top_widget)

        # Partie basse - Historique des modifications
        history_widget = QWidget()
        history_layout = QVBoxLayout(history_widget)
        
        # Titre avec séparateurs latéraux : ───── ▾ Historique des opérations ─────
        # Le titre replie / déplie l'historique (état retenu : CLE_HISTORIQUE_DEPLIE).
        history_header_widget = QWidget()
        history_header_layout = QHBoxLayout(history_header_widget)
        history_header_layout.setContentsMargins(0, 4, 0, 4)
        history_header_layout.setSpacing(6)

        def _make_separator():
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setFrameShadow(QFrame.Plain)
            line.setStyleSheet("color: #ced4da;")
            return line

        history_header_layout.addWidget(_make_separator(), 1)

        self.history_toggle = QToolButton()
        self.history_toggle.setObjectName("historyTitle")
        self.history_toggle.setText("Historique des opérations")
        self.history_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.history_toggle.setCheckable(True)
        self.history_toggle.setToolTip("Replier ou déplier l'historique des opérations")
        self.history_toggle.setStyleSheet(StyleManager.TITRE_HISTORIQUE_REPLIABLE)
        self.history_toggle.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        history_header_layout.addWidget(self.history_toggle)

        history_open_btn = QPushButton()
        history_open_btn.setIcon(qta.icon('fa5s.external-link-alt', color='#999'))
        history_open_btn.setIconSize(QSize(12, 12))
        history_open_btn.setToolTip("Ouvrir l'historique persistant")
        history_open_btn.setFlat(True)
        history_open_btn.setStyleSheet(StyleManager.PANEL_ICON_BUTTON_CONFORT)
        history_open_btn.clicked.connect(self._open_history_view)
        history_header_layout.addWidget(history_open_btn, 0, Qt.AlignVCenter)

        history_header_layout.addWidget(_make_separator(), 1)

        history_layout.addWidget(history_header_widget)
        # Bords alignés sur la liste des pièces ; haut : l'espace est la poignée (8 px)
        history_layout.setContentsMargins(0, 0, 0, 0)
        history_layout.setSpacing(0)
        
        self.history_list = QTextBrowser()
        self.history_list.setOpenExternalLinks(False)  # Gérer les liens nous-mêmes
        # Sans ceci, QTextBrowser tente aussi d'OUVRIR le lien cliqué comme une page
        # (setSource) : un lien d'action « libelle:… » viderait l'historique affiché.
        self.history_list.setOpenLinks(False)
        
        # Style pour ressembler à une liste
        self.history_list.setStyleSheet("""
            QTextBrowser {
                background-color: #ffffff;
                border: 1px solid #dee2e6;
                border-radius: 4px;
                padding: 4px;
                font-family: 'Monaco', 'Menlo', 'Consolas', monospace;
                font-size: 12px;
            }
        """)
        
        # Connecter la gestion des liens
        self.history_list.anchorClicked.connect(self._handle_history_link)

        # Menu contextuel étendu : rechercher le texte sélectionné (ou le mot sous le
        # curseur à défaut) directement dans le champ Recherche par pièce.
        self.history_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(
            self._show_history_context_menu
        )

        history_layout.addWidget(self.history_list)
        # État vide initial (« Aucune opération pour l'instant ») jusqu'à la 1re entrée
        if hasattr(self, 'user_interaction_service'):
            self.user_interaction_service._refresh_display()
        
        pieces_splitter.addWidget(history_widget)
        
        # Configuration du splitter (50% haut, 50% bas pour plus d'espace à l'historique)
        pieces_splitter.setSizes([200, 200])
        
        # Permettre au widget historique de grandir plus facilement
        pieces_splitter.setStretchFactor(1, 1)  # Historique peut grandir
        self._memoriser_separateur(pieces_splitter, "ui/separateur_pieces_historique")

        # Historique repliable : replié, la liste des pièces prend toute la hauteur
        self._pieces_splitter = pieces_splitter
        self._history_widget = history_widget
        self._history_header_widget = history_header_widget
        self._tailles_avant_repli = None
        deplie = self._historique_deplie_au_lancement()
        self.history_toggle.setChecked(deplie)
        self._afficher_historique(deplie)
        self.history_toggle.toggled.connect(self._afficher_historique)
        
        layout.addWidget(pieces_splitter)

        # Boutons d'export en bas de la colonne de droite (sous l'historique).
        # Disposition : Titre/HTML Marques/HTML Détails, puis Méta Title/Desc/CSV ;
        # seul l'emplacement change, pour dégager totalement le bas du tableau.
        if hasattr(self, 'ui_component_service') and self.ui_component_service:
            self.ui_component_service.add_export_buttons(layout)

        return widget

    def _setup_drag_handle(self):
        """Configurer la poignée de glisser-déposer"""
        self.drag_handle = self.drag_handle_service.create_drag_handle(
            parent=self.table.viewport(), 
            table=self.table, 
            main_window=self
        )
        self.table.viewport().installEventFilter(self)

    def _setup_toolbar(self):
        """Configurer la barre d'outils moderne - Phase 2.5d"""
        # Déléguer la configuration au service spécialisé
        self.toolbar = self.toolbar_service.setup_toolbar()

        # Connecter le service d'indication des doublons au bouton dédié
        # "Nettoyer les doublons" (devient rouge quand des doublons sont en attente)
        if hasattr(self, 'duplicate_indicator_service') and hasattr(self.toolbar_service, 'clean_duplicates_btn'):
            self.duplicate_indicator_service.set_buttons(
                self.toolbar_service.clean_duplicates_btn,
                self.toolbar_service.clean_duplicates_action
            )
            # Bouton à droite de la barre, visible seulement s'il y a des doublons
            self.duplicate_indicator_service.afficher_bouton = \
                self.toolbar_service.afficher_nettoyer_doublons
            from ..core.logger import app_logger
            app_logger.info("✅ Service d'indication des doublons connecté aux boutons")

        self._update_toolbar_states()

    def _setup_statusbar(self):
        """Configurer la barre de statut"""
        from .message_status_bar import MessageStatusBar
        from .incomplete_nav_widget import IncompleteNavWidget
        self.statusbar = MessageStatusBar()
        self.setStatusBar(self.statusbar)

        # « ▲ Lignes à traiter ▼ » en tête de barre, sous le tableau. Hauteur de
        # barre figée sur celle des boutons : elle ne change pas quand le groupe
        # se masque (aucune ligne incomplète) → le contenu de la fenêtre ne bouge pas.
        self.incomplete_nav_widget = IncompleteNavWidget(self)
        self.statusbar.add_leading_widget(self.incomplete_nav_widget)
        self.statusbar.setFixedHeight(self.incomplete_nav_widget.content_height() + 6)
        self._wire_incomplete_nav()

        from ..utils.qt_imports import QPushButton, QWidget, QHBoxLayout
        import qtawesome as qta

        # « Suggestions à valider (N) | ⧉ » juste après (remplace le bandeau
        # au-dessus de la recherche, v3.92.0) : le nom filtre le tableau sur ces
        # appareils, la case accolée ouvre la fenêtre de validation ; masqué tant
        # que N = 0. Pas de « Tout valider » : une suggestion n'est jamais écrite
        # sans regard humain, à la différence d'un auto-complété déjà en base.
        from .bouton_filtre_fenetre import BoutonFiltreFenetre
        from ..data.filtre_traitement import SUGGESTIONS, AUTOCOMPLETES
        self.suggestions_btn = BoutonFiltreFenetre(
            StyleManager.COULEURS_FILTRE_SUGGESTIONS,
            "Type ou Fabricant proposés d'après des références voisines, pas encore "
            "écrits.\nClic : n'afficher que ces appareils dans le tableau (re-clic : "
            "tout réafficher). Une cellule surlignée se valide seule, d'un clic.",
            "Ouvrir la fenêtre de validation des suggestions",
            sur_filtre=lambda: self._basculer_filtre_traitement(SUGGESTIONS),
            sur_fenetre=self._open_suggestion_validation_dialog)
        self.suggestions_btn.setVisible(False)
        self.statusbar.insertWidget(1, self.suggestions_btn)
        self._rafraichir_bouton_suggestions()

        # « ▲ Auto-complétés à vérifier (N) | Tout valider ▼ » ensuite : deux
        # moitiés accolées, encadrées des flèches « ligne à vérifier
        # précédente/suivante », dans un même conteneur masqué tant que N = 0
        from .incomplete_nav_widget import creer_fleche_nav
        from ..utils.qt_imports import QKeySequence
        self.autocompletes_groupe = QWidget()
        cadre = QHBoxLayout(self.autocompletes_groupe)
        cadre.setContentsMargins(0, 0, 0, 0)
        cadre.setSpacing(2)
        fleches_a_verifier = []
        for direction, touche, libelle in (
                ('up', "Ctrl+Alt+Shift+Up", "Ligne auto-complétée précédente"),
                ('down', "Ctrl+Alt+Shift+Down", "Ligne auto-complétée suivante")):
            fleches_a_verifier.append(creer_fleche_nav(
                self, direction, QKeySequence(touche), libelle,
                "Type ou Fabricant auto-complété à contrôler, quelle que soit "
                "la colonne sélectionnée", 'a_verifier'))
        self.a_verifier_prev_btn, self.a_verifier_next_btn = fleches_a_verifier
        cadre.addWidget(self.a_verifier_prev_btn)
        # « Auto-complétés à vérifier (N) | ⧉ | Tout valider » : filtre, fenêtre
        # de vérification, validation en masse
        self.autocompletes_valider_btn = QPushButton("Tout valider")
        self.autocompletes_valider_btn.setIcon(qta.icon('fa5s.check-double', color='white'))
        self.autocompletes_valider_btn.setStyleSheet(StyleManager.AUTOCOMPLETES_VALIDER_BTN)
        self.autocompletes_valider_btn.clicked.connect(self._confirmer_tout_valider_autocompletes)
        self.autocompletes_btn = BoutonFiltreFenetre(
            StyleManager.COULEURS_FILTRE_AUTOCOMPLETES,
            "Type ou Fabricant écrits par l'auto-complétion d'un import, à contrôler."
            "\nClic : n'afficher que ces appareils dans le tableau (re-clic : tout "
            "réafficher).",
            "Ouvrir la fenêtre « Auto-complétés à vérifier »",
            sur_filtre=lambda: self._basculer_filtre_traitement(AUTOCOMPLETES),
            sur_fenetre=self._open_autocompletion_review_dialog,
            suite=self.autocompletes_valider_btn)
        cadre.addWidget(self.autocompletes_btn)
        cadre.addWidget(self.a_verifier_next_btn)
        if hasattr(self, 'table_controller'):
            self.table_controller.set_a_verifier_nav_buttons(*fleches_a_verifier)
        self.autocompletes_groupe.setVisible(False)
        self.statusbar.insertWidget(2, self.autocompletes_groupe)
        self._rafraichir_bouton_autocompletes()

        # « ▲ Types proposés (N) ▼ » : règles de nomenclature (lot 4), masqué tant que N = 0
        from .revue_nomenclature import RevueNomenclature
        self.revue_nomenclature = RevueNomenclature(self)
        self.statusbar.insertWidget(3, self.revue_nomenclature.creer_groupe_barre_etat())
        self.revue_nomenclature.rafraichir()
        
        # Indicateur de sauvegarde : « Sauvegarde… » puis « Sauvegardé » en clair à chaque
        # écriture, effacé 2 s après (EventDrivenSaveService) ; au repos, l'icône seule
        self.save_indicator = StatusLabel('fa5s.save', "", color='green')
        self.save_indicator.setToolTip("Chaque modification est enregistrée aussitôt")
        self.statusbar.addPermanentWidget(self.save_indicator)

        # Connecter l'indicateur au service de sauvegarde événementielle (créé avant la statusbar)
        if hasattr(self, 'event_driven_save_service') and self.event_driven_save_service:
            self.event_driven_save_service.save_indicator = self.save_indicator

        # Plus de pastille « Connecté » : toujours verte (base locale, jamais mise à jour)

        # Quotas d'API restants (logos Agora / EveryParts), juste avant la version
        from .quotas_barre_etat import QuotasBarreEtat
        self.quotas_barre = QuotasBarreEtat(self._open_agora_dialog, self._open_everyparts, self)
        self.statusbar.addPermanentWidget(self.quotas_barre)

        # Version en clair, en gris : une information, pas un état (v3.97.3)
        self.version_label = QLabel(f"v{Config.VERSION}")
        self.version_label.setStyleSheet("color: #90a4ae; font-size: 11px; padding: 0 6px 0 2px;")
        self.version_label.setToolTip(f"Version de l'application : {Config.VERSION}")
        self.statusbar.addPermanentWidget(self.version_label)

    def _wire_incomplete_nav(self):
        """Exposer « Lignes à traiter » et le câbler au service de visibilité/
        compteur et aux flèches du TableController (barre d'état créée après
        la toolbar et le tableau : tous les services sont prêts ici)."""
        nav = self.incomplete_nav_widget
        self.incomplete_filter_btn = nav.filter_btn
        nav_buttons = (nav.prev_btn, nav.next_btn)
        if hasattr(self, 'table_controller'):
            self.table_controller.incomplete_filter_btn = self.incomplete_filter_btn
            # Flèches ▲/▼ « ligne incomplète » autour du bouton
            self.table_controller.set_incomplete_nav_buttons(*nav_buttons)
        if hasattr(self, 'incomplete_button_service'):
            self.incomplete_button_service.set_button(self.incomplete_filter_btn)
            self.incomplete_button_service.set_companions(nav_buttons)
            if hasattr(self, 'table_controller'):
                # Flèches réévaluées à chaque changement du compteur (elles
                # apparaissent actives, pas seulement au chargement suivant)
                self.incomplete_button_service.count_changed.connect(
                    self.table_controller.on_incomplete_count_changed)
            # « Compléter », à droite de la barre : visible tant qu'il reste des lignes incomplètes
            if hasattr(self, 'toolbar_service'):
                self.incomplete_button_service.count_changed.connect(
                    self.toolbar_service.afficher_completer)
            self.incomplete_button_service.set_filter_active(self.show_incomplete_only)
        self._update_incomplete_button_visibility()

    def _init_connections(self):
        """Initialiser les connexions de signaux"""
        pass  # Les connexions sont déjà configurées dans les méthodes de création
    
    def _setup_paste_cleanup_for_search_input(self):
        """Configure l'interception du collage pour le champ de recherche"""
        from ..utils.qt_imports import QLineEdit

        class PasteInterceptor(QLineEdit):
            def __init__(self, parent_window, paste_service):
                super().__init__()
                self.parent_window = parent_window
                self.paste_service = paste_service
                
            def keyPressEvent(self, event):
                # Intercepter Cmd+V (ou Ctrl+V) - Code 86 pour V, modifiers 0x10000000 pour Cmd
                if (event.modifiers() & 0x10000000) and event.key() == 86:  # Cmd+V sur macOS
                    self._handle_paste_event()
                    return
                elif (event.modifiers() & 0x04000000) and event.key() == 86:  # Ctrl+V sur autres OS
                    self._handle_paste_event()
                    return
                    
                super().keyPressEvent(event)
                
            # (QLineEdit n'a pas d'insertFromMimeData — c'est une méthode de QTextEdit :
            # l'ancienne surcharge n'était jamais appelée et a été retirée.)

            def _handle_paste_event(self):
                """Gère l'événement de collage avec nettoyage"""
                from ..utils.qt_imports import QApplication
                clipboard = QApplication.clipboard()
                original_text = clipboard.text()

                if original_text:
                    def _inserer(cleaned_text):
                        # Appelé tout de suite, ou à la fermeture du dialogue de choix
                        # (modal non bloquant, jamais exec_)
                        if cleaned_text != original_text:
                            # insert() remplace la sélection éventuelle, sinon insère
                            # à la position du curseur
                            self.insert(cleaned_text)
                        else:
                            # Collage normal
                            self.paste()

                    self.paste_service.process_paste_content(
                        original_text, self.parent_window, sur_resultat=_inserer
                    )
        
        # Remplacer le QLineEdit standard par notre interceptor
        if hasattr(self, 'search_input') and self.search_input:
            # Sauvegarder les propriétés existantes
            parent = self.search_input.parent()
            text = self.search_input.text()
            placeholder = self.search_input.placeholderText()
            
            # Créer le nouvel input avec interception
            new_input = PasteInterceptor(self, self.paste_cleanup_service)
            new_input.setText(text)
            new_input.setPlaceholderText(placeholder)
            new_input.setClearButtonEnabled(True)  # Bouton × natif intégré au champ
            
            # Remplacer dans le layout
            if parent and hasattr(parent, 'layout') and parent.layout():
                layout = parent.layout()
                
                # Tentative 1: Recherche directe
                search_found = False
                for i in range(layout.count()):
                    if layout.itemAt(i).widget() == self.search_input:
                        # Déconnecter les anciens signaux
                        self._safe_disconnect_search_signals()
                        
                        # Supprimer l'ancien widget
                        layout.removeWidget(self.search_input)
                        self.search_input.deleteLater()
                        
                        # Ajouter le nouveau
                        layout.insertWidget(i, new_input)
                        self.search_input = new_input
                        
                        # Reconnecter les signaux
                        self.search_input.textChanged.connect(
                            self.advanced_search_service.search_with_debounce
                        )
                        search_found = True
                        break
                
                # Tentative 2: Si pas trouvé, chercher dans les sous-layouts
                if not search_found:
                    def find_and_replace_in_layout(layout_to_search, level=0):
                        for i in range(layout_to_search.count()):
                            item = layout_to_search.itemAt(i)
                            if item.widget() == self.search_input:
                                # Déconnecter signaux
                                self._safe_disconnect_search_signals()
                                
                                # Remplacer dans ce layout
                                layout_to_search.removeWidget(self.search_input)
                                self.search_input.deleteLater()
                                layout_to_search.insertWidget(i, new_input)
                                
                                # Mettre à jour la référence 
                                self.search_input = new_input
                                
                                # Reconnecter signaux
                                self.search_input.textChanged.connect(
                                    self.advanced_search_service.search_with_debounce
                                )
                                return True
                            
                            # Si c'est un widget avec un layout, chercher récursivement
                            widget = item.widget()
                            if widget and hasattr(widget, 'layout') and widget.layout():
                                if find_and_replace_in_layout(widget.layout(), level + 1):
                                    return True
                            
                            # Si c'est un layout item direct
                            if item.layout():
                                if find_and_replace_in_layout(item.layout(), level + 1):
                                    return True
                        
                        return False
                    
                    # Chercher récursivement
                    if find_and_replace_in_layout(layout):
                        search_found = True
                    
                # Tentative 3: Fallback setParent si toujours pas trouvé
                if not search_found:
                    self._safe_fallback_replace_search_input(new_input, parent)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur remplacement fallback search_input")
    def _safe_fallback_replace_search_input(self, new_input, parent):
        """Helper sécurisé pour remplacement fallback du search_input"""
        # Déconnecter les anciens signaux
        try:
            self.search_input.textChanged.disconnect()
        except:
            pass

        # Garder les propriétés originales
        size_hint = self.search_input.sizeHint()
        min_size = self.search_input.minimumSize()
        max_size = self.search_input.maximumSize()

        # Configurer le nouveau avec les mêmes propriétés
        new_input.setParent(parent)
        new_input.setMinimumSize(min_size)
        new_input.setMaximumSize(max_size)
        new_input.resize(size_hint)

        # Supprimer l'ancien et montrer le nouveau
        self.search_input.hide()
        self.search_input.deleteLater()
        new_input.show()

        # Remplacer la référence
        self.search_input = new_input

        # Reconnecter les signaux
        self.search_input.textChanged.connect(
            self.advanced_search_service.search_with_debounce
        )

    # --- Méthodes de gestion des données ---


    def _get_modern_style(self) -> str:
        """Retourne le CSS moderne de l'application via StyleManager"""
        return StyleManager.get_modern_style()
    
    @handle_ui_errors(log_prefix="Erreur mise à jour pagination", show_message=False)
    def _update_pagination_controls(self):
        """Mettre à jour les contrôles de pagination - PHASE 5: Délégation vers NavigationService"""
        if hasattr(self, 'navigation_service'):
            # Mettre à jour le total des lignes dans le service
            self.navigation_service.update_total_rows(getattr(self, 'total_rows', 0))
            # Le service gère automatiquement la mise à jour des contrôles
        else:
            app_logger.warning("NavigationService non disponible, pagination manuelle non implémentée")
    
    
    def _next_page(self):
        """Aller à la page suivante - PHASE 5: Délégation vers NavigationService"""
        self.navigation_service.next_page()
    
    
    
    
    
    
    def _navigate_to_empty_cell(self, direction='down'):
        """Navigation intelligente - PHASE 5: Délégation vers CellEditingService"""
        return self.cell_editing_service.navigate_to_empty_cell(direction)

    @handle_ui_errors(log_prefix="Erreur affichage valeurs colonne", show_message=True)
    def _show_column_values_list(self, prefill: str = ""):
        """Afficher la fenêtre d'auto-complétion selon la colonne (Cmd+D) - Délégation au service"""
        current_item = self.table.currentItem()
        current_col = self.table.currentColumn()

        # Plusieurs lignes sélectionnées dans Type ou Fabricant : une seule valeur
        # pour toutes (la fenêtre ne propose alors pas de suggestion, propre à un
        # appareil).
        lignes = self._lignes_selectionnees_dans_colonne(current_col)
        if len(lignes) > 1:
            self.autocompletion_service.show_column_values_dialog(
                self.table, current_item, current_col, prefill=prefill, nb_lignes=len(lignes),
                sur_resultat=lambda valeur: self._ecrire_valeur_selection(current_col, lignes, valeur))
            return

        # Appelé à la validation du dialogue (modal non bloquant, jamais exec_) ;
        # même garde d'erreur que la méthode, qui a rendu la main entre-temps.
        @handle_ui_errors(log_prefix="Erreur affichage valeurs colonne", show_message=True)
        def _ecrire(_fenetre, selected_value):
            # Écrire dans le modèle → cell_edited → pipeline complet (save, undo, etc.)
            row = self.table.currentRow()
            model = self.table_controller.model
            if model:
                model.setData(model.index(row, current_col), selected_value, Qt.EditRole)

        self.autocompletion_service.show_column_values_dialog(
            self.table, current_item, current_col, prefill=prefill, sur_resultat=(lambda *a: _ecrire(self, *a))
        )

    # Colonnes où une valeur peut être donnée à toute la sélection (Type, Fabricant)
    _COLONNES_VALEUR_SELECTION = (0, 1)

    def _lignes_selectionnees_dans_colonne(self, colonne) -> list:
        """Lignes sélectionnées dans `colonne` (Type ou Fabricant), triées ; [] pour
        les autres colonnes, ou si la ligne courante n'en fait pas partie (Cmd+D
        vise alors la seule cellule courante, comme avant)."""
        if colonne not in self._COLONNES_VALEUR_SELECTION:
            return []
        selection = self.table.selectionModel() if hasattr(self.table, 'selectionModel') else None
        if selection is None:
            return []
        lignes = sorted({idx.row() for idx in selection.selectedIndexes()
                         if idx.column() == colonne})
        return lignes if self.table.currentRow() in lignes else []

    @handle_ui_operation_errors(return_value=0, log_prefix="Erreur valeur à toute la sélection")
    def _ecrire_valeur_selection(self, colonne, lignes, valeur) -> int:
        """Écrit `valeur` dans `colonne` sur toutes les `lignes` sélectionnées.

        Même chemin que la saisie d'une cellule (setData → cell_edited : casse
        alignée sur la base, historique, indicateur de suggestion dissipé), mais :
        - une seule sauvegarde, par id d'appareil (EventDrivenSaveService) ;
        - une seule action d'annulation : un Cmd+Z défait toute l'écriture.
        Les cellules non éditables ou déjà à cette valeur sont ignorées.
        Retourne le nombre de cellules écrites.
        """
        if not isinstance(valeur, str):
            return 0   # candidat de suggestion : jamais proposé pour une sélection
        model = self.table_controller.model
        champ = self._get_db_field_name(colonne)
        if model is None or not champ:
            return 0
        # Validée une fois ici : sinon un avertissement par ligne.
        verdict = self.validator.validate_field(champ, valeur)
        if not verdict.is_valid:
            MessageHelper.show_warning(self, verdict.error_message, Messages.TITLE_WARNING)
            return 0

        self._bulk_edit_collector = set()
        self._undo_groupe = []
        updates_by_db_id = {}
        try:
            for row in lignes:
                index = model.index(row, colonne)
                if not (index.isValid() and model.flags(index) & Qt.ItemIsEditable):
                    continue
                if (model.data(index, Qt.DisplayRole) or "") == valeur:
                    continue
                model.setData(index, valeur, Qt.EditRole)
                db_id = model.get_db_id(row)
                if (row, colonne) in self._bulk_edit_collector and db_id is not None:
                    # Valeur retenue après alignement de casse (« DELTA » → « Delta »)
                    updates_by_db_id[db_id] = {champ: model.data(index, Qt.DisplayRole) or ""}
        finally:
            self._bulk_edit_collector = None
            actions, self._undo_groupe = self._undo_groupe, None

        if actions:
            self.undo_manager.add_action({'type': 'cell_edits', 'actions': actions})
        if updates_by_db_id:
            self.event_driven_save_service.enregistrer_champs_appareils(updates_by_db_id)
        self._update_toolbar_states()
        app_logger.info(f"[Saisie] {champ} = « {valeur} » sur {len(updates_by_db_id)} ligne(s) sélectionnée(s)")
        return len(updates_by_db_id)

    def _apply_suggestion_decisions(self, decisions):
        """Cœur batché partagé : applique une liste de décisions [(db_id, candidat)]
        en UNE seule transaction (collecteur `_bulk_edit_collector` →
        `save_cells_batch_immediate`), dissipe les indicateurs appliqués et rafraîchit
        le compteur de la barre d'état. Utilisé par le bouton « sans concurrence » ET
        par la fenêtre de validation (un seul chemin d'écriture = pas de divergence).

        `candidat` porte au minimum 'type'/'manufacturer' (valeurs retenues, possiblement
        éditées) et idéalement 'ref'/'score' pour la provenance dans l'historique groupé.
        Retourne le nombre d'appareils effectivement traités.
        """
        model = self.table_controller.model
        if not model or not decisions:
            return 0

        # Au-delà de ce seuil, l'application (setData ×2 + undo + historique par
        # appareil, sur le thread UI) prend assez de temps pour donner l'impression
        # d'un gel : on affiche alors une ProgressDialog rafraîchie via processEvents.
        BULK_PROGRESS_THRESHOLD = 50
        total = len(decisions)
        progress = None
        if total > BULK_PROGRESS_THRESHOLD:
            from .progress_dialog import ProgressDialog
            # Pas de bouton Annuler : une application partielle serait incohérente.
            progress = ProgressDialog("Application des suggestions", None, 0, total, self)
            progress.show()
            QApplication.processEvents()
        # Throttle du rafraîchissement (~1 % ou tous les 50 items, au moins 1).
        step = max(1, total // 100, 50)

        # Application en mémoire (UI + undo + historique + provenance) via setData →
        # cell_edited → _apply_cell_edit_logic. Le collecteur est armé pour que ce
        # tronc commun n'enclenche PAS une sauvegarde par cellule (chemin (row,col)
        # fragile au virtual scroll) ; la persistance réelle se fait ensuite par db_id.
        self._bulk_edit_collector = set()
        updates_by_db_id = {}
        # Appareils hors page (non chargés) : setData est impossible, donc ni
        # historique ni annulation par ce chemin. Historisés après la boucle.
        hors_page = {}
        try:
            for idx, (db_id, cand) in enumerate(decisions):
                if model.find_row_by_db_id(db_id) is None:
                    hors_page[db_id] = cand
                else:
                    self._apply_suggestion_with_provenance(cand, model, db_id)
                    self._vider_champs(cand, model, db_id)
                fields = {champ: '' for champ in cand.get('vider', ())}
                if (cand.get('type') or '').strip():
                    fields['type'] = cand['type']
                if (cand.get('manufacturer') or '').strip():
                    fields['manufacturer'] = cand['manufacturer']
                if fields:
                    updates_by_db_id[db_id] = fields
                if progress is not None and (idx % step == 0 or idx == total - 1):
                    done = idx + 1
                    progress.setValue(done)
                    progress.setLabelText(f"Application des suggestions… ({done}/{total})")
                    QApplication.processEvents()
        finally:
            self._bulk_edit_collector = None

        # Persistance directe par db_id en UNE transaction : indépendante de la
        # pagination (une ligne hors page virtuelle est sauvegardée correctement,
        # là où la conversion (row,col)→item() la perdait silencieusement).
        if progress is not None:
            progress.setLabelText("Enregistrement…")
            QApplication.processEvents()
        if hors_page:
            self._historiser_suggestions_hors_page(hors_page, updates_by_db_id)
        db_ops = getattr(self, 'database_operations_service', None)
        if db_ops is not None and updates_by_db_id:
            db_ops.save_cells_batch(updates_by_db_id)

        # Dissiper les indicateurs appliqués + rafraîchir le compteur.
        for db_id, _ in decisions:
            model.clear_suggestion(db_id)
        self.table_controller._update_similarity_indicator()
        if progress is not None:
            progress.close()
        return len(decisions)

    def _open_suggestion_validation_dialog(self):
        """Ouvre la fenêtre de validation polyvalente des suggestions Type/Marque.

        Tableau de synthèse de TOUTES les suggestions (y compris à plusieurs candidats
        concurrents) : cases à cocher, choix du candidat, édition à la volée, scores.
        Validation = applique les seules lignes cochées via `_apply_suggestion_decisions`
        (batché, historisé). Non bloquant (show() + callback).
        """
        from .fenetre_unique import fenetre_ouverte, mettre_au_premier_plan, ouvrir_unique
        # Déjà ouverte : ramenée devant sans la recharger (cases cochées conservées)
        existante = fenetre_ouverte(self, 'suggestions')
        if existante is not None:
            mettre_au_premier_plan(existante)
            return
        model = self.table_controller.model
        if not model or not hasattr(model, 'suggestions_snapshot'):
            return
        # Les appareils hors page (ex. existants touchés par un import) sont relus
        # en base ; ceux qui ont disparu sont retirés, d'où le rafraîchissement.
        snapshot = model.suggestions_snapshot(
            lire_hors_page=self.db_manager.lire_appareils_par_id)
        self.table_controller._update_similarity_indicator()
        if not snapshot:
            self.user_interaction_service.add_to_history(
                "Validation des suggestions : aucune suggestion en attente.")
            return
        from .suggestion_validation_dialog import SuggestionValidationDialog

        def _on_validate(decisions):
            nb_hors_page = sum(1 for db_id, _ in decisions
                               if model.find_row_by_db_id(db_id) is None)
            applied = self._apply_suggestion_decisions(decisions)
            if applied:
                detail = (f" (dont {nb_hors_page} hors de la page affichée, "
                          f"non annulable{'s' if nb_hors_page > 1 else ''} par Cmd+Z)"
                          if nb_hors_page else "")
                self.user_interaction_service.add_to_history(
                    f"Suggestions validées via la fenêtre : "
                    f"{pluralize(applied, 'appareil')} complété{'s' if applied > 1 else ''}"
                    f"{detail}.")

        def _pick_value(db_field, current_value, candidates, sur_resultat):
            # Réutilise la fenêtre Cmd+D (valeurs existantes + suggestions) du tableau.
            self.autocompletion_service.show_field_values_dialog(
                db_field, current_value, suggestions=candidates, sur_resultat=sur_resultat
            )

        def _creer():
            dialogue = SuggestionValidationDialog(
                self, snapshot, on_validate=_on_validate, value_picker=_pick_value,
                on_refuse=self._refuser_suggestions,
                preuves=lambda entree: self.db_manager.voter_par_pieces(entree['db_id']),
            )
            dialogue.show()
            return dialogue
        self._suggestion_validation_dialog = ouvrir_unique(self, 'suggestions', _creer)

    def _rafraichir_bouton_suggestions(self):
        """Compteur et visibilité du bouton « Suggestions à valider (N) », d'après
        les suggestions en attente du modèle (aucune lecture en base)."""
        bouton = getattr(self, 'suggestions_btn', None)
        if bouton is None:
            return
        model = getattr(getattr(self, 'table_controller', None), 'model', None)
        n = model.pending_suggestions_count if model is not None else 0
        bouton.setText(f"Suggestions à valider ({n})")
        bouton.setVisible(n > 0)
        desactiver = getattr(self, '_desactiver_filtre_si_vide', None)
        if desactiver is not None:
            from ..data.filtre_traitement import SUGGESTIONS
            desactiver(SUGGESTIONS, n)

    def _rafraichir_bouton_autocompletes(self):
        """Compteur du bouton « Auto-complétés à vérifier (N) » et italique des
        cellules concernées dans le tableau, relus dans la table de trace (petite :
        quelques centaines de lignes au plus après un gros import)."""
        bouton = getattr(self, 'autocompletes_btn', None)
        lire = getattr(getattr(self, 'db_manager', None),
                       'lire_autocompletions_a_verifier', None)
        if bouton is None or lire is None:
            return
        lignes = lire()
        if lignes is None:   # lecture échouée (journalisée) : on garde l'affichage
            return
        par_appareil = {}
        for (appareil_id, _rm, _cr, _t, _f, champ, _v, source, accord, total, _ts) in lignes:
            par_appareil.setdefault(appareil_id, {})[champ] = (source, accord, total)
        model = getattr(getattr(self, 'table_controller', None), 'model', None)
        if model is not None and hasattr(model, 'set_autocompletes'):
            model.set_autocompletes(par_appareil)
            # Flèches « ligne à vérifier » : la liste vient de changer
            self.table_controller.on_autocompletes_changed()
        n = len(par_appareil)
        bouton.setText(f"Auto-complétés à vérifier ({n})")
        valider = getattr(self, 'autocompletes_valider_btn', None)
        if valider is not None:
            valider.setToolTip(f"Marquer les {pluralize(n, 'appareil')} comme vérifiés "
                               f"sans ouvrir la fenêtre (une confirmation est demandée)")
        groupe = getattr(self, 'autocompletes_groupe', None)
        (groupe or bouton).setVisible(n > 0)
        desactiver = getattr(self, '_desactiver_filtre_si_vide', None)
        if desactiver is not None:
            from ..data.filtre_traitement import AUTOCOMPLETES
            desactiver(AUTOCOMPLETES, n)

    @staticmethod
    def _repartition_confiance(entrees):
        """Compte des appareils à vérifier par niveau de confiance (champ le
        moins sûr de chacun), pour la confirmation de « Tout valider ».

        Returns: {'unanimes', 'source_unique', 'partagees', 'inconnues'}.
        """
        from .autocompletion_review_dialog import confiance
        compte = {'unanimes': 0, 'source_unique': 0, 'partagees': 0, 'inconnues': 0}
        for entree in entrees:
            accord, total = confiance(entree)
            if accord is None:
                compte['inconnues'] += 1
            elif accord < total:
                compte['partagees'] += 1
            elif total == 1:
                compte['source_unique'] += 1
            else:
                compte['unanimes'] += 1
        return compte

    def _confirmer_tout_valider_autocompletes(self):
        """« Tout valider » : confirmation non bloquante (show() + callback), qui
        rappelle la confiance des sources — une validation en masse ne s'annule pas."""
        from .autocompletion_review_dialog import regrouper_traces
        from ..utils.qt_imports import QMessageBox
        entrees = regrouper_traces(self.db_manager.lire_autocompletions_a_verifier())
        if not entrees:
            self._rafraichir_bouton_autocompletes()
            return
        n = len(entrees)
        compte = self._repartition_confiance(entrees)
        lignes = []
        if compte['unanimes']:
            lignes.append(f"{compte['unanimes']} sur sources unanimes (2 sources ou plus).")
        doutes = [(compte['source_unique'], "sur une seule source"),
                  (compte['partagees'], "sur des sources partagées"),
                  (compte['inconnues'], "de confiance inconnue")]
        for nombre, libelle in doutes:
            if nombre:
                lignes.append(f"<span style='color:#b06a00;'>{nombre} {libelle} : "
                              f"à regarder en cas de doute.</span>")

        boite = QMessageBox(self)
        boite.setIcon(QMessageBox.Question)
        boite.setWindowTitle("Tout valider")
        boite.setTextFormat(Qt.RichText)
        boite.setText(f"<b>Marquer les {pluralize(n, 'appareil')} auto-complété"
                      f"{'s' if n > 1 else ''} comme vérifiés ?</b>")
        boite.setInformativeText("<br>".join(lignes))
        voir = boite.addButton("Voir la liste", QMessageBox.ActionRole)
        boite.addButton("Annuler", QMessageBox.RejectRole)
        valider = boite.addButton("Tout valider", QMessageBox.AcceptRole)
        valider.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        boite.setDefaultButton(valider)
        # QMessageBox ignore setMinimumWidth : une entretoise dans sa grille évite
        # que la question se coupe au milieu de « auto-complétés »
        from PyQt5.QtWidgets import QSpacerItem, QSizePolicy
        grille = boite.layout()
        grille.addItem(QSpacerItem(440, 0, QSizePolicy.Minimum, QSizePolicy.Expanding),
                       grille.rowCount(), 0, 1, grille.columnCount())
        ids = [e['id'] for e in entrees]

        def _on_choix(bouton):
            if bouton is valider:
                self._marquer_lignes_verifiees(ids, origine="bouton « Tout valider »")
            elif bouton is voir:
                self._open_autocompletion_review_dialog()

        boite.buttonClicked.connect(_on_choix)
        boite.setWindowModality(Qt.WindowModal)
        self._confirmation_tout_valider = boite   # garder une référence (show non bloquant)
        boite.show()

    def _refuser_autocompletions(self, refus):
        """Refus dans « Auto-complétés à vérifier » (v3.94.0) : les champs
        auto-complétés sont vidés (même chemin batché, annulable et historisé que
        les corrections) et le refus est mémorisé, pour que l'import ne les
        réécrive pas. Le déclencheur SQL retire alors les traces.

        refus : [(appareil_id, {champ: valeur auto-complétée})].
        """
        if not refus:
            return 0
        self.db_manager.enregistrer_refus(
            (appareil_id, champ, valeur)
            for appareil_id, champs in refus for champ, valeur in champs.items())
        decisions = [(appareil_id, {'vider': list(champs),
                                    'provenance': "refus d'auto-complétion"})
                     for appareil_id, champs in refus]
        self._apply_suggestion_decisions(decisions)
        self._rafraichir_bouton_autocompletes()
        n = len(refus)
        self.user_interaction_service.add_to_history(
            f"Auto-complétés refusés : {pluralize(n, 'appareil')} — champ{'s' if n > 1 else ''} "
            f"vidé{'s' if n > 1 else ''}, l'import ne les réécrira plus.")
        return n

    def _marquer_lignes_verifiees(self, appareil_ids, origine="depuis le tableau"):
        """Retire les traces des appareils donnés, sans toucher à leurs valeurs
        (clic droit « Marquer comme vérifié », bouton « Tout valider »)."""
        retirees = self.db_manager.marquer_autocompletions_verifiees(appareil_ids)
        self._rafraichir_bouton_autocompletes()
        if retirees:
            self.user_interaction_service.add_to_history(
                f"Auto-complétés vérifiés : {pluralize(len(appareil_ids), 'appareil')} "
                f"({origine}).")

    def _open_autocompletion_review_dialog(self):
        """Fenêtre « Auto-complétés à vérifier » (show() + callback).

        Les corrections passent par `_apply_suggestion_decisions` (même chemin batché
        et historisé que les suggestions) : le déclencheur SQL retire la trace du
        champ modifié, puis les appareils cochés sont marqués vérifiés.
        """
        from .autocompletion_review_dialog import AutocompletionReviewDialog, regrouper_traces
        from .fenetre_unique import fenetre_ouverte, mettre_au_premier_plan, ouvrir_unique
        # Déjà ouverte : ramenée devant sans la recharger (cases cochées conservées)
        existante = fenetre_ouverte(self, 'autocompletes')
        if existante is not None:
            mettre_au_premier_plan(existante)
            return
        entrees = regrouper_traces(self.db_manager.lire_autocompletions_a_verifier())
        self._rafraichir_bouton_autocompletes()
        if not entrees:
            self.user_interaction_service.add_to_history(
                "Auto-complétés à vérifier : aucun appareil en attente.")
            return

        def _on_validate(verifies, corrections):
            provenance = "vérification des auto-complétés"
            decisions = [(appareil_id, dict(champs, provenance=provenance))
                         for appareil_id, champs in corrections]
            corriges = self._apply_suggestion_decisions(decisions) if decisions else 0
            self.db_manager.marquer_autocompletions_verifiees(verifies)
            self._rafraichir_bouton_autocompletes()
            detail = f", dont {pluralize(corriges, 'corrigé')}" if corriges else ""
            self.user_interaction_service.add_to_history(
                f"Auto-complétés vérifiés : {pluralize(len(verifies), 'appareil')}{detail}.")

        def _pick_value(db_field, current_value, candidates, sur_resultat):
            self.autocompletion_service.show_field_values_dialog(
                db_field, current_value, suggestions=candidates, sur_resultat=sur_resultat)

        def _creer():
            dialogue = AutocompletionReviewDialog(
                self, entrees, on_validate=_on_validate, value_picker=_pick_value,
                on_refuse=self._refuser_autocompletions,
                preuves=lambda entree: self.db_manager.voter_par_pieces(entree['id']))
            dialogue.show()
            return dialogue
        self._autocompletion_review_dialog = ouvrir_unique(self, 'autocompletes', _creer)

    @staticmethod
    def _provenance_suggestion(candidate):
        """Libellé de provenance d'une suggestion appliquée, pour l'historique groupé
        (suggestion par similarité ou type de la pièce)."""
        from ..services.reference_similarity_service import provenance_candidat
        return provenance_candidat(candidate)

    def _historiser_suggestions_hors_page(self, hors_page, updates_by_db_id):
        """Inscrit dans l'historique groupé, avec leur provenance, les suggestions
        appliquées à des appareils non chargés dans la page courante.

        Appelée AVANT la persistance : les anciennes valeurs sont relues en base.
        Pas d'action d'annulation : la pile Cmd+Z est indexée par ligne affichée,
        qui n'existe pas pour ces appareils.
        """
        anciens = self.db_manager.lire_appareils_par_id(list(hors_page)) or {}
        colonnes = (('type', 0), ('manufacturer', 1))
        for db_id, cand in hors_page.items():
            champs = updates_by_db_id.get(db_id, {})
            avant = anciens.get(db_id, ('', '', '', ''))
            source = self._provenance_suggestion(cand)
            # Même libellé que pour une ligne affichée : « réf. modèle - réf. commerciale ».
            reference = " - ".join(r.strip() for r in (avant[2] or '', avant[3] or '')
                                   if r.strip()) or None
            for champ, col in colonnes:
                if champ not in champs:
                    continue
                old_value = avant[col] or ''
                if old_value == champs[champ]:
                    continue
                self.grouped_history_service.add_modification(
                    db_id, self._get_column_display_name(col), old_value, champs[champ],
                    source=source, reference=reference)

    def _vider_champs(self, candidate, model, db_id):
        """Vide les champs listés dans candidate['vider'] (refus d'une
        auto-complétion, v3.94.0), par le même tronc commun que les écritures :
        annulation et historique compris."""
        champs = candidate.get('vider') or ()
        row = model.find_row_by_db_id(db_id) if champs else None
        if row is None:
            return
        self._suggestion_provenance = self._provenance_suggestion(candidate)
        try:
            for champ in champs:
                model.set_field_value(row, 0 if champ == 'type' else 1, '')
        finally:
            self._suggestion_provenance = None

    def _apply_suggestion_with_provenance(self, candidate, model, db_id):
        """Applique un candidat en marquant la provenance pour l'historique groupé
        (visible dans l'entrée comme « source : suggestion réf. X (score Y) »)."""
        self._suggestion_provenance = self._provenance_suggestion(candidate)
        try:
            return self.autocompletion_service.apply_suggestion_pair(candidate, model, db_id)
        finally:
            self._suggestion_provenance = None

    def _resolve_suggestion_inline(self, index, suggestions):
        """Clic sur l'icône de suggestion (delegate) : application rapide.

        - 1 seul candidat → appliquer directement Type+Marque (pas de dialogue).
        - Plusieurs candidats en concurrence → ouvrir le chooser pour décider.
        """
        if not suggestions:
            return
        model = self.table_controller.model
        if not model:
            return
        db_id = model.get_db_id(index.row())
        if db_id is None:
            return
        if len(suggestions) == 1:
            self._apply_suggestion_with_provenance(suggestions[0], model, db_id)
            self.table_controller.clear_similarity_suggestion(db_id)
        else:
            self._show_suggestion_dialog(index, suggestions, db_id)

    def _show_suggestion_dialog(self, index, suggestions, db_id):
        """Ouvre le dialogue d'autocomplétion enrichi des suggestions, au clic sur une
        cellule Type/Marque ayant une suggestion par similarité en attente.

        Le dialogue renvoie soit un dict (candidat choisi → application en paire),
        soit un str (valeur libre saisie → écriture de la seule colonne cliquée).
        """
        col = index.column()
        current_item = self.table.currentItem() if hasattr(self.table, 'currentItem') else None

        def _appliquer(result):
            # Appelé à la validation du dialogue (modal non bloquant, jamais exec_)
            model = self.table_controller.model
            if not model:
                return
            if isinstance(result, dict):
                # Candidat choisi : appliquer Type + Marque, puis dissiper l'indicateur.
                self._apply_suggestion_with_provenance(result, model, db_id)
                self.table_controller.clear_similarity_suggestion(db_id)
            else:
                # Valeur libre : écrire uniquement la colonne cliquée (pipeline complet).
                model.setData(model.index(index.row(), col), result, Qt.EditRole)

        self.autocompletion_service.show_column_values_dialog(
            self.table, current_item, col, suggestions=suggestions, sur_resultat=_appliquer
        )

    def _get_db_field_name(self, ui_column: int) -> str:
        """Mapper l'index de colonne UI vers le nom de champ DB"""
        # Mapping avec la nouvelle colonne Nb Pièces
        # UI: Type(0), Fabricant(1), Ref_Modele(2), Commercial_Ref(3), Other_Ref(4), Category(5), Notes(6), Nb_Pieces(7)
        # DB: type, manufacturer, ref_modele, commercial_ref, other_ref, category, notes
        if ui_column < len(Config.DB_HEADERS):
            column_mapping = {
                0: 'type',           # Colonne A -> Type
                1: 'manufacturer',   # Colonne B -> Fabricant  
                2: 'ref_modele',     # Colonne C -> Référence modèle
                3: 'commercial_ref', # Colonne D -> Référence commerciale ✅
                4: 'other_ref',      # Colonne E -> Autre référence
                5: 'category',       # Colonne F -> Catégorie
                6: 'notes'           # Colonne G -> Notes
            }
            return column_mapping.get(ui_column)
        else:
            # Colonne 7 = Nb pièces (lecture seule, pas de champ DB correspondant)
            return None

    # ── Helpers table unifiés (QTableWidget / QTableView) ───────────────────

    def _get_cell_text(self, row: int, col: int) -> str:
        """Lire le texte d'une cellule — fonctionne en mode QTableWidget et QTableView."""
        model = self.table_controller.model
        if model:
            return model.data(model.index(row, col), Qt.DisplayRole) or ""
        return ""

    def _set_cell_value_in_table(self, row: int, col: int, value: str) -> None:
        """Écrire une valeur dans la table sans déclencher les signaux d'édition.

        Bloque les signaux du modèle pour éviter le déclenchement de cell_edited
        (undo/redo silencieux). Émet dataChanged manuellement pour rafraîchir la vue.
        """
        model = self.table_controller.model
        if model:
            # set_field_value : écrit aussi une ligne chargée mais pas encore révélée
            # par le défilement, que setData refuse
            model.blockSignals(True)
            model.set_field_value(row, col, value)
            model.blockSignals(False)
            # Notifier la vue manuellement (dataChanged était bloqué)
            idx = model.index(row, col)
            if idx.isValid():
                model.dataChanged.emit(idx, idx, [Qt.DisplayRole])

    # ────────────────────────────────────────────────────────────────────────

    
    
    def _init_previous_values(self):
        """Initialiser les valeurs précédentes pour toutes les cellules après le chargement"""
        return self._safe_init_previous_values()

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur initialisation valeurs précédentes")
    def _safe_init_previous_values(self):
        """Helper sécurisé pour initialiser les valeurs précédentes"""
        for row in range(self.table.rowCount()):
            for col in range(self.table.columnCount()):
                self.previous_values[(row, col)] = self._get_cell_text(row, col)
    

    def _on_cell_changed_model(self, row: int, col: int, old_value: str, new_value: str):
        """Gérer les modifications de cellules (mode QTableView).
        Reçoit (row, col, old_value, new_value) depuis AppareillsTableModel.cell_edited.
        """
        model = self.table_controller.model if hasattr(self.table_controller, 'model') else None
        if model and model.signalsBlocked():
            return

        if old_value == new_value:
            return

        # Validation (les colonnes read-only sont filtrées en amont par flags() du modèle)
        field_name = self._get_db_field_name(col)
        if field_name:
            validation_result = self.validator.validate_field(field_name, new_value)
            if not validation_result.is_valid:
                MessageHelper.show_warning(self, validation_result.error_message, Messages.TITLE_WARNING)
                if model:
                    model.blockSignals(True)
                    model.setData(model.index(row, col), old_value)
                    model.blockSignals(False)
                    idx = model.index(row, col)
                    model.dataChanged.emit(idx, idx, [Qt.DisplayRole])
                return

        # Type/Marque : orthographe de la base (« DELTA » → « Delta »). Couvre
        # l'édition, Cmd+D et la poignée de remplissage, qui passent tous ici. La
        # cellule affiche aussitôt la valeur retenue, que la sauvegarde, l'annulation
        # et l'historique reprennent ensuite.
        service_casse = self.normalisation_casse.get(field_name)
        if service_casse and new_value:
            retenue = service_casse.normaliser(new_value)
            if retenue != new_value:
                app_logger.info(f"[Saisie] {field_name} aligné sur la base : {new_value} → {retenue}")
                self._set_cell_value_in_table(row, col, retenue)
                new_value = retenue
                if old_value == new_value:
                    return

        db_id = model.get_db_id(row) if model else None
        # Saisie dans le tableau : il montre déjà la valeur, ses écritures (sauvegarde,
        # trace, historique) ne font pas relire le tableau au retour sur la fenêtre
        # (sinon la fermeture d'une fenêtre de suggestion déplaçait la sélection).
        with sans_relecture(getattr(self, 'db_manager', None)):
            self._apply_cell_edit_logic(row, col, old_value, new_value, db_id)

        # Dissiper l'indicateur de suggestion dès que l'utilisateur renseigne Type/Marque
        # (manuellement ou via une suggestion appliquée) — la ligne n'est plus « à compléter ».
        if col in (0, 1) and new_value.strip() and db_id is not None:
            if hasattr(self.table_controller, 'clear_similarity_suggestion'):
                self.table_controller.clear_similarity_suggestion(db_id)

    def _apply_cell_edit_logic(self, row: int, col: int, old_value: str, new_value: str, db_id):
        """Tronc commun post-validation : sauvegarde, historique et mises à jour UI."""
        # Sauvegarde
        bulk_collector = getattr(self, '_bulk_edit_collector', None)
        if bulk_collector is not None:
            # Effacement multi-cellules (Suppr) : la sauvegarde est différée et
            # regroupée en une seule transaction par l'appelant (cf. CustomTableView)
            bulk_collector.add((row, col))
        elif hasattr(self, 'event_driven_save_service') and self.event_driven_save_service:
            self.event_driven_save_service.handle_cell_changed(row, col, new_value, self.table)

        # Historique undo (regroupé en une action par l'appelant s'il arme
        # `_undo_groupe`, cf. _ecrire_valeur_selection)
        action = {
            'type': 'cell_edit',
            'row': row,
            'col': col,
            'old_value': old_value,
            'new_value': new_value,
            'db_id': db_id,
        }
        undo_groupe = getattr(self, '_undo_groupe', None)
        if undo_groupe is not None:
            undo_groupe.append(action)
        else:
            self.undo_manager.add_action(action)
        self._safe_add_to_grouped_history(row, col, old_value, new_value)

        # Mettre à jour la valeur précédente
        self.previous_values[(row, col)] = new_value

        self._update_toolbar_states()
        self._update_incomplete_button_visibility()
        if hasattr(self, 'duplicate_indicator_service'):
            self.duplicate_indicator_service.schedule_update()

    def _on_selection_changed(self):
        """Gérer le changement de sélection"""
        self._position_drag_handle()
        self.pieces_panel_service.update_pieces_panel()

    # --- Méthodes utilitaires ---

    @handle_ui_column_errors(return_value="Colonne inconnue")
    def _get_column_display_name(self, col_index):
        """
        Récupère le nom d'affichage d'une colonne basé sur son index

        Args:
            col_index (int): Index de la colonne (0-based)

        Returns:
            str: Nom d'affichage de la colonne
        """
        if 0 <= col_index < len(Config.UI_HEADERS):
            return Config.UI_HEADERS[col_index]
        else:
            return f"Colonne {col_index + 1}"

    # --- Méthodes d'export ---

    def _export_data(self, export_format: ExportFormat, profile_name: str = None):
        """Export avec sélection de référence - PHASE 4 : Service unifié"""
        # Pour les exports HTML, utiliser l'export rapide sans dialogue de référence
        if export_format in [ExportFormat.HTML_BRANDS, ExportFormat.HTML_DETAILS]:
            return self.export_manager.export_data(export_format, ExportType.QUICK,
                                                   profile_name=profile_name)
        else:
            return self.export_manager.export_data(export_format, ExportType.MAIN)


    # --- Méthodes utilitaires ---

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur ajout historique groupé")
    def _safe_add_to_grouped_history(self, row: int, col: int, old_value: str, new_value: str):
        """Helper sécurisé pour ajouter à l'historique groupé avec fallback"""
        # Obtenir le nom de la colonne
        column_name = self._get_column_display_name(col)

        # Provenance transitoire (ex: application d'une suggestion par similarité).
        source = getattr(self, '_suggestion_provenance', None)

        # Utiliser le service de groupement d'historique
        if getattr(self, 'auto_save_enabled', True):
            try:
                db_id = self.table_fill_service.get_db_id_from_row(self.table, row)
                self.grouped_history_service.add_modification(db_id, column_name, old_value, new_value, source=source)
            except Exception as e:
                # Fallback vers historique normal en cas d'erreur
                app_logger.warning(f"Erreur historique groupé, fallback: {e}")
                self.user_interaction_service.add_to_history(f"Modification {column_name}: '{old_value}' → '{new_value}'")

    def _update_toolbar_states(self):
        """Mettre à jour l'état des boutons"""
        self.undo_action.setEnabled(self.undo_manager.can_undo())
        self.redo_action.setEnabled(self.undo_manager.can_redo())

    @handle_drag_operation_errors(return_value=None, title="Erreur vérification sélection")
    def _safe_check_selection(self):
        """Vérifier la sélection et cacher le drag handle si vide"""
        sm = self.table.selectionModel()
        if not sm or not sm.hasSelection():
            self.drag_handle.hide()
            return None
        return sm.selectedIndexes()

    @handle_drag_operation_errors(return_value=None, title="Erreur positionnement drag handle")
    def _safe_position_drag_handle_at_selection(self, selected):
        """Positionner le drag handle à la sélection"""
        # selected = liste de QModelIndex (depuis selectionModel().selectedIndexes())
        # Filtrer les colonnes masquées pour éviter que visualRect() retourne un rect invalide
        visible_indexes = [idx for idx in selected if not self.table.isColumnHidden(idx.column())]
        if not visible_indexes:
            self.drag_handle.hide()
            return
        bottom_row = max(idx.row() for idx in visible_indexes)
        right_col = max(idx.column() for idx in visible_indexes)
        # Masquer la poignée sur les colonnes où le drag est interdit
        if right_col in {2, 3, 4}:
            self.drag_handle.hide()
            return
        model_idx = self.table.model().index(bottom_row, right_col)
        rect = self.table.visualRect(model_idx)

        if rect.isValid():
            handle_x = rect.right() - self.drag_handle.width() + 1
            handle_y = rect.bottom() - self.drag_handle.height() + 1

            viewport_rect = self.table.viewport().rect()
            if (handle_x >= 0 and handle_y >= 0 and
                handle_x < viewport_rect.width() and
                handle_y < viewport_rect.height()):
                self.drag_handle.move(handle_x, handle_y)
                self.drag_handle.show()
            else:
                self.drag_handle.hide()
        else:
            self.drag_handle.hide()

    def _position_drag_handle(self):
        """Positionner la poignée de glisser-déposer"""
        # Vérifier si tous les objets existent encore
        if not hasattr(self, 'table') or self.table is None:
            return

        if not hasattr(self, 'drag_handle') or self.drag_handle is None:
            return

        selected = self._safe_check_selection()
        if selected is None:
            return

        self._safe_position_drag_handle_at_selection(selected)

    # --- Méthodes d'action (stubs pour les fonctionnalités à implémenter) ---


    def _auto_save(self):
        """Sauvegarde automatique optimisée par lots"""
        # PHASE 3.3: Déléguer au DatabaseOperationsService
        if hasattr(self, 'database_operations_service') and self.database_operations_service:
            self.database_operations_service.auto_save()

    def _manual_save(self):
        """Sauvegarde manuelle"""
        # PHASE 3.3: Déléguer au DatabaseOperationsService
        if hasattr(self, 'database_operations_service') and self.database_operations_service:
            success = self.database_operations_service.manual_save()
            if success:
                self.statusbar.showMessage(Config.get_message('auto_save_done'), Config.STATUS_MESSAGE_TIMEOUT)
                self.user_interaction_service.add_to_history("Sauvegarde manuelle effectuée")


    
    def _save_drag_changes(self):
        """Sauvegarder les modifications du glisser-déposer"""
        return self._safe_save_drag_changes()

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur sauvegarde changements drag")
    def _safe_save_drag_changes(self):
        """Helper sécurisé pour sauvegarder les modifications du glisser-déposer"""
        if not (hasattr(self, 'drag_handle') and self.drag_handle.orig_selection):
            return

        selection = self.drag_handle.orig_selection

        # CORRECTION: Utiliser uniquement les lignes réellement modifiées (comme double-clic)
        # Au lieu de sauvegarder TOUTES les lignes dans la direction du drag
        modified_rows = sorted(list(self.drag_handle.modified_rows_set))

        if not modified_rows:
            return

        # Réutiliser la logique du double-clic pour une sauvegarde optimisée
        self._save_specific_rows(modified_rows, selection.leftColumn(), selection.rightColumn())
    
    @handle_database_operation_errors(return_value=None, log_prefix="Erreur sauvegarde lignes spécifiques")
    def _save_specific_rows(self, modified_rows, start_col, end_col):
        """Sauvegarder uniquement les lignes modifiées (logique réutilisée du double-clic)"""
        # Suspendre les invalidations de cache pendant la sauvegarde
        if hasattr(self, 'db_manager'):
            cache_service = getattr(self.db_manager, 'cache_invalidation', None)
            if cache_service:
                cache_service.suspend_invalidation("drag & drop - lignes modifiées")

        try:
            cells_to_clean = [
                (row, col)
                for row in modified_rows
                for col in range(start_col, end_col + 1)
            ]

            if cells_to_clean and hasattr(self, 'database_operations_service') and self.database_operations_service:
                self.event_driven_save_service._update_save_indicator_pending()

                updates_by_db_id = self.database_operations_service._convert_modified_cells_to_updates(cells_to_clean)
                success = self.database_operations_service.save_cells_batch(updates_by_db_id)

                if success:
                    self.event_driven_save_service._update_save_indicator_success()
                    # Nettoyer les cellules de modified_cells pour éviter les sauvegardes répétées
                    if hasattr(self, 'modified_cells'):
                        for cell_coords in cells_to_clean:
                            self.modified_cells.discard(cell_coords)

        finally:
            # Reprendre les invalidations avec une invalidation globale
            if hasattr(self, 'db_manager'):
                cache_service = getattr(self.db_manager, 'cache_invalidation', None)
                if cache_service:
                    cache_service.resume_invalidation(force_invalidate=True)

    

    @handle_navigation_errors(return_value=None, title="Erreur traitement lien historique")
    def _safe_handle_history_link(self, url_str: str):
        """Gérer les clics sur les liens dans l'historique - Version sécurisée"""
        from src.core.constants import UIConfig
        if url_str.startswith(UIConfig.LIEN_HISTORIQUE_LIBELLE):
            from urllib.parse import unquote
            ref = unquote(url_str[len(UIConfig.LIEN_HISTORIQUE_LIBELLE):])
            self.piece_management_service.completer_libelle(ref)
            return
        if url_str.startswith(UIConfig.LIEN_HISTORIQUE_AUTOCOMPLETES):
            self._open_autocompletion_review_dialog()
            return
        if url_str.startswith(('https://', 'http://')):
            # Fiche créée ou mise à jour sur PrestaShop : back-office et boutique
            from ..utils.qt_imports import QUrl
            from PyQt5.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(url_str, QUrl.TolerantMode))
            return
        self.user_interaction_service.show_error(f"Lien non reconnu: {url_str}")

    def _handle_history_link(self, url):
        """Gérer les clics sur les liens dans l'historique"""
        from ..utils.qt_imports import QUrl
        # FullyEncoded : la référence reste encodée telle qu'écrite dans le lien
        # (« / », « # », espaces…) et n'est décodée qu'une fois, par le gestionnaire.
        url_str = url.toString(QUrl.FullyEncoded) if isinstance(url, QUrl) else str(url)
        self._safe_handle_history_link(url_str)

    def _show_history_context_menu(self, pos):
        """Clic droit du panneau Historique : « Rechercher » le texte sélectionné (ou, à
        défaut, le mot sous le curseur) dans Recherche par pièce, puis le menu standard
        de QTextBrowser (copier, tout sélectionner)."""
        from ..utils.qt_imports import QTextCursor

        cursor = self.history_list.textCursor()
        term = cursor.selectedText().strip()
        if not term:
            cursor = self.history_list.cursorForPosition(pos)
            cursor.select(QTextCursor.WordUnderCursor)
            term = cursor.selectedText().strip()

        menu = self.history_list.createStandardContextMenu(pos)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        if term:
            standard = menu.actions()
            rechercher = QAction(f"Rechercher « {abreger(term)} »".replace('&', '&&'), menu)
            rechercher.triggered.connect(
                lambda checked=False, t=term: self._search_piece_from_history(t))
            menu.insertAction(standard[0] if standard else None, rechercher)
            if standard:
                menu.insertSeparator(standard[0])
        # Référence gardée : ce menu appartient à Python, qui le détruirait en sortant d'ici
        self._menu_historique = menu
        menu.popup(position_globale(self.history_list, pos))

    def _search_piece_from_history(self, term: str):
        """Reporter un terme de l'historique dans le champ Recherche par pièce et
        déclencher la recherche — chemin normal (textChanged → search_with_debounce),
        pas de blockSignals : le comportement (croix native, boutons liés) reste
        identique à une saisie manuelle."""
        if not hasattr(self, 'search_input') or not self.search_input:
            return
        self.search_input.setText(term)
        self.search_input.setFocus()

    def _add_piece(self):
        """Ajouter une pièce - Phase 2.14: Délégation vers PieceManagementService.

        Ajout réussi : la carte se referme et la pièce est surlignée en vert 2 s.
        Échec : la carte reste ouverte, saisie conservée.
        """
        ref_piece = self.piece_input.text().strip()
        if self.piece_management_service.add_piece():
            self.piece_add_card.close_card()
            self.pieces_list.highlight_piece(ref_piece, StyleManager.PIECE_ADDED_HIGHLIGHT)

    def _edit_piece(self, item: QListWidgetItem):
        """Éditer une pièce - Phase 2.14: Délégation vers PieceManagementService"""
        self.piece_management_service.edit_piece(item)

    def _delete_piece(self, item: QListWidgetItem):
        """Supprimer une pièce - Phase 2.14: Délégation vers PieceManagementService"""
        self.piece_management_service.delete_piece(item)
    
    
    def _delete_piece_from_selected(self, item: QListWidgetItem):
        """Supprimer une pièce des appareils sélectionnés - Phase 2.14: Délégation vers PieceManagementService"""
        self.piece_management_service.delete_piece_from_selected(item)

    def _undo(self):
        """Annuler la dernière action"""
        action = self.undo_manager.undo()
        if action:
            self._apply_undo_action(action)
            self._update_toolbar_states()

    def _redo(self):
        """Rétablir l'action annulée"""
        action = self.undo_manager.redo()
        if action:
            self._apply_redo_action(action)
            self._update_toolbar_states()

    @handle_navigation_errors(return_value=False, title="Erreur mise à jour DB lors du undo")
    def _safe_update_db_for_undo(self, db_id: str, col: int, old_value: str) -> bool:
        """Mettre à jour la DB lors d'un undo - Version sécurisée"""
        field_name = self._get_db_field_name(col)
        if field_name:
            self.db_manager.update_cell(int(db_id), field_name, old_value)
        return True

    @handle_navigation_errors(return_value=False, title="Erreur mise à jour DB lors du redo")
    def _safe_update_db_for_redo(self, db_id: str, col: int, new_value: str) -> bool:
        """Mettre à jour la DB lors d'un redo - Version sécurisée"""
        field_name = self._get_db_field_name(col)
        if field_name:
            self.db_manager.update_cell(int(db_id), field_name, new_value)
        return True

    def _apply_undo_action(self, action: Dict[str, Any]):
        """Appliquer une action d'annulation"""
        # Valeur donnée à toute une sélection (cell_edits) : défaite d'un seul Cmd+Z
        self._appliquer_annulation(list(reversed(self._cellules_action(action))),
                                   'old_value', self._safe_update_db_for_undo)

    def _apply_redo_action(self, action: Dict[str, Any]):
        """Appliquer une action de rétablissement"""
        self._appliquer_annulation(self._cellules_action(action),
                                   'new_value', self._safe_update_db_for_redo, retablir=True)

    @staticmethod
    def _cellules_action(action: Dict[str, Any]) -> list:
        """Les modifications de cellule d'une action, simple ou groupée, dans l'ordre de saisie"""
        if action['type'] == 'cell_edits':
            return list(action['actions'])
        return [action] if action['type'] == 'cell_edit' else []

    def _appliquer_annulation(self, cellules: list, cle_valeur: str, db_updater,
                              retablir: bool = False) -> None:
        """Tronc commun undo/redo : base, tableau, compteurs, puis un seul message si
        tout ne se voit pas dans le tableau (qui garde page, recherche et filtre)."""
        if not cellules:
            return
        ids = [c['db_id'] for c in cellules if c.get('db_id')]
        # None : lecture échouée, on ne conclut pas à une suppression
        existants = self.db_manager.lire_appareils_par_id(ids) if ids else {}
        resultats = []
        for cellule in cellules:
            db_id, col = cellule.get('db_id'), cellule['col']
            if db_id and existants is not None and db_id not in existants:
                sort = SUPPRIME
            else:
                sort = self._apply_undo_redo_cell(cellule['row'], col, cellule[cle_valeur],
                                                  db_id, db_updater)
            resultats.append(ResultatCellule(db_id, self._get_column_display_name(col), sort))

        self._update_toolbar_states()
        self._update_incomplete_button_visibility()
        if hasattr(self, 'duplicate_indicator_service'):
            self.duplicate_indicator_service.schedule_update()

        if any(r.sort != AFFICHE for r in resultats):
            # Colonnes citées dans l'ordre du tableau (l'annulation remonte la saisie)
            resultats = [r for _, r in sorted(zip((c['col'] for c in cellules), resultats),
                                              key=lambda paire: paire[0])]
            # Relu après l'écriture : une référence annulée est nommée telle que redevenue.
            # Même libellé que l'historique : « réf. modèle - réf. commerciale »
            lus = self.db_manager.lire_appareils_par_id(ids) or {}
            libelles = {i: " - ".join(r.strip() for r in (v[2] or '', v[3] or '') if r.strip())
                        for i, v in lus.items()}
            self.statusbar.showMessage(message_annulation(resultats, libelles, retablir),
                                       Config.SEARCH_STATUS_MESSAGE_TIMEOUT)

    def _apply_undo_redo_cell(self, row: int, col: int, value: str, db_id, db_updater) -> str:
        """Écrire une cellule en base puis, si l'appareil est affiché, dans le tableau.
        Renvoie le sort de la cellule (voir message_annulation).

        `row` date de la saisie : après un tri, une recherche ou un changement de
        page, un autre appareil occupe cette ligne. On retrouve donc l'appareil par
        son id. Écriture refusée : le tableau garde la valeur restée en base."""
        if db_id:
            if not db_updater(db_id, col, value):
                return REFUSE
            row = self.table_controller.find_row_by_db_id(db_id)
        if row is None:
            return HORS_TABLEAU
        self._set_cell_value_in_table(row, col, value)
        self.previous_values[(row, col)] = value
        return AFFICHE

    def _fill_empty_fields(self):
        """Compléter les champs vides - Version refactorisée Phase 2.5c"""
        return self._safe_fill_empty_fields()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur complétion champs vides")
    def _safe_fill_empty_fields(self):
        """Helper sécurisé pour compléter les champs vides"""
        if self.table.rowCount() == 0:
            self.user_interaction_service.show_info("Aucune donnée à compléter")
            return
        result = self._executer_autocompletion()

        # Afficher le résultat
        if result.errors:
            error_msg = "Erreurs lors de l'auto-complétion:\n" + "\n".join(result.errors[:5])
            if len(result.errors) > 5:
                error_msg += f"\n... et {len(result.errors) - 5} autres erreurs"
            self.user_interaction_service.show_error(error_msg)

        if result.completed_count > 0:
            self.user_interaction_service.show_info(
                f"Auto-complétion réussie !\n\n"
                f"{pluralize(result.completed_count, 'ligne complétée', 'lignes complétées')}\n"
                f"{pluralize(result.total_rows_processed, 'ligne traitée', 'lignes traitées')}")
            self.user_interaction_service.add_to_history(
                f"Autocomplétion: "
                f"{pluralize(result.completed_count, 'appareil complété', 'appareils complétés')} "
                f"sur {result.total_rows_processed} traité{'s' if result.total_rows_processed > 1 else ''}"
            )
            self._auto_save()
        else:
            self.user_interaction_service.show_info("Aucun champ à compléter automatiquement.\n\n"
                           "Tous les appareils ont déjà un Type et un Fabricant, "
                           "ou aucune référence similaire n'a été trouvée.")

    def _executer_autocompletion(self):
        """Cœur de l'autocomplétion (Type et Fabricant vides repris d'une même référence
        déjà renseignée) sur les lignes du tableau, sans message : écrit en base,
        recharge le tableau et le compteur, renvoie le FieldCompletionResult."""
        total_rows = self.table.rowCount()

        # Préparer les données pour le service
        table_data = []

        # Bloquer les signaux du modèle pendant la complétion
        if self.table_controller.model:
            self.table_controller.model.blockSignals(True)

        # Collecter les données de toutes les lignes
        for row in range(total_rows):
            header_item = self.table.verticalHeaderItem(row)
            if not header_item:
                continue

            db_id = self.table_fill_service.get_db_id_from_row(self.table, row)

            # Récupérer les données actuelles de la ligne
            appareil_data = {}
            for ui_col_idx in range(self.table.columnCount()):
                db_field = self._get_db_field_name(ui_col_idx)
                if db_field:  # Ignorer pieces_count
                    appareil_data[db_field] = self._get_cell_text(row, ui_col_idx)

            table_data.append({
                'id': db_id,
                'row': row,
                'data': appareil_data
            })

        result = self.data_management_service.auto_complete_empty_fields(table_data)

        # Débloquer les signaux du modèle
        if self.table_controller.model:
            self.table_controller.model.blockSignals(False)

        # Recharger les données pour refléter les changements (recherche en cours gardée)
        self.table_controller.load_data(self.table_controller.current_search_term)

        # Rafraîchir le compteur de lignes incomplètes : la complétion a écrit
        # Type/Marque directement en base (update_device_info), donc le décompte
        # « X incomplète(s) » doit être recalculé, sinon il reste figé sur l'ancienne
        # valeur et donne l'impression que rien ne s'est passé.
        self._update_incomplete_button_visibility()
        return result

    def _completer_tableau(self):
        """Bouton « Compléter » : d'abord l'autocomplétion (sûre, écrite d'office), puis
        les propositions par similarité sur les lignes encore incomplètes (surlignées,
        à valider). Un seul compte rendu dans l'historique, qui garde la différence
        entre ce qui est écrit et ce qui reste à valider."""
        return self._safe_completer_tableau()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur Compléter le tableau")
    def _safe_completer_tableau(self):
        if self.table.rowCount() == 0:
            self.user_interaction_service.add_to_history(
                "Compléter le tableau : aucune ligne affichée.")
            return
        result = self._executer_autocompletion()
        if result.errors:
            error_msg = "Erreurs lors de la complétion :\n" + "\n".join(result.errors[:5])
            if len(result.errors) > 5:
                error_msg += f"\n... et {len(result.errors) - 5} autres erreurs"
            self.user_interaction_service.show_error(error_msg)
        if result.completed_count > 0:
            self._auto_save()
        incomplete, found = self._chercher_suggestions_affichage()
        lignes = [f"==> {pluralize(result.completed_count, 'ligne complétée', 'lignes complétées')}"
                  " d'office (même référence déjà renseignée)"]
        if found:
            lignes.append(f"==> {pluralize(len(found), 'ligne', 'lignes')} avec des propositions à valider"
                          " (références proches) : cellules surlignées")
        reste = len(incomplete) - len(found)
        if reste > 0:
            lignes.append(f"==> {pluralize(reste, 'ligne incomplète', 'lignes incomplètes')} sans proposition")
        self.user_interaction_service.add_to_history(
            "Compléter le tableau :\n" + "\n".join(lignes))

    def _clean_data(self):
        """Nettoyer les données avec prévisualisation détaillée - Version refactorisée Phase 2.5c"""
        return self._safe_clean_data()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur nettoyage données")
    def _safe_clean_data(self):
        """Helper sécurisé pour nettoyer les données"""
        # Appelé à la fermeture de la fenêtre si elle a été utilisée (rien si annulée)
        @handle_ui_operation_errors(return_value=None, log_prefix="Erreur nettoyage données")
        def _apres_nettoyage(_fenetre, result):
            if result.get('user_choice') == 'applied':
                # Rafraîchir l'affichage après nettoyage
                self._force_refresh_display()

        # Ouvrir la fenêtre de nettoyage refactorisée qui gère tout
        # (modale non bloquante, jamais exec_)
        self.data_management_service.prepare_data_cleaning(sur_resultat=(lambda *a: _apres_nettoyage(self, *a)))
    
    def _on_search_position_toggled(self, checked: bool):
        """Basculer la position de la barre de recherche pièce (haut/bas) et mémoriser."""
        position = "top" if checked else "bottom"
        if hasattr(self, 'settings'):
            self.settings.setValue("ui/search_position", position)
        if hasattr(self, 'table_controller') and hasattr(self.table_controller, 'set_search_position'):
            self.table_controller.set_search_position(position)

    def _on_row_height_chosen(self, key: str):
        """Changer la hauteur des lignes du tableau (menu Affichage) et la mémoriser."""
        if hasattr(self, 'settings'):
            self.settings.setValue("ui/row_height", key)
        self._apply_row_height(key)

    def _apply_row_height(self, key: str):
        """Appliquer une hauteur de ligne par sa clé ; clé inconnue → hauteur par défaut."""
        _label, height = UIConfig.ROW_HEIGHTS.get(
            key, UIConfig.ROW_HEIGHTS[UIConfig.DEFAULT_ROW_HEIGHT])
        if hasattr(self, 'table_controller') and hasattr(self.table_controller, 'set_row_height'):
            self.table_controller.set_row_height(height)

    
    def _import_file(self):
        """Importer un fichier CSV ou PDF - Nouvelle version avec ImportManager"""
        # PHASE 3.2: Déléguer au ImportExportService
        if hasattr(self, 'import_export_service') and self.import_export_service:
            self.import_export_service.import_file()
    
    def _show_import_summary(self, results, ref_piece, method="CSV"):
        """Afficher la synthèse d'import avec le nouveau format unifié"""
        # Calculer le total traité
        total_processed = results.get('total_imported', 0) + results.get('duplicates_skipped', 0)
        
        # Nouveau format unifié
        summary = f"Import {method} — résumé :\n"
        summary += f"  Total {total_processed} lignes traitées\n"
        
        # Nouveaux appareils
        new_entries = results.get('new_entries', 0)
        if new_entries > 0:
            summary += f"  {new_entries} nouveaux appareils\n"
            
            # Détail des nouveaux appareils
            auto_completed = results.get('auto_completed', 0)
            manual_completion = results.get('manual_completion', 0)
            
            if auto_completed > 0:
                summary += f"   -> {auto_completed} completés automatiquement\n"
            if manual_completion > 0:
                summary += f"   -> {manual_completion} à compléter manuellement\n"
        
        # Appareils mis à jour
        matches_found = results.get('matches_found', 0)
        if matches_found > 0:
            summary += f"  {matches_found} appareils mis à jours\n"
        
        # Associations créées
        associations_created = results.get('associations_created', 0)
        if associations_created > 0:
            summary += f"  {associations_created} associations de pièce créées\n"
        
        # Doublons ignorés
        duplicates_skipped = results.get('duplicates_skipped', 0)
        if duplicates_skipped > 0:
            summary += f"  Associations déjà existantes : {duplicates_skipped}\n"
        
        # Lignes rejetées
        rejected_lines = results.get('rejected_lines', 0)
        if rejected_lines > 0:
            summary += f"  {rejected_lines} ligne rejetée\n"
        else:
            summary += "  0 ligne rejetée\n"
        
        # Lignes sans référence de pièce
        no_piece_ref = results.get('no_piece_ref', 0)
        if no_piece_ref > 0:
            summary += f"  {no_piece_ref} ligne sans référence de pièce\n"
        
        self.user_interaction_service.show_info(summary)
    
    @staticmethod
    def _lignes_alignements(results, retrait):
        """Blocs d'historique des marques et types réécrits, une valeur par ligne :

            ==> Marques alignées sur la base :
            - DELTA → Delta (7),
            - HEXATHERM → Hexatherm (1)
            ==> Types alignés sur la base :
            - CHAUFFAGE → Chauffage (25)

        Les lignes « - » sont rendues en retrait sous le « ==> » qui les précède.
        Chaîne vide si rien n'a été réécrit.
        """
        from ..services.casse_normalisation_service import CasseNormalisationService
        texte = ''
        for cle, titre in (('marques_alignees', 'Marques alignées'), ('types_alignes', 'Types alignés')):
            if results.get(cle):
                texte += f"{retrait}==> {titre} sur la base :\n"
                texte += ''.join(f"{retrait}- {ligne}\n"
                                 for ligne in CasseNormalisationService.lignes(results[cle]))
        return texte

    @staticmethod
    def _lien_autocompletes(results):
        """Argument `lien` de add_to_history (« Vérifier les N auto-complétés »),
        sous forme de kwargs : vide s'il n'y a rien à vérifier, l'appel reste alors
        celui d'avant la v3.89.0."""
        n = results.get('autocompletes_a_verifier') if isinstance(results, dict) else 0
        if not n:
            return {}
        from src.core.constants import UIConfig
        return {'lien': (UIConfig.LIEN_HISTORIQUE_AUTOCOMPLETES,
                         f"Vérifier les {pluralize(n, 'appareil')} "
                         f"auto-complété{'s' if n > 1 else ''}")}

    # Au-delà, le bloc d'historique résume au lieu de lister
    MAX_LIGNES_COMPLETIONS = 20

    @classmethod
    def _lignes_fiches_a_refaire(cls, results, retrait):
        """Fiches du site aux données bancales (appareils non créés), à refaire depuis
        les PDF, et fiches refaites par cet import (CDC fiches du site § 10.14)."""
        texte = ''
        a_refaire = results.get('fiches_a_refaire') or []
        for ref, raison in a_refaire[:cls.MAX_LIGNES_COMPLETIONS]:
            texte += f"{retrait}[!] Fiche {ref} à refaire depuis les PDF : {raison}\n"
        if len(a_refaire) > cls.MAX_LIGNES_COMPLETIONS:
            texte += f"{retrait}==> … ({len(a_refaire) - cls.MAX_LIGNES_COMPLETIONS} de plus)\n"
        if a_refaire:
            texte += (f"{retrait}==> Cherchez les PDF de ces pièces et importez-les : "
                      f"la fiche sortira de la liste\n")
        refaites = results.get('fiches_refaites') or []
        if refaites:
            n = len(refaites)
            texte += (f"{retrait}==> {forme(n, 'Fiche du site refaite', 'Fiches du site refaites')} : "
                      f"{', '.join(refaites)}, {forme(n, 'retirée')} de la liste à refaire\n")
        return texte

    @staticmethod
    def _lignes_typage_regles(results, retrait):
        """Bloc d'historique du typage par les règles de nomenclature (lot 5) :

            ==> Typés par une règle (à vérifier) : 3
            ==> Types du fichier contredits par une règle : 2 (voir « Types proposés »)
            [!] Types hors liste (gardés) : Cocotte (12)

        La ligne « [!] » vient en dernier : les lignes qui la suivent seraient
        surlignées avec elle. Chaîne vide si rien à dire.
        """
        texte = ''
        if results.get('types_par_regle'):
            texte += f"{retrait}==> Typés par une règle (à vérifier) : {results['types_par_regle']}\n"
        if results.get('types_contredits'):
            texte += (f"{retrait}==> Types du fichier contredits par une règle : "
                      f"{results['types_contredits']} (voir « Types proposés »)\n")
        if results.get('types_hors_liste'):
            from ..services.typage_import_service import TypageImportService
            texte += (f"{retrait}[!] Types hors liste (gardés) : "
                      f"{TypageImportService.lignes_hors_liste(results['types_hors_liste'])}\n")
        return texte

    @staticmethod
    def _ligne_pieces_associees(results) -> str:
        """Pièces d'un import qui en associe plusieurs aux mêmes appareils."""
        pieces = results.get('pieces_associees') or []
        return f"     ==> Pièces : {', '.join(pieces)}\n" if len(pieces) > 1 else ""

    @staticmethod
    def _lignes_liaisons(results, retrait) -> str:
        """Bloc d'historique des liaisons déclarées à l'import, à la suite du résumé :

            Liaisons entre pièces :
            ==> Successions enregistrées : 2
            ==> Équivalences enregistrées : 1
            ==> Pièces marquées obsolètes : 3

        « Enregistrées » et non « créées » : une liaison déjà en base est confirmée et
        comptée aussi. Les obsolètes sont les pièces réellement marquées : cases cochées,
        plus les anciennes d'une lignée avec le panneau de relations. Vide si rien.
        """
        lignes = [f"\n{retrait}==> {libelle} : {results[cle]}" for cle, libelle in (
            ('succession_created', 'Successions enregistrées'),
            ('equivalences_created', 'Équivalences enregistrées'),
            ('obsolete_marked', 'Pièces marquées obsolètes')) if results.get(cle)]
        return "\nLiaisons entre pièces :" + ''.join(lignes) if lignes else ''

    @classmethod
    def _lignes_completions(cls, results, retrait):
        """Bloc d'historique des appareils existants complétés par l'import :

            ==> Appareils existants complétés : 2
            - X1 / CR1 : type Four, fabricant Bosch
            - X3 : type Lave-linge

        Seuls des champs vides en base ont été écrits. Chaîne vide si aucun.
        """
        completes = results.get('appareils_completes') or []
        if not completes:
            return ''
        texte = f"{retrait}==> Appareils existants complétés : {len(completes)}\n"
        for appareil in completes[:cls.MAX_LIGNES_COMPLETIONS]:
            refs = ' / '.join(r for r in (appareil.get('ref_modele'),
                                          appareil.get('commercial_ref')) if r)
            champs = [f"{libelle} {appareil[cle]}"
                      for cle, libelle in (('type', 'type'), ('manufacturer', 'fabricant'))
                      if appareil.get(cle)]
            texte += f"{retrait}- {refs or '#' + str(appareil.get('id'))} : {', '.join(champs)}\n"
        reste = len(completes) - cls.MAX_LIGNES_COMPLETIONS
        if reste > 0:
            texte += f"{retrait}- … ({reste} de plus)\n"
        return texte

    def _generate_console_summary(self, results, ref_piece, source, pdf_files_info=None):
        """Générer la synthèse dans le format console standardisé"""
        summary = f"Import {source}"
        if ref_piece:
            summary += f" (pièce: {ref_piece})"
        summary += ":\n"
        
        # Si c'est un import PDF et qu'on a des informations sur les fichiers, les ajouter
        if pdf_files_info:
            for file_info in pdf_files_info:
                summary += f"Fichier PDF {file_info['filename']} : {file_info['lines_extracted']} lignes extraites\n"
        
        # Ligne principale - total des lignes du fichier original
        # Le vrai total = lignes traitées + doublons ignorés dans le fichier
        total_processed = results.get('total_imported', 0)
        duplicates_ignored = results.get('duplicates_in_file', 0)
        # Utiliser le nombre de lignes originales si disponible, sinon calculer
        original_line_count = results.get('original_line_count', total_processed + duplicates_ignored)
        summary += f"Lignes traitées : {original_line_count}\n"

        if results.get('marques_alignees') or results.get('types_alignes'):
            summary += self._lignes_alignements(results, retrait="")
        summary += MainWindow._lignes_completions(results, retrait="")
        if results.get('autocompletes_a_verifier'):
            summary += f"==> Auto-complétés à vérifier : {results['autocompletes_a_verifier']}\n"
        summary += MainWindow._lignes_typage_regles(results, retrait="")
        alerte = results.get('alerte_mapping')
        if alerte:
            summary += f"[!] {alerte}\n"

        # Section Appareils avec sous-détails
        summary += "Appareils :\n"
        
        # Créés
        new_entries = results.get('new_entries', 0)
        summary += f"==> Créés : {new_entries}\n"
        
        # Complétion automatique (nouveaux appareils dont type et fabricant ont été auto-complétés)
        auto_completed = results.get('auto_completed', 0)
        # Pour les appareils existants mis à jour
        matches_found = results.get('matches_found', 0)
        total_auto_completed = auto_completed + matches_found
        summary += f"==> Complétion automatique : {total_auto_completed}\n"
        
        # À compléter (nouveaux appareils qui manquent encore de type/fabricant)
        manual_completion = results.get('manual_completion', 0)
        summary += f"==> À compléter : {manual_completion}\n"
        
        # Doublons traités dans le fichier
        if duplicates_ignored > 0:
            summary += f"==> Doublons traités : {duplicates_ignored}\n"
        
        # Section Associations de pièce
        summary += "Associations de pièce :\n"
        summary += MainWindow._ligne_pieces_associees(results)
        
        # Nouvelles associations
        associations_created = results.get('associations_created', 0)
        associations_existing = results.get('associations_existing', 0)
        summary += f"==> Nouvelles : {associations_created}\n"
        summary += f"==> Déjà associées : {associations_existing}"
        
        return summary

    def _log_import_to_history(self, results, ref_piece, source, pdf_files_info=None):
        """Enregistrer l'import dans l'historique avec format console"""
        
        # Générer la synthèse dans le format console
        console_summary = self._generate_console_summary(results, ref_piece, source, pdf_files_info)
        
        # Déterminer le type d'opération
        operation_type = "import_csv" if source != "Collage" else "import_paste"
        
        # Enregistrer dans les logs
        if hasattr(self, 'logger'):
            self.logger.log_data_operation(
                operation_type,
                {
                    'source': source,
                    'ref_piece': ref_piece,
                    'results': results,
                    'summary': console_summary
                }
            )
        
        # Ajouter à l'historique des actions
        self.undo_manager.add_action({
            'type': operation_type,
            'description': f"Import {source}: {console_summary.split(':')[0]}",
            'before_data': None,
            'after_data': results,
            'source': source
        })
        
        # Ajouter à l'historique visible avec le format console
        self.user_interaction_service.add_to_history(
            console_summary, **MainWindow._lien_autocompletes(results))
    
    def _on_import_complete(self, results):
        """
        Callback appelé quand l'import est terminé (mode non-bloquant)

        PHASE 2.2: Cette méthode est appelée par ImportManager après validation
        du dialogue et exécution de l'import.
        """
        if results:
            self._show_import_results_new(results)
            # Compteur du bouton « Auto-complétés à vérifier » : sans attendre le
            # rafraîchissement différé des boutons de la barre d'état
            self._rafraichir_bouton_autocompletes()

            # Réinitialiser tous les champs de recherche après import
            if hasattr(self, 'search_input') and self.search_input:
                self.search_input.blockSignals(True)
                self.search_input.clear()
                self.search_input.blockSignals(False)
            if hasattr(self, 'advanced_search_service'):
                self.advanced_search_service.clear_search()
            self.table_controller.clear_column_filters()
            # Recherche exacte par défaut (pas de résultats parasites par ref contenant
            # le terme) : la case reste réinitialisée après import, mais l'affichage
            # post-import n'est plus une recherche automatique (cf. ci-dessous).
            if hasattr(self.table_controller, 'extend_search_btn'):
                self.table_controller.extend_search_btn.blockSignals(True)
                self.table_controller.extend_search_btn.setChecked(False)
                self.table_controller.extend_search_btn.blockSignals(False)
                self.table_controller._extend_search_active = False

            self.table_controller.load_data()  # Rafraîchir l'affichage sans filtres
            # Types proposés : l'import a pu en ajouter (fichier contredit par une
            # règle, lot 5) — compteur, flèches et teinte, après le rechargement
            if results.get('types_contredits'):
                revue = getattr(self, 'revue_nomenclature', None)
                if revue is not None:
                    revue.rafraichir()

            # Installer les suggestions Type/Marque par similarité calculées pendant
            # l'import (indicateur + bannière conditionnelle). Stockées par db_id :
            # s'affichent dès que les lignes concernées deviennent visibles.
            if hasattr(self.table_controller, 'set_similarity_suggestions'):
                self.table_controller.set_similarity_suggestions(
                    self._filtrer_suggestions_refusees(results.get('similarity_suggestions') or {}))

    def _show_import_results_new(self, results):
        """Traiter les résultats d'import du nouveau système ImportManager - SEULEMENT dans l'historique"""
        return self._safe_show_import_results_new(results)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur affichage résultats import")
    def _safe_show_import_results_new(self, results):
        """Helper sécurisé pour afficher les résultats d'import"""
        # Vérifier les erreurs - les afficher si critique
        # Liste bornée : sur un lot de plusieurs centaines de fichiers, tout afficher
        # produirait une boîte de dialogue illisible. Le détail complet reste en logs.
        if results.get('errors'):
            erreurs = results['errors']
            apercu = erreurs[:15]
            error_msg = "Erreurs lors de l'import:\n" + "\n".join(apercu)
            if len(erreurs) > len(apercu):
                error_msg += (f"\n\n… et {accorder(len(erreurs) - len(apercu), 'autre')}. "
                              f"Détail complet dans data/logs/errors.log")
            QMessageBox.warning(self, "Erreurs d'import", error_msg)

        # Créer un résumé détaillé EXACTEMENT comme l'ancien format
        # Note: _add_to_history ajoute automatiquement le timestamp, pas besoin de le faire ici

        # Déterminer le type d'import et ajouter le nom de fichier
        if results.get('total_files', 0) > 1:
            import_type = f"Import Multi-fichiers ({results['total_files']} fichiers)"
        else:
            # Pour l'import simple, récupérer le nom du fichier
            file_details = results.get('file_details', [])
            if file_details:
                first_file = file_details[0]
                filename = first_file.get('filename', 'fichier')
                import_type = f"Import {filename}"
            else:
                import_type = "Import"

        # Commencer le résumé
        summary = f"{import_type}:\n"

        # Si c'est multi-fichiers, lister les fichiers avec leurs détails
        if results.get('total_files', 0) > 1:
            file_details = results.get('file_details', [])
            for detail in file_details:
                summary += f"Fichier {detail['type']} {detail['filename']} : {detail['lines_processed']} lignes extraites\n"
        else:
            # Pour l'import simple, afficher aussi le détail du fichier
            file_details = results.get('file_details', [])
            if file_details:
                detail = file_details[0]
                summary += f"Fichier {detail['type']} : {detail['lines_processed']} lignes extraites\n"

        # Calculer le total des lignes extraites de tous les fichiers
        file_details = results.get('file_details', [])
        total_lines_extracted = sum(detail['lines_processed'] for detail in file_details)

        # Si pas de détails de fichiers (import simple), utiliser total_imported + duplicates
        if not file_details:
            total_lines_extracted = results.get('total_imported', 0) + results.get('duplicates_in_file', 0)

        summary += f"     ==> Lignes traitées : {total_lines_extracted}\n"

        # Signal de mapping suspect : remonté ici et non plus seulement en log.
        # 25 des 495 imports de l'historique le déclenchaient sans que rien ne
        # l'affiche — un import silencieusement faux passait inaperçu.
        # Casse des marques réécrite (« DELTA » → « Delta ») : jamais silencieuse.
        # Placée avant l'alerte de mapping : sous un « [!] », ses lignes seraient
        # surlignées en jaune comme faisant partie de l'alerte.
        if results.get('marques_alignees') or results.get('types_alignes'):
            summary += self._lignes_alignements(results, retrait="     ")
        # Appareils existants complétés : avant l'alerte, pour la même raison.
        # Appel qualifié par la classe : les tests passent une fenêtre factice.
        summary += MainWindow._lignes_completions(results, retrait="     ")
        if results.get('autocompletes_a_verifier'):
            summary += f"     ==> Auto-complétés à vérifier : {results['autocompletes_a_verifier']}\n"
        summary += MainWindow._lignes_typage_regles(results, retrait="     ")
        alerte = results.get('alerte_mapping')
        if alerte:
            summary += f"     [!] {alerte}\n"
        # Pages vides d'un PDF (contenu perdu à l'impression) : la fourchette de
        # références permet de retrouver à la main les appareils manquants.
        # Préfixe « ==> » : seul retrait que conserve le rendu HTML de l'historique.
        alertes_pages_vides = results.get('alerte_pages_vides', [])
        for titre, *fourchettes in alertes_pages_vides:
            summary += f"     [!] {titre}\n"
            for fourchette in fourchettes:
                summary += f"     ==> {fourchette}\n"
        if alertes_pages_vides:
            # Cas réel 805101 : la version triée à l'envers coupe ailleurs, et les
            # deux fichiers réunis redonnent les 370 appareils (357 et 354 seuls)
            summary += ("     ==> Conseil : régénérez le PDF avec le tri inversé et "
                        "importez-le en complément — ses coupures tombent ailleurs\n")
        summary += MainWindow._lignes_fiches_a_refaire(results, retrait="     ")
        summary += "\n"

        # Section Appareils (format exact)
        summary += "Appareils :\n"
        summary += f"     ==> Créés : {results.get('new_entries', 0)}\n"
        summary += f"     ==> Déjà en base : {results.get('matches_found', 0)}\n"
        summary += f"     ==> À compléter : {results.get('manual_completion', 0)}\n"
        summary += f"     ==> Doublons traités : {results.get('duplicates_in_file', 0)}\n"

        # Section Associations de pièce (format exact)
        summary += "Associations de pièce :\n"
        summary += MainWindow._ligne_pieces_associees(results)
        summary += f"     ==> Nouvelles : {results.get('associations_created', 0)}\n"
        summary += f"     ==> Déjà associées : {results.get('associations_existing', 0)}"
        summary += MainWindow._lignes_liaisons(results, retrait="     ")

        # Ajouter SEULEMENT à l'historique (timestamp ajouté automatiquement)
        duration_ms = results.get('processing_time_ms')
        self.user_interaction_service.add_to_history(
            summary, duration_ms=duration_ms, **MainWindow._lien_autocompletes(results))

    
    def _open_pieces_manager(self):
        """Ouvrir la fenêtre de gestion des pièces - Phase 2.14: Délégation vers PieceManagementService"""
        self.piece_management_service.open_pieces_manager()

    def _nouvelle_piece_sans_appareil(self):
        """Données › Nouvelle pièce… (Cmd+Maj+N) : la fenêtre « Nouvelle pièce » du
        gestionnaire, puis les messages de la carte « Pièce seule »."""
        from .pieces_manager import ouvrir_nouvelle_piece
        return ouvrir_nouvelle_piece(self, self.db_manager,
                                     self.piece_management_service.annoncer_piece_seule)

    def _exporter_csv_raccourci(self):
        """Fichier › Exporter en CSV… (Cmd+E) : comme le bouton « Exporter CSV » ;
        grisé, il dit pourquoi dans la barre d'état."""
        bouton = getattr(self, 'export_csv_btn', None)
        if bouton is not None and not bouton.isEnabled():
            from .ui_component_service import InfobulleSiInactif
            self.statusbar.showMessage("Exporter CSV : " + InfobulleSiInactif.RAISON,
                                       Config.STATUS_MESSAGE_TIMEOUT)
            return
        self._export_data(ExportFormat.CSV)

    def _aller_aux_filtres(self):
        """Affichage › Aller aux filtres de colonne (Cmd+Alt+F) : les filtres
        s'affichent s'ils sont masqués (choix retenu, comme l'entonnoir), curseur
        dans celui de la colonne sélectionnée, sinon dans le premier."""
        controleur = getattr(self, 'table_controller', None)
        if controleur is None:
            return
        bouton = getattr(controleur, 'filters_toggle_btn', None)
        if bouton is not None and not bouton.isChecked():
            bouton.setChecked(True)     # toggled → _toggle_column_filters (mémorisé)
        filtres = getattr(controleur, 'filter_widgets', {}) or {}
        colonne = self.table.currentIndex().column() if self.table.currentIndex().isValid() else -1
        champ = filtres.get(colonne)
        if champ is None:
            champ = next((filtres[c] for c in sorted(filtres) if filtres[c] is not None), None)
        if champ is None:
            return
        champ.setFocus(Qt.ShortcutFocusReason)
        saisie = champ.lineEdit() if hasattr(champ, 'lineEdit') and champ.lineEdit() else champ
        if hasattr(saisie, 'selectAll'):
            saisie.selectAll()

    def _update_incomplete_button_visibility(self):
        """Mettre à jour la visibilité du bouton incomplètes selon les données"""
        if getattr(self, '_shutdown_done', False):
            return None          # appel différé (100 ms) arrivé après la fermeture de la base
        return self._safe_update_incomplete_button_visibility()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur mise à jour bouton incomplètes")
    def _safe_update_incomplete_button_visibility(self):
        """Helper sécurisé pour mise à jour visibilité bouton incomplètes"""
        # Utiliser le service optimisé au lieu de l'ancienne méthode
        if hasattr(self, 'incomplete_button_service'):
            # Programmer une mise à jour différée pour éviter les appels répétés
            self.incomplete_button_service.schedule_update()
        self._rafraichir_bouton_autocompletes()

    def _toggle_incomplete_filter(self, checked: bool):
        """Basculer le filtre pour afficher seulement les lignes incomplètes"""
        # PHASE 3.1: Déléguer au service de tri/filtrage
        if hasattr(self, 'sorting_filtering_service') and self.sorting_filtering_service:
            # Synchroniser l'état du filtre avec IncompleteButtonService
            if hasattr(self, 'incomplete_button_service'):
                self.incomplete_button_service.set_filter_active(checked)
                app_logger.info(f"🔄 Synchronisation incomplete_button_service: filtre {'activé' if checked else 'désactivé'}")

            self.sorting_filtering_service.toggle_incomplete_filter()
            self._synchroniser_boutons_filtre()

    # ── Filtres de la barre d'état (un seul actif à la fois) ─────────────────
    def _boutons_filtre_traitement(self) -> dict:
        """{genre: BoutonFiltreFenetre} des filtres autres que « Lignes à traiter »."""
        from ..data.filtre_traitement import SUGGESTIONS, AUTOCOMPLETES, TYPES_PROPOSES
        revue = getattr(self, 'revue_nomenclature', None)
        boutons = {SUGGESTIONS: getattr(self, 'suggestions_btn', None),
                   AUTOCOMPLETES: getattr(self, 'autocompletes_btn', None),
                   TYPES_PROPOSES: getattr(revue, 'bouton', None)}
        return {g: b for g, b in boutons.items() if hasattr(b, 'set_actif')}

    def _basculer_filtre_traitement(self, genre: str):
        """Clic sur le nom d'un bouton « filtre | fenêtre » : n'afficher que ces
        appareils (le filtre actif, « Lignes à traiter » compris, est remplacé),
        ou tout réafficher si ce filtre était déjà actif."""
        service = getattr(self, 'sorting_filtering_service', None)
        if not service:
            return
        service.basculer_filtre(genre)
        self._synchroniser_boutons_filtre()
        from ..data.filtre_traitement import LIBELLES
        from ..utils.pluriel import accorder
        if hasattr(self, 'statusbar'):
            if service.filtre_actif == genre:
                total = getattr(getattr(self, 'table_controller', None), 'total_rows', 0)
                self.statusbar.showMessage(
                    f"Filtre « {LIBELLES[genre]} » : {accorder(total, 'appareil affiché')}",
                    Config.STATUS_MESSAGE_TIMEOUT)
            else:
                self.statusbar.showMessage(f"Filtre « {LIBELLES[genre]} » retiré",
                                           Config.STATUS_MESSAGE_TIMEOUT)

    def _synchroniser_boutons_filtre(self):
        """Chaque bouton de filtre enfoncé si, et seulement si, c'est le filtre actif."""
        from ..data.filtre_traitement import INCOMPLETES
        service = getattr(self, 'sorting_filtering_service', None)
        actif = getattr(service, 'filtre_actif', None) if service else None
        incompletes = actif == INCOMPLETES
        if hasattr(self, 'incomplete_button_service'):
            self.incomplete_button_service.set_filter_active(incompletes)
        bouton = getattr(self, 'incomplete_filter_btn', None)
        if bouton is not None:
            bouton.setChecked(incompletes)
        for genre, bouton in self._boutons_filtre_traitement().items():
            bouton.set_actif(actif == genre)

    def _desactiver_filtre_si_vide(self, genre: str, n: int):
        """Plus aucun appareil de ce genre (dernier validé) : son filtre, s'il
        était actif, se retire de lui-même et le tableau est réaffiché en entier,
        comme pour « Lignes à traiter »."""
        service = getattr(self, 'sorting_filtering_service', None)
        if n > 0 or not service or getattr(service, 'filtre_actif', None) != genre:
            return
        from ..data.filtre_traitement import LIBELLES
        app_logger.info(f"Filtre {genre} : plus aucun appareil, désactivation auto")
        service.desactiver_filtre(genre)
        self._synchroniser_boutons_filtre()
        if hasattr(self, 'statusbar'):
            self.statusbar.showMessage(
                f"Plus aucun appareil dans « {LIBELLES[genre]} » : filtre retiré",
                Config.STATUS_MESSAGE_TIMEOUT)

    def _on_incomplete_filter_auto_disabled(self):
        """Gérer la désactivation automatique du filtre lignes incomplètes"""
        return self._safe_on_incomplete_filter_auto_disabled()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur rechargement après désactivation filtre")
    def _safe_on_incomplete_filter_auto_disabled(self):
        """Helper sécurisé pour désactivation automatique du filtre"""
        app_logger.info("🔄 SIGNAL REÇU: Rechargement des données après désactivation auto du filtre")

        # Désactiver le filtre dans tous les systèmes
        self.show_incomplete_only = False

        # Désactiver le bouton dans l'interface
        if (hasattr(self, 'table_controller') and
            hasattr(self.table_controller, 'incomplete_filter_btn')):
            self.table_controller.incomplete_filter_btn.setChecked(False)
            app_logger.info("✅ Bouton désactivé dans l'interface")
        else:
            app_logger.warning("⚠️ Bouton incomplete_filter_btn non trouvé")

        # Désactiver dans le service de tri/filtrage si disponible
        if (hasattr(self, 'sorting_filtering_service') and
            self.sorting_filtering_service):
            self.sorting_filtering_service.incomplete_filter_active = False
            app_logger.info("✅ Filtre désactivé dans sorting_filtering_service")

        # Informer l'utilisateur de la désactivation automatique
        if hasattr(self, 'statusbar'):
            self.statusbar.showMessage(
                "Tous les appareils sont complets — filtre désactivé",
                Config.STATUS_MESSAGE_TIMEOUT
            )

        # Forcer un rechargement complet en supprimant tous les filtres
        app_logger.info("🔄 Rechargement complet avec clear_filters=True")
        self._force_refresh_display(reset_page=False, clear_filters=True)
        app_logger.info("✅ Rechargement terminé via _force_refresh_display")

    def _force_refresh_display(self, reset_page=False, clear_filters=False):
        """Forcer le rafraîchissement complet de l'affichage du tableau"""
        return self._safe_force_refresh_display(reset_page, clear_filters)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur rafraîchissement forcé")
    def _safe_force_refresh_display(self, reset_page=False, clear_filters=False):
        """Helper sécurisé pour rafraîchissement complet de l'affichage"""
        # Sauvegarder l'état de recherche actuel - prioriser table_controller.pending_search_term
        temp_search = None
        if hasattr(self, 'table_controller') and hasattr(self.table_controller, 'pending_search_term'):
            temp_search = self.table_controller.pending_search_term
        elif hasattr(self, 'pending_search_term'):
            temp_search = self.pending_search_term

        # Si pas de recherche dans pending_search_term, essayer de récupérer depuis search_input
        if not temp_search and hasattr(self, 'search_input') and self.search_input.text().strip():
            temp_search = self.search_input.text().strip()

        # Retourner à la première page si demandé (après modifications globales)
        if reset_page:
            if hasattr(self.table_controller, 'current_page'):
                self.table_controller.current_page = 0

        # Nettoyer les filtres de colonnes si demandé
        if clear_filters and hasattr(self, 'sorting_filtering_service'):
            self.sorting_filtering_service.clear_column_filters()

        # Débloquer les signaux du modèle si nécessaire pour éviter les blocages
        if self.table_controller.model and self.table_controller.model.signalsBlocked():
            self.table_controller.model.blockSignals(False)

        # Recharger avec les critères appropriés
        self.table_controller.load_data(temp_search)

        # Forcer la mise à jour de l'interface
        self.table.viewport().update()
        self.table.update()

        # Mettre à jour le compteur
        self.user_interaction_service.update_counter()

        # Mettre à jour la visibilité du bouton incomplètes après rafraîchissement
        self._update_incomplete_button_visibility()

        # Repositionner la poignée de drag
        self._position_drag_handle()

        current_page = getattr(self.table_controller, 'current_page', 0) if hasattr(self, 'table_controller') else 0
        app_logger.debug(f"Rafraîchissement forcé terminé - Page: {current_page} - Critères: '{temp_search}' - Lignes affichées: {self.table.rowCount()}")

    @handle_log_viewer_errors(return_value=None, title="Erreur ouverture visualiseur logs")
    def _safe_open_log_viewer(self):
        """Ouvrir le visualiseur de logs (version protégée)"""
        if not hasattr(self, 'log_viewer') or not self.log_viewer:
            self.log_viewer = LogViewer(self)

        self.log_viewer.show()
        self.log_viewer.raise_()
        self.log_viewer.activateWindow()

    def _open_log_viewer(self):
        """Ouvrir le visualiseur de logs"""
        self._safe_open_log_viewer()

    
    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur affichage guide local")
    def _safe_show_local_guide(self):
        """Afficher un guide d'utilisation local (version protégée)"""
        from ..utils.qt_imports import QDialog, QVBoxLayout, QHBoxLayout, QTextEdit, QPushButton

        dialog = QDialog(self)
        dialog.setWindowTitle("Guide d'utilisation - 1001pieces.com")
        dialog.resize(820, 640)

        layout = QVBoxLayout()

        # Contenu du guide
        guide_text = QTextEdit()
        guide_text.setReadOnly(True)
        guide_path = Path(__file__).parent.parent.parent / "docs" / "guide_utilisation.html"
        try:
            guide_content = guide_path.read_text(encoding='utf-8')
        except (FileNotFoundError, IOError) as e:
            app_logger.warning(f"Guide d'utilisation non trouvé ({guide_path}): {e}")
            guide_content = "<html><body><h1>Guide d'utilisation</h1><p>Guide non disponible.</p></body></html>"
        guide_text.setHtml(guide_content)
        layout.addWidget(guide_text)

        # Bouton de fermeture
        close_button = QPushButton("Fermer")
        close_button.clicked.connect(dialog.close)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_button)
        layout.addLayout(btn_row)

        dialog.setLayout(layout)
        ouvrir_modal(dialog)  # modal sans boucle imbriquée (jamais exec_)

    def _show_local_guide(self):
        """Afficher un guide d'utilisation local en cas d'erreur"""
        self._safe_show_local_guide()

    def _open_export_config(self, genre: str = None, profil: str = None):
        """Ouvrir le dialogue de configuration des exports CSV + HTML (éventuellement
        sur l'onglet d'un bouton à gabarits, gabarit sélectionné : aperçu d'export)"""
        from .export_config_dialog import ExportConfigDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = ExportConfigDialog(self.export_config_service, parent=self)
            dialog.finished.connect(lambda _: self.ui_component_service.refresh_profile_menus())
            if genre:
                dialog.ouvrir_sur(genre, profil)
            dialog.show()
            return dialog
        # Déjà ouverte : seulement l'onglet demandé, sans perdre la saisie en cours
        return ouvrir_unique(self, 'config_exports', _creer,
                             ramener=lambda d: d.ouvrir_sur(genre, profil) if genre else None)

    def _open_regles_nomenclature(self):
        """Menu Données → « Règles de nomenclature… » (lot 4, non bloquant)."""
        revue = getattr(self, 'revue_nomenclature', None)
        if revue is not None:
            revue.ouvrir_regles()

    def _open_history_view(self):
        """Ouvrir le dialogue de consultation de l'historique persistant."""
        from .history_view_dialog import HistoryViewDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = HistoryViewDialog(self.history_service, parent=self)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'historique', _creer)

    def _open_fiche_site_dialog(self, url: str = ''):
        """Lire une fiche du site (lien ou description collée), puis la fenêtre
        d'import, comme pour un PDF (CDC reprise des fiches, § 10.12). Avec `url`
        (lien collé dans le tableau) : la fiche est lue aussitôt."""
        from .fiche_site_import import SaisieFicheSite
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = SaisieFicheSite(self, url=url)
            dialog.show()
            if url:
                dialog.lire()
            return dialog

        def _ramener(dialog):
            # Lien collé alors que la fenêtre est ouverte : il y est lu aussitôt
            if url:
                dialog.champ.setPlainText(url.strip())
                dialog.lire()
        return ouvrir_unique(self, 'lire_fiche_site', _creer, ramener=_ramener)

    def _open_agora_dialog(self):
        """Importer une pièce depuis Agora : famille MySpace, appareils compatibles
        et prix par l'API, puis la fenêtre d'import (src/ui/agora_import.py)."""
        from .agora_import import SaisieAgora
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = SaisieAgora(self)
            self._rafraichir_quotas_a_la_fermeture(dialog)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'agora', _creer)

    def _rafraichir_quotas_a_la_fermeture(self, dialogue):
        """Quotas de la barre d'état relus quand la fenêtre Agora / EveryParts se ferme."""
        barre = getattr(self, 'quotas_barre', None)
        if barre is not None:
            dialogue.finished.connect(lambda *_: barre.rafraichir())

    def _open_fiche_site_agora(self):
        """Fiche PrestaShop et Cogilog de la pièce recherchée (src/ui/agora_fiche.py)."""
        from .agora_fiche import ouvrir_fiche_site
        from .fenetre_unique import ouvrir_unique
        try:
            # Déjà ouverte (même pour une autre pièce) : ramenée devant, la saisie
            # en cours n'est jamais remplacée
            ouvrir_unique(self, 'fiche_1001pieces', lambda: ouvrir_fiche_site(self))
        except Exception as e:
            app_logger.error(f"Fiche PrestaShop / Cogilog : {e}", exc_info=True)
            self.statusbar.showMessage(f"Fiche PrestaShop / Cogilog non préparée : {e}", 8000)
            self.user_interaction_service.add_to_history(
                f"Fiche PrestaShop / Cogilog non préparée\n==> {type(e).__name__} : {e}")

    def _open_regles_codes(self):
        """Règles des codes produit des fiches nouvelles (src/ui/agora_regles_codes.py)."""
        from .agora_regles_codes import ReglesCodesDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = ReglesCodesDialog(self)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'regles_codes', _creer)

    def _open_reprise_site_dialog(self):
        """Importer les fiches du site en masse, par lots (CDC reprise des fiches,
        étape 4 et refonte) : une seule fenêtre à la fois (elle tient la session)."""
        from .reprise_site_dialog import RepriseSiteDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = RepriseSiteDialog(self.db_manager, main_window=self)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'reprise_site', _creer)

    def _open_export_fiches_reprises(self):
        """Export EveryParts des fiches reprises du site (§ 10.19)."""
        from .export_fiches_reprises_dialog import ExportFichesReprisesDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = ExportFichesReprisesDialog(self.db_manager, main_window=self)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'export_fiches_reprises', _creer)

    def _open_everyparts(self):
        """Compatibilités EveryParts par l'API : référentiel, quota, file d'attente
        (src/ui/everyparts_dialog.py)."""
        from .everyparts_dialog import EveryPartsDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialogue = EveryPartsDialog(self)
            self._rafraichir_quotas_a_la_fermeture(dialogue)
            dialogue.show()
            return dialogue
        return ouvrir_unique(self, 'everyparts', _creer)

    def _open_fiches_a_refaire(self):
        """Fiches du site à refaire depuis les PDF (données en vrac, § 10.14)."""
        from .fiches_a_refaire_dialog import FichesARefaireDialog
        from .fenetre_unique import ouvrir_unique

        def _creer():
            dialog = FichesARefaireDialog(self.db_manager, parent=self)
            dialog.show()
            return dialog
        return ouvrir_unique(self, 'fiches_a_refaire', _creer)

    def _apres_fiche_site(self, ref_piece: str, _resultat):
        """Fiche enregistrée : afficher la pièce dans la recherche."""
        self._search_piece_from_history(ref_piece)

    def _export_supersession_chains(self):
        """Exporter les chaînes de supersession en CSV (F8)"""
        from ..services.supersession_report_service import SupersessionReportService
        if not hasattr(self, 'supersession_report_service'):
            self.supersession_report_service = SupersessionReportService(self)
        path = self.supersession_report_service.export_chains_csv()
        if path:
            self.user_interaction_service.show_info(
                f"Chaînes de supersession exportées :\n{path}")
        else:
            self.user_interaction_service.show_info(
                "Aucune supersession enregistrée — rien à exporter.")

    def _open_restore_backup_dialog(self):
        """Ouvrir le dialogue de restauration depuis une sauvegarde (data/backups/)"""
        self._safe_open_restore_backup_dialog()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur dialogue de restauration")
    def _safe_open_restore_backup_dialog(self):
        """Dialogue de sélection et restauration d'une sauvegarde de la base"""
        from ..utils.qt_imports import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget

        from ..services.restore_service import RestoreService
        if not hasattr(self, 'restore_service'):
            self.restore_service = RestoreService(self)

        backups = self.restore_service.list_backups()

        dialog = QDialog(self)
        dialog.setWindowTitle("Restaurer une sauvegarde")
        dialog.setModal(True)
        dialog.resize(480, 320)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)

        title_label = QLabel("<b>Restaurer la base depuis une sauvegarde</b>")
        title_label.setStyleSheet(StyleManager.TITRE_MOYEN)
        layout.addWidget(title_label)

        info_label = QLabel(
            "La restauration remplace la base actuelle par la copie sélectionnée, "
            "puis ferme l'application (à relancer manuellement).\n"
            "Une sauvegarde de l'état actuel est créée automatiquement avant l'écrasement."
        )
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        list_widget = QListWidget()
        for path, mtime, size_bytes in backups:
            size_mb = size_bytes / (1024 * 1024)
            item_text = f"{mtime.strftime('%d/%m/%Y %H:%M:%S')}  —  {size_mb:.0f} Mo  —  {path.name}"
            list_widget.addItem(item_text)
        if not backups:
            list_widget.addItem("Aucune sauvegarde disponible dans data/backups/")
            list_widget.setEnabled(False)
        layout.addWidget(list_widget)

        buttons_layout = QHBoxLayout()

        restore_btn = QPushButton("Restaurer")
        restore_btn.setIcon(qta.icon('fa5s.history', color='#dc3545'))
        restore_btn.setIconSize(QSize(12, 12))
        restore_btn.setStyleSheet(StyleManager.DANGER_ACTION_BUTTON)
        restore_btn.setEnabled(False)
        buttons_layout.addWidget(restore_btn)

        buttons_layout.addStretch()

        cancel_btn = QPushButton("Annuler")
        cancel_btn.clicked.connect(dialog.reject)
        buttons_layout.addWidget(cancel_btn)

        layout.addLayout(buttons_layout)

        list_widget.currentRowChanged.connect(
            lambda row: restore_btn.setEnabled(row >= 0 and bool(backups))
        )

        def do_restore():
            row = list_widget.currentRow()
            if row < 0 or row >= len(backups):
                return
            backup_path, mtime, _ = backups[row]

            def _restaurer():
                # Appelé si l'utilisateur confirme (boîte modale non bloquante, jamais exec_)
                error = self.restore_service.restore_and_quit(backup_path)
                if error:
                    QMessageBox.critical(dialog, "Erreur de restauration",
                                         f"La restauration a échoué :\n{error}")
                else:
                    dialog.accept()

            self.user_interaction_service.demander_confirmation(
                "Confirmer la restauration",
                f"Restaurer la base depuis la sauvegarde du "
                f"{mtime.strftime('%d/%m/%Y %H:%M:%S')} ?\n\n"
                "Toutes les modifications effectuées depuis cette date seront perdues.\n"
                "L'application va se fermer après la restauration.",
                _restaurer
            )

        restore_btn.clicked.connect(do_restore)

        ouvrir_modal(dialog)  # modal sans boucle imbriquée (jamais exec_)

    def _open_fts5_manager(self):
        """Ouvrir le gestionnaire d'index FTS5"""
        self._safe_open_fts5_manager()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur gestionnaire FTS5")
    def _safe_open_fts5_manager(self):
        """Dialogue de gestion de l'index de recherche FTS5"""
        from ..utils.qt_imports import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
        from ..core.config import Config

        dialog = QDialog(self)
        dialog.setWindowTitle("Index de recherche FTS5")
        dialog.setModal(True)
        dialog.resize(480, 280)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)

        # Titre
        title_label = QLabel("<b>Index de recherche plein texte (FTS5)</b>")
        title_label.setStyleSheet(StyleManager.TITRE_MOYEN)
        layout.addWidget(title_label)

        # Explication — texte riche EXPLICITE : sans setTextFormat, Qt prenait ce
        # texte (qui ne commence pas par une balise) pour du texte brut et
        # affichait les balises <code> / <b> telles quelles.
        info_text = (
            "<p>L'index accélère la recherche par fragment (ex. « 802A ») dans les "
            "colonnes des <b>appareils</b> : type, fabricant et références.</p>"
            "<p>Il ne sert pas quand la recherche principale porte sur les "
            "<b>références de pièces</b>, ce qui est le réglage actuel de l'application. "
            "La construction prend quelques secondes.</p>"
        )
        info_label = QLabel(info_text)
        info_label.setTextFormat(Qt.RichText)
        info_label.setWordWrap(True)
        layout.addWidget(info_label)

        # Statut de l'index : dit si l'index sert RÉELLEMENT (fts5_utilisable), et
        # non seulement s'il est construit
        def get_status_text():
            try:
                populated = self.db_manager.is_fts5_populated()
                count = self.db_manager.get_fts5_row_count() if populated else 0
                construit = (f"construit ({count:,} appareils indexés)".replace(",", "\u202f")
                             if populated else "non construit")
                if not self.db_manager.fts5_utilisable():
                    return f"Statut : non utilisé par la recherche actuelle — index {construit}"
                return f"Statut : actif — index {construit}" if populated else "Statut : index non construit"
            except Exception as e:
                return f"Statut : erreur — {e}"

        status_label = QLabel(get_status_text())
        status_label.setWordWrap(True)
        status_label.setStyleSheet("font-weight: bold; padding: 6px 8px; background: #f1f3f5; border-radius: 4px;")
        layout.addWidget(status_label)

        layout.addStretch()

        # Boutons
        buttons_layout = QHBoxLayout()

        rebuild_btn = QPushButton("Construire / Reconstruire l'index")
        rebuild_btn.setIcon(qta.icon('fa5s.cog', color='white'))
        rebuild_btn.setIconSize(QSize(12, 12))
        rebuild_btn.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        rebuild_btn.setToolTip("Lance la construction complète de l'index FTS5 (~2 secondes)")

        def do_rebuild():
            rebuild_btn.setEnabled(False)
            rebuild_btn.setText("Construction en cours…")
            rebuild_btn.setIcon(qta.icon('fa5s.circle-notch', color='#495057',
                                         animation=qta.Spin(rebuild_btn)))
            QApplication.processEvents()

            try:
                count = self.db_manager.rebuild_fts5()
                Config.USE_FTS5 = True
                status_label.setText(get_status_text())
                rebuild_btn.setText("Index construit")
                rebuild_btn.setIcon(qta.icon('fa5s.check', color='#27ae60'))
                if hasattr(self, 'statusBar'):
                    self.statusBar().showMessage(
                        f"Index FTS5 construit ({count:,} enregistrements) — Recherche accélérée activée".replace(",", " "),
                        6000
                    )
            except Exception as e:
                rebuild_btn.setEnabled(True)
                rebuild_btn.setText("Construire / Reconstruire l'index")
                rebuild_btn.setIcon(qta.icon('fa5s.cog', color='white'))
                QMessageBox.critical(dialog, "Erreur FTS5", f"Échec de la construction de l'index :\n{e}")

        rebuild_btn.clicked.connect(do_rebuild)
        buttons_layout.addWidget(rebuild_btn)

        buttons_layout.addStretch()

        close_btn = QPushButton("Fermer")
        close_btn.setIcon(qta.icon('fa5s.times', color='#495057'))
        close_btn.setIconSize(QSize(12, 12))
        close_btn.clicked.connect(dialog.accept)
        buttons_layout.addWidget(close_btn)

        layout.addLayout(buttons_layout)

        # (Ancienne note « définir USE_FTS5 = True dans config.py » retirée : le
        # réglage est déjà actif ; seule SEARCH_PIECES_ONLY décide de l'usage.)

        ouvrir_modal(dialog)  # modal sans boucle imbriquée (jamais exec_)

    def _export_application(self):
        """Lancer l'export portable de l'application — délégué à AppExportService."""
        self.app_export_service.open_dialog()

    def _apply_column_visibility(self):
        """Appliquer la visibilité des colonnes au tableau.

        Les filtres n'existent que pour les colonnes obligatoires : rien à y changer
        (les afficher ici dépliait la rangée repliée par l'entonnoir)."""
        for col_idx, visible in self.visible_columns.items():
            self.table.setColumnHidden(col_idx, not visible)
    
    def _configure_columns(self):
        """Ouvrir la boîte de dialogue de configuration des colonnes"""
        return self._safe_configure_columns()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur configuration colonnes")
    def _safe_configure_columns(self):
        """Helper sécurisé pour configurer les colonnes"""
        from ..utils.qt_imports import QDialog, QVBoxLayout, QHBoxLayout, QCheckBox, QPushButton, QLabel, QSize

        dialog = QDialog(self)
        dialog.setWindowTitle("Configuration des colonnes")
        dialog.resize(360, 300)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(6)

        # Titre
        title_label = QLabel("Colonnes à afficher :")
        title_label.setStyleSheet("font-weight: bold; font-size: 12px; color: #343a40;")
        layout.addWidget(title_label)

        # Checkboxes pour chaque colonne
        checkboxes = {}
        for col in Config.COLUMN_CONFIG:
            checkbox = QCheckBox(col['name'])
            checkbox.setChecked(self.visible_columns[col['index']])
            checkbox.setEnabled(not col['mandatory'])
            if col['mandatory']:
                checkbox.setToolTip("Cette colonne est obligatoire et ne peut pas être cachée")
            checkboxes[col['index']] = checkbox
            layout.addWidget(checkbox)

        # Boutons
        button_layout = QHBoxLayout()

        reset_btn = QPushButton("Réinitialiser")
        reset_btn.clicked.connect(lambda: self._reset_column_defaults(checkboxes))
        button_layout.addWidget(reset_btn)

        button_layout.addStretch()

        cancel_btn = QPushButton("Annuler")
        cancel_btn.clicked.connect(dialog.reject)
        button_layout.addWidget(cancel_btn)

        apply_btn = QPushButton("Appliquer")
        apply_btn.setIcon(qta.icon('fa5s.check', color='white'))
        apply_btn.setIconSize(QSize(12, 12))
        apply_btn.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        apply_btn.clicked.connect(lambda: self._apply_column_config(checkboxes, dialog))
        button_layout.addWidget(apply_btn)

        layout.addLayout(button_layout)

        ouvrir_modal(dialog)  # modal sans boucle imbriquée (jamais exec_)
    
    def _reset_column_defaults(self, checkboxes):
        """Réinitialiser les colonnes aux valeurs par défaut"""
        for col in Config.COLUMN_CONFIG:
            if not col['mandatory']:
                checkboxes[col['index']].setChecked(col['visible'])
    
    def _apply_column_config(self, checkboxes, dialog):
        """Appliquer la nouvelle configuration des colonnes"""
        return self._safe_apply_column_config(checkboxes, dialog)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur application config colonnes")
    def _safe_apply_column_config(self, checkboxes, dialog):
        """Helper sécurisé pour appliquer la configuration des colonnes"""
        # Sauvegarder les nouveaux paramètres
        for col_idx, checkbox in checkboxes.items():
            self.visible_columns[col_idx] = checkbox.isChecked()
            self.settings.setValue(f"column_{col_idx}_visible", checkbox.isChecked())

        # Appliquer au tableau
        self._apply_column_visibility()

        # Fermer la boîte de dialogue
        dialog.accept()

        # Rafraîchir l'affichage
        self.statusbar.showMessage("Configuration des colonnes mise à jour", Config.STATUS_MESSAGE_TIMEOUT)

    # --- Méthodes d'événements ---

    @handle_event_handler_errors(return_value=False, title="Erreur récupération viewport")
    def _safe_get_viewport(self):
        """Récupérer le viewport de la table (version protégée)"""
        viewport = self.table.viewport()
        if viewport is None:
            return None
        return viewport

    def eventFilter(self, source, event):
        """Filtrer les événements pour la gestion du drag handle"""
        # Vérifier si l'objet table existe encore
        if not hasattr(self, 'table') or self.table is None:
            return super().eventFilter(source, event)

        # Vérifier si l'objet viewport existe encore
        viewport = self._safe_get_viewport()
        if viewport is None:
            return super().eventFilter(source, event)

        if source is viewport:
            if event.type() in [QEvent.Type.Resize, QEvent.Type.Paint]:
                self._position_drag_handle()
        return super().eventFilter(source, event)
    

    def dragEnterEvent(self, event):
        """Gérer l'entrée d'un glisser/déposer"""
        if event.mimeData().hasUrls():
            # Vérifier si au moins un fichier est un CSV ou PDF
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if file_path.lower().endswith(('.csv', '.pdf')):
                        event.acceptProposedAction()
                        self._show_drag_overlay()
                        return
        event.ignore()

    def dragMoveEvent(self, event):
        """Gérer le mouvement d'un glisser/déposer"""
        if event.mimeData().hasUrls():
            # Vérifier si au moins un fichier est un CSV ou PDF
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if file_path.lower().endswith(('.csv', '.pdf')):
                        event.acceptProposedAction()
                        return
        event.ignore()
        
    def dragLeaveEvent(self, event):
        """Gérer la sortie d'un glisser/déposer"""
        self._hide_drag_overlay()
        event.accept()

    def dropEvent(self, event):
        """Gérer le déposer d'un ou plusieurs fichiers CSV ou PDF - Version améliorée"""
        self._hide_drag_overlay()
        
        if event.mimeData().hasUrls():
            supported_files = []
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    file_path = url.toLocalFile()
                    if file_path.lower().endswith(('.csv', '.pdf')):
                        supported_files.append(file_path)
            
            if supported_files:
                # PHASE 2.2 OPTIMISATION: Utiliser callback pour dialogue non-bloquant
                self.import_manager.import_files(
                    supported_files,
                    show_dialog=True,
                    callback=self._on_import_complete
                )

                event.acceptProposedAction()
                return
        
        event.ignore()
        

    def _show_drag_overlay(self):
        """Afficher l'overlay de glisser/déposer"""
        if not self.drag_overlay_active:
            self.drag_overlay_active = True
            self.table.setStyleSheet(self.table.styleSheet() + """
                QTableWidget {
                    background-color: rgba(0, 123, 255, 0.1);
                    border: 2px dashed #0d6efd;
                }
                QTableWidget::item {
                    background-color: rgba(0, 123, 255, 0.05);
                }
            """)
            
            # Créer ou mettre à jour le label d'overlay
            if not hasattr(self, 'drag_overlay_label'):
                self.drag_overlay_label = QLabel("Déposer votre fichier CSV/PDF ici", self.table)
                self.drag_overlay_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.drag_overlay_label.setStyleSheet("""
                    QLabel {
                        background-color: rgba(0, 123, 255, 0.9);
                        color: white;
                        font-size: 18px;
                        font-weight: bold;
                        padding: 20px;
                        border-radius: 10px;
                        border: 2px solid #0d6efd;
                    }
                """)
            
            # Positionner le label au centre du tableau
            self.drag_overlay_label.resize(400, 100)
            table_center = self.table.rect().center()
            label_center = self.drag_overlay_label.rect().center()
            self.drag_overlay_label.move(table_center - label_center)
            self.drag_overlay_label.show()
    
    def _hide_drag_overlay(self):
        """Masquer l'overlay de glisser/déposer"""
        if self.drag_overlay_active:
            self.drag_overlay_active = False
            # Restaurer le style original du tableau
            self.table.setStyleSheet(self.table.styleSheet().replace("""
                QTableWidget {
                    background-color: rgba(0, 123, 255, 0.1);
                    border: 2px dashed #0d6efd;
                }
                QTableWidget::item {
                    background-color: rgba(0, 123, 255, 0.05);
                }
            """, ""))
            
            # Masquer le label d'overlay
            if hasattr(self, 'drag_overlay_label'):
                self.drag_overlay_label.hide()
    
    def _show_table_context_menu(self, position):
        """Clic droit sur le tableau des appareils."""
        groupes = self._groupes_menu_tableau(self.table.indexAt(position))
        if groupes:
            ouvrir_menu(self, groupes, position_globale(self.table, position))

    def _groupes_menu_tableau(self, index):
        """Entrées du clic droit sur la cellule `index`, pour les lignes sélectionnées."""
        cellules = self.table.selectedItems()
        lignes = sorted({item.row() for item in cellules})
        if not lignes:
            return []
        mdl = self.table.model()
        valeur = (mdl.data(index, Qt.DisplayRole) or "") if index.isValid() else ""

        # — Copier : ⌘C copie la sélection, donc la cellule quand elle est seule —————
        copier = []
        if len(lignes) == 1 and valeur:
            copier.append(entree_copier(valeur, QKeySequence.Copy if len(cellules) == 1 else None))
        if len(cellules) > 1:
            copier.append(Entree("Copier la sélection", self._handle_copy, raccourci=QKeySequence.Copy))
        if len(lignes) == 1:
            ligne = "\t".join(mdl.data(mdl.index(lignes[0], c), Qt.DisplayRole) or ""
                              for c in range(mdl.columnCount()))
            copier.append(Entree("Copier la ligne", lambda: QApplication.clipboard().setText(ligne)))

        # — Filtrer sur la valeur de la cellule ———————————————————
        filtrer = []
        if valeur and index.column() in getattr(self.table_controller, 'filter_widgets', {}):
            colonne = index.column()
            filtrer.append(Entree(f"Filtrer sur « {abreger(valeur)} »",
                                  lambda: self._set_column_filter(colonne, valeur)))

        # — Type et marque : suggérer, vérifier, types des règles de nomenclature —————
        modifier = []
        if any(not ((mdl.data(mdl.index(r, 0), Qt.DisplayRole) or '').strip()
                    and (mdl.data(mdl.index(r, 1), Qt.DisplayRole) or '').strip()) for r in lignes):
            modifier.append(Entree("Suggérer le type et la marque",
                                   lambda: self._suggest_similarity_for_rows(lignes)))
        if hasattr(mdl, 'ids_autocompletes'):
            a_verifier = mdl.ids_autocompletes(
                [i for i in (mdl.get_db_id(r) for r in lignes) if i is not None])
            if a_verifier:
                modifier.append(Entree("Marquer comme vérifié" if len(a_verifier) == 1
                                       else f"Marquer comme vérifiés ({len(a_verifier)})",
                                       lambda: self._marquer_lignes_verifiees(a_verifier)))
        revue = getattr(self, 'revue_nomenclature', None)
        if revue is not None and hasattr(mdl, 'get_db_id'):
            modifier += revue.entrees_menu([mdl.get_db_id(r) for r in lignes])

        supprimer = [Entree("Supprimer l'appareil…" if len(lignes) == 1
                            else f"Supprimer les {len(lignes)} appareils…",
                            lambda: self._delete_selected_rows(lignes))]
        return [copier, filtrer, modifier, supprimer]

    def _suggest_similarity_for_rows(self, selected_rows):
        """Calcule à la demande des suggestions Type/Marque pour les lignes
        sélectionnées incomplètes (déclenchement manuel, hors import).

        Utilise une requête CIBLÉE par préfixe de référence (pas l'index complet
        des 655k lignes) pour rester instantané sur un clic droit.
        """
        model = self.table_controller.model
        if not model:
            return

        # Collecter les lignes incomplètes + leurs références
        incomplete = []   # (db_id, ref_modele, commercial_ref)
        prefixes = set()
        for row in selected_rows:
            db_id = model.get_db_id(row)
            if db_id is None:
                continue
            type_v = (model.data(model.index(row, 0), Qt.DisplayRole) or '').strip()
            mfr_v = (model.data(model.index(row, 1), Qt.DisplayRole) or '').strip()
            if type_v and mfr_v:
                continue
            ref_modele = (model.data(model.index(row, 2), Qt.DisplayRole) or '').strip()
            commercial_ref = (model.data(model.index(row, 3), Qt.DisplayRole) or '').strip()
            incomplete.append((db_id, ref_modele, commercial_ref))
            for ref in (ref_modele, commercial_ref):
                if len(ref) >= 3:
                    prefixes.add(ref[:3].lower())

        if not incomplete or not prefixes:
            self.user_interaction_service.add_to_history(
                "Suggestions similarité : aucune ligne incomplète dans la sélection.")
            return

        found = self._compute_similarity_suggestions(incomplete, prefixes)
        if found:
            model.add_pending_suggestions(found)
            self.table_controller._update_similarity_indicator()
            self.user_interaction_service.add_to_history(
                f"Suggestions similarité : {pluralize(len(found), 'proposition')} sur "
                f"{pluralize(len(incomplete), 'ligne incomplète sélectionnée', 'lignes incomplètes sélectionnées')}"
                f" — cellules surlignées.")
        else:
            self.user_interaction_service.add_to_history(
                f"Suggestions similarité : aucune proposition sur "
                f"{pluralize(len(incomplete), 'ligne incomplète sélectionnée', 'lignes incomplètes sélectionnées')}.")

    def _compute_similarity_suggestions(self, incomplete, prefixes):
        """Cœur partagé (menu contextuel + scan global) : construit un index CIBLÉ
        par préfixe de référence puis calcule les candidats.

        incomplete : [(db_id, ref_modele, commercial_ref)] ; prefixes : set de préfixes
        de 3 caractères (minuscules). Retourne {db_id: [candidat_dict, ...]}.
        """
        from ..services.reference_similarity_service import ReferenceSimilarityService
        rows = self.db_manager.lire_index_similarite(prefixes) or []
        index = ReferenceSimilarityService.build_reference_index(rows)
        svc = ReferenceSimilarityService(
            allow_numeric_fuzzy=Config.SIMILARITY_ALLOW_NUMERIC_FUZZY,
            fuzzy_threshold=Config.SIMILARITY_FUZZY_THRESHOLD,
            enable_prefix_consensus=Config.SIMILARITY_PREFIX_CONSENSUS,
            enforce_shape_compatibility=Config.SIMILARITY_ENFORCE_SHAPE,
            enforce_code_group=Config.SIMILARITY_GROUPE_CODE,
        )
        found = {}
        for db_id, ref_modele, commercial_ref in incomplete:
            cands = svc.find_candidates(ref_modele, commercial_ref, index, exclude_db_id=db_id)
            if cands:
                found[db_id] = [c.to_dict() for c in cands]
        db_ids = [i for i, _, _ in incomplete]
        found = self._ajouter_suggestions_type_piece(found, db_ids)
        found = self._ajouter_suggestions_autre_ref(found, db_ids)
        found = self._ajouter_suggestions_myspace(found, db_ids)
        return self._filtrer_suggestions_refusees(found)

    def _filtrer_suggestions_refusees(self, found):
        """Retire les paires Type/Marque que l'utilisateur a refusées pour chaque
        appareil (v3.94.0). Lecture échouée : rien n'est retiré."""
        if not found:
            return found
        from ..services.reference_similarity_service import retirer_candidats_refuses
        refus = self.db_manager.lire_refus(list(found))
        return retirer_candidats_refuses(found, refus) if isinstance(refus, set) else found

    def _refuser_suggestions(self, refusees):
        """Mémorise les suggestions refusées dans la fenêtre de validation : aucune
        écriture sur l'appareil, ses paires ne seront plus proposées.

        refusees : [(db_id, [candidat_dict, ...])] — toutes les paires de la ligne.
        """
        from ..services.reference_similarity_service import CHAMP_PAIRE, cle_paire
        if not refusees:
            return 0
        self.db_manager.enregistrer_refus(
            (db_id, CHAMP_PAIRE, cle_paire(c)) for db_id, cands in refusees for c in cands)
        for db_id, _ in refusees:
            self.table_controller.clear_similarity_suggestion(db_id)
        self.table_controller._update_similarity_indicator()
        n = len(refusees)
        self.user_interaction_service.add_to_history(
            f"Suggestions refusées : {pluralize(n, 'appareil')} — "
            f"{'elles ne seront' if n > 1 else 'elle ne sera'} plus proposée{'s' if n > 1 else ''}.")
        return n

    def _ajouter_suggestions_type_piece(self, found, db_ids):
        """Palier « type de la pièce » hors import (v3.93.0) : pour chaque appareil
        sans type, le type que portent les appareils partageant ses pièces (mêmes
        seuils et même fusion que l'import, cf. fusionner_type_piece). Ne fait
        jamais échouer le calcul des suggestions."""
        if not Config.ENABLE_TYPE_PIECE_SUGGESTION or not db_ids:
            return found
        try:
            from ..services.reference_similarity_service import fusionner_type_piece
            lus = self.db_manager.lire_appareils_par_id(db_ids) or {}
            sans_type = [i for i in db_ids if i in lus and not (lus[i][0] or '').strip()]
            refs_par_appareil = self.db_manager.lire_refs_pieces_par_appareil(sans_type)
            if not refs_par_appareil:
                return found
            types_par_ref = self.db_manager.compter_types_par_piece(
                r for refs in refs_par_appareil.values() for r in refs)
            for db_id, refs in refs_par_appareil.items():
                fusion = fusionner_type_piece(
                    found.get(db_id, []), refs, types_par_ref,
                    Config.TYPE_PIECE_PART_MIN, Config.TYPE_PIECE_APPAREILS_MIN)
                if fusion is not None:
                    found[db_id] = fusion
        except Exception as e:
            from ..core.logger import app_logger
            app_logger.error(f"Suggestions « type de la pièce » hors import échouées (non bloquant) : {e}")
        return found

    def _ajouter_suggestions_autre_ref(self, found, db_ids):
        """Palier « Autre référence » hors import (v3.98.0) : pour chaque appareil
        sans type, le type que portent les appareils au même texte « Autre
        référence » (mêmes seuils et même fusion que l'import, cf.
        fusionner_autre_ref). Ne fait jamais échouer le calcul des suggestions."""
        if not Config.ENABLE_AUTRE_REF_SUGGESTION or not db_ids:
            return found
        try:
            from ..services.reference_similarity_service import fusionner_autre_ref
            lus = self.db_manager.lire_appareils_par_id(db_ids) or {}
            sans_type = [i for i in db_ids if i in lus and not (lus[i][0] or '').strip()]
            textes = self.db_manager.lire_autres_refs_par_id(sans_type) if sans_type else {}
            if not textes:
                return found
            types_par_texte = self.db_manager.compter_types_par_autre_ref(textes.values())
            for db_id, texte in textes.items():
                fusion = fusionner_autre_ref(
                    found.get(db_id, []), texte, types_par_texte,
                    Config.AUTRE_REF_PART_MIN, Config.AUTRE_REF_APPAREILS_MIN)
                if fusion is not None:
                    found[db_id] = fusion
        except Exception as e:
            from ..core.logger import app_logger
            app_logger.error(f"Suggestions « Autre référence » hors import échouées (non bloquant) : {e}")
        return found

    def _ajouter_suggestions_myspace(self, found, db_ids):
        """Palier « Référentiel MySpace » hors import (lot 2 MySpace) : mêmes
        règles que l'import (champs vides seulement, cf. ajouter_suggestions_myspace).
        Ne fait jamais échouer le calcul des suggestions."""
        if not Config.ENABLE_MYSPACE_SUGGESTION or not db_ids:
            return found
        try:
            from ..utils.agora.suggestions import ajouter_suggestions_myspace
            lus = self.db_manager.lire_appareils_par_id(db_ids) or {}
            appareils = [(i, lus[i][2] or '', lus[i][3] or '', lus[i][0] or '', lus[i][1] or '')
                         for i in db_ids if i in lus]
            ajouter_suggestions_myspace(found, appareils, self.db_manager)
        except Exception as e:
            from ..core.logger import app_logger
            app_logger.error(f"Suggestions « Référentiel MySpace » hors import échouées (non bloquant) : {e}")
        return found

    def _chercher_suggestions_affichage(self):
        """Propositions Type/Marque par similarité pour les lignes incomplètes chargées,
        posées en attente (cellules surlignées) ; sans message. Renvoie
        (lignes incomplètes, {db_id: candidats})."""
        model = self.table_controller.model
        if not model:
            return [], {}
        incomplete = model.incomplete_records()
        prefixes = set()
        for _, ref_modele, commercial_ref in incomplete:
            for ref in (ref_modele, commercial_ref):
                if len(ref) >= 3:
                    prefixes.add(ref[:3].lower())
        if not incomplete or not prefixes:
            return incomplete, {}

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = self._compute_similarity_suggestions(incomplete, prefixes)
        finally:
            QApplication.restoreOverrideCursor()
        if found:
            model.add_pending_suggestions(found)
            self.table_controller._update_similarity_indicator()
        return incomplete, found

    def _scan_all_for_suggestions(self):
        """Re-scanne TOUTES les lignes incomplètes chargées et propose des suggestions
        Type/Marque (utile après avoir complété des références de comparaison, ou
        pour des lignes hors période d'import). Le bouton « Compléter » l'enchaîne
        après l'autocomplétion."""
        if not self.table_controller.model:
            return
        incomplete, found = self._chercher_suggestions_affichage()
        # Rien à comparer : aucune ligne incomplète, ou aucune référence d'au moins 3 caractères
        rien_a_comparer = not any(len(ref) >= 3 for _, a, b in incomplete for ref in (a, b))
        if rien_a_comparer:
            self.user_interaction_service.add_to_history(
                "Suggestions similarité (scan global) : aucune ligne incomplète dans l'affichage courant.")
            return

        if found:
            self.user_interaction_service.add_to_history(
                f"Suggestions similarité (scan global) : {pluralize(len(found), 'proposition')} sur "
                f"{pluralize(len(incomplete), 'ligne incomplète', 'lignes incomplètes')} — cellules surlignées.")
        else:
            self.user_interaction_service.add_to_history(
                f"Suggestions similarité (scan global) : aucune proposition parmi "
                f"{pluralize(len(incomplete), 'ligne incomplète', 'lignes incomplètes')}.")

    def _set_column_filter(self, col: int, value: str):
        """Injecte une valeur dans le widget filtre de la colonne correspondante."""
        from PyQt5.QtWidgets import QComboBox, QLineEdit
        widget = self.table_controller.filter_widgets.get(col)
        if widget is None:
            return
        if isinstance(widget, QComboBox):
            widget.lineEdit().setText(value)
        elif isinstance(widget, QLineEdit):
            widget.setText(value)
    
    def _delete_selected_rows(self, selected_rows):
        """Supprimer les lignes sélectionnées"""
        # PHASE 3.3: Déléguer au DatabaseOperationsService
        if hasattr(self, 'database_operations_service') and self.database_operations_service:
            # Ne pas passer selected_rows car ce sont des numéros de ligne, pas des IDs d'appareils
            # Le service va récupérer les vrais IDs via _get_selected_device_ids()
            self.database_operations_service.delete_selected_devices()

    def keyPressEvent(self, event):
        """Gestion des raccourcis clavier - avec délégation conditionnelle au service"""
        # PHASE 3.5: Déléguer au KeyboardShortcutService
        if self.keyboard_shortcut_service:
            handled = self.keyboard_shortcut_service.handle_key_press_event(event)
            if handled:
                return

        # Fallback pour événements non gérés par le service
        super().keyPressEvent(event)

    def _add_new_row(self):
        """Ajouter une nouvelle ligne"""
        return self._safe_add_new_row()

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur ajout nouvelle ligne")
    def _safe_add_new_row(self):
        """Helper sécurisé pour ajouter une nouvelle ligne"""
        # PHASE 3.3: Déléguer au DatabaseOperationsService
        if hasattr(self, 'database_operations_service') and self.database_operations_service:
            # Recherche sans résultat : l'appareil reprend la référence cherchée
            # (et Type / Marque s'ils sont filtrés), lue AVANT la création — après,
            # la ligne épinglée rend le tableau non vide.
            controleur = getattr(self, 'table_controller', None)
            valeurs = (controleur.valeurs_pour_nouvel_appareil()
                       if controleur is not None and hasattr(controleur, 'valeurs_pour_nouvel_appareil')
                       else {})
            device_id = self.database_operations_service.add_new_device()
            if not device_id:
                app_logger.error("Échec de l'ajout de nouvelle ligne")
            elif valeurs:
                self._preremplir_nouvel_appareil(device_id, valeurs)
        else:
            app_logger.warning("DatabaseOperationsService non disponible")

    def _preremplir_nouvel_appareil(self, device_id: int, valeurs: dict) -> int:
        """Écrit dans la ligne de l'appareil créé les valeurs reprises des filtres
        ({colonne: valeur}), puis place le curseur sur la première cellule
        Type / Marque restée vide.

        Même chemin que la saisie (setData → cell_edited : validation, casse
        alignée sur la base, historique), avec une seule sauvegarde
        (EventDrivenSaveService) et une seule action d'annulation, comme
        _ecrire_valeur_selection. Retourne le nombre de cellules écrites.
        """
        controleur = self.table_controller
        model = controleur.model
        row = model.find_row_by_db_id(device_id) if model is not None else None
        if row is None:
            return 0

        self._bulk_edit_collector = set()
        self._undo_groupe = []
        champs = {}
        try:
            for colonne, valeur in sorted(valeurs.items()):
                champ = self._get_db_field_name(colonne)
                if not champ or not self.validator.validate_field(champ, valeur).is_valid:
                    continue
                index = model.index(row, colonne)
                if not (index.isValid() and model.flags(index) & Qt.ItemIsEditable):
                    continue
                model.setData(index, valeur, Qt.EditRole)
                if (row, colonne) in self._bulk_edit_collector:
                    # Valeur retenue après alignement de casse
                    champs[champ] = model.data(index, Qt.DisplayRole) or ""
        finally:
            self._bulk_edit_collector = None
            actions, self._undo_groupe = self._undo_groupe, None

        if actions:
            self.undo_manager.add_action({'type': 'cell_edits', 'actions': actions})
        if champs:
            self.event_driven_save_service.enregistrer_champs_appareils({device_id: champs})
        self._update_toolbar_states()
        self._update_incomplete_button_visibility()

        colonne_vide = next((c for c in (0, 1)
                             if not (model.data(model.index(row, c), Qt.DisplayRole) or "").strip()), None)
        controleur._focus_cell(row, colonne_vide if colonne_vide is not None else 0)
        if hasattr(self, 'statusbar') and champs:
            reste = " ; complétez Type et Marque" if colonne_vide is not None else ""
            self.statusbar.showMessage(
                f"Appareil créé avec {', '.join(sorted(champs.values()))}{reste}",
                Config.STATUS_MESSAGE_TIMEOUT)
        return len(champs)

    def _handle_paste(self):
        """Gestion du collage de données depuis le presse-papiers - Version refactorisée Phase 2.5"""
        return self._safe_handle_paste()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur collage données")
    def _safe_handle_paste(self):
        """Helper sécurisé pour gestion du collage"""
        # Vider le cache des décisions de description au début de chaque import
        self._piece_description_decisions.clear()

        clipboard_text = QApplication.clipboard().text()
        if not clipboard_text.strip():
            QMessageBox.information(self, "Collage", "Aucune donnée dans le presse-papiers")
            return

        # Lien d'une fiche de 1001pieces.com : import de cette fiche (§ 10.12)
        from .fiche_site_import import est_lien_fiche_site
        if est_lien_fiche_site(clipboard_text):
            self._open_fiche_site_dialog(url=clipboard_text.strip())
            return

        # Optimisation pour gros volumes - détection limitée sur échantillon
        text_length = len(clipboard_text)
        if text_length > 100000:  # > 100KB de données collées
            app_logger.info(f"🚀 Gros volume de données collées ({text_length} chars), optimisation activée")
            # Détecter sur échantillon pour éviter freeze
            sample_text = clipboard_text[:10000]  # Premier 10KB
            detected_columns = self.paste_processor.detect_columns_count(sample_text)
        else:
            detected_columns = self.paste_processor.detect_columns_count(clipboard_text)

        # Vérifier si on a au moins 1 colonne
        if detected_columns < 1:
            QMessageBox.warning(
                self,
                "Format de données invalide",
                "Format de collage invalide !\n\n"
                "Le collage nécessite au minimum 1 colonne :\n"
                "• 1 colonne : Référence modèle\n"
                "• 2 colonnes : Référence modèle + Référence commerciale\n"
                "• 3 colonnes : Référence modèle + Référence commerciale + Description/Autre\n\n"
                f"Détecté : {pluralize(detected_columns, 'colonne')}\n\n"
                "💡 Astuce : Copiez les données depuis un tableur (Excel, Calc, etc.) "
                "pour conserver la séparation par tabulations."
            )
            return

        # Parser les données avec le nouveau processeur
        rows = self.paste_processor.parse_clipboard_data(clipboard_text)
        if not rows:
            return

        # Ouvrir ImportDialog avec les données du presse-papiers (v3.31.0)
        self.import_manager.import_from_clipboard(rows, callback=self._on_import_complete)



    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur copie de données")
    def _safe_copy_selected_data(self, cellules):
        """Copier les cellules sélectionnées {(ligne, colonne)} vers le presse-papier.

        Plusieurs blocs (Cmd+clic) : seulement les lignes et les colonnes touchées
        par la sélection, une case non sélectionnée restant vide, pour que chaque
        valeur garde sa colonne dans un tableur."""
        colonnes = sorted({c for _, c in cellules})
        clipboard_data = [
            "\t".join(self._get_cell_text(r, c) if (r, c) in cellules else "" for c in colonnes)
            for r in sorted({r for r, _ in cellules})]

        clipboard_string = "\n".join(clipboard_data)
        QApplication.clipboard().setText(clipboard_string)

        self.statusbar.showMessage(
            f"Copié: {pluralize(len(clipboard_data), 'ligne')}",
            Config.STATUS_MESSAGE_TIMEOUT
        )

    def _handle_copy(self):
        """Gestion de la copie des données sélectionnées"""
        # Pas selectedRanges() : il rend le rectangle qui englobe tous les blocs
        selection = self.table.selectionModel()
        cellules = ({(idx.row(), idx.column()) for idx in selection.selectedIndexes()}
                    if selection is not None else set())
        if not cellules:
            QMessageBox.information(self, "Copie", "Aucune cellule sélectionnée")
            return

        self._safe_copy_selected_data(cellules)

    def _refresh_application(self):
        """Rafraîchir le tableau (F5, Cmd+R, menu Affichage) : recherche et filtres gardés"""
        search_term = self.advanced_search_service.get_current_search_term_with_fallback(self)
        self.table_controller.load_data(search_term)
        self.statusbar.showMessage("Application rafraîchie", Config.STATUS_MESSAGE_TIMEOUT)
    
    def _refresh_pieces_count_column(self):
        """Rafraîchir la colonne Nb Pièces pour toutes les lignes visibles"""
        self.table_controller.refresh_pieces_count_column()

    @handle_ui_operation_errors(return_value=False, log_prefix="Erreur nettoyage eventFilter")
    def _safe_remove_event_filter(self) -> bool:
        """Retirer l'eventFilter de manière sécurisée"""
        self.table.viewport().removeEventFilter(self)
        return True

    @handle_ui_operation_errors(return_value=False, log_prefix="Erreur nettoyage table_controller")
    def _safe_cleanup_table_controller(self) -> bool:
        """Nettoyer le table_controller de manière sécurisée"""
        self.table_controller.cleanup()
        return True

    @handle_ui_operation_errors(return_value=False, log_prefix="Erreur nettoyage grouped_history_service")
    def _safe_cleanup_grouped_history(self) -> bool:
        """Nettoyer le grouped_history_service de manière sécurisée"""
        self.grouped_history_service.cleanup()
        return True

    def closeEvent(self, event):
        """Gestion de la fermeture.

        Pas de question « modifications non sauvegardées » : chaque édition est
        enregistrée aussitôt par EventDrivenSaveService (modified_cells n'est plus
        jamais alimenté ; la question ne pouvait plus apparaître).

        Envoi EveryParts en cours : la question « Quitter à la fin / maintenant » d'abord
        (everyparts_suivi.retenir_fermeture), la fermeture est annulée en attendant.
        """
        if not getattr(self, '_quitter_malgre_everyparts', False):
            from .everyparts_suivi import retenir_fermeture
            if retenir_fermeture(self, self._quitter_malgre_tache_everyparts):
                event.ignore()
                return
        # Sauvegarder les paramètres
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())

        # Désinstaller l'eventFilter pour éviter les erreurs lors de la fermeture
        if hasattr(self, 'table') and self.table is not None:
            self._safe_remove_event_filter()

        # Arrêt propre : workers de fond stoppés + base fermée (checkpoint WAL)
        self._shutdown_cleanly()

        event.accept()

    def _quitter_malgre_tache_everyparts(self):
        self._quitter_malgre_everyparts = True
        self.close()

    def _shutdown_cleanly(self):
        """Séquence d'arrêt propre, idempotente, partagée par closeEvent ET par
        QApplication.aboutToQuit.

        Sur macOS, Cmd+Q déclenche aboutToQuit mais PAS toujours closeEvent : sans
        ce câblage, la base n'était jamais fermée proprement au quit (workers de
        fond encore actifs, WAL non replié) — facteur de corruption. Cette méthode
        garantit, quel que soit le chemin de sortie :
          1. l'arrêt des QThread de fond (query/prefetch via table_controller,
             import via import_manager) — plus aucune écriture en vol ;
          2. la fermeture de la base avec checkpoint WAL.
        """
        if getattr(self, '_shutdown_done', False):
            return
        self._shutdown_done = True

        # 1. Stopper les workers de fond AVANT de toucher à la connexion DB
        if hasattr(self, 'table_controller'):
            self._safe_cleanup_table_controller()
        import_worker = getattr(getattr(self, 'import_manager', None), '_import_worker', None)
        if import_worker is not None:
            try:
                if hasattr(import_worker, 'cancel'):
                    import_worker.cancel()
                if import_worker.isRunning():
                    import_worker.wait()
            except Exception as exc:
                app_logger.debug(f"Arrêt du worker d'import à la fermeture : {exc}")

        # Nettoyer le service d'historique groupé (flush des modifs en attente)
        if hasattr(self, 'grouped_history_service'):
            self._safe_cleanup_grouped_history()

        # Après le flush, qui peut encore en relancer : plus aucun minuteur
        self._arreter_minuteurs()

        # 2. Fermer la base de données (checkpoint WAL + optimize, idempotent)
        if hasattr(self, 'db_manager') and self.db_manager is not None:
            self.db_manager.close()

    def _arreter_minuteurs(self):
        """Minuteurs qui lisent la base (recherche, filtres, compteurs) : arrêtés avant
        sa fermeture, et muets si un appel différé les relance ensuite."""
        for porteur, nom in (('table_controller', 'column_filter_timer'),
                             ('table_controller', 'search_timer'),
                             ('advanced_search_service', 'search_timer'),
                             ('incomplete_button_service', '_update_timer'),
                             ('duplicate_indicator_service', '_update_timer')):
            minuteur = getattr(getattr(self, porteur, None), nom, None)
            if minuteur is not None:
                minuteur.stop()
                minuteur.blockSignals(True)

    # Méthodes SEO - Phase 2.15: Délégation vers SEOService
    def _generate_meta_title(self):
        """Générer et copier un méta titre SEO optimisé - Phase 2.15: Délégation vers SEOService"""
        self.seo_service.generate_meta_title()
    
    def _generate_meta_description(self):
        """Générer et copier une méta description SEO - Phase 2.15: Délégation vers SEOService"""
        self.seo_service.generate_meta_description()

    def _generer_titre(self, profile_name: str = None):
        """Copier le titre de fiche produit (bouton "Titre") — délégation vers TitreProduitService"""
        self.titre_produit_service.generer_titre(profile_name)

    def _generer_fiche(self, profile_name: str = None):
        """Copier la fiche produit complète (bouton "Fiche complète") — délégation vers FicheProduitService"""
        self.fiche_produit_service.generer_fiche(profile_name)
    
    @handle_ui_operation_errors(return_value=None)
    def _safe_disconnect_search_signals(self):
        """Déconnecter les signaux de search_input en toute sécurité"""
        if hasattr(self, 'search_input') and self.search_input:
            self.search_input.textChanged.disconnect()

def main():
    """Point d'entrée de l'application"""
    # Écran Retina : icônes et logos rendus à la résolution de l'écran (versions « @2x »
    # des logos, icônes qtawesome nettes). Les PNG des feuilles de style gardent leur
    # taille en pixels (style_manager._pixmap_png). À poser avant la QApplication.
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    # Avant toute fenêtre : pas de thème sombre, même si le Mac est en sombre.
    imposer_apparence_claire()
    # Menus du clic droit et boutons intégrés à Qt : en français.
    installer_traduction_francaise(app)

    # Supprimer les warnings macOS inutiles
    app.setAttribute(Qt.AA_DontShowIconsInMenus, False)
    app.setQuitOnLastWindowClosed(True)

    # Icône du Dock et des fenêtres (générée par scripts/generer_icone.py)
    icone = Paths.get_app_root() / "app_icon.png"
    if icone.exists():
        app.setWindowIcon(QIcon(str(icone)))

    _safe_launch_main_window(app)

@handle_ui_operation_errors(return_value=None, log_prefix="ERREUR CRITIQUE: Démarrage application")
def _safe_launch_main_window(app):
    """Helper sécurisé pour lancement de la fenêtre principale"""
    window = MainWindow()
    # Appliquer les styles CSS globalement pour toutes les fenêtres
    app.setStyleSheet(window._get_modern_style())
    # Fermeture propre garantie même sur Cmd+Q (macOS) : aboutToQuit est émis dans
    # tous les cas de sortie, contrairement à closeEvent. _shutdown_cleanly est
    # idempotent → aucun double-close si les deux chemins se déclenchent.
    app.aboutToQuit.connect(window._shutdown_cleanly)
    window.show()
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()
