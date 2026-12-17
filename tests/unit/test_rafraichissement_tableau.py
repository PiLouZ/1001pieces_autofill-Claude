"""Le tableau de la fenêtre principale suit la base (2026-12-17).

Avant : filtré sur une référence de pièce (cas 22006747), retirer cette pièce
d'un appareil depuis le panneau Pièces laissait l'appareil affiché ; seuls le
panneau et la colonne « Nb pièces » étaient rafraîchis. Et une modification
faite dans une autre fenêtre n'apparaissait qu'à la recherche suivante.

Maintenant :
- ajout ou retrait d'une pièce depuis le panneau : tableau relu (recherche,
  filtres et page conservés), sélection rétablie sur les mêmes appareils, sinon
  sur la ligne qui a pris la place de la courante ;
- retour sur la fenêtre principale : tableau relu si la base a bougé depuis
  le dernier chargement, et seulement dans ce cas.

Testé sur une vraie fenêtre principale (base temporaire, style global), dans
un processus à part.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, os, sqlite3, sys, tempfile
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = tempfile.mktemp(suffix='.db')
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
cnx = sqlite3.connect(Config.DB_FILE)
cnx.executemany("INSERT INTO appareils(type, manufacturer, ref_modele, commercial_ref) VALUES (?,?,?,?)",
                [('Lave-linge', 'Bosch', 'WAE%d' % i, '') for i in range(1, 6)])
cnx.commit(); cnx.close()
from PyQt5.QtCore import QEvent, QItemSelection, QItemSelectionModel
from PyQt5.QtWidgets import QApplication, QListWidgetItem, QMessageBox
from PyQt5.QtCore import Qt
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv)
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.show()
for _ in range(40):
    app.processEvents()
tc = fen.table_controller
model = tc.model
table = fen.table
db = fen.db_manager
res = {}

def attendre(n=5):
    for _ in range(n):
        app.processEvents()

# « Oui » d'office aux confirmations (boîtes non bloquantes)
fen.user_interaction_service.demander_confirmation = lambda t, m, sur_oui, default_yes=False: sur_oui()

ids = sorted(r[0] for r in db.conn.execute("SELECT id FROM appareils"))
for i in ids[:4]:                       # WAE5 n'a pas la pièce
    db.add_piece('22006747', i, 'Tambour')
attendre()

def ids_affiches():
    return [model.get_db_id(r) for r in range(model.rowCount())]

def ref(i):
    return db.conn.execute("SELECT ref_modele FROM appareils WHERE id=?", (i,)).fetchone()[0]

def refs_affichees():
    return [ref(i) for i in ids_affiches()]

def ligne_de(r):
    return [ref(i) for i in ids_affiches()].index(r)

def selectionner(refs, ref_courante):
    lignes = [ligne_de(r) for r in refs]
    courante = ligne_de(ref_courante)
    sm = table.selectionModel()
    sel = QItemSelection()
    for l in lignes:
        sel.select(model.index(l, 0), model.index(l, model.columnCount() - 1))
    sm.setCurrentIndex(model.index(courante, 2), QItemSelectionModel.ClearAndSelect)
    sm.select(sel, QItemSelectionModel.ClearAndSelect)
    sm.setCurrentIndex(model.index(courante, 2), QItemSelectionModel.NoUpdate)
    attendre()

def selection():
    sm = table.selectionModel()
    return sorted({ref(model.get_db_id(i.row())) for i in sm.selectedIndexes()})

def courante():
    idx = table.currentIndex()
    return [ref(model.get_db_id(idx.row())), idx.column()] if idx.isValid() else None

item = QListWidgetItem('22006747')
item.setData(Qt.UserRole, '22006747')

# Filtré sur la référence
fen.search_input.setText('22006747')
tc.load_data('22006747', is_search=True)
attendre()
res['depart'] = refs_affichees()

# 1. Retrait sur l'appareil courant (WAE2) : la ligne disparaît, WAE1 prend sa place
selectionner(['WAE2'], 'WAE2')
fen.piece_management_service.delete_piece(item)
attendre()
res['apres_un'] = refs_affichees()
res['courante_un'] = courante()
res['selection_un'] = selection()
res['compteur'] = tc.total_rows

# 2. Retrait sur deux appareils sélectionnés (WAE1 et WAE4)
selectionner(['WAE4', 'WAE1'], 'WAE1')
fen.piece_management_service.delete_piece_from_selected(item)
attendre()
res['apres_deux'] = refs_affichees()
res['courante_deux'] = courante()

# 3. Ajout depuis le panneau, filtré sur la référence : WAE5 apparaît, sélection gardée
fen.search_input.setText('')
tc.load_data('', is_search=True)
attendre()
selectionner(['WAE5'], 'WAE5')
fen.piece_input.setText('22006747')
fen.search_input.setText('22006747')
tc.current_search_term = '22006747'
tc.pending_search_term = '22006747'
fen.piece_management_service.add_piece()
attendre()
res['apres_ajout'] = refs_affichees()
res['courante_ajout'] = courante()

# 4. Retour sur la fenêtre : rien n'a bougé → pas de relecture
appels = []
origine = tc.load_data
tc.load_data = lambda *a, **k: (appels.append(1), origine(*a, **k))[1]
fen.rafraichissement_tableau._moment_propice = lambda: True   # offscreen : fenêtre jamais « active »
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['retour_sans_ecriture'] = len(appels)

# 4 bis. Saisie dans le tableau (ex. valeur choisie dans la fenêtre de suggestion)
# puis retour : rien à relire, le curseur reste sur la cellule éditée
ligne_wae3 = ligne_de('WAE3')
table.setCurrentIndex(model.index(ligne_wae3, 6))
model.setData(model.index(ligne_wae3, 6), 'saisie tableau', Qt.EditRole)
attendre()
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['retour_apres_saisie'] = [len(appels), courante(),
    db.conn.execute("SELECT notes FROM appareils WHERE id=?", (ids[2],)).fetchone()[0]]
# Effacement multiple (Suppr) : sauvegarde en lot, même règle
fen.event_driven_save_service.save_cells_batch_immediate({(ligne_wae3, 6)})
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['retour_apres_lot'] = len(appels)

# 5. Écriture « ailleurs » puis retour : relu, la ligne disparaît
db.delete_piece('22006747', ids[2])
selectionner(['WAE5'], 'WAE5')
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['retour_apres_ecriture'] = len(appels)
res['apres_retour'] = refs_affichees()
res['courante_retour'] = courante()

# 6. Moment mal choisi (boîte ouverte, cellule en édition…) : rien, le prochain retour rattrape
del fen.rafraichissement_tableau._moment_propice
db.delete_piece('22006747', ids[4])
fen.rafraichissement_tableau._moment_propice = lambda: False
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['moment_mal_choisi'] = [len(appels), refs_affichees()]
fen.rafraichissement_tableau._moment_propice = lambda: True
app.sendEvent(fen, QEvent(QEvent.WindowActivate))
attendre()
res['rattrape'] = [len(appels), refs_affichees()]

# 7. Le vrai contrôle refuse pendant l'édition d'une cellule
del fen.rafraichissement_tableau._moment_propice
fen.search_input.setText('')
tc.load_data('', is_search=True)
fen.activateWindow()
attendre()
res['edition'] = None
if fen.isActiveWindow():
    table.setCurrentIndex(model.index(0, 2))
    table.edit(model.index(0, 2))
    attendre()
    res['edition'] = [table.state() == table.EditingState,
                      fen.rafraichissement_tableau._moment_propice()]

print('RESULTAT ' + json.dumps(res))
fen.close()
"""


def _executer():
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
    sortie = subprocess.run([sys.executable, '-c', _SCRIPT], capture_output=True,
                            text=True, timeout=180, env=env, cwd=str(RACINE))
    ligne = [l for l in sortie.stdout.splitlines() if l.startswith('RESULTAT ')]
    assert ligne, sortie.stderr[-3000:]
    return json.loads(ligne[0][len('RESULTAT '):])


def test_le_tableau_suit_la_base():
    res = _executer()
    assert res['depart'] == ['WAE4', 'WAE3', 'WAE2', 'WAE1']     # plus récents d'abord
    # 1. Appareil retiré du filtre ; la ligne suivante prend la place de la courante
    assert res['apres_un'] == ['WAE4', 'WAE3', 'WAE1']
    assert res['courante_un'] == ['WAE1', 2]
    assert res['selection_un'] == ['WAE1']
    assert res['compteur'] == 3
    # 2. Retrait multiple : plus aucun des deux, la ligne restante devient courante
    assert res['apres_deux'] == ['WAE3']
    assert res['courante_deux'] == ['WAE3', 2]
    # 3. Ajout : l'appareil rejoint le filtre et reste sélectionné
    assert res['apres_ajout'] == ['WAE5', 'WAE3']
    assert res['courante_ajout'] == ['WAE5', 2]
    # 4-5. Retour sur la fenêtre : relu seulement si la base a bougé
    assert res['retour_sans_ecriture'] == 0
    # 4 bis. Saisie dans le tableau : pas de relecture, curseur sur la cellule éditée
    assert res['retour_apres_saisie'] == [0, ['WAE3', 6], 'saisie tableau']
    assert res['retour_apres_lot'] == 0
    assert res['retour_apres_ecriture'] == 1
    assert res['apres_retour'] == ['WAE5']
    assert res['courante_retour'] == ['WAE5', 2]
    # 6. Pas sous les pieds de l'utilisateur ; rattrapé au retour suivant
    assert res['moment_mal_choisi'] == [1, ['WAE5']]
    assert res['rattrape'] == [2, []]
    # 7. Cellule en édition : pas de relecture (si la fenêtre a pu être activée)
    assert res['edition'] in (None, [True, False])


# ── Compteur d'écritures : l'historique ne compte pas ────────────────────────

def test_historique_hors_compteur(test_db_manager):
    from src.services.rafraichissement_tableau_service import compteur_ecritures
    db = test_db_manager
    depart = compteur_ecritures(db)
    db.ajouter_historique_modification('2026-12-17 10:00:00', 'piece', 'Pièce supprimée',
                                       None, None, None, None, None)
    db.ajouter_historique_modifications([('2026-12-17 10:00:01', 'piece', 'Lot', None,
                                          None, None, None, None)] * 3)
    assert compteur_ecritures(db) == depart          # historique seul : rien à relire
    db.vider_historique()
    assert compteur_ecritures(db) == depart
    db.create_piece_standalone('P_COMPTEE', 'Écriture qui compte')
    assert compteur_ecritures(db) > depart


def test_saisie_tableau_hors_compteur(test_db_manager):
    """Écritures d'une saisie du tableau (sauvegarde + historique imbriqué) :
    hors compteur, comptées une seule fois ; une écriture d'ailleurs compte."""
    from src.services.rafraichissement_tableau_service import compteur_ecritures, sans_relecture
    db = test_db_manager
    depart = compteur_ecritures(db)
    with sans_relecture(db):
        db.create_piece_standalone('P_SAISIE', 'Écrite depuis le tableau')
        db.ajouter_historique_modification('2026-12-17 10:00:00', 'cell_edit', 'Saisie',
                                           None, None, None, None, None)
    assert compteur_ecritures(db) == depart
    assert db.nb_ecritures_sans_relecture >= 2
    db.create_piece_standalone('P_AILLEURS', 'Écriture qui compte')
    assert compteur_ecritures(db) > depart


def test_sans_relecture_base_factice():
    import types
    from src.services.rafraichissement_tableau_service import sans_relecture
    with sans_relecture(types.SimpleNamespace()):
        pass
    with sans_relecture(None):
        pass


def test_compteur_sans_connexion():
    import types
    from src.services.rafraichissement_tableau_service import compteur_ecritures
    assert compteur_ecritures(types.SimpleNamespace()) is None
