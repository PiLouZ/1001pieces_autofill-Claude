"""Gestionnaire de pièces : trois défauts trouvés à la lecture du lot 5 (2026-12-28).

- « Exporter la sélection (N) » oubliait, sans le dire, les pièces sélectionnées
  que la recherche ou le filtre en cours cachait.
- « Modifier la pièce » se fermait avant de vérifier la saisie : référence vide,
  invalide ou déjà prise, tout ce qui venait d'être tapé était perdu.
- « Actualiser (F5) » : la touche F5 ne faisait rien.
"""

import csv
import time

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QMessageBox


def _vider_boucle(qapp, duree=0.05):
    fin = time.monotonic() + duree
    while time.monotonic() < fin:
        qapp.processEvents()


def _attendre(qapp, condition, delai=10.0):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        qapp.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def db(test_db_manager):
    for ref, libelle in (('JOINT1', 'Joint'), ('POMPE1', 'Pompe'), ('POMPE2', 'Pompe')):
        test_db_manager.create_piece_standalone(ref, libelle)
    return test_db_manager


@pytest.fixture
def fenetre(qapp, db):
    import src.ui.pieces_manager as pm
    fen = pm.PiecesManagerWindow(None, db)
    fen.show()
    assert _attendre(qapp, lambda: fen._data_loaded and not fen._loading_phase
                     and not (fen._tache_comptages and fen._tache_comptages.isRunning()))
    yield fen
    fen.close()
    _vider_boucle(qapp, 0.15)


@pytest.fixture
def messages(monkeypatch):
    """Avertissements retenus, avec leur fenêtre parente (jamais de vraie boîte)."""
    recus = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        staticmethod(lambda parent, titre, texte, *a: recus.append((parent, titre, texte))))
    monkeypatch.setattr(QMessageBox, 'information', staticmethod(lambda *a, **k: None))
    return recus


# ── Exporter la sélection ────────────────────────────────────────────────────

def _exporter(fenetre, monkeypatch, tmp_path):
    import src.ui.pieces_manager as pm
    fichier = tmp_path / 'selection.csv'
    monkeypatch.setattr(pm, 'choisir_fichier_a_enregistrer',
                        lambda parent, titre, chemin, filtre, suite: suite(str(fichier)))
    fenetre._export_selected_pieces()
    with open(fichier, encoding='utf-8', newline='') as f:
        return [ligne[0] for ligne in csv.reader(f, delimiter=';')][1:]


def test_exporte_aussi_les_pieces_cachees_par_la_recherche(fenetre, messages, monkeypatch, tmp_path):
    fenetre._sticky_selected_refs = {'JOINT1', 'POMPE1'}
    fenetre.search_input.setText('pompe')
    assert [r[0] for r in fenetre._get_filtered_data()] == ['POMPE1', 'POMPE2']
    assert fenetre.btn_export_selection.text() == 'Exporter la sélection (2)'
    assert _exporter(fenetre, monkeypatch, tmp_path) == ['JOINT1', 'POMPE1']


def test_exporte_aussi_les_pieces_cachees_par_un_filtre(fenetre, messages, monkeypatch, tmp_path):
    fenetre._sticky_selected_refs = {'JOINT1', 'POMPE1'}
    fenetre._active_filter = 'unlabeled' if 'unlabeled' in fenetre._FILTRES_STATUT else 'inconsistent'
    assert fenetre._get_filtered_data() == []
    assert _exporter(fenetre, monkeypatch, tmp_path) == ['JOINT1', 'POMPE1']


# ── Modifier la pièce ────────────────────────────────────────────────────────

@pytest.fixture
def modifier(fenetre, qapp):
    """Ouvre « Modifier la pièce » sur JOINT1, avec un libellé tout juste tapé."""
    from src.ui.pieces_manager import PieceEditDialog
    fenetre._do_edit_piece('JOINT1', 'Joint')
    dlg = [d for d in fenetre.findChildren(PieceEditDialog) if d.isVisible()][-1]
    dlg.desc_input.setText('Joint de hublot')
    dlg.second_input.setText('Manchette')
    yield dlg
    dlg.close()
    _vider_boucle(qapp, 0.15)


@pytest.mark.parametrize('saisie, attendu', [
    ('', 'ne peut pas être vide'),
    ('A||B', "'||' ou '&&'"),
    ('POMPE1', "existe déjà"),
])
def test_saisie_gardee_si_la_reference_est_refusee(modifier, messages, db, saisie, attendu):
    modifier.ref_input.setText(saisie)
    modifier.accept()
    assert len(messages) == 1 and attendu in messages[0][2]
    assert messages[0][0] is modifier            # le message s'ouvre sur la fenêtre restée ouverte
    assert modifier.isVisible()
    assert modifier.get_values()[:2] == (saisie, 'Joint de hublot')
    assert modifier.second_libelle() == 'Manchette'
    assert db.get_descriptions(['JOINT1', 'POMPE1']) == {'JOINT1': 'Joint', 'POMPE1': 'Pompe'}


def test_corriger_puis_sauvegarder(modifier, messages, db):
    modifier.ref_input.setText('')
    modifier.accept()
    assert modifier.isVisible()
    modifier.ref_input.setText('JOINT1B')
    modifier.accept()
    assert not modifier.isVisible()
    assert len(messages) == 1
    assert db.get_descriptions(['JOINT1B']) == {'JOINT1B': 'Joint de hublot'}
    assert db.get_second_libelle('JOINT1B') == 'Manchette'


def test_effacer_le_libelle_repondre_non_garde_la_saisie(modifier, messages, db, monkeypatch):
    import src.ui.pieces_manager as pm
    questions = []
    monkeypatch.setattr(pm, 'demander_oui_non',
                        lambda parent, titre, texte, sur_oui, **k: questions.append(sur_oui))
    modifier.desc_input.clear()
    modifier.accept()
    assert len(questions) == 1 and modifier.isVisible()      # « Non » : rien d'autre ne se passe
    assert db.get_descriptions(['JOINT1']) == {'JOINT1': 'Joint'}
    questions[0]()                                           # « Oui »
    assert not modifier.isVisible()
    assert not db.get_descriptions(['JOINT1']).get('JOINT1')


def test_annuler_ferme_sans_enregistrer(modifier, messages, db):
    modifier.reject()
    assert not modifier.isVisible() and messages == []
    assert db.get_descriptions(['JOINT1']) == {'JOINT1': 'Joint'}


# ── F5 ───────────────────────────────────────────────────────────────────────

def test_f5_actualise_la_liste(fenetre, qapp, db):
    fenetre.activateWindow()
    assert _attendre(qapp, fenetre.isActiveWindow)
    db.create_piece_standalone('AJOUT', 'Ajoutée ailleurs')
    assert 'AJOUT' not in {r[0] for r in fenetre.all_pieces_data}
    for champ in (fenetre.search_input, fenetre.pieces_table):    # quel que soit le champ actif
        champ.setFocus()
        db.create_piece_standalone(f'AJOUT_{type(champ).__name__}', 'Ajoutée ailleurs')
        QTest.keyClick(champ, Qt.Key_F5)
        _vider_boucle(qapp)
        assert f'AJOUT_{type(champ).__name__}' in {r[0] for r in fenetre.all_pieces_data}
