"""Annuler / Rétablir sur un appareil hors de l'écran (lot 7, 2026-12-28).

La base était modifiée sans que rien ne le dise quand l'appareil n'était pas dans
le tableau (autre page, filtre, recherche). Un message l'annonce désormais en bas
de la fenêtre, sans changer la page, la recherche ni le filtre ; un appareil
supprimé ou une écriture refusée n'est jamais annoncé comme une réussite.

Testé sur une vraie fenêtre principale (base temporaire, style global), dans un
processus à part.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, os, sqlite3, sys, tempfile
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = tempfile.mktemp(suffix='.db')
from src.data.database_manager import DatabaseManager, DatabaseError
DatabaseManager(Config.DB_FILE)
cnx = sqlite3.connect(Config.DB_FILE)
# WW001 en dernier : le tableau montre d'abord les appareils les plus récents
cnx.executemany("INSERT INTO appareils(type, manufacturer, ref_modele) VALUES (?,?,?)",
                [('Four' if i % 2 else 'Hotte', 'Bosch', f'WW{i:03d}') for i in range(120, 0, -1)])
cnx.commit(); cnx.close()
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv)
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.show()

def attendre(n=5):
    for _ in range(n):
        app.processEvents()

attendre(40)
tc, db, nav, barre = fen.table_controller, fen.db_manager, fen.navigation_service, fen.statusbar
model = tc.model
res = {}
nav.page_size = tc.page_size = 50
tc.load_data(None); attendre()
ids = {r[1]: r[0] for r in db.conn.execute("SELECT id, ref_modele FROM appareils")}

def en_base(ref, champ='notes'):
    ligne = db.conn.execute(f"SELECT {champ} FROM appareils WHERE id=?", (ids[ref],)).fetchone()
    return None if ligne is None else ligne[0] or ''

def saisir(ref, col, valeur):
    model.setData(model.index(model.find_row_by_db_id(ids[ref]), col), valeur, Qt.EditRole)
    attendre()

def cellule(ref, col):
    return model.data(model.index(model.find_row_by_db_id(ids[ref]), col)) or ''

def jouer(action):
    # Message affiché par l'action elle-même
    barre.clearMessage()
    action()
    return barre.currentMessage()

def etat():
    return [tc.current_page, tc.total_rows, model.rowCount(), model.get_db_id(0),
            tc.current_search_term, fen.search_input.text()]

def filtrer_type(texte):
    champ = tc.filter_widgets[0]
    champ.blockSignals(True); champ.setCurrentText(texte); champ.blockSignals(False)
    tc.pending_column_filter = (0, texte)
    tc._perform_delayed_column_filter()
    attendre()

# 1. Appareil affiché : rien de nouveau
saisir('WW001', 6, 'note')
res['affiche'] = [jouer(fen._undo), en_base('WW001'), jouer(fen._redo), en_base('WW001')]

# 2. Autre page
nav.go_to_page(2); attendre()
avant = etat()
res['page'] = [jouer(fen._undo), en_base('WW001'), jouer(fen._redo), en_base('WW001')]
res['page_inchangee'] = etat() == avant

# 3. Filtre de colonne qui cache l'appareil
nav.go_to_page(1); attendre()
filtrer_type('Hotte')
avant = etat()
res['filtre'] = [jouer(fen._undo), en_base('WW001')]
res['filtre_inchange'] = etat() == avant and tc._live_column_filters() != {}
tc.clear_column_filters(); tc.load_data(None); attendre()

# 4. Référence elle-même annulée : l'appareil est nommé tel qu'il est redevenu
saisir('WW002', 2, 'WW002X')
nav.go_to_page(2); attendre()
res['reference'] = jouer(fen._undo)
nav.go_to_page(1); attendre()

# 5. Actions groupées
def grouper(cellules):
    fen._undo_groupe = []
    for ref, col, valeur in cellules:
        saisir(ref, col, valeur)
    actions, fen._undo_groupe = fen._undo_groupe, None
    fen.undo_manager.add_action({'type': 'cell_edits', 'actions': actions})

grouper([('WW003', 6, 'a'), ('WW004', 6, 'b'), ('WW005', 6, 'c')])
res['groupe_affiche'] = [jouer(fen._undo), jouer(fen._redo)]
nav.go_to_page(2); attendre()
messages = []
barre.messageChanged.connect(messages.append)
barre.clearMessage(); del messages[:]
fen._undo()
res['groupe'] = [list(messages), [en_base(r) for r in ('WW003', 'WW004', 'WW005')]]
barre.messageChanged.disconnect(messages.append)
fen._redo(); attendre()

# 6. Un appareil du groupe supprimé entre-temps, puis tous
db.conn.execute("DELETE FROM appareils WHERE id=?", (ids['WW003'],)); db.conn.commit()
res['groupe_un_supprime'] = [jouer(fen._undo), en_base('WW004')]
db.conn.execute("DELETE FROM appareils WHERE id IN (?,?)", (ids['WW004'], ids['WW005'])); db.conn.commit()
res['groupe_tous_supprimes'] = jouer(fen._redo)

# 7. Un appareil affiché et un autre qui ne l'est pas ; plusieurs champs d'un seul
nav.go_to_page(1); attendre()
grouper([('WW006', 6, 'x'), ('WW007', 6, 'y')])
db.conn.execute("UPDATE appareils SET type='Cave' WHERE id=?", (ids['WW007'],)); db.conn.commit()
filtrer_type('Cave')
res['groupe_mixte'] = jouer(fen._undo)
tc.clear_column_filters(); tc.load_data(None); attendre()
grouper([('WW008', 0, 'Cave'), ('WW008', 6, 'z')])
nav.go_to_page(2); attendre()
res['deux_champs'] = jouer(fen._undo)

# 8. Écriture refusée : hors de l'écran, puis affiché (l'écran garde la valeur de la base)
nav.go_to_page(1); attendre()
saisir('WW010', 6, 'gardee')
vraie = db.update_cell
def refuse(*a):
    raise DatabaseError('base verrouillée')
db.update_cell = refuse
nav.go_to_page(2); attendre()
res['refus'] = [jouer(fen._undo), en_base('WW010')]
nav.go_to_page(1); attendre()
fen.undo_manager.current_index += 1
res['refus_affiche'] = [jouer(fen._undo), en_base('WW010'), cellule('WW010', 6)]
db.update_cell = vraie

print("RES=" + json.dumps(res, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
"""


@pytest.fixture(scope='module')
def res(tmp_path_factory):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
               AUTOFILL_LOG_DIR=str(tmp_path_factory.mktemp('logs')))
    proc = subprocess.run([sys.executable, '-c', _SCRIPT], cwd=RACINE, env=env,
                          capture_output=True, text=True, timeout=120)
    lignes = [l for l in proc.stdout.splitlines() if l.startswith('RES=')]
    assert lignes, proc.stdout[-2000:] + proc.stderr[-3000:]
    return json.loads(lignes[0][4:])


def test_appareil_affiche_aucun_message(res):
    assert res['affiche'] == ['', '', '', 'note']
    assert res['groupe_affiche'] == ['', '']


def test_autre_page_annonce_et_ne_bouge_pas(res):
    assert res['page'] == ['Annulé sur WW001 : Notes', '', 'Rétabli sur WW001 : Notes', 'note']
    assert res['page_inchangee']


def test_filtre_annonce_et_reste_en_place(res):
    assert res['filtre'] == ['Annulé sur WW001 : Notes', '']
    assert res['filtre_inchange']


def test_reference_annulee_nomme_l_appareil_actuel(res):
    assert res['reference'] == 'Annulé sur WW002 : Référence modèle'


def test_action_groupee_un_seul_message(res):
    assert res['groupe'] == [['Annulé sur 3 appareils : Notes'], ['', '', '']]
    assert res['groupe_mixte'] == 'Annulé sur 2 appareils, dont 1 non affiché : Notes'
    assert res['deux_champs'] == 'Annulé sur WW008 : Type, Notes'


def test_appareil_supprime_jamais_annonce_reussi(res):
    assert res['groupe_un_supprime'] == [
        'Annulé sur 2 appareils : Notes ; 1 appareil supprimé entre-temps', '']
    assert res['groupe_tous_supprimes'] == 'Rétablissement impossible : 3 appareils supprimés entre-temps'


def test_ecriture_refusee_jamais_annoncee_reussie(res):
    attendu = 'Annulation impossible : enregistrement refusé pour WW010 (Notes)'
    assert res['refus'] == [attendu, 'gardee']
    assert res['refus_affiche'] == [attendu, 'gardee', 'gardee']
