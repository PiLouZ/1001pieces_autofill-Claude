"""Bouton de choix d'un gabarit (fiche produit) : API reprise de QComboBox,
affichage du défaut, accessibilité, choix par le menu."""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest

from src.ui.bouton_gabarit import BoutonGabarit
from src.ui.menu_gabarits import lire_recents
from tests.unit.test_menu_gabarits import ReglagesFactices

CLE = 'fiche_site/recents/test'
NOMS = ['Zèbre', 'Fiche standard', 'abc 10', 'abc 2', 'Photos NC', 'Liste NE', 'Informations']


@pytest.fixture
def reglages():
    return ReglagesFactices()


@pytest.fixture
def bouton(qapp, reglages):
    b = BoutonGabarit(NOMS, 'Fiche standard', lambda: reglages, CLE, "Gabarit de la description")
    yield b
    b.deleteLater()


def test_ordre_et_defaut_courant(bouton):
    assert [bouton.itemText(i) for i in range(bouton.count())] == \
        ['Fiche standard', 'abc 2', 'abc 10', 'Informations', 'Liste NE', 'Photos NC', 'Zèbre']
    assert bouton.currentText() == 'Fiche standard'
    assert bouton.text() == '★ Fiche standard'
    assert bouton.toolTip() == 'Fiche standard (par défaut)'


def test_accessibilite(bouton):
    assert bouton.accessibleName() == "Gabarit de la description"
    assert bouton.accessibleDescription() == "Fiche standard, par défaut"
    bouton.setCurrentText('Liste NE')
    assert bouton.accessibleDescription() == "Liste NE"
    assert bouton.text() == 'Liste NE'


def test_signal_seulement_sur_changement_reel(bouton):
    recus = []
    bouton.currentTextChanged.connect(recus.append)
    bouton.setCurrentText('Fiche standard')          # déjà courant
    bouton.setCurrentText('inconnu')                 # ignoré, comme QComboBox
    bouton.setCurrentText('Zèbre')
    assert recus == ['Zèbre']
    bouton.blockSignals(True)
    bouton.setCurrentText('abc 2')
    bouton.blockSignals(False)
    assert recus == ['Zèbre'] and bouton.currentText() == 'abc 2'


def test_choix_au_clavier_dans_le_menu(bouton, reglages):
    recus = []
    bouton.currentTextChanged.connect(recus.append)
    menu = bouton.menu_gabarits
    menu.popup(bouton.mapToGlobal(bouton.rect().bottomLeft()))
    QTest.qWait(10)
    assert [a.data() for a in menu.actions() if a.isChecked()] == ['Fiche standard']
    assert menu.activeAction().data() == 'Fiche standard'      # courant en surbrillance
    QTest.keyClicks(menu.champ_filtre, 'photo')
    QTest.keyClick(menu.champ_filtre, Qt.Key_Return)
    assert recus == ['Photos NC'] and bouton.currentText() == 'Photos NC'
    assert lire_recents(reglages, CLE) == ['Photos NC']


def test_nom_long_elide_au_milieu(qapp, reglages):
    long = 'NOIROT - photo NC - liste NE - étiquette - variante très longue (2)'
    b = BoutonGabarit([long], '', lambda: reglages, CLE, "Gabarit")
    assert b.currentText() == long
    assert '…' in b.text() and b.text().endswith('(2)')
    assert b.toolTip() == long
    b.deleteLater()


def test_sans_gabarit(qapp, reglages):
    b = BoutonGabarit([], '', lambda: reglages, CLE, "Gabarit")
    assert b.currentText() == '' and b.count() == 0 and not b.isEnabled()
    b.deleteLater()
