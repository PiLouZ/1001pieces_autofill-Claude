"""
Autres noms des pièces (« joint de hublot » / « manchette ») : proposition du 2ᵉ
libellé, méta title, configuration et onglet « Pièces ».
"""

import copy
import json

import pytest

from src.services.export_config_service import DEFAULT_CONFIG, ExportConfigService
from src.utils.noms_pieces import (CONFIG_PAR_DEFAUT, NomsPieces, avec_second_libelle,
                                   nettoyer_config, plier)
from src.utils.qt_imports import QSettings, Qt
from src.utils.seo_generator import SEOGenerator


@pytest.fixture(scope="module")
def noms():
    return NomsPieces()


# ─── Règles ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("libelle,type_,attendu", [
    ("Joint de hublot", "lave-linge", "Manchette"),
    ("Panier supérieur RAL7037", "lave-vaisselle", "Panier du haut RAL7037"),
    ("Roulette de panier inférieur", "lave-vaisselle", "Roulette de panier du bas"),
    ("Boite à produits", "lave-linge", "Bac à lessive"),              # sans accent en base
    ("BOÎTE À PRODUITS", "lave-vaisselle", "Distributeur de détergent"),
    ("Tuyau d’arrivée d’eau 2m", "lave-linge", "Tuyau d'alimentation 2m"),
    ("Jeu de 2 charbons moteur", "lave-linge", "Jeu de 2 balais moteur"),
    ("Aube de tambour 22cm", "lave-linge", "Releveur de linge 22cm"),  # la plus longue
    ("Douille d'ampoule", "four", "Douille de lampe"),                 # élision refaite
    ("Support de clayette", "réfrigérateur", "Support d'étagère"),
    # Accords : l'expression change de genre
    ("Portillon freezer complet", "réfrigérateur", "Porte de freezer complète"),
    ("Balconnet central ou supérieur", "réfrigérateur", "Étagère de porte centrale ou supérieure"),
    ("Module de puissance programmé", "four", "Carte de puissance programmée"),
    ("Carte de puissance droite", "plaque", "Module de puissance droit"),
    ("Module de puissance côté droit", "four", "Carte de puissance côté droit"),
    ("Clayette complète en verre", "réfrigérateur", "Étagère complète en verre"),
    # Pas de mot doublé
    ("Balconnet de porte", "réfrigérateur", "Étagère de porte"),
    ("Filtre à charbon actif", "hotte", "Filtre anti-odeurs"),
])
def test_second_libelle_propose(noms, libelle, type_, attendu):
    assert noms.proposer(libelle, type_) == attendu


@pytest.mark.parametrize("libelle,type_", [
    ("Manchette", "lave-vaisselle"),                      # autre appareil
    ("Joint de hublot", ""),                              # appareil inconnu
    ("Manchette joint de hublot", "lave-linge"),          # déjà dans le libellé
    ("Pressostat", "lave-linge"),                         # case décochée
    ("Balconnets", "réfrigérateur"),                      # mots entiers seulement
    ("", "lave-linge"),
    # Doute sur l'accord ou mot répété : on s'abstient, la variante part sans relecture
    ("Balconnet à bouteilles transparent", "réfrigérateur"),
    ("Poignée du portillon freezer", "réfrigérateur"),
    ("Verrou + sécurité de porte enfant", "lave-linge"),
    ("Balconnet porte bouteilles", "réfrigérateur"),
    ("Étagère en verre pour balconnet", "réfrigérateur"),
])
def test_rien_a_proposer(noms, libelle, type_):
    assert noms.proposer(libelle, type_) == ""


def test_genre_inconnu_seulement_sans_adjectif():
    noms = NomsPieces({"noms": [{"expression": "gicleur", "noms": ["trucmuche", "buse"],
                                 "types": [], "proposer": True, "meta_title": False}]})
    assert noms.proposer("Gicleur gaz", "four") == "Trucmuche gaz"
    assert noms.proposer("Gicleur noir", "four") == ""


def test_range_couverts_n_est_pas_un_pluriel():
    meta = SEOGenerator().generate_meta_description(
        "93046", "Range-couverts", "lave-vaisselle", ["Bosch"])
    texte = meta['description'] if isinstance(meta, dict) else str(meta)
    assert "range-couverts" in texte.lower() and "vos range" not in texte.lower()


def test_est_variante(noms):
    assert noms.est_variante("Joint de hublot", "manchette")          # sans connaître l'appareil
    assert not noms.est_variante("Joint de hublot", "Pompe")
    assert not noms.est_variante("Joint de hublot", "")


def test_donnees_avec_second_libelle():
    donnees = {'reference': "R1", 'description': "Joint de hublot", 'second_libelle': " Manchette "}
    assert avec_second_libelle(donnees)['description'] == "Manchette"
    assert donnees['description'] == "Joint de hublot"                # l'original ne change pas
    auto = {'description': "Joint de hublot", 'libelle_auto': "Manchette"}
    assert avec_second_libelle(auto)['description'] == "Manchette"
    assert avec_second_libelle({**auto, 'second_libelle': "Soufflet"})['description'] == "Soufflet"
    for vide in ({'description': "X"}, {'description': "X", 'second_libelle': ""}):
        assert avec_second_libelle(vide) is vide


def test_title_insere_ou_que_soit_l_expression(noms):
    assert noms.enrichir_title("Cadre de Clayette bleu", "réfrigérateur") == (
        "Cadre de Clayette (étagère) bleu", "étagère")
    assert noms.enrichir_title("Durite de cuve", "lave-linge") == ("Durite (tuyau) de cuve", "tuyau")
    # Nouvelle expression : pas dans le méta title
    assert noms.enrichir_title("Panier inférieur", "lave-vaisselle") is None


@pytest.mark.parametrize("texte", ["Électrovanne œuf", "BOÎTE À PRODUITS", "d’eau\u00a0ß", "①½ﬁ"])
def test_plier_garde_la_longueur(texte):
    assert len(plier(texte)) == len(texte)


# ─── Configuration ──────────────────────────────────────────────────────────

def test_defauts_deja_propres():
    assert nettoyer_config(CONFIG_PAR_DEFAUT) == CONFIG_PAR_DEFAUT
    assert nettoyer_config(None) == nettoyer_config({"noms": "?"}) == CONFIG_PAR_DEFAUT


def test_nettoyage():
    propre = nettoyer_config({"noms": [
        {"expression": " Joint  de hublot ", "noms": ["manchette", "Manchette", "", "joint de hublot"],
         "types": ["Lave linge", "lave-linge"], "proposer": True},
        {"expression": "JOINT DE HUBLOT", "noms": ["autre"], "types": ["lave-linge"], "proposer": True},
        {"expression": "", "noms": ["x"]}, {"expression": "y", "noms": []}, "n'importe quoi",
    ]})
    assert propre == {"noms": [{"expression": "Joint de hublot", "noms": ["manchette"],
                                "types": ["lave-linge"], "proposer": True, "meta_title": False}]}


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    fichier = tmp_path / 'export_config.json'
    monkeypatch.setattr(ExportConfigService, '_resolve_config_path',
                        staticmethod(lambda: str(fichier)))
    return fichier


def test_config_enregistree_avant_cette_version(chemin):
    ancienne = copy.deepcopy(DEFAULT_CONFIG)
    del ancienne['noms_pieces']
    chemin.write_text(json.dumps(ancienne), encoding='utf-8')
    assert ExportConfigService().get_config() == DEFAULT_CONFIG


def test_liste_enregistree_fait_foi(chemin):
    service = ExportConfigService()
    config = service.get_config()
    config['noms_pieces'] = {"noms": []}
    assert service.save_config(config)
    relue = ExportConfigService()
    assert relue.get_config()['noms_pieces'] == {"noms": []}
    assert relue.get_noms_pieces().proposer("Joint de hublot", "lave-linge") == ""


def test_meta_title_suit_la_config():
    def title(noms_pieces):
        return SEOGenerator().generate_meta_title(
            "R1", "Clayette", "Réfrigérateur", ["Liebherr"], noms_pieces=noms_pieces)['info']['synonyme']
    assert title(None) == title(NomsPieces()) == "étagère"
    assert title(NomsPieces({"noms": []})) is None


# ─── Onglet « Pièces » ──────────────────────────────────────────────────────

@pytest.fixture
def dialogue(qapp, tmp_path, monkeypatch, chemin):
    from src.ui.export_config_dialog import ExportConfigDialog
    ini = str(tmp_path / 'reglages.ini')
    monkeypatch.setattr(ExportConfigDialog, '_reglages',
                        staticmethod(lambda: QSettings(ini, QSettings.IniFormat)))
    d = ExportConfigDialog(ExportConfigService())
    yield d
    d.deleteLater()


def test_onglet_aller_retour(dialogue):
    config = dialogue._collect_config()
    assert config['noms_pieces'] == CONFIG_PAR_DEFAUT
    assert config['fiche'] == DEFAULT_CONFIG['fiche']


def test_onglet_ajouter_essayer_supprimer(dialogue):
    onglet = dialogue.pieces_tab
    nb = onglet.table.rowCount()
    onglet._ajouter()
    for col, texte in enumerate(("Vitre", "verre, glace", "Four")):
        onglet.table.item(nb, col).setText(texte)
    onglet.essai_libelle.setText("Vitre intérieure")
    onglet.essai_type.setText("four")
    assert "Verre" in onglet.essai_resultat.text()
    assert dialogue.export_config_service.save_config(dialogue._collect_config())
    assert dialogue.export_config_service.get_noms_pieces().proposer(
        "Vitre", "four") == "Verre"
    onglet.table.selectRow(nb)
    onglet._supprimer()
    assert onglet.collect() == CONFIG_PAR_DEFAUT


def test_onglet_type_inconnu_signale(dialogue):
    onglet = dialogue.pieces_tab
    assert not any("absent" in onglet.table.item(i, 2).toolTip()
                   for i in range(onglet.table.rowCount()))
    onglet.table.item(0, 2).setText("lave-lin")
    assert "lave-lin" in onglet.table.item(0, 2).toolTip()
