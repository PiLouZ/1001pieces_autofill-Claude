"""
Gestion centralisée du tableau, filtres, pagination et tri
"""

import html as _html

from typing import List, Optional
from ..utils.qt_imports import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QComboBox,
    QPushButton,
    QToolButton,
    QLabel,
    QFrame,
    Qt,
    QTimer,
    QThread,
    pyqtSignal,
    QPoint,
    QAbstractItemView,
    QSize,
    QHeaderView,
    QCompleter
)

from ..core.config import Config
from ..core.logger import app_logger
from ..core.constants import UIConfig
from ..utils.filtre_colonne import AIDE_FILTRE_COLONNE, valeur_litterale
from ..utils.error_handler import (
    handle_table_operations_errors, handle_async_worker_errors,
    handle_database_operation_errors, handle_ui_operation_errors
)
from ..data.database_manager import DatabaseManager
from ..data.filtre_traitement import (
    FiltreTraitement, genre_du_filtre, INCOMPLETES, SUGGESTIONS, TYPES_PROPOSES)
from ..services.pieces_count_service import PiecesCountService
from .menu_contextuel import Entree, abreger, ouvrir_menu
from .pieces_list_service import PieceRelationsPopup
from .style_manager import StyleManager

# Déplacée dans combo_recherche.py (réutilisée par la fiche PrestaShop) ; nom gardé ici.
from .combo_recherche import ComboFiltreColonne  # noqa: E402,F401


class DatabaseQueryWorker(QThread):
    """Worker thread pour les requêtes DB async - Phase 2c"""

    # Signaux pour communication avec UI thread
    data_loaded = pyqtSignal(list)  # Données chargées
    error_occurred = pyqtSignal(str)  # Erreur survenue

    def __init__(self, db_manager, search_term=None, column_filters=None,
                 limit=None, offset=None, sort_column=None, sort_order=None,
                 incomplete_filter=False, ids_epingles=None):
        super().__init__()
        self.db_manager = db_manager
        self.search_term = search_term
        self.column_filters = column_filters
        self.limit = limit
        self.offset = offset
        self.sort_column = sort_column
        self.sort_order = sort_order
        self.incomplete_filter = incomplete_filter
        self.ids_epingles = list(ids_epingles or ())

    @handle_async_worker_errors(log_prefix="Erreur DatabaseQueryWorker")
    def run(self):
        """Exécuter la requête DB dans le thread séparé"""
        # IDENTIQUE à load_data() - même appel DB
        records = self.db_manager.load_data(
            self.search_term,
            self.column_filters,
            self.limit,
            self.offset,
            self.sort_column,
            self.sort_order,
            self.incomplete_filter,
            ids_epingles=self.ids_epingles
        )
        self.data_loaded.emit(records)

class TableController:
    """Contrôleur pour la gestion du tableau principal"""
    
    def __init__(self, parent_window, db_manager: DatabaseManager):
        self.parent_window = parent_window
        self.db_manager = db_manager
        self.pieces_count_service = PiecesCountService(db_manager)
        
        # Variables de pagination
        self.current_page = 1
        self.page_size = UIConfig.DEFAULT_PAGE_SIZE  # Utiliser la constante commune
        self.total_pages = 1
        self.total_rows = 0

        # Navigation cellule vide (Type/Fabricant) : direction(s) où le balayage
        # complet (toutes pages, contexte courant) n'a rien trouvé — remis à False
        # à chaque changement de contexte (recherche/tri/filtres), voir load_data()
        # et _on_header_click().
        self._empty_cells_search_exhausted = {'up': False, 'down': False}
        # Balayage de pages en cours par _sauter_vers : suspend la
        # réévaluation des flèches à chaque page traversée.
        self._incomplete_scan_in_progress = False
        # Flèches « ligne incomplète » (toolbar), branchées par set_incomplete_nav_buttons()
        self.skip_empty_up_btn = None
        self.skip_empty_down_btn = None
        # Même mécanique pour les lignes auto-complétées à vérifier, autour de
        # « Auto-complétés à vérifier (N) » (set_a_verifier_nav_buttons)
        self._a_verifier_epuise = {'up': False, 'down': False}
        self.a_verifier_up_btn = None
        self.a_verifier_down_btn = None
        # Et pour les types proposés par les règles de nomenclature (lot 4),
        # autour de « Types proposés (N) » (set_type_propose_nav_buttons)
        self._type_propose_epuise = {'up': False, 'down': False}
        self.type_propose_up_btn = None
        self.type_propose_down_btn = None
        
        # Variables de tri
        self.current_sort_column = -1
        self.current_sort_order = Qt.AscendingOrder
        
        # Variables de filtres
        self.filter_widgets = {}
        self.column_filter_timer = QTimer()
        self.column_filter_timer.setSingleShot(True)
        self.column_filter_timer.timeout.connect(self._perform_delayed_column_filter)
        self.pending_column_filter = None
        
        # Timer pour recherche automatique (800ms)
        self.search_timer = QTimer()
        self.search_timer.setSingleShot(True)
        self.search_timer.timeout.connect(self._perform_delayed_search)
        self.pending_search_term = None
        self.current_search_term = None  # Terme de recherche persistant pour pagination

        # Phase 2c: Worker thread pour async operations
        self.query_worker = None
        self.loading_in_progress = False
        # Compteur d'écritures de la base au début du dernier chargement : le
        # retour sur la fenêtre principale recharge le tableau s'il a bougé
        # (RafraichissementTableauService)
        self.ecritures_au_chargement = None
        # Dernière demande de recherche async mise en attente pendant un chargement
        # (coalescing) — rejouée à la fin du worker courant.
        self._pending_async_request = None

        # Historique des recherches (max 10, le plus récent en premier)
        self.search_history = []
        self.history_btn = None

        # Préchargement page suivante
        self.prefetch_cache = {}  # {cache_key: records}
        self.prefetch_worker = None  # Worker distinct de query_worker pour ne pas bloquer load_data_async
        self._prefetch_db_manager = None  # Connexion SQLite dédiée au prefetch (évite partage de connexion)

        # Vider le cache de préchargement à chaque invalidation (ajout/modif/suppression)
        # pour éviter qu'une page rechargée (F5) ne réaffiche des lignes obsolètes/supprimées
        if hasattr(self.db_manager, 'cache_invalidation'):
            self.db_manager.cache_invalidation.register_invalidation_callback(
                lambda reason: self.prefetch_cache.clear()
            )
        self._pending_prefetch_params = None

        # Appareils ajoutés (Cmd+N) pendant la recherche en cours : affichés en tête
        # quelle que soit la recherche, jusqu'au prochain changement de recherche ou
        # de filtre (cf. afficher_appareil_ajoute, _ids_epingles_pour)
        self._ids_epingles = []
        self._contexte_epinglage = None

        self.prefetch_timer = QTimer()
        self.prefetch_timer.setSingleShot(True)
        self.prefetch_timer.timeout.connect(self._execute_prefetch)
        
        # Bypass supersession : si True, la recherche ignore la résolution via chaîne (mode "superseded")
        self._supersession_bypass = False
        self._supersession_term = None
        self._supersession_chain = []
        # Mode "replacing" : term est une ref courante qui remplace d'autres refs
        self._supersession_mode = ''          # 'superseded' | 'replacing' | ''
        self._supersession_predecessors = []  # prédécesseurs dans le mode "replacing"
        self._supersession_expand = False     # True = inclure les appareils des prédécesseurs
        self._supersession_siblings = []      # Autres prédécesseurs de la ref courante (sœurs)
        # Équivalence : term fait partie d'un groupe d'équivalence
        self._equivalence_expand = False      # True = inclure les appareils des équivalents
        self._equivalence_term = None
        self._equivalence_group = []          # autres membres du groupe (sans le term) — sert à l'extension
        self._equivalence_display = []        # sous-ensemble affiché : hors chaîne de succession

        # Recherche étendue : False (défaut) = ref_piece exacte, True = LIKE '%term%'
        # (inclut les refs contenant le terme, ex: "086565" matche aussi "C00865650")
        self._extend_search_active = False

        # Référence vers le widget table (sera initialisée par create_table_widget)
        self.table = None
        self.model = None  # AppareillsTableModel — initialisé par create_table_widget()
        self.filter_widget = None
        self.filter_layout = None
        
        # Labels et contrôles de pagination (seront initialisés par create_table_widget)
        self.page_label = None
        self.size_label = None
        self.prev_button = None
        self.next_button = None
        self.page_size_combo = None
        
        # Référence vers NavigationService (sera définie par set_navigation_service)
        self.navigation_service = None
        
    def set_navigation_service(self, navigation_service):
        """Définir le service de navigation pour la synchronisation"""
        self.navigation_service = navigation_service
        
    def create_table_widget(self) -> QWidget:
        """Créer le widget complet du tableau avec barre de recherche, filtres et pagination"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        m = layout.contentsMargins()
        layout.setContentsMargins(m.left(), 0, 0, 0)  # droite : l'espace est la poignée (8 px)
        layout.setSpacing(6)

        # Barre de recherche supprimée d'ici - maintenant sous le tableau
        
        # Hauteurs naturelles selon le widget de référence de chaque ligne (macOS-safe)
        _filter_btn_h = QComboBox().sizeHint().height()   # ligne filtres — dominée par QComboBox (32px)
        _search_btn_h = QLineEdit().sizeHint().height()   # ligne recherche — dominée par QLineEdit (21px)

        # Filtres par colonne alignés sur les colonnes du tableau
        filter_widget = QWidget()
        filter_layout = QHBoxLayout(filter_widget)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.setSpacing(0)  # Aligné aux colonnes : pas d'espacement

        # Bouton entonnoir 'Filtres' calé sur la largeur de la colonne des n° de ligne
        # (en-tête vertical). Toujours visible : il pilote l'affichage des filtres.
        # Sa largeur est synchronisée dans _sync_filter_alignment().
        import qtawesome as _qta_f
        self.filters_toggle_btn = QToolButton()
        self.filters_toggle_btn.setCheckable(True)
        self.filters_toggle_btn.setIcon(_qta_f.icon('fa5s.filter', color='#555555'))
        self.filters_toggle_btn.setToolTip("Afficher / masquer les filtres par colonne")
        self.filters_toggle_btn.setStyleSheet(
            StyleManager.BOUTON_OUTIL_BASCULE
        )
        self.filters_toggle_btn.toggled.connect(self._toggle_column_filters)
        filter_layout.addWidget(self.filters_toggle_btn, 0, Qt.AlignVCenter)

        for i, header in enumerate(Config.UI_HEADERS):
            # Skip filters for invisible or useless columns
            if i == 7:  # "Nb Pièces" column
                continue
            if i == 5 or i == 6:  # "Catégorie" et "Notes" - inutiles
                continue
            
            # Create dropdown filters for Type (index 0) and Fabricant (index 1)
            if i == 0 or i == 1:  # Type or Fabricant columns
                filter_combo = ComboFiltreColonne(
                    lambda col=i: self._valeurs_filtre_colonne(col))
                filter_combo.lineEdit().setPlaceholderText(f"{header}...")
                filter_combo.setToolTip(AIDE_FILTRE_COLONNE)
                filter_combo.setStyleSheet("""
                    QComboBox {
                        margin: 0 2px;
                        padding: 2px 8px;
                        border: 1px solid #ccc;
                        border-radius: 3px;
                        background-color: white;
                    }
                    QComboBox:focus {
                        border-color: #0d6efd;
                    }
                """)
                # Liste complète (flèche) + complétion par sous-chaîne dès le 1er
                # caractère : cf. ComboFiltreColonne. Valeurs chargées ici puis
                # relues à l'ouverture de la liste et à la prise de focus.
                filter_combo.rafraichir_valeurs()
                filter_combo.currentTextChanged.connect(lambda text, col=i: self._apply_column_filter(col, text))
                self.filter_widgets[i] = filter_combo
                filter_layout.addWidget(filter_combo)  # largeur fixée au sync (alignée colonne)
            else:
                # Champs texte avec même style que les dropdowns
                filter_input = QLineEdit()
                filter_input.setPlaceholderText(f"{header}...")
                filter_input.setToolTip(AIDE_FILTRE_COLONNE)
                filter_input.textChanged.connect(lambda text, col=i: self._apply_column_filter(col, text))
                filter_input.setStyleSheet("""
                    QLineEdit {
                        margin: 0 2px;
                        padding: 2px 8px;
                        border: 1px solid #ccc;
                        border-radius: 3px;
                        background-color: white;
                    }
                    QLineEdit:focus {
                        border-color: #0d6efd;
                        outline: none;
                    }
                """)
                self.filter_widgets[i] = filter_input
                # Colonne 4 = colonne en stretch du tableau → le filtre stretch aussi
                # (évite la boucle de rétroaction d'une largeur fixe qui chasse le stretch)
                filter_layout.addWidget(filter_input, 1 if i == 4 else 0)

        # Bouton RAZ pour vider tous les filtres colonne
        raz_btn = QPushButton()
        raz_btn.setIcon(_qta_f.icon('fa5s.times', color='#868e96'))
        raz_btn.setIconSize(QSize(10, 10))
        # Largeur fixe ; hauteur calée sur celle des champs dans _sync_filter_alignment
        # (la hauteur d'une QComboBox mesurée à la construction, avant le style
        # global, rendait le bouton plus haut que les champs)
        raz_btn.setFixedSize(28, _filter_btn_h)
        raz_btn.setToolTip("Réinitialiser tous les filtres")
        raz_btn.setStyleSheet(StyleManager.CLEAR_FILTERS_BUTTON)
        raz_btn.clicked.connect(self._clear_all_column_filters)
        self.raz_btn = raz_btn

        # Bouton « ? » : la syntaxe des filtres (* ? | !) d'un clic, sans attendre
        # la bulle d'aide au survol d'un champ (peu visible)
        aide_btn = QPushButton()
        aide_btn.setIcon(_qta_f.icon('fa5s.question', color='#0d6efd'))
        aide_btn.setIconSize(QSize(10, 10))
        aide_btn.setFixedSize(28, _filter_btn_h)
        aide_btn.setToolTip("Comment chercher dans les filtres (* ? | !)")
        aide_btn.setStyleSheet(StyleManager.AIDE_FILTRES_BUTTON)
        aide_btn.clicked.connect(self._afficher_aide_filtres)
        self.aide_filtres_btn = aide_btn

        # Zone au-dessus de la colonne figée « Pièces » (+ ascenseur + cadre) : le
        # bouton RAZ y est CENTRÉ sur la colonne. Avant, il était placé juste avant
        # cette zone (31 px à gauche du centre, au-dessus d'« Autre référence ») et
        # privait le filtre de la colonne 4 de 15 px. Largeurs : _sync_filter_alignment.
        self.filter_trailing_spacer = QWidget()
        _zone = QHBoxLayout(self.filter_trailing_spacer)
        _zone.setContentsMargins(0, 0, 0, 0)
        _zone.setSpacing(2)
        _zone.addStretch(1)
        _zone.addWidget(aide_btn, 0, Qt.AlignVCenter)
        _zone.addWidget(raz_btn, 0, Qt.AlignVCenter)
        _zone.addStretch(1)
        self._raz_zone_layout = _zone
        self.filter_trailing_spacer.setFixedWidth(52)
        filter_layout.addWidget(self.filter_trailing_spacer)

        # Étirement final : actif UNIQUEMENT en replié (pour packer le bouton à gauche).
        # Déplié, c'est le filtre col 4 qui prend l'étirement (cf. _apply_column_filters_visibility).
        filter_layout.addStretch(0)
        self._filter_trailing_stretch_index = filter_layout.count() - 1

        layout.addWidget(filter_widget)

        # Sauvegarder les références pour la visibilité
        self.filter_widget = filter_widget
        self.filter_layout = filter_layout
        
        # Tableau principal — QTableView + AppareillsTableModel
        from ..data.appareils_table_model import AppareillsTableModel, PiecesCountDelegate, SuggestionCellDelegate
        from .custom_table_view import CustomTableView
        self.model = AppareillsTableModel(self.parent_window)
        self.table = CustomTableView()
        self.table.setModel(self.model)
        self.table.main_window = self.parent_window
        # Delegate des colonnes Type/Marque : suggestion en case + icône cliquable.
        self._suggestion_delegate = SuggestionCellDelegate(self.table)
        self._suggestion_delegate.accept_handler = self._on_suggestion_icon_clicked
        self._suggestion_delegate.verify_handler = self._on_verify_icon_clicked
        self.table.setItemDelegateForColumn(0, self._suggestion_delegate)
        self.table.setItemDelegateForColumn(1, self._suggestion_delegate)
        # Headers gérés par model.headerData() — pas de setHorizontalHeaderLabels()

        # Configuration QTableView
        self.table.setAcceptDrops(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

        # Édition par double-clic ou F2 uniquement : un clic simple ne fait que
        # sélectionner (le « 2e clic sur la cellule courante → édition » de mars
        # 2026 a été retiré en 3.77.1, il ouvrait l'éditeur sans le vouloir).
        # Pas de SelectedClicked ni AnyKeyPressed : la frappe sur une cellule
        # remplie ne l'édite volontairement pas (évite les modifications non désirées).
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked |
            QAbstractItemView.EditKeyPressed
        )

        # Tri géré manuellement (désactiver le tri automatique Qt)
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.horizontalHeader().sectionClicked.connect(self._on_header_click)

        # Log des largeurs de colonnes quand elles sont modifiées
        self.table.horizontalHeader().sectionResized.connect(self._on_column_resized)
        # Réaligner les filtres sur les colonnes quand une colonne est redimensionnée
        self.table.horizontalHeader().sectionResized.connect(lambda *a: self._sync_filter_alignment())

        # Appliquer la visibilité des colonnes
        self._apply_column_visibility()

        # Définir les largeurs par défaut des colonnes
        self._set_default_column_widths()

        # Colonne Nb Pièces figée à droite (badge pill, hors scroll horizontal)
        self.table.freeze_right_column(len(Config.DB_HEADERS), PiecesCountDelegate(self.table))

        # Une ligne sur deux légèrement teintée (alternate-background-color du
        # style global) : aide l'œil à suivre une ligne sur toute la largeur.
        self.table.setAlternatingRowColors(True)
        self.set_row_height(UIConfig.ROW_HEIGHTS[UIConfig.DEFAULT_ROW_HEIGHT][1])
        # Réf. Modèle et Réf. Commerciale s'ajustent automatiquement à la largeur du tableau
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        header.setSectionResizeMode(3, QHeaderView.Interactive)
        header.setSectionResizeMode(4, QHeaderView.Stretch)

        layout.addWidget(self.table)
        self.table_widget_layout = layout  # réf. pour repositionner la recherche

        # Conteneur [recherche + bannières] repositionnable (haut/bas du tableau).
        # Les bannières supersession/équivalence restent SOLIDAIRES de la recherche
        # (elles lisent le terme courant) : on les groupe pour éviter toute régression.
        # Les bannières sont toujours ENTRE la recherche et le tableau : l'ordre
        # interne du conteneur s'inverse avec la position (cf. set_search_position).
        self.search_container = QWidget()
        _sc_layout = QVBoxLayout(self.search_container)
        _sc_layout.setContentsMargins(0, 0, 0, 0)
        _sc_layout.setSpacing(6)

        # Barre de recherche (dans le conteneur) — portée par un widget sans marges
        # pour pouvoir la déplacer avant/après les bannières
        self.search_bar_widget = QWidget()
        search_layout2 = QHBoxLayout(self.search_bar_widget)
        search_layout2.setContentsMargins(0, 0, 0, 0)
        import qtawesome as qta
        search_icon_label = QLabel()
        search_icon_label.setPixmap(qta.icon('fa5s.search', color='#555555').pixmap(14, 14))
        search_layout2.addWidget(search_icon_label, 0, Qt.AlignVCenter)
        search_label2 = QLabel("Recherche par pièce :")
        search_layout2.addWidget(search_label2, 0, Qt.AlignVCenter)

        self.advanced_search_input = QLineEdit()
        self.advanced_search_input.setPlaceholderText("Référence pièce (ex: AS6015830, ou plusieurs: ref1 || ref2)...")
        self.advanced_search_input.setClearButtonEnabled(True)  # Bouton × natif intégré au champ
        # Connecté par MainWindow à AdvancedSearchService
        search_layout2.addWidget(self.advanced_search_input, 1, Qt.AlignVCenter)

        # Bouton "Étendre la recherche" : par défaut, la recherche par référence est
        # exacte (ref_piece = terme). Coché, elle redevient partielle (LIKE '%terme%'),
        # ce qui peut inclure des références plus longues contenant le terme recherché.
        self.extend_search_btn = QToolButton()
        self.extend_search_btn.setCheckable(True)
        self.extend_search_btn.setIcon(qta.icon('fa5s.search-plus', color='#555555'))
        self.extend_search_btn.setToolTip(
            "Étendre la recherche : inclure les références contenant le terme recherché\n"
            "(par défaut, seule la référence exacte est recherchée)"
        )
        self.extend_search_btn.setStyleSheet(
            StyleManager.BOUTON_OUTIL_BASCULE
        )
        self.extend_search_btn.toggled.connect(self._toggle_extend_search)
        search_layout2.addWidget(self.extend_search_btn, 0, Qt.AlignVCenter)

        # Bouton historique des recherches
        self.history_btn = QToolButton()
        self.history_btn.setText("▾")
        self.history_btn.setFixedSize(28, _search_btn_h)
        self.history_btn.setToolTip("Historique des recherches")
        self.history_btn.setStyleSheet("""
            QToolButton {
                background-color: #546e7a;
                color: white;
                border: 1px solid #37474f;
                border-radius: 3px;
                font-weight: bold;
                font-size: 13px;
                padding: 0px;
            }
            QToolButton:hover {
                background-color: #37474f;
            }
            QToolButton:pressed {
                background-color: #263238;
            }
            QToolButton:disabled {
                background-color: #b0bec5;
                border-color: #90a4ae;
            }
        """)
        self.history_btn.setEnabled(False)  # Désactivé jusqu'à ce qu'il y ait un historique
        self.history_btn.clicked.connect(self._show_search_history)
        search_layout2.addWidget(self.history_btn, 0, Qt.AlignVCenter)


        # Bandeau de notification supersession (caché par défaut)
        self.supersession_banner = QWidget()
        self.supersession_banner.setVisible(False)
        self.supersession_banner.setStyleSheet(
            "QWidget { background-color: #E3F2FD; border: 1px solid #64B5F6; border-radius: 3px; }"
        )
        banner_layout = QHBoxLayout(self.supersession_banner)
        banner_layout.setContentsMargins(8, 3, 8, 3)
        banner_layout.setSpacing(8)

        self.supersession_banner_label = QLabel()
        self.supersession_banner_label.setStyleSheet("color: #0D47A1; font-size: 12px; border: none; background: transparent;")
        self.supersession_banner_label.setTextFormat(Qt.RichText)
        self.supersession_banner_label.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self.supersession_banner_label.linkActivated.connect(self._on_supersession_ref_clicked)
        banner_layout.addWidget(self.supersession_banner_label)

        # Bouton overflow "… +N" — visible uniquement quand les refs sont tronquées.
        # Séparé du label pour éviter le bug d'alignement Qt (RichText + <a href>
        # active le moteur QTextDocument qui ignore Qt.AlignVCenter sur le label).
        self.supersession_overflow_btn = QPushButton()
        self.supersession_overflow_btn.setFlat(True)
        self.supersession_overflow_btn.setStyleSheet(
            "QPushButton { color: #1565C0; font-size: 12px; border: none; background: transparent; padding: 0px; }"
            "QPushButton:hover { color: #0D47A1; text-decoration: underline; }"
        )
        self.supersession_overflow_btn.setCursor(Qt.PointingHandCursor)
        self.supersession_overflow_btn.setVisible(False)
        self.supersession_overflow_btn.clicked.connect(lambda: self._show_supersession_popup())
        banner_layout.addWidget(self.supersession_overflow_btn)
        banner_layout.addStretch()

        self.supersession_bypass_btn = QPushButton()
        self.supersession_bypass_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #1565C0;
                border: 1px solid #90CAF9;
                border-radius: 3px;
                font-size: 11px;
                padding: 1px 6px;
            }
            QPushButton:hover { background-color: #90CAF9; }
        """)
        self.supersession_bypass_btn.clicked.connect(self._toggle_supersession_bypass)
        banner_layout.addWidget(self.supersession_bypass_btn)

        _sc_layout.addWidget(self.supersession_banner)

        # Bandeau équivalence (caché par défaut, fond violet clair)
        self.equivalence_banner = QWidget()
        self.equivalence_banner.setVisible(False)
        self.equivalence_banner.setStyleSheet(
            "QWidget { background-color: #F3E5F5; border: 1px solid #CE93D8; border-radius: 3px; }"
        )
        equiv_banner_layout = QHBoxLayout(self.equivalence_banner)
        equiv_banner_layout.setContentsMargins(8, 3, 8, 3)
        equiv_banner_layout.setSpacing(8)

        self.equivalence_banner_label = QLabel()
        self.equivalence_banner_label.setStyleSheet(
            "color: #6A1B9A; font-size: 12px; border: none; background: transparent;"
        )
        self.equivalence_banner_label.setTextFormat(Qt.RichText)
        self.equivalence_banner_label.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        # Pas de setAlignment : RichText + <a href> active QTextDocument qui ignore AlignVCenter.
        # Le centrage vertical est assuré par le HBoxLayout parent.
        self.equivalence_banner_label.linkActivated.connect(self._on_equivalence_ref_clicked)
        equiv_banner_layout.addWidget(self.equivalence_banner_label)

        # Bouton overflow "… +N" — visible uniquement quand les refs sont tronquées.
        # Séparé du label pour éviter le bug d'alignement Qt (même raison que supersession_overflow_btn).
        self.equivalence_overflow_btn = QPushButton()
        self.equivalence_overflow_btn.setFlat(True)
        self.equivalence_overflow_btn.setStyleSheet(
            "QPushButton { color: #6A1B9A; font-size: 12px; border: none; background: transparent; padding: 0px; }"
            "QPushButton:hover { color: #4A148C; text-decoration: underline; }"
        )
        self.equivalence_overflow_btn.setCursor(Qt.PointingHandCursor)
        self.equivalence_overflow_btn.setVisible(False)
        self.equivalence_overflow_btn.clicked.connect(lambda: self._show_equivalence_popup())
        equiv_banner_layout.addWidget(self.equivalence_overflow_btn)
        equiv_banner_layout.addStretch()

        self.equivalence_expand_btn = QPushButton()
        self.equivalence_expand_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #6A1B9A;
                border: 1px solid #CE93D8;
                border-radius: 3px;
                font-size: 11px;
                padding: 1px 6px;
            }
            QPushButton:hover { background-color: #CE93D8; }
        """)
        self.equivalence_expand_btn.clicked.connect(self._toggle_equivalence_expand)
        equiv_banner_layout.addWidget(self.equivalence_expand_btn)
        _sc_layout.addWidget(self.equivalence_banner)

        # Les suggestions Type/Marque n'ont plus de bandeau ici (v3.92.0) : elles
        # sont signalées par le bouton « Suggestions à valider (N) » de la barre
        # d'état (cf. MainWindow._rafraichir_bouton_suggestions).

        # Position par défaut (sous le tableau) : bannières puis recherche,
        # la recherche restant juste au-dessus de la navigation
        _sc_layout.addWidget(self.search_bar_widget)

        # Ajouter le conteneur recherche au layout (position par défaut : sous le tableau)
        layout.addWidget(self.search_container)

        # Boutons d'export : déplacés en bas de la colonne de droite
        # (cf. main_refactored._create_pieces_widget) pour dégager le bas du tableau.

        # Contrôles de pagination
        self._add_pagination_controls(layout)
        
        # Le bouton "Lignes à traiter" est désormais créé dans la toolbar
        # (toolbar_service), à gauche de "Nettoyer les doublons".

        # Appliquer l'état mémorisé des filtres colonnes (défaut : masqués)
        _show_filters = False
        if hasattr(self.parent_window, 'settings'):
            _show_filters = self.parent_window.settings.value("ui/show_column_filters", False, type=bool)
        self.filters_toggle_btn.blockSignals(True)
        self.filters_toggle_btn.setChecked(_show_filters)
        self.filters_toggle_btn.blockSignals(False)
        self._apply_column_filters_visibility(_show_filters)
        self._sync_filter_alignment()  # caler le bouton/filtres dès la construction

        return widget

    def _toggle_column_filters(self, checked: bool):
        """Afficher/masquer la rangée de filtres par colonne + mémoriser l'état."""
        self._apply_column_filters_visibility(checked)
        if hasattr(self.parent_window, 'settings'):
            self.parent_window.settings.setValue("ui/show_column_filters", checked)

    def _apply_column_filters_visibility(self, visible: bool):
        """Afficher/masquer les CHAMPS de filtre (le bouton entonnoir reste visible).

        La rangée `filter_widget` reste affichée en permanence (elle porte le bouton
        entonnoir qui pilote le repli) ; seuls les champs de filtre et le bouton RAZ
        apparaissent/disparaissent.
        """
        for w in getattr(self, 'filter_widgets', {}).values():
            if w is not None:
                w.setVisible(visible)
        if getattr(self, 'filter_trailing_spacer', None) is not None:
            self.filter_trailing_spacer.setVisible(visible)

        # Gestion de l'étirement : déplié → la colonne 4 prend l'étirement (elle remplit) ;
        # replié → l'étirement final prend le relais pour packer le bouton entonnoir à gauche.
        layout = getattr(self, 'filter_layout', None)
        f4 = getattr(self, 'filter_widgets', {}).get(4)
        if layout is not None:
            if f4 is not None:
                idx4 = layout.indexOf(f4)
                if idx4 >= 0:
                    layout.setStretch(idx4, 1 if visible else 0)
            ts = getattr(self, '_filter_trailing_stretch_index', -1)
            if ts >= 0:
                layout.setStretch(ts, 0 if visible else 1)

        if visible:
            # Réaligner les champs sur les colonnes au moment de l'affichage,
            # puis une 2e fois après stabilisation du layout (colonne 4 en stretch)
            self._sync_filter_alignment()
            QTimer.singleShot(0, self._sync_filter_alignment)

    def _sync_filter_alignment(self):
        """Caler le bouton entonnoir et chaque champ de filtre sur la largeur de sa colonne.

        - Bouton entonnoir = largeur de l'en-tête vertical (colonne des n° de ligne).
        - Champ i = largeur de la colonne i du tableau.
        Resynchronisé sur `sectionResized` (col. 4 en stretch bouge au redimensionnement).
        """
        if getattr(self, 'table', None) is None:
            return
        vh = self.table.verticalHeader().width()
        if getattr(self, 'filters_toggle_btn', None) is not None and vh > 0:
            self.filters_toggle_btn.setFixedWidth(vh)
        for i, w in getattr(self, 'filter_widgets', {}).items():
            if w is None or self.table.isColumnHidden(i):
                continue
            if i == 4:
                # Colonne en stretch : largeur libre (le filtre stretch via le layout),
                # sinon une largeur fixe chasserait sans fin le stretch (boucle).
                w.setMinimumWidth(0)
                w.setMaximumWidth(16777215)
                continue
            col_w = self.table.columnWidth(i)
            if col_w > 0:
                w.setFixedWidth(col_w)
        # Zone de droite = colonne figée « Pièces » + ascenseur + cadre du tableau ;
        # le bouton RAZ est centré sur la colonne (marge droite = ascenseur + cadre)
        if getattr(self, 'filter_trailing_spacer', None) is not None:
            frozen_w = getattr(self.table, '_frozen_col_width', 52) or 52
            reste = self.table.verticalScrollBar().sizeHint().width() + self.table.frameWidth()
            self.filter_trailing_spacer.setFixedWidth(frozen_w + reste)
            if getattr(self, '_raz_zone_layout', None) is not None:
                self._raz_zone_layout.setContentsMargins(0, 0, reste, 0)
        # Bouton RAZ à la hauteur des champs de filtre
        if getattr(self, 'raz_btn', None) is not None:
            hauteurs = [w.sizeHint().height() for w in getattr(self, 'filter_widgets', {}).values()
                        if w is not None]
            if hauteurs:
                self.raz_btn.setFixedHeight(min(hauteurs))
                if getattr(self, 'aide_filtres_btn', None) is not None:
                    self.aide_filtres_btn.setFixedHeight(min(hauteurs))

    def set_row_height(self, height: int):
        """Appliquer une hauteur de ligne au tableau ET à sa colonne figée.

        Les deux vues ont chacune leur en-tête vertical : sans synchronisation,
        les pastilles « Pièces » se décaleraient des lignes qu'elles décrivent.
        La hauteur minimale est abaissée d'abord, sinon Qt refuse les valeurs
        sous le minimum déduit du style (padding de l'en-tête).
        """
        views = [self.table]
        frozen = getattr(self.table, '_frozen_view', None)
        if frozen is not None:
            views.append(frozen)
        for view in views:
            vh = view.verticalHeader()
            vh.setMinimumSectionSize(min(height, vh.minimumSectionSize()))
            vh.setDefaultSectionSize(height)

    def set_search_position(self, position: str):
        """Repositionner le conteneur recherche (+ bannières) au-dessus ou sous le tableau.

        position : "top" (au-dessus du tableau) ou "bottom" (sous le tableau, défaut).
        """
        if getattr(self, 'search_container', None) is None:
            return
        layout = getattr(self, 'table_widget_layout', None)
        if layout is None:
            return
        layout.removeWidget(self.search_container)
        # Bannières toujours entre la recherche et le tableau : la barre de
        # recherche passe en tête (haut) ou en fin (bas) du conteneur
        sc_layout = self.search_container.layout()
        sc_layout.removeWidget(self.search_bar_widget)
        if position == "top":
            # Tout en haut, AU-DESSUS des filtres colonnes (qui restent juste au-dessus du tableau)
            sc_layout.insertWidget(0, self.search_bar_widget)
            layout.insertWidget(0, self.search_container)
        else:
            # Sous le tableau (position par défaut), recherche juste au-dessus de la navigation
            sc_layout.addWidget(self.search_bar_widget)
            table_idx = layout.indexOf(self.table)
            layout.insertWidget(table_idx + 1, self.search_container)
        self.search_container.setVisible(True)
    
    def connect_selection_signals(self, on_selection_changed_callback):
        """Connecter les signaux de sélection du tableau à un callback"""
        if not self.table:
            return
        # QTableView : signaux via selectionModel()
        self.table.selectionModel().selectionChanged.connect(
            lambda selected, _: on_selection_changed_callback()
        )
        self.table.selectionModel().currentChanged.connect(
            lambda current, previous: on_selection_changed_callback()
        )
    
    def build_effective_search_term(self, search_term: str = None):
        """
        Construire le terme de recherche effectif (parsing && / || + injection des
        flags de supersession/équivalence actifs sur le tableau : bypass_supersession,
        expand_predecessors, expand_equivalents).

        Centralisé ici pour que d'autres consommateurs (ex: export) reproduisent
        exactement le même périmètre de résultats que celui affiché dans le tableau.

        Une erreur remonte à l'appelant, sans valeur de repli : None voudrait dire
        « aucune recherche », donc toute la base à l'écran ou dans l'export.
        """
        # SOLUTION FINALE: Parser avec SearchService directement sans condition (UNIVERSALE)
        effective_search_term = search_term
        if search_term and isinstance(search_term, str) and hasattr(self.parent_window, 'search_service'):
            # Toujours parser avec SearchService pour uniformité && et ||
            parsed_term = self.parent_window.search_service.parse_advanced_search(search_term)
            if parsed_term:  # Si parsing réussi, utiliser le terme parsé
                effective_search_term = parsed_term

        # Injecter le flag de recherche étendue si actif (case à cocher)
        if self._extend_search_active and isinstance(effective_search_term, dict):
            effective_search_term = dict(effective_search_term)
            effective_search_term['extend_search'] = True

        # Injecter le flag bypass supersession si actif (mode "superseded")
        if self._supersession_bypass and isinstance(effective_search_term, dict):
            effective_search_term = dict(effective_search_term)
            effective_search_term['bypass_supersession'] = True

        # Injecter les références sœurs en mode "superseded" sans bypass
        # (tous les prédécesseurs de la ref courante, ex : REF_B et REF_C quand on cherche REF_A)
        if (not self._supersession_bypass
                and self._supersession_siblings
                and self._supersession_mode == 'superseded'
                and isinstance(effective_search_term, dict)):
            effective_search_term = dict(effective_search_term)
            existing = list(effective_search_term.get('expand_predecessors', []))
            for r in self._supersession_siblings:
                if r not in existing:
                    existing.append(r)
            effective_search_term['expand_predecessors'] = existing

        # Injecter les prédécesseurs si expansion active (mode "replacing")
        if self._supersession_expand and self._supersession_predecessors and isinstance(effective_search_term, dict):
            effective_search_term = dict(effective_search_term)
            effective_search_term['expand_predecessors'] = self._supersession_predecessors

        # Injecter les équivalents si expansion active
        if self._equivalence_expand and self._equivalence_group and isinstance(effective_search_term, dict):
            effective_search_term = dict(effective_search_term)
            effective_search_term['expand_equivalents'] = self._equivalence_group

        return effective_search_term

    def _noter_ecritures(self) -> None:
        """Relever le compteur d'écritures au début d'un chargement : ce qui
        s'écrit ensuite n'est peut-être pas lu par ce chargement."""
        from ..services.rafraichissement_tableau_service import compteur_ecritures
        self.ecritures_au_chargement = compteur_ecritures(self.db_manager)

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur chargement données tableau")
    def load_data(self, search_term: str = None, is_search: bool = False):
        """Charger les données dans le tableau avec pagination et filtres"""
        import time
        start_time = time.time()

        # CORRECTION: Mettre à jour current_search_term pour tous les appels load_data
        self.current_search_term = search_term
        self._noter_ecritures()

        # Nouveau contexte affiché (recherche/filtres) : les directions
        # précédemment marquées épuisées peuvent de nouveau contenir des
        # cellules vides (ex: nouveau terme de recherche moins restrictif).
        # _on_skip_empty_cell() re-marque la direction concernée juste après
        # son propre balayage complet, donc pas d'interférence avec les
        # rechargements de page qu'il déclenche lui-même en cours de route.
        self._empty_cells_search_exhausted = {'up': False, 'down': False}
        self._a_verifier_epuise = {'up': False, 'down': False}
        self._type_propose_epuise = {'up': False, 'down': False}

        # Cacher les bannières (supersession + équivalence) si aucune recherche active
        if not search_term:
            self._hide_supersession_banner()
            self._hide_equivalence_banner()
        else:
            # Nouveau terme : les réf. ajoutées par les bandeaux (anciennes réf.,
            # équivalents) appartiennent à la recherche précédente. Les oublier AVANT
            # de construire la requête, sinon une réf. sans bandeau affichait les
            # lignes de la recherche d'avant (le bandeau n'était caché qu'après le
            # remplissage, sans relance). Même terme (pagination, tri, filtres,
            # cases des bandeaux) : états conservés.
            terme = search_term.strip() if isinstance(search_term, str) else search_term
            if self._supersession_term is not None and terme != self._supersession_term:
                self._hide_supersession_banner()
            if self._equivalence_term is not None and terme != self._equivalence_term:
                self._hide_equivalence_banner()

        # Annuler tout prefetch planifié (le worker en cours finira sur sa propre connexion)
        self.prefetch_timer.stop()
        self._pending_prefetch_params = None

        # Enregistrer dans l'historique si c'est une vraie recherche (terme non vide)
        if is_search and search_term:
            self._add_to_search_history(search_term)

        # Réinitialiser le tri seulement si c'est une nouvelle recherche ET qu'on n'est pas en train de faire un tri
        # Ne pas réinitialiser si c'est un appel depuis _apply_database_sort
        if (is_search and
            search_term != getattr(self, 'previous_search_term', None) and
            not getattr(self, '_sorting_in_progress', False)):
            self.current_sort_column = -1
            self.current_sort_order = Qt.AscendingOrder
            self.previous_search_term = search_term

        # Calculer les paramètres de pagination
        if self.page_size == -1:  # "Tout" sélectionné
            limit = None
            offset = None
        else:
            limit = self.page_size
            offset = (self.current_page - 1) * self.page_size

        # Obtenir les filtres de colonnes
        column_filters = {}
        for col_idx, filter_widget in self.filter_widgets.items():
            if filter_widget is not None:  # Skip removed filters
                if isinstance(filter_widget, QComboBox):
                    filter_text = filter_widget.currentText().strip()
                else:  # QLineEdit
                    filter_text = filter_widget.text().strip()
                if filter_text:
                    column_filters[col_idx] = filter_text

        # Ajouter le filtre des lignes incomplètes si activé
        incomplete_filter = self._current_incomplete_filter()

        try:
            effective_search_term = self.build_effective_search_term(search_term)
        except Exception:
            # Tableau laissé tel quel : le dire, sinon l'ancien résultat passerait
            # pour celui de cette recherche
            if hasattr(self.parent_window, 'statusbar'):
                self.parent_window.statusbar.showMessage(
                    f"Recherche « {search_term} » impossible : le tableau n'a pas été actualisé",
                    Config.SEARCH_STATUS_MESSAGE_TIMEOUT)
            raise
        ids_epingles = self._ids_epingles_pour(search_term, column_filters, incomplete_filter)
        self._filtres_dernier_chargement = dict(column_filters)

        # Compter le total avec le terme unifié
        self.total_rows = self.db_manager.count_data(effective_search_term, column_filters,
                                                     incomplete_filter=incomplete_filter,
                                                     ids_epingles=ids_epingles)

        if self.page_size == -1:  # Mode "Tout"
            self.total_pages = 1
            self.current_page = 1
        else:
            self.total_pages = max(1, (self.total_rows + self.page_size - 1) // self.page_size)
            if self.current_page > self.total_pages:
                self.current_page = self.total_pages

        # Convertir l'enum Qt en string attendue par db_manager ("ASC"/"DESC")
        sort_order_str = "ASC" if self.current_sort_order == Qt.AscendingOrder else "DESC"

        # Charger les données — vérifier le cache de préchargement d'abord
        cache_key = (str(effective_search_term), str(column_filters), limit, offset,
                     self.current_sort_column, sort_order_str, incomplete_filter,
                     tuple(ids_epingles))
        if cache_key in self.prefetch_cache:
            records = self.prefetch_cache.pop(cache_key)
            app_logger.debug(f"[Prefetch] Cache HIT page {self.current_page} ({len(records)} lignes)")
        else:
            records = self.db_manager.load_data(effective_search_term, column_filters, limit, offset,
                                               self.current_sort_column, sort_order_str, incomplete_filter,
                                               ids_epingles=ids_epingles)

        # Lignes épinglées teintées (avant le remplissage, qui repeint tout)
        modele = getattr(self, 'model', None)
        if modele is not None and hasattr(modele, 'set_ids_epingles'):
            modele.set_ids_epingles(ids_epingles)

        # Remplir le tableau
        if self.total_rows > 1000:
            self.parent_window.table_fill_service.fill_table_chunked(self.table, records, None, search_term)
        else:
            self.parent_window.table_fill_service.fill_table_standard(self.table, records, None, search_term)

        # Informer l'utilisateur si la recherche a remonté via une chaîne de supersession
        if is_search and search_term and isinstance(search_term, str):
            self._check_supersession_banner(search_term.strip())

        # Mettre à jour les contrôles de pagination
        self._update_pagination_controls()

        if is_search:
            self._show_search_result_message(search_term)

        # Mettre à jour les indicateurs de tri pour s'assurer qu'ils sont corrects
        self._update_sort_indicators()

        # Initialiser les valeurs précédentes pour le tracking des modifications
        if hasattr(self.parent_window, '_init_previous_values'):
            self.parent_window._init_previous_values()

        # Planifier le préchargement de la page suivante (100ms après le rendu)
        if self.page_size != -1 and self.current_page < self.total_pages:
            next_offset = self.current_page * self.page_size
            self._pending_prefetch_params = (
                effective_search_term, column_filters, limit, next_offset,
                self.current_sort_column, sort_order_str, incomplete_filter,  # sort_order_str = "ASC"/"DESC"
                tuple(ids_epingles)
            )
            self.prefetch_timer.start(100)
        else:
            self._pending_prefetch_params = None
            self.prefetch_timer.stop()

        # Panneau pièces : vider si aucune ligne sélectionnée après chargement
        # (couvre : 0 résultat, RAZ colonne, nouvelle recherche, tri — dans tous ces cas
        #  la sélection est perdue et le panneau ne doit pas afficher les vieilles pièces)
        if self.table.currentRow() < 0 and hasattr(self.parent_window, 'pieces_panel_service'):
            self.parent_window.pieces_panel_service.update_pieces_panel()

        # Recherche sans résultat : proposer de créer l'appareil cherché
        self._maj_action_tableau_vide()

        # Performance logging
        elapsed = time.time() - start_time
        app_logger.debug(f"Table loaded: {len(records) if 'records' in locals() else 0} records in {elapsed:.3f}s")

    def _show_search_result_message(self, search_term):
        """Barre d'état : total RÉEL de la recherche, une fois le tableau rempli.

        Appelé après _check_supersession_banner, qui relance le chargement avec
        les références ajoutées (anciennes réf., chaîne, équivalents) : total_rows
        est alors celui affiché sous le tableau, pas celui du terme seul.
        """
        if not hasattr(self.parent_window, 'statusbar'):
            return
        if not (search_term and str(search_term).strip()):
            # Recherche effacée : retirer « Recherche avancée : '…' »
            self.parent_window.statusbar.clearMessage()
            return
        precisions = []
        if self._supersession_mode == 'superseded' and not self._supersession_bypass:
            precisions.append("chaîne complète")
        elif (self._supersession_mode == 'replacing' and self._supersession_expand
              and self._supersession_predecessors):
            precisions.append("anciennes réf. incluses")
        if self._equivalence_expand and self._equivalence_group:
            precisions.append("équivalents inclus")
        suffixe = f" ({', '.join(precisions)})" if precisions else ""
        total = f"{self.total_rows:,}".replace(",", "\u202f")  # espace fine, comme le compteur
        resultats = "résultat" if self.total_rows <= 1 else "résultats"
        self.parent_window.statusbar.showMessage(
            f"Recherche terminée : {total} {resultats}{suffixe}",
            Config.SEARCH_STATUS_MESSAGE_TIMEOUT
        )

    @handle_database_operation_errors(return_value=None, log_prefix="Erreur démarrage load_data_async")
    def load_data_async(self, search_term: str = None, is_search: bool = False):
        """Version asynchrone de load_data() - Phase 2c

        ATTENTION: Même logique que load_data() mais avec requête DB en arrière-plan
        pour éviter le gel de l'UI. Résultats identiques garantis.
        """
        import time
        start_time = time.time()

        # Empêcher les requêtes multiples simultanées, mais NE PAS abandonner la
        # demande : on mémorise la dernière (coalescing) pour la rejouer dès que le
        # worker courant se termine. Sinon, une recherche tapée pendant qu'une
        # requête tourne encore était silencieusement perdue → le tableau gardait
        # les anciens résultats (notamment « aucun résultat » jamais affiché).
        if self.loading_in_progress:
            self._pending_async_request = (search_term, is_search)
            app_logger.debug("Requête async déjà en cours — demande mise en attente (coalescing)")
            return

        # IDENTIQUE à load_data() - même logique de préparation
        self.current_search_term = search_term
        self._noter_ecritures()

        # Réinitialiser le tri pour nouvelle recherche (même logique)
        if (is_search and
            search_term != getattr(self, 'previous_search_term', None) and
            not getattr(self, '_sorting_in_progress', False)):
            self.current_sort_column = -1
            self.current_sort_order = Qt.AscendingOrder
            self.previous_search_term = search_term

        # Calculer pagination (même logique)
        if self.page_size == -1:
            limit = None
            offset = None
        else:
            limit = self.page_size
            offset = (self.current_page - 1) * self.page_size

        # Obtenir filtres colonnes (même logique)
        column_filters = {}
        for col_idx, filter_widget in self.filter_widgets.items():
            if filter_widget is not None:
                if isinstance(filter_widget, QComboBox):
                    filter_text = filter_widget.currentText().strip()
                else:
                    filter_text = filter_widget.text().strip()
                if filter_text:
                    column_filters[col_idx] = filter_text

        # Filtre de la barre d'état (même logique)
        incomplete_filter = self._current_incomplete_filter()
        ids_epingles = self._ids_epingles_pour(search_term, column_filters, incomplete_filter)
        self._filtres_dernier_chargement = dict(column_filters)
        modele = getattr(self, 'model', None)
        if modele is not None and hasattr(modele, 'set_ids_epingles'):
            modele.set_ids_epingles(ids_epingles)

        # DIFFÉRENCE: Nettoyer thread précédent s'il existe
        if self.query_worker is not None:
            self.query_worker.quit()
            self.query_worker.wait()
            self.query_worker = None

        # Créer et configurer le worker thread
        sort_order_str_async = "ASC" if self.current_sort_order == Qt.AscendingOrder else "DESC"
        self.query_worker = DatabaseQueryWorker(
            self.db_manager,
            search_term,
            column_filters,
            limit,
            offset,
            self.current_sort_column,
            sort_order_str_async,
            incomplete_filter,
            ids_epingles
        )

        # Connecter les signaux
        self.query_worker.data_loaded.connect(self._on_async_data_loaded)
        self.query_worker.error_occurred.connect(self._on_async_error)

        # Marquer comme en cours et démarrer
        self.loading_in_progress = True

        # Optionnel: Indicateur visuel de chargement
        if hasattr(self.parent_window, 'statusbar'):
            self.parent_window.statusbar.showMessage("Chargement des données…")

        self.query_worker.start()

        # Log de performance pour comparaison
        prep_time = (time.time() - start_time) * 1000
        app_logger.debug(f"load_data_async préparé en {prep_time:.1f}ms (worker démarré)")

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur _on_async_data_loaded")
    def _on_async_data_loaded(self, records):
        """Callback quand les données async sont chargées"""
        # IDENTIQUE à load_data() - même logique de remplissage
        if records is None:
            records = []

        # Compter total pour pagination (même logique que sync)
        if not hasattr(self, '_counting_in_progress'):
            # Utiliser count_data avec fallback sur len(records) si échec
            count_result = self.db_manager.count_data(
                self.current_search_term,
                self.filter_widgets,
                self._current_incomplete_filter(),
                ids_epingles=list(getattr(self, '_ids_epingles', ()))
            )
            self.total_rows = count_result if count_result is not None else len(records)

        # Calculer pagination (même logique)
        if self.page_size == -1:
            self.total_pages = 1
            self.current_page = 1
        else:
            self.total_pages = max(1, (self.total_rows + self.page_size - 1) // self.page_size)
            if self.current_page > self.total_pages:
                self.current_page = self.total_pages

        # Remplir tableau (même logique que sync)
        if self.total_rows > 1000:
            self.parent_window.table_fill_service.fill_table_chunked(self.table, records, None, self.current_search_term)
        else:
            self.parent_window.table_fill_service.fill_table_standard(self.table, records, None, self.current_search_term)

        # Mettre à jour contrôles (même logique)
        self._update_pagination_controls()
        self._update_sort_indicators()

        # Init valeurs précédentes (même logique)
        if hasattr(self.parent_window, '_init_previous_values'):
            self.parent_window._init_previous_values()

        # Panneau pièces : vider si aucune ligne sélectionnée (même logique que load_data)
        if self.table.currentRow() < 0 and hasattr(self.parent_window, 'pieces_panel_service'):
            self.parent_window.pieces_panel_service.update_pieces_panel()

        self._maj_action_tableau_vide()

        # Nettoyer et finaliser
        self.loading_in_progress = False
        if hasattr(self.parent_window, 'statusbar'):
            self.parent_window.statusbar.showMessage(f"{len(records)} lignes chargées", Config.STATUS_MESSAGE_TIMEOUT)

        app_logger.debug(f"load_data_async terminé: {len(records)} résultats")

        # Rejouer la dernière demande mise en attente pendant ce chargement (coalescing)
        self._drain_pending_async_request()

    def _drain_pending_async_request(self):
        """Relance la dernière recherche async mise en attente pendant qu'une autre
        tournait. Garantit que la DERNIÈRE demande de l'utilisateur gagne toujours,
        sans relancer les requêtes intermédiaires (une seule en attente à la fois)."""
        pending = getattr(self, '_pending_async_request', None)
        if pending is not None:
            self._pending_async_request = None
            search_term, is_search = pending
            self.load_data_async(search_term, is_search)

    def _on_async_error(self, error_msg):
        """Callback en cas d'erreur async"""
        app_logger.error(f"Erreur requête async: {error_msg}")
        self.loading_in_progress = False
        self.table.setRowCount(0)
        if hasattr(self.parent_window, 'statusbar'):
            self.parent_window.statusbar.showMessage(f"Erreur DB : {error_msg}", Config.STATUS_MESSAGE_TIMEOUT)

        # Rejouer la dernière demande mise en attente même après une erreur, sinon
        # l'UI resterait bloquée sur l'ancien contenu jusqu'au prochain rafraîchissement.
        self._drain_pending_async_request()

    @handle_table_operations_errors(log_prefix="Erreur application visibilité colonnes")
    def _apply_column_visibility(self):
        """Appliquer les colonnes choisies par l'utilisateur (Affichage → Colonnes),
        ou celles par défaut si la fenêtre n'en a pas de mémorisées"""
        choisies = getattr(self.parent_window, 'visible_columns', None) or {}
        for col_config in Config.COLUMN_CONFIG:
            col_idx = col_config["index"]
            is_visible = choisies.get(col_idx, col_config["visible"])
            if col_idx < self.table.columnCount():
                if is_visible:
                    self.table.showColumn(col_idx)
                else:
                    self.table.hideColumn(col_idx)
    
    @handle_table_operations_errors(log_prefix="Erreur définition largeurs par défaut")
    def _set_default_column_widths(self):
        """Définir les largeurs par défaut des colonnes"""
        # Largeurs optimisées selon les préférences utilisateur
        # Basé sur les ajustements manuels : 2025-09-01 09:01:21
        default_widths = {
            0: 120,  # Type
            1: 155,  # Fabricant (124 coupait « Arthur-Martin-Electrolux »)
            2: 150,  # Référence Modèle
            3: 175,  # Référence Commerciale
            4: 120,  # Autre Référence
            5: 100,  # Catégorie (peut être cachée)
            6: 200,  # Notes (peut être cachée)
            7: 60,   # Nb Pièces (en-tête « Pièces », cf. AppareilsTableModel.headerData)
        }

        # Appliquer les largeurs
        for col_index, width in default_widths.items():
            if col_index < self.table.columnCount():
                self.table.setColumnWidth(col_index, width)
    
    @handle_table_operations_errors(log_prefix="Erreur gestionnaire clic en-tête")
    def _on_header_click(self, logical_index: int):
        """Gestionnaire de clic sur les en-têtes pour le tri"""
        if self.current_sort_column == logical_index:
            # Inverser l'ordre si même colonne
            self.current_sort_order = Qt.DescendingOrder if self.current_sort_order == Qt.AscendingOrder else Qt.AscendingOrder
        else:
            # Nouvelle colonne, ordre croissant par défaut
            self.current_sort_column = logical_index
            self.current_sort_order = Qt.AscendingOrder

        self._apply_database_sort()
    
    @handle_database_operation_errors(return_value=None, log_prefix="Erreur application tri base de données")
    def _apply_database_sort(self):
        """Appliquer le tri au niveau de la base de données"""
        # Marquer qu'un tri est en cours pour éviter la réinitialisation
        self._sorting_in_progress = True

        try:
            # Retrier ce qui est affiché : current_search_term est le terme des
            # résultats à l'écran (une frappe pas encore lancée relancera de
            # toute façon une recherche qui remet le tri à zéro).
            # Passer par load_data (is_search=False) pour conserver toutes les injections :
            # bypass_supersession, expand_predecessors (sœurs), expand_equivalents.
            # current_sort_column / current_sort_order sont déjà mis à jour par _on_header_click.
            self.load_data(self.current_search_term, is_search=False)
            self._update_sort_indicators()
        finally:
            # Nettoyer le flag de tri en cours
            self._sorting_in_progress = False

    @handle_table_operations_errors(log_prefix="Erreur mise à jour indicateurs tri")
    def _update_sort_indicators(self):
        """Mettre à jour les indicateurs visuels de tri"""
        if self.current_sort_column >= 0:
            self.table.horizontalHeader().setSortIndicator(
                self.current_sort_column, self.current_sort_order
            )

    # === Gestion des mises à jour de la colonne Nb Pièces ===
    
    def find_row_by_db_id(self, db_id: int) -> Optional[int]:
        """Trouver le numéro de ligne correspondant à un ID d'appareil"""
        return self.pieces_count_service.find_row_by_db_id(self.table, db_id)
    
    def update_pieces_count_for_rows(self, rows: set):
        """Mettre à jour la colonne Nb Pièces pour les lignes spécifiées"""
        self.pieces_count_service.update_pieces_count_for_rows(self.table, rows)

    def refresh_pieces_count_column(self):
        """Rafraîchir la colonne Nb Pièces pour toutes les lignes visibles"""
        self.pieces_count_service.refresh_entire_pieces_column(self.table)
    
    def get_pieces_count_summary(self):
        """Obtenir un résumé du comptage des pièces dans le tableau"""
        return self.pieces_count_service.get_pieces_count_summary(self.table)
    
    def _add_pagination_controls(self, layout: QVBoxLayout):
        """Ajouter les contrôles de pagination.

        Trois zones dans une grille (compteur | navigation | lignes par page) :
        les deux colonnes extérieures ont le même poids, donc la navigation reste
        réellement centrée quelle que soit la longueur du compteur. Aucun widget
        n'est jamais masqué : sur une seule page, la navigation est grisée par
        NavigationService — la géométrie de la barre ne bouge pas.
        """
        from PyQt5.QtWidgets import QGridLayout
        import qtawesome as _qta_nav
        pagination_widget = QWidget()
        self.pagination_widget = pagination_widget
        pagination_layout = QGridLayout(pagination_widget)
        pagination_layout.setContentsMargins(4, 2, 4, 0)
        pagination_layout.setColumnStretch(0, 1)
        pagination_layout.setColumnStretch(2, 1)

        # Zone gauche : compteur de lignes
        self.size_label = QLabel(self._format_row_count(self.total_rows))
        pagination_layout.addWidget(self.size_label, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)

        # Zone centrale : navigation  ⏮ ◀ Page [n] / N ▶ ⏭
        nav_widget = QWidget()
        nav_layout = QHBoxLayout(nav_widget)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)

        # Style unique pour les 4 boutons de navigation, avec règle :disabled
        # pour une désactivation cohérente (une seule page → tout grisé).
        _btn_style = StyleManager.SECONDARY_COMPACT_BUTTON   # rôle Compact

        def _nav_button(icon_name: str, tooltip: str) -> QPushButton:
            btn = QPushButton()
            btn.setIcon(_qta_nav.icon(icon_name, color='#555555', color_disabled='#c4c8cc'))
            btn.setToolTip(tooltip)
            btn.setStyleSheet(_btn_style)
            nav_layout.addWidget(btn)
            return btn

        # Navigation gérée par NavigationService (clics + état activé/grisé)
        self.first_button = _nav_button('fa5s.angle-double-left', "Première page")
        self.prev_button = _nav_button('fa5s.angle-left', "Page précédente")

        # Saut de page direct : "Page [champ éditable] / N"
        self.page_text_label = QLabel("Page")
        nav_layout.addWidget(self.page_text_label)
        self.page_input = QLineEdit("1")
        self.page_input.setFixedWidth(48)
        self.page_input.setAlignment(Qt.AlignCenter)
        self.page_input.setToolTip("Saisir un numéro de page puis Entrée")
        self.page_input.setStyleSheet(
            "QLineEdit { padding: 2px; font-size: 11px; border: 1px solid #bdbdbd;"
            " border-radius: 3px; } QLineEdit:focus { border: 1px solid #0d6efd; }"
            " QLineEdit:disabled { color: #adb5bd; border-color: #dee2e6; }"
        )
        nav_layout.addWidget(self.page_input)
        self.page_total_label = QLabel("/ 1")
        # Largeur réservée pour « / 99999 » : le total ne pousse plus les boutons
        self.page_total_label.setMinimumWidth(
            self.page_total_label.fontMetrics().horizontalAdvance("/ 99999") + 4
        )
        nav_layout.addWidget(self.page_total_label)
        # page_label conservé à None (remplacé par page_input + page_total_label)
        self.page_label = None

        self.next_button = _nav_button('fa5s.angle-right', "Page suivante")
        self.last_button = _nav_button('fa5s.angle-double-right', "Dernière page")

        pagination_layout.addWidget(nav_widget, 0, 1, Qt.AlignCenter)

        # Les boutons de saut vers la ligne incomplète précédente/suivante sont
        # dans la toolbar, autour de « Lignes à traiter » (cf. toolbar_service) ;
        # ils sont branchés ici par set_incomplete_nav_buttons().

        # Zone droite : sélecteur taille de page
        size_widget = QWidget()
        size_layout = QHBoxLayout(size_widget)
        size_layout.setContentsMargins(0, 0, 0, 0)
        size_layout.setSpacing(6)
        size_label = QLabel("Lignes par page")
        size_layout.addWidget(size_label)
        
        self.page_size_combo = QComboBox()
        self.page_size_combo.addItems(["100", "250", "500", "1000", "2000", "Tout"])
        self.page_size_combo.setCurrentText(str(UIConfig.DEFAULT_PAGE_SIZE))
        self.page_size_combo.setStyleSheet("""
            QComboBox {
                border: 1px solid #bdbdbd;
                border-radius: 3px;
                padding: 2px 4px 2px 8px;
                background-color: white;
                color: #333333;
                min-width: 65px;
            }
            QComboBox:hover {
                border-color: #0d6efd;
            }
            QComboBox:focus {
                border-color: #0d6efd;
                outline: none;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
            QComboBox::down-arrow {
                width: 8px;
                height: 8px;
            }
        """)
        # Style du dropdown appliqué directement sur la view (plus fiable sur macOS)
        self.page_size_combo.view().setStyleSheet("""
            QAbstractItemView {
                background-color: white;
                border: 1px solid #bdbdbd;
                outline: none;
            }
            QAbstractItemView::item {
                background-color: white;
                color: #333333;
                padding: 4px 12px;
                min-height: 20px;
            }
            QAbstractItemView::item:hover {
                background-color: #eeeeee;
                color: #333333;
            }
            QAbstractItemView::item:selected {
                background-color: #e0e0e0;
                color: #333333;
            }
        """)
        # Changement de taille géré par NavigationService
        size_layout.addWidget(self.page_size_combo)
        pagination_layout.addWidget(size_widget, 0, 2, Qt.AlignRight | Qt.AlignVCenter)

        layout.addWidget(pagination_widget)
    
    @staticmethod
    def _format_row_count(count: int) -> str:
        """« 690 418 lignes » : milliers séparés par une espace fine insécable."""
        return f"{count:,} {'ligne' if count <= 1 else 'lignes'}".replace(",", "\u202f")

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur mise à jour pagination")
    def _update_pagination_controls(self):
        """Mettre à jour les contrôles de pagination"""
        # Champ de saut de page + total (remplace l'ancien page_label)
        if getattr(self, 'page_input', None) is not None:
            blocked = self.page_input.blockSignals(True)
            self.page_input.setText(str(self.current_page))
            self.page_input.blockSignals(blocked)
        if getattr(self, 'page_total_label', None) is not None:
            self.page_total_label.setText(f"/ {self.total_pages}")
        if self.size_label:
            self.size_label.setText(self._format_row_count(self.total_rows))

        # Une seule page : on grise au lieu de masquer (géométrie stable). Les
        # 4 boutons sont gérés par NavigationService ; le champ de page ici.
        single_page = self.total_pages <= 1
        for w in (getattr(self, 'page_input', None), getattr(self, 'page_text_label', None),
                  getattr(self, 'page_total_label', None)):
            if w is not None:
                w.setEnabled(not single_page)

        # Nouveau contexte affiché : réévaluer les flèches « ligne incomplète »
        # (sauf pendant leur propre balayage de pages, qui conclut lui-même).
        if not getattr(self, '_incomplete_scan_in_progress', False):
            self._update_empty_cell_buttons_state()
            self._update_a_verifier_buttons_state()
            self._update_type_propose_buttons_state()

        # Synchroniser avec NavigationService si disponible
        if self.navigation_service:
            self.navigation_service.update_total_rows(self.total_rows)
    
    def _next_page(self):
        """Aller à la page suivante"""
        if self.current_page < self.total_pages:
            self.current_page += 1
            # Utiliser le terme de recherche persistant pour pagination
            search_term = getattr(self, 'current_search_term', None)
            self.load_data(search_term)
    
    def _apply_column_filter(self, column: int, text: str):
        """Appliquer un filtre sur une colonne avec debounce de 400ms"""
        self.pending_column_filter = (column, text)
        self.column_filter_timer.stop()
        self.column_filter_timer.start(400)  # 400ms de délai
    
    def _perform_delayed_column_filter(self):
        """Exécuter le filtrage de colonne après le délai de debounce"""
        if hasattr(self, 'pending_column_filter') and self.pending_column_filter:
            column, text = self.pending_column_filter
            
            # Effectuer le filtrage réel - utiliser terme persistant
            search_term = getattr(self, 'current_search_term', None)
            self.load_data(search_term)
            
            # Nettoyer
            self.pending_column_filter = None
    
    @handle_database_operation_errors(return_value=[], log_prefix="Erreur liste filtre colonne")
    def _valeurs_filtre_colonne(self, column: int) -> List[str]:
        """Toutes les valeurs distinctes de la colonne Type (0) ou Marque (1).

        Volumétrie mesurée : ~40 types, ~500 marques ; la requête parcourt l'index
        couvrant de la colonne (6 ms pour les types, ~40 ms pour les marques).
        """
        db_field = "type" if column == 0 else "manufacturer"
        results = self.db_manager.valeurs_distinctes_colonne(db_field)
        return [row[0] for row in results if row[0]]
    
    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur nettoyage filtres colonnes")
    def clear_column_filters(self):
        """Nettoyer tous les filtres de colonnes"""
        for col_idx, filter_widget in self.filter_widgets.items():
            if filter_widget is not None:  # Skip removed filters
                try:
                    filter_widget.blockSignals(True)
                    if isinstance(filter_widget, QComboBox):
                        filter_widget.setCurrentText("")
                    else:  # QLineEdit
                        filter_widget.clear()
                    filter_widget.blockSignals(False)
                except RuntimeError:
                    # Le widget a été supprimé, on le retire de la liste
                    self.filter_widgets[col_idx] = None
    
    @handle_table_operations_errors(log_prefix="Erreur récupération ID base de données")
    def get_db_id_from_row(self, row: int) -> int:
        """Récupérer l'ID de base de données d'une ligne"""
        item = self.table.item(row, 0)
        if item:
            return item.data(Qt.UserRole) or -1
        return -1
    
    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur RAZ filtres colonne")
    def _afficher_aide_filtres(self, checked=False):
        """Fenêtre surgissante de la syntaxe des filtres, sous le bouton « ? ».

        Qt.Popup : se ferme au clic n'importe où ailleurs ou sur Échap.
        Calée sur le bord droit du bouton (il est au bord droit de la fenêtre)
        et remontée au-dessus s'il n'y a pas la place dessous.
        """
        btn = getattr(self, 'aide_filtres_btn', None)
        if btn is None:
            return
        popup = QFrame(btn.window(), Qt.Popup | Qt.FramelessWindowHint)
        popup.setObjectName("aideFiltres")
        popup.setAttribute(Qt.WA_DeleteOnClose)
        popup.setStyleSheet(StyleManager.POPUP_AIDE_FILTRES)
        contenu = QVBoxLayout(popup)
        contenu.setContentsMargins(12, 10, 12, 10)
        texte = QLabel(AIDE_FILTRE_COLONNE)
        texte.setTextFormat(Qt.RichText)
        contenu.addWidget(texte)
        popup.adjustSize()

        bas_droite = btn.mapToGlobal(QPoint(btn.width(), btn.height() + 2))
        x = bas_droite.x() - popup.width()
        y = bas_droite.y()
        ecran = btn.screen().availableGeometry() if hasattr(btn, 'screen') else None
        if ecran is not None:
            if y + popup.height() > ecran.bottom():
                y = btn.mapToGlobal(QPoint(0, 0)).y() - popup.height() - 2
            x = max(ecran.left(), x)
            y = max(ecran.top(), y)
        popup.move(x, y)
        popup.show()
        self._popup_aide_filtres = popup

    def _clear_all_column_filters(self, checked=False):
        """Vider tous les filtres par colonne et recharger les données (bouton ✕,
        Échap). Les champs vidés clignotent et la barre d'état les nomme."""
        from .raz_filtres import (
            faire_clignoter, message_filtres_retires, vider_filtres_colonne)
        # Signaux bloqués dans vider_filtres_colonne : un seul rechargement
        libelles, widgets = vider_filtres_colonne(self)
        self.load_data(self.current_search_term, is_search=bool(self.current_search_term))
        if libelles:
            faire_clignoter(widgets)
            barre = getattr(self.parent_window, 'statusbar', None)
            if barre is not None:
                barre.showMessage(message_filtres_retires(libelles, self.total_rows or 0),
                                  Config.SEARCH_STATUS_MESSAGE_TIMEOUT)

    
    def _perform_delayed_search(self):
        """Effectuer la recherche après le délai"""
        if self.pending_search_term is not None:
            search_term = self.pending_search_term if self.pending_search_term else None
            # STOCKER le terme pour la pagination AVANT de le remettre à None
            self.current_search_term = search_term
            self.load_data(search_term, is_search=bool(search_term))
            
            # Mettre à jour l'état des boutons d'export via le parent
            if hasattr(self.parent_window, '_update_export_buttons_state'):
                # Passer le terme original pour l'évaluation des boutons d'export
                self.parent_window._update_export_buttons_state(search_term)
            
            self.pending_search_term = None

    def _execute_prefetch(self):
        """Lancer le préchargement de la page suivante en arrière-plan"""
        if not self._pending_prefetch_params:
            return
        # Ne pas lancer si un prefetch est déjà en cours
        if self.prefetch_worker and self.prefetch_worker.isRunning():
            return

        (effective_search_term, column_filters, limit, next_offset, sort_col, sort_order,
         incomplete_filter, ids_epingles) = self._pending_prefetch_params
        # sort_order est déjà une string "ASC"/"DESC" (stocké ainsi dans _pending_prefetch_params)
        cache_key = (str(effective_search_term), str(column_filters), limit, next_offset,
                     sort_col, sort_order, incomplete_filter, ids_epingles)

        if cache_key in self.prefetch_cache:
            return  # Déjà en cache, rien à faire

        # Utiliser une connexion SQLite dédiée au prefetch pour éviter tout partage
        # avec le thread principal (db_manager.conn) → plus de freeze, plus de lock
        if self._prefetch_db_manager is None:
            from ..data.database_manager import DatabaseManager
            self._prefetch_db_manager = DatabaseManager()

        self.prefetch_worker = DatabaseQueryWorker(
            self._prefetch_db_manager, effective_search_term, column_filters,
            limit, next_offset, sort_col, sort_order, incomplete_filter, ids_epingles
        )
        self.prefetch_worker.data_loaded.connect(
            lambda records, key=cache_key: self._on_prefetch_done(records, key)
        )
        self.prefetch_worker.start()
        app_logger.debug(f"[Prefetch] Démarré pour offset={next_offset}")

    def _on_prefetch_done(self, records: list, cache_key: tuple):
        """Stocker les données préchargées dans le cache (max 5 entrées)"""
        if len(self.prefetch_cache) >= 5:
            # Supprimer l'entrée la plus ancienne
            oldest = next(iter(self.prefetch_cache))
            del self.prefetch_cache[oldest]
        self.prefetch_cache[cache_key] = records
        app_logger.debug(f"[Prefetch] Stocké: {len(records)} lignes (cache size={len(self.prefetch_cache)})")

    def _check_supersession_banner(self, term: str):
        """
        Afficher le bandeau selon le rôle du terme dans la chaîne de supersession.

        Mode "superseded" : term est une ancienne réf. → chaîne forward affichée.
        Mode "replacing"  : term est une réf. courante qui remplace d'autres → prédécesseurs affichés.
        """
        if not hasattr(self, 'supersession_banner'):
            return
        if not term or '||' in term or '&&' in term:
            self._hide_supersession_banner()
            return
        try:
            # Cas A : term est une ancienne réf. (chaîne forward > 1 élément)
            chain = self.db_manager.get_supersession_chain(term)
            if len(chain) > 1:
                ref_current = chain[-1]
                all_preds = self.db_manager.get_all_predecessors(ref_current)
                siblings = [r for r in all_preds if r != term]
                siblings_are_new = siblings and set(siblings) != set(self._supersession_siblings)
                self._supersession_mode = 'superseded'
                self._supersession_term = term
                self._supersession_chain = chain
                self._supersession_predecessors = []
                self._supersession_siblings = siblings
                self._update_supersession_banner()
                self.supersession_banner.setVisible(True)
                equiv_is_new = self._check_equivalence_banner(term)
                # Les sœurs sont calculées APRÈS le premier chargement → relancer la requête
                # is_search=False pour ne pas rappeler _check_supersession_banner (évite boucle infinie)
                if siblings_are_new or equiv_is_new:
                    self.load_data(self.current_search_term, is_search=False)
                    # Rafraîchir la bannière après le fill_table (le layout connaît maintenant la vraie largeur)
                    self._update_supersession_banner()
                    self.supersession_banner.updateGeometry()
                return

            # Cas B : term est une réf. courante qui remplace d'autres
            predecessors = self.db_manager.get_all_predecessors(term)
            if predecessors:
                is_new_term = term != self._supersession_term
                self._supersession_mode = 'replacing'
                self._supersession_term = term
                self._supersession_chain = []
                self._supersession_predecessors = predecessors
                if is_new_term:
                    # Par défaut, une nouvelle recherche inclut les appareils des prédécesseurs
                    self._supersession_expand = True
                self._update_supersession_banner()
                self.supersession_banner.setVisible(True)
                equiv_is_new = self._check_equivalence_banner(term)
                if is_new_term or equiv_is_new:
                    # Le 1er chargement a eu lieu sans expansion (flag pas encore connu) → relancer
                    self.load_data(self.current_search_term, is_search=False)
                    self._update_supersession_banner()
                return

            self._hide_supersession_banner()
            if self._check_equivalence_banner(term):
                # 1er chargement sans expansion (flag pas encore connu) → relancer
                self.load_data(self.current_search_term, is_search=False)
                self._update_equivalence_banner()
        except Exception as exc:
            app_logger.warning(f"Bandeaux remplacement/équivalence masqués après erreur : {exc}")
            self._hide_supersession_banner()
            self._hide_equivalence_banner()

    def _hide_supersession_banner(self):
        """Cacher le bandeau et réinitialiser tous les états de supersession."""
        self._supersession_bypass = False
        self._supersession_expand = False
        self._supersession_mode = ''
        self._supersession_term = None
        self._supersession_chain = []
        self._supersession_predecessors = []
        self._supersession_siblings = []
        if hasattr(self, 'supersession_banner'):
            self.supersession_banner.setVisible(False)

    # ── Suggestions Type/Marque par similarité ──────────────────────────────
    def set_similarity_suggestions(self, suggestions_by_db_id):
        """Installe les suggestions calculées (après import) dans le modèle et
        met à jour le compteur. {db_id: [candidat_dict, ...]}."""
        if self.model is not None and hasattr(self.model, 'set_pending_suggestions'):
            self.model.set_pending_suggestions(suggestions_by_db_id or {})
            self._update_similarity_indicator()

    def clear_similarity_suggestion(self, db_id):
        """Dissipe l'indicateur d'une ligne (acceptée / ignorée) et rafraîchit le compteur."""
        if self.model is not None and hasattr(self.model, 'clear_suggestion'):
            self.model.clear_suggestion(db_id)
            self._update_similarity_indicator()

    def _on_suggestion_icon_clicked(self, index, suggestions):
        """Relais du clic sur l'icône de suggestion (depuis SuggestionCellDelegate)
        vers la fenêtre principale : application directe si 1 candidat, chooser sinon."""
        if hasattr(self.parent_window, '_resolve_suggestion_inline'):
            self.parent_window._resolve_suggestion_inline(index, suggestions)

    def _on_verify_icon_clicked(self, index):
        """Relais du clic sur la coche d'une cellule auto-complétée : marque
        l'appareil comme vérifié (même chemin que le clic droit)."""
        db_id = self.model.get_db_id(index.row()) if self.model else None
        if db_id is not None and hasattr(self.parent_window, '_marquer_lignes_verifiees'):
            self.parent_window._marquer_lignes_verifiees([db_id], origine="clic sur la coche")

    def _update_similarity_indicator(self):
        """Relaie le nombre de suggestions en attente au bouton « Suggestions à
        valider (N) » de la barre d'état (absent tant qu'elle n'est pas créée)."""
        rafraichir = getattr(self.parent_window, '_rafraichir_bouton_suggestions', None)
        if rafraichir is not None:
            rafraichir()

    def _on_supersession_ref_clicked(self, ref: str):
        """Déclencher une nouvelle recherche en cliquant sur une référence dans la bannière."""
        if hasattr(self.parent_window, 'search_input'):
            self.parent_window.search_input.setText(ref)

    def _on_equivalence_ref_clicked(self, ref: str):
        """Déclencher une nouvelle recherche en cliquant sur une référence dans la bannière équivalence."""
        if hasattr(self.parent_window, 'search_input'):
            self.parent_window.search_input.setText(ref)

    @staticmethod
    def _make_linked_refs(refs: list, max_inline: int = 3, link_color: str = '#5D4037') -> tuple:
        """Tronque une liste de refs en enveloppant les refs visibles en liens HTML.

        Retourne (html_inline, tooltip_plain) :
        - html_inline  : refs inline avec <a href>, tronquées si > max_inline
        - tooltip_plain : liste complète en texte brut si tronquée, sinon ""
        """
        if not refs:
            return "", ""
        style = f'color:{link_color};text-decoration:underline;'
        full_plain = ", ".join(refs)
        shown = refs[:max_inline]
        linked = ", ".join(
            f'<a href="{_html.escape(r, quote=True)}" style="{style}">{_html.escape(r)}</a>'
            for r in shown
        )
        if len(refs) > max_inline:
            return f"{linked}  … +{len(refs) - max_inline}", full_plain
        return linked, ""

    def _update_supersession_banner(self):
        """Mettre à jour le texte et le bouton du bandeau selon le mode et l'état."""
        if not hasattr(self, 'supersession_banner_label'):
            return
        term = self._supersession_term or ''

        def _t(html: str) -> str:
            """Supprime les marges de bloc de QTextDocument pour éviter le décalage vertical."""
            return f"<p style='margin:0;padding:0;'>{html}</p>"

        def _link_chain(chain):
            """Chaîne de supersession avec chaque ref cliquable, séparée par →"""
            style = 'color:#5D4037;text-decoration:underline;'
            return " → ".join(
                f'<a href="{_html.escape(r, quote=True)}" style="{style}">{_html.escape(r)}</a>'
                for r in chain
            )

        if self._supersession_mode == 'superseded':
            chain = self._supersession_chain
            if self._supersession_bypass:
                self.supersession_banner_label.setText(_t(
                    f"▲ Résultats pour '{_html.escape(term)}' uniquement (ancienne réf.)"
                ))
                self.supersession_overflow_btn.setVisible(False)
                self.supersession_bypass_btn.setText("Voir toute la chaîne →")
            else:
                chain_html = _link_chain(chain)
                sibs = getattr(self, '_supersession_siblings', [])
                if sibs:
                    sibs_disp, sibs_tip = self._make_linked_refs(sibs)
                    prefix = f"▲ Ancienne réf. : {chain_html} (courante) — ainsi que : "
                    if sibs_tip:
                        base_disp, overflow = sibs_disp.rsplit('… +', 1)
                        self.supersession_banner_label.setText(_t(prefix + base_disp))
                        self.supersession_overflow_btn.setText(f"… +{overflow}")
                        self.supersession_overflow_btn.setToolTip(sibs_tip)
                        self.supersession_overflow_btn.setVisible(True)
                    else:
                        self.supersession_banner_label.setText(_t(prefix + sibs_disp))
                        self.supersession_overflow_btn.setVisible(False)
                else:
                    self.supersession_banner_label.setText(_t(
                        f"▲ Ancienne réf. : {chain_html} (courante)"
                    ))
                    self.supersession_overflow_btn.setVisible(False)
                self.supersession_banner_label.setToolTip("")
                self.supersession_bypass_btn.setText(f"Voir uniquement '{term}'")

        elif self._supersession_mode == 'replacing':
            preds = self._supersession_predecessors
            preds_disp, preds_tip = self._make_linked_refs(preds)
            if self._supersession_expand:
                prefix = f"▲ Résultats étendus — '{_html.escape(term)}' remplace : "
                self.supersession_bypass_btn.setText(f"Voir uniquement '{term}'")
            else:
                prefix = f"▲ '{_html.escape(term)}' remplace : "
                self.supersession_bypass_btn.setText("Voir aussi les appareils des réfs remplacées")
            if preds_tip:
                base_disp, overflow = preds_disp.rsplit('… +', 1)
                self.supersession_banner_label.setText(_t(prefix + base_disp))
                self.supersession_overflow_btn.setText(f"… +{overflow}")
                self.supersession_overflow_btn.setToolTip(preds_tip)
                self.supersession_overflow_btn.setVisible(True)
            else:
                self.supersession_banner_label.setText(_t(prefix + preds_disp))
                self.supersession_overflow_btn.setVisible(False)
            self.supersession_banner_label.setToolTip("")

    def _toggle_extend_search(self, checked: bool):
        """Basculer entre recherche exacte (défaut) et recherche étendue (LIKE substring)."""
        self._extend_search_active = checked
        self.load_data(self.current_search_term, is_search=True)

    # ── Navigation cellule vide (Type/Fabricant) ────────────────────────────

    def _current_incomplete_filter(self):
        """Filtre de la barre d'état actif, sous la forme passée aux requêtes
        (paramètre `incomplete_filter`) : True (« Lignes à traiter »), un
        FiltreTraitement (suggestions, auto-complétés, types proposés) ou False.
        Source : le service de tri/filtrage s'il existe, sinon l'attribut
        historique de la fenêtre."""
        service = getattr(self.parent_window, 'sorting_filtering_service', None)
        if service:
            genre = getattr(service, 'filtre_actif', None)
            if genre is not None and not isinstance(genre, str):
                # Service sans filtre_actif (simulé) : API historique
                return service.incomplete_filter_active
            return self._valeur_filtre(genre)
        return getattr(self.parent_window, 'show_incomplete_only', False)

    def _valeur_filtre(self, genre):
        """Valeur de `incomplete_filter` pour le filtre `genre`. Suggestions et
        types proposés : identifiants relus dans le modèle à chaque chargement
        (ceux qu'on vient de valider sortent du filtre)."""
        if genre is None:
            return False
        if genre == INCOMPLETES:
            return True
        model = getattr(self, 'model', None)
        if genre == SUGGESTIONS:
            ids = model.ids_suggestions_en_attente() if model is not None else ()
            return FiltreTraitement(SUGGESTIONS, tuple(sorted(ids)))
        if genre == TYPES_PROPOSES:
            ids = model.ids_propositions_type() if model is not None else ()
            return FiltreTraitement(TYPES_PROPOSES, tuple(sorted(ids)))
        return FiltreTraitement(genre)

    def _filtre_incompletes_actif(self) -> bool:
        """Le filtre actif est-il « Lignes à traiter » (incomplètes) ?"""
        return genre_du_filtre(self._current_incomplete_filter()) == INCOMPLETES

    def _live_column_filters(self) -> dict:
        """Filtres de colonne actuellement saisis (même logique que load_data),
        utilisés pour que la vérification d'existence de cellule vide respecte
        exactement le même périmètre que ce qui est affiché à l'écran."""
        column_filters = {}
        for col_idx, filter_widget in self.filter_widgets.items():
            if filter_widget is not None:
                filter_text = (filter_widget.currentText() if isinstance(filter_widget, QComboBox)
                                else filter_widget.text()).strip()
                if filter_text:
                    column_filters[col_idx] = filter_text
        return column_filters

    # ── Appareil ajouté pendant une recherche ────────────────────────────────

    @staticmethod
    def _contexte_affichage(search_term, column_filters, incomplete_filter) -> tuple:
        """Ce que l'utilisateur a demandé à voir : terme saisi, filtres de colonne,
        filtre « Lignes à traiter ». Le tri, la page et les cases des bandeaux
        (anciennes réf., équivalents) n'en font pas partie."""
        terme = search_term.strip() if isinstance(search_term, str) else (search_term or '')
        # Genre du filtre, pas sa valeur : valider une suggestion change la liste
        # d'identifiants du filtre, pas ce que l'utilisateur a demandé à voir
        return (str(terme), tuple(sorted((column_filters or {}).items())),
                genre_du_filtre(incomplete_filter))

    def _ids_epingles_pour(self, search_term, column_filters, incomplete_filter) -> list:
        """Appareils épinglés valables pour ce chargement. Ils ne valent que pour
        le contexte où ils ont été ajoutés : un changement de recherche ou de
        filtre les oublie ; un tri, une page ou un rechargement les garde."""
        ids = getattr(self, '_ids_epingles', None)
        if ids and (self._contexte_affichage(search_term, column_filters, incomplete_filter)
                    != getattr(self, '_contexte_epinglage', None)):
            ids = []
        if not ids:
            self._ids_epingles, self._contexte_epinglage = [], None
            return []
        return list(ids)

    def afficher_appareil_ajoute(self, device_id: int) -> Optional[int]:
        """Afficher un appareil qui vient d'être créé, quelle que soit la recherche
        en cours : il est épinglé en tête de la page 1 (teinte pêche), le tableau
        rechargé sans toucher à la recherche, aux filtres ni au tri, et le curseur
        placé sur sa cellule Type. Retourne sa ligne, ou None.

        Plusieurs ajouts de suite dans la même recherche s'empilent (le plus
        récent en haut)."""
        incompletes = self._current_incomplete_filter()
        contexte = self._contexte_affichage(self.current_search_term,
                                            self._live_column_filters(), incompletes)
        if contexte != getattr(self, '_contexte_epinglage', None):
            self._ids_epingles = []
        if device_id not in self._ids_epingles:
            self._ids_epingles.append(device_id)
        self._contexte_epinglage = contexte

        self._goto_page_preserving_context(1)

        row = self.model.find_row_by_db_id(device_id) if self.model is not None else None
        if row is None:
            return None
        self._focus_cell(row, 0)

        recherche_active = bool(contexte[0] or contexte[1] or incompletes)
        if recherche_active and hasattr(self.parent_window, 'statusbar'):
            self.parent_window.statusbar.showMessage(
                "Appareil ajouté en tête du tableau, affiché malgré la recherche en cours",
                Config.STATUS_MESSAGE_TIMEOUT)
        return row

    # Colonnes de référence reprises des filtres : Réf. modèle, commerciale, autre
    _COLONNES_REFERENCE = (2, 3, 4)

    def valeurs_pour_nouvel_appareil(self) -> dict:
        """{colonne: valeur} à reprendre des filtres pour un appareil créé depuis
        une recherche restée sans résultat (« il n'existe pas encore »).

        Vide si le tableau affiche des lignes, si les filtres saisis ne sont pas
        ceux du dernier chargement (saisie en cours, pas encore appliquée) ou si
        aucune référence n'est cherchée. Une référence n'est reprise que si elle
        désigne une seule valeur (ni joker, ni « | », ni « ! ») ; Type et Marque
        seulement s'ils correspondent exactement (sans casse) à une valeur de la
        base, sous son orthographe — « bos » ne crée pas la marque « bos ».
        """
        if getattr(self, 'total_rows', 0):
            return {}
        filtres = self._live_column_filters()
        if filtres != getattr(self, '_filtres_dernier_chargement', None):
            return {}
        valeurs = {}
        for col, texte in filtres.items():
            valeur = valeur_litterale(texte)
            if not valeur:
                continue
            if col in self._COLONNES_REFERENCE:
                valeurs[col] = valeur
            elif col in (0, 1):
                connues = {v.casefold(): v for v in (self._valeurs_filtre_colonne(col) or [])}
                if valeur.casefold() in connues:
                    valeurs[col] = connues[valeur.casefold()]
        if not any(col in valeurs for col in self._COLONNES_REFERENCE):
            return {}
        return valeurs

    def _maj_action_tableau_vide(self):
        """Bouton « Créer l'appareil « réf. » » sous « Aucun résultat », quand la
        recherche porte sur une référence qui n'existe pas encore."""
        vue = getattr(self, 'table', None)
        if vue is None or not hasattr(vue, 'definir_action_si_vide'):
            return
        try:
            valeurs = self.valeurs_pour_nouvel_appareil()
        except Exception as e:  # jamais bloquant pour l'affichage du tableau
            app_logger.warning(f"Action « Créer l'appareil » indisponible : {e}")
            valeurs = {}
        terme = self.current_search_term
        recherche_pieces = bool(terme.strip() if isinstance(terme, str) else terme)
        reference = next((valeurs[c] for c in self._COLONNES_REFERENCE if c in valeurs), None)
        # Proposé seulement si l'appareil n'existe pas, quels que soient les autres
        # filtres ou la pièce cherchée (qui peuvent seuls vider le tableau).
        if reference and self._appareil_existe(reference):
            reference = None
        libelle = f"Créer l'appareil « {reference} »" if reference else None
        vue.definir_action_si_vide(libelle, self._creer_appareil_depuis_recherche)
        if hasattr(vue, 'definir_filtres_si_vide'):
            vue.definir_filtres_si_vide(self._texte_filtres_actifs() if recherche_pieces else '')

    def _appareil_existe(self, reference: str) -> bool:
        """Un appareil porte-t-il exactement cette référence (modèle, commerciale
        ou autre), sans casse, tous filtres et recherche confondus ? En cas
        d'échec de la requête : False (le bouton reste proposé, comme avant)."""
        try:
            lignes = self.db_manager.execute_custom_query(
                "SELECT 1 FROM appareils WHERE ref_modele = ? COLLATE NOCASE "
                "OR commercial_ref = ? COLLATE NOCASE OR other_ref = ? COLLATE NOCASE LIMIT 1",
                [reference, reference, reference])
            return bool(lignes)
        except Exception as e:
            app_logger.warning(f"Existence de l'appareil « {reference} » non vérifiée : {e}")
            return False

    def _texte_filtres_actifs(self) -> str:
        """« Référence modèle = C689755 ; Fabricant = Bosch » — filtres de colonne
        saisis, pour expliquer un « Aucun résultat » en recherche par pièce."""
        try:
            entetes = Config.UI_HEADERS
            return " ; ".join(
                f"{entetes[col] if col < len(entetes) else col} = {texte}"
                for col, texte in sorted(self._live_column_filters().items()))
        except Exception as e:  # jamais bloquant pour l'affichage du tableau
            app_logger.warning(f"Texte des filtres actifs indisponible : {e}")
            return ''

    def _creer_appareil_depuis_recherche(self):
        """Clic sur « Créer l'appareil » : même chemin que Cmd+N."""
        ajouter = getattr(self.parent_window, '_add_new_row', None)
        if ajouter is not None:
            ajouter()

    def set_incomplete_nav_buttons(self, up_btn, down_btn):
        """Brancher les flèches « ligne incomplète précédente/suivante », créées
        dans la toolbar autour de « Lignes à traiter » (cf. toolbar_service)."""
        self.skip_empty_up_btn = up_btn
        self.skip_empty_down_btn = down_btn
        up_btn.clicked.connect(lambda: self._on_skip_empty_cell('up'))
        down_btn.clicked.connect(lambda: self._on_skip_empty_cell('down'))
        # État initial : posé au premier load_data (via _update_pagination_controls) —
        # la toolbar est construite avant le tableau, ses filtres n'existent pas encore.

    def set_a_verifier_nav_buttons(self, up_btn, down_btn):
        """Brancher les flèches « ligne auto-complétée précédente/suivante »,
        créées dans la barre d'état autour de « Auto-complétés à vérifier »."""
        self.a_verifier_up_btn = up_btn
        self.a_verifier_down_btn = down_btn
        up_btn.clicked.connect(lambda: self._sauter_vers('a_verifier', 'up'))
        down_btn.clicked.connect(lambda: self._sauter_vers('a_verifier', 'down'))
        self._update_a_verifier_buttons_state()

    def on_autocompletes_changed(self):
        """La liste des auto-complétés à vérifier a été relue (import, validation,
        saisie…) : oublier l'épuisement mémorisé et réévaluer les flèches."""
        self._a_verifier_epuise = {'up': False, 'down': False}
        self._update_a_verifier_buttons_state()

    def set_type_propose_nav_buttons(self, up_btn, down_btn):
        """Brancher les flèches « type proposé précédent/suivant », créées dans
        la barre d'état autour de « Types proposés (N) » (lot 4)."""
        self.type_propose_up_btn = up_btn
        self.type_propose_down_btn = down_btn
        up_btn.clicked.connect(lambda: self._sauter_vers('type_propose', 'up'))
        down_btn.clicked.connect(lambda: self._sauter_vers('type_propose', 'down'))
        self._update_type_propose_buttons_state()

    def on_propositions_type_changed(self):
        """La liste des types proposés a été relue (calcul, acceptation, refus) :
        oublier l'épuisement mémorisé et réévaluer les flèches."""
        self._type_propose_epuise = {'up': False, 'down': False}
        self._update_type_propose_buttons_state()

    def _update_type_propose_buttons_state(self):
        """Même règle que les flèches « à vérifier » : la liste est en mémoire
        (modèle), pas de comptage SQL à chaque page."""
        if getattr(self, 'type_propose_up_btn', None) is None:
            return
        model = getattr(self, 'model', None)
        actif = (model is not None and hasattr(model, 'a_des_propositions_type')
                 and model.a_des_propositions_type()
                 and not self._filtre_incompletes_actif())
        epuise = getattr(self, '_type_propose_epuise', {'up': False, 'down': False})
        self.type_propose_up_btn.setEnabled(actif and not epuise['up'])
        self.type_propose_down_btn.setEnabled(actif and not epuise['down'])

    def _update_a_verifier_buttons_state(self):
        """Grise/dégrise les flèches « à vérifier ». Pas de requête de comptage à
        chaque page : la liste des auto-complétés est déjà en mémoire (modèle).
        S'ils sont tous hors du périmètre filtré, le premier clic dans chaque
        direction ne trouve rien et grise la flèche. Le filtre « Lignes à
        traiter » les exclut par construction (Type et Fabricant remplis)."""
        if getattr(self, 'a_verifier_up_btn', None) is None:
            return
        model = getattr(self, 'model', None)
        actif = (model is not None and model.a_des_autocompletes()
                 and not self._filtre_incompletes_actif())
        epuise = getattr(self, '_a_verifier_epuise', {'up': False, 'down': False})
        self.a_verifier_up_btn.setEnabled(actif and not epuise['up'])
        self.a_verifier_down_btn.setEnabled(actif and not epuise['down'])

    def on_incomplete_count_changed(self, _count: int = 0):
        """Le nombre de lignes incomplètes a changé (cellule vidée ou complétée,
        import…) : réévaluer les flèches tout de suite, sans attendre le prochain
        chargement de page. Sans cela, des flèches qui apparaissent (0 → 1)
        restaient grisées jusqu'au chargement suivant. L'épuisement mémorisé
        est oublié : une ligne apparue peut se trouver dans n'importe quelle
        direction."""
        self._empty_cells_search_exhausted = {'up': False, 'down': False}
        self._update_empty_cell_buttons_state()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur état des flèches")
    def _update_empty_cell_buttons_state(self):
        """Grise/dégrise les flèches selon l'existence d'au moins une ligne
        incomplète dans le périmètre courant (recherche/filtres actifs) et
        l'épuisement éventuel de chaque direction (mémorisé par le dernier
        balayage complet de _on_skip_empty_cell, remis à zéro à chaque nouveau
        contexte affiché — voir load_data()). Indépendant de la colonne sous le
        focus : réévalué à chaque affichage de page, pas à chaque clic de cellule."""
        if getattr(self, 'skip_empty_up_btn', None) is None:
            return

        effective_search_term = self.build_effective_search_term(self.current_search_term)
        has_incomplete = self.db_manager.count_data(
            effective_search_term, self._live_column_filters(), incomplete_filter=True,
            ids_epingles=list(getattr(self, '_ids_epingles', ()))
        ) > 0

        self.skip_empty_up_btn.setEnabled(has_incomplete and not self._empty_cells_search_exhausted['up'])
        self.skip_empty_down_btn.setEnabled(has_incomplete and not self._empty_cells_search_exhausted['down'])

    def _goto_page_preserving_context(self, page: int):
        """Change de page en gardant tri/recherche/filtres, via le chemin
        canonique NavigationService.go_to_page() quand disponible : ce service
        maintient son propre current_page interne, relu ensuite par
        _update_pagination_controls() pour l'affichage (champ de page, boutons
        «/») — muter self.current_page puis appeler load_data() directement
        désynchronise cet affichage du current_page réel."""
        if self.navigation_service:
            self.navigation_service.go_to_page(page)
        else:
            self.current_page = page
            self.load_data(self.current_search_term)

    # Critères de navigation : ce que les flèches ▲/▼ cherchent. Les noms
    # d'attributs/méthodes sont résolus à l'appel (getattr) : les tests peuvent
    # remplacer chacun d'eux.
    _CRITERES_NAV = {
        'incomplete': {
            'boutons': ('skip_empty_up_btn', 'skip_empty_down_btn'),
            'epuisement': '_empty_cells_search_exhausted',
            'reevaluer': '_update_empty_cell_buttons_state',
            'ligne_page': 'find_incomplete_row',
            'position_sql': 'find_incomplete_position',
            'libelle': 'ligne incomplète',
        },
        'a_verifier': {
            'boutons': ('a_verifier_up_btn', 'a_verifier_down_btn'),
            'epuisement': '_a_verifier_epuise',
            'reevaluer': '_update_a_verifier_buttons_state',
            'ligne_page': 'find_a_verifier_row',
            'position_sql': 'find_a_verifier_position',
            'libelle': 'ligne à vérifier',
        },
        'type_propose': {
            'boutons': ('type_propose_up_btn', 'type_propose_down_btn'),
            'epuisement': '_type_propose_epuise',
            'reevaluer': '_update_type_propose_buttons_state',
            'ligne_page': 'find_type_propose_row',
            'position_sql': 'find_type_propose_position',
            'libelle': 'type proposé',
        },
    }

    def _epuisement(self, critere: str) -> dict:
        nom = self._CRITERES_NAV[critere]['epuisement']
        if not hasattr(self, nom):
            setattr(self, nom, {'up': False, 'down': False})
        return getattr(self, nom)

    def _reevaluer_fleches(self, critere: str):
        getattr(self, self._CRITERES_NAV[critere]['reevaluer'])()

    def _ligne_dans_la_page(self, critere: str, row: int, direction: str):
        return getattr(self.model, self._CRITERES_NAV[critere]['ligne_page'])(row, direction)

    def skip_to_incomplete_row(self, direction: str):
        """Point d'entrée des raccourcis ⌥⌘↑ / ⌥⌘↓ : même effet qu'un clic sur
        la flèche correspondante, et rien si elle est grisée (direction épuisée
        ou aucune ligne incomplète dans le périmètre)."""
        self.skip_to_row('incomplete', direction)

    def skip_to_row(self, critere: str, direction: str):
        """Raccourci clavier d'un critère : même effet qu'un clic sur la flèche,
        et rien si elle est grisée ou masquée."""
        up_attr, down_attr = self._CRITERES_NAV[critere]['boutons']
        btn = getattr(self, up_attr if direction == 'up' else down_attr, None)
        if btn is not None and btn.isEnabled() and btn.isVisible():
            if critere == 'incomplete':
                self._on_skip_empty_cell(direction)
            else:
                self._sauter_vers(critere, direction)

    def _critere_actif(self, critere: str, direction: str) -> bool:
        """La flèche du critère dans cette direction est visible et active."""
        up_attr, down_attr = self._CRITERES_NAV[critere]['boutons']
        btn = getattr(self, up_attr if direction == 'up' else down_attr, None)
        return btn is not None and btn.isEnabled() and btn.isVisible()

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur saut de ligne à traiter")
    def aller_ligne_a_traiter(self, direction: str):
        """Cmd+G / Cmd+Maj+G : ligne à traiter la plus proche, tous types confondus
        (incomplète, auto-complétée, type proposé). Seuls comptent les types dont la
        flèche est active ; les flèches de chaque type restent inchangées.

        Page affichée d'abord (la plus proche l'emporte), sinon la position SQL de
        chaque type au-delà de la page : le saut se fait alors par _sauter_vers du
        type le plus proche (même chemin, même repli page par page)."""
        if not self.model:
            return
        criteres = [c for c in self._CRITERES_NAV if self._critere_actif(c, direction)]
        if criteres:
            row = self.table.currentIndex().row()
            if row < 0:
                row = -1 if direction == 'down' else self.model.loaded_record_count()
            trouves = [t for t in (self._ligne_dans_la_page(c, row, direction) for c in criteres)
                       if t is not None]
            if trouves:
                cible = (min if direction == 'down' else max)(trouves, key=lambda t: t[0])
                self._focus_cell(*cible)
                return
            if self.page_size != -1 and self.total_pages > 1:
                positions, en_echec = {}, []
                for critere in criteres:
                    try:
                        position = self._find_position_beyond_page(critere, direction)
                    except Exception as e:
                        app_logger.warning(f"Ligne à traiter : position {critere} impossible ({e})")
                        en_echec.append(critere)
                        continue
                    if position is not None:
                        positions[critere] = position
                if positions:
                    choix = (min if direction == 'down' else max)(positions, key=positions.get)
                    self._sauter_vers(choix, direction)
                    return
                if en_echec:
                    self._sauter_vers(en_echec[0], direction)
                    return
        message = ("Plus de ligne à traiter vers le bas" if direction == 'down'
                   else "Plus de ligne à traiter vers le haut")
        barre = getattr(self.parent_window, 'statusbar', None)
        if barre is not None:
            barre.showMessage(message, 4000)

    def _on_skip_empty_cell(self, direction: str):
        """Sauter vers la prochaine/précédente ligne incomplète (Type ou
        Fabricant vide) — voir _sauter_vers."""
        self._sauter_vers('incomplete', direction)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur saut de ligne")
    def _sauter_vers(self, critere: str, direction: str):
        """Sauter vers la prochaine/précédente ligne du critère (« incomplete » :
        Type ou Fabricant vide ; « a_verifier » : auto-complétée non vérifiée),
        quelle que soit la colonne sous le focus, et placer le curseur sur la
        cellule concernée. Le contexte courant (tri, recherche, filtres) est
        conservé : la ligne cible apparaît avec son environnement.

        1. Page affichée d'abord : cas le plus fréquent, aucune requête.
        2. Sinon une requête SQL donne la position de la cible dans l'ordre de
           l'écran → un seul chargement de page.
        3. Repli sur le parcours page par page si la requête n'est pas possible
           (tri « Nb pièces ») ou échoue.
        """
        if not self.model:
            return

        start_index = self.table.currentIndex()
        row = start_index.row()
        if row < 0:
            # Aucune sélection : ▼ part du haut de la page, ▲ part du bas
            row = -1 if direction == 'down' else self.model.loaded_record_count()

        # 1. Page affichée
        found = self._ligne_dans_la_page(critere, row, direction)
        if found is not None:
            self._focus_cell(*found)
            return

        if self.page_size != -1 and self.total_pages > 1:
            # 2. Position SQL au-delà de la page affichée
            try:
                position = self._find_position_beyond_page(critere, direction)
            except Exception as e:
                app_logger.warning(f"Saut {self._CRITERES_NAV[critere]['libelle']} : requête "
                                   f"de position impossible ({e}), repli sur le parcours des pages")
                self._scan_pages_for(critere, direction, start_index)
                return
            if position is not None:
                self._goto_page_preserving_context(position // self.page_size + 1)
                target_row = position % self.page_size
                # Recherche locale autour du rang visé (et non sélection aveugle) :
                # si une écriture a eu lieu entre-temps, on retombe sur la ligne
                # cible la plus proche dans la bonne direction.
                found = (self._ligne_dans_la_page(critere, target_row - 1, 'down') if direction == 'down'
                         else self._ligne_dans_la_page(critere, target_row + 1, 'up'))
                if found is not None:
                    self._focus_cell(*found)
                # Changement de page : load_data a remis à zéro l'épuisement
                # des deux directions → refléter ce nouvel état une seule fois.
                self._reevaluer_fleches(critere)
                return

        # Rien dans cette direction, sans avoir quitté la page : la flèche se grise
        # silencieusement, sans interrompre l'utilisateur au milieu d'une série
        # de complétions.
        self._epuisement(critere)[direction] = True
        self._reevaluer_fleches(critere)

    def _focus_cell(self, row: int, col: int):
        """Sélectionner une cellule de la page (révélée au
        besoin par le virtual scroll) et donner le focus au tableau."""
        self.model.reveal_row(row)
        target_index = self.model.index(row, col)
        self.table.setCurrentIndex(target_index)
        self.table.scrollTo(target_index)
        self.table.setFocus()

    def _find_position_beyond_page(self, critere: str, direction: str) -> Optional[int]:
        """Position globale de la prochaine ligne du critère après la fin (▼) ou
        avant le début (▲) de la page affichée, avec exactement les paramètres
        de load_data (terme effectif, filtres, tri, filtre « Lignes à traiter »)."""
        page_start = (self.current_page - 1) * self.page_size
        from_position = (page_start + self.model.loaded_record_count() - 1
                         if direction == 'down' else page_start)
        sort_order_str = "ASC" if self.current_sort_order == Qt.AscendingOrder else "DESC"
        requete = getattr(self.db_manager, self._CRITERES_NAV[critere]['position_sql'])
        return requete(
            self.build_effective_search_term(self.current_search_term),
            self._live_column_filters(),
            self.current_sort_column, sort_order_str,
            self._current_incomplete_filter(),
            from_position, direction,
            ids_epingles=list(getattr(self, '_ids_epingles', ())),
        )

    def _scan_pages_for(self, critere: str, direction: str, start_index):
        """Repli : parcourir les pages une à une (tri « Nb pièces », ou requête
        de position en échec). La page affichée a déjà été examinée."""
        start_page = self.current_page
        start_cell = (start_index.row(), start_index.column()) if start_index.isValid() else None
        max_pages_to_scan = max(self.total_pages, 1)
        scanned_pages = 0

        self._incomplete_scan_in_progress = True
        try:
            while scanned_pages < max_pages_to_scan:
                # Page suivante/précédente, avec exactement les mêmes tri/recherche/filtres.
                if direction == 'down':
                    if self.page_size == -1 or self.current_page >= self.total_pages:
                        break
                    self._goto_page_preserving_context(self.current_page + 1)
                    row = -1  # recherche à partir de juste avant la 1ère ligne
                else:
                    if self.page_size == -1 or self.current_page <= 1:
                        break
                    self._goto_page_preserving_context(self.current_page - 1)
                    row = self.model.loaded_record_count()  # juste après la dernière ligne
                scanned_pages += 1

                found = self._ligne_dans_la_page(critere, row, direction)
                if found is not None:
                    self._focus_cell(*found)
                    self._incomplete_scan_in_progress = False
                    # load_data a remis à zéro l'épuisement des deux directions
                    self._reevaluer_fleches(critere)
                    return

            # Rien trouvé : revenir là où l'utilisateur était, au lieu de le
            # laisser sur la dernière (ou première) page traversée, sans sélection.
            if self.current_page != start_page:
                self._goto_page_preserving_context(start_page)
                if start_cell is not None:
                    self._focus_cell(*start_cell)
        finally:
            self._incomplete_scan_in_progress = False

        # Balayage complet sans résultat : mémoriser l'épuisement de cette
        # direction (après le retour, que load_data aurait sinon effacé).
        self._epuisement(critere)[direction] = True
        self._reevaluer_fleches(critere)

    def _toggle_supersession_bypass(self):
        """Basculer l'état du bouton selon le mode actif."""
        if self._supersession_mode == 'superseded':
            self._supersession_bypass = not self._supersession_bypass
        elif self._supersession_mode == 'replacing':
            self._supersession_expand = not self._supersession_expand
        self._update_supersession_banner()
        self.load_data(self.current_search_term, is_search=True)

    # ── Bannière d'équivalence ───────────────────────────────────────────────

    def _check_equivalence_banner(self, term: str) -> bool:
        """
        Afficher le bandeau équivalence si le terme appartient à un groupe.
        Retourne True si l'expansion par défaut vient d'être (re)activée pour un
        nouveau groupe — signal pour l'appelant qu'un rechargement est nécessaire.
        """
        if not hasattr(self, 'equivalence_banner'):
            return False
        if not term or '||' in term or '&&' in term:
            self._hide_equivalence_banner()
            return False
        try:
            equivalents = self.db_manager.get_equivalents(term)
            # Affichage : sans les réfs déjà montrées par la chaîne de succession.
            # Groupe réduit à la seule famille du terme → rien à montrer : bandeau caché.
            display = (self.db_manager.get_equivalents_hors_chaine(term)
                       if equivalents else [])
            if display:
                group_is_new = set(equivalents) != set(self._equivalence_group)
                self._equivalence_term = term
                self._equivalence_group = equivalents
                self._equivalence_display = display
                if group_is_new:
                    # Par défaut, une nouvelle recherche inclut les appareils des équivalents
                    self._equivalence_expand = True
                self._update_equivalence_banner()
                self.equivalence_banner.setVisible(True)
                return group_is_new
            else:
                self._hide_equivalence_banner()
                return False
        except Exception as exc:
            app_logger.warning(f"Bandeau d'équivalence masqué après erreur : {exc}")
            self._hide_equivalence_banner()
            return False

    def _hide_equivalence_banner(self):
        """Cacher le bandeau équivalence et réinitialiser l'état."""
        self._equivalence_expand = False
        self._equivalence_term = None
        self._equivalence_group = []
        self._equivalence_display = []
        if hasattr(self, 'equivalence_banner'):
            self.equivalence_banner.setVisible(False)

    def _update_equivalence_banner(self):
        """Mettre à jour le texte du bandeau équivalence."""
        if not hasattr(self, 'equivalence_banner_label'):
            return
        term = self._equivalence_term or ''
        equivs_disp, equivs_tip = self._make_linked_refs(self._equivalence_display, link_color='#6A1B9A')
        if self._equivalence_expand:
            prefix = f"≡ Résultats étendus — '{_html.escape(term)}' · équivalents inclus : "
            self.equivalence_expand_btn.setText(f"Voir uniquement '{term}'")
        else:
            prefix = f"≡ '{_html.escape(term)}' a des équivalents : "
            self.equivalence_expand_btn.setText("Voir aussi les appareils des équivalents")
        if equivs_tip:
            base_disp, overflow = equivs_disp.rsplit('… +', 1)
            self.equivalence_banner_label.setText(prefix + base_disp)
            self.equivalence_overflow_btn.setText(f"… +{overflow}")
            self.equivalence_overflow_btn.setToolTip(equivs_tip)
            self.equivalence_overflow_btn.setVisible(True)
        else:
            self.equivalence_banner_label.setText(prefix + equivs_disp)
            self.equivalence_overflow_btn.setVisible(False)
        self.equivalence_banner_label.setToolTip("")

    def _toggle_equivalence_expand(self):
        """Basculer l'inclusion des équivalents dans la recherche."""
        self._equivalence_expand = not self._equivalence_expand
        self._update_equivalence_banner()
        self.load_data(self.current_search_term, is_search=True)

    def _show_supersession_popup(self):
        """Popup de synthèse des relations pour le terme courant (bannière supersession)."""
        term = self._supersession_term or ''
        if not term:
            return
        chain = self._supersession_chain or []
        preds = self._supersession_predecessors or []
        equivs = self._equivalence_display if self._equivalence_term == term else []
        status_info = {
            'status':      'superseded' if self._supersession_mode == 'superseded' else 'replacing',
            'ref_new':     chain[-1] if chain and self._supersession_mode == 'superseded' else None,
            'refs_old':    ', '.join(preds) if preds else None,
            'is_obsolete': False,
            'equivalents': ', '.join(equivs) if equivs else None,
        }
        parent_widget = getattr(self, 'main_window', None)
        self._active_popup = PieceRelationsPopup(term, status_info, parent_widget)
        self._active_popup.show_at_cursor()

    def _show_equivalence_popup(self):
        """Popup de synthèse des relations pour le terme courant (bannière équivalence)."""
        term = self._equivalence_term or ''
        if not term:
            return
        equivs = self._equivalence_display or []
        preds  = self._supersession_predecessors if self._supersession_term == term else []
        status_info = {
            'status':      'replacing' if preds else 'current',
            'ref_new':     None,
            'refs_old':    ', '.join(preds) if preds else None,
            'is_obsolete': False,
            'equivalents': ', '.join(equivs) if equivs else None,
        }
        parent_widget = getattr(self, 'main_window', None)
        self._active_popup = PieceRelationsPopup(term, status_info, parent_widget)
        self._active_popup.show_at_cursor()

    def _add_to_search_history(self, term: str):
        """Ajouter un terme à l'historique des recherches (max 10, FIFO, sans doublons)"""
        if not term or not term.strip():
            return
        term = term.strip()
        # Retirer les doublons existants (comparaison insensible à la casse)
        self.search_history = [h for h in self.search_history if h.lower() != term.lower()]
        # Insérer en tête (plus récent en premier)
        self.search_history.insert(0, term)
        # Limiter à 10 entrées
        self.search_history = self.search_history[:10]
        # Activer le bouton historique
        if self.history_btn:
            self.history_btn.setEnabled(True)

    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur affichage historique recherche")
    def _show_search_history(self, checked=False):
        """Afficher le menu déroulant de l'historique des recherches"""
        if not self.search_history:
            return

        def _reprendre(terme):
            champ = getattr(self.parent_window, 'search_input', None) or self.advanced_search_input
            if champ:
                champ.setText(terme)
                champ.setFocus()

        ouvrir_menu(self.history_btn,
                    [[Entree(abreger(terme, 60), lambda t=terme: _reprendre(t))
                      for terme in self.search_history]],
                    self.history_btn.mapToGlobal(QPoint(0, self.history_btn.height())))

    def _toggle_incomplete_filter(self, checked: bool):
        """Basculer le filtre pour afficher seulement les lignes incomplètes"""
        if hasattr(self.parent_window, 'show_incomplete_only'):
            self.parent_window.show_incomplete_only = checked
            
            # Recharger les données avec le filtre - garder la recherche actuelle
            current_search = getattr(self.parent_window, 'search_input', None)
            search_term = current_search.text() if current_search else None
            
            self.load_data(search_term, is_search=bool(search_term and search_term.strip()))
            self._update_incomplete_button_visibility()
    
    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur mise à jour visibilité bouton incomplètes")
    def _update_incomplete_button_visibility(self):
        """Mettre à jour la visibilité du bouton incomplètes selon les données"""
        from ..core.config import pluralize

        incomplete_count = self.db_manager.count_incomplete_devices() if hasattr(self.db_manager, 'count_incomplete_devices') else 0
        show_incomplete_only = getattr(self.parent_window, 'show_incomplete_only', False)

        if hasattr(self, 'incomplete_filter_btn'):
            if incomplete_count > 0:
                self.incomplete_filter_btn.show()
                self.incomplete_filter_btn.setChecked(show_incomplete_only)

                if show_incomplete_only:
                    self.incomplete_filter_btn.setText(f"Filtre actif, plus que {pluralize(incomplete_count, 'ligne')}")
                    self.incomplete_filter_btn.setToolTip(f"Filtre actif - {pluralize(incomplete_count, 'ligne')} avec des champs vides")
                else:
                    self.incomplete_filter_btn.setText(f"{pluralize(incomplete_count, 'incomplète')}")
                    self.incomplete_filter_btn.setToolTip(f"Afficher uniquement les {pluralize(incomplete_count, 'ligne')} avec des champs vides")
            else:
                self.incomplete_filter_btn.hide()
    
    @handle_table_operations_errors(log_prefix="Erreur log largeur colonne")
    def _on_column_resized(self, logical_index: int, old_size: int, new_size: int):
        """Réception du redimensionnement d'une colonne (aucun traitement pour l'instant)."""
    
    @handle_ui_operation_errors(return_value=None, log_prefix="Erreur nettoyage widgets")
    def stop_workers(self):
        """Arrêter proprement les QThread de fond (query + prefetch) avant la
        fermeture de la base. Indispensable au moment du quit : un worker encore
        en cours d'écriture sur la connexion partagée au moment où le process se
        termine est un risque de corruption de la base. Bloque jusqu'à la fin de
        chaque worker (les requêtes sont courtes). Idempotent."""
        if hasattr(self, 'prefetch_timer') and self.prefetch_timer is not None:
            try:
                self.prefetch_timer.stop()
            except Exception as exc:
                app_logger.debug(f"Arrêt du minuteur de préchargement : {exc}")
        for attr in ('query_worker', 'prefetch_worker'):
            worker = getattr(self, attr, None)
            if worker is not None:
                try:
                    if worker.isRunning():
                        worker.quit()
                        worker.wait()
                except Exception as exc:
                    app_logger.debug(f"Arrêt d'un worker de préchargement : {exc}")
                setattr(self, attr, None)

    def cleanup(self):
        """Nettoyage sécurisé des widgets Qt pour éviter les erreurs de destruction"""
        # Arrêter les workers de fond AVANT toute fermeture de connexion DB
        self.stop_workers()
        # Nettoyer les références aux widgets qui pourraient être détruits
        if hasattr(self, 'advanced_search_input'):
            self.advanced_search_input = None
        if hasattr(self, 'search_input'):
            self.search_input = None
        if hasattr(self, 'filter_widgets'):
            self.filter_widgets.clear()
