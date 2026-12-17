"""
Coller le bloc d'un fournisseur : la 1ʳᵉ référence de chaque ligne est la
PRINCIPALE de la paire, jusqu'en base, quel que soit le fichier importé.

Cas réel (2026-12-17) : bloc « C00939985 S262900090 / Remplace les références :
C00903641 262510005, C00865333 262900090, C00868516 262900074 », importé avec
les PDF Beko. Avant : chaque carte Beko devenait la principale de sa paire, et
S262900090 (forme inconnue) n'était pas reconnue jumelle de la courante.
"""

from src.core.import_manager import (
    FileType, ImportConfiguration, ImportFile, ImportManager, ImportType,
)

BLOC = """C00939985 S262900090
Remplace les références : C00903641 262510005
C00865333 262900090
C00868516 262900074"""
PAIRES = {'C00939985': 'S262900090', 'C00903641': '262510005',
          'C00865333': '262900090', 'C00868516': '262900074'}
BEKO = ['S262900090', '262510005', '262900090', '262900074']
INDESIT = ['C00939985', 'C00903641', 'C00865333', 'C00868516']


def _dialog(db, refs, type_fichier=FileType.PDF):
    from src.ui.fenetre_import import ImportDialog
    im = ImportManager(db_manager=db, parent_widget=None)
    files = []
    for i, ref in enumerate(refs):
        chemin = f"/x/{ref}.pdf" if type_fichier == FileType.PDF else f"Collage {ref}"
        f = ImportFile(path=chemin, type=type_fichier, suggested_reference=ref,
                       suggested_label='Joint de porte')
        f.data = [['Ref technique', 'Ref commerciale', 'Marque', 'Type', 'Autre référence'],
                  [f'MOD{ref}', f'COM{i}', 'Beko', 'Lave-linge', '']]
        files.append(f)
    import_type = ImportType.MULTI_FILE if len(refs) > 1 else ImportType.SINGLE_FILE
    cfg = ImportConfiguration(files=files, has_headers=True, import_type=import_type)
    dlg = ImportDialog(None, cfg, im)
    dlg._load_data_deferred()
    return dlg, im


def _appliquer(dlg):
    dlg.bouton_coller_bloc.setChecked(True)
    dlg.panneau_bloc.saisie.setPlainText(BLOC)
    dlg.panneau_bloc.lire()
    dlg.panneau_bloc._sur_appliquer()


def _champs(dlg):
    return {c.reference: c for _, c in dlg._champs_associes}


def _ecrire(dlg, im):
    results = {}
    im._appliquer_references_associees(dlg.result_config, results)
    im._lier_paires_hors_lot(dlg.result_config, results)
    return results


def test_lot_beko_principales_indesit(qapp, test_db_manager):
    """PDF Beko : chaque carte reçoit son Indesit comme réf. PRINCIPALE (⇄), la
    carte garde ses appareils ; S262900090 est retenue Beko."""
    db = test_db_manager
    dlg, im = _dialog(db, BEKO)
    champs = _champs(dlg)
    dlg.bouton_coller_bloc.setChecked(True)
    dlg.panneau_bloc.saisie.setPlainText(BLOC)
    dlg.panneau_bloc.lire()
    lignes = dlg.panneau_bloc._lignes
    conflit, texte = dlg._statut_ligne_bloc(lignes[1])
    assert not conflit and "C00903641 réf. principale de la carte 262510005" in texte
    conflit, texte = dlg._statut_ligne_bloc(lignes[0])
    assert not conflit and "C00939985 réf. principale de la carte S262900090" in texte
    dlg.panneau_bloc._sur_appliquer()
    for principale, beko in PAIRES.items():
        assert champs[beko].valeur() == principale
        assert champs[beko].inversee, beko
    # Les principales hors lot ont leur jumelle sur une carte : rien à compléter
    assert "sans jumelle" not in dlg.controle_associees.text()
    dlg._validate_and_accept()
    rc = dlg.result_config
    assert rc.references_associees == PAIRES
    assert rc.origines_declarees == {'S262900090': 'Beko'}
    assert not rc.paires_hors_lot

    _ecrire(dlg, im)
    for principale, beko in PAIRES.items():
        assert db.reference_associee(principale) == (True, beko)
        assert db.reference_principale_de(beko) == principale


def test_lot_indesit_inchange(qapp, test_db_manager):
    """NON-RÉGRESSION : cartes des principales, paires posées sans ⇄."""
    dlg, _ = _dialog(test_db_manager, INDESIT)
    _appliquer(dlg)
    champs = _champs(dlg)
    for principale, beko in PAIRES.items():
        assert champs[principale].valeur() == beko and not champs[principale].inversee
    dlg._validate_and_accept()
    assert dlg.result_config.references_associees == PAIRES


def test_cartes_saisies_paires_hors_lot_dans_le_bon_sens(qapp, test_db_manager):
    """Collage (réf. saisie) : « ⇄ » changerait la réf. de la pièce ; la paire part
    hors lot, écrite à l'import la principale d'abord."""
    db = test_db_manager
    dlg, im = _dialog(db, ['262510005', '262900090'], FileType.CLIPBOARD)
    _appliquer(dlg)
    champs = _champs(dlg)
    assert champs['262510005'].valeur() == '' and champs['262510005'].reference == '262510005'
    assert ('C00903641', '262510005') in dlg._paires_hors_lot
    assert ('C00865333', '262900090') in dlg._paires_hors_lot
    dlg._validate_and_accept()
    _ecrire(dlg, im)
    assert db.reference_associee('C00903641') == (True, '262510005')
    assert db.reference_principale_de('262900090') == 'C00865333'


def test_fichier_seul_beko(qapp, test_db_manager):
    """Un seul PDF 262510005 : la principale C00903641 est posée par ⇄."""
    db = test_db_manager
    dlg, im = _dialog(db, ['262510005'])
    _appliquer(dlg)
    assert dlg.champ_associee.valeur() == 'C00903641' and dlg.champ_associee.inversee
    assert "réf. principale C00903641" in dlg.bilan_collage.text()
    dlg._validate_and_accept()
    assert dlg.result_config.references_associees == {'C00903641': '262510005'}
