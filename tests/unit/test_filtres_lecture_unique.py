"""Filtres de colonne : une seule lecture, donc un seul périmètre.

Le chargement du tableau, l'export et la navigation lisent les champs de filtre
par `TableController._live_column_filters`. Contrôlé sur une vraie fenêtre
principale (base et réglages temporaires, style global, processus à part) :
- filtres saisis (espaces, champ vide) : tableau, total et export identiques ;
- F5 et Cmd+R rechargent avec la recherche et les filtres en place, sans fil de
  fond, et le disent dans la barre d'état ;
- la page suivante est préchargée avec les mêmes filtres, et servie telle quelle.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt5.QtWidgets import QComboBox, QLineEdit

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, os, sqlite3, sys, time
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = sys.argv[1]
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
cnx = sqlite3.connect(Config.DB_FILE)
cnx.executemany("INSERT INTO appareils(type, manufacturer, ref_modele, commercial_ref) VALUES (?,?,?,?)",
                [('Four', 'Bosch', 'HBA%02d' % i, 'COM%d' % (i % 2)) for i in range(12)]
                + [('Hotte', 'Elica', 'EL%d' % i, '') for i in range(3)])
cnx.commit(); cnx.close()
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv[:1])
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.show()
fen.activateWindow()
tc, db, model = fen.table_controller, fen.db_manager, fen.table_controller.model
res = {}

def attendre(condition=None, ms=3000):
    fin = time.monotonic() + ms / 1000
    while time.monotonic() < fin:
        app.processEvents()
        if condition is not None and condition():
            break
        time.sleep(0.005)
    for _ in range(5):
        app.processEvents()

def refs():
    return sorted(model.data(model.index(r, 2)) for r in range(model.rowCount()))

attendre(ms=300)
for (i,) in db.conn.execute("SELECT id FROM appareils ORDER BY id").fetchall():
    db.add_piece('22006747', i, 'Tambour')

# Requêtes demandées par la fenêtre (le préchargement a sa propre connexion)
appels = []
vrai = db.load_data
def espion(*a, **k):
    appels.append([str(a[0]), {str(c): v for c, v in (a[1] or {}).items()}])
    return vrai(*a, **k)
db.load_data = espion

# 1. Recherche + filtres saisis au clavier : délai de 400 ms compris
fen.search_input.setText('22006747')
attendre(lambda: tc.current_search_term == '22006747' and tc.total_rows == 15)
tc.filter_widgets[0].lineEdit().setText('  Four ')
tc.filter_widgets[2].setText('   ')
tc.filter_widgets[3].setText(' COM1 ')
attendre(lambda: tc.total_rows == 6)
res['lus'] = {str(c): v for c, v in tc._live_column_filters().items()}
res['charges'] = appels[-1][1]
res['tableau'] = refs()
res['total'] = tc.total_rows
res['export'] = sorted(l[2] for l in fen.export_manager.donnees_tableau())
res['pour_export'] = {str(c): v for c, v in fen.export_manager._get_active_column_filters().items()}

# 2. F5 puis Cmd+R, touches envoyées à la fenêtre
res['active'] = fen.isActiveWindow()
for nom, touche, modif in (('f5', Qt.Key_F5, Qt.NoModifier), ('cmd_r', Qt.Key_R, Qt.ControlModifier)):
    n = len(appels)
    db.invalidate_search_cache()
    fen.statusbar.clearMessage()
    QTest.keyClick(fen, touche, modif)
    # Aucun tour de boucle entre-temps : le rechargement est immédiat
    res[nom] = [len(appels) - n, appels[-1], fen.statusbar.currentMessage(), refs()]
res['moment_propice'] = fen.rafraichissement_tableau._moment_propice()

# 3. Préchargement : page 2 lue d'avance avec les mêmes filtres
tc.filter_widgets[3].setText('')
attendre(lambda: tc.total_rows == 12)
tc.page_size = 5
tc.current_page = 1
tc.load_data(tc.current_search_term)
attendre(lambda: len(tc.prefetch_cache) > 0)
res['prechargees'] = [[r[0] for r in v].__len__() for v in tc.prefetch_cache.values()]
n = len(appels)
page1 = refs()
tc.current_page = 2
tc.load_data(tc.current_search_term)
res['page2'] = [len(appels) - n, len(refs()), sorted(set(page1) & set(refs()))]

# Fermeture : les fils de fond sont arrêtés
fen.table_controller.stop_workers()
res['fil_arrete'] = tc.prefetch_worker is None
attendre(ms=200)
fen.close()
attendre(ms=150)
print('RESULTAT ' + json.dumps(res), flush=True)
os._exit(0)
"""


@pytest.fixture(scope='module')
def fenetre(tmp_path_factory):
    dossier = tmp_path_factory.mktemp('filtres')
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
               AUTOFILL_REGLAGES_INI=str(dossier / 'reglages.ini'))
    sortie = subprocess.run([sys.executable, '-c', _SCRIPT, str(dossier / 'essai.db')],
                            capture_output=True, text=True, timeout=120, env=env, cwd=str(RACINE))
    ligne = [l for l in sortie.stdout.splitlines() if l.startswith('RESULTAT ')]
    assert ligne, sortie.stderr[-3000:]
    return json.loads(ligne[0][len('RESULTAT '):])


def test_tableau_et_export_ont_les_memes_filtres(fenetre):
    attendus = {'0': 'Four', '3': 'COM1'}           # espaces retirés, champ blanc ignoré
    assert fenetre['lus'] == fenetre['charges'] == fenetre['pour_export'] == attendus
    lignes = [f'HBA{i:02d}' for i in range(1, 12, 2)]
    assert fenetre['tableau'] == fenetre['export'] == lignes
    assert fenetre['total'] == 6


@pytest.mark.parametrize('touche', ['f5', 'cmd_r'])
def test_rafraichir_garde_recherche_et_filtres(fenetre, touche):
    assert fenetre['active'], 'fenêtre inactive : les raccourcis ne partiraient pas'
    chargements, (terme, filtres), message, lignes = fenetre[touche]
    assert chargements == 1
    assert '22006747' in terme and filtres == {'0': 'Four', '3': 'COM1'}
    assert message == 'Application rafraîchie'
    assert lignes == fenetre['tableau']


def test_retour_sur_la_fenetre_relit_hors_edition(fenetre):
    assert fenetre['moment_propice'] is True


def test_page_suivante_prechargee_avec_les_filtres(fenetre):
    assert fenetre['prechargees'] == [5]
    # Page 2 servie par le préchargement : aucune requête, aucune ligne en commun
    assert fenetre['page2'] == [0, 5, []]
    assert fenetre['fil_arrete']


# ── Lecture elle-même ────────────────────────────────────────────────────────

def _controleur(widgets):
    from src.ui.table_controller import TableController
    tc = TableController.__new__(TableController)
    tc.filter_widgets = widgets
    return tc


def _export(fenetre):
    from src.services.export_manager import ExportManagerService
    service = ExportManagerService.__new__(ExportManagerService)
    service.main_window = fenetre
    return service


def test_liste_champ_texte_vide_et_filtre_retire(qapp):
    liste, texte, blanc = QComboBox(), QLineEdit(' WAE '), QLineEdit('  ')
    liste.setEditable(True)
    liste.setEditText(' Four')
    tc = _controleur({2: texte, 0: liste, 3: blanc, 4: None})
    attendu = {2: 'WAE', 0: 'Four'}
    assert tc._live_column_filters() == attendu
    # Ordre des champs conservé : il entre dans la clé du préchargement
    assert list(tc._live_column_filters()) == [2, 0]
    assert _export(SimpleNamespace(table_controller=tc))._get_active_column_filters() == attendu


def test_export_sans_tableau_ni_filtre():
    assert _export(SimpleNamespace())._get_active_column_filters() == {}
    assert _export(SimpleNamespace(table_controller=_controleur({})))._get_active_column_filters() == {}


def test_champ_detruit_signale_partout_de_la_meme_facon(qapp):
    """Le tableau et l'export ne font jamais comme si le filtre n'existait pas :
    ils montreraient plus de lignes que demandé."""
    from PyQt5 import sip
    champ = QLineEdit('WAE')
    tc = _controleur({2: champ})
    sip.delete(champ)
    with pytest.raises(RuntimeError):
        tc._live_column_filters()
    with pytest.raises(RuntimeError):
        _export(SimpleNamespace(table_controller=tc))._get_active_column_filters()
