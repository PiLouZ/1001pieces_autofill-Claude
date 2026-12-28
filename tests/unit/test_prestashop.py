"""Webservice PrestaShop : client (authentification, User-Agent, erreurs),
référentiels, anti-doublon et corps XML de la création (src/utils/prestashop/).
Sans réseau ni Qt."""

import base64
import json

import pytest

from src.utils.agora.fiche import FicheSite
from src.utils.prestashop.client import USER_AGENT, ClientPrestaShop, ErreurPrestaShop, lire_config
from src.utils.prestashop.site import Referentiels, SitePrestaShop, lien_reecrit, xml_produit


class _Transport:
    """Réponses par ressource (début du chemin après /api/)."""
    def __init__(self, reponses):
        self.reponses, self.appels = reponses, []

    def __call__(self, methode, url, entetes, corps):
        self.appels.append((methode, url, entetes, corps))
        chemin = url.split('/api/', 1)[1]
        for debut, (code, donnees) in self.reponses.items():
            if chemin.startswith(debut):
                return code, json.dumps(donnees).encode() if not isinstance(donnees, bytes) else donnees
        return 200, b'[]'


def test_config(tmp_path):
    (tmp_path / 'prestashop.env').write_text('PS_URL=https://dev.1001pieces.com/\nPS_KEY="ABC"\n')
    assert lire_config(str(tmp_path)) == ('https://dev.1001pieces.com', 'ABC')


def test_client_entetes_et_erreur():
    t = _Transport({'products': (401, {'errors': [{'code': 26, 'message': 'non autorisé'}]})})
    c = ClientPrestaShop('https://dev.1001pieces.com', 'CLE', t)
    with pytest.raises(ErreurPrestaShop, match='non autorisé'):
        c.lister('products')
    _m, url, entetes, _c = t.appels[0]
    assert entetes['User-Agent'] == USER_AGENT                       # Cloudflare refuse « Python-urllib »
    assert entetes['Authorization'] == 'Basic ' + base64.b64encode(b'CLE:').decode()
    assert 'CLE' not in url and 'output_format=JSON' in url
    assert c.environnement == 'dev'
    assert ClientPrestaShop('https://www.1001pieces.com', 'x', t).environnement == 'production'


def test_anti_doublon():
    t = _Transport({'products': (200, {'products': [
        {'id': 19917, 'reference': 'GAU748045', 'active': '1', 'name': 'Balconnet', 'price': '22.916667',
         'id_manufacturer': '12', 'weight': '0.350000', 'ean13': '4006381333931'},
        {'id': 5, 'reference': 'GAU7480451', 'active': '1', 'name': 'Autre'}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    trouves = site.produits_existants(['748045', '748045', 'ABC'])
    assert [(p.id, p.reference, p.actif) for p in trouves] == [(19917, 'GAU748045', True)]
    assert len(t.appels) == 1                       # doublons et références trop courtes écartés
    assert trouves[0].prix_ht == pytest.approx(22.916667) and trouves[0].prix_ttc == 27.5
    assert 'price' in t.appels[0][1] and 'id_manufacturer' in t.appels[0][1]
    assert trouves[0].id_fabricant == 12
    assert 'weight' in t.appels[0][1] and 'ean13' in t.appels[0][1]
    assert trouves[0].poids == pytest.approx(0.35) and trouves[0].ean == '4006381333931'
    assert 'filter%5Breference%5D=%[748045]%' in t.appels[0][1] or 'filter[reference]=%[748045]%' in t.appels[0][1]


def test_anti_doublon_code_produit_d_une_longue_famille():
    """NON-RÉGRESSION (2026-12-16) : lignée BSH de 13 références, code GAU778368
    ajouté après elles et coupé par la limite : la fiche n° 14866 n'était pas
    trouvée. Les codes passent en premier, avec leur propre limite."""
    from src.utils.prestashop.site import MAX_REFS_DOUBLON
    t = _Transport({'products': (200, {'products': [
        {'id': 14866, 'reference': 'GAU778368', 'active': '1', 'name': 'Joint'}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    famille = ['00778368'] + [f'0068{i:04d}' for i in range(12)]
    trouves = site.produits_existants(famille, codes=['GAU778368'])
    assert '%5BGAU778368%5D' in t.appels[0][1] or '[GAU778368]' in t.appels[0][1]
    assert [p.id for p in trouves] == [14866]
    # Références brutes : toujours au plus MAX_REFS_DOUBLON, après les codes
    assert len(t.appels) == 1 + MAX_REFS_DOUBLON


def test_anti_doublon_reference_a_zeros_de_tete():
    """NON-RÉGRESSION (2026-12-17) : 00066323, pièce BSH absente d'Agora, donc sans
    code calculé ; sa fiche GAU066323 (règle BSH : « 00 » retiré) ne contient pas
    « 00066323 » et n'était pas trouvée. Recherche sans les zéros de tête, une
    requête comme avant ; SCS866323 (autre pièce) reste écartée."""
    t = _Transport({'products': (200, {'products': [
        {'id': 11370, 'reference': 'GAU066323', 'active': '1', 'name': 'Bouchon'},
        {'id': 2, 'reference': 'SCS866323', 'active': '1', 'name': 'Autre pièce'},
        {'id': 3, 'reference': 'XX00066323', 'active': '0', 'name': 'Référence complète'}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    trouves = site.produits_existants(['00066323'], codes=[''])
    assert sorted(p.id for p in trouves) == [3, 11370]
    assert len(t.appels) == 1
    assert '%5B66323%5D' in t.appels[0][1] or '[66323]' in t.appels[0][1]


def test_recherche_reference_sans_zeros():
    from src.utils.prestashop.site import _recherche_reference
    cherche, correspond = _recherche_reference('748045')
    assert cherche == '748045' and correspond('GAU748045') and not correspond('GAU7480451')
    cherche, correspond = _recherche_reference('00066323')
    assert cherche == '66323'
    assert correspond('GAU066323') and correspond('GAU66323') and correspond('00066323')
    assert not correspond('SCS866323') and not correspond('GAU0663231') and not correspond('A1066323')
    # Reste trop court : recherche sur la clé entière, comme avant
    assert _recherche_reference('0001234')[0] == '0001234'


def test_anti_doublon_code_cherche_une_seule_fois():
    """Une référence qui est aussi un code n'est pas demandée deux fois."""
    t = _Transport({'products': (200, {'products': []})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    site.produits_existants(['EL140180056172', '140180056172'], codes=['EL140180056172'])
    assert len(t.appels) == 2


def test_prix_du_produit_en_ligne():
    from src.utils.prestashop.site import ProduitSite, _nombre
    assert ProduitSite(1, 'A', True).prix_ttc is None
    assert ProduitSite(1, 'A', True, '', 0.0).prix_ttc is None
    assert ProduitSite(1, 'A', True, '', 10.0).prix_ttc == 12.0
    assert _nombre('abc') is None and _nombre('') is None and _nombre('3.5') == 3.5


def test_type_appareil_du_site():
    r = Referentiels(types_appareil={'Plaque de cuisson': 3592, 'Réfrigérateur': 3596, 'Four': 3590})
    assert r.id_type_appareil('Réfrigérateur') == 3596
    assert r.id_type_appareil('Plaque') == 3592
    assert r.id_type_appareil('Hotte') is None


def test_xml_creation():
    f = FicheSite(code='SCS866459', nom='Relais pour réfrigérateur Beko - C00866459', libelle='Relais',
                  reference='C00866459', prix_ttc=29.6, description='<h2>Relais</h2>]]>',
                  meta_title='Relais', meta_description='Relais réfrigérateur')
    xml = xml_produit(f, 157, 6, [(47, 3596), (42, 366)],
                      {'id_tax_rules_group': '9', 'delivery_out_stock': 'Sous 10 jours'})
    assert '<active><![CDATA[0]]></active>' in xml                       # toujours désactivée
    assert '<price><![CDATA[24.666667]]></price>' in xml
    assert '<reference><![CDATA[SCS866459]]></reference>' in xml
    assert '<id_tax_rules_group><![CDATA[9]]></id_tax_rules_group>' in xml
    assert 'relais-pour-refrigerateur-beko-c00866459' in xml
    assert '<category><id>157</id></category>' in xml
    assert '<id>47</id><id_feature_value>3596</id_feature_value>' in xml
    assert ']]]]><![CDATA[>' in xml                                       # CDATA protégé
    assert 'Sous 10 jours' in xml


def test_lien_reecrit():
    assert lien_reecrit("Étagère porte-bouteilles pour réfrigérateur - 00748045") == \
        'etagere-porte-bouteilles-pour-refrigerateur-00748045'


def test_creation_cover_refusee():
    def t(methode, url, entetes, corps):
        if '/images/' in url:
            return 500, b'<message><![CDATA[Erreur image]]></message>'
        return (201, json.dumps({'product': {'id': 77}}).encode()) if methode == 'POST' else (200, b'[]')
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    site._referentiels = Referentiels(modele={'id_tax_rules_group': '9'})
    f = FicheSite(code='SCS866459', nom='x', libelle='x', reference='C00866459', prix_ttc=10)
    assert site.creer_fiche(f, 157, 6, [], b'jpg') == (77, 'POST images/products/77 : Erreur image')


def test_creation_refusee_si_code_existe():
    t = _Transport({'products': (200, {'products': [{'id': 1}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    f = FicheSite(code='SCS866459', nom='x', libelle='x', reference='C00866459', prix_ttc=10)
    with pytest.raises(ValueError, match='existe déjà'):
        site.creer_fiche(f, 157, 6, [], None)
    assert all(m == 'GET' for m, *_ in t.appels)


# --- Mise à jour d'une fiche en ligne -------------------------------------------------------

import xml.etree.ElementTree as ET  # noqa: E402

from src.utils.prestashop.site import appliquer_blocs, comparer  # noqa: E402

_XML_PRODUIT = """<?xml version="1.0" encoding="UTF-8"?>
<prestashop xmlns:xlink="http://www.w3.org/1999/xlink"><product>
<id><![CDATA[19923]]></id><id_manufacturer><![CDATA[3]]></id_manufacturer><manufacturer_name><![CDATA[Electrolux]]></manufacturer_name>
<quantity><![CDATA[0]]></quantity><id_category_default><![CDATA[105]]></id_category_default>
<price><![CDATA[36.250000]]></price><active><![CDATA[1]]></active>
<name><language id="1"><![CDATA[Ancien nom]]></language></name>
<link_rewrite><language id="1"><![CDATA[ancien-nom]]></language></link_rewrite>
<description><language id="1"><![CDATA[<p>retouchée à la main</p>]]></language></description>
<meta_title><language id="1"><![CDATA[Ancien titre]]></language></meta_title>
<meta_description><language id="1"><![CDATA[Ancienne desc]]></language></meta_description>
<associations><categories><category><id><![CDATA[105]]></id></category><category><id><![CDATA[2]]></id></category></categories></associations>
</product></prestashop>"""


def _fiche_maj():
    return FicheSite(code='EL140005565027', nom='Nouveau nom', libelle='Fermeture', reference='140005565027',
                     prix_ttc=45.0, categorie='Divers - Lave-linge', description='<p>outil</p>',
                     meta_title='Nouveau titre', meta_description='Ancienne desc')


def test_comparer_blocs():
    produit = {'name': 'Ancien nom', 'description': '<p>outil</p>', 'meta_title': 'Ancien titre',
               'meta_description': 'Ancienne desc', 'price': '37.500000'}
    blocs = {b.cle: b for b in comparer(produit, _fiche_maj(), 'Divers - Lave-linge')}
    assert blocs['nom'].different and blocs['metas'].different
    assert not blocs['description'].different and not blocs['prix'].different
    assert not blocs['categorie'].different
    assert blocs['prix'].avant == '45,00 € TTC (37,50 € HT)'


def test_appliquer_blocs_choisis_seulement():
    racine = ET.fromstring(_XML_PRODUIT)
    appliquer_blocs(racine, _fiche_maj(), ['nom', 'prix', 'categorie'], 109)
    p = racine.find('product')
    assert p.findtext('name/language') == 'Nouveau nom'
    assert p.findtext('link_rewrite/language') == 'ancien-nom'                  # l'URL ne bouge pas
    assert p.findtext('description/language') == '<p>retouchée à la main</p>'  # bloc non coché
    assert p.findtext('meta_title/language') == 'Ancien titre'
    assert p.findtext('price') == '37.500000' and p.findtext('active') == '1'
    assert p.findtext('id_category_default') == '109'
    assert [c.findtext('id') for c in p.find('associations/categories')] == ['2', '109']


def test_fabricant_du_produit_en_ligne():
    from src.utils.prestashop.site import ProduitSite
    r = Referentiels(fabricants={'Beko': 6, 'Electrolux': 3})
    assert ProduitSite(1, 'A', True).id_fabricant is None
    assert r.nom_fabricant(3) == 'Electrolux' and r.nom_fabricant('6') == 'Beko'
    assert r.nom_fabricant(0) == '' and r.nom_fabricant(None) == '' and r.nom_fabricant(99) == ''


def test_comparer_bloc_fabricant():
    f = _fiche_maj()
    f.fabricant = 'Beko'
    blocs = {b.cle: b for b in comparer({}, f, '', 'Electrolux')}
    assert blocs['fabricant'].different and blocs['fabricant'].avant == 'Electrolux'
    f.fabricant = ''                                   # rien dans l'outil : celui du site reste
    assert not {b.cle: b for b in comparer({}, f, '', 'Electrolux')}['fabricant'].different
    assert [b.cle for b in comparer({}, f, '')][-1] == 'fabricant'      # après les blocs existants


def test_appliquer_bloc_fabricant():
    racine = ET.fromstring(_XML_PRODUIT)
    appliquer_blocs(racine, _fiche_maj(), ['nom'], None, 6)            # bloc non coché
    assert racine.find('product').findtext('id_manufacturer') == '3'
    appliquer_blocs(racine, _fiche_maj(), ['fabricant'], None, None)   # fabricant inconnu : rien
    assert racine.find('product').findtext('id_manufacturer') == '3'
    appliquer_blocs(racine, _fiche_maj(), ['fabricant'], None, 6)
    assert racine.find('product').findtext('id_manufacturer') == '6'


def test_mise_a_jour_envoie_le_fabricant():
    xml = _XML_PRODUIT.encode()
    t = _Transport({'manufacturers': (200, {'manufacturers': [{'id': 6, 'name': 'Beko'}]}),
                    'products/19923': (200, xml)})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    site._referentiels = Referentiels(fabricants={'Beko': 6, 'Electrolux': 3})
    f = _fiche_maj()
    f.fabricant = 'beko'
    assert site.mettre_a_jour_fiche(19923, f, ['fabricant'], None) == ['fabricant']
    corps = [c for m, _u, _e, c in t.appels if m == 'PUT'][0]
    assert ET.fromstring(corps).find('product').findtext('id_manufacturer') == '6'


def test_modifier_retire_les_champs_en_lecture_seule():
    envois = []

    def t(methode, url, entetes, corps):
        envois.append((methode, url, corps))
        return 200, b''
    c = ClientPrestaShop('https://dev.1001pieces.com', 'x', t)
    c.modifier('products', 19923, ET.fromstring(_XML_PRODUIT))
    methode, url, corps = envois[0]
    assert methode == 'PUT' and url.endswith('/api/products/19923')
    assert b'manufacturer_name' not in corps and b'<quantity>' not in corps and b'Ancien nom' in corps


# --- Recherche libre d'une fiche (bandeau « Chercher une fiche… ») ---------------------------
def test_chercher_fiche_par_numero_reference_et_nom():
    """N° de fiche lu directement, puis références et noms : sans doublon, n° d'abord."""
    t = _Transport({
        'products/18056': (200, {'product': {'id': 18056, 'reference': 'NOTS136AA2294EZ', 'active': '1',
                                             'name': [{'id': '1', 'value': 'Joint de porte'}],
                                             'price': '10.000000', 'id_manufacturer': '3'}}),
        'products': (200, {'products': [
            {'id': 18056, 'reference': 'NOTS136AA2294EZ', 'active': '1', 'name': 'Joint de porte'},
            {'id': 7, 'reference': 'X18056', 'active': '0', 'name': 'Autre'},
            {'id': 8, 'reference': 'SANSRAPPORT', 'active': '1', 'name': 'Sans rapport'}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    trouves = site.chercher_fiches('18056')
    assert [(p.id, p.actif) for p in trouves] == [(18056, True), (7, False)]
    assert trouves[0].nom == 'Joint de porte' and trouves[0].id_fabricant == 3
    assert t.appels[0][1].split('?')[0].endswith('/products/18056')


def test_chercher_fiche_numero_inconnu():
    """Pas de fiche de ce n° (404) : pas d'erreur, la recherche par référence continue."""
    t = _Transport({'products/99': (404, {'errors': [{'code': 0, 'message': 'introuvable'}]}),
                    'products': (200, {'products': []})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    assert site.chercher_fiches('99') == []


def test_chercher_fiche_par_mots_du_nom():
    """Le mot le plus long part au site, tous les mots filtrent ensuite (sans accents)."""
    t = _Transport({'products': (200, {'products': [
        {'id': 1, 'reference': 'A1', 'active': '1', 'name': 'Joint de porte réfrigérateur'},
        {'id': 2, 'reference': 'A2', 'active': '1', 'name': 'Joint de cuve réfrigérateur'}]})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    trouves = site.chercher_fiches('porte refrigerateur]%')
    assert [p.id for p in trouves] == [1]
    url_nom = t.appels[-1][1]
    assert 'filter%5Bname%5D' in url_nom or 'filter[name]' in url_nom
    assert 'refrigerateur' in url_nom and '%5D%25%5D' not in url_nom     # syntaxe des filtres préservée


def test_chercher_fiche_vide():
    t = _Transport({})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    assert site.chercher_fiches('  ') == [] and t.appels == []


def test_erreur_porte_le_code_http():
    t = _Transport({'products/5': (404, {'errors': [{'code': 0, 'message': 'introuvable'}]}),
                    'products/6': (500, {'errors': [{'code': 0, 'message': 'panne'}]})})
    c = ClientPrestaShop('https://dev.1001pieces.com', 'x', t)
    with pytest.raises(ErreurPrestaShop) as e:
        c.lire('products', 5)
    assert e.value.code == 404


def test_produits_par_id():
    """Fiches liées relues par leur n° : 404 = absente (à oublier), autre erreur = levée."""
    t = _Transport({'products/5': (404, {'errors': [{'code': 0, 'message': 'introuvable'}]}),
                    'products/6': (500, {'errors': [{'code': 0, 'message': 'panne'}]}),
                    'products/7': (200, {'product': {'id': 7, 'reference': 'GAU1', 'active': '0',
                                                     'name': [{'id': '1', 'value': 'Joint'}]}})})
    site = SitePrestaShop(ClientPrestaShop('https://dev.1001pieces.com', 'x', t))
    lus, absents = site.produits_par_id([7, 5, 7])
    assert [(p.id, p.reference, p.actif, p.nom) for p in lus] == [(7, 'GAU1', False, 'Joint')]
    assert absents == [5] and len(t.appels) == 2
    with pytest.raises(ErreurPrestaShop):
        site.produits_par_id([6])
    with pytest.raises(ErreurPrestaShop):                 # recherche : une panne n'est pas « aucune fiche »
        site.chercher_fiches('6')
