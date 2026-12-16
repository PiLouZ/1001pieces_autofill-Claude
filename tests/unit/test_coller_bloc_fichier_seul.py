"""
Coller le bloc d'un fournisseur à l'import d'UN seul fichier : le panneau est dans
la section Succession, « Appliquer » remplit la réf. associée de la pièce et ses
champs « remplace / remplacée par / équivalente à » selon la place que le bloc lui
donne ; les paires sans la pièce sont écrites à l'import.
"""

from src.core.import_manager import (
    FileType, ImportConfiguration, ImportFile, ImportManager, ImportType,
)

BLOC = """C00507320 488000507320
Remplace les références :
C00259740 482000023060
C00508039 488000508039
C00518024 488000518024
Références équivalentes : 93467637 C00316028 481246688999
"""


def _dialog(db, ref):
    from src.ui.fenetre_import import ImportDialog
    im = ImportManager(db_manager=db, parent_widget=None)
    f = ImportFile(path=f"/x/{ref}.pdf", type=FileType.PDF, suggested_reference=ref,
                   suggested_label='Joint de porte')
    f.data = [['Ref technique', 'Marque', 'Type'], ['MOD1', 'Indesit', 'Lave-linge']]
    cfg = ImportConfiguration(files=[f], has_headers=True, import_type=ImportType.SINGLE_FILE)
    dlg = ImportDialog(None, cfg, im)
    dlg._load_data_deferred()
    return dlg, im


def _appliquer(dlg, texte=BLOC):
    dlg.bouton_coller_bloc.setChecked(True)
    dlg.panneau_bloc.saisie.setPlainText(texte)
    dlg.panneau_bloc.lire()
    dlg.panneau_bloc._sur_appliquer()


def _paires(dlg):
    return {frozenset(p) for p in dlg._paires_hors_lot}


def test_panneau_present_et_ferme(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00507320')
    assert dlg._relations_groups_zone is None
    assert dlg.panneau_bloc.isHidden()
    dlg.bouton_coller_bloc.setChecked(True)
    assert not dlg.panneau_bloc.isHidden()
    dlg.panneau_bloc.lire()
    assert dlg._statut_ligne_bloc is not None


def test_statut_ce_fichier(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00507320')
    dlg.bouton_coller_bloc.setChecked(True)
    dlg.panneau_bloc.saisie.setPlainText(BLOC)
    dlg.panneau_bloc.lire()
    lignes = dlg.panneau_bloc._lignes
    assert dlg._statut_ligne_bloc(lignes[0]) == (False, "ce fichier")
    assert dlg._statut_ligne_bloc(lignes[3]) == (False, "hors lot · paire créée à l'import")


def test_piece_courante(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00507320')
    _appliquer(dlg)
    assert dlg.champ_associee.valeur() == '488000507320'
    assert dlg.succ_replaces_input.refs() == ['C00259740', 'C00508039', 'C00518024']
    assert dlg.succ_replaced_by_input.refs() == []
    assert dlg.equiv_input.refs() == ['93467637', 'C00316028']
    assert frozenset(('C00518024', '488000518024')) in _paires(dlg)
    assert frozenset(('C00507320', '488000507320')) not in _paires(dlg)   # sur la pièce


def test_piece_ancienne(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00508039')
    _appliquer(dlg)
    assert dlg.champ_associee.valeur() == '488000508039'
    assert dlg.succ_replaced_by_input.refs() == ['C00507320']
    assert dlg.succ_replaces_input.refs() == [] and dlg.equiv_input.refs() == []
    assert frozenset(('C00507320', '488000507320')) in _paires(dlg)
    assert "importez-les ensemble" in dlg.bilan_collage.text()


def test_piece_equivalente(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00316028')
    _appliquer(dlg)
    assert dlg.champ_associee.valeur() == '481246688999'
    assert dlg.equiv_input.refs() == ['C00507320']
    assert dlg.succ_replaced_by_input.refs() == []


def test_piece_jumelle_du_bloc(qapp, test_db_manager):
    """Fichier 488000507320.pdf : la jumelle de la courante prend sa place."""
    dlg, _ = _dialog(test_db_manager, '488000507320')
    _appliquer(dlg)
    assert dlg.champ_associee.valeur() == 'C00507320'
    assert dlg.succ_replaces_input.refs() == ['C00259740', 'C00508039', 'C00518024']


def test_piece_hors_bloc(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00999999')
    _appliquer(dlg)
    assert dlg.succ_replaces_input.refs() == [] and dlg.succ_replaced_by_input.refs() == []
    assert "n'est pas dans le bloc" in dlg.bilan_collage.text()
    assert len(_paires(dlg)) == 5


def test_saisie_jamais_ecrasee(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00508039')
    dlg.succ_replaced_by_input.set_refs(['C00111111'])
    dlg.champ_associee.champ.set_refs(['488000111111'])
    _appliquer(dlg)
    assert dlg.succ_replaced_by_input.refs() == ['C00111111']
    assert dlg.champ_associee.valeur() == '488000111111'
    assert "déjà C00111111" in dlg.bilan_collage.text()


def test_controle(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00507320')
    assert "la pièce n'a pas de réf. associée" in dlg.controle_associees.text()
    dlg.succ_replaces_input.set_refs(['C00518024'])
    assert "1 réf. liée sans jumelle" in dlg.controle_associees.text()
    _appliquer(dlg)
    assert "Chaque réf." in dlg.controle_associees.text()


def test_sans_collage_rien_ne_change(qapp, test_db_manager):
    dlg, _ = _dialog(test_db_manager, 'C00507320')
    dlg._validate_and_accept()
    assert dlg.result_config.paires_hors_lot is None
    assert dlg.result_config.succession_replaces is None


def test_ecriture_en_base(qapp, test_db_manager):
    db = test_db_manager
    dlg, im = _dialog(db, 'C00507320')
    _appliquer(dlg)
    dlg._validate_and_accept()
    cfg = dlg.result_config
    results = {}
    im._apply_succession_from_config(cfg, results)
    im._appliquer_references_associees(cfg, results)
    im._lier_paires_hors_lot(cfg, results)
    assert db.reference_associee('C00518024') == (True, '488000518024')
    assert db.conn.execute("SELECT ref_new FROM piece_supersessions WHERE ref_old = ?",
                           ['C00518024']).fetchone()[0] == 'C00507320'
    assert not db.conn.execute("SELECT 1 FROM piece_supersessions WHERE ref_old = ?",
                               ['488000518024']).fetchone()
