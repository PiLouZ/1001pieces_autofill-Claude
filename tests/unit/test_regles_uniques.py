"""Règles ramenées à un seul endroit (lot 3 de l'audit des duplications, 2026-12-28).

Écrits et verts AVANT le regroupement : ils fixent ce que faisaient les copies (sauf
ceux de la dernière section, qui vérifient qu'il n'en reste qu'une).
Les résultats attendus sont donnés en dur, ou par l'ancienne formule recopiée ici.
Aucun appel réseau : `urlopen` est toujours remplacé."""

import io
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import pytest

from src.utils.everyparts import client as client_ep
from src.utils.prestashop import client as client_ps

MIDI = datetime(2026, 12, 28, 12, 0, 0)


# ─── 1. EveryParts : fiche prête à envoyer ───────────────────────────────────

# (origine, ajoutée le) → prête, à midi le 28/12
CAS_PRETE = [
    ('fiche', datetime(2026, 12, 27, 23, 59, 59), True),
    ('fiche', datetime(2026, 12, 28, 0, 0, 0), False),        # minuit pile : import déjà passé
    ('fiche', datetime(2026, 12, 28, 11, 0, 0), False),
    ('reprise', datetime(2026, 12, 28, 11, 0, 0), True),      # déjà sur la boutique
    ('reprise', datetime(2026, 12, 1, 8, 0, 0), True),
]


@pytest.fixture
def file_ep(tmp_path):
    from src.utils.everyparts.base import BaseEveryParts
    base = BaseEveryParts(str(tmp_path / 'everyparts.db'))
    for n, (origine, quand, _) in enumerate(CAS_PRETE, start=1):
        base.ajouter(n, f'C{n}', [100 + n], maintenant=quand, origine=origine)
    return base


def test_fenetre_et_envoi_decident_pareil(file_ep):
    from src.ui.everyparts_dialog import NUIT, PRETS, classer
    from src.utils.everyparts.envoi import a_envoyer
    attendus = {n for n, cas in enumerate(CAS_PRETE, start=1) if cas[2]}
    prets, reportes, nb = a_envoyer(file_ep, maintenant=MIDI)
    assert set(prets) == attendus == {1, 4, 5} and set(reportes) == {2, 3} and nb == 3
    onglets = classer(file_ep.produits_en_file(), MIDI)
    assert {p['id_product'] for p in onglets[PRETS]} == attendus
    assert {p['id_product'] for p in onglets[NUIT]} == {2, 3}


def test_forcer_ne_change_que_l_envoi(file_ep):
    from src.utils.everyparts.envoi import a_envoyer
    prets, reportes, nb = a_envoyer(file_ep, forcer=['2'], maintenant=MIDI)     # n° en texte accepté
    assert set(prets) == {1, 2, 4, 5} and reportes == [3] and nb == 4


# ─── 2. TVA et prix affichés ─────────────────────────────────────────────────

def _ancien_texte(ht):
    return f"{ht * 1.2:.2f} € TTC ({ht:.2f} € HT)".replace('.', ',')


def test_prix_ttc_ht_au_caractere_pres():
    from src.utils.prestashop.site import comparer, euros_ttc_ht
    assert euros_ttc_ht(37.5) == '45,00 € TTC (37,50 € HT)'
    assert euros_ttc_ht(1234.5) == '1481,40 € TTC (1234,50 € HT)'
    assert euros_ttc_ht(None) == euros_ttc_ht(0) == euros_ttc_ht(0.0) == ''
    for centimes in range(1, 60_000, 7):
        ht = round(centimes / 100 / 1.2, 6)
        assert euros_ttc_ht(ht) == _ancien_texte(ht)

    def bloc(prix_site):
        from src.utils.agora.fiche import FicheSite
        fiche = FicheSite(code='A', nom='A', libelle='A', reference='A', prix_ttc=45.0, categorie='',
                          fabricant='', description='')
        return {b.cle: b for b in comparer({'price': prix_site}, fiche, '')}['prix']
    # Le site donne ses prix en texte, « 0.000000 » pour une fiche sans prix
    assert bloc('37.500000').avant == bloc('37.500000').apres == '45,00 € TTC (37,50 € HT)'
    assert bloc('0.000000').avant == '0,00 € TTC (0,00 € HT)'
    assert bloc(None).avant == bloc('').avant == ''


def test_prix_ht_de_la_fiche_et_prix_ttc_du_site():
    from src.utils.agora.fiche import FicheSite
    from src.utils.prestashop.site import ProduitSite
    for centimes in range(1, 60_000, 7):
        ttc = centimes / 100
        fiche = FicheSite(code='A', nom='A', libelle='A', reference='A', prix_ttc=ttc, categorie='',
                          fabricant='', description='')
        assert fiche.prix_ht == round(ttc / 1.2, 6)
        produit = ProduitSite(1, 'A', True, 'A', prix_ht=fiche.prix_ht)
        assert produit.prix_ttc == round(fiche.prix_ht * 1.2, 2) == ttc


# ─── 3. Clé de marque ────────────────────────────────────────────────────────

CLES = {
    "Hotpoint-Ariston": 'hotpointariston', "HOTPOINT ARISTON": 'hotpointariston',
    "Scholtès": 'scholtes', "Jünker & Ruh": 'junkerruh', "De'Longhi": 'delonghi',
    "A.E.G.": 'aeg', "Black+Decker": 'blackdecker', "a_b": 'ab', "Far 123": 'far123',
    "Straße": 'straße', "Ⅳ": 'iv', "\u00a0Beko\t": 'beko', "A/B": 'a/b', '': '', None: '',
}


@pytest.mark.parametrize('module', ['src.services.casse_normalisation_service',
                                    'src.utils.marque_collee'])
def test_cle_marque(module):
    import importlib
    cle_marque = importlib.import_module(module).cle_marque
    assert {v: cle_marque(v) for v in CLES} == CLES


def test_cles_homonymes_volontairement_differentes():
    """Mêmes noms, autres règles : Agora ne garde que les lettres, le lecteur de fiches
    garde espaces et tirets. Les fusionner changerait des rapprochements."""
    from src.utils.agora.conversion import cle_marque as agora
    from src.utils.lecteur_fiche.lecteur import cle_marque as lecteur
    assert agora("Far 123 A/B") == 'farab'
    assert lecteur(" Hotpoint-Ariston ") == 'hotpoint-ariston'
    assert lecteur("De Dietrich") == 'de dietrich' and lecteur("Straße") == 'strasse'


# ─── 4. Connexions : fichiers .env et transport ──────────────────────────────

VARIABLES = ('EP_URL', 'EP_TOKEN', 'EP_QUOTA', 'PS_URL', 'PS_KEY', 'PS_ADMIN', 'AGORA_KEY')


@pytest.fixture
def env_vide(monkeypatch):
    for v in VARIABLES:
        monkeypatch.delenv(v, raising=False)
    return monkeypatch


def test_env_prestashop(tmp_path, env_vide):
    lire = lambda: client_ps.lire_config(str(tmp_path))
    with pytest.raises(client_ps.ConfigAbsente):
        lire()                                                        # pas de fichier
    f = tmp_path / 'prestashop.env'
    f.write_text("# PS_KEY=ancienne\n  # PS_KEY=retrait\n\nsans signe égal\n  PS_URL= 'https://x.test/' \n"
                 'PS_KEY="A=B"\nPS_ADMIN=/adm1/\n', encoding='utf-8')
    assert lire() == ('https://x.test', 'A=B')
    assert client_ps.lire_dossier_admin(str(tmp_path)) == 'adm1'
    env_vide.setenv('PS_KEY', 'ENV')                                  # l'environnement l'emporte
    assert lire() == ('https://x.test', 'ENV')
    env_vide.delenv('PS_KEY')
    # Espaces autour de « = » acceptés, comme pour EveryParts
    f.write_text("PS_URL = https://x.test\nPS_KEY =abc\nPS_ADMIN\t= adm2\n", encoding='utf-8')
    assert lire() == ('https://x.test', 'abc')
    assert client_ps.lire_dossier_admin(str(tmp_path)) == 'adm2'
    f.write_text("PS_KEY =abc\n", encoding='utf-8')
    with pytest.raises(client_ps.ConfigAbsente) as e:
        lire()
    assert 'abc' not in str(e.value)
    f.write_text("PS_URL=https://x.test\nPS_KEY=un\nPS_KEY=deux\n", encoding='utf-8')
    assert lire()[1] == 'deux'                                        # la dernière ligne gagne


def test_env_everyparts(tmp_path, env_vide):
    lire = lambda: client_ep.lire_config(str(tmp_path))
    f = tmp_path / 'everyparts.env'
    f.write_text("  # EP_TOKEN=ancien\nEP_TOKEN = 'a=b' \nEP_URL=https://y.test/\nEP_QUOTA=abc\n",
                 encoding='utf-8')
    assert lire() == ('https://y.test', 'a=b', 500)                   # espaces tolérés, quota illisible
    assert client_ep.quota_configure(str(tmp_path)) == 500
    f.write_text("EP_TOKEN=x\nEP_QUOTA=1000\n", encoding='utf-8')
    env_vide.setenv('EP_QUOTA', '700')
    assert lire()[2] == 700
    assert client_ep.quota_configure(str(tmp_path)) == 700            # même règle
    env_vide.setenv('EP_QUOTA', '"900"')
    assert lire()[2] == client_ep.quota_configure(str(tmp_path)) == 900
    env_vide.delenv('EP_QUOTA')
    assert lire()[2] == client_ep.quota_configure(str(tmp_path)) == 1000
    f.write_text("EP_QUOTA=1200\n", encoding='utf-8')                 # sans jeton
    assert client_ep.quota_configure(str(tmp_path)) == 1200


def test_env_agora(tmp_path, env_vide):
    from src.utils.agora.client import lire_cle
    f = tmp_path / 'agora.env'
    assert lire_cle(str(tmp_path)) is None
    f.write_text("# AGORA_KEY=non\n  AGORA_KEY= \"un=1\" \nAGORA_KEY=deux\n", encoding='utf-8')
    assert lire_cle(str(tmp_path)) == 'un=1'                          # la première ligne gagne
    f.write_text("AGORA_KEY=\nAGORA_KEY=deux\n", encoding='utf-8')
    assert lire_cle(str(tmp_path)) is None
    f.write_text("AGORA_KEY = x\n", encoding='utf-8')                  # espaces acceptés
    assert lire_cle(str(tmp_path)) == 'x'


class _Reponse(io.BytesIO):
    status = 201


@pytest.mark.parametrize('module, delai', [(client_ep, 300), (client_ps, 90)])
def test_transport(module, delai, monkeypatch):
    appels = []

    def urlopen(requete, timeout, context):
        appels.append((requete, timeout, context))
        return _Reponse(b'ok')
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr('src.utils.certificats.contexte_ssl', lambda: 'CTX')
    entetes = {'User-agent': 'moi', 'Authorization': 'x'}
    assert module._transport_urllib('PUT', 'https://z.test/api', entetes, b'corps') == (201, b'ok')
    requete, timeout, contexte = appels[0]
    assert (requete.get_method(), requete.full_url, requete.data) == ('PUT', 'https://z.test/api', b'corps')
    assert requete.headers == entetes and timeout == delai and contexte == 'CTX'

    # Certificats introuvables : l'appel part avec les réglages de Python
    def sans_certificats():
        raise OSError("certificats")
    monkeypatch.setattr('src.utils.certificats.contexte_ssl', sans_certificats)
    module._transport_urllib('GET', 'https://z.test', {}, None)
    assert appels[1][2] is None

    # Refus HTTP : code et corps rendus ; panne : l'exception remonte à l'appelant
    def refus(*a, **k):
        raise urllib.error.HTTPError('https://z.test', 404, 'x', {}, io.BytesIO(b'absent'))
    monkeypatch.setattr(urllib.request, 'urlopen', refus)
    assert module._transport_urllib('GET', 'https://z.test', {}, None) == (404, b'absent')

    def panne(*a, **k):
        raise urllib.error.URLError('coupure')
    monkeypatch.setattr(urllib.request, 'urlopen', panne)
    with pytest.raises(urllib.error.URLError):
        module._transport_urllib('GET', 'https://z.test', {}, None)


# ─── 5. Compteurs d'import ───────────────────────────────────────────────────

COMPTEURS = ['total_imported', 'matches_found', 'new_entries', 'associations_created',
             'associations_existing', 'manual_completion', 'duplicates_in_file', 'total_lines_extracted']


@pytest.fixture
def manager(qapp, test_db_manager):
    from src.core.import_manager import ImportManager
    return ImportManager(db_manager=test_db_manager, parent_widget=None)


def _config_import(**champs):
    from src.core.import_manager import FileType, ImportConfiguration, ImportFile, ImportType
    fichiers = [ImportFile(path=f'/tmp/f{i}.csv', type=FileType.CSV, suggested_reference=f'R{i}')
                for i in range(2)]
    return ImportConfiguration(files=fichiers, import_type=ImportType.MULTI_FILE,
                               individual_references={f.path: f.suggested_reference for f in fichiers},
                               individual_labels={}, **champs)


def test_compteurs_vierges(manager):
    config = _config_import()
    vides = [manager._resultats_fichier_vides(),
             manager._process_data_import([], [], config, config.files[0], set()),
             manager._process_data_import_batch([], [], config, config.files[0], set())]
    for resultat in vides:
        assert list(resultat) == COMPTEURS and set(resultat.values()) == {0}
    vides[1]['total_imported'] = 5                                    # jamais un dictionnaire partagé
    assert manager._process_data_import([], [], config, config.files[0], set())['total_imported'] == 0


# ─── Une seule écriture de chaque règle ──────────────────────────────────────

def test_une_seule_fonction():
    from src.services import casse_normalisation_service as casse
    from src.ui import everyparts_dialog, prestashop_envoi
    from src.utils import marque_collee
    from src.utils.everyparts import envoi
    from src.utils.prestashop import site
    assert casse.cle_marque is marque_collee.cle_marque
    assert everyparts_dialog.fiche_prete is envoi.fiche_prete
    assert prestashop_envoi.euros_ttc_ht is site.euros_ttc_ht


def test_tva_ecrite_une_seule_fois():
    """Aucun prix multiplié ou divisé par un 1.2 en dur."""
    import ast
    from pathlib import Path
    trouves = [f"{f}:{n.lineno}" for f in Path(__file__).parents[2].joinpath('src').rglob('*.py')
               for n in ast.walk(ast.parse(f.read_text(encoding='utf-8')))
               if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Div))
               and any(isinstance(c, ast.Constant) and c.value == 1.2 for c in (n.left, n.right))]
    assert trouves == []


def test_obsoletes_comptes_sous_le_meme_nom(manager):
    """Avec ou sans panneau de relations. Le panneau compte aussi l'ancienne d'une lignée."""
    from src.services.import_relations import CardData
    for ref in ('R0', 'R1', 'R2'):
        manager.db_manager.create_piece_standalone(ref, '')
    sans_panneau, panneau = {}, {}
    manager._apply_succession_from_config(_config_import(obsolete_refs=['R0']), sans_panneau)
    cartes = [CardData(ref='R0', is_obsolete=True), CardData(ref='R1', replaced_by='R2')]
    manager._apply_relations_from_config(
        _config_import(relations_groups=[], relations_cards=cartes), panneau)
    assert sans_panneau == {'obsolete_marked': 1}
    assert panneau == {'succession_created': 1, 'equivalences_created': 0, 'obsolete_marked': 2}


# ─── SQL : dans src/data seulement ───────────────────────────────────────────

def test_pas_de_requete_dans_les_services_ni_les_fenetres():
    """Les requêtes sur la base de l'application vivent dans src/data. agora.db et
    everyparts.db ont leurs propres modules, sous src/utils."""
    import ast
    import re
    requete = re.compile(r'\s*(SELECT\s.+\sFROM\s|INSERT\s+(OR \w+ )?INTO\s|DELETE\s+FROM\s'
                         r'|UPDATE\s+\w+\s+SET\s)', re.S)
    src = Path(__file__).resolve().parents[2] / 'src'
    trouvees = [f"{f.relative_to(src)}:{n.lineno}"
                for dossier in ('services', 'ui') for f in sorted((src / dossier).rglob('*.py'))
                for n in ast.walk(ast.parse(f.read_text(encoding='utf-8')))
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and requete.match(n.value)]
    assert trouvees == []


def test_requetes_deplacees_sur_une_petite_base(test_db_manager):
    db = test_db_manager
    c = db.get_connection()
    c.executemany("INSERT INTO appareils (id, type, manufacturer, ref_modele, commercial_ref, "
                  "other_ref, notes, category) VALUES (?, ?, ?, ?, ?, ?, '', '')",
                  [(1, 'Four', 'Bosch', 'B2', 'C1', ''), (2, 'Four', 'bosch', 'A1', '', 'Autre'),
                   (3, None, 'Aeg', 'Z9', '', '')])
    c.executemany("INSERT INTO pieces (id, ref_piece, description) VALUES (?, ?, ?)",
                  [(1, 'AB-12 3.4', 'Joint'), (2, '00778368', 'Pompe'), (3, 'VIDE', '')])
    c.executemany("INSERT INTO piece_associations (piece_id, appareil_id) VALUES (?, ?)",
                  [(1, 1), (1, 2), (2, 3), (2, 1)])
    c.execute("INSERT INTO produits_site (ref_interne, id_product, ref_piece, lu_le) "
              "VALUES ('GAU1', 7, 'AB-12 3.4', '2026-01-01')")
    c.commit()
    assert db.compter_appareils() == 3
    assert dict(db.compter_appareils_par_type()) == {'Four': 2, None: 1}
    assert [tuple(r) for r in db.lire_references_appareils()][2] == (3, None, 'Aeg', 'Z9', '')
    assert sorted(map(tuple, db.lire_colonnes_appareils([1, 3, 99], ('type', 'ref_modele')))) == \
        [(1, 'Four', 'B2'), (3, None, 'Z9')]
    assert [r[0] for r in db.appareils_des_pieces(['AB-12 3.4', '00778368'])] == [3, 2, 1, 1]
    assert [db.appareil_existe(x) for x in ('b2', 'c1', 'AUTRE', 'B')] == [True, True, True, False]
    assert [tuple(r) for r in db.pieces_par_ref_compacte(['AB1234'])] == [('AB-12 3.4', 2)]
    assert [tuple(r) for r in db.produits_site_par_ref_compacte(['AB1234'])] == [('GAU1', 7, 'AB-12 3.4')]
    assert (db.libelle_produit_site(7), db.libelle_produit_site(8)) == ('Joint', '')
    assert [tuple(r) for r in db.libelles_pieces(['00778368', 'VIDE', 'X'])] == [('00778368', 'Pompe')]


# ─── Services : tableau créé après l'import ──────────────────────────────────

def test_service_d_import_sans_avertissement_au_demarrage(qapp, monkeypatch):
    """Le tableau n'existe pas encore quand le service s'initialise ; il est lu au besoin."""
    from src.services import base_service
    from src.services.import_export_service import ImportExportService
    alertes = []
    monkeypatch.setattr(base_service.app_logger, 'warning', alertes.append)
    fenetre = type('Fenetre', (), dict.fromkeys(
        ('export_manager', 'db_manager', 'import_manager', 'file_processing_service'), object()))()
    service = ImportExportService(fenetre)
    service.initialize_services()
    assert alertes == [] and service.table_controller is None
    fenetre.table_controller = 'tableau'
    assert service.table_controller == 'tableau'
