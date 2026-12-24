"""
Autres noms des pièces, pour ne pas répéter partout le même libellé

« Joint de hublot » se dit aussi « manchette ». Les textes générés d'une pièce se
partagent deux libellés (décision client 2026-12-23) :
- nom de la fiche (titre de la page) et méta title : le libellé ;
- titre dans la description et méta description : l'autre (`avec_second_libelle`).

L'autre est choisi tout seul : le 2ᵉ libellé de la pièce (`pieces.second_libelle`)
s'il est rempli, sinon une variante automatique (`libelle_auto`, calculée par
SEOService) : 2ᵉ libellé d'une pièce de même libellé, s'il ne dit rien de propre à
cette pièce (`ajoute_donnee_technique`), ou synonyme de la table ci-dessous
(onglet « Pièces » de la configuration des exports). Sans rien de tout cela, le
libellé partout, comme avant.

La variante part en ligne sans relecture : l'expression est remplacée par son
autre nom, les adjectifs accordés, et `proposer` s'abstient au moindre doute
(genre inconnu, adjectif qui peut se rapporter à un autre mot, mot répété).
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
from typing import Any, Dict, Iterator, List, Optional, Tuple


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
    _n("filtre à charbon actif", "filtre anti-odeurs", _HOTTE),
    _n("filtres à charbon actif", "filtres anti-odeurs", _HOTTE),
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


# Genre du premier mot d'un nom de pièce (sans accent, au singulier)
_MASCULINS = frozenset("""
    bac balai balconnet bandeau boitier bouton bras capteur charbon condensateur couvercle
    distributeur filtre flexible joint micro-interrupteur microrupteur module moteur panier
    portillon pressostat range-couverts releveur ressort soufflet support tambour thermostat
    tiroir tube tuyau ventilateur verre verrou""".split())
_FEMININS = frozenset("""
    ampoule aube boite bougie carte charniere clayette courroie cuve durite electrode
    electrovanne etagere fabrique facade glace grille helice lampe machine manchette plaque
    platine poignee pompe porte resistance roue roulette securite sonde turbine vanne vitre
    """.split())

# Adjectifs courants des libellés : masculin → féminin (« -é » → « -ée » est géré à part)
_ADJECTIFS = {m: f for m, f in (paire.split("/") for paire in """
    supérieur/supérieure inférieur/inférieure intérieur/intérieure extérieur/extérieure
    antérieur/antérieure postérieur/postérieure complet/complète central/centrale
    latéral/latérale droit/droite blanc/blanche noir/noire gris/grise bleu/bleue vert/verte
    transparent/transparente actif/active court/courte long/longue grand/grande petit/petite
    universel/universelle neuf/neuve plein/pleine rond/ronde plat/plate""".split())}
_PAS_ADJECTIFS = frozenset(("cote", "securite", "cle", "unite", "capacite", "qualite", "degre"))
# Au-delà d'un de ces mots, un adjectif peut se rapporter à autre chose
_LIAISONS = frozenset("a au aux avec d de des du en et l la le les par pour sans sur".split())


def avec_second_libelle(donnees: Dict[str, Any]) -> Dict[str, Any]:
    """Données de fiche (SEOService.preparer_donnees_fiche) où l'autre libellé tient
    lieu de libellé : le 2ᵉ de la pièce, sinon la variante automatique ; les données
    elles-mêmes sans l'un ni l'autre."""
    autre = ((donnees.get('second_libelle') or '').strip()
             or (donnees.get('libelle_auto') or '').strip())
    return {**donnees, 'description': autre} if autre else donnees


def ajoute_donnee_technique(libelle: str, autre: str) -> bool:
    """`autre` contient-il un chiffre, un code ou un sigle absent de `libelle` ?

    « Manchette » nomme autrement tout « Joint de hublot » ; « Boitier de commande
    MR359 » ou « Résistance circulaire 1600W » décrivent une seule pièce : les donner
    à une autre inventerait une information. Un texte tout en capitales n'a pas de
    sigle reconnaissable : seuls ses chiffres comptent."""
    connus = set(re.findall(r"\w+", plier(libelle or "")))
    autre = unicodedata.normalize("NFC", autre or "")
    tout_en_capitales = autre.isupper()
    return any(plier(mot) not in connus
               and (any(c.isdigit() for c in mot) or (mot.isupper() and not tout_en_capitales))
               for mot in re.findall(r"\w+", autre))


def _genre(nom: str) -> Optional[str]:
    mot = plier(nom).split()[0]
    for forme in (mot, mot[:-1] if mot.endswith("s") else mot):
        if forme in _MASCULINS:
            return "m"
        if forme in _FEMININS:
            return "f"
    return None


def _formes(mot: str) -> Optional[Tuple[str, str]]:
    """(masculin, féminin) d'un adjectif variable, au nombre du mot ; None sinon."""
    pluriel = "s" if mot.endswith("s") and plier(mot) != "gris" else ""
    seul = mot[:-1] if pluriel else mot
    for m, f in _ADJECTIFS.items():
        if plier(seul) in (plier(m), plier(f)):
            return m + ("" if m.endswith("s") else pluriel), f + pluriel
    radical = re.fullmatch(r"(.{2,}é)e?", seul)
    if radical and plier(seul) not in _PAS_ADJECTIFS:
        return radical[1] + pluriel, radical[1] + "e" + pluriel
    return None


def _accorder_suite(expression: str, nom: str, avant: str, apres: str) -> Optional[str]:
    """Suite du libellé accordée avec `nom`, qui remplace `expression` ; None quand
    l'accord n'est pas sûr."""
    genre = _genre(nom)
    if genre and genre == _genre(expression):
        return apres
    if re.search(r"(?:^|\s)(?:du|au|le|la|un|une|l')\s*$", plier(avant)):
        return None                                     # « Poignée du portillon freezer »
    resultat, fin, loin, precedent = "", 0, bool(avant.strip()), ""
    for m in re.finditer(r"[^\W\d_]+(?:-[^\W\d_]+)*", apres):
        mot = m[0]
        loin = loin or bool(re.search(r"[+/(,;]", apres[fin:m.start()])) or plier(mot) in _LIAISONS
        formes = None if precedent == "cote" else _formes(mot)      # « côté droit »
        if formes:
            if loin or genre is None or not mot.islower():
                return None
            mot = formes[genre == "f"]
        resultat += apres[fin:m.start()] + mot
        fin, precedent = m.end(), plier(m[0])
    return resultat + apres[fin:]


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
        """Variante du libellé, utilisable telle quelle : une expression remplacée par
        son premier autre nom qui convient, le reste gardé et accordé ; '' si aucune."""
        libelle = unicodedata.normalize("NFC", " ".join((libelle or "").split()))
        return next((v for motif, ligne in self._candidates(type_norm, "proposer")
                     for v in self._variantes(libelle, motif, ligne)), "")

    def est_variante(self, libelle: str, autre: str) -> bool:
        """`autre` est-il une variante de `libelle`, quel que soit l'appareil ? (relecture
        d'une fiche publiée avec la variante dans sa description)"""
        libelle = unicodedata.normalize("NFC", " ".join((libelle or "").split()))
        cible = plier(" ".join((autre or "").split()))
        return bool(cible) and any(
            plier(v) == cible for motif, _, ligne in self._lignes if ligne["proposer"]
            for v in self._variantes(libelle, motif, ligne))

    @staticmethod
    def _variantes(libelle: str, motif, ligne) -> Iterator[str]:
        plie = plier(libelle)
        m = motif.search(plie)
        if m is None or any(plier(nom) in plie for nom in ligne["noms"]):
            return                          # « Manchette joint de hublot » : déjà les deux
        avant, reste = libelle[:m.start()], libelle[m.end():]
        for nom in ligne["noms"]:
            nom_plie, apres = plier(nom), reste
            # « Balconnet de porte » → « Étagère de porte », pas « … de porte de porte »
            mots = nom_plie.split()
            for n in range(len(mots) - 1, 0, -1):
                queue = " " + " ".join(mots[-n:])
                if n > 1 and re.match(re.escape(queue) + r"(?![\w-])", plier(apres)):
                    apres = apres[len(queue):]
                    break
            # Mot déjà présent ailleurs : « Verrou + sécurité de porte », « … porte bouteilles »
            autour = re.findall(r"\w+", plier(avant + " " + apres))
            if mots[0] in autour or re.match(rf"\W*{re.escape(mots[-1])}(?!\w)", plier(apres)):
                continue
            apres = _accorder_suite(ligne["expression"], nom, avant, apres)
            if apres is None:
                continue
            debut, voyelle = avant, nom_plie[0] in _VOYELLES
            if plier(debut).endswith("d'") and not voyelle:
                debut = debut[:-2] + "de "              # « Douille d'ampoule » → « de lampe »
            elif re.search(r"(?:^|\s)de $", plier(debut)) and voyelle:
                debut = debut[:-2] + "'"                # « Support de clayette » → « d'étagère »
            variante = debut + nom + apres
            yield variante[0].upper() + variante[1:]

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
