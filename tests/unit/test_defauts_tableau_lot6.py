"""Tableau principal : cinq défauts trouvés à la lecture du lot 5 (2026-12-28).

1. Un filtre ou une recherche posé depuis une page éloignée annonçait des
   appareils sans afficher une seule ligne (décalage calculé avant de ramener
   la page dans les bornes), et le champ de page gardait l'ancien numéro.
2. « Compléter » pendant une recherche ramenait le tableau à toute la base,
   le champ de recherche gardant le terme.
3. Annuler / Rétablir après un tri ou un changement de page écrivait la valeur
   à l'écran sur l'appareil qui occupait désormais la ligne.
4. Copier plusieurs blocs de cellules (Cmd+clic) copiait tout le rectangle qui
   les englobe, lignes et cellules non sélectionnées comprises.
5. Un rafraîchissement forcé refaisait les largeurs de colonnes choisies.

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
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
cnx = sqlite3.connect(Config.DB_FILE)
# 300 appareils : 150 fours, 149 hottes, et un appareil sans type ni marque que
# « Compléter » sait remplir (même référence que le premier)
cnx.executemany("INSERT INTO appareils(type, manufacturer, ref_modele, commercial_ref) VALUES (?,?,?,?)",
                [('Four' if i % 2 else 'Hotte', 'Bosch', f'REF{i:03d}', f'C{i:03d}') for i in range(1, 300)]
                + [('', '', 'REF001', 'INCOMPLET')])
cnx.commit(); cnx.close()
from PyQt5.QtCore import Qt, QItemSelection, QItemSelectionModel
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
tc, table, db, nav = fen.table_controller, fen.table, fen.db_manager, fen.navigation_service
model = tc.model
res = {}

def taille(n):
    nav.page_size = tc.page_size = n

def repartir():
    # Toute la base, sans tri, première page
    tc.clear_column_filters()
    fen.search_input.blockSignals(True); fen.search_input.setText(''); fen.search_input.blockSignals(False)
    tc.current_sort_column, tc.current_sort_order = -1, Qt.AscendingOrder
    tc.current_page = nav.current_page = 1
    tc.load_data(None)
    attendre()

def filtrer_type(texte):
    champ = tc.filter_widgets[0]
    champ.blockSignals(True); champ.setCurrentText(texte); champ.blockSignals(False)
    tc.pending_column_filter = (0, texte)
    tc._perform_delayed_column_filter()
    attendre()

def etat():
    return {'page': tc.current_page, 'pages': tc.total_pages, 'total': tc.total_rows,
            'lignes': model.rowCount(), 'champ_page': tc.page_input.text(),
            'precedent': nav.prev_button.isEnabled()}

def cellule(r, c):
    return model.data(model.index(r, c)) or ''

def en_base(i, champ):
    return db.conn.execute(f"SELECT {champ} FROM appareils WHERE id=?", (i,)).fetchone()[0] or ''

ids = {r[1]: r[0] for r in db.conn.execute("SELECT id, commercial_ref FROM appareils")}
for ref in ('C001', 'C002', 'INCOMPLET'):
    db.add_piece('PIECE-RARE', ids[ref], 'Tambour')

# ── 1. Page éloignée, puis filtre, puis recherche ────────────────────────────
taille(50)
repartir()
nav.go_to_page(6)
attendre()
res['page_6'] = etat()
filtrer_type('Four')
res['filtre'] = etat()
nav.previous_page()
attendre()
res['filtre_precedent'] = etat()

repartir()
nav.go_to_page(6)
fen.search_input.blockSignals(True); fen.search_input.setText('PIECE-RARE'); fen.search_input.blockSignals(False)
tc.pending_search_term = 'PIECE-RARE'
tc._perform_delayed_search()
attendre()
res['recherche'] = etat()

# ── 2. « Compléter » pendant cette recherche ─────────────────────────────────
res['avant_completer'] = sorted(cellule(r, 3) for r in range(model.rowCount()))
fen._completer_tableau()
attendre()
res['apres_completer'] = sorted(cellule(r, 3) for r in range(model.rowCount()))
res['champ_recherche'] = fen.search_input.text()
res['type_complete'] = [en_base(ids['INCOMPLET'], 'type'), en_base(ids['INCOMPLET'], 'manufacturer')]

# ── 3. Annuler / Rétablir après un tri, puis après un changement de page ─────
def ecran_egal_base():
    return all(cellule(r, 6) == en_base(model.get_db_id(r), 'notes') for r in range(model.rowCount()))

repartir()
edite = model.get_db_id(0)
model.setData(model.index(0, 6), 'ma note', Qt.EditRole)
attendre()
tc.current_sort_column, tc.current_sort_order = 2, Qt.DescendingOrder
tc._apply_database_sort()
attendre()
res['tri_ligne_0_autre'] = model.get_db_id(0) != edite
fen._undo(); attendre()
res['annule_apres_tri'] = [en_base(edite, 'notes'), ecran_egal_base()]
fen._redo(); attendre()
res['retabli_apres_tri'] = [en_base(edite, 'notes'), ecran_egal_base()]

# Même page, appareil déplacé : la valeur suit l'appareil, sans rechargement, même
# au-delà des 200 lignes révélées au départ (les autres viennent en défilant)
taille(-1)
tc.load_data(None); attendre()
ligne = model.find_row_by_db_id(edite)
res['ligne_pas_encore_revelee'] = ligne >= model.rowCount()
fen._undo(); attendre()
model.reveal_row(ligne)
res['suit_appareil'] = [ligne != 0, cellule(ligne, 6), ecran_egal_base()]
fen._redo(); attendre()
res['suit_appareil_retabli'] = [cellule(ligne, 6), ecran_egal_base()]

# Appareil absent de la page affichée
taille(50)
repartir()
edite2 = model.get_db_id(3)
model.setData(model.index(3, 6), 'page un', Qt.EditRole)
attendre()
nav.go_to_page(2); attendre()
fen._undo(); attendre()
res['annule_autre_page'] = [en_base(edite2, 'notes'), ecran_egal_base()]
nav.go_to_page(1); attendre()
res['retour_page_un'] = [cellule(3, 6), ecran_egal_base()]

# ── 4. Copie de cellules ─────────────────────────────────────────────────────
def copier(blocs):
    # blocs : [(ligne1, col1, ligne2, col2)]
    sel = QItemSelection()
    for l1, c1, l2, c2 in blocs:
        sel.select(model.index(l1, c1), model.index(l2, c2))
    table.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)
    QApplication.clipboard().setText('')
    fen._handle_copy()
    return QApplication.clipboard().text()

repartir()
res['copie_un_bloc'] = copier([(0, 2, 1, 3)])
res['copie_une_cellule'] = copier([(4, 2, 4, 2)])
res['copie_lignes'] = copier([(0, 2, 0, 3), (4, 2, 5, 3)])
res['message_lignes'] = fen.statusbar.currentMessage()
res['copie_colonnes'] = copier([(0, 0, 1, 0), (0, 2, 1, 2)])
res['copie_decalee'] = copier([(0, 2, 0, 2), (2, 3, 2, 3)])

# ── 5. Largeurs de colonnes ──────────────────────────────────────────────────
for col, largeur in ((0, 133), (1, 177), (2, 161), (3, 190)):
    table.setColumnWidth(col, largeur)
fen._force_refresh_display()
attendre()
res['largeurs'] = [table.columnWidth(c) for c in range(4)]

print('RESULTAT' + json.dumps(res))
sys.stdout.flush()
os._exit(0)
"""


@pytest.fixture(scope='module')
def res():
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    sortie = subprocess.run([sys.executable, '-c', _SCRIPT], cwd=RACINE, env=env,
                            capture_output=True, text=True, timeout=120)
    lignes = [l for l in sortie.stdout.splitlines() if l.startswith('RESULTAT')]
    assert lignes, sortie.stdout[-2000:] + sortie.stderr[-4000:]
    return json.loads(lignes[0][len('RESULTAT'):])


# ── 1. Page éloignée ─────────────────────────────────────────────────────────

def test_filtre_depuis_une_page_eloignee_affiche_ses_lignes(res):
    assert (res['page_6']['page'], res['page_6']['lignes']) == (6, 50)
    f = res['filtre']
    assert (f['total'], f['pages'], f['page']) == (150, 3, 3)
    assert f['lignes'] == 50


def test_le_champ_de_page_suit_la_page_ramenee(res):
    assert res['filtre']['champ_page'] == '3'
    # « Précédent » repart de la page affichée, pas de l'ancienne
    assert (res['filtre_precedent']['page'], res['filtre_precedent']['lignes']) == (2, 50)


def test_recherche_par_piece_depuis_une_page_eloignee(res):
    r = res['recherche']
    assert (r['total'], r['page'], r['pages']) == (3, 1, 1)
    assert r['lignes'] == 3
    assert r['champ_page'] == '1' and r['precedent'] is False


# ── 2. Compléter ─────────────────────────────────────────────────────────────

def test_completer_garde_la_recherche_en_cours(res):
    assert res['avant_completer'] == ['C001', 'C002', 'INCOMPLET']
    assert res['type_complete'] == ['Four', 'Bosch']
    assert res['champ_recherche'] == 'PIECE-RARE'
    assert res['apres_completer'] == ['C001', 'C002', 'INCOMPLET']


# ── 3. Annuler / Rétablir ────────────────────────────────────────────────────

def test_annuler_apres_un_tri_n_ecrit_pas_sur_un_autre_appareil(res):
    assert res['tri_ligne_0_autre'] is True
    assert res['annule_apres_tri'] == ['', True]
    assert res['retabli_apres_tri'] == ['ma note', True]


def test_annuler_suit_l_appareil_dans_la_page(res):
    assert res['ligne_pas_encore_revelee'] is True
    assert res['suit_appareil'] == [True, '', True]
    assert res['suit_appareil_retabli'] == ['ma note', True]


def test_annuler_depuis_une_autre_page(res):
    assert res['annule_autre_page'] == ['', True]
    assert res['retour_page_un'] == ['', True]


# ── 4. Copie ─────────────────────────────────────────────────────────────────

def test_copie_d_un_seul_bloc_inchangee(res):
    # Ordre du tableau sans tri : les plus récents d'abord
    assert res['copie_un_bloc'] == 'REF001\tINCOMPLET\nREF299\tC299'
    assert res['copie_une_cellule'] == 'REF296'


def test_copie_de_plusieurs_blocs(res):
    # Lignes choisies au Cmd+clic : elles seules, sans celles d'entre deux
    assert res['copie_lignes'] == 'REF001\tINCOMPLET\nREF296\tC296\nREF295\tC295'
    assert '3 lignes' in res['message_lignes']
    # Colonnes éloignées : sans la colonne d'entre deux
    assert res['copie_colonnes'] == 'Four\tREF001\nFour\tREF299'
    # Blocs décalés : chaque valeur garde sa colonne, case vide ailleurs
    assert res['copie_decalee'] == 'REF001\t\n\tC298'


# ── 5. Largeurs ──────────────────────────────────────────────────────────────

def test_rafraichissement_force_garde_les_largeurs(res):
    assert res['largeurs'] == [133, 177, 161, 190]
