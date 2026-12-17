"""Branchement EveryParts : référentiel des modèles, rapprochement, file d'attente,
envoi groupé et enveloppe de l'API (src/utils/everyparts/). Sans réseau ni Qt."""

import json
from datetime import datetime, timedelta

import pytest

from src.utils.everyparts.base import (ATTENTE, ENVOYEE, ERREUR, MODELE_INCONNU, BaseEveryParts,
                                       ErreurExport, cle_texte)
from src.utils.everyparts.client import (ClientEveryParts, ConfigAbsente, ErreurEveryParts,
                                         QuotaEveryParts, lire_config)
from src.utils.everyparts.envoi import a_envoyer, envoyer_file, mettre_en_file
from src.utils.everyparts.rapprochement import (A_VALIDER, ABSENT, LIE, SANS_REFERENCE,
                                                nom_commercial, rapprocher)

EXPORT = """id_modele;id_type;type;id_constructeur;constructeur;reference;nom;actif
101;4;Lave-linge;3;Whirlpool;AWO/D 7012;AWO/D 7012 - AWOD7012;1
102;4;Lave-linge;3;Whirlpool;857049110010;857049110010 - FL 5064;1
103;4;Lave-linge;45;Hotpoint-Ariston;ARXL 105;ARXL 105 - ARXL105FR;1
104;7;Lave-vaisselle;12;Bosch;SMS50E92EU/19;SMS50E92EU/19 - SMS50E92EU;0
105;7;Lave-vaisselle;12;Bosch;SMS50E92EU/19;SMS50E92EU/19 - SMS50E92EU;1
106;5;Réfrigérateur;12;Bosch;KGN39VI35/01;KGN39VI35/01 - KGN39VI35;1
"""


@pytest.fixture
def base(tmp_path):
    b = BaseEveryParts(str(tmp_path / 'everyparts.db'))
    chemin = tmp_path / 'modeles.csv'
    chemin.write_text(EXPORT, encoding='utf-8')
    assert b.charger_export(str(chemin)) == 6
    return b


def ligne(type_, marque, ref, nom='', ref_piece='481010000001'):
    return (type_, marque, ref, nom, '', ref_piece)


# --- Référentiel ------------------------------------------------------------------------------
def test_cles_et_nom_commercial():
    assert cle_texte(' Réfrigérateur ') == 'REFRIGERATEUR'
    assert cle_texte('AWO/D 7012') == 'AWOD7012'
    assert nom_commercial('AWO/D 7012 - AWOD7012', 'AWO/D 7012') == 'AWOD7012'
    assert nom_commercial('X - Y - Z', 'AUTRE') == 'Y - Z'
    assert nom_commercial('Seul', 'R') == 'Seul'


def test_export_colonnes_manquantes(tmp_path):
    b = BaseEveryParts(str(tmp_path / 'ep.db'))
    chemin = tmp_path / 'm.csv'
    chemin.write_text("id_ukooparts_engine;reference\n1;A\n", encoding='utf-8')
    with pytest.raises(ErreurExport, match='colonnes absentes'):
        b.charger_export(str(chemin))


def test_export_remplace_et_noms_compatsradar(tmp_path, base):
    # En-têtes de l'index CompatsRadar (sans le nom du type) : refusé, le type manque
    chemin = tmp_path / 'm2.csv'
    chemin.write_text("id_ukooparts_engine,id_ukooparts_engine_type,manufacturer,reference,model,active\n"
                      "9,4,Whirlpool,A,A - B,1\n", encoding='utf-8')
    with pytest.raises(ErreurExport):
        base.charger_export(str(chemin))
    chemin.write_text("id_modele,type,constructeur,reference,nom\n9,Four,Neff,B1,B1 - X\n",
                      encoding='cp1252')
    assert base.charger_export(str(chemin)) == 1
    assert base.nb_modeles() == 1
    assert base.meta('export_le')


# --- Rapprochement ----------------------------------------------------------------------------
def test_rapprochement(base):
    lignes = [
        ligne('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012'),         # exact
        ligne('Lave-linge', 'WHIRLPOOL', 'awod7012', 'AWO-D 7012'),          # ponctuation
        ligne('Lave-linge', 'Hotpoint', 'ARXL 105', 'ARXL105FR'),            # alias de marque
        ligne('Lave-linge', 'Whirlpool', '857049110010', 'AUTRE NOM'),       # à valider
        ligne('Lave-linge', 'Whirlpool', 'INCONNU1'),                        # absent
        ligne('Lave-vaisselle', 'Bosch', 'SMS50E92EU/19', 'SMS50E92EU'),     # actif d'abord
        ligne('Lave-linge', 'Bosch', 'KGN39VI35/01', 'KGN39VI35'),           # autre type : absent
        ligne('Lave-linge', 'Whirlpool', ''),                                # sans référence
        ligne('Réfrigérateur', 'Bosch', 'KGN39VI35/01'),                     # sans nom commercial
    ]
    r = rapprocher(base, lignes)
    assert [m for _, m in r.liees] == [101, 101, 103, 105, 106]
    assert r.ids_modeles == [101, 103, 105, 106]
    assert r.statuts == {LIE: 5, A_VALIDER: 1, ABSENT: 2, SANS_REFERENCE: 1}
    assert len(r.restantes) == 4
    assert r.resume() == ('4 compatibilités rapprochées, 4 lignes pour le CSV '
                          "(1 à valider, 2 absentes d'EveryParts, 1 sans référence)")
    # Carte d'historique : une ligne pour l'API, une pour le CSV
    assert r.lignes_historique(2) == [
        "4 compatibilités rapprochées · 2 nouvelles en file d'attente",
        "4 lignes pour le CSV : 1 à valider, 2 absentes d'EveryParts, 1 sans référence"]


def test_mise_en_file_sans_doublon(base):
    lignes = [ligne('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012'),
              ligne('Réfrigérateur', 'Bosch', 'KGN39VI35/01')]
    r, ajoutees = mettre_en_file(base, lignes, 20900, 'EL123')
    assert ajoutees == 2 and len(r.restantes) == 0
    _, ajoutees = mettre_en_file(base, lignes, 20900, 'EL123')
    assert ajoutees == 0
    [p] = base.produits_en_file()
    assert p['id_product'] == 20900 and p['attente'] == 2 and p['code'] == 'EL123'


def test_report_apres_minuit(base):
    hier = datetime.now() - timedelta(days=1)
    base.ajouter(1, 'A', [101], maintenant=hier)
    base.ajouter(2, 'B', [102], maintenant=datetime.now())
    prets, reportes, nb = a_envoyer(base)
    assert prets == [1] and reportes == [2] and nb == 1
    prets, reportes, nb = a_envoyer(base, forcer=[2])
    assert sorted(prets) == [1, 2] and reportes == [] and nb == 2


# --- Client et enveloppe -----------------------------------------------------------------------
class FauxTransport:
    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def __call__(self, methode, url, entetes, corps):
        self.appels.append((methode, url, json.loads(corps.decode('utf-8')), entetes))
        code, doc = self.reponses.pop(0)
        return code, json.dumps(doc).encode('utf-8') if not isinstance(doc, bytes) else doc


def client_de(transport, base=None):
    compter = (lambda m, c: base.noter_appel(m, c)) if base is not None else None
    return ClientEveryParts('https://ep.test/', 'SECRET', transport=transport, compter=compter,
                            pause=lambda s: None)


def test_enveloppe_meta_code_fait_foi():
    t = FauxTransport([(200, {'meta': {'code': 403, 'errorDetails': "You don't have access"}})])
    with pytest.raises(ErreurEveryParts) as e:
        client_de(t).forcer_synchro(12)
    assert e.value.code == 403 and 'access' in str(e.value) and 'SECRET' not in str(e.value)
    methode, url, corps, entetes = t.appels[0]
    assert (methode, url, corps) == ('GET', 'https://ep.test/api/products/forceSyncProduct/12', {})
    assert entetes['Authorization'] == 'Bearer SECRET'


def test_limite_de_debit_puis_quota_mensuel():
    t = FauxTransport([(429, {'message': 'Too Many Attempts.'}),
                       (200, {'meta': {'code': 200}, 'response': {'success': True}})])
    client_de(t).forcer_synchro(1)
    assert len(t.appels) == 2
    t = FauxTransport([(200, {'meta': {'code': 429, 'errorDetails': 'quota de requêtes API mensuel de 500'}})])
    with pytest.raises(QuotaEveryParts):
        client_de(t).forcer_synchro(1)


def test_produits_absents():
    t = FauxTransport([(200, {'meta': {'code': 404, 'errorType': 'Product id(s) not found',
                                       'errorDetails': [7, 3]}})])
    assert client_de(t).produits_absents([3, 5, 7]) == [3, 7]
    t = FauxTransport([(200, {'meta': {'code': 200}, 'response': {'success': True}})])
    assert client_de(t).produits_absents([3]) == []


def test_lire_config(tmp_path, monkeypatch):
    for cle in ('EP_URL', 'EP_TOKEN', 'EP_QUOTA'):
        monkeypatch.delenv(cle, raising=False)
    with pytest.raises(ConfigAbsente):
        lire_config(str(tmp_path))
    (tmp_path / 'everyparts.env').write_text("# jeton\nEP_TOKEN='abc'\nEP_QUOTA=1000\n", encoding='utf-8')
    assert lire_config(str(tmp_path)) == ('https://1001pieces.every.parts', 'abc', 1000)


# --- Envoi groupé ------------------------------------------------------------------------------
def _remplir(base, nb_produits, par_produit, jours=1):
    quand = datetime.now() - timedelta(days=jours)
    for p in range(nb_produits):
        base.ajouter(20000 + p, f'C{p}', range(1, par_produit + 1), maintenant=quand)


PRESENTS = (200, {'meta': {'code': 200}, 'response': {'success': True}})


def test_envoi_par_lots_de_1000(base):
    _remplir(base, 5, 500)                      # 2 500 compatibilités → 3 lots
    ok = (200, {'meta': {'code': 202}})
    t = FauxTransport([PRESENTS, ok, ok, ok])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.envoyees == 2500 and res.appels == 4 and not res.erreurs
    assert t.appels[0][2] == {'product_ids': [20000, 20001, 20002, 20003, 20004]}
    assert [len(a[2]['compats']) for a in t.appels[1:]] == [1000, 1000, 500]
    assert t.appels[1][2]['compats'][0] == {'modele_id': 1, 'product_id': 20000}
    assert sum(p['envoyees'] for p in base.produits_en_file()) == 2500
    assert envoyer_file(base, client_de(FauxTransport([]), base), quota=500).envoyees == 0


def test_modele_inconnu_ecarte_et_lot_relance(base):
    _remplir(base, 1, 3)
    t = FauxTransport([PRESENTS, (200, {'meta': {'code': 400, 'errorDetails':
                                       'Process aborted: No modele found matching modele_id: 2'}}),
                       (200, {'meta': {'code': 207, 'errorDetails':
                                       '1 compat(s) not created due to configuration settings.'}})])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.envoyees == 2 and res.modeles_inconnus == 1 and res.partiels
    assert [c['modele_id'] for c in t.appels[2][2]['compats']] == [1, 3]
    [p] = base.produits_en_file()
    assert p['envoyees'] == 2 and p['refusees'] == 1


def test_quota_insuffisant_rien_ne_part(base):
    _remplir(base, 1, 10)
    for _ in range(500):
        base.noter_appel('GET', 'x')
    res = envoyer_file(base, client_de(FauxTransport([]), base), quota=500)
    assert res.envoyees == 0 and 'quota mensuel insuffisant' in res.arret


def test_synchro_forcee_puis_envoi_et_erreur(base):
    base.ajouter(30000, 'NEUF', [101, 102])                 # ajouté aujourd'hui
    t = FauxTransport([(200, {'meta': {'code': 200}, 'response': {'success': True}}), PRESENTS,
                       (200, {'meta': {'code': 202}})])
    res = envoyer_file(base, client_de(t, base), quota=500, forcer=[30000])
    assert res.synchronises == [30000] and res.envoyees == 2 and res.appels == 3
    base.ajouter(30001, 'X', [103], maintenant=datetime.now() - timedelta(days=1))
    t = FauxTransport([PRESENTS, (200, {'meta': {'code': 404, 'errorDetails': 'no products found'}})])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.erreurs and res.envoyees == 0
    assert base.remettre_en_file(30001) == 1
    assert base.retirer(30001) == 1


# --- Référentiel lu dans l'API ------------------------------------------------------------------
from src.utils.everyparts.referentiel import (MARGE, QuotaInsuffisant, charger_complet,
                                              lignes_modeles, mettre_a_jour)


def _modele(ps_id, ref, com, type_id=4, cons=3, actif=1, supprime=None):
    return {'ps_id': ps_id, 'type_id': type_id, 'manufacturer_id': cons, 'reference': ref,
            'commercial_reference': com, 'name': f"{ref} {com}", 'active': actif, 'deleted_at': supprime}


class FauxClientModeles:
    """Liste des modèles de l'API, dans l'ordre de création (n° non triés)."""

    def __init__(self, modeles, base=None, panne_a=None):
        self.liste, self.base, self.panne_a = modeles, base, panne_a
        self.pages, self.noms = [], 0

    def _compter(self, route):
        if self.base is not None:
            self.base.noter_appel('GET', route)

    def modeles(self, offset, limit):
        self._compter('modeles')
        if self.panne_a is not None and offset >= self.panne_a:
            raise ErreurEveryParts("EveryParts 500 : coupure", 500)
        self.pages.append((offset, limit))
        return self.liste[offset:offset + limit], len(self.liste)

    def types(self):
        self._compter('types'); self.noms += 1
        return {4: 'Lave-linge', 5: 'Réfrigérateur'}

    def constructeurs(self):
        self._compter('manufacturers'); self.noms += 1
        return {3: 'Whirlpool', 76: 'Beko'}


def test_lignes_modeles_nom_commercial_et_supprimes():
    lignes = lignes_modeles([_modele(1, 'A1', 'X'), _modele(2, 'B', '', supprime='2026-01-01')],
                            {4: 'Lave-linge'}, {3: 'Whirlpool'})
    assert lignes == [(1, 4, 'Lave-linge', 3, 'Whirlpool', 'A1', 'A1 X', 1, 'X')]


def test_chargement_complet_par_pages_puis_bascule(tmp_path, monkeypatch):
    import src.utils.everyparts.referentiel as ref
    monkeypatch.setattr(ref, 'TAILLE_PAGE', 3)
    b = BaseEveryParts(str(tmp_path / 'ep.db'))
    modeles = [_modele(i, f'R{i}', f'C{i}') for i in (10, 11, 12, 30, 20, 21, 40)]
    client = FauxClientModeles(modeles, b)
    res = charger_complet(b, client, quota=500)
    assert res.termine and b.nb_modeles() == 7 and client.pages == [(0, 3), (3, 3), (6, 3)]
    assert client.noms == 2 and b.meta('source') == 'API' and b.meta('api_position') == '7'
    # Le nom commercial de l'API sert au rapprochement, même quand le nom n'a pas de « - »
    r = rapprocher(b, [ligne('Lave-linge', 'Whirlpool', 'R30', 'C30')])
    assert r.ids_modeles == [30]


def test_chargement_complet_repris_apres_coupure(tmp_path, monkeypatch):
    import src.utils.everyparts.referentiel as ref
    monkeypatch.setattr(ref, 'TAILLE_PAGE', 2)
    b = BaseEveryParts(str(tmp_path / 'ep.db'))
    modeles = [_modele(i, f'R{i}', f'C{i}') for i in range(1, 6)]
    res = charger_complet(b, FauxClientModeles(modeles, b, panne_a=4), quota=500)
    assert not res.termine and 'coupure' in res.interrompu and b.nb_modeles() == 0
    assert b.meta('charge_position') == '4'
    client = FauxClientModeles(modeles, b)
    res = charger_complet(b, client, quota=500)
    assert res.termine and client.pages == [(4, 2)] and b.nb_modeles() == 5
    assert b.meta('charge_position') is None


def test_chargement_complet_refuse_sans_quota(tmp_path):
    b = BaseEveryParts(str(tmp_path / 'ep.db'))
    b.ecrire_meta('api_total', '754550')          # total connu : 76 pages nécessaires
    for _ in range(450):
        b.noter_appel('GET', 'x')
    res = charger_complet(b, FauxClientModeles([_modele(1, 'A', 'B')], b), quota=500)
    assert not res.termine and 'quota mensuel insuffisant' in res.interrompu


def test_mise_a_jour_lit_la_fin_avec_marge(base):
    # Référentiel d'un export SQL (6 modèles) : la liste de l'API en compte 6 + 1 000 + 2 nouveaux
    anciens = [_modele(1000 + i, f'O{i}', f'O{i}') for i in range(MARGE)]
    liste = anciens + [_modele(i, f'R{i}', f'C{i}') for i in (101, 102, 103, 104, 105, 106)] \
        + [_modele(900001, 'NEUF1', 'N1', type_id=5, cons=76), _modele(900002, 'NEUF2', 'N2')]
    client = FauxClientModeles(liste, base)
    res = mettre_a_jour(base, client, quota=500)
    assert client.pages == [(0, 2000)]           # position inconnue : nombre chargé (6) − marge
    assert base.modeles_par_cle('BEKO|REFRIGERATEUR|NEUF1')[0]['commercial'] == 'N1'
    assert base.meta('api_position') == str(len(liste)) and res.appels == 1 + client.noms
    client2 = FauxClientModeles(liste + [_modele(900003, 'NEUF3', 'N3')], base)
    mettre_a_jour(base, client2, quota=500)
    assert client2.pages == [(len(liste) - MARGE, 2000)] and client2.noms == 0


def test_export_sql_garde_les_noms_pour_la_mise_a_jour(base):
    assert base.noms('ep_types')[5] == 'Réfrigérateur' and base.noms('ep_constructeurs')[12] == 'Bosch'
    assert base.meta('source') == 'SQL'


# --- Rattrapage des fiches reprises ---------------------------------------------------------------
from src.utils.everyparts.base import REPRISE


def test_produit_absent_garde_en_file(base):
    hier = datetime.now() - timedelta(days=1)
    base.ajouter(1, 'A', [101], maintenant=hier)
    base.ajouter(2, 'B', [102], maintenant=hier)
    t = FauxTransport([(200, {'meta': {'code': 404, 'errorType': 'Product id(s) not found',
                                       'errorDetails': [2]}}), (200, {'meta': {'code': 202}})])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.absents == [2] and res.envoyees == 1
    assert t.appels[1][2]['compats'] == [{'modele_id': 101, 'product_id': 1}]
    assert base.en_attente([2]) == [(2, 102)]


def test_reprise_envoyable_tout_de_suite_apres_les_fiches(base):
    base.ajouter(9, 'REPRISE', [5, 6], origine=REPRISE)                 # ajoutée aujourd'hui
    base.ajouter(8, 'FICHE', [7], maintenant=datetime.now() - timedelta(days=1))
    prets, reportes, nb = a_envoyer(base)
    assert sorted(prets) == [8, 9] and nb == 3
    assert base.en_attente([8, 9]) == [(8, 7), (9, 5), (9, 6)]          # la fiche d'abord


def test_rattrapage_garde_la_reserve_du_quota(base, monkeypatch):
    import src.utils.everyparts.envoi as envoi
    import src.utils.everyparts.client as client_mod
    monkeypatch.setattr(envoi, 'TAILLE_LOT', 2)
    monkeypatch.setattr(client_mod, 'TAILLE_LOT', 2)
    base.ajouter(1, 'FICHE', [1, 2, 3], maintenant=datetime.now() - timedelta(days=1))
    base.ajouter(2, 'REPRISE', [4, 5, 6, 7], origine=REPRISE)
    for _ in range(500 - envoi.RESERVE - 3):                            # restent RESERVE + 3 appels
        base.noter_appel('GET', 'x')
    ok = (200, {'meta': {'code': 202}})
    t = FauxTransport([PRESENTS, ok, ok, ok, ok])
    res = envoyer_file(base, client_de(t, base), quota=500)
    # 1 vérification + 2 lots avec la fiche (le 2e la termine) ; le rattrapage pur s'arrête
    # quand il ne reste plus que la réserve
    assert res.envoyees == 4 and res.reportees_quota == 3 and res.appels == 3
    assert [p['attente'] for p in sorted(base.produits_en_file(), key=lambda p: p['id_product'])] == [0, 3]


def test_reponse_coupee_524_comptee_envoyee(base):
    # Cas du 14/12/2026 : 1 000 compatibilités, Cloudflare coupe après 100 s (524) alors
    # qu'EveryParts les enregistre toutes ; le second lot (51) répond normalement.
    _remplir(base, 1, 1051)
    t = FauxTransport([PRESENTS, (524, b'<html>A timeout occurred</html>'), (200, {'meta': {'code': 202}})])
    tailles = []
    res = envoyer_file(base, client_de(t, base), quota=500, debut_lot=tailles.append)
    assert tailles == [1000, 51]
    assert res.envoyees == 1051 and res.coupees == 1000 and not res.erreurs
    assert "réponse coupée après 100 s pour 1000 compatibilités, à confirmer" in res.resume()
    [p] = base.produits_en_file()
    assert p['envoyees'] == 1051 and p['refusees'] == 0 and p['attente'] == 0
    with base.connexion() as c:
        notes = {r[0] for r in c.execute("SELECT message FROM ep_file WHERE id_modele <= 1000")}
    assert len(notes) == 1 and '524' in notes.pop()


def test_vraie_erreur_reste_en_erreur(base, caplog):
    _remplir(base, 1, 3)
    t = FauxTransport([PRESENTS, (200, {'meta': {'code': 500, 'errorDetails': 'boum'}})])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.envoyees == 0 and res.coupees == 0 and len(res.erreurs) == 1
    [p] = base.produits_en_file()
    assert p['refusees'] == 3 and 'boum' in p['erreur']


def test_attente_estimee():
    from src.utils.everyparts.envoi import ATTENTE_MAX, attente_estimee
    assert attente_estimee(100) == pytest.approx(55)
    assert attente_estimee(1000) == ATTENTE_MAX


def test_lignes_historique_une_seule_raison():
    """Une seule raison : nommée sans répéter le nombre (cas 93X5373)."""
    from src.utils.everyparts.rapprochement import Rapprochement
    r = Rapprochement(restantes=[()] * 55, statuts={ABSENT: 55})
    assert r.lignes_historique(0) == [
        "0 compatibilité rapprochée · 0 nouvelle en file d'attente",
        "55 lignes pour le CSV : absentes d'EveryParts"]
    r = Rapprochement(restantes=[()] * 40, statuts={A_VALIDER: 40})
    assert r.lignes_historique(0)[1] == "40 lignes pour le CSV : à valider"       # cas ROS41026940
    r = Rapprochement(restantes=[()], statuts={ABSENT: 1})
    assert r.lignes_historique(0)[1] == "1 ligne pour le CSV : absente d'EveryParts"


# --- Contenu de la file, pour la fenêtre (libellé, lignes gardées, refus en CSV, confirmation) ----
def test_mise_en_file_garde_libelle_et_lignes(base):
    lignes = [ligne('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012', 'C1'),
              ligne('Lave-linge', 'Whirlpool', '857049110010', 'FL 5064', 'C1'),
              ligne('Lave-linge', 'Whirlpool', 'INCONNU', 'X', 'C1')]
    _, ajoutees = mettre_en_file(base, lignes, 20500, 'SCS1', libelle='Relais')
    assert ajoutees == 2
    [p] = base.produits_en_file()
    assert p['libelle'] == 'Relais' and p['attente'] == 2
    with base.connexion() as c:
        gardees = dict(c.execute("SELECT id_modele, ligne FROM ep_file"))
    assert json.loads(gardees[101])[:3] == ['Lave-linge', 'Whirlpool', 'AWO/D 7012']
    # Fiche mise à jour plus tard : son dernier libellé fait foi, rien n'est dupliqué
    mettre_en_file(base, lignes[:1], 20500, 'SCS1', libelle='Relais neuf')
    assert [p['libelle'] for p in base.produits_en_file()] == ['Relais neuf']


def test_repartition_et_liste_des_modeles(base):
    base.ajouter(1, 'A', [101, 102, 103, 105])
    assert base.repartition(1, ('attente',)) == [('Whirlpool', 2), ('Bosch', 1), ('Hotpoint-Ariston', 1)]
    assert base.repartition(1, ('envoyee',)) == []
    modeles = base.modeles_du_produit(1)
    assert [(m['constructeur'], m['reference'], m['commercial']) for m in modeles][:1] == \
        [('Bosch', 'SMS50E92EU/19', 'SMS50E92EU/19 - SMS50E92EU')]


def test_modele_refuse_ligne_gardee_pour_le_csv(base):
    lignes = [ligne('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012', 'C2'),
              ligne('Lave-linge', 'Whirlpool', '857049110010', 'FL 5064', 'C2')]
    mettre_en_file(base, lignes, 7, 'CODE7', maintenant=datetime.now() - timedelta(days=1))
    t = FauxTransport([PRESENTS, (200, {'meta': {'code': 400, 'errorDetails':
                                       'Process aborted: No modele found matching modele_id: 102'}}),
                       (200, {'meta': {'code': 202}})])
    res = envoyer_file(base, client_de(t, base), quota=500)
    assert res.modeles_inconnus == 1 and res.envoyees == 1
    [p] = base.produits_en_file()
    assert (p['inconnus'], p['sans_csv'], p['sans_ligne'], p['csv_le']) == (1, 1, 0, '')
    # Le modèle a quitté le référentiel : la marque et la liste viennent de la ligne gardée
    assert base.repartition(7, ('modele_inconnu', 'erreur')) == [('Whirlpool', 1)]
    refuse = next(m for m in base.modeles_du_produit(7) if m['statut'] == MODELE_INCONNU)
    assert (refuse['reference'], refuse['commercial']) == ('857049110010', 'FL 5064')
    assert base.lignes_refusees(7) == [['Lave-linge', 'Whirlpool', '857049110010', 'FL 5064', '', 'C2']]
    assert base.marquer_csv(7) == 1 and base.lignes_refusees(7) == [] and base.marquer_csv(7) == 0
    [p] = base.produits_en_file()
    assert p['sans_csv'] == 0 and p['csv_le']


def test_refus_d_avant_sans_ligne(base):
    base.ajouter(8, 'VIEUX', [101])                # mise en file sans ligne (ancienne version)
    base.marquer([(8, 101)], MODELE_INCONNU, "modèle n° 101 inconnu d'EveryParts")
    [p] = base.produits_en_file()
    assert (p['sans_csv'], p['sans_ligne']) == (0, 1)
    assert base.lignes_refusees(8) == []


def test_reponse_coupee_puis_confirmee(base):
    from src.utils.everyparts.base import PREFIXE_COUPEE
    from src.utils.everyparts.envoi import NOTE_COUPEE
    assert NOTE_COUPEE.startswith(PREFIXE_COUPEE)
    _remplir(base, 1, 1051)
    t = FauxTransport([PRESENTS, (524, b'<html>A timeout occurred</html>'), (200, {'meta': {'code': 202}})])
    envoyer_file(base, client_de(t, base), quota=500)
    [p] = base.produits_en_file()
    assert p['a_confirmer'] == 1000 and p['envoye_le']
    assert base.confirmer(p['id_product']) == 1000 and base.confirmer(p['id_product']) == 0
    [p] = base.produits_en_file()
    assert p['a_confirmer'] == 0 and p['envoyees'] == 1051


def test_base_d_avant_migree(tmp_path):
    import sqlite3
    chemin = str(tmp_path / 'ancienne.db')
    c = sqlite3.connect(chemin)
    c.execute("CREATE TABLE ep_file (id_product INTEGER NOT NULL, id_modele INTEGER NOT NULL, code TEXT, "
              "ajoute_le TEXT NOT NULL, statut TEXT NOT NULL DEFAULT 'attente', traite_le TEXT, message TEXT, "
              "PRIMARY KEY (id_product, id_modele))")
    c.execute("INSERT INTO ep_file (id_product, id_modele, code, ajoute_le) VALUES (5, 1, 'X', '2026-12-01 10:00:00')")
    c.commit()
    c.close()
    b = BaseEveryParts(chemin)
    [p] = b.produits_en_file()
    assert (p['origine'], p['libelle'], p['a_confirmer'], p['sans_csv']) == ('fiche', '', 0, 0)


# --- Vérification des envois à la réponse coupée ---------------------------------------------
def _compats(produit, modeles, supprimes=()):
    """Réponse de GET compats/products/{id} : liste de listes (essai du 17/12/2026)."""
    return (200, {'meta': {'code': 200}, 'response': [[
        {'id': i, 'modele_id': m, 'product_id': produit, 'year': 0,
         'deleted_at': '2026-12-01T00:00:00Z' if m in supprimes else None}
        for i, m in enumerate(modeles)]]})


def test_modeles_compatibles_lus_chez_everyparts():
    t = FauxTransport([_compats(9, [5, 7, 7, 8], supprimes=[8]),
                       (200, {'meta': {'code': 404, 'errorType': 'no associations found'}}),
                       (200, {'meta': {'code': 404, 'errorType': 'no products found'}})])
    client = client_de(t)
    assert client.modeles_compatibles(9) == {5, 7}                 # supprimée exclue, années réunies
    assert t.appels[0][:2] == ('GET', 'https://ep.test/api/compats/products/9')
    assert client.modeles_compatibles(9) == set()                  # aucune compatibilité
    assert client.modeles_compatibles(9) is None                   # produit inconnu


def _coupe(base, produit, modeles, il_y_a):
    from src.utils.everyparts.envoi import NOTE_COUPEE
    quand = datetime.now() - il_y_a
    base.ajouter(produit, f'C{produit}', modeles, maintenant=quand - timedelta(days=1))
    base.marquer([(produit, m) for m in modeles], ENVOYEE, NOTE_COUPEE, maintenant=quand)


def test_verification_confirme_et_remet_en_file_les_absentes(base):
    from src.utils.everyparts.envoi import a_verifier, verifier_envois
    _coupe(base, 1, [101, 102, 103], timedelta(minutes=30))
    _coupe(base, 2, [104, 105], timedelta(minutes=30))
    _coupe(base, 3, [106], timedelta(minutes=30))
    _coupe(base, 4, [101], timedelta(minutes=2))                    # trop récent : EP finit le lot
    assert a_verifier(base) == [1, 2, 3]
    t = FauxTransport([_compats(1, [101, 102, 103, 999]), _compats(2, [104]),
                       (200, {'meta': {'code': 404, 'errorType': 'no products found'}})])
    res = verifier_envois(base, client_de(t, base), quota=500)
    assert (res.produits, res.confirmees, res.remises) == (3, 4, 1)
    assert res.produits_remis == [2] and res.inconnus == [3] and not res.erreurs
    assert "3 produits vérifiés chez EveryParts · 4 compatibilités confirmées · " \
           "1 compatibilité absente, remise en file pour 1 produit · 1 produit inconnu" in res.resume()
    etats = {p['id_product']: p for p in base.produits_en_file()}
    assert etats[1]['a_confirmer'] == 0 and etats[1]['envoyees'] == 3
    assert etats[2]['a_confirmer'] == 0 and etats[2]['attente'] == 1     # 105 repart
    assert etats[3]['a_confirmer'] == 1 and etats[4]['a_confirmer'] == 1
    assert a_verifier(base) == [3]
    assert base.appels_du_mois() == 3


def test_verification_s_arrete_au_quota(base):
    from src.utils.everyparts.envoi import verifier_envois
    _coupe(base, 1, [101], timedelta(hours=1))
    _coupe(base, 2, [102], timedelta(hours=1))
    for _ in range(499):
        base.noter_appel('GET', 'x')
    t = FauxTransport([_compats(1, [101])])
    res = verifier_envois(base, client_de(t, base), quota=500)
    assert res.produits == 1 and res.restants == 1 and "1 produit à vérifier plus tard" in res.resume()


def test_envoi_verifie_d_abord_les_envois_coupes(base):
    """Avant l'envoi, l'absente d'un envoi coupé est remise en file, et part dans le même envoi."""
    from src.utils.everyparts.envoi import verifier_envois
    _coupe(base, 1, [101, 102], timedelta(hours=1))
    t = FauxTransport([_compats(1, [101]), PRESENTS, (200, {'meta': {'code': 202}})])
    client = client_de(t, base)
    verification = verifier_envois(base, client, quota=500)
    res = envoyer_file(base, client, quota=500)
    res.verification = verification
    assert res.envoyees == 1 and t.appels[-1][2] == {'compats': [{'modele_id': 102, 'product_id': 1}]}
    assert "avant l'envoi, 1 produit vérifié chez EveryParts" in res.resume()
