"""
Tests : toutes les entrées de l'historique sur le modèle de la carte PrestaShop
(demande du 2026-12-15) : titre court, puis « étiquette | valeur », sans « ==> »,
crochets ni guillemets. Exemples tirés de l'historique réel.
"""

import pytest

from src.ui.historique_presentation import presenter, type_affiche
from src.ui.user_interaction_service import UserInteractionService, _detect_action_type


def _entree(action_type, title, details=(), devices=()):
    return {'action_type': action_type, 'title': title, 'details': list(details),
            'devices': list(devices)}


def test_modification_simple():
    assert presenter(_entree('edit', "[Fabricant]  '' → 'Thermor'", devices=['PABL2 - PABL'])) == (
        "Fabricant : Thermor", [('Appareil', 'PABL2 - PABL')])
    assert presenter(_entree('edit', "[Type]  'Four' → ''"))[0] == "Type : vidé (était Four)"
    assert presenter(_entree('edit', "[Type]  'Four' → 'Plaque'"))[0] == "Type : Four → Plaque"


def test_modification_multiple_avec_source():
    titre, lignes = presenter(_entree(
        'edit', "[Type + Fabricant]",
        ["==> Type : '' → 'Chauffage'", "==> Fabricant : '' → 'Thermor'",
         "(source : suggestion réf. AMADEUS V 1500W BEIGE (score 90%))"],
        devices=['423170', '423171']))
    assert titre == "Type + Fabricant"
    assert lignes == [('Type', 'Chauffage'), ('Fabricant', 'Thermor'),
                      ('Appareils', '423170, 423171'),
                      ('Source', 'suggestion réf. AMADEUS V 1500W BEIGE (score 90%)')]


def test_succession_vers_une_seule_reference():
    titre, lignes = presenter(_entree('edit', "Succession :", [
        f"==> '{a}' → '8581322553513'" for a in ('1292348610', '1292348636')]))
    assert titre == "Succession"
    assert lignes == [('Nouvelle réf.', '8581322553513'), ('Anciennes', '1292348610, 1292348636')]


def test_equivalence_et_libelle():
    assert presenter(_entree('edit', "Équivalence :", ["==> 'C00919348' → (retiré du groupe)"])) == (
        "Équivalence", [('Réf.', 'C00919348 → (retiré du groupe)')])
    titre, lignes = presenter(_entree('edit', "Libellé :", [
        "==> 13 pièces harmonisées → « Filtre à charbon K7 » (484000008779, 35024)"]))
    assert (titre, lignes) == ("Libellé", [('Libellé', '« Filtre à charbon K7 »'),
                                           ('Pièces', '13 : 484000008779, 35024')])


def test_piece_modifiee_et_ajoutee():
    assert presenter(_entree('piece', "Pièce modifiée:", [
        "==> libellé: 'Boitier de commande' → 'Boitier N308'"])) == (
        "Pièce modifiée", [('Libellé', 'Boitier de commande → Boitier N308')])
    assert presenter(_entree('piece', "Pièce 'S136AA2564FS' ajoutée avec succès à 1 appareil"))[0] \
        == "Pièce S136AA2564FS ajoutée à 1 appareil"


def test_exports():
    assert presenter(_entree('export', "Export CSV:", ["==> NOTS12FAA0029_everyParts.csv (1 lignes)"])) \
        == ("Export CSV", [('Fichier', 'NOTS12FAA0029_everyParts.csv · 1 ligne')])
    assert presenter(_entree('export', "HTML Détails:", [
        "==> 62 résultats exportés dans le presse-papier [complet]"]))[1] == [
        ('Presse-papier', '62 résultats · complet')]
    assert presenter(_entree('export', "HTML Marques:", [
        "==> 1 marques exportées dans le presse-papier"]))[1] == [('Presse-papier', '1 marque')]


def test_suppressions_et_fusions():
    titre, lignes = presenter(_entree(
        'delete', "Doublon « LG WD-1260FD - WD-1260FD LG » fusionné dans « LG WD-1260FD » (id 792726)",
        ["(source : ménage des marques)"]))
    assert titre == "Doublon fusionné"
    assert lignes == [('Supprimé', 'LG WD-1260FD - WD-1260FD LG'),
                      ('Gardé', 'LG WD-1260FD <span class="zero">(id 792726)</span>'),
                      ('Source', 'ménage des marques')]
    assert presenter(_entree('delete', "Suppression de la pièce '900353' (2157 associations)")) == (
        "Pièce 900353 supprimée", [('Bilan', '2157 associations')])
    titre, lignes = presenter(_entree(
        'delete', "Ménage des doublons de la pièce '900353' (545 appareils supprimés)",
        ["==> Doublons de l'import Agora : 426 (liaison reportée)"]))
    assert titre == "Ménage des doublons de la pièce 900353"
    assert lignes == [('Bilan', '545 appareils supprimés'),
                      ('', "Doublons de l'import Agora : 426 (liaison reportée)")]


def test_everyparts_bilan_et_alerte_intacte():
    titre, lignes = presenter(_entree(
        'error', "EveryParts : 51 compatibilités envoyées pour 1 produit · 4 appels · 1 erreur",
        ["[!] EveryParts 524 : erreur sans détail"]))
    assert titre == "EveryParts"
    assert lignes == [('Bilan', '51 compatibilités envoyées pour 1 produit'), ('Bilan', '4 appels'),
                      ('Bilan', '1 erreur'), "[!] EveryParts 524 : erreur sans détail"]


def test_seo_titre_et_badge():
    entree = _entree('undo', "SEO: Méta description générée pour '790138'",
                     ["==> Description: Redonnez vie à un cuiseur", "==> Longueur: 122 car., 820/910 px"])
    assert presenter(entree) == ("Méta description générée pour 790138",
                                 [('Description', 'Redonnez vie à un cuiseur'),
                                  ('Longueur', '122 car., 820/910 px')])
    assert type_affiche(entree) == 'system'                      # anciennes entrées : plus « Annul. »
    message = "SEO: Méta description générée pour '790138'\n==> Description: Redonnez vie à un cuiseur"
    assert _detect_action_type(message) == 'system'               # nouvelles entrées
    assert _detect_action_type("Annulation : Type rétabli") == 'undo'
    assert _detect_action_type("Redo Ctrl+Maj+Z") == 'undo'


def test_alerte_et_sous_elements_tels_quels():
    lignes = presenter(_entree('import', "Import a.pdf:", [
        "[!] Pages vides", "==> p.3 : A → B", "- Bosch", "==> Conseil : trier",   # « - » : alerte continue
        "Marques :", "==> Fabricants inclus: 1"]))[1]
    assert lignes == ["[!] Pages vides", "==> p.3 : A → B", "- Bosch", "==> Conseil : trier",
                      "Marques :", ('', 'Fabricants inclus: 1')]


def test_prestashop_inchangee():
    entree = _entree('prestashop', "X créée · produit n° 1", ["Nom", "EveryParts\t1 ligne"])
    assert presenter(entree) == ("X créée · produit n° 1", ["Nom", "EveryParts\t1 ligne"])


def test_rendu_sans_marques_d_origine():
    class _Fenetre:
        pass
    service = UserInteractionService(_Fenetre())
    service.add_to_history("Succession :\n==> '1292348610' → '8581322553513'")
    html = service._build_history_html()
    assert "==&gt;" not in html and "'1292348610'" not in html and "└─" not in html
    assert '<span class="etiquette">Nouvelle réf.</span>' in html
