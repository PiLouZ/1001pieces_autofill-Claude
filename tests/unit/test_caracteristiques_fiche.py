"""Caractéristiques d'une fiche du site : lecture, comparaison, écriture (sans réseau) et
carte « Caractéristiques » de la fiche PrestaShop et Cogilog (faux site)."""

import json
import xml.etree.ElementTree as ET

import pytest

from src.utils.agora.fiche import FicheSite
from src.utils.prestashop import caracteristiques as carac
from src.utils.prestashop.client import ClientPrestaShop
from src.utils.prestashop.site import ProduitSite, Referentiels, SitePrestaShop, comparer

_NOMS = {42: "Type de pièce", 47: "Type d'appareil", 11: "Type de carte", 39: "Puissance", 40: "Tension",
         45: "Type de pompe", 46: "Vue éclatée", 48: "Marque"}
# (id, caractéristique, texte, libre)
_VALEURS = [(366, 42, 'Relais', 0), (12, 42, 'Pompe', 0), (13, 42, 'Joint', 0), (14, 42, 'Joint', 1),
            (3596, 47, 'Réfrigérateur', 0), (3597, 47, 'Lave-linge', 0), (18, 11, 'Carte de puissance', 0),
            (1000, 39, '1000 W', 0), (1100, 39, '1100 W', 0), (231, 40, '230 V', 1), (232, 40, '230 V', 1),
            (451, 45, 'Vidange', 0), (900, 46, 'HK602X', 1), (481, 48, 'Bosch', 0), (482, 48, 'Neff', 0),
            (483, 48, 'Essentiel B', 0), (484, 48, 'Rosières', 0), (485, 48, 'Siemens', 0),
            (71, 25, 'Led', 0)]


def _produit_xml(liens):
    return ('<prestashop><product><id>7</id><name><language id="1">N</language></name><associations>'
            '<categories><category><id>2</id></category></categories><product_features>'
            + ''.join(f'<product_feature><id>{c}</id><id_feature_value>{v}</id_feature_value></product_feature>'
                      for c, v in liens)
            + '</product_features></associations></product></prestashop>').encode()


class _Transport:
    def __init__(self, liens=(), peut_creer=False):
        self.liens, self.peut_creer, self.ecrits = list(liens), peut_creer, []

    def __call__(self, methode, url, entetes, corps):
        chemin = url.split('/api/', 1)[1]
        if methode != 'GET':
            self.ecrits.append((methode, chemin.split('?')[0], corps.decode()))
            nom = 'product_feature_value' if 'feature' in chemin else 'product'
            return 201, json.dumps({nom: {'id': 5000}}).encode()
        if chemin.startswith('product_features'):
            return 200, json.dumps({'product_features': [{'id': i, 'name': n} for i, n in _NOMS.items()]}).encode()
        if chemin.startswith('product_feature_values'):
            return 200, json.dumps({'product_feature_values': [
                {'id': i, 'id_feature': str(c), 'value': t, 'custom': str(libre)} for i, c, t, libre in _VALEURS]}).encode()
        if chemin.startswith('products/7'):
            if 'JSON' in url:
                return 200, json.dumps({'product': {'id': 7, 'associations': {'product_features': [
                    {'id': str(c), 'id_feature_value': str(v)} for c, v in self.liens]}}}).encode()
            return 200, _produit_xml(self.liens)
        if chemin == '':
            droit = 'true' if self.peut_creer else 'false'
            return 200, (f'<prestashop><api><product_features xlink:href="x" get="true" post="true"/>'
                         f'<product_feature_values xlink:href="x" get="true" put="false" post="{droit}"/>'
                         f'</api></prestashop>').encode()
        return 200, b'[]'


def _site(liens=(), peut_creer=False):
    t = _Transport(liens, peut_creer)
    return SitePrestaShop(ClientPrestaShop('https://dev.exemple.fr', 'x', t)), t


def _fiche(**caracteristiques):
    f = FicheSite(code='C1', nom='N', libelle='L', reference='R', prix_ttc=10)
    f.caracteristiques = {int(k[1:]): v for k, v in caracteristiques.items()} or None
    return f


def _liens(corps):
    return carac.liens_du_xml(ET.fromstring(corps).find('product'))


# --- Référentiel ------------------------------------------------------------------------------
def test_perimetre():
    """Règle de l'utilisateur (2026-12-23) : 39 et plus, et quatre anciennes encore utiles."""
    assert set(carac.GEREES) == set(range(39, 50)) | {11, 21, 22, 30}


def test_referentiel_lu():
    site, _t = _site()
    r = site.referentiels()
    assert r.caracteristiques[11].nom == "Type de carte"               # nom du site, pas celui de l'outil
    assert 25 not in r.caracteristiques                                # ancienne : ignorée
    assert r.types_piece == {'Relais': 366, 'Pompe': 12, 'Joint': 13}  # prédéfinie avant la libre (14)
    assert r.caracteristiques[40].choix(avec_libres=False) == []
    assert r.caracteristiques[40].choix(avec_libres=True) == ['230 V']  # doublons réunis
    assert not r.peut_creer_valeurs
    assert _site(peut_creer=True)[0].referentiels().peut_creer_valeurs


def test_meme_valeur():
    r = _site()[0].referentiels()
    assert r.valeur_connue(39, '1000w') == ('1000 W', 1000)
    assert r.valeur_connue(40, '230 V') is None                        # libre : jamais partagée
    assert carac.cle_valeur('10,5 cm') != carac.cle_valeur('105 cm')
    assert carac.cle_valeur('5 \u03bcF') == carac.cle_valeur('5 \u00b5f')


# --- Comparaison ------------------------------------------------------------------------------
def _bloc(site, liens, fiche):
    produit = {'associations': {'product_features': [{'id': c, 'id_feature_value': v} for c, v in liens]}}
    return next((b for b in comparer(produit, fiche, '', '', site.referentiels()) if b.cle == 'caracteristiques'), None)


def test_bloc_absent_si_non_lues():
    site, _t = _site()
    assert _bloc(site, [(39, 1000)], _fiche()) is None


def test_bloc_identique_malgre_l_ordre():
    site, _t = _site()
    b = _bloc(site, [(48, 481), (48, 482), (25, 71)], _fiche(c48=['Neff', 'Bosch'], c39=[]))
    assert not b.different and b.avant == 'Marque : Bosch ; Neff'      # l'ancienne (25) n'est pas montrée


def test_bloc_modifie_et_note():
    site, _t = _site(peut_creer=True)
    b = _bloc(site, [(39, 1000)], _fiche(c39=['1100 W'], c40=['240 V']))
    assert b.different and b.apres == 'Puissance : 1100 W\nTension : 240 V'
    assert 'Tension « 240 V »' in b.note and 'Puissance' not in b.note


# --- Écriture ---------------------------------------------------------------------------------
def test_mise_a_jour_garde_les_anciennes_et_les_valeurs_libres():
    site, t = _site([(25, 71), (39, 1000), (40, 232), (42, 13), (42, 12)])
    f = _fiche(c39=['1100 W'], c40=['230 V'], c42=['Joint', 'Pompe'], c47=['Lave-linge'], c48=[])
    assert site.mettre_a_jour_fiche(7, f, ['caracteristiques'], None) == ['caracteristiques']
    (methode, chemin, corps), = t.ecrits
    assert methode == 'PUT' and chemin == 'products/7'
    assert _liens(corps) == [(25, 71), (39, 1100), (40, 232), (42, 13), (42, 12), (47, 3597)]


def test_bloc_non_coche_ne_touche_a_rien():
    liens = [(39, 1000), (42, 13)]
    site, t = _site(liens)
    site.mettre_a_jour_fiche(7, _fiche(c39=[], c42=[]), ['nom'], None)
    assert _liens(t.ecrits[0][2]) == liens


def test_caracteristique_non_geree_par_la_fenetre_conservee():
    """Seules les caractéristiques présentes dans la fiche de l'outil sont remplacées."""
    site, t = _site([(39, 1000), (48, 481)])
    site.mettre_a_jour_fiche(7, _fiche(c39=[]), ['caracteristiques'], None)
    assert _liens(t.ecrits[0][2]) == [(48, 481)]


def test_valeur_creee_une_seule_fois():
    site, t = _site(peut_creer=True)
    for _ in range(2):
        site.mettre_a_jour_fiche(7, _fiche(c40=['230 V']), ['caracteristiques'], None)
    assert [m for m, *_ in t.ecrits] == ['POST', 'PUT', 'PUT']
    assert '<id_feature>40</id_feature><custom>0</custom>' in t.ecrits[0][2] and '230 V' in t.ecrits[0][2]
    assert _liens(t.ecrits[2][2]) == [(40, 5000)]


def test_valeur_inconnue_refusee_sans_le_droit():
    site, t = _site()
    with pytest.raises(ValueError, match='Tension : « 230 V »'):
        site.mettre_a_jour_fiche(7, _fiche(c40=['230 V']), ['caracteristiques'], None)
    assert t.ecrits == []


def test_type_de_piece_jamais_cree():
    site, t = _site(peut_creer=True)
    with pytest.raises(ValueError, match='Type de pièce'):
        site.mettre_a_jour_fiche(7, _fiche(c42=['Inconnu']), ['caracteristiques'], None)
    assert t.ecrits == []


def test_creation_avec_les_caracteristiques_de_la_fiche():
    site, t = _site()
    site.creer_fiche(_fiche(c42=['Relais'], c47=['Réfrigérateur'], c39=['1000W']), 157, 6, None, None)
    corps = t.ecrits[0][2]
    for c, v in ((42, 366), (47, 3596), (39, 1000)):
        assert f'<id>{c}</id><id_feature_value>{v}</id_feature_value>' in corps


def test_xml_sans_bloc_caracteristiques():
    produit = ET.fromstring('<product><id>1</id></product>')
    carac.remplacer_dans_xml(produit, [39], [(39, 1000)])
    assert carac.liens_du_xml(produit) == [(39, 1000)]


# --- Fenêtre ----------------------------------------------------------------------------------
@pytest.fixture
def ouvrir(qapp, monkeypatch):
    """ouvrir(liens, peut_creer) → (fenêtre, transport, tâches différées)."""
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    ouvertes, taches = [], []
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_lancer', lambda self, f, suite: taches.append((f, suite)))
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: '')

    def _ouvrir(liens=(), peut_creer=False, doublons=(), libelle='Relais', marques=()):
        site, t = _site(liens, peut_creer)
        fenetre = QWidget()
        fiche = FicheSite(code='C1', nom='N', libelle=libelle, reference='R1', prix_ttc=10.0,
                          categorie='Divers', description='<p>x</p>')
        d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=site, type_appareil='Réfrigérateur',
                                        marques=list(marques))
        d._garde = fenetre
        d.show()
        r = site.referentiels()
        r.categories = {'Divers': 9}
        d._site_lu((r, list(doublons)), '')
        ouvertes.append(d)
        return d, t, taches
    yield _ouvrir
    for d in ouvertes:
        d.close()


def _executer(taches):
    while taches:
        fonction, suite = taches.pop(0)
        try:
            suite(fonction(), '')
        except ConnectionError as e:
            suite(None, str(e))


_EN_LIGNE = ProduitSite(7, 'C1', True, 'N', 10.0)


def test_carte_a_la_creation(ouvrir):
    d, _t, _taches = ouvrir()
    p = d.panneau_carac
    assert d.carte_caracteristiques.isVisible()
    assert set(p.affichees()) == {39, 40, 48}                          # ni sous-type, ni vue éclatée
    f = d._relever()
    assert f.caracteristiques[42] == ['Relais'] and f.caracteristiques[47] == ['Réfrigérateur']
    d.champ_type_piece.setEditText('Pompe')
    assert 45 in p.affichees() and 11 not in p.affichees()             # le sous-type suit le type de pièce
    p.demander(46)
    assert 46 in p.affichees()


def test_carte_cachee_sans_caracteristiques(ouvrir):
    d, _t, _taches = ouvrir()
    assert d.panneau_carac.champs
    d2, _t, _taches = ouvrir()
    d2.panneau_carac.champs.clear()
    d2._preparer_caracteristiques(Referentiels())
    assert not d2.carte_caracteristiques.isVisible()


def test_plusieurs_valeurs(ouvrir):
    d, _t, _taches = ouvrir()
    champ = d.panneau_carac.champs[48]
    champ.combo.setEditText('bosch')
    champ.bouton_plus.click()
    champ.combo.setEditText('Neff')
    assert d._relever().caracteristiques[48] == ['Neff', 'Bosch']      # écriture du site
    champ.combo.setEditText('BOSCH')
    assert d._relever().caracteristiques[48] == ['Bosch']              # doublon écarté
    champ._retirer(0)
    assert champ.valeurs() == ['BOSCH'] and not champ.liste.isVisible()


def test_fiche_en_ligne_lue_puis_envoyee_a_l_identique(ouvrir):
    d, _t, taches = ouvrir([(25, 71), (39, 1000), (40, 232), (42, 13), (42, 12), (47, 3597)], doublons=[_EN_LIGNE])
    assert not d.bouton_creer.isEnabled() and d._relever().caracteristiques is None     # lecture en cours
    assert not d.panneau_carac.champs[39].isEnabled()
    _executer(taches)
    assert d.bouton_creer.isEnabled() and d.panneau_carac.champs[39].isEnabled()
    f = d._relever()
    assert f.caracteristiques[42] == ['Joint', 'Pompe'] and f.caracteristiques[47] == ['Lave-linge']
    assert f.caracteristiques[40] == ['230 V']
    assert d._verifier(f, pour_maj=True)                               # valeur libre déjà portée : acceptée
    bloc = next(b for b in d.site.comparer_fiche(7, f) if b.cle == 'caracteristiques')
    assert not bloc.different


def test_lecture_ratee_rien_n_est_envoye(ouvrir, monkeypatch):
    d, _t, taches = ouvrir([(39, 1000)], doublons=[_EN_LIGNE])

    def panne(_ident):
        raise ConnectionError('délai dépassé')
    monkeypatch.setattr(d.site, 'caracteristiques_fiche', panne)
    _executer(taches)
    assert d.bouton_creer.isEnabled() and 'délai dépassé' in d.panneau_carac.message.text()
    f = d._relever()
    assert f.caracteristiques is None
    assert all(b.cle != 'caracteristiques' for b in d.site.comparer_fiche(7, f))


def test_retour_a_une_nouvelle_fiche(ouvrir):
    d, _t, taches = ouvrir([(39, 1000), (42, 12)], doublons=[_EN_LIGNE])
    _executer(taches)
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(d.CIBLE_NOUVELLE))
    f = d._relever()
    assert f.caracteristiques[39] == [] and f.caracteristiques[47] == ['Réfrigérateur']
    assert f.caracteristiques[42] == ['Relais']                        # proposé d'après le libellé
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(7))
    _executer(taches)
    assert d._relever().caracteristiques[39] == ['1000 W']


def test_reponse_d_une_autre_fiche_ignoree(ouvrir):
    autre = ProduitSite(8, 'C2', True)
    d, _t, taches = ouvrir([(39, 1000)], doublons=[_EN_LIGNE, autre])
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(8))
    d._caracteristiques_lues(7, {39: ['1000 W']}, '')
    assert d._relever().caracteristiques is None and not d.panneau_carac.champs[39].valeurs()


def test_valeur_absente_signalee_sans_le_droit(ouvrir):
    d, _t, _taches = ouvrir()
    combo = d.panneau_carac.champs[39].combo
    combo.setEditText('1234 W')
    assert not d._verifier(d._relever())
    assert '1234 W' in d.panneau_carac.erreurs[id(combo)].text()
    combo.setEditText('1000 W')
    assert not d.panneau_carac.erreurs[id(combo)].isVisible() and d._verifier(d._relever())


def test_valeur_nouvelle_annoncee_avec_le_droit(ouvrir):
    d, _t, _taches = ouvrir(peut_creer=True)
    d.panneau_carac.champs[40].combo.setEditText('230 V')
    assert 'sera ajoutée' in d.panneau_carac._notes[40].text()
    assert d._verifier(d._relever())
    d.creer()
    from PyQt5.QtWidgets import QLabel
    textes = ' '.join(e.text() for e in d.dialogue_envoi.findChildren(QLabel))
    assert 'Tension « 230 V »' in textes
    d.dialogue_envoi.close()


def test_type_de_piece_inconnu_signale_aussi_en_mise_a_jour(ouvrir):
    d, _t, taches = ouvrir([(42, 13)], doublons=[_EN_LIGNE])
    _executer(taches)
    d.champ_type_piece.setEditText('Inconnu')
    assert not d._verifier(d._relever(), pour_maj=True)


def test_repliee_a_l_ouverture_avec_un_resume(ouvrir):
    d, _t, taches = ouvrir([(39, 1000), (48, 481), (48, 482)], doublons=[_EN_LIGNE])
    p = d.panneau_carac
    assert p.replie and not p.corps.isVisible() and p.message.isVisible() and not p.resume.isVisible()
    _executer(taches)
    assert p.resume.isVisible() and p.resume.text() == 'Marque : Bosch ; Neff · Puissance : 1000 W'
    assert d._relever().caracteristiques[39] == ['1000 W']             # repliée, elle compte quand même
    p.bouton_replier.click()
    assert p.corps.isVisible() and p.champs[39].isVisible() and not p.resume.isVisible()
    assert p.bouton_replier.text() == 'Masquer'


# --- Marques des appareils compatibles ---------------------------------------------------------
def test_marques_du_site_malgre_l_ecriture():
    r = _site()[0].referentiels()
    assert r.marques_du_site(['Essentiel-B', 'BOSCH', 'Miele', 'rosieres', 'Bosch', '海尔', '']) == (
        ['Essentiel B', 'Bosch', 'Rosières'], ['Miele', '海尔'])
    assert r.valeur_connue(39, '1000-W') is None                       # tolérance propre aux marques


def test_marques_liees():
    r = _site()[0].referentiels()
    assert r.marques_du_site(['Westinghouse']) == ([], ['Westinghouse'])        # liée absente aussi
    r.caracteristiques[48].ajouter(700, 'White-Westinghouse', False)
    assert r.marques_du_site(['Westinghouse', 'White-Westinghouse']) == (['White-Westinghouse'], [])
    r.caracteristiques[48].ajouter(701, 'Westinghouse', False)                  # ajoutée un jour : elle prime
    assert r.valeur_connue(48, 'WESTINGHOUSE') == ('Westinghouse', 701)


def test_resume_abrege():
    assert carac.abreger(list('abcd'), 3) == 'a ; b ; c ; d'
    assert carac.abreger(list('abcde'), 3) == 'a ; b ; c et 2 autres'


def test_marques_preremplies_a_la_creation(ouvrir):
    d, _t, _taches = ouvrir(marques=['Siemens', 'Essentiel-B', 'Miele', 'Bosch', 'multi-marques'])
    p = d.panneau_carac
    p.replier(False)
    f = d._relever()
    assert f.caracteristiques[48] == ['Siemens', 'Essentiel B', 'Bosch']
    assert p._notes[48].isVisible() and p._notes[48].text() == 'Absentes du site : Miele'
    assert not p.bouton_marques.isVisible()                            # rien ne manque
    assert not [c for c, _m in d._fautes_caracteristiques(d.referentiels)]    # Miele ne bloque pas l'envoi


def test_marques_absentes_jamais_creees(ouvrir):
    d, _t, _taches = ouvrir(marques=['Bosch', 'Miele'], peut_creer=True)
    assert d._relever().caracteristiques[48] == ['Bosch'] and d.panneau_carac.a_creer(48) == []


def test_sans_marque_le_champ_reste_vide(ouvrir):
    d, _t, _taches = ouvrir(marques=['multi-marques'])
    p = d.panneau_carac
    p.replier(False)
    assert d._relever().caracteristiques[48] == []
    assert not p._notes[48].isVisible() and not p.bouton_marques.isVisible()


def test_marque_retiree_pas_remise_par_une_nouvelle_lecture(ouvrir):
    d, _t, _taches = ouvrir(marques=['Bosch', 'Neff'])
    d.panneau_carac.champs[48].regler([])
    d._site_lu((d.referentiels, []), '')
    assert d._relever().caracteristiques[48] == []
    d.panneau_carac.replier(False)
    assert d.panneau_carac.bouton_marques.text() == 'Ajouter les marques manquantes (2)'


def test_fiche_en_ligne_sans_marque_completee(ouvrir):
    d, _t, taches = ouvrir([(39, 1000)], doublons=[_EN_LIGNE], marques=['Bosch', 'Neff'])
    assert not d.panneau_carac.bouton_marques.isEnabled()              # lecture en cours
    _executer(taches)
    f = d._relever()
    assert f.caracteristiques[48] == ['Bosch', 'Neff'] and f.caracteristiques[39] == ['1000 W']
    bloc = next(b for b in d.site.comparer_fiche(7, f) if b.cle == 'caracteristiques')
    assert bloc.different and 'Marque' not in bloc.avant and 'Marque : Bosch ; Neff' in bloc.apres


def test_fiche_en_ligne_avec_marque_gardee_puis_completee(ouvrir):
    d, _t, taches = ouvrir([(48, 482)], doublons=[_EN_LIGNE], marques=['Bosch', 'Neff', 'Siemens'])
    _executer(taches)
    p = d.panneau_carac
    p.replier(False)
    f = d._relever()
    assert f.caracteristiques[48] == ['Neff']
    bloc = next(b for b in d.site.comparer_fiche(7, f) if b.cle == 'caracteristiques')
    assert not bloc.different or 'Marque : Neff' in bloc.apres
    assert p.bouton_marques.isVisible() and p.bouton_marques.text() == 'Ajouter les marques manquantes (2)'
    p.bouton_marques.click()
    assert d._relever().caracteristiques[48] == ['Neff', 'Bosch', 'Siemens'] and not p.bouton_marques.isVisible()
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(d.CIBLE_NOUVELLE))
    assert d._relever().caracteristiques[48] == ['Bosch', 'Neff', 'Siemens']


# --- Valeurs écrites dans le libellé -----------------------------------------------------------
def test_libelle_preremplit_les_champs(ouvrir):
    d, _t, _taches = ouvrir(libelle='Relais 1000/1100W 250V')
    p = d.panneau_carac
    p.replier(False)
    f = d._relever()
    assert f.caracteristiques[39] == ['1000 W', '1100 W'] and f.caracteristiques[40] == []
    assert p._notes[40].isVisible() and p._notes[40].text() == 'Dans le libellé, absent du site : 250 V'
    assert not p._notes[39].isVisible()
    assert not d._fautes_caracteristiques(d.referentiels)              # 250 V ne bloque pas l'envoi


def test_valeur_du_libelle_jamais_creee_d_office(ouvrir):
    d, _t, _taches = ouvrir(libelle='Relais 1234W', peut_creer=True)
    p = d.panneau_carac
    assert d._relever().caracteristiques[39] == [] and '1234 W' in p._notes[39].text()
    p.champs[39].combo.setEditText('1234W')                            # saisie : plus « absente », mais nouvelle
    assert p._notes[39].text() == 'Nouvelle valeur : sera ajoutée à la liste du site'


def test_valeur_du_libelle_retiree_pas_remise(ouvrir):
    d, _t, taches = ouvrir([(48, 481)], doublons=[_EN_LIGNE], libelle='Relais 1000W')
    _executer(taches)
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(d.CIBLE_NOUVELLE))
    assert d._relever().caracteristiques[39] == ['1000 W']
    d.panneau_carac.champs[39].regler([])
    d._site_lu((d.referentiels, []), '')
    assert d._relever().caracteristiques[39] == []
    d._reprendre_caracteristiques(_EN_LIGNE)
    _executer(taches)
    assert d._relever().caracteristiques[39] == []


def test_fiche_en_ligne_completee_par_le_libelle(ouvrir):
    d, _t, taches = ouvrir([(48, 481)], doublons=[_EN_LIGNE], libelle='Relais 1000W')
    _executer(taches)
    f = d._relever()
    assert f.caracteristiques[39] == ['1000 W'] and f.caracteristiques[48] == ['Bosch']
    bloc = next(b for b in d.site.comparer_fiche(7, f) if b.cle == 'caracteristiques')
    assert 'Puissance' not in bloc.avant and 'Puissance : 1000 W' in bloc.apres


def test_fiche_en_ligne_garde_ses_valeurs(ouvrir):
    d, _t, taches = ouvrir([(39, 1100)], doublons=[_EN_LIGNE], libelle='Relais 1000W')
    _executer(taches)
    assert d._relever().caracteristiques[39] == ['1100 W']


def test_depliee_quand_un_champ_est_a_corriger(ouvrir):
    d, _t, _taches = ouvrir()
    assert d.panneau_carac.resume.text() == 'Aucune caractéristique renseignée'
    d.panneau_carac.champs[39].combo.setEditText('1234 W')
    assert not d._verifier(d._relever())
    assert not d.panneau_carac.replie and d.panneau_carac.champs[39].isVisible()


def test_aucune_fenetre_parasite_quand_le_site_repond(ouvrir, qapp):
    """NON-RÉGRESSION (2026-12-23) : les champs de la carte, affichés avant d'être rattachés
    à la fenêtre, s'ouvraient un instant comme de vraies fenêtres ; sur Mac, la fiche passait
    alors derrière la fenêtre principale et semblait se fermer."""
    from PyQt5.QtCore import QEvent, QObject
    from PyQt5.QtWidgets import QWidget
    parasites = []

    class _Espion(QObject):
        def eventFilter(self, objet, evenement):
            if evenement.type() == QEvent.Show and isinstance(objet, QWidget) and objet.isWindow():
                parasites.append(type(objet).__name__)
            return False
    espion = _Espion()
    qapp.installEventFilter(espion)
    try:
        d, _t, taches = ouvrir([(39, 1000)], doublons=[_EN_LIGNE])
        _executer(taches)
        d.panneau_carac.replier(False)
        d.panneau_carac.demander(46)
    finally:
        qapp.removeEventFilter(espion)
    assert 'QWidget' not in parasites and parasites.count('FicheSiteDialog') == 1


# --- Affichée complète, en une fois ------------------------------------------------------------
@pytest.fixture
def preparer(qapp, monkeypatch):
    """preparer(liens) → (fiche non affichée, tâches) : lecture du site en attente."""
    from PyQt5.QtWidgets import QApplication, QWidget
    from src.ui import agora_fiche
    ouvertes, taches = [], []
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_lancer', lambda self, f, suite: taches.append((f, suite)))
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_base_agora', lambda self: None)
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: '')

    def _preparer(liens=()):
        site, t = _site(liens)
        monkeypatch.setattr(site, 'produits_existants', lambda *a, **k: [_EN_LIGNE])
        monkeypatch.setattr(site, '_reglages_recents', dict)
        fenetre = QWidget()
        fiche = FicheSite(code='', nom='N', libelle='Relais', reference='R1', prix_ttc=None)
        d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=site)
        d._garde = fenetre
        ouvertes.append(d)
        d.montrer_une_fois_lue()
        return d, taches
    yield _preparer
    for d in ouvertes:
        d._fin_attente()
        d.close()
    assert QApplication.overrideCursor() is None                       # curseur d'attente toujours rendu


def test_affichee_une_fois_complete(preparer):
    """NON-RÉGRESSION (2026-12-23) : la fiche s'affichait vide puis se remplissait en deux
    temps ; elle s'ouvre maintenant avec tout, caractéristiques de la fiche en ligne comprises."""
    d, taches = preparer([(39, 1000), (42, 13)])
    assert not d.isVisible() and d.attend_le_site
    fonction, suite = taches.pop()
    suite(fonction(), '')
    assert d.isVisible() and not d.attend_le_site and taches == []     # aucune 2e lecture
    assert d.bouton_creer.isEnabled() and d.champ_code.text() == 'C1'
    assert d._relever().caracteristiques[39] == ['1000 W'] and d.champ_type_piece.currentText() == 'Joint'


def test_site_lent_ou_injoignable(preparer):
    d, taches = preparer()
    d._fin_attente()                                                   # délai dépassé
    assert d.isVisible()
    taches.pop()[1](None, 'délai dépassé')
    assert 'injoignable' in d.etat_site.text() and d.isVisible()
    d2, taches = preparer()
    taches.pop()[1](None, 'panne')                                     # erreur immédiate
    assert d2.isVisible() and 'injoignable' in d2.etat_site.text()


def test_caracteristiques_illisibles_d_avance(preparer, monkeypatch):
    d, taches = preparer([(39, 1000)])

    def panne(_ident):
        raise ConnectionError('coupure')
    monkeypatch.setattr(d.site, 'caracteristiques_fiche', panne)
    fonction, suite = taches.pop()
    suite(fonction(), '')
    assert d.isVisible() and len(taches) == 1                          # relues au choix de la fiche
    _executer(taches)
    assert 'coupure' in d.panneau_carac.message.text() and d._relever().caracteristiques is None


def test_deuxieme_clic_pendant_la_lecture(preparer):
    from src.ui.agora_fiche import ouvrir_fiche_site
    d, _taches = preparer()
    d._garde._fiche_en_attente = d
    assert ouvrir_fiche_site(d._garde) is d
