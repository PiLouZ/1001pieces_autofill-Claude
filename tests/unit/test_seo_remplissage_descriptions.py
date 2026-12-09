"""
Tests : remplissage des méta descriptions courtes (audit des longueurs 2026-12-09)

Une description rédigée en entier mais plus étroite que SEUIL_REMPLISSAGE_PX
reçoit à la fin des arguments vrais (CGV), MAX_COMPLEMENTS au plus, tant qu'ils
tiennent dans la largeur Google. Sur 600 fiches réelles : médiane 836 → 872 px,
plus aucune description sous 750 px (146 avant), titles inchangés.
"""

import pytest

from src.utils.largeur_texte import largeur_px, TAILLE_DESCRIPTION_PX
from src.utils.seo_generator import SEOGenerator
from tests.unit.test_seo_promesses_conformes import _violations


@pytest.fixture
def gen():
    return SEOGenerator()


def _px(texte):
    return largeur_px(texte, TAILLE_DESCRIPTION_PX)


def _toutes_les_formulations():
    formulations = [f for c in SEOGenerator.COMPLEMENTS_DESCRIPTION for f in c[0]]
    formulations += [f.format(nb_modeles="1 200") for f in SEOGenerator.COMPLEMENT_COMPAT[0]]
    return formulations


# ── Pas de tiret long « — » (décision client 2026-12-09 : trop typique de l'IA) ──

def _tous_les_gabarits_seo():
    g = SEOGenerator
    gabarits = list(g.META_DESCRIPTION_TEMPLATES) + g.META_DESCRIPTION_TEMPLATES_COMPAT
    gabarits += g.META_DESCRIPTION_TEMPLATES_SUPERSESSION + g.META_TITLE_TEMPLATES
    for par_segment in g.SEGMENT_DESCRIPTION_TEMPLATES.values():
        gabarits += par_segment
    return gabarits + _toutes_les_formulations()


@pytest.mark.parametrize("gabarit", _tous_les_gabarits_seo())
def test_aucun_tiret_long_dans_les_gabarits(gabarit):
    assert "—" not in gabarit


def test_aucun_tiret_long_dans_les_metas_generees(gen):
    for ref in ("00646696", "12045481", "C00142287", "52X1298", "481010595119", "A1"):
        for variante in range(30):
            for anciennes in (None, ["00265961", "12029196"]):
                d = gen.generate_meta_description(
                    reference=ref, description="Joint de hublot", type_appareil="Lave-linge",
                    fabricants=["Bosch", "Siemens"], n_modeles=250, anciennes_refs=anciennes,
                    variante=variante)['description']
                assert "—" not in d, d
        t = gen.generate_meta_title(reference=ref, description="Joint de hublot",
                                    type_appareil="Lave-linge", fabricants=["Bosch"])['title']
        assert "—" not in t


@pytest.mark.parametrize("complement", _toutes_les_formulations())
def test_complements_conformes_aux_cgv(complement):
    assert _violations(complement) == []


def test_description_courte_completee(gen, monkeypatch):
    monkeypatch.setattr(gen, "_choose_description_template",
                        lambda *a: "Four {fabricants} : {description} {reference}, Chronopost J+1 avant 13h")
    resultat = gen.generate_meta_description(reference="00646696", description="Ventilateur complet",
                                             type_appareil="Four", fabricants=["Neff"])
    texte, info = resultat['description'], resultat['info']
    assert texte.startswith("Four Neff : votre ventilateur complet 00646696, Chronopost J+1 avant 13h, ")
    assert 1 <= len(info['complements']) <= SEOGenerator.MAX_COMPLEMENTS
    assert info['within_limit'] and not info['truncated']
    assert _px(texte) <= SEOGenerator.DESCRIPTION_MAX_PX
    assert len(texte) <= SEOGenerator.DESCRIPTION_MAX_CARACTERES
    # Chronopost déjà cité : jamais repris en complément
    assert texte.count("Chronopost") == 1
    assert _violations(texte) == []


def test_description_assez_large_inchangee(gen):
    texte = ("Votre joint de tuyau plongeur 8996461237902 pour lave-vaisselle AEG et Arthur "
             "Martin, commandez chez votre spécialiste électroménager")
    assert _px(texte) >= SEOGenerator.SEUIL_REMPLISSAGE_PX
    assert gen._completer_description(texte, "8996461237902", 500, 155) == (texte, [])


def test_meme_reference_meme_resultat(gen):
    texte = "Votre joint R1 pour four Bosch"
    assert gen._completer_description(texte, "R1", 0, 155) == gen._completer_description(texte, "R1", 0, 155)


def test_complements_sans_doublon_et_plafonnes(gen):
    for ref in ("A1", "B22", "C333", "00145787", "481010595119"):
        texte, ajoutes = gen._completer_description("Votre joint R1", ref, 1254, 155)
        assert len(ajoutes) == SEOGenerator.MAX_COMPLEMENTS
        assert len(set(ajoutes)) == len(ajoutes)
        assert texte == "Votre joint R1, " + ", ".join(ajoutes)
        assert _px(texte) <= SEOGenerator.DESCRIPTION_MAX_PX


def test_compatibilite_seulement_au_dela_du_seuil(gen):
    for ref in ("A1", "B22", "C333", "D4444", "E55555", "F6", "G77", "H888"):
        _, ajoutes = gen._completer_description("Votre joint R1", ref, 5, 155)
        assert not any("modèles" in a for a in ajoutes)


def test_argument_deja_present_pas_repris(gen):
    texte = "Votre joint R1, retrait en magasin possible, retour sous 21 jours"
    for ref in ("A1", "B22", "C333", "D4444"):
        _, ajoutes = gen._completer_description(texte, ref, 0, 155)
        assert not any("magasin" in a or "retour" in a for a in ajoutes)


def test_phrase_terminee_derriere_des_references(gen):
    """« anciennes réf. X et Y, Chronopost J+1 » se lirait comme une réf. de plus :
    la phrase se termine, le complément commence la suivante."""
    texte = "Votre résistance 12045481 pour lave-linge Bosch, anciennes réf. 00265961 et 12029196"
    complete, ajoutes = gen._completer_description(texte, "12045481", 0, 155)
    assert ajoutes
    assert complete.startswith(texte + ". ")
    assert ajoutes[0][0].isupper()


def test_virgule_quand_la_phrase_finit_par_les_marques(gen):
    texte = "Votre sonde S1 (ancienne réf. S0) pour chauffage Noirot, Airélec et Applimo"
    complete, ajoutes = gen._completer_description(texte, "S1", 0, 155)
    assert ajoutes
    assert complete.startswith(texte + ", ")


def test_forme_courte_quand_la_longue_ne_tient_pas(gen):
    # Large d'environ 735 px : « retrait en magasin possible » (≈ 190 px avec la
    # liaison) ne tient plus, « retrait en magasin » oui
    base = "Votre joint R1 pour lave-linge Bosch, Siemens et Neff, anciennes réf. 00265961 et 1202919"
    texte = base
    while _px(texte) < 735:
        texte += "6"
    _, ajoutes = gen._completer_description(texte, "R1", 0, 155)
    for a in ajoutes:
        assert _px(f"{texte}. {a}") <= SEOGenerator.DESCRIPTION_MAX_PX


def test_description_raccourcie_jamais_completee(gen):
    # Libellé si long qu'aucun gabarit ne tient : la description est raccourcie
    info = gen.generate_meta_description(reference="R1", description="Joint " + "très " * 40,
                                         type_appareil="Four", fabricants=["Bosch"])['info']
    assert info['truncated']
    assert info['complements'] == []
