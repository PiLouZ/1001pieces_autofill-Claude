"""
Tests : rédaction des méta descriptions (audit des longueurs 2026-12-09, lot 2)

1. Plus de « votre … votre » dans une même description : {description} porte
   déjà l'article possessif, aucun gabarit n'en ajoute un second (93 fiches
   sur 600 avant, « Réparez votre aspirateur Dyson avec votre moteur »).
2. Article accordé au premier mot du libellé : « vos charbons moteur »,
   « votre bras de lavage », « votre lot de 2 filtres ».
"""

import re

import pytest

from src.utils.seo_generator import SEOGenerator


@pytest.fixture
def gen():
    return SEOGenerator()


def _tous_les_gabarits_de_description():
    g = SEOGenerator
    gabarits = list(g.META_DESCRIPTION_TEMPLATES) + g.META_DESCRIPTION_TEMPLATES_COMPAT
    gabarits += g.META_DESCRIPTION_TEMPLATES_SUPERSESSION
    for par_segment in g.SEGMENT_DESCRIPTION_TEMPLATES.values():
        gabarits += par_segment
    return gabarits


# ── 1. Un seul possessif ──

@pytest.mark.parametrize("gabarit", _tous_les_gabarits_de_description())
def test_gabarit_sans_possessif_en_plus(gabarit):
    """{description} apporte « votre »/« vos » : le gabarit n'en ajoute pas."""
    assert not re.search(r"\b(votre|vos)\b", gabarit, re.IGNORECASE)


@pytest.mark.parametrize("formulation", [f for c in SEOGenerator.COMPLEMENTS_DESCRIPTION
                                         for f in c[0]] + list(SEOGenerator.COMPLEMENT_COMPAT[0]))
def test_complement_sans_possessif(formulation):
    assert not re.search(r"\b(votre|vos)\b", formulation, re.IGNORECASE)


@pytest.mark.parametrize("libelle", ["Moteur", "Charbons moteur", "Bras de lavage"])
def test_descriptions_generees_un_seul_possessif(gen, libelle):
    for variante in range(40):
        texte = gen.generate_meta_description(
            "96564201", libelle, "Aspirateur", ["Dyson"], n_modeles=25,
            variante=variante)['description']
        assert len(re.findall(r"\b(votre|vos)\b", texte, re.IGNORECASE)) == 1, texte


def test_appareil_en_tete_avec_majuscule(gen):
    gabarit = next(g for g in gen.META_DESCRIPTION_TEMPLATES if "à réparer ?" in g)
    texte, *_ = gen._remplir_description(gabarit, ["Dyson"], [], "96564201", "votre moteur",
                                         "aspirateur", 0, 155)
    assert texte == "Aspirateur Dyson à réparer ? Commandez votre moteur 96564201, livraison rapide"


# ── 2. Article accordé au premier mot ──

@pytest.mark.parametrize("libelle, article", [
    # Pluriels en -s/-x qu'on laissait au singulier
    ("charbons moteur", "vos"),
    ("balais moteur", "vos"),
    ("supports de porte", "vos"),
    ("charnières de porte", "vos"),
    ("amortisseurs x2", "vos"),
    ("tuyaux d'arrivée", "vos"),
    # Singuliers en -s/-x
    ("bras de lavage supérieur", "votre"),
    ("corps de chauffe", "votre"),
    ("relais de démarrage", "votre"),
    ("flux d'air", "votre"),
    ("vis moteur plateau", "votre"),
    ("tamis de filtre", "votre"),
    ("dessus de table", "votre"),
    ("circlips (E ring) 4-5mm", "votre"),
    # Le pluriel ne compte que s'il est en tête
    ("lot de 2 filtres à charbon", "votre"),
    ("kit roulements", "votre"),
    ("évaporateur à plaques", "votre"),
    ("joint de porte avec 9 clips", "votre"),
    # Déterminants et nombres
    ("2 filtres à charbon AH4068", "vos"),
    ("deux joints", "vos"),
    ("des joints", "vos"),
    ("1/2 cuve arrière", "votre"),
    ("1 joint", "votre"),
    # Inchangés
    ("clips de fixation", "vos"),
    ("joint de hublot", "votre"),
    ("filtres à charbon", "vos"),
    ("", "votre"),
])
def test_article_selon_premier_mot(gen, libelle, article):
    assert gen._get_article(libelle) == article
