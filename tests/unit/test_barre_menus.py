"""
Tests — Barre de menus (M3), barre d'outils allégée, « Compléter » unique, doublons

Demandes de l'utilisateur (2026-12-04) :
- barre de menus macOS : Fichier · Édition · Affichage · Données · Site · Outils · Aide,
  aucune entrée perdue ; barre d'outils réduite aux boutons fréquents ;
- « Importer » et « Agora » côte à côte dans la barre d'outils ;
- Autocomplétion + Suggérer Type/Marque fusionnés en « Compléter » ;
- « Compléter » et « Nettoyer les doublons » à droite, visibles seulement s'ils
  ont quelque chose à faire.
"""

import types

import pytest
from PyQt5.QtWidgets import QMainWindow, QPushButton, QAction

from src.services.duplicate_indicator_service import DuplicateIndicatorService
from src.ui.main_refactored import MainWindow
from src.ui.toolbar_service import ToolbarService

pytestmark = pytest.mark.usefixtures('qapp')

_METHODES = ('_undo', '_redo', '_import_file', '_clean_data', '_open_agora_dialog', '_manual_save',
             '_completer_tableau', '_open_fiche_site_dialog', '_open_reprise_site_dialog',
             '_open_fiches_a_refaire', '_open_regles_nomenclature', '_open_fiche_site_agora',
             '_open_export_fiches_reprises', '_export_supersession_chains', '_open_export_config',
             '_open_regles_codes', '_open_history_view', '_open_log_viewer', '_open_fts5_manager',
             '_open_restore_backup_dialog', '_export_application', '_open_pieces_manager',
             '_show_local_guide', '_refresh_application', '_configure_columns',
             '_exporter_csv_raccourci', '_nouvelle_piece_sans_appareil', '_aller_aux_filtres',
             '_show_column_values_list', '_open_everyparts')


@pytest.fixture
def barre():
    fen = QMainWindow()
    appels = []
    for nom in _METHODES:
        setattr(fen, nom, lambda *a, n=nom: appels.append(n))
    service = ToolbarService(fen)
    toolbar = service.setup_toolbar()
    fen.appels = appels
    yield fen, service, toolbar
    fen.deleteLater()


def _menus(fen):
    """{titre du menu : [entrées]} de la barre de menus de la fenêtre."""
    return {a.text(): [e.text() for e in a.menu().actions() if not e.isSeparator()]
            for a in fen.menuBar().actions()}


def test_barre_de_menus(barre):
    fen, _, toolbar = barre
    menus = _menus(fen)
    assert list(menus) == ["Fichier", "Édition", "Affichage", "Données", "Site", "Outils", "Aide"]
    assert menus["Fichier"] == ["Importer un fichier PDF ou CSV…", "Importer depuis Agora…",
                                "Lire une fiche du site…", "Sauvegarder", "Exporter en CSV…",
                                "Exporter l'application…"]
    assert menus["Édition"][:4] == ["Annuler", "Rétablir", "Nouvel appareil", "Rechercher une pièce"]
    assert menus["Édition"][4].startswith("Valeurs de la colonne…")
    assert menus["Édition"][5] == "Libellé de la pièce recherchée…"
    assert menus["Affichage"][-1] == "Rafraîchir" and "Colonnes" in menus["Affichage"]
    assert menus["Données"] == ["Compléter le tableau", "Nettoyer les doublons", "Pièces",
                                "Nouvelle pièce…", "Règles de nomenclature…", "Historique des modifications…"]
    assert menus["Site"] == ["Fiche 1001pieces…", "Règles des codes produit…", "Importer les fiches du site…",
                             "Fiches du site à refaire…", "Exporter les fiches reprises (EveryParts)…",
                                 "Compatibilités EveryParts (API)…"]
    assert menus["Outils"] == ["Configuration des exports…", "Configuration du collage", "Index de recherche FTS5",
                               "Exporter les chaînes de supersession (CSV)", "Restaurer une sauvegarde…", "Journal"]
    assert menus["Aide"] == ["Guide d'utilisation"]
    # Plus de menus déroulants dans la barre d'outils
    assert not [b for b in toolbar.findChildren(QPushButton) if b.objectName() == 'menuButton']


def test_menus_macos_sans_role_ni_icone(barre):
    """« Configuration des exports… » ne doit pas devenir « Préférences… » sur macOS."""
    fen, _, _ = barre
    for menu_action in fen.menuBar().actions():
        for action in menu_action.menu().actions():
            if not action.isSeparator() and action.menu() is None:
                assert action.menuRole() == QAction.NoRole, action.text()
    for menu_action in fen.menuBar().actions():
        for action in menu_action.menu().actions():
            if action.text() in ("Annuler", "Sauvegarder", "Importer un fichier PDF ou CSV…"):
                assert not action.isIconVisibleInMenu()


def test_chaque_entree_appelle_sa_methode(barre):
    fen, _, _ = barre
    for menu_action in fen.menuBar().actions():
        for action in menu_action.menu().actions():
            if not action.isSeparator() and action.menu() is None and action.text() not in (
                    "Configuration du collage", "Recherche pièce en haut du tableau"):
                action.trigger()
    assert set(_METHODES) <= set(fen.appels)


def test_importer_et_agora_cote_a_cote(barre):
    _, service, toolbar = barre
    actions = toolbar.actions()
    i = actions.index(service.import_action)
    assert actions[i + 1] is service.agora_action
    assert service.import_action.shortcut().toString() == "Ctrl+O"
    assert service.agora_action.shortcut().toString() == "Ctrl+Shift+A"
    assert service.import_action.iconText() == "Importer" and service.agora_action.iconText() == "Agora"
    assert not service.agora_action.icon().isNull()


def test_everyparts_a_cote_d_agora_meme_action_que_le_menu(barre):
    """Bouton EveryParts juste après Agora, même forme (logo + texte court), et
    même action que l'entrée du menu Site."""
    fen, service, toolbar = barre
    actions = toolbar.actions()
    assert actions[actions.index(service.agora_action) + 1] is service.everyparts_action
    assert service.everyparts_action.iconText() == "EveryParts"
    assert service.everyparts_action.shortcut().toString() == "Ctrl+Shift+E"
    assert not service.everyparts_action.icon().isNull()
    bouton = toolbar.widgetForAction(service.everyparts_action)
    assert bouton.toolButtonStyle() == toolbar.widgetForAction(service.agora_action).toolButtonStyle()
    site = next(a.menu() for a in fen.menuBar().actions() if a.text() == "Site")
    assert service.everyparts_action in site.actions()
    service.everyparts_action.trigger()
    assert fen.appels[-1] == '_open_everyparts'


def test_boutons_de_droite_visibles_seulement_si_utiles(barre):
    """Dans une QToolBar, un widget se montre par son action (rendu réel vérifié à part)."""
    fen, service, toolbar = barre
    completer, doublons = service.completer_btn_action, service.clean_duplicates_btn_action
    assert not completer.isVisible() and not doublons.isVisible()
    service.afficher_completer(12)
    service.afficher_nettoyer_doublons(True)
    assert completer.isVisible() and doublons.isVisible()
    # À droite de la barre, côte à côte, « Compléter » d'abord
    assert toolbar.actions()[-2:] == [completer, doublons]
    service.completer_action.trigger()             # le bouton déclenche cette action
    assert fen.appels[-1] == '_completer_tableau'
    service.afficher_completer(0)
    service.afficher_nettoyer_doublons(False)
    assert not completer.isVisible() and not doublons.isVisible()


def test_service_doublons_montre_le_nombre_et_cache_a_zero():
    service = DuplicateIndicatorService(db_manager=None)
    bouton, action, vus = QPushButton(), QAction(None), []
    service.set_buttons(bouton, action)
    service.afficher_bouton = vus.append
    service._update_visual_indicators(3, 7)
    assert bouton.text() == "3 doublons · Nettoyer" and vus[-1] is True
    service._update_visual_indicators(0, 0)
    assert bouton.text() == "Nettoyer les doublons" and vus[-1] is False


class _Fenetre:
    """Le strict nécessaire de MainWindow pour _safe_completer_tableau."""

    def __init__(self, completees, incompletes, trouvees):
        self.table = types.SimpleNamespace(rowCount=lambda: 5)
        self.historique, self.sauvegardes = [], 0
        self.user_interaction_service = types.SimpleNamespace(
            add_to_history=self.historique.append, show_error=lambda m: None)
        self._resultat = types.SimpleNamespace(completed_count=completees, errors=[])
        self._suggestions = (incompletes, trouvees)

    def _executer_autocompletion(self):
        return self._resultat

    def _chercher_suggestions_affichage(self):
        return self._suggestions

    def _auto_save(self):
        self.sauvegardes += 1


def test_completer_un_seul_compte_rendu():
    fen = _Fenetre(15, [(1, 'ABC1', ''), (2, 'ABC2', ''), (3, 'XYZ', '')], {1: ['c'], 2: ['c']})
    MainWindow._safe_completer_tableau(fen)
    texte, = fen.historique
    assert texte.startswith("Compléter le tableau :")
    assert "15 lignes complétées d'office" in texte
    assert "2 lignes avec des propositions à valider" in texte
    assert "1 ligne incomplète sans proposition" in texte
    assert fen.sauvegardes == 1


def test_completer_rien_d_office_pas_de_sauvegarde():
    fen = _Fenetre(0, [], {})
    MainWindow._safe_completer_tableau(fen)
    texte, = fen.historique
    assert "0 ligne complétée" in texte and "propositions" not in texte and fen.sauvegardes == 0
