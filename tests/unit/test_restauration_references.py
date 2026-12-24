"""Restauration des références amputées par le ménage des marques (2026-12-24)."""

import importlib.util
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from src.core.config import Config
from src.data.database_manager import DatabaseManager
from src.services.menage_marques_service import LigneMenage
from src.services.restauration_references_service import (
    COLONNES, RestaurationReferencesService, calculer_restauration, ecrire_liste, lire_liste)

RACINE = Path(__file__).resolve().parents[2]

APPAREILS = [
    # id, type, marque, ref_modele, commercial_ref, created_at
    (1, 'Four', 'Edson', 'FEE10NB', 'FEE10NB', '2026-09-07'),
    (2, 'Cuisinière', 'Edson', 'EDSON FEE10NB', 'FEE10NB EDSON', '2026-12-14'),   # type repris
    (3, 'Four', 'Smeg', 'ST1', 'ST1', '2025-01-01'),                              # sans doublon
    (4, 'Four', 'Smeg', 'ST2', 'ST2', '2025-01-01'),
    (5, '', 'SMEG', 'SMEG ST2', 'ST2 SMEG', '2026-12-01'),                        # type vide : ignoré
    (6, 'Lave-linge', 'Bellavita', 'LF1', 'LF1', '2026-09-30'),
    (7, 'Lave-linge', 'BSK', 'BSK LF1', 'LF1 BSK', '2026-12-17'),                 # autre marque
    (8, 'Four', 'Smeg', 'ST3-MAIN', 'ST3', '2025-01-01'),                         # changé depuis
    (9, 'Four', 'Concorde', 'C1', 'C1', '2025-01-01'),
    (10, 'Hotte', 'Brandt', 'ST1', 'ST1', '2025-01-01'),                          # garde sa décision
]


def _menage(ident, marque, ref):
    return [LigneMenage('reference', ident, marque, 'ref_modele', f'{marque.upper()} {ref}', ref),
            LigneMenage('reference', ident, marque, 'commercial_ref', f'{ref} {marque.upper()}', ref)]


MENAGE = [LigneMenage('marque', 9, 'Concord', 'manufacturer', 'Concord', 'Concorde'),
          *_menage(1, 'Edson', 'FEE10NB'), *_menage(3, 'Smeg', 'ST1'), *_menage(4, 'Smeg', 'ST2'),
          *_menage(6, 'BSK', 'LF1'), *_menage(8, 'Smeg', 'ST3'), *_menage(99, 'Smeg', 'ST9')]


def _liste():
    return calculer_restauration(MENAGE, APPAREILS,
                                 lambda cles: {('EDSON FEE10NB', 'FEE10NB EDSON'): 'Agora'})


@pytest.fixture
def db(tmp_path):
    chemin = str(tmp_path / 'restauration.db')
    origine = Config.DB_FILE
    Config.DB_FILE = chemin
    base = DatabaseManager(chemin)
    cnx = sqlite3.connect(chemin)
    cnx.executemany(f"INSERT INTO appareils({', '.join(COLONNES)}) VALUES (?, ?, ?, ?, ?, ?)", APPAREILS)
    cnx.executemany("INSERT INTO pieces(id, ref_piece) VALUES (?, ?)", [(1, 'P1'), (2, 'P2'), (3, 'P3')])
    cnx.executemany("INSERT INTO piece_associations(piece_id, appareil_id) VALUES (?, ?)",
                    [(1, 1), (2, 1), (2, 2), (3, 2)])
    cnx.execute("INSERT INTO reference_decisions(ref_modele, decision) VALUES ('ST1', 'DISTINCT')")
    cnx.commit()
    cnx.close()
    yield base
    base.close()
    Config.DB_FILE = origine


def _appareils(db):
    return {r[0]: r[1:] for r in db.execute_query(
        "SELECT id, type, manufacturer, ref_modele, commercial_ref FROM appareils")}


def test_liste_garde_l_ancien_et_prend_le_type_du_plus_recent():
    par = {l.id: l for l in _liste()}
    assert set(par) == {1, 3, 4, 6}
    assert (par[1].doublon, par[1].type_avant, par[1].type_apres) == (2, 'Four', 'Cuisinière')
    assert (par[1].source, par[1].remarque) == ('Agora', '')
    assert (par[4].doublon, par[4].type_apres) == (5, 'Four')
    assert par[6].doublon is None and 'autre marque' in par[6].remarque
    assert par[3].source == 'aucune' and par[3].remarque


def test_doublon_plus_ancien_non_fusionne():
    appareils = [a if a[0] != 2 else (*a[:5], '2020-01-01') for a in APPAREILS]
    ligne = next(l for l in calculer_restauration(MENAGE, appareils, lambda c: {}) if l.id == 1)
    assert ligne.doublon is None and 'plus ancien' in ligne.remarque


def test_liste_relue_identique_et_controlee(tmp_path):
    chemin = tmp_path / 'liste.csv'
    ecrire_liste(chemin, _liste())
    assert lire_liste(chemin) == _liste()
    ecrire_liste(chemin, _liste() + _liste()[:1])
    with pytest.raises(ValueError, match="deux fois"):
        lire_liste(chemin)


def test_restauration_fusion_et_second_passage(db):
    service = RestaurationReferencesService(db)
    bilan = service.executer(_liste())
    assert bilan.ecrit and bilan.comptage_conforme and len(bilan.fusions) == 2
    app = _appareils(db)
    assert app[1] == ('Cuisinière', 'Edson', 'EDSON FEE10NB', 'FEE10NB EDSON')
    assert app[4] == ('Four', 'Smeg', 'SMEG ST2', 'ST2 SMEG')
    assert 2 not in app and 5 not in app and 7 in app
    assert app[8][2] == 'ST3-MAIN' and app[9][1] == 'Concorde'
    assert sorted(r[0] for r in db.execute_query(
        "SELECT piece_id FROM piece_associations WHERE appareil_id = 1")) == [1, 2, 3]
    assert db.execute_query("SELECT COUNT(*) FROM piece_associations")[0][0] == 3
    assert sorted(r[0] for r in db.execute_query(
        "SELECT ref_modele FROM reference_decisions")) == ['SMEG ST1', 'ST1']
    histo = db.execute_query("SELECT action_type, field_name, new_value FROM modifications_history")
    assert ('edit', 'Type', 'Cuisinière') in histo
    assert sum(h[0] == 'delete' for h in histo) == 2

    second = service.preparer(_liste())
    assert not second.a_faire and not second.ignorees and len(second.deja_faites) == 4


def test_changement_depuis_la_liste_non_ecrase(db):
    db.update_multiple_cells_batch({2: {'type': 'Hotte'}, 3: {'ref_modele': 'ST1-B'}})
    bilan = RestaurationReferencesService(db).executer(_liste())
    assert {l.id for l, _ in bilan.ignorees} == {1, 3}
    app = _appareils(db)
    assert app[1][2] == 'FEE10NB' and 2 in app and app[3][2] == 'ST1-B'


def test_type_garde_a_la_main(db):
    ligne = next(l for l in _liste() if l.id == 1)
    sans_remarque = replace(ligne, type_apres='Four')
    service = RestaurationReferencesService(db)
    assert service.preparer([sans_remarque]).ignorees
    service.executer([replace(sans_remarque, remarque='type gardé : pièces de four')])
    app = _appareils(db)
    assert app[1][0] == 'Four' and app[1][2] == 'EDSON FEE10NB' and 2 not in app


def test_echec_n_ecrit_rien(db):
    avant = _appareils(db)
    ligne = (1, 'FEE10NB', 'EDSON FEE10NB', 'FEE10NB EDSON', None, 2)
    assert not db.restaurer_appareils([ligne], [("incomplet",)])
    assert _appareils(db) == avant


def test_ancien_menage_verrouille(db, tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location('menage', RACINE / 'scripts' / 'menage_marques.py')
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    avant = _appareils(db)
    monkeypatch.setattr('sys.argv', ['menage', '--base', db.db_file, '--ecrire', '--oui'])
    assert script.main() == 1
    assert 'REFUSÉ' in capsys.readouterr().out
    monkeypatch.setattr('sys.argv', ['menage', 'liste', '--base', db.db_file])
    assert script.main() == 1            # n'écrase pas la liste figée
    assert _appareils(db) == avant
