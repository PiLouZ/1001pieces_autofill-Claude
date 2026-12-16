"""
Coller le bloc d'un fournisseur, lot 3 : panneau de la fenêtre d'import
(plusieurs fichiers), « Appliquer » qui pré-remplit, ligne de contrôle des réf.
associées, et écriture à l'import des paires sans carte.

Cas réel : bloc « C00507320 488000507320 / Remplace les références :
C00259740 482000023060, C00508039 488000508039, C00518024 488000518024 » et
3 fichiers seulement (C00508039, C00507320, C00259740).
"""

import pytest

from src.core.import_manager import (
    FileType, ImportConfiguration, ImportFile, ImportManager, ImportType,
)
from src.services.import_relations import KIND_EQUIVALENCE, KIND_SUCCESSION, count_planned_relations

BLOC = """C00507320 488000507320
Remplace les références :
C00259740 482000023060
C00508039 488000508039
C00518024 488000518024
"""
FICHIERS = ['C00508039', 'C00507320', 'C00259740']


def _dialog(db, refs=FICHIERS):
    from src.ui.fenetre_import import ImportDialog
    im = ImportManager(db_manager=db, parent_widget=None)
    files = []
    for i, ref in enumerate(refs):
        f = ImportFile(path=f"Collage {ref}", type=FileType.CLIPBOARD, suggested_reference=ref,
                       suggested_label='Joint de porte')
        f.data = [['Ref technique', 'Ref commerciale', 'Marque', 'Type', 'Autre référence'],
                  [f'MOD{ref}', f'COM{i}', 'Indesit', 'Lave-linge', '']]
        files.append(f)
    cfg = ImportConfiguration(files=files, has_headers=True, import_type=ImportType.MULTI_FILE)
    dlg = ImportDialog(None, cfg, im)
    dlg._load_data_deferred()
    return dlg, im


def _coller(dlg, texte=BLOC, roles=None):
    dlg.bouton_coller_bloc.setChecked(True)
    panneau = dlg.panneau_bloc
    panneau.saisie.setPlainText(texte)
    panneau.lire()
    for cle, role in (roles or {}).items():
        choix = panneau._choix_roles[cle]
        choix.setCurrentIndex(choix.findData(role))
    return panneau


def _champs(dlg):
    return {c.reference: c for _, c in dlg._champs_associes}


def _lignees(dlg):
    return [g for g in dlg._relations_groups_zone.groups() if g.kind == KIND_SUCCESSION]


class TestPanneau:
    def test_ferme_a_l_ouverture_et_bouton_present(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        assert dlg.panneau_bloc.isHidden()
        dlg.bouton_coller_bloc.setChecked(True)
        assert not dlg.panneau_bloc.isHidden()
        dlg.panneau_bloc.fermer()
        assert not dlg.bouton_coller_bloc.isChecked()

    def test_zone_repliee_pendant_le_collage(self, qapp, test_db_manager):
        """Panneau ouvert : la zone des lignées se replie (sinon, sur un écran bas,
        Qt faisait chevaucher l'aperçu et son récap) ; elle revient ensuite."""
        dlg, _ = _dialog(test_db_manager)
        zone = dlg._relations_groups_zone
        assert not zone.isHidden()
        panneau = _coller(dlg)
        assert zone.isHidden()
        panneau._sur_appliquer()
        assert not zone.isHidden() and panneau.isHidden()
        dlg.bouton_coller_bloc.setChecked(True)
        assert zone.isHidden()
        dlg.panneau_bloc.fermer()
        assert not zone.isHidden()

    def test_apercu_du_cas_reel(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        panneau = _coller(dlg)
        assert [l.reference for l in panneau._lignes] == [
            'C00507320', 'C00259740', 'C00508039', 'C00518024']
        assert all(c.isChecked() for c in panneau._cases.values())
        assert dlg._statut_ligne_bloc(panneau._lignes[3]) == (False, "hors lot · paire créée à l'import")
        assert dlg._statut_ligne_bloc(panneau._lignes[1]) == (False, "carte du lot")
        assert "4 paires de réf. associées" in panneau.recap.text()
        assert panneau.bouton_appliquer.isEnabled()

    def test_bloc_vide_rien_a_appliquer(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        panneau = _coller(dlg, "rien ici")
        assert not panneau.bouton_appliquer.isEnabled()


class TestAppliquer:
    def test_cas_reel_pre_rempli(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        panneau = _coller(dlg)
        panneau._sur_appliquer()
        assert panneau.isHidden()
        champs = _champs(dlg)
        assert champs['C00507320'].valeur() == '488000507320'
        assert champs['C00259740'].valeur() == '482000023060'
        assert champs['C00508039'].valeur() == '488000508039'
        assert dlg._paires_hors_lot == [('C00518024', '488000518024')]
        [g] = _lignees(dlg)
        assert g.courante == 'C00507320'
        assert set(g.members) == {'C00507320', 'C00259740', 'C00508039', 'C00518024'}
        # Les jumelles ne sont jamais rangées en anciennes
        assert not {'488000507320', '482000023060', '488000508039', '488000518024'} & set(g.members)
        assert dlg._relations_groups_zone.reservoir.refs() == []
        assert "lignée : C00507320 remplace 3 réf." in dlg.bilan_collage.text()

    def test_saisie_existante_jamais_ecrasee(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        _champs(dlg)['C00259740'].champ.set_refs(['482000099999'])
        panneau = _coller(dlg)
        conflit, texte = dlg._statut_ligne_bloc(panneau._lignes[1])
        assert conflit and "porte déjà 482000099999" in texte
        panneau._sur_appliquer()
        assert _champs(dlg)['C00259740'].valeur() == '482000099999'
        assert "Non posé" in dlg.bilan_collage.text()

    def test_ligne_decochee(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        panneau = _coller(dlg)
        panneau._cases['C00518024'].setChecked(False)
        panneau._sur_appliquer()
        assert dlg._paires_hors_lot == []
        assert 'C00518024' not in _lignees(dlg)[0].members

    def test_sans_en_tete_ancienne_par_defaut_ou_equivalente(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        texte = ("C00507320 488000507320 C00259740 482000023060 C00508039 488000508039 "
                 "C00518024 488000518024")
        panneau = _coller(dlg, texte, roles={'C00508039': 'equivalentes'})
        panneau._sur_appliquer()
        [g] = _lignees(dlg)
        assert set(g.members) == {'C00507320', 'C00259740', 'C00518024'}
        [eq] = [x for x in dlg._relations_groups_zone.groups() if x.kind == KIND_EQUIVALENCE]
        assert eq.members == ['C00508039'] and eq.cross_equivalent and g.cross_equivalent

    def test_equivalentes_sans_anciennes(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        panneau = _coller(dlg, "C00507320 488000507320\nRéférences équivalentes : C00508039 93467637")
        panneau._sur_appliquer()
        assert _lignees(dlg) == []
        [eq] = [x for x in dlg._relations_groups_zone.groups() if x.kind == KIND_EQUIVALENCE]
        assert eq.members == ['C00507320', 'C00508039', '93467637']

    def test_oublier_les_paires_hors_lot(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        _coller(dlg)._sur_appliquer()
        dlg._oublier_paires_hors_lot()
        assert dlg._paires_hors_lot == []
        assert "hors lot" not in dlg.bilan_collage.text()


class TestControle:
    def test_a_completer_puis_complet(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        dlg._maj_controle_associees()
        label = dlg.controle_associees
        assert not label.isHidden()
        assert "3 réf. du lot sans réf. associée" in label.text()
        _coller(dlg)._sur_appliquer()
        dlg._maj_controle_associees()
        assert label.text().startswith("Chaque réf.")

    def test_hors_lot_sans_jumelle(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        zone = dlg._relations_groups_zone
        zone.ajouter_refs(zone._succ_boxes[0], ['C00518024'])
        dlg._maj_controle_associees()
        assert "1 réf. hors lot sans jumelle" in dlg.controle_associees.text()

    def test_cache_hors_trois_groupes(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager, refs=['AS6015830', 'AS6015831'])
        dlg._maj_controle_associees()
        assert dlg.controle_associees.isHidden()

    def test_clic_va_a_la_carte(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        dlg._aller_a_la_carte_a_completer()       # sans erreur, focus demandé


class TestImport:
    def test_validation_transmet_tout(self, qapp, test_db_manager):
        dlg, _ = _dialog(test_db_manager)
        _coller(dlg)._sur_appliquer()
        dlg._validate_and_accept()
        rc = dlg.result_config
        assert rc.references_associees == {'C00507320': '488000507320',
                                           'C00259740': '482000023060',
                                           'C00508039': '488000508039'}
        assert rc.paires_hors_lot == [('C00518024', '488000518024')]
        counts = count_planned_relations(rc.relations_groups, rc.relations_cards or [])
        assert counts['successions'] == 3 and counts['obsoletes'] == 3

    def test_sans_collage_rien_ne_change(self, qapp, test_db_manager):
        """NON-RÉGRESSION : sans collage, aucune paire hors lot ni relation."""
        dlg, _ = _dialog(test_db_manager)
        dlg._validate_and_accept()
        rc = dlg.result_config
        assert rc.paires_hors_lot is None
        assert rc.references_associees is None
        assert not rc.relations_groups

    def test_ecriture_en_base(self, qapp, test_db_manager):
        db = test_db_manager
        dlg, im = _dialog(db)
        _coller(dlg)._sur_appliquer()
        dlg._validate_and_accept()
        results = {}
        im._apply_relations_from_config(dlg.result_config, results)
        im._appliquer_references_associees(dlg.result_config, results)
        im._lier_paires_hors_lot(dlg.result_config, results)
        assert results['paires_hors_lot'] == 1
        assert db.reference_associee('C00518024') == (True, '488000518024')
        # L'ancienne sans fichier est remplacée et obsolète ; sa jumelle ne l'est pas
        ob = dict(db.conn.execute("SELECT ref_piece, is_obsolete FROM pieces "
                                  "WHERE ref_piece IN ('C00518024', '488000518024')").fetchall())
        assert ob['C00518024'] == 1 and not ob['488000518024']
        assert db.conn.execute("SELECT ref_new FROM piece_supersessions WHERE ref_old = ?",
                               ['C00518024']).fetchone()[0] == 'C00507320'
        assert not db.conn.execute("SELECT 1 FROM piece_supersessions WHERE ref_old = ?",
                                   ['488000518024']).fetchone()

    def test_reponse_memorisee_jamais_remplacee(self, qapp, test_db_manager):
        db = test_db_manager
        db.definir_references_associees([('C00518024', '488000999999')], '2026-12-16')
        dlg, im = _dialog(db)
        panneau = _coller(dlg)
        conflit, texte = dlg._statut_ligne_bloc(panneau._lignes[3])
        assert conflit and "déjà associée à 488000999999" in texte
        panneau._sur_appliquer()
        dlg._validate_and_accept()
        results = {}
        im._lier_paires_hors_lot(dlg.result_config, results)
        assert results['paires_hors_lot'] == 0
        assert db.reference_associee('C00518024') == (True, '488000999999')
