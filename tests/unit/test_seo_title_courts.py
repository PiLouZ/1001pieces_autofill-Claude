"""
Tests : titles courts (lot 3 de l'audit SEO + SEA du 2026-12-11)

Sous 450 px, le méta title cite entre parenthèses le nom courant de la pièce
quand le libellé en emploie un autre (« Joint de hublot (manchette) »), s'il tient
sans rien retirer. Un libellé d'un seul mot (« Support four Neff », 248 px) est
signalé dans l'historique avec le lien « Compléter le libellé » : aucun ajout
automatique ne le rendrait pertinent.
"""

import pytest

from src.ui.seo_service import SEOService
from src.ui.user_interaction_service import UserInteractionService
from src.utils.largeur_texte import largeur_px
from src.utils.seo_generator import SEOGenerator


@pytest.fixture
def gen():
    return SEOGenerator()


def _title(gen, reference, libelle, type_appareil, marques):
    gen._choose_title_template = lambda *a: "{reference} {description} {type_appareil} {fabricants}"
    return gen.generate_meta_title(reference=reference, description=libelle,
                                   type_appareil=type_appareil, fabricants=marques)


def test_nom_courant_ajoute_au_title_court(gen):
    r = _title(gen, "MDS67595208", "Joint de hublot", "Lave-linge", ["LG"])
    assert r['title'] == "MDS67595208 Joint de hublot (manchette) lave-linge LG"
    assert r['info']['synonyme'] == "manchette"
    assert largeur_px(r['title'], 20) <= SEOGenerator.TITLE_MAX_PX


def test_rien_ajoute_au_dessus_du_seuil(gen):
    r = _title(gen, "2466300328", "Manchette", "Lave-linge", ["Beko", "Essentiel-B", "Grundig"])
    assert r['info']['largeur_px'] >= SEOGenerator.SEUIL_ENRICHISSEMENT_PX
    assert "(" not in r['title'] and r['info']['synonyme'] is None


def test_nom_courant_seulement_pour_son_appareil(gen):
    """« manchette » d'un lave-vaisselle est une durite, pas un joint de hublot."""
    r = _title(gen, "R1", "Manchette", "Lave-vaisselle", ["Bosch"])
    assert r['title'] == "R1 Manchette lave-vaisselle Bosch"


def test_nom_courant_pas_deja_dans_le_libelle(gen):
    assert gen._avec_synonyme("Manchette joint de hublot", "lave-linge") is None


def test_expression_la_plus_longue_d_abord(gen):
    assert gen._avec_synonyme("Charbons moteur", "lave-linge") == (
        "Charbons moteur (balais moteur)", "balais moteur")


def test_nom_courant_jamais_au_prix_d_autre_chose(gen, monkeypatch):
    """Le title enrichi doit redonner exactement le title de départ une fois le
    nom courant retiré : sinon (ici, plafond de caractères), rien n'est ajouté."""
    r = _title(gen, "R1", "Clayette", "Réfrigérateur", ["Liebherr"])
    assert r['title'] == "R1 Clayette (étagère) réfrigérateur Liebherr"
    r = gen.generate_meta_title(reference="R1", description="Clayette", type_appareil="Réfrigérateur",
                                fabricants=["Liebherr"], max_length=len("R1 Clayette réfrigérateur Liebherr"))
    assert r['title'] == "R1 Clayette réfrigérateur Liebherr" and r['info']['synonyme'] is None


def test_libelle_d_un_mot_signale(gen):
    r = _title(gen, "12016602", "Support", "Four", ["Neff"])
    assert r['title'] == "12016602 Support four Neff"
    assert r['info']['libelle_trop_court'] is True
    r = _title(gen, "12016602", "Support de grille", "Four", ["Neff"])
    assert r['info']['libelle_trop_court'] is False


# ── Historique : le lien « Compléter le libellé » ──

class _Barre:
    def showMessage(self, *a):
        pass


class _Fenetre:
    def __init__(self):
        self.statusbar = _Barre()
        self.user_interaction_service = UserInteractionService(self)


@pytest.mark.parametrize("libelle,lien_attendu", [("Support", True), ("Support de grille", False)])
def test_historique_propose_de_completer_le_libelle(qapp, monkeypatch, libelle, lien_attendu):
    fenetre = _Fenetre()
    service = SEOService(fenetre)
    donnees = {'reference': "12016602", 'description': libelle, 'type_appareil': "Four",
               'fabricants': ["Neff"]}
    monkeypatch.setattr(service, "preparer_donnees_fiche", lambda *a, **k: (donnees, None))
    service._generer_meta_title(False)
    html = fenetre.user_interaction_service._build_history_html()
    assert "Méta titre généré pour 12016602<" in html          # titre présenté : sans « SEO: » ni guillemets
    assert ('href="libelle:12016602"' in html) is lien_attendu
    assert ("Libellé d'un seul mot" in html) is lien_attendu
