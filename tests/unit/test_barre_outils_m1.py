"""
Tests — Barre d'outils rangée par action (M1), « Compléter » unique, doublons

Demandes de l'utilisateur (2026-12-04) :
- menus Importer · Compléter · Exporter · Affichage · Outils, aucune entrée perdue ;
- « Importer » et « Agora » côte à côte dans la barre ;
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

_METHODES = ('_undo', '_redo', '_import_file', '_clean_data', '_open_agora_dialog',
             '_completer_tableau', '_open_fiche_site_dialog', '_open_reprise_site_dialog',
             '_open_fiches_a_refaire', '_open_regles_nomenclature', '_open_fiche_site_agora',
             '_open_export_fiches_reprises', '_export_supersession_chains', '_open_export_config',
             '_open_regles_codes', '_open_history_view', '_open_log_viewer', '_open_fts5_manager',
             '_open_restore_backup_dialog', '_export_application')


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


def _menus(toolbar):
    """{titre du menu : [entrées]} des boutons de menu de la barre."""
    menus = {}
    for bouton in toolbar.findChildren(QPushButton):
        if bouton.objectName() == 'menuButton' and bouton.menu():
            menus[bouton.text()] = [a.text() for a in bouton.menu().actions() if not a.isSeparator()]
    return menus


def test_menus_par_action(barre):
    _, _, toolbar = barre
    menus = _menus(toolbar)
    assert list(menus) == ["Importer", "Compléter", "Exporter", "Affichage", "Outils"]
    assert menus["Importer"] == ["Un fichier PDF ou CSV…", "Depuis Agora…", "Lire une fiche du site…",
                                 "Importer les fiches du site…", "Fiches du site à refaire…"]
    assert menus["Compléter"] == ["Compléter le tableau", "Nettoyer les doublons", "Règles de nomenclature…"]
    assert "Fiche 1001pieces…" in menus["Exporter"] and "Règles des codes produit…" in menus["Exporter"]
    assert {"Historique des modifications…", "Journal", "Index de recherche FTS5", "Restaurer une sauvegarde…",
            "Configuration du collage", "Exporter l'application…"} == set(menus["Outils"])


def test_chaque_entree_appelle_sa_methode(barre):
    fen, _, toolbar = barre
    for bouton in toolbar.findChildren(QPushButton):
        if bouton.objectName() == 'menuButton':
            for action in bouton.menu().actions():
                if not action.isSeparator() and action.text() not in (
                        "Configuration du collage", "Colonnes", "Recherche pièce en haut du tableau",
                        "Hauteur des lignes"):
                    action.trigger()
    attendues = set(_METHODES) - {'_undo', '_redo'}
    assert attendues <= set(fen.appels)


def test_importer_et_agora_cote_a_cote(barre):
    _, service, toolbar = barre
    actions = toolbar.actions()
    i = actions.index(service.import_action)
    assert actions[i + 1] is service.agora_action
    assert service.import_action.shortcut().toString() == "Ctrl+O"
    assert service.agora_action.shortcut().toString() == "Ctrl+Shift+A"
    assert not service.agora_action.icon().isNull()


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
