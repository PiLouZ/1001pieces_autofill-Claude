"""
Les champs gardent leur largeur et leur place pendant la saisie.

Cas réel du 2026-12-24 : à l'import d'un collage, taper une référence faisait apparaître
« Associer… » ou « Réf. associée » sur la même ligne : « Réf. » passait de 240 à 190 px
et « Libellé » de 479 à 259 px. Même défaut sur les cartes (choix du groupe, 2ᵉ libellé),
dans la frise (lien vers le gestionnaire) et sous le prix de la Fiche 1001pieces.
"""

import pytest
from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QAbstractSpinBox, QCheckBox, QComboBox, QLineEdit

from src.core.import_manager import FileType
from src.ui.ref_chips_input import RefChipsInput
from tests.unit.test_fiche_site_dialog import dialogue  # noqa: F401 (fixture)
from tests.unit.test_import_fiches_liaisons import ouvrir as ouvrir_fiches  # noqa: F401
from tests.unit.test_import_lot_piece_choisie import ouvrir as ouvrir_lot  # noqa: F401
from tests.unit.test_import_plusieurs_pieces import ouvrir as ouvrir_un  # noqa: F401
from tests.unit.test_revue_nomenclature import style_global  # noqa: F401

WHIRLPOOL, INCONNUE = '481010595117', '210480241'


@pytest.fixture
def places(style_global):  # noqa: F811
    """places(fenêtre) → {champ : (x, largeur, hauteur)} des champs visibles."""
    def _places(fenetre):
        for _ in range(6):                      # les tailles se propagent par étapes
            style_global.processEvents()
        return {w: (w.mapTo(fenetre, QPoint(0, 0)).x(), w.width(), w.height())
                for type_ in (QLineEdit, QComboBox, QCheckBox, RefChipsInput)
                for w in fenetre.findChildren(type_)
                if w.isVisible()
                and not isinstance(w.parent(), (QComboBox, QAbstractSpinBox, RefChipsInput))}
    return _places


def _meme_place(avant, apres):
    """Les champs présents avant et après n'ont pas bougé."""
    bouges = {w.objectName() or type(w).__name__: (avant[w], apres[w])
              for w in avant if w in apres and avant[w] != apres[w]}
    assert not bouges, bouges


def _second_connu(champ, texte='Manchette de hublot'):
    champ._en_base = texte
    champ.reinitialiser()


def test_piece_seule_a_la_frappe(ouvrir_un, places):  # noqa: F811
    dlg = ouvrir_un('')
    dlg.show()
    piece, avant = dlg._piece_active, places(dlg)
    assert piece.champ_ref in avant and piece.champ_libelle in avant
    for ref in ('030249', WHIRLPOOL, ''):
        piece.champ_ref.setText(ref)
        _meme_place(avant, places(dlg))
    _second_connu(piece.second_libelle)
    _meme_place(avant, places(dlg))


@pytest.mark.parametrize('type_', [FileType.CLIPBOARD, FileType.PDF])
def test_reference_associee_remplie_puis_inversee(ouvrir_un, places, type_):  # noqa: F811
    """« ⇄ », la pastille et « Réf. principale » ne déplacent pas le champ."""
    dlg = ouvrir_un(WHIRLPOOL, type_=type_)
    dlg.show()
    associee = dlg._piece_active.champ_associee
    avant = places(dlg)
    assert associee.champ in avant
    associee.champ.add_refs(['C00319033'])
    assert associee.bouton_inverser.isVisible()
    _meme_place(avant, places(dlg))
    associee.inverser()
    _meme_place(avant, places(dlg))


def test_cartes_choix_des_groupes(ouvrir_lot, places):  # noqa: F811
    dlg = ouvrir_lot((WHIRLPOOL, INCONNUE))
    dlg.show()
    avant = places(dlg)
    connue, inconnue = (champ for _, champ in dlg._champs_associes)
    inconnue._choix_ouvert = True
    inconnue._afficher()
    _meme_place(avant, places(dlg))
    inconnue.groupe_piece.setCurrentIndex(inconnue.groupe_piece.findData('Beko'))
    connue.champ.add_refs(['AB1'])
    inconnue.champ.add_refs(['AB2'])
    assert connue.groupe_associee.isVisible() and inconnue.groupe_associee.isVisible()
    _meme_place(avant, places(dlg))


def test_cartes_second_libelle_et_alerte(ouvrir_lot, places):  # noqa: F811
    dlg = ouvrir_lot((WHIRLPOOL, 'S136'))
    dlg.show()
    avant = places(dlg)
    for _, second in dlg._champs_seconds:
        _second_connu(second)
    _second_connu(dlg.common_second_libelle)
    for carte in dlg._cartes_lot.values():
        carte['alerte'].setVisible(True)
    _meme_place(avant, places(dlg))


def test_carte_de_fiche_du_site(ouvrir_fiches, places):  # noqa: F811
    dlg = ouvrir_fiches((WHIRLPOOL, ()), ('481010595118', ())).dlg
    dlg.show()
    avant = places(dlg)
    for suivie in dlg._fiches_suivies.values():
        suivie['alerte'].setVisible(True)
    for _, second in dlg._champs_seconds:
        _second_connu(second)
    for _, associee in dlg._champs_associes:
        associee.champ.add_refs(['C00319033'])
    _meme_place(avant, places(dlg))


def test_frise_lien_du_gestionnaire(ouvrir_lot, places, test_db_manager):  # noqa: F811
    """Remplaçante déjà en base : son lien n'élargit pas la zone « Remplacée par »."""
    test_db_manager.add_supersession(WHIRLPOOL, 'ZZ9')
    dlg = ouvrir_lot((WHIRLPOOL, 'S136'))
    dlg.show()
    dlg.bouton_vue_piece.setChecked(True)
    dlg._choisir_carte('/x/S136.pdf')
    dlg._maj_liaisons_lot()
    avant = places(dlg)
    dlg._choisir_carte(f'/x/{WHIRLPOOL}.pdf')
    dlg._maj_liaisons_lot()
    lien = dlg.frise_lot.lien_gestionnaire
    assert lien.isVisible()
    _meme_place(avant, places(dlg))
    assert lien.width() >= lien.sizeHint().width()          # texte entier


def test_fiche_note_sous_le_prix(dialogue, places):  # noqa: F811
    dialogue.resize(dialogue.minimumSize().expandedTo(dialogue.minimumSizeHint()))
    dialogue.champ_prix.setText('')
    avant = places(dialogue)
    for texte in ('10*1,2', 'abc', '12,5'):
        dialogue.champ_prix.setText(texte)
        _meme_place(avant, places(dialogue))
