"""
Tests : confort de la fenêtre principale (lot A de la revue UX, 2026-12-11)

- « Sauvegarder » quitte la barre d'outils (chaque modification est déjà
  enregistrée aussitôt) mais reste dans le menu Fichier, avec Cmd+S ;
- un bouton d'export grisé dit au survol pourquoi il l'est ;
- la position des séparateurs de la fenêtre est retenue d'un lancement à l'autre.
"""

import types

import pytest
from PyQt5.QtCore import QEvent, QPoint, QSettings, Qt
from PyQt5.QtGui import QHelpEvent, QKeySequence
from PyQt5.QtWidgets import QLabel, QMainWindow, QPushButton, QSplitter, QToolTip

from src.ui.main_refactored import MainWindow
from tests.unit.test_barre_menus import _METHODES
from src.ui.toolbar_service import ToolbarService
from src.ui.ui_component_service import InfobulleSiInactif

pytestmark = pytest.mark.usefixtures('qapp')


# ── Sauvegarder : menu oui, barre non ──────────────────────────────────────────

def test_sauvegarder_dans_le_menu_seulement():
    fen = QMainWindow()
    for nom in _METHODES:
        setattr(fen, nom, lambda *a: None)
    service = ToolbarService(fen)
    toolbar = service.setup_toolbar()
    assert service.save_action not in toolbar.actions()
    fichier = fen.menuBar().actions()[0].menu()
    assert service.save_action in fichier.actions()
    assert service.save_action.shortcut() == QKeySequence(QKeySequence.Save)
    # Rétablir : l'infobulle cite les deux raccourcis qui marchent
    assert "Cmd+Maj+Z" in fen.redo_action.toolTip() and "Cmd+Y" in fen.redo_action.toolTip()
    fen.deleteLater()


# ── Infobulle d'un bouton grisé ────────────────────────────────────────────────

def _survol(bouton):
    """Envoie l'événement d'infobulle ; True s'il a été consommé par le filtre."""
    QToolTip.hideText()
    evt = QHelpEvent(QEvent.ToolTip, QPoint(3, 3), bouton.mapToGlobal(QPoint(3, 3)))
    return bouton._filtre.eventFilter(bouton, evt)


def test_infobulle_bouton_grise_donne_la_raison():
    bouton = QPushButton("Exporter CSV")
    bouton.setToolTip("Exporter les appareils de la pièce")
    bouton._filtre = InfobulleSiInactif(bouton)
    bouton.installEventFilter(bouton._filtre)
    bouton.setEnabled(False)
    assert _survol(bouton) is True
    texte = QToolTip.text()
    assert texte.startswith("Exporter les appareils de la pièce")
    assert "Recherche par pièce" in texte
    # Actif : le filtre laisse Qt montrer l'infobulle ordinaire
    bouton.setEnabled(True)
    assert _survol(bouton) is False


def test_infobulle_bouton_grise_sans_infobulle_de_base():
    bouton = QPushButton("X")
    bouton._filtre = InfobulleSiInactif(bouton)
    bouton.setEnabled(False)
    assert _survol(bouton) is True
    assert QToolTip.text() == InfobulleSiInactif.RAISON


# ── Séparateurs retenus ────────────────────────────────────────────────────────

def _separateur(tailles):
    splitter = QSplitter(Qt.Horizontal)
    for _ in tailles:
        splitter.addWidget(QLabel("x"))
    splitter.resize(sum(tailles) + splitter.handleWidth() * (len(tailles) - 1), 100)
    splitter.setSizes(tailles)
    return splitter


def test_separateur_retenu_puis_repris(tmp_path):
    reglages = QSettings(str(tmp_path / "reglages.ini"), QSettings.IniFormat)
    fen = types.SimpleNamespace(settings=reglages)

    premier = _separateur([800, 400])
    MainWindow._memoriser_separateur(fen, premier, "ui/test_separateur")
    assert reglages.value("ui/test_separateur") is None      # rien tant qu'on ne bouge pas
    premier.moveSplitter(500, 1)
    attendu = premier.sizes()
    assert attendu[0] == 500

    second = _separateur([800, 400])                          # « lancement suivant »
    MainWindow._memoriser_separateur(fen, second, "ui/test_separateur")
    assert second.sizes() == attendu


def test_separateur_sans_reglage_garde_les_tailles_par_defaut(tmp_path):
    reglages = QSettings(str(tmp_path / "reglages.ini"), QSettings.IniFormat)
    splitter = _separateur([800, 400])
    MainWindow._memoriser_separateur(types.SimpleNamespace(settings=reglages), splitter, "ui/vide")
    assert splitter.sizes() == [800, 400]
