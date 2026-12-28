"""Colonne figée « Pièces », rangée des filtres et Affichage → Colonnes.

- la zone des lignes s'arrête au bord de « Pièces » : rien dessous, rien à sa droite,
  avec ou sans ascenseur, défilée à fond ou non ;
- « Pièces » ne bouge pas quand l'ascenseur apparaît ;
- les filtres suivent leurs colonnes, colonnes facultatives affichées ou non ;
- « Appliquer » ne déplie pas les filtres repliés.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import QAbstractItemView, QHeaderView

from src.ui.custom_table_view import CustomTableView
from src.ui.style_manager import StyleManager

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
def vue(qapp, qtbot):
    ancien = qapp.styleSheet()
    qapp.setStyleSheet(StyleManager.get_modern_style())
    v = CustomTableView()
    v.setModel(QStandardItemModel(0, 4))
    for col, largeur in enumerate((100, 150, 120, 60)):
        v.setColumnWidth(col, largeur)
    v.freeze_right_column(3)
    v.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
    v.resize(700, 300)
    v.show()
    qtbot.wait(20)
    yield v
    v.close()
    v.deleteLater()
    qtbot.wait(20)
    qapp.setStyleSheet(ancien)


def _remplir(v, n, qtbot):
    m = v.model()
    m.setRowCount(0)
    for i in range(n):
        m.appendRow([QStandardItem(f"{i}-{c}") for c in range(4)])
    # Qt place l'ascenseur un peu après : attendre l'état, pas une durée (machine chargée)
    qtbot.waitUntil(lambda: v.verticalScrollBar().isVisible() == (n == 100), timeout=3000)
    qtbot.wait(20)


def _bord(v):
    """Écart entre la fin de la zone des lignes et le début de « Pièces »."""
    zone = v.viewport().geometry()
    return zone.x() + zone.width() - v._frozen_view.x()


def _fin_derniere_colonne(v):
    h = v.horizontalHeader()
    return (v.viewport().x() + h.sectionViewportPosition(2) + v.columnWidth(2)) - v._frozen_view.x()


@pytest.mark.parametrize('mode', [QAbstractItemView.ScrollPerItem, QAbstractItemView.ScrollPerPixel])
@pytest.mark.parametrize('largeur', [320, 700, 1400])
def test_rien_sous_la_colonne_figee(vue, qtbot, mode, largeur):
    vue.setHorizontalScrollMode(mode)
    vue.resize(largeur, 300)
    positions = set()
    for n in (0, 3, 100, 3):
        _remplir(vue, n, qtbot)
        assert vue.verticalScrollBar().isVisible() == (n == 100)
        positions.add(vue._frozen_view.x())
        assert _bord(vue) == 0
        entete, zone = vue.horizontalHeader(), vue.viewport()
        assert (entete.x(), entete.width()) == (zone.x(), zone.width())
        barre = vue.horizontalScrollBar()
        barre.setValue(barre.maximum())
        assert _fin_derniere_colonne(vue) == 0
        barre.setValue(0)
    assert len(positions) == 1                          # la colonne ne bouge pas


def test_defilement_a_fond_conserve_et_calcul_stable(vue, qtbot, monkeypatch):
    vue.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    vue.resize(320, 300)
    _remplir(vue, 100, qtbot)
    barre = vue.horizontalScrollBar()
    barre.setValue(barre.maximum())
    assert barre.value() > 0
    avant = barre.value()
    recalculs, dispositions = [], []
    origine = CustomTableView.updateGeometries
    monkeypatch.setattr(CustomTableView, 'updateGeometries',
                        lambda self: (recalculs.append(1), origine(self))[1])
    vue.disposition_changee.connect(lambda: dispositions.append(1))
    vue.updateGeometries()
    qtbot.wait(150)
    assert barre.value() == avant and dispositions == []
    assert len(recalculs) < 10                          # pas de recalcul sans fin


def test_lignes_et_pastilles_alignees(vue, qtbot):
    _remplir(vue, 100, qtbot)
    barre, figee = vue.verticalScrollBar(), vue._frozen_view
    for valeur in (0, 40, barre.maximum()):
        barre.setValue(valeur)
        assert figee.verticalScrollBar().value() == valeur
        ligne = vue.rowAt(vue.viewport().height() // 2)
        y = [v.viewport().mapTo(vue, v.visualRect(vue.model().index(ligne, c)).topLeft()).y()
             for v, c in ((vue, 0), (figee, 3))]
        assert y[0] == y[1]


def test_bouton_du_tableau_vide_centre_sur_les_lignes(vue, qtbot):
    vue.definir_action_si_vide("Créer l'appareil")
    vue.resize(900, 300)
    b = vue._bouton_vide
    qtbot.waitUntil(lambda: abs(b.geometry().center().x() - vue.viewport().rect().center().x()) <= 1)
    assert b.mapTo(vue, QPoint(b.width(), 0)).x() < vue._frozen_view.x()


def test_tableau_minuscule_puis_agrandi(vue, qtbot):
    for largeur in (60, 90, 40, 700):
        vue.resize(largeur, 300)
        qtbot.wait(10)
    qtbot.waitUntil(lambda: _bord(vue) == 0)


def test_sans_colonne_figee_rien_ne_change(qapp, qtbot):
    v = CustomTableView()
    v.setModel(QStandardItemModel(2, 3))
    v.resize(500, 200)
    v.show()
    qtbot.wait(20)
    assert v.viewportMargins().right() == 0
    v.close()
    v.deleteLater()
    qtbot.wait(20)


_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, os.getcwd())
from src.core.config import Config
Config.DB_FILE = sys.argv[1]
from src.data.database_manager import DatabaseManager
base = DatabaseManager(Config.DB_FILE)
for i in range(120):
    base.execute_write("INSERT INTO appareils (type, manufacturer, ref_modele) VALUES (?, 'Bosch', ?)",
                       ('Four' if i < 5 else 'Hotte', f'X{i}'))
from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QApplication, QCheckBox, QDialog, QMessageBox, QPushButton
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
app = QApplication(sys.argv[:1])
from src.ui.style_manager import StyleManager
app.setStyleSheet(StyleManager.get_modern_style())
from src.ui.main_refactored import MainWindow
fen = MainWindow()
fen.resize(1700, 800)
fen.show()
def tourner(s=0.1):
    fin = time.time() + s
    while time.time() < fin:
        app.processEvents()
        time.sleep(0.003)
tourner(0.5)
t, tc = fen.table, fen.table_controller

def appliquer(**coches):
    fen._configure_columns()
    tourner()
    d = [d for d in fen.findChildren(QDialog)
         if d.windowTitle() == 'Configuration des colonnes' and d.isVisible()][-1]
    for c in d.findChildren(QCheckBox):
        if c.text() in coches:
            c.setChecked(coches[c.text()])
    [b for b in d.findChildren(QPushButton) if b.text() == 'Appliquer'][0].click()
    tourner()

def visibles():
    return [i for i, w in tc.filter_widgets.items() if w.isVisible()]

def x(w):
    return w.mapTo(fen, QPoint(0, 0)).x()

def ecarts():
    h, res = t.horizontalHeader(), []
    for i, w in tc.filter_widgets.items():
        gauche = x(t.viewport()) + h.sectionViewportPosition(i)
        res.append(max(abs(x(w) - gauche), abs(x(w) + w.width() - gauche - t.columnWidth(i))))
    centre = (x(tc.aide_filtres_btn) + x(tc.raz_btn) + tc.raz_btn.width()) / 2
    res.append(abs(centre - x(t._frozen_view) - t._frozen_view.width() / 2))
    return res

def en_place(lignes, limite=15):
    # L'ascenseur arrive un instant après les lignes, puis les champs suivent : attendre
    # cet état, pas une durée (machine lente). Un vrai décalage reste mesuré à la limite.
    fin = time.time() + limite
    while time.time() < fin and not (
            t.rowCount() == lignes and t.verticalScrollBar().isVisible() == (lignes == 115)
            and max(ecarts()) <= 1):
        tourner(0.02)
    tourner(0.1)

res = {'replies': visibles()}
appliquer(Notes=True)
res['apres_appliquer'] = visibles()
tc.filters_toggle_btn.setChecked(True)
tourner()
res['deplies'] = visibles()
res['ecarts'] = {}
for nom, coches in (('Notes', dict(Notes=True)), ('deux', dict(Notes=True, Catégorie=True)),
                    ('aucune', dict(Notes=False, Catégorie=False))):
    appliquer(**coches)
    for type_ in ('Four', 'Hotte'):
        tc.filter_widgets[0].setEditText(type_)
        en_place(5 if type_ == 'Four' else 115)
        res['ecarts'][f'{nom} {type_} {t.rowCount()}'] = max(ecarts())
print('RESULTAT ' + json.dumps(res), flush=True)
fen.close()
tourner(0.2)
os._exit(0)
"""


def test_vraie_fenetre_filtres_et_colonnes(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', AUTOFILL_LOG_DIR=str(tmp_path),
               AUTOFILL_REGLAGES_INI=str(tmp_path / 'reglages.ini'))
    r = subprocess.run([sys.executable, '-c', _SCRIPT, str(tmp_path / 'a.db')], cwd=RACINE,
                       env=env, capture_output=True, text=True, timeout=120)
    ligne = [l for l in r.stdout.splitlines() if l.startswith('RESULTAT ')]
    assert ligne, r.stderr[-3000:]
    res = json.loads(ligne[0][len('RESULTAT '):])
    assert res['replies'] == [] and res['apres_appliquer'] == []
    assert res['deplies'] == [0, 1, 2, 3, 4]
    assert [k.split()[-1] for k in res['ecarts']] == ['5', '115'] * 3    # les deux cas sont bien là
    assert all(e <= 1 for e in res['ecarts'].values()), res['ecarts']    # 1 px : le cadre
