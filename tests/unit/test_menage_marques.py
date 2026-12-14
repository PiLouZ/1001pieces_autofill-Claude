"""
Ménage des marques (2026-11-24).

- règle du mot collé : marque seulement, séparée par un espace, reste avec un
  chiffre, chauffage et désignations jamais touchés ;
- alias de marques : « Glem » → « Glem Gas », « Concord » → « Concorde », à
  l'import comme à la saisie ;
- liste calculée : références, marques, fusions (garde l'appareil intact le plus
  ancien, jamais deux types différents) ;
- service : simulation, écriture (historique, pièces transférées, comptage),
  second passage sans effet, retour arrière hors fusions, garde « valeur changée » ;
- import : les deux chemins gardent les références telles qu'importées (plus
  de retrait de la marque collée, 2026-12-14 : PDF et Agora d'une même pièce
  divergeaient) ; seule la casse de la marque est alignée ;
- liste versionnée lisible et cohérente.
"""

import sqlite3
from pathlib import Path

import pytest

from src.core.config import Config
from src.core.import_manager import (FileType, ImportConfiguration, ImportFile, ImportManager,
                                     ImportType, LabelConfiguration)
from src.data.database_manager import DatabaseManager
from src.services.casse_normalisation_service import CasseNormalisationService
from src.services.menage_marques_service import (
    NATURE_FUSION, NATURE_MARQUE, NATURE_REFERENCE, SENS_ANNULER, LigneMenage,
    MenageMarquesService, calculer_liste, ecrire_liste, lire_liste)
from src.utils.marque_collee import retirer_marque_collee

RACINE = Path(__file__).resolve().parents[2]
LISTE = RACINE / 'data' / 'corrections' / 'menage_marques.csv'


# ── Règle du mot collé ──────────────────────────────────────────────────────

@pytest.mark.parametrize('reference, marque, type_, attendu', [
    ('SMEG ST995', 'Smeg', 'Lave-vaisselle', 'ST995'),
    ('ST995 SMEG', 'Smeg', 'Lave-vaisselle', 'ST995'),
    ('XHD540IX GLEMGAS', 'Glem Gas', 'Hotte', 'XHD540IX'),
    ('GLEM GAS XHD540IX', 'Glem Gas', 'Hotte', 'XHD540IX'),
    ('LG WD-11401TB', 'LG', 'Lave-linge', 'WD-11401TB'),
    ('FTC 922 XS FRANKE', 'Franke', 'Hotte', 'FTC 922 XS'),
    ('SMEGST2FABBL2', 'Smeg', 'Lave-vaisselle', 'SMEGST2FABBL2'),     # collé sans espace
    ('SOG ABC123', 'Haier', 'Four', 'SOG ABC123'),                     # pas la marque
    ('SMEG LVFABCR', 'Smeg', 'Lave-vaisselle', 'SMEG LVFABCR'),        # reste sans chiffre
    ('SMEG', 'Smeg', 'Four', 'SMEG'),
    ('SAUTER VENISE VENTILO 1500 W', 'Sauter', 'Chauffage', 'SAUTER VENISE VENTILO 1500 W'),
    ('EQUATION 75L HM MONO STEATITE', 'Equation', 'Chauffe-eau', 'EQUATION 75L HM MONO STEATITE'),
    ('SAUTER VENISE VENTILO 1500 W', 'Sauter', '', 'SAUTER VENISE VENTILO 1500 W'),  # sans type
    ('SMEG TR93GR SI02', 'Smeg', '', 'TR93GR SI02'),
    ('ST995', 'Smeg', 'Four', 'ST995'),
    ('', 'Smeg', 'Four', ''),
    ('SMEG ST995', '', 'Four', 'SMEG ST995'),
])
def test_retirer_marque_collee(reference, marque, type_, attendu):
    assert retirer_marque_collee(reference, marque, type_) == attendu


# ── Alias de marques ────────────────────────────────────────────────────────

class _Base:
    def __init__(self, valeurs):
        self.valeurs = valeurs

    def valeurs_frequentes_colonne(self, colonne):
        return [(v, 1) for v in self.valeurs]

    def valeurs_colonne(self, colonne):
        return [(v,) for v in self.valeurs]


def test_alias_de_marques():
    service = CasseNormalisationService(_Base(['Glem Gas', 'Concorde', 'Glem']), 'manufacturer')
    service.charger()
    assert [service.normaliser(v) for v in ('Glem', 'GLEM', 'Concord', 'CONCORDE', 'Glem Gas')] == \
        ['Glem Gas', 'Glem Gas', 'Concorde', 'Concorde', 'Glem Gas']
    assert ('Glem', 'Glem Gas', 1) in service.alignements()
    # Base vide : l'alias donne le nom
    vide = CasseNormalisationService(_Base([]), 'manufacturer')
    assert vide.normaliser('CONCORD') == 'Concorde'
    # Les types ne sont pas concernés
    assert CasseNormalisationService(_Base([]), 'type').normaliser('Glem') == 'Glem'


# ── Liste calculée ──────────────────────────────────────────────────────────

APPAREILS = [
    # id, type, marque, ref_modele, commercial_ref
    (1, 'Lave-linge', 'Smeg', '46TLD/DIT', '46TL'),             # propre, ancien → gardé
    (2, 'Lave-linge', 'Smeg', 'SMEG 46TLD/DIT', '46TL SMEG'),   # → fusion dans 1
    (3, 'Four', 'Smeg', 'SMEG SE210P', 'SE210P SMEG'),          # nettoyé, sans doublon
    (4, 'Hotte', 'Glem', '07001920', 'K24'),                    # marque renommée
    (5, 'Chauffage', 'Sauter', '591015', 'SAUTER VENISE VENTILO 1500 W'),   # intact
    (6, 'Four', 'Haier', 'SOG ABC123', 'ABC123 SOG'),           # pas la marque : intact
    (7, 'Lave-linge', 'Far', 'FAR L61200', 'L61200 FAR'),       # nettoyé
    (8, 'Sèche-linge', 'Far', 'L61200', 'L61200'),              # même réf., autre type : pas de fusion
    (9, 'Lave-vaisselle', 'Smeg', 'SMEG LSA6447X2', 'LSA6447X2 SMEG'),   # deux sales identiques
    (10, 'Lave-vaisselle', 'Smeg', 'LSA6447X2 SMEG', 'SMEG LSA6447X2'),  # → fusion dans 9
]


def test_calculer_liste():
    lignes = calculer_liste(APPAREILS)
    par = {(l.nature, l.appareil_id, l.champ): l for l in lignes}
    assert par[(NATURE_MARQUE, 4, 'manufacturer')].apres == 'Glem Gas'
    assert par[(NATURE_REFERENCE, 2, 'ref_modele')].apres == '46TLD/DIT'
    assert par[(NATURE_REFERENCE, 3, 'commercial_ref')].apres == 'SE210P'
    assert par[(NATURE_FUSION, 2, '')].cible == 1
    assert par[(NATURE_FUSION, 10, '')].cible == 9
    assert not any(l.appareil_id in (1, 5, 6) for l in lignes)
    assert not any(l.nature == NATURE_FUSION and l.appareil_id in (7, 8) for l in lignes)
    # ordre : marques, références, fusions
    natures = [l.nature for l in lignes]
    assert natures == sorted(natures, key=[NATURE_MARQUE, NATURE_REFERENCE, NATURE_FUSION].index)


def test_liste_relue_identique(tmp_path):
    lignes = calculer_liste(APPAREILS)
    chemin = tmp_path / 'menage.csv'
    ecrire_liste(chemin, lignes)
    assert lire_liste(chemin) == lignes


def test_liste_invalide(tmp_path):
    chemin = tmp_path / 'faux.csv'
    chemin.write_text("nature;id;marque;champ;avant;apres;cible\nfusion;2;Smeg;;a;;2\n", encoding='utf-8')
    with pytest.raises(ValueError, match="cible"):
        lire_liste(chemin)
    chemin.write_text("nature;id;marque;champ;avant;apres;cible\nreference;2;Smeg;type;a;b;\n",
                      encoding='utf-8')
    with pytest.raises(ValueError, match="champ"):
        lire_liste(chemin)


# ── Service ─────────────────────────────────────────────────────────────────

@pytest.fixture
def base(tmp_path):
    chemin = str(tmp_path / 'menage.db')
    origine, recherche = Config.DB_FILE, Config.SEARCH_PIECES_ONLY
    Config.DB_FILE, Config.SEARCH_PIECES_ONLY = chemin, False
    db = DatabaseManager(chemin)
    cnx = sqlite3.connect(chemin)
    cnx.executemany("INSERT INTO appareils(id, type, manufacturer, ref_modele, commercial_ref) "
                    "VALUES (?, ?, ?, ?, ?)", APPAREILS)
    cnx.executemany("INSERT INTO pieces(id, ref_piece) VALUES (?, ?)", [(1, 'P1'), (2, 'P2'), (3, 'P3')])
    cnx.execute("INSERT INTO reference_decisions(ref_modele, decision) VALUES ('SMEG SE210P', 'DISTINCT')")
    cnx.executemany("INSERT INTO piece_associations(piece_id, appareil_id) VALUES (?, ?)",
                    [(1, 1), (1, 2), (2, 2), (3, 10)])
    cnx.commit()
    cnx.close()
    yield db, chemin
    db.close()
    Config.DB_FILE, Config.SEARCH_PIECES_ONLY = origine, recherche


def _appareils(db):
    return {r[0]: r[1:] for r in db.execute_query(
        "SELECT id, manufacturer, ref_modele, commercial_ref FROM appareils")}


def _pieces(db, ident):
    return sorted(r[0] for r in db.execute_query(
        "SELECT piece_id FROM piece_associations WHERE appareil_id = ?", (ident,)))


def test_simulation_n_ecrit_rien(base):
    db, _ = base
    service = MenageMarquesService(db)
    avant = _appareils(db)
    bilan = service.preparer(calculer_liste(service.lire_appareils()))
    assert bilan.par_nature() == {NATURE_MARQUE: 1, NATURE_REFERENCE: 10, NATURE_FUSION: 2}
    assert _appareils(db) == avant


def test_ecriture_fusion_historique_puis_annulation(base):
    db, _ = base
    service = MenageMarquesService(db)
    lignes = calculer_liste(service.lire_appareils())
    bilan = service.executer(lignes)
    assert bilan.ecrit and bilan.historique_ecrit and bilan.comptage_conforme
    assert bilan.fusions_ecrites == 2
    app = _appareils(db)
    assert 2 not in app and 10 not in app
    assert app[3] == ('Smeg', 'SE210P', 'SE210P')
    assert app[4][0] == 'Glem Gas'
    assert app[5] == ('Sauter', '591015', 'SAUTER VENISE VENTILO 1500 W')
    assert app[9] == ('Smeg', 'LSA6447X2', 'LSA6447X2')
    assert _pieces(db, 1) == [1, 2]          # P2 transférée, P1 non doublée
    assert _pieces(db, 9) == [3]
    assert db.execute_query("SELECT COUNT(*) FROM piece_associations WHERE appareil_id "
                            "NOT IN (SELECT id FROM appareils)")[0][0] == 0
    histo = db.execute_query("SELECT action_type, title, field_name FROM modifications_history")
    assert ('edit', "[Référence modèle]  'SMEG SE210P' → 'SE210P'", 'Référence modèle') in histo
    assert ('edit', "[Fabricant]  'Glem' → 'Glem Gas'", 'Fabricant') in histo
    assert sum(1 for h in histo if h[0] == 'delete') == 2
    assert db.execute_query("SELECT ref_modele FROM reference_decisions") == [('SE210P',)]

    # Second passage : rien à faire
    second = service.preparer(lignes)
    assert not second.a_faire and not second.ignorees

    # Retour arrière : références et marques, pas les fusions
    retour = service.executer(lignes, SENS_ANNULER)
    assert retour.fusions_ecrites == 0
    app = _appareils(db)
    assert app[3] == ('Smeg', 'SMEG SE210P', 'SE210P SMEG')
    assert app[4][0] == 'Glem'
    assert db.execute_query("SELECT ref_modele FROM reference_decisions") == [('SMEG SE210P',)]
    assert any('restaurant la sauvegarde' in raison for _, raison in retour.ignorees)


def test_valeur_changee_depuis_la_liste_jamais_ecrasee(base):
    db, _ = base
    service = MenageMarquesService(db)
    lignes = calculer_liste(service.lire_appareils())
    db.update_multiple_cells_batch({3: {'ref_modele': 'SE210P-MAIN'}})
    bilan = service.executer(lignes)
    assert _appareils(db)[3][1] == 'SE210P-MAIN'
    assert any(l.appareil_id == 3 and 'SE210P-MAIN' in raison for l, raison in bilan.ignorees)


# ── Import ──────────────────────────────────────────────────────────────────

REFERENCES = [("REF_TEST", "libelle")]


def _config():
    fichier = ImportFile(path='/tmp/inexistant.csv', type=FileType.CSV, suggested_reference='REF_TEST')
    config = ImportConfiguration(
        files=[fichier], import_type=ImportType.SINGLE_FILE, common_reference='REF_TEST',
        use_common_reference=True, label_config=LabelConfiguration(), individual_references={},
        individual_labels={}, csv_import_mode=2, has_headers=False)
    return config, fichier


@pytest.mark.parametrize('chemin_import', ['standard', 'batch'])
def test_import_garde_les_references_telles_quelles(base, chemin_import):
    db, _ = base
    avant = len(_appareils(db))
    manager = ImportManager(db_manager=db, parent_widget=None)
    manager._reinitialiser_etat_session()
    config, fichier = _config()
    traiter = (manager._process_data_import if chemin_import == 'standard'
               else manager._process_data_import_batch)
    traiter([['Four', 'Smeg', 'SMEG SF6400', 'SF6400 SMEG'],
             ['Hotte', 'GLEM', 'GLEMGAS GHC63BK', 'GHC63BK GLEMGAS']],
            REFERENCES, config, fichier, set())
    app = {(m, r, c) for m, r, c in _appareils(db).values()}
    assert ('Smeg', 'SMEG SF6400', 'SF6400 SMEG') in app
    assert ('Glem Gas', 'GLEMGAS GHC63BK', 'GHC63BK GLEMGAS') in app
    assert len(_appareils(db)) == avant + 2
    results = {}
    manager._tracer_completions_et_alignements(results)
    assert 'marques_retirees_des_refs' not in results
    assert ('GLEM', 'Glem Gas', 1) in results['marques_alignees']


def test_meme_appareil_deux_sources_un_seul_appareil(base):
    """Cas 900353 : la même ligne lue une fois sans marque (PDF, marque
    complétée ensuite) puis avec marque (Agora) retombe sur le même appareil."""
    db, _ = base
    manager = ImportManager(db_manager=db, parent_widget=None)
    manager._reinitialiser_etat_session()
    config, fichier = _config()
    manager._process_data_import([['', '', 'AVEA AC56E', 'AC56E AVEA']],
                                 REFERENCES, config, fichier, set())
    avant = len(_appareils(db))
    manager._reinitialiser_etat_session()
    manager._process_data_import([['', 'Avea', 'AVEA AC56E', 'AC56E AVEA']],
                                 REFERENCES, config, fichier, set())
    assert len(_appareils(db)) == avant


def _importer(db, chemin_import, lignes):
    manager = ImportManager(db_manager=db, parent_widget=None)
    manager._reinitialiser_etat_session()
    config, fichier = _config()
    traiter = (manager._process_data_import if chemin_import == 'standard'
               else manager._process_data_import_batch)
    traiter(lignes, REFERENCES, config, fichier, set())


def _lies_a_ref_test(db):
    return {r[0] for r in db.execute_query(
        "SELECT pa.appareil_id FROM piece_associations pa JOIN pieces p ON p.id = pa.piece_id "
        "WHERE p.ref_piece = 'REF_TEST'")}


@pytest.mark.parametrize('chemin_import', ['standard', 'batch'])
def test_retrouve_sans_la_marque_collee_sans_rien_reecrire(base, chemin_import):
    """Comparaison sans la marque collée (2026-12-14) : rien n'est réécrit,
    l'appareil déjà en base est retrouvé dans les deux sens."""
    db, chemin = base
    cnx = sqlite3.connect(chemin)
    cnx.executemany("INSERT INTO appareils(id, type, manufacturer, ref_modele, commercial_ref) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(900, '', 'Avea', 'AC56E', 'AC56E'),            # ménagé
                     (901, '', '', 'AVEA AC66G', 'AC66G AVEA'),      # PDF, marque vide
                     (903, '', 'Smeg', 'AC77K', 'AC77K'),            # autre marque
                     (904, '', 'Avea', 'AC88', 'AC88'),              # deux candidats
                     (905, '', 'Avea', 'AVEA AC88', 'AC88 AVEA')])
    cnx.commit()
    cnx.close()
    avant = len(_appareils(db))
    _importer(db, chemin_import, [
        ['Four', '', 'AVEA AC56E', 'AC56E AVEA'],      # → 900
        ['', 'Avea', 'AC66G', 'AC66G'],                # → 901
        ['', '', 'AVEA AC77K', 'AC77K AVEA'],          # marque ≠ : créé
        ['', 'Avea', 'AC88 AVEA', 'AVEA AC88']])       # 904 ou 905 : créé
    app = _appareils(db)
    assert len(app) == avant + 2
    assert app[900] == ('Avea', 'AC56E', 'AC56E')
    assert app[901] == ('Avea', 'AVEA AC66G', 'AC66G AVEA')    # marque vide complétée
    assert {900, 901} <= _lies_a_ref_test(db)
    assert not {903, 904, 905} & _lies_a_ref_test(db)
    assert ('', 'AVEA AC77K', 'AC77K AVEA') in app.values()
    # Type complété sur l'appareil retrouvé (vide en base)
    assert db.execute_query("SELECT type FROM appareils WHERE id = 900") == [('Four',)]


@pytest.mark.parametrize('chemin_import', ['standard', 'batch'])
def test_cas_900353_pdf_puis_agora(base, chemin_import):
    """PDF (marque vide, références brutes) puis Agora (marque fournie, mêmes
    références brutes ou sans marque) : mêmes appareils."""
    db, _ = base
    _importer(db, chemin_import, [['', '', 'BURG BCF60ZKB', 'BCF60ZKB BURG']])
    avant = len(_appareils(db))
    _importer(db, chemin_import, [['', 'Burg', 'BCF60ZKB', 'BCF60ZKB'],
                                  ['', 'Burg', 'BURG BCF60ZKB', 'BCF60ZKB BURG']])
    assert len(_appareils(db)) == avant


# ── Liste versionnée ────────────────────────────────────────────────────────

def test_liste_versionnee_lisible():
    lignes = lire_liste(LISTE)
    assert len(lignes) == 6944
    natures = {n: sum(1 for l in lignes if l.nature == n) for n in (NATURE_MARQUE, NATURE_REFERENCE, NATURE_FUSION)}
    assert natures == {NATURE_MARQUE: 9, NATURE_REFERENCE: 6906, NATURE_FUSION: 29}
    # Chaque référence nettoyée suit la règle
    for l in lignes:
        if l.nature == NATURE_REFERENCE:
            assert retirer_marque_collee(l.avant, l.marque) == l.apres, l
        if l.nature == NATURE_MARQUE:
            assert l.apres in ('Glem Gas', 'Concorde'), l
