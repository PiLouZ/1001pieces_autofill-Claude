"""
Tests — Trois marques au plus, avec virgules, et raccourcissement du title

Décisions client (2026-09-24) :
- 3 marques au plus, séparées par des virgules, dans le title (« A, B, C ») comme
  dans la description (« A, B et C ») ; jusque-là jusqu'à 10 marques collées
  (« Candy Hoover Otsein Haier Philco Zerowatt… ») ;
- title trop long : garder le type d'appareil, raccourcir plutôt le libellé ;
- plus de gabarit « … {marques} {type} ».

Avant, le title était raccourci par abréviations (« lave-ling. », « congélo »),
puis coupé en plein mot (« … cuisinière Bosc ») : sur les fiches réelles, jusqu'à
21 % d'abréviations, 8 % de titles sans marque et 7 % de fins coupées.
"""

import pytest

from src.utils.largeur_texte import largeur_px
from src.utils.seo_generator import SEOGenerator

AVEC_POUR = "{reference} {description} pour {type_appareil} {fabricants}"
SANS_POUR = "{reference} {description} {type_appareil} {fabricants}"


@pytest.fixture
def gen():
    return SEOGenerator()


def _title(gen, monkeypatch, gabarit, description, type_appareil, fabricants, reference="R123"):
    monkeypatch.setattr(gen, "_choose_title_template", lambda *a: gabarit)
    return gen.generate_meta_title(reference=reference, description=description,
                                   type_appareil=type_appareil, fabricants=fabricants)


# ── Title ──

def test_title_trois_marques_avec_virgules(gen, monkeypatch):
    r = _title(gen, monkeypatch, SANS_POUR, "Joint", "Four", ["Bosch", "Siemens", "Neff", "Balay", "Viva"])
    assert r['title'] == "R123 Joint four Bosch, Siemens, Neff"
    assert r['info']['fabricants_count'] == 3


def test_title_marque_en_plusieurs_mots_compte_pour_une(gen, monkeypatch):
    r = _title(gen, monkeypatch, SANS_POUR, "Joint", "Four", ["De Dietrich", "Sauter"])
    assert r['title'] == "R123 Joint four De Dietrich, Sauter"
    assert r['info']['fabricants_count'] == 2


def test_title_garde_pour_quand_il_tient(gen, monkeypatch):
    """La limite est la largeur affichée (590 px), plus 60 caractères : ce title
    de 62 caractères tient en 569 px et garde « pour »."""
    complet = "46001221 Joint de hublot pour lave-linge Candy, Hoover, Otsein"
    assert len(complet) == 62 and largeur_px(complet, 20) <= SEOGenerator.TITLE_MAX_PX
    r = _title(gen, monkeypatch, AVEC_POUR, "Joint de hublot", "Lave-linge",
               ["Candy", "Hoover", "Otsein"], "46001221")
    assert r['title'] == complet


def test_title_retire_pour_avant_une_marque(gen, monkeypatch):
    """« pour » est le premier sacrifié, avant toute marque."""
    complet = "46001221 Joint de hublot pour lave-linge Whirlpool, Hoover, Otsein"
    sans_pour = "46001221 Joint de hublot lave-linge Whirlpool, Hoover, Otsein"
    assert largeur_px(complet, 20) > SEOGenerator.TITLE_MAX_PX >= largeur_px(sans_pour, 20)
    r = _title(gen, monkeypatch, AVEC_POUR, "Joint de hublot", "Lave-linge",
               ["Whirlpool", "Hoover", "Otsein"], "46001221")
    assert r['title'] == sans_pour


def test_title_retire_les_marques_en_partant_de_la_fin(gen, monkeypatch):
    r = _title(gen, monkeypatch, SANS_POUR, "Verrou de porte", "Lave-vaisselle",
               ["Bosch", "Siemens", "Constructa"], "10006917")
    assert r['title'] == "10006917 Verrou de porte lave-vaisselle Bosch, Siemens"


def test_title_raccourcit_le_libelle_et_garde_le_type(gen, monkeypatch):
    """Décision client : le type d'appareil est gardé, le libellé perd des mots
    entiers, et ne se termine pas sur un mot de liaison (« ou »). Depuis l'audit
    du 2026-12-11, la place libérée par le libellé rend la 2ᵉ marque (avant :
    « … réfrigérateur Siemens », 72 px laissés vides)."""
    r = _title(gen, monkeypatch, AVEC_POUR, "Façade tiroir congélation intermédiaire ou supérieur",
               "Réfrigérateur", ["Siemens", "Bosch"], "11043719")
    assert r['title'] == "11043719 Façade tiroir congélation réfrigérateur Siemens, Bosch"


@pytest.mark.parametrize("libelle", [
    "Façade tiroir congélation intermédiaire ou supérieur", "Jeu d'injecteurs gaz",
    "Kit de fixation + vis", "Tuyau, chambre de compression", "Joint de bride series 5R/5T",
])
def test_libelle_raccourci_ne_finit_pas_sur_un_mot_de_liaison(gen, libelle):
    from src.utils import decoupe_libelle
    for textes, *_ in gen._assemblages_libelle(decoupe_libelle.decouper(libelle), True):
        dernier = textes[0].split()[-1]
        assert dernier.lower() not in gen.MOTS_DE_LIAISON | {"series", "ou"}, textes
        assert not textes[0].endswith((",", "+", "'"))


def test_title_ne_laisse_pas_de_parenthese_ouverte(gen, monkeypatch):
    r = _title(gen, monkeypatch, SANS_POUR, "Résistance chauffante (E1=700W / E2=1800W) double",
               "Sèche-linge", ["Bosch"], "00640673")
    # La parenthèse part en un seul bloc, « double » reste (avant : coupé avec elle)
    assert r['title'] == "00640673 Résistance chauffante double sèche-linge Bosch"


@pytest.mark.parametrize("gabarit", SEOGenerator.META_TITLE_TEMPLATES)
@pytest.mark.parametrize("description,type_appareil,marques,reference", [
    ("Jeu d'injecteurs gaz butane/propane", "Cuisinière", ["Bosch", "Siemens"], "00605691"),
    ("Carte électronique configurée", "Lave-linge", ["Arthur-Martin-Electrolux"], "973914527609015"),
    ("Panier inférieur complet avec roulettes", "Lave-vaisselle", ["Arthur-Martin-Electrolux", "AEG"], "1525606008"),
    ("Faisceau 3 sondes ambiant évaporateur", "Chauffe-eau", ["Atlantic", "Thermor"], "026350"),
])
def test_title_invariants(gen, monkeypatch, gabarit, description, type_appareil, marques, reference):
    """Référence en tête, dans la largeur affichée, au moins une marque entière, type
    présent, aucune abréviation."""
    t = _title(gen, monkeypatch, gabarit, description, type_appareil, marques, reference)['title']
    assert t.startswith(reference + " ")
    assert len(t) <= SEOGenerator.TITLE_MAX_CARACTERES
    assert largeur_px(t, 20) <= SEOGenerator.TITLE_MAX_PX
    marque = SEOGenerator.NOMS_COURTS_MARQUES.get(marques[0], marques[0])
    assert t.endswith(marque) or f"{marque}," in t
    assert gen._normalize_type(type_appareil) in t
    for abreviation in ("lave-vais.", "lave-ling.", "sèche-ling.", "frigo", "congélo", "électromén."):
        assert abreviation not in t


def test_title_sans_marque(gen, monkeypatch):
    r = _title(gen, monkeypatch, SANS_POUR, "Joint", "Four", [])
    assert r['title'] == "R123 Joint four"
    assert r['info']['brand_guaranteed'] is False


def test_gabarit_marques_avant_type_retire():
    for gabarit in SEOGenerator.META_TITLE_TEMPLATES:
        assert gabarit.index("{type_appareil}") < gabarit.index("{fabricants}")


# ── Description ──

@pytest.mark.parametrize("marques,attendu", [
    (["Candy"], "Candy"),
    (["Candy", "Hoover"], "Candy et Hoover"),
    (["Candy", "Hoover", "Otsein"], "Candy, Hoover et Otsein"),
    (["Candy", "Hoover", "Otsein", "Haier", "Philco"], "Candy, Hoover et Otsein"),
])
def test_description_trois_marques_au_plus(gen, marques, attendu):
    gabarit = "Lave-linge {fabricants} : {description} {reference} — Chronopost J+1 avant 13h"
    assert gen._select_fabricants_for_description(
        marques, gabarit, "46001221", "votre joint", "lave-linge", 150) == attendu


def test_description_moins_de_marques_si_la_place_manque(gen):
    gabarit = "{description_cap} {reference} pour {type_appareil} {fabricants}"
    rendu = lambda libelle, marques: gabarit.format(
        description_cap=libelle, reference="R12345678", type_appareil="lave-linge", fabricants=marques)
    # Libellé allongé jusqu'à ce que 3 marques débordent (910 px) mais pas 2
    libelle = "Votre joint"
    while gen._tient_description(rendu(libelle, "Candy, Hoover et Otsein"), 155):
        libelle += " x"
    assert gen._tient_description(rendu(libelle, "Candy et Hoover"), 155)
    assert gen._select_fabricants_for_description(
        ["Candy", "Hoover", "Otsein"], gabarit, "R12345678", libelle.lower(), "lave-linge", 155) == "Candy et Hoover"


def test_description_ne_coupe_jamais_une_marque(gen):
    """Avant : « Arthur-Martin-El » quand la marque ne tenait pas en entier."""
    gabarit = "{description_cap} {reference} pour {type_appareil} {fabricants}"
    libelle = "votre " + "x" * 110
    assert gen._select_fabricants_for_description(
        ["Arthur-Martin-Electrolux"], gabarit, "R12345678", libelle, "lave-linge", 150) == ""


def test_description_sans_marque_sans_double_espace(gen, monkeypatch):
    monkeypatch.setattr(gen, "_choose_description_template",
                        lambda *a: "Lave-linge {fabricants} : {description} {reference}, Chronopost")
    texte = gen.generate_meta_description(reference="R1", description="Joint", type_appareil="Lave-linge",
                                          fabricants=[])['description']
    # Description courte : un complément peut suivre (remplissage, audit 2026-12-09)
    assert texte.startswith("Lave-linge : votre joint R1, Chronopost")
    assert "  " not in texte


# ── Compatibilité chiffrée ──
# Décision client : publier le nombre de modèles, arrondi vers le bas. Remplace
# « compatible avec de nombreux {type} » (« de nombreux plaque » : 98 % fautif).

@pytest.mark.parametrize("n,attendu", [
    (20, "10"), (21, "20"), (99, "90"), (100, "50"), (137, "100"), (1000, "900"),
    (1254, "1 200"), (1365, "1 300"), (10000, "9 000"), (24658, "24 000"), (104366, "104 000"),
])
def test_nombre_de_modeles_arrondi_strictement_en_dessous(n, attendu):
    texte = SEOGenerator._formuler_nb_modeles(n)
    assert texte == attendu
    assert int(texte.replace(" ", "")) < n  # « plus de X » toujours vrai


def test_description_compatibilite_chiffree(gen, monkeypatch):
    for gabarit in SEOGenerator.META_DESCRIPTION_TEMPLATES_COMPAT:
        assert "nombreux" not in gabarit
        monkeypatch.setattr(gen, "_choose_description_template", lambda *a, _g=gabarit: _g)
        texte = gen.generate_meta_description(reference="46001221", description="Joint de hublot",
                                              type_appareil="Lave-linge", fabricants=["Candy", "Hoover"],
                                              n_modeles=1254)['description']
        # Un complément peut suivre (remplissage des descriptions courtes)
        assert "compatible avec plus de 1 200 modèles" in texte, texte
        assert "Candy et Hoover" in texte


# ── Noms courts de marques ──

def test_arthur_martin_sous_son_nom_court(gen, monkeypatch):
    """Décision client : « Arthur Martin » dans les métas, la base garde le nom complet."""
    r = _title(gen, monkeypatch, SANS_POUR, "Carte électronique configurée", "Lave-linge",
               ["Arthur-Martin-Electrolux", "AEG"], "973914527609015")
    assert "Arthur-Martin-Electrolux" not in r['title']
    assert "Arthur Martin" in r['title']
    d = gen.generate_meta_description(reference="973914527609015", description="Carte électronique",
                                      type_appareil="Lave-linge", fabricants=["Arthur-Martin-Electrolux", "AEG"])
    assert "Arthur Martin" in d['description'] and "Electrolux" not in d['description']


def test_nom_court_fusionne_avec_la_meme_marque():
    assert SEOGenerator._marques_uniques(["Arthur-Martin-Electrolux", "Arthur Martin", "AEG"]) == \
        ["Arthur Martin", "AEG"]
