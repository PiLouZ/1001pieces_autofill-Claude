"""Fermer la fenêtre principale : aucun minuteur ne lit la base fermée.

Une saisie, un compteur ou un appel différé en attente au moment de la fermeture
laissait des erreurs « 'NoneType' object has no attribute 'execute' » dans le journal.
Vraie fenêtre, dans son processus ; base, réglages et journal temporaires.
"""

import os
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import os, sys, time
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = sys.argv[1]
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
base.execute_write("INSERT INTO appareils (type, manufacturer, ref_modele) VALUES ('Four', 'Bosch', 'X1')")
from PyQt5.QtWidgets import QApplication, QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv[:1])
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.show()
def tourner(secondes):
    fin = time.time() + secondes
    while time.time() < fin:
        app.processEvents()
        time.sleep(0.005)
tourner(0.6)
# En attente au moment de fermer : recherche saisie, compteurs, appels différés de 100 ms
fen.search_input.setText('bos')
fen.incomplete_button_service.schedule_update()
fen.duplicate_indicator_service.schedule_update()
fen.event_driven_save_service._update_incomplete_button_after_operation()
from PyQt5.QtCore import QTimer
QTimer.singleShot(100, fen.incomplete_button_service.schedule_update)   # relancé après coup
assert fen.advanced_search_service.search_timer.isActive()
print('FERMETURE', flush=True)
fen.close()
assert fen.db_manager.cursor is None
tourner(1)
print('FIN', flush=True)
os._exit(0)
"""


def test_rien_ne_lit_la_base_apres_la_fermeture(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', AUTOFILL_LOG_DIR=str(tmp_path),
               AUTOFILL_REGLAGES_INI=str(tmp_path / 'reglages.ini'))
    r = subprocess.run([sys.executable, '-c', _SCRIPT, str(tmp_path / 'a.db')], cwd=RACINE,
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    assert 'FIN' in r.stdout, r.stdout[-3000:]
    apres = r.stdout.split('FERMETURE', 1)[1]
    assert 'NoneType' not in apres and 'ERROR' not in apres, apres[-3000:]
    assert 'QThread' not in apres
