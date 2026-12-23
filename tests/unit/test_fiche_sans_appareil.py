"""
Tests — Fiche d'une pièce sans appareil associé (titre, fiche complète, PrestaShop)

Une pièce présente en base sans aucun appareil (tableau vide) bloquait le titre
(« Aucune recherche active pour générer le titre de fiche ») puis la fiche
complète (« Aucun appareil affiché dans le tableau ») : impossible de créer sa
fiche sur PrestaShop (cas AH81-09752A, 2026-12-10). Désormais seuls l'existence
de la pièce et son libellé comptent ; type par défaut et « multi-marques »
(ou ceux des équivalentes) à défaut d'appareils.
"""

from types import SimpleNamespace

from src.services.export_config_service import DEFAULT_CONFIG
from src.ui.fiche_produit_service import FicheProduitService
from src.ui.seo_service import SEOService

from tests.unit.test_seo_classement_marques import _BaseMemoire, _Fenetre


def _fenetre_tableau_vide(db, recherche):
    fenetre = _Fenetre(db)
    fenetre.table.lignes = []          # aucun appareil affiché
    fenetre.search_input.texte = recherche
    return fenetre


def test_donnees_du_titre_sans_appareil():
    db = _BaseMemoire()
    db.piece("AH81-09752A", "Charnière de porte")
    donnees = SEOService(_fenetre_tableau_vide(db, "AH81-09752A"))._get_current_search_data()
    assert donnees['reference'] == "AH81-09752A"
    assert donnees['description'] == "Charnière de porte"
    assert donnees['type_appareil'] == SEOService.TYPE_PAR_DEFAUT
    assert donnees['fabricants'] == ["multi-marques"]


def test_donnees_sans_appareil_reference_choisie():
    """Même règle sur le chemin de la référence choisie (recherche multi-références)."""
    db = _BaseMemoire()
    db.piece("AH81-09752A", "Charnière de porte")
    service = SEOService(_fenetre_tableau_vide(db, "AH81-09752A"))
    donnees = service._get_current_search_data_for_reference("AH81-09752A")
    assert donnees['reference'] == "AH81-09752A"
    assert donnees['fabricants'] == ["multi-marques"]


def test_piece_absente_toujours_refusee():
    """Sans pièce en base, toujours pas de données (pas de méta de secours)."""
    db = _BaseMemoire()
    assert SEOService(_fenetre_tableau_vide(db, "ZZ999"))._get_current_search_data() is None


def test_libelle_toujours_obligatoire_sans_appareil():
    db = _BaseMemoire()
    db.piece("AH81-09752A", None)
    donnees = SEOService(_fenetre_tableau_vide(db, "AH81-09752A"))._get_current_search_data()
    assert donnees['description'] == ""       # _libelle_manquant refusera ensuite


def test_fiche_complete_sans_appareil(monkeypatch):
    donnees = {'reference': "AH81-09752A", 'description': "Charnière de porte",
               'type_appareil': SEOService.TYPE_PAR_DEFAUT, 'fabricants': ["multi-marques"]}
    refus = []
    seo = SimpleNamespace(
        preparer_donnees_fiche=lambda *a, **k: (donnees, None),
        autres_noms_fiche=lambda d: [],
        _signaler_refus=lambda *a, **k: refus.append(a))
    fenetre = SimpleNamespace(
        seo_service=seo,
        export_manager=SimpleNamespace(donnees_tableau=lambda: []),
        titre_produit_service=SimpleNamespace(
            calculer_titre=lambda d, p: ({'titre': "<h1>Charnière de porte</h1>"}, {})),
        export_config_service=SimpleNamespace(
            get_fiche_profile=lambda nom: dict(DEFAULT_CONFIG['fiche']['profiles'][0])))
    service = FicheProduitService(fenetre)
    monkeypatch.setattr(service, 'references_fiche', lambda ref: {
        'remplace': [], 'equivalentes': [], 'code_produit': None, 'lignes_equivalentes': None})

    contexte = service.contexte(interactif=True)
    assert contexte is not None and refus == []
    assert contexte['appareils'] == [] and contexte['marques_html'] == ""

    rendu = service.rendre(contexte, None)
    assert "Charnière de porte" in rendu['html'] and "AH81-09752A" in rendu['html']
    assert "0 appareil" in rendu['resume']
