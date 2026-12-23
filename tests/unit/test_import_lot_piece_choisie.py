"""
Import de plusieurs fichiers : bascule « Groupes / Pièce choisie », sans champ en
double, et contrôle des relations déclarées contre la base.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest

from src.core.import_manager import (FileType, ImportConfiguration, ImportFile, ImportManager,
                                     ImportType)
from src.services.import_relations import KIND_EQUIVALENCE, KIND_SUCCESSION, CardData, Group
from src.services.liaisons_import import LecteurLiaisons, conflits_avec_base, liaisons_du_lot
from src.ui.fenetre_import import ImportDialog

A, B, C = "S136AA2016AJ", "S136AA2413", "S136AA3105"


@pytest.fixture
def ouvrir(qapp, test_db_manager):
    fenetres = []

    def _ouvrir(refs=(A, B, C)):
        im = ImportManager(db_manager=test_db_manager, parent_widget=None)
        fichiers = [ImportFile(f'/x/{r}.pdf', FileType.PDF, r, data=[[f'M{r}', 'C1', 'Four']])
                    for r in refs]
        dlg = ImportDialog(None, ImportConfiguration(files=fichiers,
                                                     import_type=ImportType.MULTI_FILE), im)
        dlg._load_data_deferred()
        fenetres.append(dlg)
        return dlg
    yield _ouvrir
    for d in fenetres:
        d.close()


def _carte(dlg, ref):
    return dlg._cartes_lot[f'/x/{ref}.pdf']


def _lignee(dlg, courante, membres):
    zone = dlg._relations_groups_zone
    boite = zone.definir_courante('', courante) or zone.add_group(KIND_SUCCESSION)
    boite.courante_input.setText(courante)
    zone.ajouter_refs(boite, membres)
    dlg._maj_liaisons_lot()
    return boite


def _choisir(dlg, ref):
    dlg._choisir_carte(f'/x/{ref}.pdf')
    dlg.bouton_vue_piece.setChecked(True)


def _remplacante(db, ref):
    lignes = db.execute_query("SELECT ref_new FROM piece_supersessions WHERE ref_old = ?", [ref])
    return lignes[0][0] if lignes else None


# ── Une donnée, un champ ─────────────────────────────────────────────────────

def test_ouverture_sur_les_groupes_inchangee(ouvrir):
    dlg = ouvrir()
    assert not dlg._relations_groups_zone.isHidden() and dlg._vue_piece.isHidden()
    assert all(not c['remplacante'].isHidden() for c in dlg._cartes_lot.values())
    assert dlg.ok_btn.isEnabled()


def test_remplacee_par_jamais_affichee_deux_fois(ouvrir):
    dlg = ouvrir()
    _choisir(dlg, B)
    assert dlg._relations_groups_zone.isHidden() and not dlg._vue_piece.isHidden()
    for c in dlg._cartes_lot.values():
        assert c['remplacante'].isHidden() and c['etiquette'].isHidden()
    dlg.bouton_vue_groupes.setChecked(True)
    assert dlg._vue_piece.isHidden() and not dlg._relations_groups_zone.isHidden()
    for c in dlg._cartes_lot.values():
        assert not c['remplacante'].isHidden() and not c['etiquette'].isHidden()


def test_remplacante_meme_donnee_dans_les_deux_vues(ouvrir):
    dlg = ouvrir()
    _choisir(dlg, B)
    champ = dlg.frise_lot.remplacee_par
    champ.add_refs("NEUVE")
    assert _carte(dlg, B)['remplacante'].refs() == ["NEUVE"]
    assert _carte(dlg, B)['obsolete'].isChecked()           # règle de la carte conservée
    dlg._choisir_carte(f'/x/{A}.pdf')
    assert champ.refs() == []
    dlg._choisir_carte(f'/x/{B}.pdf')
    assert champ.refs() == ["NEUVE"]
    champ.remove_ref("NEUVE")
    assert _carte(dlg, B)['remplacante'].refs() == [] and not _carte(dlg, B)['obsolete'].isChecked()
    # Dans l'autre sens
    _carte(dlg, B)['remplacante'].add_refs("AUTRE")
    dlg._maj_liaisons_lot()
    assert champ.refs() == ["AUTRE"]


@pytest.mark.parametrize("sortie", ["carte", "groupes", "importer"])
def test_frappe_non_validee_jamais_perdue(ouvrir, sortie):
    dlg = ouvrir()
    _choisir(dlg, B)
    QTest.keyClicks(dlg.frise_lot.remplacee_par.line_edit, "NEUVE")
    if sortie == "carte":
        dlg._choisir_carte(f'/x/{A}.pdf')
    elif sortie == "groupes":
        dlg.bouton_vue_groupes.setChecked(True)
    else:
        dlg._validate_and_accept()
    assert _carte(dlg, B)['remplacante'].refs() == ["NEUVE"]
    assert _carte(dlg, A)['remplacante'].refs() == []


def test_relecture_garde_la_frappe_en_cours(ouvrir):
    dlg = ouvrir()
    _choisir(dlg, B)
    QTest.keyClicks(dlg.frise_lot.remplacee_par.line_edit, "NEU")
    dlg._maj_liaisons_lot()
    assert dlg.frise_lot.remplacee_par.line_edit.text() == "NEU"


def test_contradiction_signalee_une_seule_fois(ouvrir):
    dlg = ouvrir()
    _lignee(dlg, A, ["VIEILLE"])
    zone = dlg._relations_groups_zone
    boite = zone.add_group(KIND_SUCCESSION)
    boite.courante_input.setText(B)
    boite.members.addItem("VIEILLE")
    zone.changed.emit()
    dlg._maj_liaisons_lot()
    assert len(dlg._conflits_liaisons) == 1 and len(zone.conflits()) == 1
    assert "VIEILLE" not in zone.warnings_label.text()


# ── Choix d'une carte ────────────────────────────────────────────────────────

def test_clic_sur_une_carte_montre_sa_frise(ouvrir, qapp):
    dlg = ouvrir()
    dlg.show()
    qapp.processEvents()
    carte = _carte(dlg, B)['carte']
    QTest.mouseClick(carte, Qt.LeftButton, pos=carte.rect().bottomRight() / 2)
    assert dlg._carte_choisie == f'/x/{B}.pdf'
    assert dlg.frise_lot.centre_ref.text() == B and B in dlg.bouton_vue_piece.text()


def test_clic_dans_remplacee_par_ne_quitte_pas_les_groupes(ouvrir, qapp):
    dlg = ouvrir()
    dlg.show()
    qapp.processEvents()
    QTest.mouseClick(_carte(dlg, B)['remplacante'], Qt.LeftButton)
    assert dlg._carte_choisie == f'/x/{B}.pdf'
    assert dlg.bouton_vue_groupes.isChecked() and not _carte(dlg, B)['remplacante'].isHidden()


def test_collage_fournisseur_masque_les_deux_vues(ouvrir):
    dlg = ouvrir()
    _choisir(dlg, A)
    dlg.bouton_coller_bloc.setChecked(True)
    assert dlg._vue_piece.isHidden() and dlg._relations_groups_zone.isHidden()
    dlg.bouton_coller_bloc.setChecked(False)
    assert not dlg._vue_piece.isHidden() and dlg._relations_groups_zone.isHidden()


# ── Contenu de la frise ──────────────────────────────────────────────────────

def test_frise_montre_lot_et_base(ouvrir, test_db_manager):
    test_db_manager.add_supersession("O1", A)
    test_db_manager.add_equivalence(A, "EQ1")
    dlg = ouvrir()
    _lignee(dlg, A, [B, "HORSLOT"])
    zone = dlg._relations_groups_zone
    zone.ajouter_refs(zone._equiv_boxes[0], [A, C])
    _choisir(dlg, A)
    dlg._maj_liaisons_lot()
    f = dlg.frise_lot
    assert f.remplace.fixes() == [B, "HORSLOT", "O1"]
    assert f.equivalentes.fixes() == [C, "EQ1"]
    assert [x[1] for x in f.remplace._fixes] == ["lignée 1", "lignée 1", "en base"]
    assert f.remplace.line_edit.isReadOnly() and not f.remplace.acceptDrops()
    dlg._choisir_carte(f'/x/{B}.pdf')
    assert f.remplacee_par.fixes() == [A] and f.centre_etat.text() == "Sera remplacée"
    assert f.lien_gestionnaire.isHidden()


def test_menu_ne_propose_pas_les_zones_en_lecture_seule(ouvrir):
    dlg = ouvrir()
    _choisir(dlg, B)
    dlg.frise_lot.remplacee_par.add_refs("NEUVE")
    assert [t for t, _ in dlg.frise_lot.actions_menu('remplacee_par', "NEUVE")] == ["Retirer NEUVE"]


def test_liaisons_du_lot_pures():
    s = ("lignée 1", Group(KIND_SUCCESSION, "N", ["O", "P"]))
    e = ("groupe 1", Group(KIND_EQUIVALENCE, None, ["N", "Q"]))
    cartes = [CardData("O", replaced_by="M"), CardData("M"), CardData("N")]
    assert liaisons_du_lot("N", [s, e], cartes) == {
        'remplace': [("M", "lignée 1"), ("P", "lignée 1")], 'remplacee_par': [],
        'equivalentes': [("Q", "groupe 1")]}
    assert liaisons_du_lot("M", [s, e], cartes)['remplace'] == [("O", "sa carte")]
    assert liaisons_du_lot("O", [s, e], cartes)['remplacee_par'] == []      # dans son champ
    assert liaisons_du_lot("", [s, e], cartes) == {'remplace': [], 'remplacee_par': [],
                                                   'equivalentes': []}


# ── Contrôle contre la base ──────────────────────────────────────────────────

def test_remplacante_en_base_plus_ecrasee(ouvrir, test_db_manager):
    db = test_db_manager
    db.add_supersession("VIEILLE", "ZZ9000")
    dlg = ouvrir()
    boite = _lignee(dlg, A, ["VIEILLE", B])
    assert not dlg.ok_btn.isEnabled()
    assert not _carte(dlg, A)['alerte'].isHidden() and _carte(dlg, C)['alerte'].isHidden()
    dlg._validate_and_accept()
    assert dlg.result_config is None
    assert _remplacante(db, "VIEILLE") == "ZZ9000"
    dlg.alertes_liaisons.boutons[0].click()                 # « Garder ZZ9000 »
    assert boite.members.refs() == [B]
    assert dlg.ok_btn.isEnabled() and _carte(dlg, A)['alerte'].isHidden()


def test_remplacee_par_d_une_carte_contre_la_base(ouvrir, test_db_manager):
    test_db_manager.add_supersession(B, "ZZ9000")
    dlg = ouvrir()
    _carte(dlg, B)['remplacante'].add_refs("AUTRE")
    dlg._maj_liaisons_lot()
    assert not dlg.ok_btn.isEnabled()
    dlg.alertes_liaisons.boutons[0].click()
    assert _carte(dlg, B)['remplacante'].refs() == [] and dlg.ok_btn.isEnabled()


def test_membre_du_lot_retire_revient_au_reservoir(ouvrir, test_db_manager):
    test_db_manager.add_supersession(B, "ZZ9000")
    dlg = ouvrir()
    _lignee(dlg, A, [B])
    dlg.alertes_liaisons.boutons[0].click()
    assert B in dlg._relations_groups_zone.reservoir.refs()
    assert dlg._conflits_liaisons == []


def test_memes_liens_qu_en_base_acceptes(ouvrir, test_db_manager):
    """Réimport d'un lot déjà importé : rien à signaler."""
    test_db_manager.add_supersession(B, A)
    dlg = ouvrir()
    _lignee(dlg, A, [B])
    assert dlg._conflits_liaisons == [] and dlg.ok_btn.isEnabled()


def test_boucle_fermee_par_la_base(test_db_manager):
    test_db_manager.add_supersession("X", "Y")
    conflits = conflits_avec_base([("Y", "X")], LecteurLiaisons(test_db_manager).chaine)
    assert len(conflits) == 1 and "Boucle" in conflits[0].texte and conflits[0].en_base == "X"


def test_beaucoup_de_contradictions(ouvrir, test_db_manager):
    vieilles = [f"V{i}" for i in range(6)]
    for v in vieilles:
        test_db_manager.add_supersession(v, "ZZ9000")
    dlg = ouvrir()
    _lignee(dlg, A, vieilles)
    assert len(dlg._conflits_liaisons) == 6 and dlg.alertes_liaisons._pile.count() == 4


def test_gestionnaire_ferme_relit_la_base(ouvrir, test_db_manager):
    from types import SimpleNamespace
    appels = []
    dlg = ouvrir()
    dlg.import_manager.main_window = SimpleNamespace(piece_management_service=SimpleNamespace(
        ouvrir_par_dessus=lambda ref, fin: appels.append((ref, fin))))
    test_db_manager.add_supersession(A, "N1")
    dlg._lecteur_liaisons.oublier()
    _choisir(dlg, A)
    dlg._maj_liaisons_lot()
    dlg.frise_lot.lien_gestionnaire.click()
    assert appels[0][0] == A
    test_db_manager.add_supersession(A, "N2")
    appels[0][1]()
    assert dlg.frise_lot.remplacee_par.fixes() == ["N2"]
