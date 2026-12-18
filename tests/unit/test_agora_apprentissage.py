"""Correspondances MySpace apprises par vote (src/utils/agora/apprentissage.py) :
désignation → type, marque MySpace → marque de l'outil, règles en repli."""

import sqlite3

import pytest

from src.utils.agora.apprentissage import (IMPOSEE, REGLE, VOTE, Correspondances, Vote,
                                           apprendre, apprendre_depuis_base, cle_designation,
                                           dernier_apprentissage)
from src.utils.agora.conversion import type_impose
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


def test_type_impose_cuisiniere_encastrable():
    for d in ('Cuisinière électrique encastrable', 'CUISINIERE ENCASTRAB', 'Cuisiniere encastr.',
              'Built-in cooker', 'Built-in/built-under cooker/oven'):
        assert type_impose(d) == 'Cuisinière', d
    for d in ('Cuisinière électrique indépendant', 'Four encastrable', 'Lave-linge', ''):
        assert type_impose(d) == '', d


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


def test_type_imposee_puis_vote_puis_regle(base):
    apprendre(base, APPAREILS)
    c = Correspondances(base, part_min=0.9, appareils_min=3)
    # Le vote dit Four (5 sur 5), la décision de l'utilisateur l'emporte
    assert c.vote_type('Cuisinière électrique encastrable').valeur == 'Four'
    assert c.type_appareil('Cuisinière électrique encastrable') == ('Cuisinière', IMPOSEE)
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
