"""
Tests : méta title raccourci selon la valeur des mots (audit SEO + SEA 2026-12-11)

Avant, le libellé était coupé depuis la fin : il perdait le mot qui distingue la
pièce (« Electrovanne de régénération » → « Electrovanne », 120 px laissés vides)
et gardait les cotes, tensions et codes usine en sacrifiant les marques. Le
libellé est désormais découpé en blocs valorisés (src/utils/decoupe_libelle.py)
et le title retenu est l'assemblage qui tient et vaut le plus. Cas tirés des
fiches réelles.
"""

import pytest

from src.utils import decoupe_libelle
from src.utils.decoupe_libelle import decouper
from src.utils.largeur_texte import largeur_px, largeurs_px
from src.utils.seo_generator import SEOGenerator

AVEC_POUR = "{reference} {description} pour {type_appareil} {fabricants}"
SANS_POUR = "{reference} {description} {type_appareil} {fabricants}"


@pytest.fixture
def gen():
    return SEOGenerator()


def _title(gen, monkeypatch, gabarit, reference, description, type_appareil, fabricants):
    monkeypatch.setattr(gen, "_choose_title_template", lambda *a: gabarit)
    r = gen.generate_meta_title(reference=reference, description=description,
                                type_appareil=type_appareil, fabricants=fabricants)
    assert largeur_px(r['title'], 20) <= SEOGenerator.TITLE_MAX_PX
    return r['title']


# ── Le mot qui distingue la pièce est gardé ──

def test_de_retire_pour_garder_le_qualificatif(gen, monkeypatch):
    """Décision client 2026-12-11 : « de » peut partir pour garder un qualificatif
    (avec lui : 616 px, trop large)."""
    t = _title(gen, monkeypatch, SANS_POUR, "480140102391", "Electrovanne de régénération",
               "Lave-vaisselle", ["Whirlpool", "Bauknecht", "Indesit"])
    assert t == "480140102391 Electrovanne régénération lave-vaisselle Whirlpool"


def test_de_jamais_retire_pour_une_marque(gen, monkeypatch):
    """« Joint porte » ferait tenir la 3ᵉ marque (564 px contre 592) : refusé."""
    complet = "R1 Joint de porte lave-linge Hotpoint-Ariston, Arthur Martin, Brandt"
    assert largeur_px(complet, 20) > SEOGenerator.TITLE_MAX_PX >= largeur_px(
        complet.replace(" de ", " "), 20)
    t = _title(gen, monkeypatch, SANS_POUR, "R1", "Joint de porte", "Lave-linge",
               ["Hotpoint-Ariston", "Arthur-Martin-Electrolux", "Brandt"])
    assert t == "R1 Joint de porte lave-linge Hotpoint-Ariston, Arthur Martin"


def test_le_code_usine_part_avant_la_fonction(gen, monkeypatch):
    t = _title(gen, monkeypatch, SANS_POUR, "C00174705", "Moteur MES F61-12 de ventilateur",
               "Réfrigérateur", ["Hotpoint-Ariston", "Indesit"])
    assert t == "C00174705 Moteur de ventilateur réfrigérateur Hotpoint-Ariston"


def test_un_groupe_ne_reste_pas_sans_celui_qu_il_complete(gen):
    """« Bague de lavage » n'existe pas : un bloc n'est gardé qu'avec son parent."""
    for textes, *_ in gen._assemblages_libelle(decouper("Bague de bras de lavage supérieur"), True):
        assert not textes[0].startswith("Bague de lavage"), textes
        assert "supérieur" not in textes[0] or "lavage" in textes[0]


# ── Le bruit part avant les marques ──

def test_les_cotes_partent_avant_les_marques(gen, monkeypatch):
    t = _title(gen, monkeypatch, SANS_POUR, "50099308004", "Joint de palier 40,2 x 72 x 10/13,5",
               "Lave-linge", ["AEG", "Arthur-Martin-Electrolux", "Zanussi"])
    assert t == "50099308004 Joint de palier lave-linge AEG, Arthur Martin"


def test_la_marque_revient_quand_la_place_se_libere(gen, monkeypatch):
    """Avant : une seule marque dès que le libellé était coupé (493 px)."""
    t = _title(gen, monkeypatch, SANS_POUR, "029760", "Résistance stéatite 2400W monophasée + connecteur",
               "Chauffe-eau", ["Atlantic", "Thermor", "Sauter"])
    assert t == "029760 Résistance stéatite 2400W chauffe-eau Atlantic, Thermor"


def test_sigle_interne_jamais_repris(gen, monkeypatch):
    t = _title(gen, monkeypatch, AVEC_POUR, "S136AA3181HS", "Boitier de commande MR303 SAV N317",
               "Chauffage", ["Airélec"])
    assert t == "S136AA3181HS Boitier de commande MR303 chauffage Airélec"


def test_le_premier_code_vaut_mieux_que_deux_marques(gen, monkeypatch):
    """Le profil d'une courroie est souvent la requête elle-même."""
    t = _title(gen, monkeypatch, SANS_POUR, "42025177", "Courroie striée 1324 PJE5 POLY V",
               "Lave-linge", ["Fagor", "Sharp", "Daewoo"])
    assert t == "42025177 Courroie striée 1324 PJE5 lave-linge Fagor, Sharp"


# ── Type d'appareil et « pour » ──

def test_le_type_passe_avant_le_libelle(gen, monkeypatch):
    """Décision client : le type n'est retiré que si rien ne tient avec lui."""
    t = _title(gen, monkeypatch, AVEC_POUR, "7635522", "Complément multiconfort pour panier inférieur",
               "Lave-vaisselle", ["Miele"])
    assert "lave-vaisselle" in t


def test_pour_jamais_repete(gen, monkeypatch):
    t = _title(gen, monkeypatch, AVEC_POUR, "C00304086", "Guide pour panier supérieur",
               "Lave-vaisselle", ["Hotpoint-Ariston", "Indesit"])
    assert t.split().count("pour") == 1


def test_title_qui_tient_inchange(gen, monkeypatch):
    t = _title(gen, monkeypatch, AVEC_POUR, "46001221", "Joint de hublot", "Lave-linge",
               ["Candy", "Hoover", "Otsein"])
    assert t == "46001221 Joint de hublot pour lave-linge Candy, Hoover, Otsein"


# ── Découpage du libellé ──

@pytest.mark.parametrize("libelle,attendu", [
    ("Electrovanne de régénération",
     [("Electrovanne", "TETE"), ("de régénération", "COMPLEMENT")]),
    ("Moteur MES F61-12 de ventilateur",
     [("Moteur", "TETE"), ("MES F61-12", "CARACTERISTIQUE"), ("de ventilateur", "COMPLEMENT")]),
    ("Joint de bride series 5R/5T/AFE/M/R",
     [("Joint", "TETE"), ("de bride", "COMPLEMENT"), ("series 5R/5T/AFE/M/R", "CARACTERISTIQUE")]),
    ("Corps de chauffe D195 T340 HYB. + joint",
     [("Corps", "TETE"), ("de chauffe", "COMPLEMENT"), ("D195 T340", "CARACTERISTIQUE"),
      ("HYB.", "SIGLE"), ("+ joint", "ACCESSOIRE")]),
    ("Ampoule E14 300° 40W Ø45mm",
     [("Ampoule", "TETE"), ("E14", "CARACTERISTIQUE"), ("300°", "BRUIT"),
      ("40W", "CARACTERISTIQUE"), ("Ø45mm", "BRUIT")]),
    ("Thermostat de 50 > 300°", [("Thermostat", "TETE"), ("de 50 > 300°", "BRUIT")]),
    ("Panier à couverts universel modulaire",
     [("Panier", "TETE"), ("à couverts", "COMPLEMENT"), ("universel", "FAIBLE"), ("modulaire", "FAIBLE")]),
    ("Kit réparation - joint du bol",
     [("Kit", "TETE"), ("réparation", "MOT"), ("joint", "MOT"), ("du bol", "COMPLEMENT")]),
    ("Tiroir de congélation inférieur",
     [("Tiroir", "TETE"), ("de congélation", "COMPLEMENT"), ("inférieur", "POSITION")]),
])
def test_decoupage(libelle, attendu):
    blocs = decouper(libelle)
    assert [(b.texte, b.valeur) for b in blocs] == [
        (t, getattr(decoupe_libelle, v)) for t, v in attendu]


def test_seul_le_premier_complement_se_contracte():
    blocs = decouper("Bague de bras de lavage")
    assert [b.contracte for b in blocs] == [None, "bras", None]
    assert decouper("Tuyau arrivée d'eau")[2].contracte is None   # jamais « eau »


def test_largeurs_additives():
    """Le choix du title additionne les largeurs des morceaux sans recomposer le
    texte : elles doivent être exactement additives."""
    a, b = "C00174705 Moteur", "de ventilateur réfrigérateur Hotpoint-Ariston"
    fa, ha = largeurs_px(a, 20)
    fb, hb = largeurs_px(b, 20)
    fe, he = largeurs_px(" ", 20)
    f, h = largeurs_px(a + " " + b, 20)
    assert f == pytest.approx(fa + fe + fb) and h == ha + he + hb
    assert largeur_px(a + " " + b, 20) == max(f, h)
