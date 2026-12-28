"""Menus du clic droit intégrés à Qt en français."""

import pytest
from PyQt5.QtCore import QTranslator
from PyQt5.QtWidgets import (QApplication, QLabel, QLineEdit, QPlainTextEdit, QSpinBox,
                             QTextBrowser, QTextEdit)
from PyQt5.QtCore import Qt

from src.utils import traduction_qt
from tests.unit.attente import attendre_que


@pytest.fixture
def francais(qapp):
    """Traduction posée le temps du test : la suite partage une seule QApplication."""
    assert traduction_qt.installer_traduction_francaise(qapp)
    traducteur = qapp.findChildren(QTranslator)[-1]
    yield qapp
    qapp.removeTranslator(traducteur)
    traducteur.setParent(None)


def _entrees(menu):
    return [a.text().replace('&', '').split('\t')[0] for a in menu.actions() if not a.isSeparator()]


COMPLET = ["Annuler", "Rétablir", "Couper", "Copier", "Coller", "Supprimer", "Tout sélectionner"]


@pytest.mark.parametrize('classe', [QLineEdit, QTextEdit, QPlainTextEdit])
def test_champs_de_saisie(francais, classe):
    champ = classe()
    assert _entrees(champ.createStandardContextMenu()) == COMPLET


def test_texte_en_lecture_seule(francais):
    vue = QTextBrowser()
    vue.setHtml("<a href='x'>lien</a>")
    entrees = _entrees(vue.createStandardContextMenu())
    assert "Copier" in entrees and "Tout sélectionner" in entrees
    assert not {"Copy", "Select All", "Copy Link Location"} & set(entrees)


def test_menus_ouverts_au_clic_droit(francais):
    """QSpinBox et QLabel sélectionnable n'exposent pas leur menu : on l'ouvre."""
    from PyQt5.QtCore import QPoint, QTimer
    from PyQt5.QtGui import QContextMenuEvent
    libelle = QLabel("texte")
    libelle.setTextInteractionFlags(Qt.TextSelectableByMouse)
    for widget in (QSpinBox(), libelle):
        widget.show()
        vus = []

        def relever():
            menu = QApplication.activePopupWidget()
            if menu is not None:
                vus.extend(_entrees(menu))
                menu.close()
        QTimer.singleShot(100, relever)
        QApplication.sendEvent(widget, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(3, 3),
                                                         widget.mapToGlobal(QPoint(3, 3))))
        if not vus:
            attendre_que(lambda: bool(vus), 5000)
        assert "Copier" in vus and "Tout sélectionner" in vus, vus
        assert not {"Copy", "Select All", "Step up"} & set(vus)
        widget.close()


def test_fichier_absent_ne_bloque_pas(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(traduction_qt.QLibraryInfo, 'location', staticmethod(lambda _: str(tmp_path)))
    assert traduction_qt.installer_traduction_francaise(qapp) is False
