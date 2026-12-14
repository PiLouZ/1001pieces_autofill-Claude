"""
Tests — Les liens de la fiche du site sont des boutons à droite de l'entrée

Demande de l'utilisateur (2026-12-04) : les liens « ==> Ouvrir la fiche… » deviennent
des boutons aux couleurs des plateformes (« Back-office », « Voir sur 1001pieces »),
sur une ligne sous le texte de l'entrée (badge « PrestaShop »). Un lien sans genre (« Compléter le libellé »)
garde sa ligne « ==> ».
"""

import pytest

from src.ui.style_manager import StyleManager, logo_path
from src.ui.user_interaction_service import UserInteractionService
from src.utils.prestashop.site import liens_fiche


# L'icône qtawesome du bouton « Back-office » demande une QApplication
pytestmark = pytest.mark.usefixtures('qapp')


class _Fenetre:
    pass


def _html(message, **kwargs):
    service = UserInteractionService(_Fenetre())
    service.add_to_history(message, **kwargs)
    return service._build_history_html()


MESSAGE = ("ASO4121244 créée · produit n° 20903\n"
           "Condensateur antiparasite\nFichier CSV everyparts généré")


def test_liens_de_la_fiche_en_boutons():
    html = _html(MESSAGE, liens=liens_fiche("https://dev.exemple.fr", 20903, "admin42"),
                 type_action='prestashop')
    fond_bo = StyleManager.BOUTONS_LIEN_HISTORIQUE['back_office'][0]
    fond_site = StyleManager.BOUTONS_LIEN_HISTORIQUE['site_1001pieces'][0]
    assert f'bgcolor="{fond_bo}"' in html and f'bgcolor="{fond_site}"' in html
    assert "Back-office</a>" in html and "Voir&nbsp;sur&nbsp;1001pieces</a>" in html
    assert logo_path('1001pieces') in html                         # logo dans le bouton
    assert "==&gt; </span><a" not in html                          # plus de ligne « ==> lien »
    # Badge PrestaShop ; boutons côte à côte, après la dernière ligne de texte
    assert "PrestaShop" in html
    assert f'<b style="color:{StyleManager.COULEUR_EVERYPARTS_CLAIR};">parts</b>' in html   # couleurs du logo
    assert html.index("généré") < html.index("Back-office</a>") \
        < html.index("Voir&nbsp;sur&nbsp;1001pieces</a>")
    ligne_boutons = next(l for l in html.splitlines() if "Back-office</a>" in l)
    assert "Voir&nbsp;sur&nbsp;1001pieces</a>" in ligne_boutons      # même ligne
    # Adresses échappées, cliquables
    assert "controller=AdminProducts&amp;id_product=20903" in html


def test_lien_sans_genre_reste_une_ligne():
    html = _html("Libellé manquant : ABC", lien=("libelle:ABC", "Compléter le libellé"))
    assert '==&gt; </span><a href="libelle:ABC">Compléter le libellé</a>' in html
    assert 'Back-office' not in html


def test_genre_inconnu_reste_une_ligne():
    html = _html("Test", liens=[("https://x.fr", "Ailleurs", 'inconnu')])
    assert '<a href="https://x.fr">Ailleurs</a>' in html


def test_logos_presents():
    assert logo_path('1001pieces') and logo_path('everyparts')
    assert logo_path('absent') == ""


# --- Erreurs en rouge (demande du 2026-12-11) -------------------------------------------
def test_export_csv_non_genere_en_rouge_dans_la_carte():
    from src.ui.user_interaction_service import LIGNE_CSV_NON_GENERE, _COULEUR_ERREUR
    html = _html("ASO4121244 créée · produit n° 20903\nCondensateur\n" + LIGNE_CSV_NON_GENERE,
                 type_action='prestashop')
    assert "PrestaShop" in html and "&nbsp;Erreur" not in html     # reste une carte PrestaShop
    ligne = next(l for l in html.splitlines() if "non généré" in l)
    assert f'color:{_COULEUR_ERREUR};' in ligne
    ligne_titre = next(l for l in html.splitlines() if "ASO4121244" in l)
    assert _COULEUR_ERREUR not in ligne_titre                      # le titre garde sa couleur


def test_entree_erreur_titre_et_details_en_rouge():
    from src.ui.user_interaction_service import _COULEUR_ERREUR
    html = _html("Erreur lors de l'import du fichier\n==> fichier illisible")
    titre = next(l for l in html.splitlines() if 'class="title"' in l)
    assert f'color:{_COULEUR_ERREUR};' in titre
    detail = next(l for l in html.splitlines() if "fichier illisible" in l)
    assert f'color:{_COULEUR_ERREUR};' in detail


def test_entree_ordinaire_sans_rouge():
    from src.ui.user_interaction_service import _COULEUR_ERREUR
    html = _html("Export CSV: fichier.csv (3 lignes)")
    assert _COULEUR_ERREUR not in html.split('</style>')[-1]


# --- Carte PrestaShop en deux colonnes (demande du 2026-12-14) ---------------------------
def _carte_maj():
    from src.ui.user_interaction_service import (ETIQUETTE_EVERYPARTS, ETIQUETTE_MIS_A_JOUR,
                                                 LIGNE_CSV_EVERYPARTS, ligne_etiquetee)
    return "\n".join([
        "93X5373 mise à jour · produit n° 16917",
        "Verin rayflex 400N pour four",
        ligne_etiquetee(ETIQUETTE_MIS_A_JOUR, "Nom, Description, Code EAN"),
        ligne_etiquetee(ETIQUETTE_EVERYPARTS, "0 compatibilité rapprochée · 0 nouvelle en file d'attente"),
        ligne_etiquetee(ETIQUETTE_EVERYPARTS, "55 lignes pour le CSV : absentes d'EveryParts"),
        LIGNE_CSV_EVERYPARTS])


def test_carte_prestashop_etiquettes_en_colonne():
    html = _html(_carte_maj(), liens=liens_fiche("https://dev.exemple.fr", 16917, "admin42"),
                 type_action='prestashop')
    lignes = html.splitlines()
    maj = next(l for l in lignes if "Code EAN" in l)
    assert '<span class="etiquette">Mis à jour</span>' in maj
    assert "\t" not in html
    # « EveryParts » une seule fois pour tout le bloc, CSV compris
    assert html.count('<span class="etiquette">EveryParts</span>') == 1
    for texte in ("55 lignes", "généré"):
        ligne = next(l for l in lignes if texte in l)
        assert '<span class="etiquette"></span>' in ligne
    # Le CSV garde les couleurs du logo, les boutons restent sous le texte
    assert f'<b style="color:{StyleManager.COULEUR_EVERYPARTS_CLAIR};">parts</b>' in html
    assert html.index("généré") < html.index("Back-office</a>")
    # Le nom reste une ligne simple, sans étiquette
    nom = next(l for l in lignes if "Verin rayflex" in l)
    assert 'class="etiquette"' not in nom


def test_csv_non_genere_etiquete_et_rouge():
    from src.ui.user_interaction_service import LIGNE_CSV_NON_GENERE, _COULEUR_ERREUR
    html = _html("ASO4121244 créée · produit n° 20903\nCondensateur\n" + LIGNE_CSV_NON_GENERE,
                 type_action='prestashop')
    ligne = next(l for l in html.splitlines() if "non généré" in l)
    assert '<span class="etiquette">EveryParts</span>' in ligne and f'color:{_COULEUR_ERREUR};' in ligne


def test_etiquettes_reservees_aux_cartes_prestashop():
    html = _html("Import CSV : 3 appareils créés\nA\tB")
    assert 'class="etiquette"' not in html
