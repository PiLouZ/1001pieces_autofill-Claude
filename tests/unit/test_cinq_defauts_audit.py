"""
Défauts trouvés par l'audit du 2026-12-28 (hors casse des références à l'import,
couverte par test_import_paths_equivalence.py) :

- prix saisi dans « Importer depuis Agora » : même règle que la fiche ;
- suppression de pièces : le succès n'est annoncé que s'il a eu lieu ;
- groupe d'équivalence : l'historique ne cite que les pièces vraiment réunies ;
- terme de recherche illisible : jamais « aucune recherche », donc toute la base ;
- fermer la fenêtre d'export des fiches reprises pendant un export.
"""

import threading
import time
from unittest.mock import MagicMock, Mock

import pytest


# ── Prix saisi ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("texte, attendu", [
    ('12,50', 12.5), ('12.5 €', 12.5), ('10*1,2', 12.0), ('(12+3)*2', 30.0),
    ('-5', None), ('0', None), ('', None), ('abc', None), (None, None),
])
def test_prix_saisi_meme_regle_a_l_import_et_dans_la_fiche(texte, attendu):
    from src.ui import agora_fiche, agora_import
    assert agora_import._prix(texte) == attendu
    assert agora_fiche._prix(texte) == attendu


# ── Suppression de pièces ────────────────────────────────────────────────────

def _bloquer(db, ref):
    """La suppression de cette pièce échoue en base, à la dernière étape."""
    db.conn.execute(f"CREATE TRIGGER bloque_{ref} BEFORE DELETE ON pieces WHEN OLD.ref_piece = '{ref}' "
                    "BEGIN SELECT RAISE(ABORT, 'refus de test'); END")
    db.conn.commit()


def _refs(db):
    return {r[0] for r in db.execute_query("SELECT ref_piece FROM pieces")}


def test_suppression_dit_si_elle_a_reussi(test_db_manager):
    db = test_db_manager
    db.create_piece_standalone('P1', 'Une')
    assert db.delete_piece_catalog('P1') is True
    assert 'P1' not in _refs(db)


@pytest.mark.parametrize("commit", [True, False])
def test_suppression_en_echec_ne_laisse_rien_a_moitie(test_db_manager, commit):
    db = test_db_manager
    db.add_supersession('P1', 'P2')
    _bloquer(db, 'P1')
    assert db.delete_piece_catalog('P1', commit=commit) is False
    if not commit:
        db.conn.commit()
    assert db.execute_query("SELECT ref_old, ref_new FROM piece_supersessions") == [('P1', 'P2')]
    assert not db.conn.in_transaction


def test_echec_ne_defait_pas_les_suppressions_precedentes(test_db_manager):
    db = test_db_manager
    for ref in ('P1', 'P2', 'P3'):
        db.create_piece_standalone(ref, ref)
    _bloquer(db, 'P2')
    assert [db.delete_piece_catalog(r, commit=False) for r in ('P1', 'P2', 'P3')] == [True, False, True]
    assert db.conn.in_transaction            # commit=False : c'est l'appelant qui valide
    db.conn.commit()
    assert _refs(db) == {'P2'}


@pytest.fixture
def gestionnaire(qapp, test_db_manager, monkeypatch):
    import src.ui.pieces_manager as pm
    for ref in ('P1', 'P2', 'P3'):
        test_db_manager.create_piece_standalone(ref, ref)
    # Rechargement en arrière-plan neutralisé : il finirait après la fermeture de la base
    monkeypatch.setattr(pm.PiecesManagerWindow, '_initial_load', lambda self: None)
    monkeypatch.setattr(pm.PiecesManagerWindow, '_load_pieces_data', lambda self, *a, **k: None)
    fen = pm.PiecesManagerWindow(None, test_db_manager)
    fen.boites = []
    monkeypatch.setattr(pm.QMessageBox, 'information', lambda *a, **k: fen.boites.append(('info', a[2])))
    monkeypatch.setattr(pm.QMessageBox, 'warning', lambda *a, **k: fen.boites.append(('alerte', a[2])))
    monkeypatch.setattr(pm, 'demander_oui_non', lambda parent, titre, msg, sur_oui, **k: sur_oui())
    fen.historique = []
    monkeypatch.setattr(fen, '_add_to_main_history', lambda ref, nb: fen.historique.append(ref))
    monkeypatch.setattr(fen, '_notify_history', fen.historique.append)
    yield fen
    fen.close()
    # Laisser passer le minuteur d'ouverture (50 ms) avant de libérer la fenêtre
    fin = time.monotonic() + 0.1
    while time.monotonic() < fin:
        qapp.processEvents()
    fen.deleteLater()
    qapp.processEvents()


def _selectionner(fen, *refs):
    fen._sticky_selected_refs = set(refs)


def test_suppression_groupee_reussie(gestionnaire, test_db_manager):
    _selectionner(gestionnaire, 'P1', 'P3')
    gestionnaire._delete_selected_pieces()
    assert _refs(test_db_manager) == {'P2'}
    assert sorted(gestionnaire.historique) == ['P1', 'P3']
    assert [g for g, _ in gestionnaire.boites] == ['info']
    assert not gestionnaire._sticky_selected_refs


def test_suppression_groupee_partielle_est_annoncee(gestionnaire, test_db_manager):
    _bloquer(test_db_manager, 'P2')
    _selectionner(gestionnaire, 'P1', 'P2')
    gestionnaire._delete_selected_pieces()
    assert _refs(test_db_manager) == {'P2', 'P3'}
    assert gestionnaire.historique == ['P1']
    assert len(gestionnaire.boites) == 1
    genre, texte = gestionnaire.boites[0]
    assert genre == 'alerte' and 'P2' in texte
    assert gestionnaire._sticky_selected_refs == {'P2'}      # reste sélectionnée


def test_suppression_d_une_ligne_en_echec(gestionnaire, test_db_manager):
    from PyQt5.QtWidgets import QTableWidgetItem
    _bloquer(test_db_manager, 'P1')
    gestionnaire.pieces_table.setRowCount(1)
    gestionnaire.pieces_table.setItem(0, 0, QTableWidgetItem('P1'))
    gestionnaire._delete_piece_at_row(0)
    assert 'P1' in _refs(test_db_manager)
    assert gestionnaire.historique == []
    assert gestionnaire.boites and gestionnaire.boites[0][0] == 'alerte'


# ── Groupe d'équivalence ─────────────────────────────────────────────────────

def test_groupe_d_equivalence_historique_des_seuls_succes(gestionnaire, test_db_manager, monkeypatch):
    vraie = test_db_manager.add_equivalence
    monkeypatch.setattr(test_db_manager, 'add_equivalence',
                        lambda a, b, *r, **k: (False, 'refus') if b == 'P2' else vraie(a, b, *r, **k))
    _selectionner(gestionnaire, 'P1', 'P2', 'P3')
    gestionnaire._on_mark_equivalent_group()
    assert len(gestionnaire.historique) == 1
    assert '2 pièces' in gestionnaire.historique[0] and 'P2' not in gestionnaire.historique[0]


def test_groupe_d_equivalence_tout_refuse_pas_d_historique(gestionnaire, test_db_manager, monkeypatch):
    monkeypatch.setattr(test_db_manager, 'add_equivalence', lambda a, b, *r, **k: (False, 'refus'))
    _selectionner(gestionnaire, 'P1', 'P2')
    gestionnaire._on_mark_equivalent_group()
    assert gestionnaire.historique == []
    assert gestionnaire.boites[0][0] == 'alerte'


# ── Terme de recherche illisible ─────────────────────────────────────────────

def _controleur_en_panne():
    from src.ui.table_controller import TableController
    tc = TableController.__new__(TableController)
    tc.parent_window = MagicMock()
    tc.parent_window.search_service.parse_advanced_search.side_effect = RuntimeError('panne')
    tc.db_manager = MagicMock()
    tc.prefetch_timer = Mock()
    tc.filter_widgets = {}
    tc.current_page, tc.page_size = 1, 100
    tc.current_sort_column, tc.current_sort_order = -1, 0
    tc._supersession_term = tc._equivalence_term = None
    tc._noter_ecritures = lambda: None
    tc._current_incomplete_filter = lambda: False
    return tc


def test_terme_illisible_n_est_jamais_une_recherche_vide():
    with pytest.raises(RuntimeError):
        _controleur_en_panne().build_effective_search_term('WW001')


def test_terme_illisible_le_tableau_ne_charge_pas_toute_la_base():
    tc = _controleur_en_panne()
    tc.load_data('WW001')                                # ne remonte pas jusqu'à Qt
    tc.db_manager.load_data.assert_not_called()
    tc.db_manager.count_data.assert_not_called()
    assert 'WW001' in tc.parent_window.statusbar.showMessage.call_args[0][0]


def test_terme_illisible_l_export_n_ecrit_rien(monkeypatch):
    from src.services.export_manager import ExportFormat, ExportManagerService, ExportType
    fenetre = MagicMock()
    fenetre.table_controller = _controleur_en_panne()
    export = ExportManagerService(fenetre)
    monkeypatch.setattr(export, '_get_search_term', lambda: 'WW001')
    for boite in ('show_error', 'show_detailed_error'):
        monkeypatch.setattr(f'src.ui.message_helper.MessageHelper.{boite}', lambda *a, **k: None)
    assert not export.export_data(ExportFormat.CSV, ExportType.QUICK)
    fenetre.db_manager.get_export_data.assert_not_called()


# ── Fermer pendant l'export des fiches reprises ──────────────────────────────

def test_fermer_pendant_l_export_ne_fige_ni_ne_plante(qapp, qtbot):
    from PyQt5 import sip
    from src.services.export_fiches_reprises_service import ResultatExport
    import src.ui.export_fiches_reprises_dialog as mod
    from src.ui.tache_fond import _VIVANTES

    demarre, liberer, fil = threading.Event(), threading.Event(), []

    class Service:
        def dossier(self): return '/tmp'
        def produits(self, *a, **k): return [{'ref_interne': 'R1', 'ref_piece': 'P1', 'id_product': 1,
                                               'lu_le': '', 'exporte_le': ''}]
        def __getattr__(self, nom): return lambda *a, **k: []

        def exporter(self, produits, dossier, un_seul, progression, annule, vers_api=False):
            demarre.set()
            liberer.wait(20)
            return ResultatExport(annule=annule())

    fenetre = Mock()
    fenetre.user_interaction_service.add_to_history = lambda m: fil.append((m, threading.current_thread()))
    d = mod.ExportFichesReprisesDialog(None, service=Service())
    d.main_window = fenetre
    d.exporter()
    assert demarre.wait(5)
    tache = d._export
    debut = time.monotonic()
    d.close()
    assert time.monotonic() - debut < 1, "la fermeture ne doit pas attendre l'export"
    qtbot.waitUntil(lambda: sip.isdeleted(d), timeout=3000)
    assert not sip.isdeleted(tache) and tache.isRunning()
    assert tache.arret.is_set()
    liberer.set()
    qtbot.waitUntil(lambda: bool(fil), timeout=5000)
    assert 'interrompu' in fil[0][0] and fil[0][1] is threading.main_thread()
    qtbot.waitUntil(lambda: tache not in _VIVANTES, timeout=5000)
