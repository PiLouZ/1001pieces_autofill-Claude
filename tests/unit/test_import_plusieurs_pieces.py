"""
Import d'une seule source avec plusieurs pièces : chaque pièce a son panneau et sa
frise de liaisons, toutes sont associées aux mêmes appareils.
"""

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest

from src.core.import_manager import (FileType, ImportConfiguration, ImportFile, ImportManager,
                                     ImportType, PieceImport)
from src.services.liaisons_import import LecteurLiaisons, controler
from src.ui.fenetre_import import ImportDialog
from src.ui.frise_liaisons import EQUIVALENTES, REMPLACE, REMPLACEE_PAR

A, B, APPAREIL = "S136AA2016AJ", "S136AA2413", "K127.4.DPAJ.10"


@pytest.fixture
def ouvrir(qapp, test_db_manager):
    fenetres = []

    def _ouvrir(ref='', lignes=None, type_=FileType.CLIPBOARD, **champs):
        im = ImportManager(db_manager=test_db_manager, parent_widget=None)
        f = ImportFile("Collage" if type_ == FileType.CLIPBOARD else f"/x/{ref}.pdf", type_, ref,
                       data=lignes or [[APPAREIL]], **champs)
        dlg = ImportDialog(None, ImportConfiguration(files=[f], import_type=ImportType.SINGLE_FILE), im)
        dlg._load_data_deferred()
        fenetres.append(dlg)
        return dlg
    yield _ouvrir
    for d in fenetres:
        d.close()


def _importer(dlg, dry_run=False):
    dlg._validate_and_accept()
    assert dlg.result_config is not None, "import refusé"
    return dlg.import_manager._run_import_files(dlg.result_config, dry_run=dry_run)


def _pieces_de(db, ref_appareil):
    rows = db.execute_query(
        "SELECT p.ref_piece FROM pieces p JOIN piece_associations a ON a.piece_id = p.id "
        "JOIN appareils d ON d.id = a.appareil_id WHERE d.ref_modele = ? ORDER BY p.ref_piece",
        [ref_appareil])
    return [r[0] for r in rows]


def _remplacante(db, ref):
    rows = db.execute_query("SELECT ref_new FROM piece_supersessions WHERE ref_old = ?", [ref])
    return rows[0][0] if rows else None


# ── De bout en bout ──────────────────────────────────────────────────────────

def test_cas_utilisateur(ouvrir, test_db_manager):
    """K127.4.DPAJ.10 à créer, S136AA2016AJ et S136AA2413 à lui associer, chacune avec
    son libellé et ses liaisons ; les deux pièces restent indépendantes."""
    db = test_db_manager
    dlg = ouvrir()
    p1 = dlg._pieces[0]
    p1.champ_ref.setText(A)
    p1.champ_libelle.setText("Joint de porte")
    p1.frise.remplace.add_refs("ANCIENNE1 ANCIENNE2")
    p2 = dlg._ajouter_piece()
    assert p1.isHidden() and not p2.isHidden()
    p2.champ_ref.setText(B)
    p2.frise.equivalentes.add_refs("EQUIV1")
    p2.case_obsolete.setChecked(True)
    dlg._montrer_piece(p1)
    assert p1.frise.remplace.refs() == ["ANCIENNE1", "ANCIENNE2"]       # rien de perdu
    res = _importer(dlg)
    assert _pieces_de(db, APPAREIL) == [A, B]
    assert res['new_entries'] == 1 and res['associations_created'] == 2
    assert res['pieces_associees'] == [A, B]
    assert _remplacante(db, "ANCIENNE1") == _remplacante(db, "ANCIENNE2") == A
    assert db.get_equivalents(B) == ["EQUIV1"]
    assert db.get_equivalents(A) == [] and _remplacante(db, A) is None is _remplacante(db, B)
    assert db.get_descriptions([A, B]) == {A: "Joint de porte", B: ""}
    assert db.get_piece_status(B)['is_obsolete'] and not db.get_piece_status(A)['is_obsolete']


@pytest.mark.parametrize("n", [3, 60])
def test_moins_et_plus_de_50_lignes(ouvrir, test_db_manager, n):
    """Chemins ligne à ligne et par lot ; l'aperçu annonce ce que l'import fait."""
    lignes = [[f"MODELE{i:03d}"] for i in range(n)]
    dlg = ouvrir(lignes=lignes)
    dlg._pieces[0].champ_ref.setText(A)
    dlg._ajouter_piece(B)
    prevu = _importer(dlg, dry_run=True)
    res = dlg.import_manager._run_import_files(dlg.result_config)
    assert res['associations_created'] == prevu['associations_created'] == 2 * n
    assert _pieces_de(test_db_manager, "MODELE000") == [A, B]
    # Réimport : appareils et associations déjà là
    encore = dlg.import_manager._run_import_files(dlg.result_config)
    assert (encore['new_entries'], encore['associations_created'],
            encore['associations_existing']) == (0, 0, 2 * n)


def test_une_seule_piece_inchangee(ouvrir):
    dlg = ouvrir()
    dlg._pieces[0].champ_ref.setText(A)
    res = _importer(dlg)
    assert dlg.result_config.pieces_supplementaires is None
    assert dlg.result_config.individual_references == {"Collage": A}
    assert 'pieces_associees' not in res
    assert dlg.barre_pieces.isHidden() and not dlg._pieces[0].frise.ouverte


def test_piece_du_fichier_fixe(ouvrir):
    dlg = ouvrir(A, type_=FileType.PDF)
    dlg._ajouter_piece(B)
    assert dlg.barre_pieces.croix[0] is None and dlg.barre_pieces.croix[1] is not None
    dlg._retirer_piece(dlg._pieces[0])
    assert len(dlg._pieces) == 2
    dlg._validate_and_accept()
    c = dlg.result_config
    assert list(c.individual_references.values()) == [A]
    assert [p.reference for p in c.pieces_supplementaires] == [B]


# ── Liste des pièces ─────────────────────────────────────────────────────────

def test_ligne_vide_ignoree_meme_la_premiere(ouvrir):
    dlg = ouvrir()
    dlg._ajouter_piece(B)
    dlg._ajouter_piece()
    dlg._validate_and_accept()
    assert dlg.result_config.individual_references == {"Collage": B}
    assert dlg.result_config.pieces_supplementaires is None


def test_retrait_et_annulation(ouvrir):
    dlg = ouvrir()
    p1 = dlg._pieces[0]
    p1.champ_ref.setText(A)
    p1.frise.remplace.add_refs("VIEILLE")
    p2 = dlg._ajouter_piece(B)
    dlg._retirer_piece(p1)
    assert dlg._pieces == [p2] and dlg._piece_active is p2 and dlg._piece_principale is p2
    assert dlg.succ_replaces_input is p2.frise.remplace
    assert not dlg._message_retrait.isHidden()
    dlg._annuler_retrait()
    assert dlg._pieces == [p1, p2] and p1.frise.remplace.refs() == ["VIEILLE"]
    dlg._validate_and_accept()
    c = dlg.result_config
    assert {*c.individual_references.values(), *(p.reference for p in c.pieces_supplementaires)} == {A, B}


def test_plusieurs_refs_collees_une_piece_chacune(ouvrir, qapp):
    dlg = ouvrir()
    qapp.clipboard().setText(f"{A} {B}\nTROIS")
    dlg._pieces[0].champ_ref.paste()
    assert [p.reference() for p in dlg._pieces] == [A, B, "TROIS"]
    # Un espace tapé au clavier ne découpe rien
    dlg2 = ouvrir()
    QTest.keyClicks(dlg2._pieces[0].champ_ref, "AB 12")
    assert [p.reference() for p in dlg2._pieces] == ["AB 12"]


def test_ref_associee_par_piece(ouvrir):
    dlg = ouvrir()
    dlg._pieces[0].champ_ref.setText("C00507320")
    dlg._pieces[0].champ_associee.champ.set_refs(["488000507320"])
    p2 = dlg._ajouter_piece("C00508039")
    p2.champ_associee.champ.set_refs(["488000508039"])
    dlg._validate_and_accept()
    assert dlg.result_config.references_associees == {
        "C00507320": "488000507320", "C00508039": "488000508039"}


def test_bloc_fournisseur_sur_la_piece_affichee(ouvrir):
    dlg = ouvrir()
    dlg._pieces[0].champ_ref.setText(A)
    p2 = dlg._ajouter_piece("C00507320")
    dlg.bouton_coller_bloc.setChecked(True)
    assert p2.frise.corps.isHidden()
    dlg.panneau_bloc.saisie.setPlainText(
        "C00507320 488000507320\nRemplace les références :\nC00259740 482000023060\n")
    dlg.panneau_bloc.lire()
    dlg.panneau_bloc._sur_appliquer()
    assert p2.frise.remplace.refs() == ["C00259740"] and not p2.frise.corps.isHidden()
    assert p2.champ_associee.valeur() == "488000507320"
    assert dlg._pieces[0].frise.nombre() == 0


# ── Déjà en base ─────────────────────────────────────────────────────────────

def test_liaisons_en_base_en_lecture_seule(ouvrir, test_db_manager):
    db = test_db_manager
    db.add_supersession("VIEILLE", A)
    db.add_supersession(A, "NOUVELLE")
    db.add_equivalence(B, "EQB")
    dlg = ouvrir()
    p = dlg._pieces[0]
    p.champ_ref.setText(A)
    dlg._maj_pieces()
    f = p.frise
    assert f.ouverte
    assert f.remplace.fixes() == ["VIEILLE"] and f.remplacee_par.fixes() == ["NOUVELLE"]
    assert f.remplace.refs() == [] == f.remplacee_par.refs() and f.nombre() == 0
    assert f.remplacee_par.line_edit.isHidden() and not f.lien_gestionnaire.isHidden()
    p.champ_ref.setText(B)
    dlg._maj_pieces()
    assert f.equivalentes.fixes() == ["EQB"] and f.remplacee_par.fixes() == []
    assert f.lien_gestionnaire.isHidden()


def test_remplacante_en_base_jamais_ecrasee(ouvrir, test_db_manager):
    test_db_manager.add_supersession("VIEILLE", "AUTRE")
    dlg = ouvrir()
    p = dlg._pieces[0]
    p.champ_ref.setText(A)
    p.frise.remplace.add_refs("VIEILLE")
    assert not dlg.ok_btn.isEnabled()
    dlg._validate_and_accept()
    assert dlg.result_config is None
    assert "déjà remplacée par AUTRE en base" in dlg._conflits_liaisons[0].texte
    dlg.alertes_liaisons.boutons[0].click()                 # « Garder AUTRE »
    assert p.frise.remplace.refs() == [] and dlg.ok_btn.isEnabled()


def test_lignee_prolongee_sans_contradiction(ouvrir, test_db_manager):
    """O → M en base ; A remplace O et M : même lignée, comme les relations d'Agora."""
    test_db_manager.add_supersession("O", "M")
    dlg = ouvrir()
    dlg._pieces[0].champ_ref.setText(A)
    dlg._pieces[0].frise.remplace.add_refs("M O")
    assert dlg._conflits_liaisons == []


def test_lien_gestionnaire(ouvrir, test_db_manager):
    """Le lien ouvre le gestionnaire sur la réf. ; à sa fermeture, la base est relue."""
    from types import SimpleNamespace
    db = test_db_manager
    db.add_supersession(A, "NOUVELLE")
    appels = []
    dlg = ouvrir()
    dlg.import_manager.main_window = SimpleNamespace(piece_management_service=SimpleNamespace(
        ouvrir_par_dessus=lambda ref, fin: appels.append((ref, fin))))
    p = dlg._pieces[0]
    p.champ_ref.setText(A)
    dlg._maj_pieces()
    p.frise.lien_gestionnaire.click()
    assert appels[0][0] == A
    db.add_supersession(A, "CORRIGEE")
    appels[0][1]()
    assert p.frise.remplacee_par.fixes() == ["CORRIGEE"]


def test_gestionnaire_modal_par_dessus(qapp, test_db_manager):
    """Fenêtre d'import modale : le gestionnaire doit rester utilisable au-dessus,
    puis redevenir non modal."""
    from types import SimpleNamespace
    from PyQt5.QtWidgets import QDialog, QWidget
    from src.ui.piece_management_service import PieceManagementService
    from src.ui.pieces_manager import PiecesManagerWindow
    test_db_manager.create_piece_standalone(A, "Joint")
    gestionnaire = PiecesManagerWindow(None, test_db_manager)
    # Comptages lancés par une minuterie : ils survivraient à la base de test
    gestionnaire._lancer_comptages = lambda: None
    service = PieceManagementService.__new__(PieceManagementService)
    service.main_window = SimpleNamespace(pieces_manager=gestionnaire, db_manager=test_db_manager)
    import_ = QDialog()
    import_.setModal(True)
    import_.show()
    fermetures = []
    service.ouvrir_par_dessus(A, lambda: fermetures.append(1))
    assert qapp.activeModalWidget() is gestionnaire
    assert gestionnaire.search_input.text() == A
    gestionnaire.reject()
    assert fermetures == [1] and gestionnaire.windowModality() == Qt.NonModal
    assert import_.isVisible()
    gestionnaire.show()
    gestionnaire.reject()
    assert fermetures == [1]                                # plus branché
    import_.close()


# ── Contradictions entre pièces ──────────────────────────────────────────────

def test_deux_remplacantes(ouvrir):
    dlg = ouvrir()
    p1 = dlg._pieces[0]
    p1.champ_ref.setText(A)
    p1.frise.remplace.add_refs("VIEILLE")
    p2 = dlg._ajouter_piece(B)
    p2.frise.remplace.add_refs("VIEILLE")
    assert not dlg.ok_btn.isEnabled() and len(dlg._conflits_liaisons) == 1
    assert [b.text() for b in dlg.alertes_liaisons.boutons] == [f"Garder {A}", f"Garder {B}"]
    dlg.alertes_liaisons.boutons[1].click()
    assert p1.frise.remplace.refs() == [] and p2.frise.remplace.refs() == ["VIEILLE"]
    assert dlg.ok_btn.isEnabled()


def test_liaison_entre_pieces_vue_des_deux_cotes(ouvrir):
    dlg = ouvrir()
    dlg._pieces[0].champ_ref.setText(A)
    p2 = dlg._ajouter_piece(B)
    p2.frise.remplace.add_refs(A)
    f1 = dlg._pieces[0].frise
    assert f1.remplacee_par.fixes() == [B] and f1.lien_gestionnaire.isHidden()
    res = _importer(dlg)
    assert res['succession_created'] == 1


def test_mapping_et_contradiction_se_combinent(ouvrir):
    """Un format à compléter garde Importer grisé même sans contradiction."""
    dlg = ouvrir()
    dlg._mapping_widgets[0].is_mandatory_and_incomplete = lambda: True
    dlg._maj_pieces()
    assert not dlg.ok_btn.isEnabled()


def _controler(db, *pieces):
    lecteur = LecteurLiaisons(db)
    return controler(pieces, lecteur.chaine, lecteur.liaisons)


def test_controles_purs(test_db_manager):
    db = test_db_manager
    db.add_supersession("X", "Y")
    P = PieceImport
    assert _controler(db, P("Q", remplace=["W"])) == ([], [])
    boucle, _ = _controler(db, P("X", remplace=["Y"]))      # Y → X déclaré, X → Y en base
    assert len(boucle) == 1 and "Boucle" in boucle[0].texte
    boucle, _ = _controler(db, P("P1", remplace=["P2"]), P("P2", remplace=["P1"]))
    assert len(boucle) == 1 and "Boucle" in boucle[0].texte
    double, _ = _controler(db, P("P1"), P("P1"))
    assert "deux fois" in double[0].texte
    sans_ref, _ = _controler(db, P("P1"), P("", equivalentes=["E"]))
    assert "sans référence" in sans_ref[0].texte
    assert _controler(db, P("", equivalentes=["E"]))[0] == []       # avertissement habituel
    _, infos = _controler(db, P("P1", equivalentes=["E"]), P("P2", equivalentes=["E"]))
    assert "équivalentes entre elles" in infos[0]
    _, infos = _controler(db, P("P1", remplace=["E"], equivalentes=["E"]))
    assert "à la fois" in infos[0]


# ── Frise ────────────────────────────────────────────────────────────────────

def test_clic_droit_change_le_type(ouvrir):
    dlg = ouvrir()
    f = dlg._pieces[0].frise
    f.remplace.add_refs("R1")
    actions = dict(f.actions_menu(REMPLACE, "R1"))
    assert list(actions) == ["Passer en « Remplacée par »", "Passer en « Équivalente à »", "Retirer R1"]
    actions["Passer en « Équivalente à »"]()
    assert f.remplace.refs() == [] and f.equivalentes.refs() == ["R1"]
    f.remplacee_par.add_refs("N")                           # place prise
    assert "Passer en « Remplacée par »" not in dict(f.actions_menu(EQUIVALENTES, "R1"))


def test_glisser_entre_zones_deplace(ouvrir):
    f = ouvrir()._pieces[0].frise
    f.remplace.add_refs("R1")
    f.equivalentes.add_refs("R1")                           # dépôt fait par la zone cible
    f.remplace._sur_glissee("R1", f.equivalentes)
    assert f.remplace.refs() == [] and f.equivalentes.refs() == ["R1"]


def test_boutons_ouvrent_la_zone(ouvrir, qapp):
    dlg = ouvrir()
    dlg.show()
    f = dlg._pieces[0].frise
    assert f.corps.isHidden()
    f.boutons[REMPLACEE_PAR].click()
    assert not f.corps.isHidden() and all(b.isHidden() for b in f.boutons.values())
    QTest.keyClicks(f.remplacee_par.line_edit, "NEUVE ")
    assert f.remplacee_par.refs() == ["NEUVE"]


def test_historique_cite_les_pieces():
    from src.ui.main_refactored import MainWindow
    assert MainWindow._ligne_pieces_associees({'pieces_associees': [A, B]}) == \
        f"     ==> Pièces : {A}, {B}\n"
    assert MainWindow._ligne_pieces_associees({}) == ""
