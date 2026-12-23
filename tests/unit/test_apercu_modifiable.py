"""Description corrigée directement dans son aperçu : chaque retouche est reportée à sa
place dans le code HTML, le reste ne change pas d'un caractère."""

import pytest
from PyQt5.QtCore import QEvent, QMimeData, Qt
from PyQt5.QtGui import QInputMethodEvent, QKeyEvent, QTextCursor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from src.ui.apercu_modifiable import ApercuModifiable
from src.utils.correspondance_html import Correspondance, NonAlignable

ENCADRE = ('<h2 class="class_perso1">Joint</h2><div>&nbsp;</div>'
           '<div class="alert alert-info"><h3 class="alert-heading">Informations : </h3>'
           '<div>Largeur : XXX cm</div><div class="text-danger">À <b>déballer</b> vite</div></div>'
           '<div class="class_perso5">A1<br>B2<br>C3</div>')


@pytest.fixture
def apercu(qapp):
    v = ApercuModifiable()
    v.resize(500, 600)
    v.show()
    v.emis = []
    v.sourceModifiee.connect(v.emis.append)
    v.charger(ENCADRE)
    yield v
    v.close()


def _choisir(v, texte, debut=None, fin=None):
    """Sélectionne `texte`, ou place le curseur à son début (debut) ou à sa fin (fin)."""
    a = v._texte_affiche().index(texte)
    b = a + len(texte)
    c = v.textCursor()
    c.setPosition(b if fin else a)
    if not (debut or fin):
        c.setPosition(b, QTextCursor.KeepAnchor)
    v.setTextCursor(c)


def _taper(v, texte):
    for c in texte:
        QApplication.sendEvent(v, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, c))


def _coherent(v):
    """L'écran, le modèle et un nouvel affichage du code disent la même chose."""
    assert v._texte_affiche() == ''.join(v._corr.texte)
    autre = ApercuModifiable()
    autre.charger(v._source)
    assert autre.modifiable() and autre._corr.signature() == v._corr.signature()


# ─── Texte ──────────────────────────────────────────────────────────────────

def test_remplacer_un_texte_ne_change_que_lui(apercu):
    _choisir(apercu, 'XXX')
    _taper(apercu, '58,5')
    assert apercu.emis[-1] == ENCADRE.replace('XXX', '58,5')
    _coherent(apercu)


def test_espaces_doubles_et_caracteres_speciaux(apercu):
    _choisir(apercu, 'XXX')
    _taper(apercu, 'é < 6 & 7 ')
    assert apercu.emis[-1] == ENCADRE.replace('XXX', 'é &lt; 6 &amp; 7 ')
    _coherent(apercu)


def test_texte_en_gras_reste_en_gras(apercu):
    _choisir(apercu, 'déballer')
    _taper(apercu, 'ouvrir')
    assert '<b>ouvrir</b>' in apercu.emis[-1]
    c = apercu.textCursor()
    assert c.charFormat().fontWeight() > 50


def test_emoji_efface_en_une_fois(apercu):
    _choisir(apercu, 'XXX')
    apercu.inserer('😀')
    assert ' : 😀 cm' in apercu.emis[-1]
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis[-1] == ENCADRE.replace('XXX', '')
    _coherent(apercu)


def test_ligne_vide_du_gabarit_remplie(apercu):
    _choisir(apercu, '\xa0', debut=True)
    _taper(apercu, 'Neuf')
    assert apercu.emis[-1] == ENCADRE.replace('<div>&nbsp;</div>', '<div>Neuf</div>')


# ─── Lignes ─────────────────────────────────────────────────────────────────

def test_entree_ajoute_une_ligne_du_meme_style(apercu):
    _choisir(apercu, 'vite', fin=True)
    QTest.keyClick(apercu, Qt.Key_Return)
    _taper(apercu, 'Fragile')
    assert '</b> vite</div><div class="text-danger">Fragile</div></div>' in apercu.emis[-1]
    _coherent(apercu)


def test_entree_au_milieu_du_gras(apercu):
    _choisir(apercu, 'baller', debut=True)
    QTest.keyClick(apercu, Qt.Key_Return)
    assert ('<div class="text-danger">À <b>dé</b></div><div class="text-danger"><b>baller</b> vite'
            in apercu.emis[-1])


def test_entree_dans_la_liste_des_appareils(apercu):
    _choisir(apercu, 'B2', fin=True)
    QTest.keyClick(apercu, Qt.Key_Return)
    _taper(apercu, 'B3')
    assert 'A1<br>B2<br>B3<br>C3</div>' in apercu.emis[-1]
    _coherent(apercu)


def test_effacer_un_appareil_et_son_retour_a_la_ligne(apercu):
    _choisir(apercu, '\u2028B2')
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis[-1] == ENCADRE.replace('<br>B2', '')


def test_ligne_videe_puis_retiree(apercu):
    _choisir(apercu, 'Largeur : XXX cm')
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis[-1] == ENCADRE.replace('Largeur : XXX cm', '&nbsp;')
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis[-1] == ENCADRE.replace('<div>Largeur : XXX cm</div>', '')
    _coherent(apercu)


def test_encadre_entier_retire_sans_bloc_vide(apercu):
    _choisir(apercu, 'Informations : ', debut=True)
    c = apercu.textCursor()
    c.setPosition(apercu._texte_affiche().index('vite') + 4, QTextCursor.KeepAnchor)
    apercu.setTextCursor(c)
    QTest.keyClick(apercu, Qt.Key_Delete)
    assert apercu.emis[-1] == ('<h2 class="class_perso1">Joint</h2><div>&nbsp;</div>'
                               '<div class="class_perso5">A1<br>B2<br>C3</div>')


def test_retour_arriere_en_debut_de_ligne(apercu):
    apercu.charger('<div class="a">Un</div><div class="b">Deux</div><h3>Trois</h3>')
    _choisir(apercu, 'Trois', debut=True)
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis == []                       # balises différentes : rien
    _choisir(apercu, 'Deux', debut=True)
    QTest.keyClick(apercu, Qt.Key_Backspace)
    assert apercu.emis[-1] == '<div class="a">UnDeux</div><h3>Trois</h3>'


def test_collage_en_texte_simple(apercu):
    mime = QMimeData()
    mime.setHtml('<b style="color:red">12</b>')
    mime.setText('12 cm\nHauteur : 3')
    _choisir(apercu, 'XXX cm')
    apercu.insertFromMimeData(mime)
    assert '<div>Largeur : 12 cm</div><div>Hauteur : 3</div>' in apercu.emis[-1]
    assert 'red' not in apercu.emis[-1]
    _coherent(apercu)


# ─── Annulation, saisie composée, lecture seule ─────────────────────────────

def test_annuler_et_retablir(apercu):
    _choisir(apercu, 'XXX')
    _taper(apercu, '58,5')
    retouche = apercu.emis[-1]
    QTest.keyClick(apercu, Qt.Key_Z, Qt.ControlModifier)
    QTest.keyClick(apercu, Qt.Key_Z, Qt.ControlModifier)
    assert apercu.emis[-1] == ENCADRE              # frappe annulée d'un bloc
    apercu.redo()
    apercu.redo()
    assert apercu.emis[-1] == retouche


def test_accent_compose(apercu):
    _choisir(apercu, 'XXX')
    QApplication.sendEvent(apercu, QInputMethodEvent('^', []))
    fin = QInputMethodEvent('', [])
    fin.setCommitString('ê')
    QApplication.sendEvent(apercu, fin)
    assert apercu.emis[-1] == ENCADRE.replace('XXX', 'ê')
    _coherent(apercu)


def test_modification_faite_par_qt_defaite(qapp, apercu):
    """Texte glissé vers une autre application : l'affichage revient au code."""
    _choisir(apercu, 'XXX')
    apercu.textCursor().removeSelectedText()
    qapp.processEvents()
    assert 'XXX' in apercu.toPlainText() and apercu.emis == []


def test_gabarit_survole_en_lecture_seule(apercu):
    apercu.montrer('<p>autre</p>')
    _taper(apercu, 'x')
    assert apercu.isReadOnly() and apercu.toPlainText().strip() == 'autre' and apercu.emis == []
    apercu.charger(ENCADRE)
    assert apercu.modifiable() and not apercu.isReadOnly()


def test_texte_introuvable_dans_le_code():
    with pytest.raises(NonAlignable):
        Correspondance('<p>abc</p>', 'abd')


def test_blancs_du_code_indente_gardes(apercu):
    source = '<div class="a">\n  <div>Un  deux</div>\n  <div><span style="white-space: pre;"> </span>X</div>\n</div>\n'
    apercu.charger(source)
    _choisir(apercu, 'X')
    _taper(apercu, 'Y')
    assert apercu.emis[-1] == source.replace('X', 'Y')
