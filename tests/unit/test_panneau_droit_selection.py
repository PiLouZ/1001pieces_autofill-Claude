"""
Tests : panneau de droite et ligne sélectionnée (lot C de la revue UX, 2026-12-11)

- la ligne sélectionnée du tableau a ses propres couleurs (bleu franc, bleu
  atténué fenêtre inactive), quelle que soit la surbrillance de macOS, sur le
  tableau comme sur sa colonne figée « Pièces » ;
- une cellule teintée sélectionnée garde sa teinte en liseré ;
- l'en-tête de l'appareil met les références, le type et la marque en avant ;
- la liste des pièces est compacte ;
- l'historique se replie, et l'état est retenu d'un lancement à l'autre.
"""

import types

import pytest
from PyQt5.QtCore import QRect, QSettings, Qt
from PyQt5.QtGui import QBrush, QColor, QImage, QPainter, QPalette, QStandardItem, QStandardItemModel
from PyQt5.QtWidgets import (QLabel, QSplitter, QStyle, QStyleOptionViewItem, QTableView,
                             QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from src.data.appareils_table_model import PiecesCountDelegate, SuggestionCellDelegate
from src.ui.custom_table_view import CustomTableView
from src.ui.main_refactored import MainWindow
from src.ui.pieces_list_service import PiecesListWidget
from src.ui.pieces_panel_service import PiecesPanelService
from src.ui.style_manager import StyleManager

pytestmark = pytest.mark.usefixtures('qapp')

ACTIVE = QColor(StyleManager.SELECTION_TABLEAU_ACTIVE)
INACTIVE = QColor(StyleManager.SELECTION_TABLEAU_INACTIVE)


def _couleurs(vue):
    p = vue.palette()
    return (p.color(QPalette.Active, QPalette.Highlight), p.color(QPalette.Inactive, QPalette.Highlight),
            p.color(QPalette.Active, QPalette.HighlightedText))


# ── Couleurs de sélection ──────────────────────────────────────────────────────

def test_tableau_et_colonne_figee_ont_les_couleurs_de_selection():
    modele = QStandardItemModel(3, 3)
    vue = CustomTableView()
    vue.setModel(modele)
    assert _couleurs(vue) == (ACTIVE, INACTIVE, QColor('white'))
    vue.freeze_right_column(2)
    figee = vue._frozen_view
    assert _couleurs(figee) == (ACTIVE, INACTIVE, QColor('white'))
    vue.deleteLater()


def test_selection_independante_de_la_surbrillance_systeme(qapp):
    """Une surbrillance jaune (réglage macOS) ne déteint pas sur le tableau."""
    origine = qapp.palette()
    jaune = QPalette(origine)
    jaune.setColor(QPalette.Highlight, QColor('#ffeebe'))
    qapp.setPalette(jaune)
    try:
        vue = CustomTableView()
        assert _couleurs(vue)[0] == ACTIVE
        vue.deleteLater()
    finally:
        qapp.setPalette(origine)


def _peindre(delegue, modele, etat, largeur=120, hauteur=26, vue=None):
    image = QImage(largeur, hauteur, QImage.Format_RGB32)
    image.fill(QColor('black'))
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, largeur, hauteur)
    option.state = etat
    vue = vue or QTableView()
    StyleManager.appliquer_selection_tableau(vue)
    option.palette = vue.palette()
    option.widget = vue
    peintre = QPainter(image)
    delegue.paint(peintre, option, modele.index(0, 0))
    peintre.end()
    return image


def test_pastille_pieces_suit_la_fenetre_inactive():
    modele = QStandardItemModel(1, 1)
    modele.setItem(0, 0, QStandardItem("6"))
    selection = QStyle.State_Selected | QStyle.State_Enabled
    active = _peindre(PiecesCountDelegate(), modele, selection | QStyle.State_Active)
    inactive = _peindre(PiecesCountDelegate(), modele, selection)
    assert QColor(active.pixel(2, 2)) == ACTIVE
    assert QColor(inactive.pixel(2, 2)) == INACTIVE


def test_cellule_teintee_selectionnee_garde_un_lisere():
    teinte = QColor('#DDE2F7')
    modele = QStandardItemModel(1, 1)
    item = QStandardItem("Beko")
    item.setData(QBrush(teinte), Qt.BackgroundRole)
    modele.setItem(0, 0, item)
    delegue = SuggestionCellDelegate()
    etat = QStyle.State_Selected | QStyle.State_Enabled | QStyle.State_Active
    image = _peindre(delegue, modele, etat)
    bas = image.height() - 1
    h = SuggestionCellDelegate._HAUTEUR_LISERE
    assert QColor(image.pixel(60, bas)) == teinte
    assert QColor(image.pixel(60, bas - h + 1)) == teinte
    assert QColor(image.pixel(60, bas - h)) == QColor('white')
    # Sans teinte : pas de liseré
    modele.item(0, 0).setData(None, Qt.BackgroundRole)
    image = _peindre(delegue, modele, etat)
    assert QColor(image.pixel(60, bas)) != teinte
    # Non sélectionnée : la cellule garde sa teinte pleine, sans filet blanc
    modele.item(0, 0).setData(QBrush(teinte), Qt.BackgroundRole)
    image = _peindre(delegue, modele, QStyle.State_Enabled | QStyle.State_Active)
    assert QColor(image.pixel(60, bas - h)) != QColor('white')


# ── En-tête de l'appareil ─────────────────────────────────────────────────────

def test_entete_appareil_met_references_type_et_marque_en_avant():
    html = StyleManager.entete_appareil_html('WTV8636XS', '7148246300', 'Lave-linge', 'Beko')
    ligne1, ligne2 = html.split('<br>')
    assert 'WTV8636XS' in ligne1 and 'font-weight:600' in ligne1 and '7148246300' in ligne1
    assert 'Lave-linge' in ligne2 and 'Beko' in ligne2
    # Texte échappé, champs absents
    html = StyleManager.entete_appareil_html('A<B', '', '', '')
    assert 'A&lt;B' in html and 'à renseigner' in html
    assert '(sans référence)' in StyleManager.entete_appareil_html('', '', 'Four', '')


class _Base:
    def __init__(self, info):
        self.info = info

    def get_device_info(self, db_id):
        return self.info


def _service(info=None):
    fen = types.SimpleNamespace(pieces_header_label=QLabel(), pieces_count_label=QLabel(),
                                db_manager=_Base(info))
    return PiecesPanelService(fen), fen


def test_entete_selection_simple_puis_multiple():
    info = {'type': 'Lave-linge', 'manufacturer': 'Beko', 'ref_modele': 'WTV8636XS',
            'commercial_ref': '7148246300'}
    service, fen = _service(info)
    service._update_header(label=service._get_device_label(1), count=6,
                           html=service._get_device_header_html(1))
    texte = fen.pieces_header_label.text()
    assert '<br>' in texte and 'WTV8636XS' in texte
    # Libellé complet en infobulle (l'en-tête peut être rogné)
    assert fen.pieces_header_label.toolTip() == service._get_device_label(1)
    assert fen.pieces_count_label.text() == "6 pièces"

    service._update_header(label="2 appareils sélectionnés", count=0)
    texte = fen.pieces_header_label.text()
    assert '2 appareils sélectionnés' in texte and 'font-weight:600' in texte and '<br>' not in texte
    assert fen.pieces_count_label.text() == ""

    service._update_header(label="", count=0)
    assert fen.pieces_header_label.text() == ""


def test_entete_appareil_introuvable():
    service, _ = _service(None)
    assert service._get_device_header_html(42) == ""


# ── Liste des pièces compacte ─────────────────────────────────────────────────

def test_liste_des_pieces_compacte():
    liste = PiecesListWidget()
    assert liste.styleSheet() == StyleManager.LISTE_PIECES_COMPACTE
    item = liste.add_piece_item('00754866', 'Résistance de voûte', {'status': 'current'})
    assert PiecesListWidget.HAUTEUR_LIGNE <= item.sizeHint().height() < 40
    liste.deleteLater()


# ── Historique repliable ──────────────────────────────────────────────────────

def _fenetre(tmp_path, valeur=None):
    reglages = QSettings(str(tmp_path / "reglages.ini"), QSettings.IniFormat)
    if valeur is not None:
        reglages.setValue(MainWindow.CLE_HISTORIQUE_DEPLIE, valeur)
    splitter = QSplitter(Qt.Vertical)
    splitter.addWidget(QLabel("pièces"))
    historique = QWidget()
    disposition = QVBoxLayout(historique)
    entete = QLabel("Historique des opérations")
    liste = QTextBrowser()
    disposition.addWidget(entete)
    disposition.addWidget(liste)
    splitter.addWidget(historique)
    splitter.resize(300, 600)
    splitter.setSizes([250, 350])
    fen = types.SimpleNamespace(
        settings=reglages, history_toggle=QToolButton(), history_list=liste,
        _pieces_splitter=splitter, _history_widget=historique, _history_header_widget=entete,
        _tailles_avant_repli=None, CLE_HISTORIQUE_DEPLIE=MainWindow.CLE_HISTORIQUE_DEPLIE)
    return fen, reglages


def test_historique_replie_puis_deplie(tmp_path):
    fen, reglages = _fenetre(tmp_path)
    tailles = fen._pieces_splitter.sizes()
    MainWindow._afficher_historique(fen, False)
    assert fen.history_list.isHidden()
    assert fen._history_widget.maximumHeight() == fen._history_header_widget.sizeHint().height()
    assert fen.history_toggle.arrowType() == Qt.RightArrow
    assert reglages.value(MainWindow.CLE_HISTORIQUE_DEPLIE) == "false"

    MainWindow._afficher_historique(fen, False)        # deux fois : tailles d'origine gardées
    MainWindow._afficher_historique(fen, True)
    assert not fen.history_list.isHidden()
    assert fen._history_widget.maximumHeight() > 10000
    assert fen._pieces_splitter.sizes() == tailles
    assert fen.history_toggle.arrowType() == Qt.DownArrow
    assert reglages.value(MainWindow.CLE_HISTORIQUE_DEPLIE) == "true"


def test_historique_etat_au_lancement(tmp_path):
    fen, _ = _fenetre(tmp_path)
    assert MainWindow._historique_deplie_au_lancement(fen) is True      # réglage absent
    fen, _ = _fenetre(tmp_path / "b", "false")
    assert MainWindow._historique_deplie_au_lancement(fen) is False
    assert MainWindow._historique_deplie_au_lancement(types.SimpleNamespace(settings=None)) is True
