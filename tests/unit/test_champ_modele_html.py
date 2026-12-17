"""
Tests — Zones des modèles HTML (configuration des exports, v3.99.2)

Le code englobant (143 caractères chez l'utilisateur) était à moitié caché dans
un champ d'une ligne. Zone multi-ligne qui s'agrandit (MAX_LIGNES au plus), mais
le modèle reste sur UNE ligne logique : les exports ne changent pas. Coloration
et indentation à l'écran : voir test_fiche_produit.py.
"""

import pytest
from PyQt5.QtCore import Qt, QMimeData
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from src.ui.champ_modele_html import ChampModeleHtml


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def champ(app):
    c = ChampModeleHtml()
    c.resize(430, 30)
    c.show()
    app.processEvents()
    yield c
    c.close()


def test_interface_comme_qlineedit(champ):
    champ.setText("<div>{appareils}</div>")
    assert champ.text() == "<div>{appareils}</div>"
    champ.moveCursor(11)  # fin
    champ.insert("{marque}")
    assert champ.text() == "<div>{appareils}</div>{marque}"


def test_entree_n_ajoute_pas_de_saut_de_ligne(champ):
    champ.setText("<div>")
    champ.setFocus()
    QTest.keyClick(champ, Qt.Key_Return)
    QTest.keyClick(champ, Qt.Key_Enter)
    assert champ.text() == "<div>"


def test_sauts_de_ligne_remplaces_par_des_espaces(champ):
    champ.setText("<p>\nA\r\nB</p>")
    assert champ.text() == "<p> A B</p>"
    donnees = QMimeData()
    donnees.setText("\n<i>x</i>\n")
    champ.insertFromMimeData(donnees)
    assert "\n" not in champ.text()


def test_hauteur_suit_le_contenu_jusqu_au_maximum(app, champ):
    champ.setText("<div>")
    app.processEvents()
    une_ligne = champ.height()
    champ.setText('<div>&nbsp;</div><div class="class_perso4">Appareils compatibles :</div>'
                  '<div>&nbsp;</div><div class="class_perso5"><div>{appareils}</div></div>')
    app.processEvents()
    assert 1 < champ._nb_lignes_affichees() <= ChampModeleHtml.MAX_LIGNES
    assert champ.height() > une_ligne
    champ.setText("x" * 4000)
    app.processEvents()
    assert champ._nb_lignes_affichees() > ChampModeleHtml.MAX_LIGNES
    maximum = champ.height()
    champ.setText("x" * 8000)
    app.processEvents()
    assert champ.height() == maximum


# --- Description d'une fiche : une ligne par <br> ----------------------------------------
def test_formater_coupe_apres_br_sur_demande():
    from src.ui.champ_modele_html import formater_html, compacter_html
    html = "<p><u><b>Beko</b></u><br>111 - A<br>222 - B<br> 333</p>"
    assert "111 - A<br>222" in formater_html(html)         # gabarits : pas de coupure après <br>
    affiche = formater_html(html, couper_apres_br=True)
    assert affiche.split('\n') == ["<p>", "  <u><b>Beko</b></u><br>", "  111 - A<br>",
                                   "  222 - B<br> 333</p>"]   # espace après <br> : pas de coupure
    assert compacter_html(affiche) == html


def test_zone_description_rend_le_html_a_l_identique(qapp):
    from src.ui.champ_modele_html import ZoneDescriptionHtml
    zone = ZoneDescriptionHtml()
    html = "<h2>Titre</h2><p>Compatible avec <a href='#'>Beko</a><br>111<br>222</p>"
    zone.setText(html)
    assert '\n' in zone.toPlainText() and zone.text() == html
    brut = "<p>déjà\n  sur plusieurs lignes</p>"            # jamais compacté
    zone.setText(brut)
    assert zone.toPlainText() == brut and zone.text() == brut
