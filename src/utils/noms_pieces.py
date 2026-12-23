"""
Autres noms des pièces, pour ne pas répéter partout le même libellé

« Joint de hublot » se dit aussi « manchette ». Une pièce peut porter un 2ᵉ
libellé (`pieces.second_libelle`), validé par l'utilisateur ; ses textes générés
se partagent alors les deux (décision client 2026-12-23) :
- nom de la fiche (titre de la page) et méta title : le libellé ;
- titre dans la description et méta description : le 2ᵉ (`avec_second_libelle`).
Sans 2ᵉ libellé, le libellé partout, comme avant.

La table ci-dessous (onglet « Pièces » de la configuration des exports) sert à
le PROPOSER : l'expression reconnue dans le libellé est remplacée par son premier
autre nom. Jamais appliqué d'office : les accords ne suivent pas toujours
(« Portillon freezer complet » → « Porte de freezer complet »).
Elle sert aussi au méta title court, qui cite l'autre nom entre parenthèses.

Règles de la table :
- deux cases indépendantes par ligne, « 2ᵉ libellé » et « Méta title » ;
- une ligne peut être limitée à des types d'appareils (« manchette » d'un
  lave-vaisselle est une durite, pas un joint de hublot) ; aucun type = tous ;
- accents, majuscules et apostrophes sont ignorés (« Boite à produits ») ;
- l'expression la plus longue l'emporte.

Sans Qt ni base : testable seul.
"""

import copy
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


def _n(expression: str, noms: str, types: Tuple[str, ...] = (), proposer: bool = True,
       meta_title: bool = False) -> Dict[str, Any]:
    return {"expression": expression, "noms": decouper_liste(noms), "types": list(types),
            "proposer": proposer, "meta_title": meta_title}


def decouper_liste(texte: str) -> List[str]:
    """« manchette, soufflet » → ["manchette", "soufflet"], sans vide ni doublon."""
    resultat, vus = [], set()
    for morceau in str(texte or "").split(","):
        terme = " ".join(morceau.split())
        if terme and plier(terme) not in vus:
            vus.add(plier(terme))
            resultat.append(terme)
    return resultat


def plier(texte: str) -> str:
    """Minuscules sans accents, MÊME LONGUEUR que le texte (en forme NFC) : une
    position trouvée dans le texte plié vaut donc dans le texte d'origine."""
    plie = []
    for c in unicodedata.normalize("NFC", texte):
        base = unicodedata.normalize("NFD", c)[0].lower()
        base = {"’": "'", "\u00a0": " "}.get(base, base)
        plie.append(base if len(base) == 1 else c)
    return "".join(plie)


_LAVE_LINGE = ("lave-linge", "lave-linge top", "lavante-séchante")
_LINGE = _LAVE_LINGE + ("sèche-linge",)
_VAISSELLE = ("lave-vaisselle",)
_LAVAGE = _LAVE_LINGE + _VAISSELLE
_PORTE_VERROUILLEE = _LINGE + _VAISSELLE
_FROID = ("réfrigérateur", "congélateur", "cave à vin")
_CUISSON = ("four", "four vapeur", "four combiné micro-ondes", "cuisinière", "micro-ondes")
_HOTTE = ("hotte",)

# « meta_title=True » : les synonymes du lot 3 de l'audit SEO + SEA (2026-12-11),
# inchangés. « proposer=False » : justes pour une partie des pièces seulement ou
# d'usage incertain, à activer en connaissance de cause.
NOMS_PAR_DEFAUT: List[Dict[str, Any]] = [
    # Lavage
    _n("joint de hublot", "manchette, soufflet", _LAVE_LINGE, meta_title=True),
    _n("manchette", "joint de hublot", _LAVE_LINGE, meta_title=True),
    _n("soufflet", "joint de hublot", _LAVE_LINGE, meta_title=True),
    _n("charbons moteur", "balais moteur", meta_title=True),
    _n("charbons", "balais", meta_title=True),
    _n("balais moteur", "charbons", meta_title=True),
    _n("aube", "releveur", _LINGE, meta_title=True),
    _n("aube de tambour", "releveur de linge", _LINGE),
    _n("verrou de porte", "sécurité de porte", _PORTE_VERROUILLEE, meta_title=True),
    _n("sécurité de porte", "verrou de porte", _PORTE_VERROUILLEE, meta_title=True),
    _n("tiroir à produits", "bac à lessive", _LAVE_LINGE, meta_title=True),
    _n("boîte à produits", "bac à lessive", _LAVE_LINGE, meta_title=True),
    _n("boîte à produit", "bac à lessive", _LAVE_LINGE),
    _n("bac à produits", "bac à lessive", _LAVE_LINGE),
    _n("bac à produit", "bac à lessive", _LAVE_LINGE),
    _n("boîte à produits", "distributeur de détergent", _VAISSELLE),
    _n("boîte à produit", "distributeur de détergent", _VAISSELLE),
    _n("panier supérieur", "panier du haut", _VAISSELLE),
    _n("panier inférieur", "panier du bas", _VAISSELLE),
    _n("panier à couverts", "range-couverts", _VAISSELLE, meta_title=True),
    _n("bras de lavage", "bras d'aspersion", _VAISSELLE, meta_title=True),
    _n("bras d'aspersion", "bras de lavage", _VAISSELLE, meta_title=True),
    _n("pompe de cyclage", "pompe de circulation, pompe de lavage", _VAISSELLE, meta_title=True),
    _n("pompe de vidange", "pompe d'évacuation", _LAVAGE),
    _n("tuyau de vidange", "tuyau d'évacuation", _LAVAGE),
    _n("tuyau d'arrivée d'eau", "tuyau d'alimentation", _LAVAGE),
    _n("tuyau arrivée d'eau", "tuyau d'alimentation", _LAVAGE),
    # Froid
    _n("balconnet", "étagère de porte", _FROID),
    _n("clayette", "étagère", _FROID, meta_title=True),
    _n("portillon freezer", "porte de freezer", _FROID),
    _n("fabrique à glaçons", "machine à glaçons", _FROID),
    # Cuisson
    _n("résistance de sole", "résistance inférieure", meta_title=True),
    _n("résistance sole", "résistance inférieure", _CUISSON),
    _n("résistance de voûte", "résistance supérieure", meta_title=True),
    _n("résistance de chaleur tournante", "résistance circulaire", _CUISSON),
    _n("résistance chaleur tournante", "résistance circulaire", _CUISSON),
    # Hotte
    _n("filtre à charbon", "filtre anti-odeurs", _HOTTE, meta_title=True),
    _n("filtres à charbon", "filtres anti-odeurs", _HOTTE),
    # Tous appareils
    _n("ampoule", "lampe", meta_title=True),
    _n("carte de puissance", "module de puissance"),
    _n("module de puissance", "carte de puissance"),
    _n("platine de puissance", "carte de puissance"),
    _n("microrupteur", "micro-interrupteur"),
    # À confirmer : jamais proposés tant que la case n'est pas cochée
    _n("durite", "tuyau", proposer=False, meta_title=True),
    _n("module de commande", "carte de commande", proposer=False),
    _n("carte de commande", "module de commande", proposer=False),
    _n("électrovanne", "vanne d'arrivée d'eau", _LAVAGE, proposer=False),
    _n("pressostat", "capteur de niveau d'eau", _LAVAGE, proposer=False),
    _n("bandeau de commande", "façade de commande", proposer=False),
    _n("bac à légumes", "tiroir à légumes", _FROID, proposer=False),
    _n("bougie d'allumage", "électrode d'allumage", ("cuisinière", "plaque", "four"), proposer=False),
    _n("condensateur antiparasites", "filtre antiparasite", proposer=False),
]

CONFIG_PAR_DEFAUT: Dict[str, Any] = {"noms": NOMS_PAR_DEFAUT}

_VOYELLES = "aeiouy"


def avec_second_libelle(donnees: Dict[str, Any]) -> Dict[str, Any]:
    """Données de fiche (SEOService.preparer_donnees_fiche) où le 2ᵉ libellé, s'il
    existe, tient lieu de libellé ; les données elles-mêmes sinon."""
    second = (donnees.get('second_libelle') or '').strip()
    return {**donnees, 'description': second} if second else donnees


def _cle_type(type_appareil: str) -> str:
    from .appellations_appareils import cle_type
    return cle_type(" ".join(str(type_appareil or "").split()))


def nettoyer_config(brute: Any) -> Dict[str, Any]:
    """Config valide. Absente ou illisible → défauts.

    La liste enregistrée fait foi : une ligne retirée par l'utilisateur ne revient
    pas. Une ligne sans expression ou sans autre nom est écartée, un doublon
    (même expression, mêmes types) aussi.
    """
    if not isinstance(brute, dict) or not isinstance(brute.get("noms"), list):
        return copy.deepcopy(CONFIG_PAR_DEFAUT)
    noms, vus = [], set()
    for ligne in brute["noms"]:
        if not isinstance(ligne, dict):
            continue
        expression = " ".join(str(ligne.get("expression") or "").split())
        bruts = ligne.get("noms")
        autres = [n for n in decouper_liste(
            ",".join(str(n) for n in bruts) if isinstance(bruts, list) else "")
            if plier(n) != plier(expression)]
        if not expression or not autres:
            continue
        types = []
        for t in ligne.get("types") if isinstance(ligne.get("types"), list) else []:
            t = _cle_type(t)
            if t and t not in types:
                types.append(t)
        cle = (plier(expression), frozenset(types))
        if cle in vus:
            continue
        vus.add(cle)
        noms.append({"expression": expression, "noms": autres, "types": types,
                     "proposer": ligne.get("proposer") is True,
                     "meta_title": ligne.get("meta_title") is True})
    return {"noms": noms}


class NomsPieces:
    """Autres noms d'une pièce d'après son libellé, selon la config (nettoyée ou non)."""

    def __init__(self, config: Any = None):
        self.config = nettoyer_config(config)
        # La plus longue d'abord ; à égalité, l'ordre de la liste (tri stable)
        self._lignes = [
            (re.compile(rf"(?<![\w-]){re.escape(plier(l['expression']))}(?![\w-])"),
             frozenset(l["types"]), l)
            for l in sorted(self.config["noms"], key=lambda l: -len(l["expression"]))]

    def _candidates(self, type_norm: str, usage: str):
        return ((motif, ligne) for motif, types, ligne in self._lignes
                if ligne[usage] and (not types or type_norm in types))

    def proposer(self, libelle: str, type_norm: str) -> str:
        """2ᵉ libellé proposé : l'expression remplacée par son premier autre nom, le
        reste du libellé gardé ; '' si aucune ne s'applique."""
        libelle = unicodedata.normalize("NFC", " ".join((libelle or "").split()))
        plie = plier(libelle)
        for motif, ligne in self._candidates(type_norm, "proposer"):
            m = motif.search(plie)
            nom = ligne["noms"][0]
            if m is None or plier(nom) in plie:
                continue
            avant, apres = libelle[:m.start()], libelle[m.end():]
            voyelle = plier(nom)[0] in _VOYELLES
            if plier(avant).endswith("d'") and not voyelle:
                avant = avant[:-2] + "de "              # « Douille d'ampoule » → « de lampe »
            elif re.search(r"(?:^|\s)de $", plier(avant)) and voyelle:
                avant = avant[:-2] + "'"                # « Support de clayette » → « d'étagère »
            propose = avant + nom + apres
            return propose[0].upper() + propose[1:]
        return ""

    def enrichir_title(self, libelle: str, type_norm: str) -> Optional[Tuple[str, str]]:
        """Libellé avec le 1ᵉʳ autre nom entre parenthèses, juste après l'expression
        qu'il double, et ce nom ; None si aucun ne s'applique."""
        libelle = unicodedata.normalize("NFC", libelle)
        plie = plier(libelle)
        for motif, ligne in self._candidates(type_norm, "meta_title"):
            m = motif.search(plie)
            nom = ligne["noms"][0]
            if m is None or plier(nom) in plie:
                continue
            return libelle[:m.end()] + f" ({nom})" + libelle[m.end():], nom
        return None
