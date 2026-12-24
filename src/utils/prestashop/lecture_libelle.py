"""
Caractéristiques écrites dans le libellé d'une pièce : « Résistance 2000W L23cm » →
Puissance 2000 W, Longueur 23 cm. Dans le doute, rien n'est lu : une valeur manquante se
choisit dans la liste, une valeur fausse partirait sur le site.
"""

import re
from decimal import Decimal
from typing import Iterable, List

from .caracteristiques import (CAPACITE, DIAMETRE, LONGUEUR, PUISSANCE, TENSION, Caracteristiques,
                               cle_valeur)

_N = r'\d+(?:[.,]\d+)?'
# Ni la fin d'un autre nombre, ni celle d'un modèle (« MZ-4600 W », « MR232 V.2 »)
_DEBUT = r'(?<![\w.,-])'
_UNITE = r'(mm|m/m|cm|m(?!/))\b'

# « 2000W », « 1400W + 1000W », « 1100/2450W », « 1600-900W », « 2,2 kW »
_PUISSANCE = re.compile(rf'{_DEBUT}({_N}(?:\s*k?W)?(?:\s*[/+-]\s*{_N}(?:\s*k?W)?)*)(?<=W)(?:atts?)?\b', re.I)
# « 230V », « 220/240V », « 110-240 V »
_TENSION = re.compile(rf'{_DEBUT}({_N})(?:\s*[-/]\s*({_N}))?\s*V(?:olts?)?\b(?!\.\d)', re.I)
_CAPACITE = re.compile(rf'{_DEBUT}({_N})\s*[\u00b5\u03bcu]F\b', re.I)
# « 0,47 µF + 2 x 25 nF » : plusieurs condensateurs en un
_CAPACITE_COMPOSEE = re.compile(rf'F\s*\+\s*\d|\d\s*x\s*{_N}\s*[\u00b5\u03bcumn]F\b', re.I)
_DIAMETRE = re.compile(rf'(?:[Øø⌀]|\bdiam(?:[èe]tre|\.)?)\s*:?\s*({_N})\s*{_UNITE}', re.I)
# « L » en majuscule seulement (« l » : largeur), jamais collé à un nombre (« 10L » : litres)
_LONGUEUR = re.compile(rf'(?:(?<![\w.,])L|\b[Ll]ong(?:ueur|\.)?|\bLONG(?:UEUR|\.)?)\s*[:=]?\s*({_N})\s*{_UNITE}')

_EN_MM = {'mm': Decimal(1), 'm/m': Decimal(1), 'cm': Decimal(10), 'm': Decimal(1000)}


def _nombre(texte: str) -> Decimal:
    return Decimal(texte.replace(',', '.'))


def _ecrire(nombre: Decimal, unite: str) -> str:
    """1000 → « 1000 mm », 27.20 → « 27,2 cm »."""
    texte = f'{nombre:f}'
    if '.' in texte:
        texte = texte.rstrip('0').rstrip('.')
    return f"{texte.replace('.', ',')} {unite}"


def _puissances(libelle: str) -> List[str]:
    valeurs = []
    for groupe in _PUISSANCE.finditer(libelle):
        for nombre, kilo in re.findall(rf'({_N})\s*(k?)', groupe.group(1), re.I):
            valeurs.append(_ecrire(_nombre(nombre) * 1000, 'W') if kilo else f"{nombre.replace('.', ',')} W")
    return valeurs


def _tensions(libelle: str) -> List[str]:
    return ['-'.join(n.replace('.', ',') for n in m.groups() if n) + ' V' for m in _TENSION.finditer(libelle)]


def _capacites(libelle: str) -> List[str]:
    if _CAPACITE_COMPOSEE.search(libelle):
        return []
    return [f"{m.group(1).replace('.', ',')} \u00b5F" for m in _CAPACITE.finditer(libelle)]


def _dimensions(motif, libelle: str, unite: str) -> List[str]:
    return [_ecrire(_nombre(m.group(1)) * _EN_MM[m.group(2).lower()] / _EN_MM[unite], unite)
            for m in motif.finditer(libelle)]


def caracteristiques_du_libelle(libelles: Iterable[str]) -> Caracteristiques:
    """Numéro → valeurs lues dans les libellés, sans doublon ; seulement celles trouvées."""
    lues: Caracteristiques = {}
    for libelle in filter(None, libelles):
        for ident, valeurs in ((PUISSANCE, _puissances(libelle)), (TENSION, _tensions(libelle)),
                               (CAPACITE, _capacites(libelle)),
                               (DIAMETRE, _dimensions(_DIAMETRE, libelle, 'mm')),
                               (LONGUEUR, _dimensions(_LONGUEUR, libelle, 'cm'))):
            for valeur in valeurs:
                if cle_valeur(valeur) not in map(cle_valeur, lues.get(ident, [])):
                    lues.setdefault(ident, []).append(valeur)
    return lues


__all__ = ['caracteristiques_du_libelle']
