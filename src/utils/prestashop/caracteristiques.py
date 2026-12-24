"""
Caractéristiques d'une fiche du site : celles que l'outil gère, leurs valeurs et la
traduction texte ↔ numéro.

Seules les caractéristiques de GEREES sont lues, proposées et écrites. Les autres
(anciennes, vouées à disparaître) restent telles quelles sur les fiches en ligne.
Elles sont désignées par leur numéro ; leur nom est lu sur le site, où il peut changer
(« Carte électronique » → « Type de carte »).

PrestaShop distingue les valeurs prédéfinies (listes communes à toutes les fiches) des
valeurs libres (propres à une fiche : enregistrer cette fiche dans le back-office les
supprime). Une valeur libre n'est donc jamais reprise pour une autre fiche.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

TYPE_PIECE, TYPE_APPAREIL = 42, 47
TYPE_CARTE, TYPE_FILTRE, TYPE_POMPE = 11, 44, 45
VUE_ECLATEE, MARQUE = 46, 48
PUISSANCE, TENSION, CAPACITE, DIAMETRE, LONGUEUR = 39, 40, 41, 43, 22

# Numéro → nom de repli (celui du site fait foi), dans l'ordre d'affichage
GEREES: Dict[int, str] = {
    TYPE_PIECE: "Type de pièce", TYPE_APPAREIL: "Type d'appareil",
    TYPE_CARTE: "Carte électronique", TYPE_FILTRE: "Type de filtre", TYPE_POMPE: "Type de pompe",
    MARQUE: "Marque", 49: "Pièce d'origine",
    PUISSANCE: "Puissance", TENSION: "Tension", CAPACITE: "Capacité", DIAMETRE: "Diamètre",
    LONGUEUR: "Longueur",
    21: "Forme", 30: "Position", VUE_ECLATEE: "Vue éclatée",
}
# Sous-types : affichés quand le type de pièce contient ce mot, sinon par « Ajouter… »
SOUS_TYPES = {TYPE_CARTE: 'carte', TYPE_FILTRE: 'filtre', TYPE_POMPE: 'pompe'}
# Jamais affichées d'office
SUR_DEMANDE = (VUE_ECLATEE,)

SEPARATEUR = " ; "           # entre deux valeurs (la virgule est dans « 1,05 µF »)

Caracteristiques = Dict[int, List[str]]          # numéro → valeurs (textes)


def cle_valeur(texte: str) -> str:
    """Même valeur malgré la casse, les espaces ou le signe micro (« 230v » = « 230 V »).
    La ponctuation compte : « 10,5 cm » n'est pas « 105 cm »."""
    return re.sub(r'\s+', '', (texte or '').replace('\u03bc', '\u00b5')).casefold()


@dataclass
class ValeursCaracteristique:
    nom: str
    predefinies: Dict[str, int] = field(default_factory=dict)    # texte → id
    textes: Dict[int, str] = field(default_factory=dict)         # id → texte (libres comprises)

    def ajouter(self, ident: int, texte: str, libre: bool) -> None:
        self.textes[ident] = texte
        if not libre:
            self.predefinies.setdefault(texte, ident)

    def trouver(self, texte: str) -> Optional[Tuple[str, int]]:
        """(écriture du site, id) de la valeur prédéfinie, None si elle n'existe pas."""
        if texte in self.predefinies:
            return texte, self.predefinies[texte]
        c = cle_valeur(texte)
        return next(((t, i) for t, i in self.predefinies.items() if c and cle_valeur(t) == c), None)

    def choix(self, avec_libres: bool) -> List[str]:
        """Valeurs à proposer. `avec_libres` : aussi les textes des valeurs libres (une
        valeur prédéfinie sera créée si l'une d'elles est choisie)."""
        vues = {cle_valeur(t): t for t in self.predefinies}
        if avec_libres:
            for t in self.textes.values():
                vues.setdefault(cle_valeur(t), t)
        return list(vues.values())


def abreger(textes: List[str], maximum: int) -> str:
    """« Bosch ; Siemens ; Neff et 9 autres » ; jamais « et 1 autre », aussi long que son nom."""
    if len(textes) <= maximum + 1:
        return SEPARATEUR.join(textes)
    return f"{SEPARATEUR.join(textes[:maximum])} et {len(textes) - maximum} autres"


def texte_valeur(valeurs: Optional[ValeursCaracteristique], ident: int) -> str:
    """Texte d'une valeur ; une valeur inconnue garde son numéro, pour ne pas la perdre."""
    return (valeurs.textes.get(ident) if valeurs else None) or f"valeur n° {ident}"


def liens_du_produit(produit: dict) -> List[Tuple[int, int]]:
    """[(caractéristique, valeur)] d'un produit lu en JSON."""
    return [(int(f['id']), int(f['id_feature_value']))
            for f in (produit.get('associations') or {}).get('product_features') or []]


def liens_du_xml(produit) -> List[Tuple[int, int]]:
    """[(caractéristique, valeur)] d'un élément <product>."""
    return [(int(n.findtext('id')), int(n.findtext('id_feature_value')))
            for n in produit.findall('associations/product_features/product_feature')
            if (n.findtext('id') or '').strip() and (n.findtext('id_feature_value') or '').strip()]


def textes_des_liens(liens: Iterable[Tuple[int, int]],
                     referentiel: Dict[int, ValeursCaracteristique]) -> Caracteristiques:
    """Caractéristiques gérées et présentes sur le site → leurs valeurs ([] : aucune)."""
    resultat: Caracteristiques = {i: [] for i in GEREES if i in referentiel}
    for id_car, id_valeur in liens:
        if id_car in resultat:
            resultat[id_car].append(texte_valeur(referentiel[id_car], id_valeur))
    return resultat


def resume(caracteristiques: Caracteristiques, referentiel: Dict[int, ValeursCaracteristique],
           ordre: Optional[Caracteristiques] = None) -> str:
    """« Puissance : 1000 W » par ligne, sans les vides. `ordre` : valeurs d'avant ; les
    mêmes valeurs dans un autre ordre donnent alors le même texte."""
    lignes = []
    for id_car in GEREES:
        valeurs = [v for v in caracteristiques.get(id_car) or [] if v]
        avant = (ordre or {}).get(id_car) or []
        if {cle_valeur(v) for v in valeurs} == {cle_valeur(v) for v in avant}:
            valeurs = avant
        if valeurs:
            nom = referentiel[id_car].nom if id_car in referentiel else GEREES[id_car]
            lignes.append(f"{nom} : {SEPARATEUR.join(valeurs)}")
    return '\n'.join(lignes)


def remplacer_dans_xml(produit, gerees: Iterable[int], liens: Iterable[Tuple[int, int]]) -> None:
    """Remplace dans <product> les valeurs des caractéristiques `gerees` ; toutes les
    autres restent, PrestaShop réécrivant la liste entière."""
    import xml.etree.ElementTree as ET
    associations = produit.find('associations')
    if associations is None:
        associations = ET.SubElement(produit, 'associations')
    liste = associations.find('product_features')
    if liste is None:
        liste = ET.SubElement(associations, 'product_features')
    gerees = {str(i) for i in gerees}
    for noeud in list(liste):
        if (noeud.findtext('id') or '').strip() in gerees:
            liste.remove(noeud)
    for id_car, id_valeur in liens:
        noeud = ET.SubElement(liste, 'product_feature')
        ET.SubElement(noeud, 'id').text = str(int(id_car))
        ET.SubElement(noeud, 'id_feature_value').text = str(int(id_valeur))
