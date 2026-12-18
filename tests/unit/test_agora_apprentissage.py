"""Correspondances MySpace apprises par vote (src/utils/agora/apprentissage.py) :
désignation → type, marque MySpace → marque de l'outil, règles en repli."""

import sqlite3

import pytest

from src.utils.agora.apprentissage import (REGLE, VOTE, Correspondances, Vote,
                                           apprendre, apprendre_depuis_base, cle_designation,
                                           dernier_apprentissage)
from src.utils.agora.myspace import charger_fichiers
from src.utils.agora.stockage import BaseAgora


def _produit(tech, com, marque, designation):
    return f"{tech:<18}{com:<18}{'5':<4}{marque:<48}FR{designation:<40}"


PRODUITS = [
    # 5 lave-linge séchants, 5 cuisinières encastrables, 1 désignation partagée
    *[_produit(f'LS{i}', f'COM-LS{i}', 'for Ikea from Whirlpool', 'Lave-linge séchant') for i in range(5)],
    *[_produit(f'CE{i}', '', 'HOTPOINT', 'Cuisinière électrique encastrable') for i in range(5)],
    *[_produit(f'PA{i}', '', 'Bosch', 'Divers froid') for i in range(4)],
    _produit('DEUX', '', 'Bosch', 'Désignation à deux'),
    # Agora mêle posables et encastrées sous « Cuisinière verticale » : ici 3 Four
    *[_produit(f'CV{i}', '', 'BALAY', 'Cuisinière verticale') for i in range(3)],
    _produit('', 'SEULE-COM', 'ARISTON', 'Four a Microondes'),
    # Même réf. technique : la ligne avec une marque l'emporte
    _produit('DOUBLE', '', '', 'Sans marque'),
    _produit('DOUBLE', '', 'Bosch', 'Lave-vaisselle'),
]


@pytest.fixture
def base(tmp_path):
    b = BaseAgora(str(tmp_path / 'agora.db'))
    chemin = tmp_path / 'Products_2.txt'
    chemin.write_bytes('\r\n'.join(PRODUITS).encode('latin-1'))
    charger_fichiers(b, [('Products', 2, str(chemin))])
    return b


APPAREILS = [
    *[('Lavante-séchante', 'Ikea', f'LS{i}', '') for i in range(5)],
    *[('Four', 'Hotpoint-Ariston', f'CE{i}', '') for i in range(5)],
    # 3 Réfrigérateur, 1 Congélateur : 75 % < 90 %, pas de vote net
    ('Réfrigérateur', 'Bosch', 'PA0', ''), ('Réfrigérateur', 'Bosch', 'PA1', ''),
    ('Réfrigérateur', 'Bosch', 'PA2', ''), ('Congélateur', 'Siemens', 'PA3', ''),
    ('Plaque', 'Bosch', 'DEUX', ''),
    *[('Four', 'Balay', f'CV{i}', '') for i in range(3)],
    ('Micro-ondes', 'Hotpoint-Ariston', 'inconnue', 'seule com'),   # rapproché par la réf. com.
    ('Lave-vaisselle', 'Bosch', 'DOUBLE', ''),
    ('', '', 'LS0', ''),                        # sans type ni marque : ne vote pas
    ('Four', 'Brandt', 'ABSENTE', ''),          # hors référentiel
]


def _table(base, table):
    with base.connexion() as c:
        return {r[0]: r[1:] for r in c.execute(f"SELECT * FROM {table}")}


def test_cle_designation():
    assert cle_designation("  COMBINÉ   Réfrigérateur ") == 'combine refrigerateur'
    assert cle_designation(None) == ''


def test_apprendre_compte_les_voix(base):
    bilan = apprendre(base, APPAREILS)
    assert (bilan.appareils, bilan.rapproches) == (len(APPAREILS), len(APPAREILS) - 2)
    types = _table(base, 'myspace_vote_types')
    assert types['lave-linge sechant'][:4] == ('Lave-linge séchant', 'Lavante-séchante', 1.0, 5)
    assert types['cuisiniere electrique encastrable'][1:4] == ('Four', 1.0, 5)
    assert types['divers froid'][1:4] == ('Réfrigérateur', 0.75, 4)
    assert types['four a microondes'][1] == 'Micro-ondes'
    assert types['lave-vaisselle'][1] == 'Lave-vaisselle'       # ligne avec marque préférée
    assert 'sans marque' not in types
    marques = _table(base, 'myspace_vote_marques')
    assert marques['forikeafromwhirlpool'][:4] == ('for Ikea from Whirlpool', 'Ikea', 1.0, 5)
    assert marques['bosch'][1:4] == ('Bosch', 5 / 6, 6)
    assert (bilan.designations, bilan.marques) == (len(types), len(marques))


def test_recalcul_remplace(base):
    apprendre(base, APPAREILS)
    apprendre(base, [('Lave-linge', 'Whirlpool', 'LS0', '')])
    assert list(_table(base, 'myspace_vote_types')) == ['lave-linge sechant']
    assert list(_table(base, 'myspace_vote_marques')) == ['forikeafromwhirlpool']


def test_seuils_a_la_lecture(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    assert c.vote_type('LAVE-LINGE SÉCHANT') == Vote('Lavante-séchante', 1.0, 5)
    assert c.vote_type('Divers froid') is None                  # 75 %
    assert c.vote_type('Désignation à deux') is None            # 1 appareil
    assert c.vote_marque('Bosch') is None                       # 5/6 = 83 %
    assert Correspondances(base, part_min=0.7, appareils_min=1).vote_type('Divers froid').valeur == 'Réfrigérateur'
    assert Correspondances(base, part_min=0.9, appareils_min=6).vote_type('Lave-linge séchant') is None


def test_type_vote_puis_regle(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    # Le vote (3 Four) l'emporte sur la règle (« cuisiniere » → Cuisinière)
    assert c.type_appareil('Cuisinière verticale') == ('Four', VOTE)
    assert Correspondances(base, part_min=0.9, appareils_min=4).type_appareil(
        'Cuisinière verticale') == ('Cuisinière', REGLE)
    # Vote et règle d'accord : un four encastrable
    assert c.type_appareil('Cuisinière électrique encastrable') == ('Four', VOTE)
    assert c.type_appareil('Lave-linge séchant') == ('Lavante-séchante', VOTE)
    assert c.type_appareil('Plaque de cuisson induction') == ('Plaque', REGLE)
    assert c.type_appareil('XYZ123') == ('', '')


def test_marque_vote_puis_regle(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    connues = {'bosch': 'Bosch', 'hotpointariston': 'Hotpoint-Ariston', 'altus': 'Altus'}
    assert c.marque_appareil('for Ikea from Whirlpool', '', connues) == ('Ikea', VOTE)
    assert c.marque_appareil('HOTPOINT', '', connues) == ('Hotpoint-Ariston', VOTE)
    assert c.marque_appareil('Bosch', '', connues) == ('Bosch', REGLE)
    assert c.marque_appareil('Autres marques', 'Kg1840 ALTUs', connues) == ('Altus', REGLE)
    assert c.marque_appareil('Autres marques', 'Divers', connues) == ('', '')


def test_sans_apprentissage(tmp_path):
    b = BaseAgora(str(tmp_path / 'vide.db'))
    assert dernier_apprentissage(b) == ('', None)
    c = Correspondances(b, part_min=0.9, appareils_min=3)
    assert c.type_appareil('Lave-linge séchant') == ('Lavante-séchante', REGLE)
    # Référentiel produits jamais chargé : tables vides, pas d'erreur
    bilan = apprendre(b, APPAREILS)
    assert (bilan.rapproches, bilan.designations, bilan.marques) == (0, 0, 0)
    assert dernier_apprentissage(b)[1] == bilan


def _appareils_db(tmp_path):
    chemin = str(tmp_path / 'appareils.db')
    c = sqlite3.connect(chemin)
    c.execute("CREATE TABLE appareils (id INTEGER PRIMARY KEY, type TEXT, manufacturer TEXT, "
              "ref_modele TEXT, commercial_ref TEXT)")
    c.executemany("INSERT INTO appareils (type, manufacturer, ref_modele, commercial_ref) "
                  "VALUES (?, ?, ?, ?)", APPAREILS + [(None, None, None, None)])
    c.commit()
    c.close()
    return chemin


def test_apprendre_depuis_base(tmp_path, base):
    etapes = []
    bilan = apprendre_depuis_base(base, _appareils_db(tmp_path), etapes.append)
    assert bilan.appareils == len(APPAREILS) + 1
    assert bilan.rapproches == len(APPAREILS) - 2
    assert etapes[0] == "Lecture des appareils…"
    date, lu = dernier_apprentissage(base)
    assert len(date) == 10 and lu == bilan


def test_thread_reapprendre_sans_fichiers(tmp_path, base):
    """Bouton « Réapprendre » : le thread de chargement sans fichiers n'apprend que."""
    from src.ui.agora_import import ChargementMySpace
    t = ChargementMySpace(base, [], chemin_appareils=_appareils_db(tmp_path))
    recu = []
    t.termine.connect(lambda comptes, erreur: recu.append((comptes, erreur)))
    t.run()
    assert recu == [({}, '')] and t.erreur_apprentissage == ''
    assert dernier_apprentissage(base)[1].designations > 0


def test_thread_apprentissage_manque_non_bloquant(tmp_path, base):
    from src.ui.agora_import import ChargementMySpace
    t = ChargementMySpace(base, [], chemin_appareils=str(tmp_path / 'absente.db'))
    recu = []
    t.termine.connect(lambda comptes, erreur: recu.append((comptes, erreur)))
    t.run()
    assert recu == [({}, '')] and t.erreur_apprentissage


# --- Import Agora sur les correspondances apprises (lot 3) ----------------------------------

from types import SimpleNamespace

from src.utils.agora.conversion import lignes_appareils

CONNUES = {'bosch': 'Bosch', 'hotpointariston': 'Hotpoint-Ariston', 'ikea': 'Ikea'}
REFERENTIEL = {
    ('LS0', ''): ('for Ikea from Whirlpool', 'Lave-linge séchant'),
    ('CV0', ''): ('BALAY', 'Cuisinière verticale'),
    ('PI0', ''): ('Bosch', 'Plaque de cuisson induction'),
    ('INC', ''): ('', ''),
}


def _cas(*refs, description=''):
    return [{'TechnicalReference': r, 'CommercialReference': '', 'Description': description}
            for r in refs]


def _lignes(cas, correspondances=None):
    res = lignes_appareils(cas, lambda couples: {c: REFERENTIEL[c] for c in couples if c in REFERENTIEL},
                           CONNUES, correspondances)
    return {l[0]: (l[2], l[3]) for l in res.lignes}, res


def test_import_vote_prioritaire(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    avec, res = _lignes(_cas('LS0', 'CV0'), c)
    sans, _ = _lignes(_cas('LS0', 'CV0'))
    # Le vote l'emporte sur les règles (« Lave-linge séchant » → type de la base, Ikea)
    assert avec['LS0'] == ('Ikea', 'Lavante-séchante')
    assert avec['CV0'] == ('Balay', 'Four')         # « BALAY » appris sur 3 appareils Balay
    assert sans['CV0'][1] == 'Cuisinière'           # règle seule
    assert (res.sans_marque, res.sans_type) == (0, 0)


def test_import_repli_sur_les_regles(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    avec, _ = _lignes(_cas('PI0', 'INC', description='Cuisiniere électrique'), c)
    # Pas de vote pour « Plaque de cuisson induction » : règle de désignation, marque canonique
    assert avec['PI0'] == ('Bosch', 'Plaque')
    # Désignation inconnue : type tiré de la description du cas d'usage, comme avant
    assert avec['INC'] == ('', 'Cuisinière')


def test_import_tables_de_vote_vides(tmp_path):
    vide = Correspondances(BaseAgora(str(tmp_path / 'vide.db')), part_min=0.9, appareils_min=3)
    cas = _cas('LS0', 'CV0', 'PI0', 'INC', description='Four')
    assert _lignes(cas, vide)[0] == _lignes(cas)[0]


def test_fenetre_charge_les_correspondances_une_fois(base, monkeypatch):
    import src.ui.agora_import as module
    lus = []

    class Compte(Correspondances):
        def __init__(self, b):
            lus.append(b)
            super().__init__(b, part_min=0.9, appareils_min=3)

    monkeypatch.setattr(module, 'Correspondances', Compte)
    fenetre = SimpleNamespace(base=base, _correspondances=None)
    premiere = module.SaisieAgora._correspondances_apprises(fenetre)
    assert module.SaisieAgora._correspondances_apprises(fenetre) is premiere
    assert len(lus) == 1


def test_fenetre_correspondances_illisibles(monkeypatch):
    import src.ui.agora_import as module

    def casse(_b):
        raise RuntimeError("base verrouillée")

    monkeypatch.setattr(module, 'Correspondances', casse)
    fenetre = SimpleNamespace(base=None, _correspondances=None)
    assert module.SaisieAgora._correspondances_apprises(fenetre) is None
