"""Résumé d'import (historique) : liaisons entre pièces enregistrées par l'import."""

import types

import pytest

from src.core.import_manager import (
    FileType, ImportConfiguration, ImportFile, ImportManager, ImportType, LabelConfiguration)
from src.services.import_relations import CardData, Group, KIND_EQUIVALENCE, KIND_SUCCESSION
from src.ui.main_refactored import MainWindow

TITRE = "Liaisons entre pièces :"


def _resume(resultats):
    historique = []
    fenetre = types.SimpleNamespace(user_interaction_service=types.SimpleNamespace(
        add_to_history=lambda texte, **_: historique.append(texte)))
    MainWindow._safe_show_import_results_new(fenetre, resultats)
    return historique[0].splitlines()


@pytest.fixture
def manager(qapp, test_db_manager):
    return ImportManager(db_manager=test_db_manager, parent_widget=None)


def _config(tmp_path, refs, **options):
    fichiers = []
    for i, ref in enumerate(refs):
        chemin = tmp_path / f'{ref}.csv'
        chemin.write_text(f"Four;Bosch;M{i};C{i}\n", encoding='utf-8')
        fichiers.append(ImportFile(path=str(chemin), type=FileType.CSV, suggested_reference=ref))
    return ImportConfiguration(
        files=fichiers,
        import_type=ImportType.MULTI_FILE if len(refs) > 1 else ImportType.SINGLE_FILE,
        label_config=LabelConfiguration(),
        individual_references={f.path: r for f, r in zip(fichiers, refs)},
        individual_labels={}, csv_import_mode=2, has_headers=False, **options)


def _relations():
    """A et B remplacées par C ; D équivalente à E ; F obsolète."""
    return dict(
        relations_groups=[Group(kind=KIND_SUCCESSION, members=['A', 'B'], courante='C'),
                          Group(kind=KIND_EQUIVALENCE, members=['D', 'E'])],
        relations_cards=[CardData(ref='F', is_obsolete=True)])


def test_plusieurs_fichiers_compte_pour_tout_l_import(manager, tmp_path):
    config = _config(tmp_path, ['A', 'B', 'C', 'D', 'E', 'F'], **_relations())
    lignes = _resume(manager._run_import_files(config))
    i = lignes.index(TITRE)
    assert lignes[i:] == [TITRE,
                          "     ==> Successions enregistrées : 2",
                          "     ==> Équivalences enregistrées : 1",
                          "     ==> Pièces marquées obsolètes : 3"]     # A, B et F
    marquees = manager.db_manager.execute_query(
        "SELECT ref_piece FROM pieces WHERE is_obsolete = 1 ORDER BY ref_piece")
    assert [r[0] for r in marquees] == ['A', 'B', 'F']


def test_un_seul_fichier_sans_panneau(manager, tmp_path):
    config = _config(tmp_path, ['A'], succession_replaces='VIEILLE', obsolete_refs=['A'])
    lignes = _resume(manager._run_import_files(config))
    assert lignes[lignes.index(TITRE):] == [TITRE,
                                            "     ==> Successions enregistrées : 1",
                                            "     ==> Pièces marquées obsolètes : 1"]
    marquees = manager.db_manager.execute_query("SELECT ref_piece FROM pieces WHERE is_obsolete = 1")
    assert [r[0] for r in marquees] == ['A']


def test_rien_a_afficher_sans_liaison(manager, tmp_path):
    lignes = _resume(manager._run_import_files(_config(tmp_path, ['A'])))
    assert TITRE not in lignes and lignes[-1].startswith("     ==> Déjà associées : ")
    zeros = {'succession_created': 0, 'equivalences_created': 0, 'obsolete_marked': 0}
    assert MainWindow._lignes_liaisons(zeros, retrait="") == ''


def test_simulation_n_ecrit_ni_n_annonce_rien(manager, tmp_path):
    config = _config(tmp_path, ['A', 'B', 'C', 'D', 'E', 'F'], **_relations())
    resultats = manager._run_import_files(config, dry_run=True)
    assert MainWindow._lignes_liaisons(resultats, retrait="") == ''
    assert manager.db_manager.execute_query("SELECT COUNT(*) FROM piece_supersessions")[0][0] == 0


def test_affichage_dans_l_historique():
    from src.ui.historique_presentation import regrouper_import
    details = [l.strip() for l in MainWindow._lignes_liaisons(
        {'succession_created': 1, 'equivalences_created': 2, 'obsolete_marked': 3},
        retrait="     ").splitlines() if l]
    assert regrouper_import(details) == [
        ('Liaisons', "1 succession · 2 équivalences · 3 pièces marquées obsolètes")]


# ── Fin d'import dans la fenêtre : erreurs montrées, tableau relu ────────────────
# (repris des tests de l'ancien résumé d'ImportExportService, retiré au lot 7)

def test_erreurs_d_import_montrees_liste_bornee(monkeypatch):
    messages = []
    monkeypatch.setattr('src.ui.main_refactored.QMessageBox.warning',
                        lambda *args: messages.append(args[-1]))
    _resume({'errors': [f'erreur {i}' for i in range(20)]})
    assert len(messages) == 1
    assert 'erreur 0\n' in messages[0] and 'erreur 14' in messages[0]
    assert 'erreur 15' not in messages[0] and '… et 5 autres' in messages[0]


@pytest.mark.parametrize('resultats, chargements', [({'new_entries': 1}, 1), (None, 0)])
def test_tableau_relu_seulement_si_l_import_a_eu_lieu(resultats, chargements):
    from unittest.mock import Mock
    fenetre = Mock()
    MainWindow._on_import_complete(fenetre, resultats)
    assert fenetre.table_controller.load_data.call_count == chargements
    assert fenetre._show_import_results_new.call_count == chargements
