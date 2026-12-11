"""
Service de configuration de la barre d'outils - Phase 2.5d
Extrait de main_refactored.py pour améliorer la maintenabilité

Responsabilités:
- Configuration et création de la barre d'outils moderne
- Gestion des actions et raccourcis
- Séparation UI/logique pour une architecture plus propre
"""

import qtawesome as qta
from ..utils.qt_imports import QToolBar, QAction, QPushButton, QMenu, QWidget, QSizePolicy
from ..utils.qt_imports import QSize, Qt, QIcon
from ..utils.qt_imports import QKeySequence
from .style_manager import StyleManager, logo_path

class ToolbarService:
    """
    Service spécialisé pour la configuration de la barre d'outils
    
    Responsabilités:
    - Création et configuration de la toolbar moderne
    - Définition des actions et raccourcis
    - Gestion des groupes d'outils logiques
    - Interface claire entre UI et logique métier
    """
    
    def __init__(self, main_window):
        self.main_window = main_window

        # Références des boutons pour les services externes
        self.action_button = None
        self.clean_duplicates_action = None
        
    def setup_toolbar(self):
        """Barre de menus (en haut de l'écran sur macOS) et barre d'outils allégée (M3).

        Barre d'outils : Annuler, Rétablir | Importer, Agora | Pièces, Guide,
        puis tout à droite « Compléter » et « Nettoyer les doublons », visibles seulement
        quand ils ont quelque chose à faire. Tout le reste est dans les menus Fichier,
        Édition, Affichage, Données, Site, Outils et Aide (_setup_menubar)."""
        mw = self.main_window
        toolbar = QToolBar()
        toolbar.setObjectName("modernToolbar")
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        toolbar.setIconSize(QSize(14, 14))
        toolbar.setMovable(False)
        mw.addToolBar(toolbar)

        # ── Actions (partagées entre barre d'outils et menus) ─────────────────
        mw.undo_action = QAction(qta.icon('fa5s.undo', color='#555555'), "Annuler", mw)
        mw.undo_action.setShortcut(QKeySequence.Undo)
        mw.undo_action.setToolTip("Annuler la dernière action (Cmd+Z)")
        mw.undo_action.triggered.connect(mw._undo)
        mw.redo_action = QAction(qta.icon('fa5s.redo', color='#555555'), "Rétablir", mw)
        mw.redo_action.setShortcut(QKeySequence.Redo)
        mw.redo_action.setToolTip("Rétablir l'action annulée (Cmd+Maj+Z ou Cmd+Y)")
        mw.redo_action.triggered.connect(mw._redo)

        self.save_action = QAction(qta.icon('fa5s.save', color='#555555'), "Sauvegarder", mw)
        self.save_action.setShortcut(QKeySequence.Save)
        self.save_action.setToolTip("Enregistrer tout de suite ce qui serait encore en attente (Cmd+S) ; "
                                    "chaque modification est déjà enregistrée aussitôt")
        self.save_action.triggered.connect(getattr(mw, '_manual_save', lambda: None))

        # Imports : un fichier (comme un dépôt sur le tableau) et Agora, côte à côte
        # Texte long dans le menu, court sur le bouton de la barre (iconText) : une seule
        # action, donc un seul raccourci (le menu natif macOS gère lui-même les raccourcis)
        self.import_action = QAction(qta.icon('fa5s.file-import', color='#555555'),
                                     "Importer un fichier PDF ou CSV…", mw)
        self.import_action.setIconText("Importer")
        self.import_action.setShortcut(QKeySequence("Ctrl+O"))
        self.import_action.setToolTip("Importer un fichier PDF ou CSV de relations pièces / appareils (Cmd+O)")
        self.import_action.triggered.connect(mw._import_file)
        chemin_agora = logo_path('agora')
        self.agora_action = QAction(QIcon(chemin_agora) if chemin_agora else qta.icon('fa5s.circle-notch', color='#479fcf'),
                                    "Importer depuis Agora…", mw)
        self.agora_action.setIconText("Agora")
        self.agora_action.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.agora_action.setToolTip("Importer depuis Agora : appareils compatibles et prix d'une pièce, "
                                     "puis la fenêtre d'import, comme un PDF (Cmd+Maj+A)")
        self.agora_action.triggered.connect(getattr(mw, '_open_agora_dialog', lambda: None))

        self.pieces_action = QAction(qta.icon('fa5s.puzzle-piece', color='#555555'), "Pièces", mw)
        self.pieces_action.setToolTip("Gérer les pièces détachées")
        self.pieces_action.triggered.connect(getattr(mw, '_open_pieces_manager', lambda: None))

        self.guide_action = QAction(qta.icon('fa5s.book', color='#555555'), "Guide d'utilisation", mw)
        self.guide_action.setIconText("Guide")
        self.guide_action.setToolTip("Guide d'utilisation et raccourcis clavier")
        self.guide_action.triggered.connect(getattr(mw, '_show_local_guide', lambda: None))

        self.refresh_action = QAction("Rafraîchir", mw)
        self.refresh_action.setShortcut("F5")
        self.refresh_action.setToolTip("Rafraîchir l'application (F5)")
        self.refresh_action.triggered.connect(getattr(mw, '_refresh_application', lambda: None))

        self.completer_action = QAction("Compléter le tableau", mw)
        self.completer_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        self.completer_action.setToolTip("Type et Marque manquants : repris d'office d'une même référence "
                                         "déjà renseignée, puis propositions à valider d'après des "
                                         "références proches (Cmd+Maj+C)")
        self.completer_action.triggered.connect(getattr(mw, '_completer_tableau', lambda: None))
        self.clean_duplicates_action = QAction("Nettoyer les doublons", mw)
        self.clean_duplicates_action.triggered.connect(mw._clean_data)

        # ── Barre d'outils ─────────────────────────────────────────────────────
        # « Sauvegarder » reste dans le menu Fichier (Cmd+S) mais quitte la barre :
        # chaque modification est déjà enregistrée aussitôt (EventDrivenSaveService)
        for action in (mw.undo_action, mw.redo_action):
            toolbar.addAction(action)
            toolbar.widgetForAction(action).setToolButtonStyle(Qt.ToolButtonIconOnly)
        self._add_toolbar_separator(toolbar)
        toolbar.addAction(self.import_action)
        toolbar.addAction(self.agora_action)
        self._add_toolbar_separator(toolbar)
        toolbar.addAction(self.pieces_action)
        toolbar.addAction(self.guide_action)

        # Espace extensible → pousse « Compléter » et « Nettoyer les doublons » à droite
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar.addWidget(spacer)

        # Le groupe « ▲ Lignes à traiter ▼ » est dans la barre d'état, sous le
        # tableau (IncompleteNavWidget, cf. main_refactored._setup_statusbar).

        # « Compléter » : visible tant qu'il reste des lignes incomplètes (compteur
        # d'IncompleteButtonService, branché par main_refactored._wire_incomplete_nav)
        self.completer_btn = QPushButton("Compléter")
        self.completer_btn.setObjectName("completerButton")
        self.completer_btn.setIcon(qta.icon('fa5s.magic', color='white'))
        self.completer_btn.setStyleSheet(StyleManager.HEALTH_BTN_COMPLETER)
        self.completer_btn.setToolTip(self.completer_action.toolTip())
        self.completer_btn.clicked.connect(self.completer_action.trigger)
        self.completer_btn_action = toolbar.addWidget(self.completer_btn)
        self.completer_btn_action.setVisible(False)

        # « Nettoyer les doublons » : visible seulement s'il y a des doublons, avec
        # leur nombre (DuplicateIndicatorService). Masqué jusqu'au premier comptage.
        self.clean_duplicates_btn = QPushButton("Nettoyer les doublons")
        self.clean_duplicates_btn.setObjectName("cleanDuplicatesButton")
        self.clean_duplicates_btn.setIcon(qta.icon('fa5s.clone', color='white'))
        self.clean_duplicates_btn.setToolTip("Nettoyer les doublons")
        # Style géré par DuplicateIndicatorService : un setStyleSheet ici serait écrasé.
        self.clean_duplicates_btn.clicked.connect(mw._clean_data)
        self.clean_duplicates_btn_action = toolbar.addWidget(self.clean_duplicates_btn)
        self.clean_duplicates_btn_action.setVisible(False)

        self._setup_menubar()
        return toolbar

    # Dans une QToolBar, un widget se montre ou se cache par son action (QWidgetAction)
    def afficher_completer(self, nb_incompletes: int):
        """« Compléter » visible seulement s'il reste des lignes incomplètes."""
        if getattr(self, 'completer_btn_action', None) is not None:
            self.completer_btn_action.setVisible(nb_incompletes > 0)

    def afficher_nettoyer_doublons(self, visible: bool):
        """« Nettoyer les doublons » visible seulement s'il y a des doublons."""
        if getattr(self, 'clean_duplicates_btn_action', None) is not None:
            self.clean_duplicates_btn_action.setVisible(visible)

    # ── Barre de menus ─────────────────────────────────────────────────────────
    def _setup_menubar(self):
        """Fichier · Édition · Affichage · Données · Site · Outils · Aide.

        Sur macOS, la barre de menus de l'écran (Windows : en haut de la fenêtre).
        Toutes les entrées des anciens menus déroulants de la barre d'outils y sont."""
        barre = self.main_window.menuBar()
        barre.clear()

        self._menu(barre, "Fichier", (
            (self.import_action,
             self.agora_action,
             self._action("Lire une fiche du site…",
                          "Importer une fiche produit du site (lien ou description), comme un PDF",
                          '_open_fiche_site_dialog')),
            (self.save_action,),
            (self._action("Exporter l'application…",
                          "Créer un dossier portable pour installation sur une autre machine",
                          '_export_application'),),
        ))
        self._menu(barre, "Édition", ((self.main_window.undo_action, self.main_window.redo_action),))

        affichage = self._menu(barre, "Affichage", ())
        self._remplir_menu_affichage(affichage)
        affichage.addSeparator()
        self.refresh_action.setMenuRole(QAction.NoRole)
        affichage.addAction(self.refresh_action)

        self._menu(barre, "Données", (
            (self.completer_action, self.clean_duplicates_action),
            (self.pieces_action,
             self._action("Règles de nomenclature…",
                          "Règles qui déduisent le type d'un appareil de sa référence, "
                          "et revue des types qu'elles proposent",
                          '_open_regles_nomenclature'),
             self._action("Historique des modifications…",
                          "Consulter l'historique persistant des modifications", '_open_history_view')),
        ))
        self._menu(barre, "Site", (
            (self._action("Fiche 1001pieces…",
                          "Fiche de la pièce recherchée (nom, description, métas, code, prix, catégorie) : "
                          "création sur PrestaShop et fichiers d'import du jour (PrestaShop et Cogilog)",
                          '_open_fiche_site_agora'),
             self._action("Règles des codes produit…",
                          "Préfixes et règles qui proposent le code produit "
                          "(référence PrestaShop = code Cogilog) d'une fiche nouvelle",
                          '_open_regles_codes')),
            (self._action("Importer les fiches du site…",
                          "Importer toutes les fiches du site, par lots, depuis les exports PrestaShop",
                          '_open_reprise_site_dialog'),
             self._action("Fiches du site à refaire…",
                          "Fiches du site aux données en vrac : cherchez leurs PDF et importez-les",
                          '_open_fiches_a_refaire'),
             self._action("Exporter les fiches reprises (EveryParts)…",
                          "Compatibilités des produits repris du site, au format EveryParts "
                          "(référence produit du site en 1re colonne)",
                          '_open_export_fiches_reprises')),
        ))
        collage = QAction("Configuration du collage", self.main_window)
        collage.setToolTip("Configurer le nettoyage automatique des extensions collées")
        collage.triggered.connect(self._configure_paste_cleanup)
        self._menu(barre, "Outils", (
            (self._action("Configuration des exports…",
                          "Personnaliser les colonnes CSV et les templates HTML d'export",
                          '_open_export_config'),
             collage),
            (self._action("Index de recherche FTS5",
                          "Gérer l'index de recherche plein texte (FTS5)", '_open_fts5_manager'),
             self._action("Exporter les chaînes de supersession (CSV)",
                          "Rapport CSV de toutes les relations de remplacement de pièces",
                          '_export_supersession_chains'),
             self._action("Restaurer une sauvegarde…",
                          "Restaurer la base depuis une copie de data/backups/",
                          '_open_restore_backup_dialog')),
            (self._action("Journal", "Ouvrir le visualiseur de logs", '_open_log_viewer'),),
        ))
        self._menu(barre, "Aide", ((self.guide_action,),))

    def _menu(self, barre, titre: str, groupes) -> QMenu:
        """Menu de la barre : `groupes` = listes d'actions, séparées par un trait.

        Sur macOS : sans icône (règle du projet), et sans rôle deviné — Qt déplacerait
        sinon dans le menu de l'application toute entrée commençant par « config »,
        « options » ou « settings » (« Configuration des exports… » → « Préférences… »)."""
        menu = barre.addMenu(titre)
        for groupe in groupes:
            if menu.actions():
                menu.addSeparator()
            for action in groupe:
                action.setMenuRole(QAction.NoRole)
                action.setIconVisibleInMenu(False)
                menu.addAction(action)
        return menu

    def _action(self, texte: str, infobulle: str, methode: str) -> QAction:
        """Action de menu reliée à une méthode de la fenêtre principale (rien si absente)."""
        action = QAction(texte, self.main_window)
        action.setToolTip(infobulle)
        cible = getattr(self.main_window, methode, None)
        action.triggered.connect(lambda *_: cible() if cible else None)
        return action

    def _remplir_menu_affichage(self, display_menu: QMenu):
        """Menu Affichage — tout ce qui concerne la présentation des données"""
        columns_action = QAction("Colonnes", self.main_window)
        columns_action.setToolTip("Configurer l'affichage des colonnes")
        columns_action.triggered.connect(getattr(self.main_window, '_configure_columns', lambda: None))
        display_menu.addAction(columns_action)

        display_menu.addSeparator()

        # Position de la barre de recherche pièce (haut/bas du tableau) — mémorisée
        search_top_action = QAction("Recherche pièce en haut du tableau", self.main_window)
        search_top_action.setCheckable(True)
        search_top_action.setToolTip("Placer la barre de recherche pièce au-dessus du tableau (sinon sous le tableau)")
        _pos = "bottom"
        if hasattr(self.main_window, 'settings'):
            _pos = self.main_window.settings.value("ui/search_position", "bottom")
        search_top_action.setChecked(_pos == "top")
        search_top_action.toggled.connect(
            getattr(self.main_window, '_on_search_position_toggled', lambda checked: None)
        )
        display_menu.addAction(search_top_action)

        # Hauteur des lignes du tableau — choix exclusif, mémorisé
        from ..utils.qt_imports import QActionGroup
        from ..core.constants import UIConfig
        row_height_menu = display_menu.addMenu("Hauteur des lignes")
        _key = UIConfig.DEFAULT_ROW_HEIGHT
        if hasattr(self.main_window, 'settings'):
            _key = self.main_window.settings.value("ui/row_height", UIConfig.DEFAULT_ROW_HEIGHT)
        row_height_group = QActionGroup(self.main_window)
        row_height_group.setExclusive(True)
        for key, (label, height) in UIConfig.ROW_HEIGHTS.items():
            action = QAction(f"{label} ({height} px)", self.main_window)
            action.setCheckable(True)
            action.setChecked(key == _key)
            action.triggered.connect(
                lambda checked, k=key: getattr(self.main_window, '_on_row_height_chosen', lambda k: None)(k)
            )
            row_height_group.addAction(action)
            row_height_menu.addAction(action)
        for action in display_menu.actions():
            action.setMenuRole(QAction.NoRole)

    def _add_toolbar_separator(self, toolbar):
        """Ajouter un séparateur à la barre d'outils"""
        toolbar.addSeparator()

    def _configure_paste_cleanup(self):
        """Configurer le service de nettoyage du collage"""
        from ..utils.qt_imports import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QComboBox, QPushButton, QSize
        
        class PasteConfigDialog(QDialog):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.setWindowTitle("Configuration du collage automatique")
                self.setModal(True)
                self.setup_ui()
                
            def setup_ui(self):
                layout = QVBoxLayout()
                
                # Titre explicatif
                title = QLabel("Configuration du nettoyage automatique du collage")
                title.setStyleSheet("font-weight: bold; font-size: 11px; margin-bottom: 10px;")
                layout.addWidget(title)
                
                explanation = QLabel(
                    "Configure comment les extensions de fichiers (.pdf, .csv, etc.)\n"
                    "sont traitées lors du collage dans le champ de recherche."
                )
                explanation.setStyleSheet("margin-bottom: 15px;")
                layout.addWidget(explanation)
                
                # Option confirmation
                self.confirmation_checkbox = QCheckBox("Demander confirmation avant transformation")
                self.confirmation_checkbox.setChecked(self.parent().paste_cleanup_service._ask_confirmation)
                layout.addWidget(self.confirmation_checkbox)
                
                # Option mémorisation
                self.remember_checkbox = QCheckBox("Mémoriser le choix pour les mêmes extensions")
                self.remember_checkbox.setChecked(self.parent().paste_cleanup_service._remember_choice)
                layout.addWidget(self.remember_checkbox)
                
                # Remplacement par défaut
                default_layout = QHBoxLayout()
                default_layout.addWidget(QLabel("Remplacement par défaut :"))
                
                self.replacement_combo = QComboBox()
                self.replacement_combo.addItems([
                    "|| (OU logique)",
                    "&& (ET logique)", 
                    "Espace simple",
                    "Supprimer complètement"
                ])
                
                # Sélectionner l'option actuelle
                current_replacement = self.parent().paste_cleanup_service._default_replacement
                if current_replacement == '||':
                    self.replacement_combo.setCurrentIndex(0)
                elif current_replacement == '&&':
                    self.replacement_combo.setCurrentIndex(1)
                elif current_replacement == ' ':
                    self.replacement_combo.setCurrentIndex(2)
                else:
                    self.replacement_combo.setCurrentIndex(3)
                
                default_layout.addWidget(self.replacement_combo)
                layout.addLayout(default_layout)
                
                # Exemple
                example_label = QLabel(
                    "\nExemple : \"46X0008.pdf 45X2378.csv\" → \"46X0008 || 45X2378\""
                )
                example_label.setStyleSheet("color: #666; font-style: italic; margin-top: 10px;")
                layout.addWidget(example_label)
                
                # Boutons
                buttons_layout = QHBoxLayout()
                
                import qtawesome as qta
                clear_memory_btn = QPushButton("Effacer mémoire")
                clear_memory_btn.setIcon(qta.icon('fa5s.trash-alt', color='#dc3545'))
                clear_memory_btn.setIconSize(QSize(11, 11))
                clear_memory_btn.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
                clear_memory_btn.setToolTip("Effacer tous les choix mémorisés")
                clear_memory_btn.clicked.connect(self.clear_memory)
                buttons_layout.addWidget(clear_memory_btn)

                buttons_layout.addStretch()

                # Ordre de l'appli : Annuler à gauche, action principale à droite
                cancel_btn = QPushButton("Annuler")
                cancel_btn.setAutoDefault(False)
                cancel_btn.clicked.connect(self.reject)
                buttons_layout.addWidget(cancel_btn)

                ok_btn = QPushButton("Enregistrer")
                ok_btn.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
                ok_btn.setDefault(True)
                ok_btn.clicked.connect(self.accept)
                buttons_layout.addWidget(ok_btn)
                
                layout.addLayout(buttons_layout)
                self.setLayout(layout)
                
            def clear_memory(self):
                self.parent().paste_cleanup_service.clear_memory()
                from ..utils.qt_imports import QMessageBox
                QMessageBox.information(self, "Mémoire effacée", "Tous les choix mémorisés ont été supprimés.")
                
            def get_config(self):
                replacement_map = {
                    0: '||',
                    1: '&&', 
                    2: ' ',
                    3: ''
                }
                
                return {
                    'ask_confirmation': self.confirmation_checkbox.isChecked(),
                    'remember_choice': self.remember_checkbox.isChecked(),
                    'default_replacement': replacement_map[self.replacement_combo.currentIndex()]
                }
        
        # Afficher le dialogue
        dialog = PasteConfigDialog(self.main_window)

        def _appliquer():
            config = dialog.get_config()
            self.main_window.paste_cleanup_service.configure_defaults(
                config['default_replacement'],
                config['ask_confirmation'],
                config['remember_choice']
            )

        # Modal sans boucle imbriquée (jamais exec_)
        from ..utils.ouverture_modale import ouvrir_modal
        ouvrir_modal(dialog, sur_accepte=_appliquer)