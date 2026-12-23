"""
Autres noms des pièces (« joint de hublot » / « manchette ») : règles, ligne
« Autres appellations » de la fiche, configuration et onglet « Pièces ».
"""

import copy
import json

import pytest

from src.services.export_config_service import DEFAULT_CONFIG, ExportConfigService
from src.ui.seo_service import SEOService
from src.utils.fiche_produit_generator import FicheProduitGenerator
from src.utils.lecteur_fiche.lecteur import lire_description
from src.utils.lecteur_fiche.modeles import modeles_depuis_config
from src.utils.noms_pieces import CONFIG_PAR_DEFAUT, NomsPieces, nettoyer_config, plier
from src.utils.qt_imports import QSettings, Qt
from src.utils.seo_generator import SEOGenerator

STANDARD = DEFAULT_CONFIG['fiche']['profiles'][0]


@pytest.fixture(scope="module")
def noms():
    return NomsPieces()


# ─── Règles ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("libelle,type_,attendu", [
    ("Joint de hublot", "lave-linge", ["manchette", "soufflet"]),
    ("Panier supérieur RAL7037", "lave-vaisselle", ["panier du haut"]),
    ("Boite à produits", "lave-linge", ["bac à lessive"]),              # sans accent en base
    ("BOÎTE À PRODUITS", "lave-vaisselle", ["distributeur de détergent"]),
    ("Fabrique à glacons", "réfrigérateur", ["machine à glaçons"]),
    ("Tuyau d’arrivée d’eau", "lave-linge", ["tuyau d'alimentation"]),  # apostrophe typographique
    ("Résistance\u00a0de voûte / grill", "four", ["résistance supérieure"]),
    ("Jeu de 2 charbons moteur", "lave-linge", ["balais moteur"]),      # quantité devant
    ("Lots de 2 filtres à charbon", "hotte", ["filtres anti-odeurs"]),
    ("Aube de tambour 22cm", "lave-linge", ["releveur de linge"]),      # la plus longue l'emporte
])
def test_autres_noms_de_la_fiche(noms, libelle, type_, attendu):
    assert noms.autres_noms(libelle, type_) == attendu


@pytest.mark.parametrize("libelle,type_", [
    ("Roulette de panier inférieur", "lave-vaisselle"),   # l'expression n'est pas la pièce
    ("Support de carte de puissance", "four"),
    ("Manchette", "lave-vaisselle"),                      # autre appareil
    ("Joint de hublot", ""),                              # appareil inconnu
    ("Manchette joint de hublot", "lave-linge"),          # déjà dans le libellé
    ("Durite de cuve", "lave-linge"),                     # case « Fiche » décochée
    ("Pressostat", "lave-linge"),
    ("Balconnets", "réfrigérateur"),                      # mots entiers seulement
    ("", "lave-linge"),
])
def test_pas_d_autre_nom(noms, libelle, type_):
    assert noms.autres_noms(libelle, type_) == []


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
         "types": ["Lave linge", "lave-linge"], "fiche": True},
        {"expression": "JOINT DE HUBLOT", "noms": ["autre"], "types": ["lave-linge"], "fiche": True},
        {"expression": "", "noms": ["x"]}, {"expression": "y", "noms": []}, "n'importe quoi",
    ]})
    assert propre == {"noms": [{"expression": "Joint de hublot", "noms": ["manchette"],
                                "types": ["lave-linge"], "fiche": True, "meta_title": False}]}


@pytest.fixture
def chemin(tmp_path, monkeypatch):
    fichier = tmp_path / 'export_config.json'
    monkeypatch.setattr(ExportConfigService, '_resolve_config_path',
                        staticmethod(lambda: str(fichier)))
    return fichier


def test_config_enregistree_avant_cette_version(chemin):
    """Sans la nouvelle section ni le nouveau modèle : défauts ajoutés, le reste intact."""
    ancienne = copy.deepcopy(DEFAULT_CONFIG)
    del ancienne['noms_pieces']
    for p in ancienne['fiche']['profiles']:
        del p['autres_noms_template']
        p['code_produit_template'] = "<p>{reference}</p>"
    chemin.write_text(json.dumps(ancienne), encoding='utf-8')
    config = ExportConfigService().get_config()
    assert config['noms_pieces'] == CONFIG_PAR_DEFAUT
    for p in config['fiche']['profiles']:
        assert p['autres_noms_template'] == STANDARD['autres_noms_template']
        assert p['code_produit_template'] == "<p>{reference}</p>"


def test_liste_enregistree_fait_foi(chemin):
    service = ExportConfigService()
    config = service.get_config()
    config['noms_pieces'] = {"noms": []}
    config['fiche']['profiles'][0]['autres_noms_template'] = ""
    assert service.save_config(config)
    relue = ExportConfigService()
    assert relue.get_config()['noms_pieces'] == {"noms": []}
    assert relue.get_config()['fiche']['profiles'][0]['autres_noms_template'] == ""
    assert relue.get_noms_pieces().autres_noms("Joint de hublot", "lave-linge") == []


# ─── Fiche ──────────────────────────────────────────────────────────────────

def _fiche(autres_noms=None, **reglages):
    return FicheProduitGenerator().generer(
        {**STANDARD, **reglages}, "<h2>Titre</h2>", "<div>Marques</div>", "00361127",
        ["00289500"], [["11012345"]], lambda reste: "<div>A</div>", autres_noms=autres_noms)


def test_ligne_sous_le_titre_accordee_au_nombre():
    assert _fiche(["manchette", "soufflet"])['html'].startswith(
        '<h2>Titre</h2><div class="class_perso3">Autres appellations : manchette, soufflet</div>'
        '<div>Marques</div>')
    assert ">Autre appellation : pompe d'évacuation</div>" in _fiche(["pompe d'évacuation"])['html']
    assert "a &lt;b&gt;" in _fiche(["a <b>"])['html']


def test_fiche_identique_sans_autre_nom():
    ancien = {k: v for k, v in STANDARD.items() if k != 'autres_noms_template'}
    temoin = FicheProduitGenerator().generer(
        ancien, "<h2>Titre</h2>", "<div>Marques</div>", "00361127",
        ["00289500"], [["11012345"]], lambda reste: "<div>A</div>")
    assert _fiche() == _fiche([]) == _fiche(["manchette"], autres_noms_template="") == temoin


def test_ligne_comptee_dans_la_limite_de_la_fiche():
    restes = []
    for noms_ in ([], ["manchette"]):
        FicheProduitGenerator().generer(
            {**STANDARD, 'max_caracteres': 1000}, "", "", "R", [], [],
            lambda reste: restes.append(reste) or "", autres_noms=noms_)
    assert restes[0] - restes[1] == len("Autre appellation : manchette")


def test_relecture_de_la_fiche_du_site_inchangee():
    modeles = modeles_depuis_config(DEFAULT_CONFIG)
    details = DEFAULT_CONFIG['html']['details_profiles'][0]
    liste = details['wrapper_template'].replace(
        '{appareils}', details['brand_header_template'].replace('{marque}', 'Bosch')
        + '<div>WAE28210FF</div>')

    def lue(noms_):
        html = FicheProduitGenerator().generer(
            STANDARD, "<h2>Joint de hublot pour lave-linge</h2>", '<div>Compatible avec '
            '<a href="#Bosch">Bosch</a></div>', "00361127", ["00289500"], [["11012345"]],
            lambda reste: liste, autres_noms=noms_)['html']
        r = lire_description(html, modeles)
        return r.resume(), r.titre, [n.texte for n in r.non_compris]
    assert lue(["manchette", "soufflet"]) == lue([])


class _Fenetre:
    def __init__(self, config=None):
        if config is not None:
            self.export_config_service = config


def test_service_seo(chemin):
    donnees = {'reference': "R1", 'description': "Panier à couverts",
               'type_appareil': "Panier à couverts", 'fabricants': ["Bosch"]}
    # L'accessoire suit les règles de l'appareil qu'il équipe, comme les métas
    assert SEOService(_Fenetre(ExportConfigService())).autres_noms_fiche(donnees) == ["range-couverts"]
    assert SEOService(_Fenetre()).autres_noms_fiche(donnees) == []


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
    assert "verre, glace" in onglet.essai_resultat.text()
    assert dialogue.export_config_service.save_config(dialogue._collect_config())
    assert dialogue.export_config_service.get_noms_pieces().autres_noms("Vitre", "four") == [
        "verre", "glace"]
    onglet.table.selectRow(nb)
    onglet._supprimer()
    assert onglet.collect() == CONFIG_PAR_DEFAUT


def test_onglet_type_inconnu_signale(dialogue):
    onglet = dialogue.pieces_tab
    assert not any("absent" in onglet.table.item(i, 2).toolTip()
                   for i in range(onglet.table.rowCount()))
    onglet.table.item(0, 2).setText("lave-lin")
    assert "lave-lin" in onglet.table.item(0, 2).toolTip()


def test_apercu_de_la_fiche_cite_les_autres_noms(dialogue):
    assert "Autre appellation : pompe d'évacuation" in dialogue.fiche_tab.apercu()
    ligne = next(i for i in range(dialogue.pieces_tab.table.rowCount())
                 if dialogue.pieces_tab.table.item(i, 0).text() == "pompe de vidange")
    dialogue.pieces_tab.table.item(ligne, 3).setCheckState(Qt.Unchecked)
    assert "Autre appellation" not in dialogue.fiche_tab.apercu()


def test_lien_vers_l_onglet_pieces(dialogue):
    dialogue.afficher_onglet(dialogue._ONGLETS['pieces'])
    assert dialogue._nav_stack.currentWidget() is dialogue.pieces_tab
