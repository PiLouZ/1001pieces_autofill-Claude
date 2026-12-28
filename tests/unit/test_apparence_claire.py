"""L'application reste en clair quand macOS est en sombre."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.utils import apparence_claire

RACINE = Path(__file__).resolve().parents[2]

# Processus séparé : la suite tourne en « offscreen », où macOS n'intervient pas.
# L'application est d'abord mise en sombre, pour que le test soit probant même
# sur un Mac réglé en clair.
SCRIPT = """
from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QPalette
from src.utils import apparence_claire as ac
app = QApplication([])
if app.platformName() != 'cocoa':
    raise SystemExit(77)
def clartes():
    p = app.palette()
    return [p.color(r).lightness() for r in (QPalette.Base, QPalette.Window, QPalette.Text, QPalette.WindowText)]
source = open(ac.__file__, encoding='utf-8').read().replace("b'NSAppearanceNameAqua'", "b'NSAppearanceNameDarkAqua'")
sombre = {}
exec(compile(source, 'sombre', 'exec'), sombre)
assert sombre['imposer_apparence_claire']()
base, fenetre, texte, libelle = clartes()
assert base < 100 and fenetre < 100 and texte > 200 and libelle > 200, clartes()
# Sans processEvents : MainWindow est construite aussitôt après l'appel.
assert ac.imposer_apparence_claire()
base, fenetre, texte, libelle = clartes()
assert base > 200 and fenetre > 200 and texte < 60 and libelle < 60, clartes()
"""


@pytest.mark.skipif(sys.platform != 'darwin', reason="apparence propre à macOS")
def test_palette_claire_sur_mac_en_sombre():
    env = {k: v for k, v in os.environ.items() if k != 'QT_QPA_PLATFORM'}
    env['PYTHONPATH'] = str(RACINE)
    r = subprocess.run([sys.executable, '-c', SCRIPT], cwd=RACINE, env=env,
                       capture_output=True, text=True, timeout=60)
    if r.returncode == 77:
        pytest.skip("pas d'affichage macOS natif")
    assert r.returncode == 0, r.stderr


def test_sans_effet_hors_macos(monkeypatch):
    monkeypatch.setattr(apparence_claire.sys, 'platform', 'win32')
    monkeypatch.setattr(apparence_claire, '_poser_apparence_aqua',
                        lambda: pytest.fail("appel macOS sur un autre système"))
    assert apparence_claire.imposer_apparence_claire() is False


def test_un_echec_ne_bloque_pas_le_demarrage(monkeypatch):
    from PyQt5.QtGui import QGuiApplication

    def echouer():
        raise OSError("libobjc introuvable")
    monkeypatch.setattr(apparence_claire.sys, 'platform', 'darwin')
    monkeypatch.setattr(QGuiApplication, 'platformName', staticmethod(lambda: 'cocoa'))
    monkeypatch.setattr(apparence_claire, '_poser_apparence_aqua', echouer)
    assert apparence_claire.imposer_apparence_claire() is False


def test_posee_avant_la_fenetre_principale(monkeypatch):
    """main() impose l'apparence après la QApplication et avant MainWindow."""
    from unittest.mock import MagicMock
    from src.ui import main_refactored as m
    ordre = []
    monkeypatch.setattr(m, 'QApplication', MagicMock(side_effect=lambda *_: ordre.append('app') or MagicMock()))
    monkeypatch.setattr(m, 'QIcon', MagicMock())
    monkeypatch.setattr(m, 'imposer_apparence_claire', lambda: ordre.append('clair'))
    monkeypatch.setattr(m, 'installer_traduction_francaise', lambda app: ordre.append('francais'))
    monkeypatch.setattr(m, '_safe_launch_main_window', lambda app: ordre.append('fenetre'))
    m.main()
    assert ordre == ['app', 'clair', 'francais', 'fenetre']
