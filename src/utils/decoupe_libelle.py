"""
Découpage d'un libellé de pièce en blocs valorisés, pour le méta title

Quand le title dépasse, on ne coupe plus le libellé depuis la fin : chaque bloc
reçoit une valeur (ce qu'il apporte à l'acheteur qui cherche la pièce) et le
générateur garde l'assemblage qui tient et vaut le plus (seo_generator).
Audit SEO + SEA du 2026-12-11 sur 600 fiches réelles : la coupe depuis la fin
retirait le mot qui distingue la pièce (« Electrovanne de régénération » →
« Electrovanne ») et gardait les cotes et codes usine en sacrifiant les marques
(« Joint de palier 40,2 x 72 x 10/13,5 lave-linge AEG »).

Blocs, du plus précieux au plus jetable :
- tête : le premier mot, toujours gardé ;
- complément : le 1ᵉʳ groupe prépositionnel (« de régénération », « à charbon ») ;
- position (« inférieur », « gauche »…) et groupes prépositionnels suivants ;
- mot : tout autre mot du libellé (« stéatite », « programmé ») ;
- caractéristique recherchée : puissance (2400W), µF, N, L ; 1ᵉʳ code (K59-L2677,
  E14, MR303) ;
- mot faible : « complet », « universel », couleur ;
- accessoire : groupe introduit par « + », « avec », « et », « ou » ;
- bruit : cotes, tensions, intensités, ohms, degrés, codes suivants, parenthèses ;
- sigle interne (« SAV N317 », « HYB. ») : jamais repris.

Chaque bloc a un parent : il n'est gardé que si son parent l'est. Les mots et
groupes s'enchaînent (« Bague de bras de lavage supérieur » ne devient jamais
« Bague de lavage ») ; codes, cotes et mots faibles se rattachent au dernier mot
fort et se retirent indépendamment.
"""

import re
from dataclasses import dataclass
from typing import List, Optional

# Valeurs des blocs (le type d'appareil et les marques 2-3 se comparent à elles,
# voir SEOGenerator.VALEURS_TITLE)
TETE = float("inf")
COMPLEMENT = 10.0
POSITION = 6.0
GROUPE = 6.0
MOT = 5.0
# Au-dessus des marques 2 et 3 réunies (4,5) : « Courroie striée 1324 PJE5 »
# vaut mieux que deux marques de plus (audit 2026-12-11)
CARACTERISTIQUE = 4.6
FAIBLE = 2.0
ACCESSOIRE = 1.2
BRUIT = 0.5
SIGLE = 0.0
# Valeur à partir de laquelle un bloc compte comme du sens (mot, groupe, position) :
# un « de » n'est retiré que pour en garder plus, jamais pour un code ou une cote
SENS = MOT

PREPOSITIONS = {"de", "du", "des", "à", "au", "aux", "en", "sur", "sous", "pour", "par",
                "sans", "dans"}
# Prépositions qu'on peut retirer pour garder un qualificatif (« Electrovanne
# régénération ») : décision client 2026-12-11, jamais pour gagner une marque
CONTRACTABLES = {"de", "du"}
ARTICLES = {"la", "le", "les", "l'", "l’", "un", "une", "son", "sa", "ses"}
CONNECTEURS = {"+", "&", "/", "avec", "et", "ou"}
# Tiret isolé : simple séparateur, écarté (« Kit réparation - joint du bol »)
SEPARATEURS = {"-", "–"}
INTRODUCTEURS_CODE = {"series", "série", "séries", "serie", "type", "modèle", "modele",
                      "ref", "ref.", "réf", "réf."}
SIGLES = {"HYB", "HYB.", "ASIC", "RFI", "OPTO"}
POSITIONS = {
    "inférieur", "inférieure", "inférieurs", "inférieures", "inferieur", "inferieure",
    "supérieur", "supérieure", "supérieurs", "supérieures", "superieur", "superieure",
    "intermédiaire", "intermédiaires", "gauche", "droit", "droite", "droits", "droites",
    "avant", "arrière", "arriere", "central", "centrale", "centraux", "haut", "bas",
    "latéral", "latérale", "frontal", "frontale", "extérieur", "extérieure",
    "intérieur", "intérieure",
}
FAIBLES = {
    "complet", "complète", "complets", "complètes", "universel", "universelle",
    "modulaire", "assemblage", "assemblé", "assemblée", "assemblés", "assemblées",
    "monté", "montée", "neuf", "neuve", "standard", "blanc", "blanche", "noir", "noire",
    "gris", "grise", "anthracite", "inox", "chromé", "chromée", "beige", "argent",
    "transparent", "transparente",
}
UNITES = {"v", "a", "hz", "ohm", "ohms", "kohm", "kohms", "kω", "ω", "mm", "cm", "m", "°",
          "°c", "bar", "bars", "w", "kw", "µf", "uf", "n", "l"}

_NOMBRE = r"\d+(?:[.,]\d+)?(?:/\d+(?:[.,]\d+)?)*"
_RE_CARACTERISTIQUE = re.compile(rf"^{_NOMBRE}\s?(?:w|kw|µf|uf|n|l)$", re.I)
_RE_MESURE = re.compile(
    rf"^(?:Ø|ø)?{_NOMBRE}(?:\s?(?:[x×*]\s?{_NOMBRE})+)?\s?"
    r"(?:v|a|hz|ohms?|kohms?|kω|ω|mm|cm|m|°c?|bars?)$", re.I)
_RE_DIMENSION = re.compile(rf"^(?:Ø|ø){_NOMBRE}$|^{_NOMBRE}(?:\s?[x×*]\s?{_NOMBRE})+(?:mm|cm)?$", re.I)
_RE_NOMBRE = re.compile(rf"^{_NOMBRE}$")


@dataclass
class Bloc:
    texte: str
    valeur: float
    parent: Optional[int]          # indice du bloc dont il dépend (None : la tête)
    contracte: Optional[str] = None  # texte sans sa préposition, si permis
    fort: bool = False             # mot ou groupe : sert de parent aux suivants


def _nu(mot: str) -> str:
    return mot.strip(",;:")


def _est_code(mot: str) -> bool:
    m = _nu(mot)
    if not m:
        return False
    a_chiffre = any(c.isdigit() for c in m)
    a_lettre = any(c.isalpha() for c in m)
    if a_chiffre and a_lettre:
        return True
    if a_chiffre and len(re.sub(r"\D", "", m)) >= 3:
        return True                      # « 1324 », « 0544 », « 8+16 »
    lettres = re.sub(r"[-./]", "", m)           # « AB-LC », « HYB. »
    return len(lettres) >= 2 and lettres.isalpha() and lettres.isupper()


def _est_majuscules(mot: str) -> bool:
    m = _nu(mot).rstrip(".")
    return len(m) >= 2 and m.isalpha() and m.isupper()


def _jetons(libelle: str) -> List[str]:
    """Mots du libellé, avec les mesures en plusieurs mots réunies
    (« 22 Kohms », « 40,2 x 72 x 10/13,5 », « L 500 mm »)."""
    mots = libelle.split()
    jetons: List[str] = []
    i = 0
    while i < len(mots):
        mot = mots[i]
        if _RE_NOMBRE.match(_nu(mot)) or _RE_DIMENSION.match(_nu(mot)):
            j = i
            # Dimensions « 40,2 x 72 x 10/13,5 »
            while (j + 2 < len(mots) and mots[j + 1].lower() in ("x", "×", "*")
                   and _RE_NOMBRE.match(_nu(mots[j + 2]).rstrip("mc"))):
                j += 2
            # Plage « 50 > 300° », « 30 à 90 °C »
            if (j + 2 < len(mots) and mots[j + 1] in (">", "<", "à", "-", "/")
                    and re.match(r"^\d", mots[j + 2])):
                j += 2
            # Unité séparée « 22 Kohms », « 2400 W »
            if j + 1 < len(mots) and _nu(mots[j + 1]).lower() in UNITES:
                j += 1
            mot = " ".join(mots[i:j + 1])
            i = j
        jetons.append(mot)
        i += 1
    return jetons


def _nature(jeton: str) -> str:
    nu = _nu(jeton)
    if " " in nu and re.match(r"^\d", nu):
        return "bruit"                   # plage, cote en plusieurs mots
    if len(nu) == 1 and nu.isalpha() and nu.isupper():
        return "sigle"                   # lettre isolée : « L 500 mm », « POLY V »
    if _RE_CARACTERISTIQUE.match(nu):
        return "caracteristique"
    if _RE_MESURE.match(nu) or _RE_DIMENSION.match(nu):
        return "bruit"
    if _est_code(jeton):
        return "code"
    return "mot"


def decouper(libelle: str) -> List[Bloc]:
    """Blocs du libellé dans l'ordre, la tête (premier mot) en premier."""
    jetons = _jetons(libelle)
    if not jetons:
        return []
    blocs: List[Bloc] = [Bloc(jetons[0], TETE, None, fort=True)]
    dernier_fort = 0
    complement_vu = False
    code_vu = False
    i = 1
    while i < len(jetons):
        jeton = jetons[i]
        bas = jeton.lower()

        if jeton in SEPARATEURS:
            i += 1
            continue

        # Parenthèse : un seul bloc jusqu'à la fermante
        if jeton.startswith("("):
            j = i
            while j < len(jetons) - 1 and ")" not in jetons[j]:
                j += 1
            blocs.append(Bloc(" ".join(jetons[i:j + 1]), BRUIT, dernier_fort))
            i = j + 1
            continue

        # Sigle interne : jamais repris (« SAV N317 », « HYB. »)
        if _nu(jeton).upper() == "SAV" and _est_majuscules(jeton):
            fin = i + 1 if i + 1 < len(jetons) and _est_code(jetons[i + 1]) else i
            blocs.append(Bloc(" ".join(jetons[i:fin + 1]), SIGLE, dernier_fort))
            i = fin + 1
            continue
        if _nu(jeton) in SIGLES:
            blocs.append(Bloc(jeton, SIGLE, dernier_fort))
            i += 1
            continue

        # Accessoire : « + joint », « avec son support », « et anode », « ou supérieur »
        if bas in CONNECTEURS or (jeton.startswith("+") and len(jeton) > 1):
            j = i + 1
            while (j < len(jetons) and jetons[j].lower() not in CONNECTEURS
                   and jetons[j] not in SEPARATEURS
                   and not jetons[j].startswith(("+", "("))
                   and (j == i + 1 or _nature(jetons[j]) == "mot")):
                j += 1
            # Les codes qui suivent s'y rattachent (« avec poignée IX/IQ77 »)
            blocs.append(Bloc(" ".join(jetons[i:j]), ACCESSOIRE, 0, fort=True))
            dernier_fort = len(blocs) - 1
            i = j
            continue

        # Groupe prépositionnel : « de régénération », « d'arrivée », « de 2 charnières »
        elide = bas[:2] in ("d'", "d’", "l'", "l’") and len(bas) > 2
        if bas in PREPOSITIONS or elide:
            if not elide and i + 1 >= len(jetons):
                i += 1                   # préposition finale sans nom : écartée
                continue
            if elide:
                j, contracte = i, None
            else:
                j = i + 1
                while j < len(jetons) - 1 and (jetons[j].lower() in ARTICLES
                                               or _RE_NOMBRE.match(_nu(jetons[j]))):
                    j += 1
                j = min(j, len(jetons) - 1)
                # Seul le 1ᵉʳ complément se contracte (« Tiroir congélation
                # inférieur », jamais « Bague de bras lavage »)
                contracte = (jetons[j] if bas in CONTRACTABLES and j == i + 1
                             and not complement_vu else None)
            texte = " ".join(jetons[i:j + 1])
            if not elide and _nature(jetons[j]) in ("bruit", "caracteristique"):
                # « de 50 > 300° », « de 2400W » : une mesure, pas un complément
                nature = _nature(jetons[j])
                blocs.append(Bloc(texte, BRUIT if nature == "bruit" else CARACTERISTIQUE,
                                  dernier_fort))
                i = j + 1
                continue
            valeur = GROUPE if complement_vu else COMPLEMENT
            complement_vu = True
            blocs.append(Bloc(texte, valeur, dernier_fort, contracte, fort=True))
            dernier_fort = len(blocs) - 1
            i = j + 1
            continue

        nature = _nature(jeton)
        introduit = (bas in INTRODUCTEURS_CODE and i + 1 < len(jetons)
                     and _nature(jetons[i + 1]) in ("code", "sigle"))
        if nature == "code" or introduit:
            # « series 5R/5T/AFE/M/R », « type H » : le mot et son code ensemble ;
            # « 1287 H8 », « BP27 BP60 », « MES F61-12 » : deux codes voisins
            # n'en font qu'un (profil de courroie, double référence)
            j = i
            if introduit or (i + 1 < len(jetons) and _nature(jetons[i + 1]) == "code"
                             and _nu(jetons[i + 1]) not in SIGLES | {"SAV"}):
                j = i + 1
            # Codes suivants : du bruit pour l'acheteur, jamais repris (audit
            # 2026-12-11 : « Sécurité thermique Campini AB-LC », « … SF pour »)
            valeur = SIGLE if code_vu else CARACTERISTIQUE
            code_vu = True
            blocs.append(Bloc(" ".join(jetons[i:j + 1]), valeur, dernier_fort))
            i = j + 1
            continue
        if nature == "caracteristique":
            blocs.append(Bloc(jeton, CARACTERISTIQUE, dernier_fort))
        elif nature == "bruit":
            blocs.append(Bloc(jeton, BRUIT, dernier_fort))
        elif nature == "sigle":
            blocs.append(Bloc(jeton, SIGLE, dernier_fort))
        elif _nu(bas) in FAIBLES:
            blocs.append(Bloc(jeton, FAIBLE, dernier_fort))
        else:
            valeur = POSITION if _nu(bas) in POSITIONS else MOT
            blocs.append(Bloc(jeton, valeur, dernier_fort, fort=True))
            dernier_fort = len(blocs) - 1
        i += 1
    return _fusionner_bruit(blocs)


def _fusionner_bruit(blocs: List[Bloc]) -> List[Bloc]:
    """Bruits voisins de même parent réunis en un bloc : moins d'assemblages à
    comparer, et ils partent ou restent ensemble (« 8+16 S11 C11 SR52 »)."""
    fusion: List[Bloc] = []
    for bloc in blocs:
        prec = fusion[-1] if fusion else None
        if (prec is not None and 0 < bloc.valeur <= BRUIT and 0 < prec.valeur <= BRUIT
                and prec.parent == bloc.parent):
            prec.texte += " " + bloc.texte
            continue
        # Les indices de parent suivent la liste fusionnée
        fusion.append(bloc)
    if len(fusion) != len(blocs):
        # Recalcule les parents : indice dans la liste fusionnée du même bloc fort
        index = {id(b): k for k, b in enumerate(fusion)}
        ancien = {k: id(b) for k, b in enumerate(blocs)}
        for b in fusion:
            if b.parent is not None:
                b.parent = index[ancien[b.parent]]
    return fusion
