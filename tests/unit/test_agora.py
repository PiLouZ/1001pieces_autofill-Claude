"""Branchement Agora : fichiers MySpace, quota et cache de l'API, conversion en
lignes d'import, prix et code EMG (src/utils/agora/). Sans réseau ni Qt."""

import json
import zipfile

import pytest

from src.utils.agora.client import (APPAREILS, INFO, ClientAgora, ErreurAgora, QuotaEpuise)
from src.utils.agora.conversion import (ENTETES, code_emg_propose, libelle_piece,
                                        lignes_appareils, marque_canonique,
                                        marque_dans_designation, prix_emg,
                                        type_depuis_designation)
from src.utils.agora.myspace import (COMMANDABLE, FIN_DE_VIE, FamillesMySpace, charger_dossier,
                                     charger_fichiers, contenu_charge, etat_piece,
                                     fichiers_myspace, fichiers_reconnus, resume_chargement)
from src.utils.agora.stockage import BaseAgora, cle_ref


def _piece(ref, liee, designation, cmd, statut):
    return f"{ref:<18}{liee:<18}{designation:<32}{cmd}{statut:<18}"


def _produit(tech, com, code, marque, designation):
    return f"{tech:<18}{com:<18}{code:<4}{marque:<48}FR{designation:<40}"


@pytest.fixture
def base(tmp_path):
    return BaseAgora(str(tmp_path / 'agora.db'))


@pytest.fixture
def myspace(tmp_path, base):
    dossier = tmp_path / 'myspace'
    dossier.mkdir()
    pieces = [
        _piece('481010000001', '481010000002', 'POMPE VIDANGE', 0, 'Remplacée'),
        _piece('481010000002', '481010000003', 'POMPE VIDANGE', 0, 'Abandonnée'),
        _piece('481010000003', '', 'Pompe de vidange', 1, 'Disponible'),
        _piece('481010000009', '481010000002', 'POMPE', 0, 'Abandonnée'),
        _piece('C00999999', '', 'Autre', 1, 'Disponible'),
        _piece('C00111111', '481299999990', 'Joint', 0, 'Abandonnée'),
        _piece('481299999990', '', 'ARTICLE EPUISE', 1, 'Disponible'),
    ]
    with zipfile.ZipFile(dossier / 'Parts_2.zip', 'w') as z:
        z.writestr('Parts_2.txt', '\r\n'.join(pieces).encode('latin-1'))
    (dossier / 'Products_2.txt').write_bytes('\r\n'.join([
        _produit('859991234567', 'AWO 1234', '5', 'Whirlpool', 'Lave-linge frontal'),
        _produit('855555555555', 'CIG546 W', '04', 'SCHOLTES', 'Cuisiniere électrique'),
        _produit('850000000000', 'XYZ', '5', 'Autres marques', 'Divers'),
    ]).encode('latin-1'))
    # Beko (17) : la même référence, remplacée, alors que la ligne Whirlpool est vide
    (dossier / 'Parts_17.txt').write_bytes('\r\n'.join([
        _piece('4346040285', 'C00866459', 'RELAIS', 1, 'Abandonnée'),
        _piece('C00866459', '', 'RELAIS', 1, 'disponible'),
    ]).encode('latin-1'))
    pieces.append(_piece('4346040285', '', '', 0, ''))
    with zipfile.ZipFile(dossier / 'Parts_2.zip', 'w') as z:
        z.writestr('Parts_2.txt', '\r\n'.join(pieces).encode('latin-1'))
    comptes = charger_dossier(base, str(dossier))
    assert comptes == {'Parts_2.zip': 8, 'Parts_17.txt': 2, 'Products_2.txt': 3}
    return FamillesMySpace(base)


def test_fichiers_txt_prioritaire(tmp_path):
    (tmp_path / 'Parts_3.zip').write_bytes(b'')
    (tmp_path / 'Parts_3.txt').write_text('')
    (tmp_path / 'List_Reseller.txt').write_text('')
    assert [(g, n, p.rsplit('/', 1)[-1]) for g, n, p in fichiers_myspace(str(tmp_path))] == [
        ('Parts', 3, 'Parts_3.txt')]


def _compte(base, table):
    with base.connexion() as c:
        return dict(c.execute(f"SELECT constructeur, COUNT(*) FROM {table} GROUP BY 1"))


def test_chargement_garde_les_autres_constructeurs(tmp_path, base, myspace):
    """Un dossier ne remplace que ses propres fichiers : Whirlpool (2) et Beko (17)
    restent quand on charge « Autres marques » (10) seul."""
    nouveau = tmp_path / 'nouveau'
    nouveau.mkdir()
    (nouveau / 'Parts_10.txt').write_bytes(
        _piece('99000001', '', 'FILTRE', 1, 'Disponible').encode('latin-1'))
    resume = resume_chargement(base, fichiers_myspace(str(nouveau)))
    assert "Autres marques (n° 10) : pièces, nouveau" in resume
    assert "Conservés tels quels : Whirlpool (pièces et produits) et Beko (pièces)." in resume
    assert charger_dossier(base, str(nouveau)) == {'Parts_10.txt': 1}
    assert _compte(base, 'myspace_pieces') == {2: 8, 10: 1, 17: 2}
    assert _compte(base, 'myspace_produits') == {2: 3}
    assert contenu_charge(base) == {'Parts': {2: 8, 10: 1, 17: 2}, 'Products': {2: 3}}
    assert myspace.famille('481010000001').courante.ref == '481010000003'
    assert myspace.famille('99000001').trouvee
    # Recharger Beko seul remplace ses lignes, sans doublon
    (nouveau / 'Parts_10.txt').unlink()
    (nouveau / 'Parts_17.txt').write_bytes(
        _piece('C00866459', '', 'RELAIS', 1, 'disponible').encode('latin-1'))
    assert "Beko (n° 17) : pièces, remplace le chargement précédent" in resume_chargement(
        base, fichiers_myspace(str(nouveau)))
    charger_dossier(base, str(nouveau))
    assert _compte(base, 'myspace_pieces') == {2: 8, 10: 1, 17: 1}


def test_fichiers_choisis_un_par_un(tmp_path, base, myspace):
    """Sélection de fichiers : seuls ceux choisis sont chargés, même si le dossier en
    contient d'autres ; les noms inconnus sont ignorés."""
    d = tmp_path / 'choix'
    d.mkdir()
    (d / 'Parts_10.txt').write_bytes(_piece('99000001', '', 'FILTRE', 1, 'Disponible').encode('latin-1'))
    (d / 'Parts_17.txt').write_bytes(b'')                    # dans le dossier, non choisi
    (d / 'Parts_10.zip').write_bytes(b'')
    choisis = [str(d / 'Parts_10.zip'), str(d / 'Parts_10.txt'), str(d / 'notes.txt')]
    fichiers = fichiers_reconnus(choisis)
    assert fichiers == [('Parts', 10, str(d / 'Parts_10.txt'))]        # .txt prioritaire
    assert charger_fichiers(base, fichiers) == {'Parts_10.txt': 1}
    assert _compte(base, 'myspace_pieces') == {2: 8, 10: 1, 17: 2}     # Beko intact
    assert base.meta('dossier') == str(d)
    with pytest.raises(ValueError):
        charger_fichiers(base, [])


def test_chargement_annule_si_fichier_illisible(tmp_path, base, myspace):
    """Un fichier illisible en cours de route : rien n'est changé."""
    nouveau = tmp_path / 'abime'
    nouveau.mkdir()
    # Lus dans l'ordre des constructeurs : Whirlpool (2, vide) est effacé, puis
    # le zip Beko (17) échoue ; la transaction annule l'effacement
    (nouveau / 'Parts_2.txt').write_bytes(b'')
    (nouveau / 'Parts_17.zip').write_bytes(b'pas un zip')
    with pytest.raises(zipfile.BadZipFile):
        charger_dossier(base, str(nouveau))
    assert _compte(base, 'myspace_pieces') == {2: 8, 17: 2}
    assert contenu_charge(base)['Parts'] == {2: 8, 17: 2}
    with base.connexion() as c:                                 # index retirés puis remis
        index = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {'idx_ms_pieces_ref', 'idx_ms_produits_com'} <= index


def test_contenu_d_un_ancien_chargement(base, myspace):
    """Base chargée avant la méta `contenu` : comptée une fois, puis mémorisée."""
    with base.connexion() as c:
        c.execute("DELETE FROM myspace_meta WHERE cle = 'contenu'")
    assert contenu_charge(base) == {'Parts': {2: 8, 17: 2}, 'Products': {2: 3}}
    assert base.meta('contenu')


def test_etat_piece():
    assert etat_piece('Disponible', 1) == COMMANDABLE
    assert etat_piece('Abandonnée', 1) == FIN_DE_VIE
    assert cle_ref(' 00 12-3/a ') == '00123A'


def test_famille_suit_les_remplacements(myspace):
    f = myspace.famille('481010000001')
    assert f.courante.ref == '481010000003'
    assert [p.ref for p in f.chaine] == ['481010000001', '481010000002', '481010000003']
    # anciennes : la chaîne, puis celles qui renvoient vers elle (481010000009)
    assert f.references == ['481010000003', '481010000001', '481010000002', '481010000009']


def test_famille_depuis_la_courante(myspace):
    f = myspace.famille('481010000003')
    assert f.courante.ref == '481010000003'
    assert set(f.anciennes) == {'481010000002', '481010000001', '481010000009'}


def test_famille_article_epuise(myspace):
    f = myspace.famille('C00111111')
    assert f.epuisee and f.courante.ref == 'C00111111'
    assert myspace.famille('481299999990').epuisee


def test_famille_meilleur_constructeur(myspace):
    f = myspace.famille('4346040285')
    assert f.courante.ref == 'C00866459' and f.courante.constructeur == 17
    assert f.associee == '4346040285' and f.anciennes == [] and f.autres_constructeurs == [2]
    # constructeur imposé : on le respecte
    assert myspace.famille('4346040285', 2).courante.constructeur == 2


def test_famille_reference_associee(tmp_path):
    base = BaseAgora(str(tmp_path / 'a.db'))
    (tmp_path / 'm').mkdir()
    (tmp_path / 'm' / 'Parts_17.txt').write_bytes('\r\n'.join([
        _piece('4298130200', 'C00868066', 'BALCONNET', 1, 'Abandonnée'),
        _piece('C00868066', '', 'BALCONNET', 1, 'disponible')]).encode('latin-1'))
    charger_dossier(base, str(tmp_path / 'm'))
    f = FamillesMySpace(base).famille('4298130200')
    assert f.courante.ref == 'C00868066' and f.associee == '4298130200' and f.anciennes == []
    assert f.references == ['C00868066', '4298130200']


def test_famille_inconnue(myspace):
    assert not myspace.famille('NOPE').trouvee


def test_lignes_appareils_marque_et_type(myspace):
    cas = [
        {'TechnicalReference': '859991234567', 'CommercialReference': 'AWO 1234'},
        {'TechnicalReference': '859991234567', 'CommercialReference': 'AWO 1234'},   # doublon
        {'TechnicalReference': '855555555555', 'CommercialReference': 'CIG546 W'},
        {'TechnicalReference': '850000000000', 'CommercialReference': 'XYZ'},
        {'TechnicalReference': '25939400000', 'CommercialReference': 'CP059MDXAUSS',
         'Description': 'Cuisiniere électrique'},
        {'TechnicalReference': '', 'CommercialReference': ''},
    ]
    connues = {'whirlpool': 'Whirlpool', 'scholtes': 'Scholtès'}
    r = lignes_appareils(cas, lambda a: myspace.produits(a, 2), connues)
    assert r.avec_entetes()[0] == ENTETES
    assert [l[:4] for l in r.lignes] == [['859991234567', 'AWO 1234', 'Whirlpool', 'Lave-linge'],
                                         ['855555555555', 'CIG546 W', 'Scholtès', 'Cuisinière'],
                                         ['850000000000', 'XYZ', '', ''],
                                         ['25939400000', 'CP059MDXAUSS', '', 'Cuisinière']]
    assert r.lignes[3][4] == 'Cuisiniere électrique'                     # 3ᵉ colonne d'Agora gardée
    assert (r.sans_marque, r.sans_type) == (2, 1)


def test_marque_canonique():
    connues = {'faure': 'Faure', 'liebherr': 'Liebherr'}
    assert marque_canonique('FAURE ELECTROLUX', connues) == 'Faure'
    assert marque_canonique('LIEBHERR Appliances', connues) == 'Liebherr'
    assert marque_canonique('Autres marques', connues) == ''
    assert marque_canonique('NOUVELLE', connues) == 'Nouvelle'


def test_marque_dans_designation():
    connues = {'altus': 'Altus', 'essentielb': 'Essentiel-B', 'grundig': 'Grundig', 'lg': 'LG'}
    assert marque_dans_designation('Kg1840 ALTUs', connues) == 'Altus'
    assert marque_dans_designation('ECC 351b EssENTIELB_FRANCE(C350)', connues) == 'Essentiel-B'
    assert marque_dans_designation('49 VLE 6523 BLgRUNDIg', connues) == 'Grundig'
    assert marque_dans_designation('OCEALVE1349IX PRIVATE LABEL', connues) == ''
    assert marque_dans_designation('LG 123', connues) == ''          # marque trop courte : ignorée


# Désignations réelles du référentiel MySpace → type saisi en base (mesures du 2026-12-17)
_DESIGNATIONS_TYPES = [
    # Ordre : réfrigérateur avant congélateur (le combiné était classé Congélateur)
    ('COMB. RÉFRIGÉ.-CONGÉL.-ENCASTR', 'Réfrigérateur'),
    ('COMBINÉ RÉFRIGÉRATEUR-CONGÉLAT', 'Réfrigérateur'),
    ('RÉFRIGÉRATEUR-CONGÉLATEUR-CONG', 'Réfrigérateur'),
    ("Vario combi réfr./congél. 36''", 'Réfrigérateur'),
    ('RÉFR.-CONGÉLATEUR-CONGÉL. EN H', 'Réfrigérateur'),
    ('Free-standing fridge-freezer', 'Réfrigérateur'),
    ('Combi posable / Froid statique', 'Réfrigérateur'),
    ('Armoire posable / Froid statique', 'Réfrigérateur'),
    ('Side by side', 'Réfrigérateur'),
    ('Centre de conservation indépendant', 'Réfrigérateur'),
    ('Centre de fraîcheur', 'Réfrigérateur'),
    ('Centre de Provision,', 'Réfrigérateur'),
    ('Double-porte encastrable', 'Réfrigérateur'),
    ('Double portes posable / Froid Ventilé', 'Réfrigérateur'),
    ('REF 2 PORTES', 'Réfrigérateur'),
    ('REF.POSE/L S.FREEZER --', 'Réfrigérateur'),
    ('REFIGERATUEUR-POSE LIBRE-VENTI', 'Réfrigérateur'),
    ('Table top', 'Réfrigérateur'),
    ('Réfrigérateur encastrable', 'Réfrigérateur'),
    ('Frigo américain', 'Réfrigérateur'),
    ('Congélateur-armoire pose libre', 'Congélateur'),
    ('CONGÉLATEUR-MODELE TABLE-TOP-A', 'Congélateur'),
    ('COFFRE NÉGATIF STATIQUE', 'Congélateur'),
    ("Vario cong. 24''/distr. glace G", 'Congélateur'),
    ('Vario 400 freezer, ice, 45,7cm', 'Congélateur'),
    # Cave à vin avant combiné
    ('CAVE COMBINEE VIEILLIS. DES VI', 'Cave à vin'),
    ('CAVE VIEILLISSEMENT VINS-MODEL', 'Cave à vin'),
    ('ARMOIRE DE CLIMATISATION DES V', 'Cave à vin'),
    ('ARMOIRE DES VINS EN POSE LIBRE', 'Cave à vin'),
    ('CAVE VIN VARIO400 L45,7CM', 'Cave à vin'),
    ('Cave a vin', 'Cave à vin'),
    # Micro-ondes et four combiné avant « four »
    ('Four a Microondes Go', 'Micro-ondes'),
    ('Fours compacts a micro-onde', 'Four combiné micro-ondes'),   # fours compacts combinés (2026-12-18)
    ('Microondes', 'Micro-ondes'),
    ('Built-in microwave oven', 'Micro-ondes'),
    ('FMO ELEC. AVEC GRILL --', 'Micro-ondes'),
    ('Four micro-ondes 17 litres', 'Micro-ondes'),
    ('Micro ondes encastrable', 'Micro-ondes'),
    ('Four compact + micro-ondes combiné', 'Four combiné micro-ondes'),
    ('Compact built-in oven w/ integr. microw.', 'Four combiné micro-ondes'),
    ('Oven with microwave', 'Four combiné micro-ondes'),
    ('Electric built-in oven + microwave 45cm', 'Four combiné micro-ondes'),
    ('FOUR COMPACT COMBI MO H45 45L NOIR', 'Four combiné micro-ondes'),
    ('FOUR COMBINE MO PYROLYSE HC BLACKSTEEL', 'Four combiné micro-ondes'),
    ('Four combi encastrable', 'Four combiné micro-ondes'),
    ('Four combi compact - gourmet', 'Four combiné micro-ondes'),
    # Four vapeur avant « four »
    ('Four a vapeur', 'Four vapeur'),
    ('Four vapeur', 'Four vapeur'),
    ('Four de cuisson a la vapeur', 'Four vapeur'),
    ('Combivap. 60cm serie 400 inox ch.G cde.H', 'Four vapeur'),
    ('Steamoven 60cm 400series ANT L ctr.T', 'Four vapeur'),
    # « Cuisinière encastrable » : un four encastrable (décision du 2026-12-18)
    ('Cuisiniere Encastrab', 'Four'),
    ('Cuisiniere électrique encastrable', 'Four'),
    ('Cuisiniere encastr.', 'Four'),
    ('Cuisiniere enc, catalyse, inox', 'Four'),
    ('Cuisin. electr. encastre sous plan trav.', 'Four'),
    ('Cuisin./fours el. enc./sous plan trav.', 'Four'),
    ('Built-in cooker', 'Four'),
    ('Built-in/built-under cooker/oven', 'Four'),
    ('Cooker', 'Four'),
    # Cuisinière
    ('Cuisiniere Verticale', 'Cuisinière'),
    ('Cuisinières électriques indépendants', 'Cuisinière'),
    ('Range cooker', 'Cuisinière'),
    ('Slide-in range', 'Cuisinière'),
    ('Cuis.elec.60x60 4qlight mfcatalyse blanc', 'Cuisinière'),
    ('Cuisin.3gaz1elec mfcata 67l a-20 blan', 'Cuisinière'),
    ('Cuisson --', 'Cuisinière'),
    ('CS MIXTE FOUR PYRO. --', 'Cuisinière'),
    ('Centre de cuisson a gaz', 'Cuisinière'),
    ('FOURS POSABLES GAZ', 'Cuisinière'),
    # Four
    ('Electric built-in oven', 'Four'),
    ('FEE PYRO CHAL TOURN --', 'Four'),
    ('Four encastrable', 'Four'),
    # Plaque (hob avant oven)
    ('TABLE A INDUCTION --', 'Plaque'),
    ('TABLE GAZ 4FEUX', 'Plaque'),
    ('TABLE DE CUISSON', 'Plaque'),
    ('Tables / plaques gaz', 'Plaque'),
    ('Plaque de Cuisson Induction', 'Plaque'),
    ('Foyer électrique', 'Plaque'),
    ('Taque électrique', 'Plaque'),
    ('Electric cooktop', 'Plaque'),
    ('Induction hob, oven control', 'Plaque'),
    # Hotte et kit de recyclage
    ('Hotte encastrable', 'Hotte'),
    ('hot.-cheminées en appui mural', 'Hotte'),
    ('Cheminées', 'Hotte'),
    ('Flat hood', 'Hotte'),
    ('SET DE RECYCLAGE HOTTE ILOT', 'Kit de recyclage'),
    ('Kit de recyclage CleanAir', 'Kit de recyclage'),
    # Lavage
    ('Lave-linge séchant', 'Lavante-séchante'),
    ('Machine a laver-Sech', 'Lavante-séchante'),
    ('Washing Machine-Drye', 'Lavante-séchante'),
    ('Washer dryer', 'Lavante-séchante'),
    ('LAVANTE-SECHANTE --', 'Lavante-séchante'),
    ('Lave-linge hublot', 'Lave-linge'),
    ('Machine a laver', 'Lave-linge'),
    ('Washing Machine', 'Lave-linge'),
    ('FRONT LOADER', 'Lave-linge'),
    ('EuroWasher', 'Lave-linge'),
    ('LLPOSE/L/T ESSOR.VAR --', 'Lave-linge'),
    ('LL POSE/L TOP --', 'Lave-linge'),
    ('Seche-linge Front a Evac.', 'Sèche-linge'),
    ('Tumble Dryer', 'Sèche-linge'),
    ('SL FRONTAL CONDENS. --', 'Sèche-linge'),
    ('Sechoir a Linge', 'Sèche-linge'),
    ('Lave-vaisselle intégrable', 'Lave-vaisselle'),
    ('Lave-vaiss. 60 cm enc./sous plan trav.', 'Lave-vaisselle'),
    ('Lava Vaisselle', 'Lave-vaisselle'),
    ('Dishwashers 60 cm built-in/built-under', 'Lave-vaisselle'),
    ('LV60 TT INT 14CVTS 44DB 6PG 5T AAA', 'Lave-vaisselle'),
    ('LV ENCAST/INT. 60CM --', 'Lave-vaisselle'),
    # Divers
    ('Aspirateur-Traineau', 'Aspirateur'),
    ('ASPI SANS SAC', 'Aspirateur'),
    ('Machine a espresso entierement automat.', 'Machine à café'),
    ('MACHINE A CAFE ENCASTRABLE 45CM', 'Machine à café'),
    ('Cafetiere automatique integrable', 'Machine à café'),
    ('Fully automatic coffee machine', 'Machine à café'),
    ('CHAUFFE EAU', 'Chauffe-eau'),
    ('RADIATEUR --', 'Chauffage'),
    # Rien : accessoire, couleur « café », référence en guise de désignation
    ('Accessoire', ''),
    ('COMBI NO-FROST 287L A+ 60CM VERRE CAFE', 'Réfrigérateur'),
    ('ESPRESSO SILVER', 'Machine à café'),
    ('GS60BISM', ''),
    ('LVL9E2XZ', ''),
    ('', ''),
    (None, ''),
]


@pytest.mark.parametrize('designation,type_attendu', _DESIGNATIONS_TYPES)
def test_type_depuis_designation(designation, type_attendu):
    assert type_depuis_designation(designation) == type_attendu


def test_prix_emg():
    assert prix_emg({'PublicPrice': 100.0}, 3).vente == 134.0          # Electrolux : −33 % × 2
    p = prix_emg({'DiscountPrice': 10.0, 'PublicPrice': 12.0}, 2)
    assert (p.achat_ht, p.vente) == (10.0, 20.0) and p.alerte
    assert prix_emg({}, 2).vente is None
    assert prix_emg({'DiscountPrice': 14.784}, 17).vente == 29.6          # arrondi au dixième


def test_code_et_libelle():
    from src.utils.agora.codes import REGLES_PAR_DEFAUT as R
    assert code_emg_propose('140005565027', 3, R) == 'EL140005565027'
    assert code_emg_propose('481011015524', 2, R) == '481011015524'
    assert code_emg_propose('123', 10, R) is None
    assert code_emg_propose('C00866459', 17, R) == 'SCS866459'      # C00 + 6 chiffres : SCS, même chez Beko
    assert code_emg_propose('00611323', 4, R) == 'GAU611323'        # BSH : sans le 00 de tête
    assert code_emg_propose('11051894', 4, R) == 'GAU11051894'
    assert code_emg_propose('0078216', 5, R) == 'MIE0078216'
    assert libelle_piece('panneau,blanc') == 'Panneau'
    assert libelle_piece('POMPE DE VIDANGE') == 'Pompe de vidange'
    assert libelle_piece('Serrure electro-ma. 0437 220/240') == 'Serrure'
    assert libelle_piece('Relais zbt1114cy\\jiaxipera') == 'Relais'
    assert libelle_piece('Plafonnier+led pcb gw') == 'Plafonnier + led pcb gw'


class _Transport:
    def __init__(self, *reponses):
        self.reponses, self.urls = list(reponses), []

    def __call__(self, url, cle):
        self.urls.append(url)
        return self.reponses.pop(0)


def test_client_cache_et_quota(base):
    t = _Transport((200, json.dumps([{'TechnicalReference': 'A'}]).encode()), (404, b''), (200, b'[]'))
    c = ClientAgora(base, cle='x', transport=t, quota=2)
    r = c.appareils(2, '481010000003')
    assert not r.depuis_cache and r.donnees == [{'TechnicalReference': 'A'}]
    assert t.urls[0].endswith('getsparepartusecases/2/481010000003/250/English')
    assert c.appareils(2, '4810-1000 0003').depuis_cache          # même clé, pas d'appel
    assert c.restants(APPAREILS) == 1 and c.restants(INFO) == 2
    assert c.info(2, 'X').absente                                  # 404 : gardé en cache
    assert c.appareils(2, 'AUTRE').absente                         # 2e appel du service
    with pytest.raises(QuotaEpuise):
        c.appareils(2, 'ENCORE')
    assert len(t.urls) == 3


def _enveloppe(donnees, statut='S', erreur=None):
    return json.dumps({'ResponseStatus': statut, 'IsValid': statut == 'S', 'ResponseMessage': None,
                       'ResponseErrorMessage': erreur, 'ResponseData': donnees}).encode()


def test_client_enveloppe(base):
    t = _Transport((200, _enveloppe({'PartRef': 'R1', 'DiscountPrice': 5.0})),
                   (200, _enveloppe(None, 'E', 'Daily call limit exceeded')),
                   (200, _enveloppe(None, 'E', 'Unknown manufacturer')))
    c = ClientAgora(base, cle='x', transport=t)
    assert c.info(2, 'R1').donnees == {'PartRef': 'R1', 'DiscountPrice': 5.0}
    with pytest.raises(QuotaEpuise):
        c.appareils(2, 'R1')
    assert c.restants(APPAREILS) == 0
    with pytest.raises(ErreurAgora):
        c.info(99, 'R2')
    assert not c.en_cache(INFO, 99, 'R2') and not c.en_cache(APPAREILS, 2, 'R1')


def test_piece_trop_volumineuse(base):
    from src.utils.agora.client import PieceTropVolumineuse
    t = _Transport((500, _enveloppe(None, 'E', 'One or more errors occurred.')))
    c = ClientAgora(base, cle='x', transport=t)
    with pytest.raises(PieceTropVolumineuse):
        c.appareils(4, '00611323')
    assert c.restants(APPAREILS) == 9                               # l'échec compte (support Agora)
    with pytest.raises(PieceTropVolumineuse, match='pas de nouvel appel'):
        c.appareils(4, '00 611 323')                                 # même pièce : refusé sans appel
    assert len(t.urls) == 1 and c.restants(APPAREILS) == 9


def test_info_en_cache(base):
    t = _Transport((200, _enveloppe({'PartRef': 'C00866459', 'DiscountPrice': 14.784})))
    ClientAgora(base, cle='x', transport=t).info(17, 'C00866459')
    assert base.info_en_cache('c00866459') == (17, {'PartRef': 'C00866459', 'DiscountPrice': 14.784})
    assert base.info_en_cache('AUTRE') is None


def test_client_refus_non_mis_en_cache(base):
    t = _Transport((403, b'quota'), (500, b''))
    c = ClientAgora(base, cle='x', transport=t)
    with pytest.raises(QuotaEpuise):
        c.appareils(2, 'R1')
    assert c.restants(APPAREILS) == 0 and not c.en_cache(APPAREILS, 2, 'R1')
    with pytest.raises(ErreurAgora):
        c.info(2, 'R1')
    assert not c.en_cache(INFO, 2, 'R1')


# --- Fiche PrestaShop / Cogilog -----------------------------------------------------

from datetime import date  # noqa: E402

from src.utils.agora.fiche import (CategoriesSite, FicheSite, ajouter_aux_fichiers_du_jour,  # noqa: E402
                                   fabricant_site)


def test_fabricant_site():
    assert fabricant_site('SCS866459') == 'Indesit Ariston Scholtès Hotpoint'
    assert fabricant_site('481011015524') == ''           # sans préfixe : plus de Whirlpool d'office
    assert fabricant_site('C00866459') == ''
    assert fabricant_site('C00866459', 2) == 'Whirlpool Laden Ignis Bauknecht'
    assert fabricant_site('EL140005565027').startswith('Electrolux')
    assert fabricant_site('SCS866459', 17) == 'Beko'


def test_categorie_proposee(tmp_path):
    chemin = tmp_path / 'categories_site.json'
    chemin.write_text(json.dumps({
        'categories': ['Relais - Réfrigérateur', 'Divers - Réfrigérateur', 'Pompe de vidange - Lave-linge'],
        'par_libelle_type': {'relais|refrigerateur': 'Relais - Réfrigérateur'}}), encoding='utf-8')
    c = CategoriesSite(str(chemin))
    assert c.proposer('Relais', 'Réfrigérateur') == 'Relais - Réfrigérateur'
    assert c.proposer('Pompe', 'Lave-linge') == 'Pompe de vidange - Lave-linge'
    assert c.proposer('Joint', 'Réfrigérateur') == 'Divers - Réfrigérateur'
    assert c.proposer('Joint', 'Four') == ''


def test_fichiers_du_jour(tmp_path):
    f = FicheSite(code='SCS866459', nom='Relais pour réfrigérateur Beko - C00866459', libelle='Relais',
                  reference='C00866459', prix_ttc=29.57, categorie='Divers - Réfrigérateur',
                  fabricant='Beko', description='<h2>…</h2>')
    jour = date(2026, 11, 26)
    r = ajouter_aux_fichiers_du_jour(f, str(tmp_path), jour)
    f.prix_ttc = 31.0
    r = ajouter_aux_fichiers_du_jour(f, str(tmp_path), jour)                 # remplace sa ligne
    assert r['fiches'] == 1
    cogilog = (tmp_path / 'fiches_cogilog_20261126.csv').read_bytes().decode('cp1252').splitlines()
    assert cogilog[0] == 'Code;Libellé;Site web1;Internet HT;Internet TTC;Photo;Famille;Code EAN'
    assert cogilog[1] == 'SCS866459;RELAIS C00866459;PrestaShop;25,833333;31,00;pam;Apieces;'
    presta = (tmp_path / 'fiches_prestashop_20261126.csv').read_text(encoding='utf-8').splitlines()
    assert presta[1].startswith('0;Relais pour réfrigérateur Beko - C00866459;Divers - Réfrigérateur;25.833333;1;SCS866459')
    assert FicheSite(code='', nom='', libelle='', reference='X', prix_ttc=None).manques()[:3] == [
        'code produit', 'nom', 'prix']


def test_regles_codes_fichier(tmp_path):
    from src.utils.agora.codes import RegleCode, charger_regles, code_produit, enregistrer_regles
    chemin = str(tmp_path / 'regles_codes.json')
    assert len(charger_regles(chemin)) == 8                          # défauts sans fichier
    enregistrer_regles([RegleCode('Test', 'TT', [3], '14*')], chemin)
    regles = charger_regles(chemin)
    assert code_produit('140005565027', 3, regles) == 'TT140005565027'
    assert code_produit('2262143023', 3, regles) is None


def test_fiches_site_liees(tmp_path):
    """Fiche du site choisie à la main : retenue par environnement, pour la référence et
    le code (clés normalisées), la plus récente d'abord ; oubliée si elle disparaît."""
    base = BaseAgora(str(tmp_path / 'agora.db'))
    base.lier_fiche_site('production', ['AA2294EZ', 's136-aa2294ez', ''], 18056, 'NOTS136AA2294EZ')
    assert base.fiches_site_liees('production', ['aa2294ez']) == [18056]
    assert base.fiches_site_liees('production', ['S136AA2294EZ', 'AUTRE']) == [18056]
    assert base.fiches_site_liees('dev', ['AA2294EZ']) == []          # n° propres à chaque site
    assert base.fiches_site_liees('production', []) == []
    base.lier_fiche_site('production', ['AA2294EZ'], 20000, 'X')       # nouvelle fiche pour la réf.
    assert base.fiches_site_liees('production', ['AA2294EZ', 'S136AA2294EZ']) == [20000, 18056]
    base.oublier_fiche_site('production', 18056)
    assert base.fiches_site_liees('production', ['S136AA2294EZ']) == []
