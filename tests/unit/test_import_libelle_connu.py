"""
Fenêtre d'import : le libellé d'une pièce déjà connue est prérempli, comme son 2ᵉ libellé,
et n'est réécrit que s'il est modifié (vraie base temporaire, vraie fenêtre).
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest

from src.core.import_manager import (FileType, ImportConfiguration, ImportFile, ImportManager,
                                     ImportType)
from src.data.database_manager import DatabaseManager

REF, AUTRE = "00361127", "00999999"


@pytest.fixture
def db(tmp_path):
    base = DatabaseManager(str(tmp_path / 'essai.db'))
    base.conn.execute("INSERT INTO pieces (ref_piece, description) VALUES (?, 'Joint de hublot')", [REF])
    base.conn.execute("INSERT INTO pieces (ref_piece, description) VALUES (?, 'Pompe')", [AUTRE])
    base.conn.commit()
    yield base
    base.conn.close()


@pytest.fixture
def ouvrir(qapp, db):
    from src.ui.fenetre_import import ImportDialog
    ouvertes = []

    def _ouvrir(*fichiers):
        im = ImportManager(db)
        d = ImportDialog(import_config=ImportConfiguration(
            files=list(fichiers), import_type=(ImportType.MULTI_FILE if len(fichiers) > 1
                                               else ImportType.SINGLE_FILE)), import_manager=im)
        d.show()
        if not d._data_loaded:
            d._populate_data()
            d._data_loaded = True
        ouvertes.append(d)
        return im, d

    yield _ouvrir
    for d in ouvertes:
        d.close()
        d.deleteLater()


def _fichier(chemin, ref, type_=FileType.CLIPBOARD, libelle=None):
    return ImportFile(path=chemin, type=type_, suggested_reference=ref, suggested_label=libelle,
                      data=[["WAE1", "WAE1"], ["WAE2", "WAE2"]])


def _csv(tmp_path, ref):
    chemin = tmp_path / f"{ref}.csv"
    chemin.write_text("WAE1;WAE1\nWAE2;WAE2\n", encoding="utf-8")
    f = _fichier(str(chemin), ref, FileType.CSV, libelle=ref)   # vrai cas : libellé = nom du fichier
    f.data = None
    return f


def _config(d):
    """Ce que la fenêtre enverrait à l'import."""
    config = ImportConfiguration(files=d.import_config.files, import_type=d.import_config.import_type)
    d._collecter_references_et_libelles(config)
    return config


def _taper(champ, texte):
    champ.selectAll()
    QTest.keyClicks(champ, texte)


def test_fichier_seul_connu(ouvrir, tmp_path):
    _, d = ouvrir(_csv(tmp_path, REF))
    champ = d._piece_principale.champ_libelle
    assert champ.text() == "Joint de hublot"
    assert list(_config(d).individual_labels.values()) == [""]          # inchangé : rien à écrire


def test_fichier_seul_inconnu_reste_vide(ouvrir, tmp_path):
    _, d = ouvrir(_csv(tmp_path, "NEUVE"))
    assert d._piece_principale.champ_libelle.text() == ""        # pas la réf. du nom de fichier


def test_collage_suit_la_reference(ouvrir, db):
    im, d = ouvrir(_fichier("presse-papiers", ""))
    panneau = d._piece_principale
    panneau.champ_ref.setText(REF)
    assert panneau.champ_libelle.text() == "Joint de hublot"
    panneau.champ_ref.setText(AUTRE)
    assert panneau.champ_libelle.text() == "Pompe"
    panneau.champ_ref.setText("NEUVE")
    assert panneau.champ_libelle.text() == ""
    _taper(panneau.champ_libelle, "Durite")
    panneau.champ_ref.setText(REF)                                      # saisie en cours : gardée
    assert panneau.champ_libelle.text() == "Durite"
    ajoutee = d._ajouter_piece(AUTRE)
    assert ajoutee.champ_libelle.text() == "Pompe" and ajoutee.piece().libelle == ""
    d._validate_and_accept()
    im._run_import_files(d.result_config)
    assert db.get_descriptions([REF, AUTRE]) == {REF: "Durite", AUTRE: "Pompe"}


def test_vider_garde_le_libelle(ouvrir, db):
    im, d = ouvrir(_fichier("presse-papiers", REF))
    d._piece_principale.champ_libelle.clear()
    d._validate_and_accept()
    im._run_import_files(d.result_config)
    assert db.get_descriptions([REF]) == {REF: "Joint de hublot"}


def test_agora_ne_remplace_pas_un_libelle_connu(ouvrir, db):
    im, d = ouvrir(_fichier("Agora", REF, libelle="JOINT PORTE EPDM"))
    assert d._piece_principale.champ_libelle.text() == "Joint de hublot"
    d._validate_and_accept()
    im._run_import_files(d.result_config)
    assert db.get_descriptions([REF]) == {REF: "Joint de hublot"}


def test_agora_nomme_une_piece_sans_libelle(ouvrir, db):
    im, d = ouvrir(_fichier("Agora", "NEUVE", libelle="Turbine"))
    assert d._piece_principale.champ_libelle.text() == "Turbine"
    d._validate_and_accept()
    im._run_import_files(d.result_config)
    assert db.get_descriptions(["NEUVE"]) == {"NEUVE": "Turbine"}


def test_plusieurs_fichiers_et_description_commune(ouvrir, tmp_path):
    _, d = ouvrir(_csv(tmp_path, REF), _csv(tmp_path, "NEUVE"), _fichier("collage", AUTRE))
    textes = lambda: [c.text() for c in d.individual_desc_fields]
    assert textes() == ["Joint de hublot", "", "Pompe"]
    assert set(_config(d).individual_labels.values()) == {""}

    # Référence commune connue : préremplie, mais pas recopiée sur les cartes
    d.common_ref_input.setText(AUTRE)
    assert d.common_ref_description.text() == "Pompe"
    assert textes() == ["Joint de hublot", "", "Pompe"] and _config(d).common_label == ""
    d.apply_to_individual_checkbox.setChecked(False)
    d.apply_to_individual_checkbox.setChecked(True)
    assert textes() == ["Joint de hublot", "", "Pompe"]

    # Saisie : recopiée ; même identique au libellé connu, elle l'est aussi
    _taper(d.common_ref_description, "Lot")
    assert textes() == ["Lot"] * 3
    _taper(d.common_ref_description, "Pompe")
    assert textes() == ["Pompe"] * 3
    d.apply_to_individual_checkbox.setChecked(False)
    assert textes() == ["Joint de hublot", "", "Pompe"]
    d.apply_to_individual_checkbox.setChecked(True)
    assert textes() == ["Pompe"] * 3
    d.common_ref_description.selectAll()
    QTest.keyClick(d.common_ref_description, Qt.Key_Backspace)
    assert textes() == ["Joint de hublot", "", "Pompe"]                 # chacune le sien


def test_libelle_affiche_n_ecrase_pas_le_commun_saisi(ouvrir, db):
    """Référence commune = celle d'un fichier : l'ancien libellé, seulement affiché sur la
    carte, ne doit pas l'emporter sur celui qui vient d'être tapé."""
    im, d = ouvrir(_fichier("a", REF), _fichier("b", "NEUVE"))
    d.apply_to_individual_checkbox.setChecked(False)
    d.common_ref_input.setText(REF)
    _taper(d.common_ref_description, "Manchette")
    im._run_import_files(_config(d))
    assert db.get_descriptions([REF]) == {REF: "Manchette"}
