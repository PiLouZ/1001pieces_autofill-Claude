"""Accord en nombre des messages (src/utils/pluriel.py)."""

from src.utils.pluriel import accorder, forme


def test_zero_et_un_au_singulier():
    assert accorder(0, "erreur") == "0 erreur"
    assert accorder(1, "compatibilité envoyée") == "1 compatibilité envoyée"


def test_pluriel_a_partir_de_deux():
    assert accorder(2, "compatibilité envoyée") == "2 compatibilités envoyées"
    assert accorder(3, "synchro forcée") == "3 synchros forcées"


def test_mots_invariables_et_abreviations():
    assert accorder(2, "index") == "2 index"
    assert accorder(2, "prix gras") == "2 prix gras"
    assert accorder(2, "réf. associée") == "2 réf. associées"


def test_eau_eu():
    assert accorder(2, "nouveau lieu") == "2 nouveaux lieux"


def test_pluriel_donne_en_entier():
    sing, plur = "modèle inconnu d'EveryParts écarté", "modèles inconnus d'EveryParts écartés"
    assert accorder(1, sing, plur) == "1 " + sing
    assert accorder(5, sing, plur) == "5 " + plur


def test_forme_seule_et_affichage_du_nombre():
    assert forme(1, "envoyée") == "envoyée"
    assert forme(4, "envoyée") == "envoyées"
    assert accorder(12000, "modèle lu", affiche="12 000") == "12 000 modèles lus"


def test_non_reste_invariable():
    """« lignes nons importées » (signalé le 2026-12-15)."""
    assert accorder(3, "ligne non importée") == "3 lignes non importées"
    assert accorder(2, "non groupée") == "2 non groupées"


def test_accord_arrete_a_la_preposition():
    """« 40 lignes pour le CSV : às validers » (signalé le 2026-12-15)."""
    assert forme(40, "à valider") == "à valider"
    assert accorder(2, "proposition à valider") == "2 propositions à valider"
    assert accorder(2, "ligne pour le CSV") == "2 lignes pour le CSV"
    assert accorder(2, "absente d'EveryParts") == "2 absentes d'EveryParts"
