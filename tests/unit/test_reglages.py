"""Réglages mémorisés : un seul accès (src/utils/reglages.py), colonnes retenues.

- Affichage → Colonnes : le choix était enregistré et relu, mais le tableau
  appliquait toujours les colonnes par défaut au lancement suivant ;
- toute fenêtre passe par `reglages()` : pendant les tests, les vrais réglages
  de l'utilisateur ne sont jamais touchés.

Les colonnes sont testées sur de vraies fenêtres principales, chacune dans son
processus, comme des lancements successifs (base et réglages temporaires).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]

_SCRIPT = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = sys.argv[1]
action = json.loads(sys.argv[2])
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
from PyQt5.QtWidgets import QApplication, QCheckBox, QDialog, QMessageBox, QPushButton
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv[:1])
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.show()
def tourner():
    for _ in range(40):
        app.processEvents()
tourner()

def etat():
    t = fen.table
    return {'affichees': [i for i in range(8) if not t.isColumnHidden(i)],
            'largeurs': [t.columnWidth(i) for i in (5, 6)],
            'filtres': sorted(i for i, w in fen.table_controller.filter_widgets.items()
                              if not w.isHidden())}

def fenetre_colonnes():
    fen._configure_columns()
    tourner()
    d = [d for d in fen.findChildren(QDialog)
         if d.windowTitle() == 'Configuration des colonnes' and d.isVisible()][-1]
    return d, {c.text(): c for c in d.findChildren(QCheckBox)}

res = {'au_lancement': etat()}
dialogue, cases = fenetre_colonnes()
res['cases'] = {nom: c.isChecked() for nom, c in cases.items()}
if action:
    for nom, coche in action.items():
        cases[nom].setChecked(coche)
    [b for b in dialogue.findChildren(QPushButton) if b.text() == 'Appliquer'][0].click()
else:
    dialogue.reject()
tourner()
res['apres'] = etat()
fen.table_controller.load_data()
tourner()
res['apres_rechargement'] = etat()
fen.close()
tourner()
print('RESULTAT ' + json.dumps(res), flush=True)
os._exit(0)
"""


def _lancer(dossier, action=None):
    """Un lancement de l'application : ouvrir, régler les colonnes, fermer."""
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
               AUTOFILL_REGLAGES_INI=str(dossier / 'reglages.ini'))
    sortie = subprocess.run(
        [sys.executable, '-c', _SCRIPT, str(dossier / 'essai.db'), json.dumps(action or {})],
        capture_output=True, text=True, timeout=180, env=env, cwd=str(RACINE))
    ligne = [l for l in sortie.stdout.splitlines() if l.startswith('RESULTAT ')]
    assert ligne, sortie.stderr[-3000:]
    return json.loads(ligne[0][len('RESULTAT '):])


def test_colonnes_choisies_conservees_au_lancement_suivant(tmp_path):
    premier = _lancer(tmp_path, {'Notes': True})
    assert premier['au_lancement']['affichees'] == [0, 1, 2, 3, 4]       # sans réglage : par défaut
    assert premier['apres']['affichees'] == [0, 1, 2, 3, 4, 6]

    deuxieme = _lancer(tmp_path)
    assert deuxieme['cases']['Notes'] is True and deuxieme['cases']['Catégorie'] is False
    assert deuxieme['au_lancement']['affichees'] == [0, 1, 2, 3, 4, 6]
    assert deuxieme['au_lancement']['largeurs'][1] == 200                # largeur prévue pour Notes
    assert deuxieme['au_lancement']['filtres'] == []                     # filtres repliés : le restent
    assert deuxieme['apres_rechargement']['affichees'] == [0, 1, 2, 3, 4, 6]

    # Et dans l'autre sens : masquer est retenu aussi
    _lancer(tmp_path, {'Notes': False, 'Catégorie': True})
    assert _lancer(tmp_path)['au_lancement']['affichees'] == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize('suffixe, natif', [('.plist', True), ('.ini', False)])
def test_colonne_relue_quel_que_soit_le_format(qapp, tmp_path, monkeypatch, suffixe, natif):
    """Le plist du Mac rend un booléen, un .ini rend « true » / « false » en texte."""
    from PyQt5.QtCore import QSettings
    from src.ui import main_refactored

    def ouvrir():
        return QSettings(str(tmp_path / f'r{suffixe}'),
                         QSettings.NativeFormat if natif else QSettings.IniFormat)
    ecrits = ouvrir()
    ecrits.setValue('column_6_visible', True)
    ecrits.setValue('column_5_visible', False)
    ecrits.setValue('column_2_visible', False)      # colonne obligatoire : jamais masquée
    ecrits.sync()
    monkeypatch.setattr(main_refactored, 'reglages_application', ouvrir)
    fenetre = type('F', (), {})()
    main_refactored.MainWindow._init_column_visibility(fenetre)
    assert fenetre.visible_columns == {0: True, 1: True, 2: True, 3: True, 4: True,
                                       5: False, 6: True}


def test_un_seul_acces_aux_reglages():
    """Un QSettings ouvert ailleurs toucherait les vrais réglages pendant les tests."""
    ailleurs = [str(f.relative_to(RACINE)) for f in (RACINE / 'src').rglob('*.py')
                if f.name != 'reglages.py'
                and re.search(r'\bQSettings\(', f.read_text(encoding='utf-8'))]
    assert ailleurs == []


def test_reglages_detournes_seulement_si_demande(monkeypatch, tmp_path):
    from src.utils.reglages import reglages_application
    monkeypatch.setenv('AUTOFILL_REGLAGES_INI', str(tmp_path / 'a.ini'))
    assert reglages_application().fileName() == str(tmp_path / 'a.ini')
    # Sans la variable : le magasin où vivent déjà les préférences (lecture seule ici)
    monkeypatch.delenv('AUTOFILL_REGLAGES_INI')
    r = reglages_application()
    assert (r.organizationName(), r.applicationName()) == ('1001pieces', 'autofill')
