"""Page affichée après un rechargement du tableau (choix de l'utilisateur, 2026-12-28).

Un changement de recherche, de filtre de colonne, de filtre de la barre d'état
ou d'une case des bandeaux repart de la première page. Un rechargement du même
périmètre (F5, retour sur la fenêtre, Compléter, saisie, annulation…) garde la
page en cours. La règle est posée une fois, dans TableController.load_data.

Testé sur une vraie fenêtre principale (base temporaire, style global), dans un
processus à part, par les vrais champs et leurs minuteurs.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, os, sqlite3, sys, tempfile, time
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = tempfile.mktemp(suffix='.db')
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
cnx = sqlite3.connect(Config.DB_FILE)
# 400 appareils : fours et hottes alternés, un sur quatre sans marque
cnx.executemany("INSERT INTO appareils(type, manufacturer, ref_modele, commercial_ref) VALUES (?,?,?,?)",
                [('Four' if i % 2 else 'Hotte', '' if i % 4 == 0 else 'Bosch', f'REF{i:03d}', f'C{i:03d}')
                 for i in range(1, 401)])
cnx.commit()
ids = [r[0] for r in cnx.execute("SELECT id FROM appareils ORDER BY id")]
cnx.close()
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv)
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
db = fen.db_manager
# PIECE : 300 appareils ; NOUVELLE remplace ANCIENNE (100 appareils chacune)
for ref, lot in (('PIECE', ids[:300]), ('NOUVELLE', ids[:100]), ('ANCIENNE', ids[100:200])):
    db.create_piece_standalone(ref, 'Tambour')
    pid = db.conn.execute("SELECT id FROM pieces WHERE ref_piece=?", (ref,)).fetchone()[0]
    db.conn.executemany("INSERT INTO piece_associations(piece_id, appareil_id) VALUES (?,?)",
                        [(pid, i) for i in lot])
db.conn.commit()
db.add_supersession('ANCIENNE', 'NOUVELLE')
fen.show()

def attendre(duree=0.05):
    fin = time.monotonic() + duree
    while time.monotonic() < fin:
        app.processEvents()

attendre(0.5)
tc, nav = fen.table_controller, fen.navigation_service
model = tc.model
nav.page_size = tc.page_size = 20
tc.load_data(None)
res = {}

def etat():
    attendre()
    return {'page': tc.current_page, 'nav': nav.current_page, 'champ': tc.page_input.text(),
            'precedent': nav.prev_button.isEnabled(), 'suivant': nav.next_button.isEnabled(),
            'total': tc.total_rows, 'lignes': model.rowCount(),
            'premier': model.get_db_id(0)}

def attendre_chargement(action):
    # Joue l'action et laisse passer les minuteurs de saisie (recherche, filtre)
    action()
    attendre(1.2)

def aller(page):
    # Le préchargement de la page suivante a le temps de se faire
    nav.go_to_page(page)
    attendre(0.3)
    assert tc.current_page == page, (page, tc.current_page, tc.total_pages)

def cas(nom, action, page=4):
    aller(page)
    attendre_chargement(action)
    res[nom] = etat()

champ_type = tc.filter_widgets[0]

# ── Changements de périmètre ─────────────────────────────────────────────────
cas('filtre_pose', lambda: champ_type.setCurrentText('Four'))
cas('filtre_modifie', lambda: champ_type.setCurrentText('Hotte'))
cas('filtre_vide', lambda: champ_type.setCurrentText(''))
attendre_chargement(lambda: champ_type.setCurrentText('Four'))
cas('raz_filtres', tc._clear_all_column_filters)
cas('recherche_posee', lambda: fen.search_input.setText('PIECE'))
cas('recherche_modifiee', lambda: fen.search_input.setText('NOUVELLE'))
cas('bandeau_succession', tc._toggle_supersession_bypass)
cas('recherche_etendue', lambda: tc.extend_search_btn.setChecked(True))
tc.extend_search_btn.setChecked(False)
cas('recherche_videe', lambda: fen.search_input.setText(''))
cas('incompletes_posees', fen.sorting_filtering_service.toggle_incomplete_filter)
cas('incompletes_retirees', fen.sorting_filtering_service.toggle_incomplete_filter, page=3)

# Un filtre mène à la même page que sans préchargement : contenu relu en base
attendre_chargement(lambda: champ_type.setCurrentText('Four'))
res['filtre_suivant'] = (nav.next_page(), etat())[1]
attendu = db.load_data(None, {0: 'Four'}, 20, 20, -1, 'ASC', False)
res['filtre_suivant_attendu'] = [attendu[0][0], len(attendu)]

# ── Même périmètre : page gardée, sous filtre et sous recherche ──────────────
attendre_chargement(lambda: fen.search_input.setText('PIECE'))
cas('f5', fen._refresh_application)
cas('retour_fenetre', lambda: fen.rafraichissement_tableau.recharger('essai'))
cas('force', fen._force_refresh_display)
cas('completer', fen._completer_tableau)
def saisir():
    model.setData(model.index(1, 6), 'note', Qt.EditRole)
cas('saisie', saisir)
cas('annuler', fen._undo)
cas('retablir', fen._redo)
cas('tri', lambda: tc._on_header_click(2))
cas('meme_recherche', lambda: tc.load_data('PIECE ', is_search=True))
cas('raz_sans_filtre_change', lambda: tc.load_data(tc.current_search_term, is_search=True))
cas('page_suivante', nav.next_page)
cas('taille_page', lambda: nav.change_page_size('50'), page=2)

# ── Bornage : des appareils disparaissent sous la dernière page ──────────────
nav.page_size = tc.page_size = 20
attendre_chargement(lambda: (champ_type.setCurrentText(''), fen.search_input.setText('')))
aller(20)
for i in ids[:50]:
    db.delete_appareil(i)
fen._refresh_application()
res['bornage'] = etat()

# ── Suppression d'appareils pendant une recherche par pièce et un filtre ─────
from PyQt5.QtCore import QItemSelection, QItemSelectionModel
service = fen.database_operations_service
service._confirm_deletion = lambda n, sur_oui: sur_oui()      # « Oui »

def supprimer(lignes):
    sel = QItemSelection()
    for l in lignes:
        sel.select(model.index(l, 0), model.index(l, 3))
    fen.table.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)
    service.delete_selected_devices()

def ecran_egal_base():
    en_base = dict(db.conn.execute("SELECT id, notes FROM appareils"))
    return all((model.data(model.index(l, 6)) or '') == (en_base[model.get_db_id(l)] or '')
               for l in range(model.rowCount()))

def perimetre():
    fours = all(model.data(model.index(l, 0)) == 'Four' for l in range(model.rowCount()))
    return [fen.search_input.text(), tc.current_search_term, fours]

attendre_chargement(lambda: (champ_type.setCurrentText('Four'), fen.search_input.setText('PIECE')))
aller(4)
res['avant_suppression'] = etat()
supprime, garde = model.get_db_id(2), model.get_db_id(3)
model.setData(model.index(3, 6), 'note gardée', Qt.EditRole)
model.setData(model.index(2, 6), 'note supprimée', Qt.EditRole)
attendre()
supprimer([2])
res['suppression'] = etat()
res['suppression_perimetre'] = perimetre()
# Annuler : la suppression ne s'annule pas ; l'action annulée est la dernière
# saisie, ici sur l'appareil supprimé, puis celle d'avant sur l'appareil gardé
def notes(i):
    l = db.conn.execute("SELECT notes FROM appareils WHERE id=?", (i,)).fetchone()
    return l[0] or '' if l else None
fen._undo()
res['annuler_supprime'] = [etat(), notes(supprime), notes(garde), ecran_egal_base()]
fen._undo()
res['annuler_garde'] = [etat(), notes(supprime), notes(garde), ecran_egal_base()]

# Dernière page vidée : retour à celle d'avant
aller(tc.total_pages)
res['derniere_page'] = etat()
supprimer(range(model.rowCount()))
res['derniere_page_videe'] = etat()
res['derniere_page_perimetre'] = perimetre()

print('RESULTAT' + json.dumps(res))
sys.stdout.flush()
os._exit(0)
"""


@pytest.fixture(scope='module')
def res():
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    sortie = subprocess.run([sys.executable, '-c', _SCRIPT], cwd=RACINE, env=env,
                            capture_output=True, text=True, timeout=180)
    lignes = [l for l in sortie.stdout.splitlines() if l.startswith('RESULTAT')]
    assert lignes, sortie.stdout[-2000:] + sortie.stderr[-4000:]
    return json.loads(lignes[0][len('RESULTAT'):])


@pytest.mark.parametrize('cas, total', [
    ('filtre_pose', 200), ('filtre_modifie', 200), ('filtre_vide', 400), ('raz_filtres', 400),
    ('recherche_posee', 300), ('recherche_modifiee', 200), ('bandeau_succession', 100),
    ('recherche_etendue', 100), ('recherche_videe', 400),
    ('incompletes_posees', 100), ('incompletes_retirees', 400),
])
def test_un_changement_repart_de_la_premiere_page(res, cas, total):
    e = res[cas]
    assert e['total'] == total                      # le changement a bien eu lieu
    assert (e['page'], e['nav'], e['champ']) == (1, 1, '1')
    assert (e['precedent'], e['suivant'], e['lignes']) == (False, True, 20)


def test_suivant_apres_un_filtre_montre_la_deuxieme_page(res):
    e = res['filtre_suivant']
    assert (e['page'], e['champ']) == (2, '2')
    assert [e['premier'], e['lignes']] == res['filtre_suivant_attendu']


@pytest.mark.parametrize('cas', [
    'f5', 'retour_fenetre', 'force', 'completer', 'saisie', 'annuler', 'retablir', 'tri',
    'meme_recherche', 'raz_sans_filtre_change',
])
def test_meme_perimetre_garde_la_page(res, cas):
    e = res[cas]
    assert e['total'] == 150                        # PIECE + filtre « Four »
    assert (e['page'], e['nav'], e['champ']) == (4, 4, '4')
    assert (e['precedent'], e['suivant'], e['lignes']) == (True, True, 20)


def test_navigation_et_taille_de_page_inchangees(res):
    assert (res['page_suivante']['page'], res['page_suivante']['champ']) == (5, '5')
    # Changer le nombre de lignes par page revenait déjà à la première
    assert (res['taille_page']['page'], res['taille_page']['lignes']) == (1, 50)


def test_page_ramenee_si_des_appareils_disparaissent(res):
    e = res['bornage']
    assert (e['total'], e['page'], e['champ']) == (350, 18, '18')
    assert e['lignes'] == 10


# ── Suppression ──────────────────────────────────────────────────────────────

def test_supprimer_garde_la_recherche_le_filtre_et_la_page(res):
    assert (res['avant_suppression']['total'], res['avant_suppression']['page']) == (125, 4)
    e = res['suppression']
    assert (e['total'], e['page'], e['champ'], e['lignes']) == (124, 4, '4', 20)
    assert res['suppression_perimetre'] == ['PIECE', 'PIECE', True]


def test_supprimer_toute_la_derniere_page(res):
    assert (res['derniere_page']['page'], res['derniere_page']['lignes']) == (7, 4)
    e = res['derniere_page_videe']
    assert (e['total'], e['page'], e['champ'], e['lignes']) == (120, 6, '6', 20)
    assert res['derniere_page_perimetre'] == ['PIECE', 'PIECE', True]


def test_annuler_apres_une_suppression(res):
    """Rien ne ressuscite ni ne déborde sur l'appareil qui a pris la ligne."""
    e, supprime, garde, ecran_juste = res['annuler_supprime']
    assert (e['total'], e['page']) == (124, 4)
    assert (supprime, garde, ecran_juste) == (None, 'note gardée', True)
    e, supprime, garde, ecran_juste = res['annuler_garde']
    assert (e['total'], e['page']) == (124, 4)
    assert (supprime, garde, ecran_juste) == (None, '', True)
