"""
Marque collée dans une référence d'appareil (ménage des marques, 2026-11-24).

Des PDF fournisseurs écrivent la marque dans la référence : « SMEG ST995 » en
référence modèle, « ST995 SMEG » en référence commerciale (≈ 3 900 appareils en
base, une soixantaine de marques). La fiche du site affiche alors
« Smeg ST995 SMEG ».

Règle : un mot (ou une suite de mots) en tête ou en fin de référence, séparé par
un espace, est retiré **s'il est la marque de l'appareil**, comparé sans casse,
accents, espaces ni tirets (« GLEMGAS » = « Glem Gas »). Garde-fous :

- jamais collé sans espace (« SMEGST2FABBL2 » reste tel quel : « FAR123 »
  pourrait être une vraie référence Far) ;
- ce qui reste doit contenir un chiffre (une référence, pas un mot) ;
- un mot qui n'est pas la marque (« SOG » sur Haier, « WELCO » sur Welcome) ne
  bouge pas ;
- chauffage (`TypesAppareils.DESIGNATIONS_DE_GAMME`) : la référence commerciale
  est une désignation de gamme (« SAUTER VENISE VENTILO 1500 W »), jamais
  touchée ; sans type connu, une désignation (3 mots ou plus, le premier sans
  chiffre) ne l'est pas non plus.

Module pur : aucune dépendance Qt ni base. Utilisé par l'import (les deux
chemins) et par la liste figée du ménage (`scripts/menage_marques.py`).
"""

import re
import unicodedata
from functools import lru_cache
from typing import Optional

from ..core.constants import TypesAppareils

# Une marque de plus de trois mots n'existe pas en base
_MOTS_MAX = 3

SEPARATEURS = re.compile(r"[\s\-_.&+']")


def cle_marque(valeur: str) -> str:
    """Clé de comparaison d'une marque ou d'un type : sans casse, accents, espaces ni
    ponctuation de liaison. Seule écriture de cette règle, utilisée aussi par les
    services (casse, ménage des marques, restauration des références).

    Deux fonctions du même nom suivent d'autres règles, volontairement :
    `agora.conversion` (lettres seules) et `lecteur_fiche.lecteur` (garde espaces
    et tirets)."""
    decomposee = unicodedata.normalize('NFKD', valeur or '')
    sans_accents = ''.join(c for c in decomposee if not unicodedata.combining(c))
    return SEPARATEURS.sub('', sans_accents.lower())


def retirer_marque_collee(reference: Optional[str], marque: Optional[str],
                          type_appareil: Optional[str] = None) -> str:
    """Référence sans la marque collée en tête ou en fin ; inchangée sinon.

    Args:
        type_appareil: None = inconnu de l'appelant (aucune garde de type) ;
            '' = appareil sans type (garde « désignation ») ; sinon le type.

    >>> retirer_marque_collee('SMEG ST995', 'Smeg')
    'ST995'
    >>> retirer_marque_collee('XHD540IX GLEMGAS', 'Glem Gas')
    'XHD540IX'
    >>> retirer_marque_collee('SAUTER VENISE VENTILO 1500 W', 'Sauter', 'Chauffage')
    'SAUTER VENISE VENTILO 1500 W'
    """
    reference = (reference or '').strip()
    cle = cle_marque(marque or '')
    if not reference or not cle:
        return reference
    if (type_appareil or '').strip() in TypesAppareils.DESIGNATIONS_DE_GAMME:
        return reference
    mots = reference.split()
    if len(mots) < 2:
        return reference
    for n in range(1, min(_MOTS_MAX, len(mots) - 1) + 1):
        if cle_marque(''.join(mots[:n])) == cle:
            return _si_reference(mots[n:], reference, type_appareil)
        if cle_marque(''.join(mots[-n:])) == cle:
            return _si_reference(mots[:-n], reference, type_appareil)
    return reference


def _si_reference(reste: list, origine: str, type_appareil: Optional[str]) -> str:
    """Le reste s'il ressemble à une référence, sinon l'origine."""
    texte = ' '.join(reste)
    if not any(c.isdigit() for c in texte):
        return origine
    sans_type = type_appareil is not None and not type_appareil.strip()
    if sans_type and len(reste) >= 3 and not any(c.isdigit() for c in reste[0]):
        return origine          # désignation de gamme d'un appareil sans type
    return texte


# ── Comparaison sans la marque collée (import, 2026-12-14) ──────────────────
#
# Les références d'appareils sont gardées telles qu'importées (« AVEA AC56E »).
# Pour ne pas créer de doublon d'un appareil déjà en base sous une autre forme
# (« AC56E » marque Avea, issu du ménage ou d'une autre source), l'import compare
# aussi les références SANS la marque collée. Rien n'est réécrit : seule la
# comparaison ignore le mot de marque.

@lru_cache(maxsize=None)
def _cle_marque_memo(valeur: str) -> str:
    return cle_marque(valeur)


def _marques_candidates(reference: str):
    """Mots en tête ou en fin de référence pouvant être une marque collée."""
    mots = reference.split()
    for n in range(1, min(_MOTS_MAX, len(mots) - 1) + 1):
        yield ' '.join(mots[:n])
        yield ' '.join(mots[-n:])


def cles_sans_marque(ref_modele: Optional[str], commercial_ref: Optional[str],
                     marque: Optional[str], type_appareil: Optional[str] = None):
    """Clés de comparaison (marque, réf. modèle, réf. commerciale) sans la marque
    collée, en majuscules, chacune avec un drapeau « un mot a été retiré ».

    Marque connue : une seule clé, pour cette marque (drapeau faux si rien n'est
    collé). Marque vide : une clé par mot de tête ou de fin qui, retiré, laisse
    une référence ; la marque de l'appareil retrouvé devra être celle-là.

    >>> cles_sans_marque('AVEA AC56E', 'AC56E AVEA', '')
    [('avea', 'AC56E', 'AC56E', True)]
    >>> cles_sans_marque('AC56E', 'AC56E', 'Avea')
    [('avea', 'AC56E', 'AC56E', False)]
    """
    rm = (ref_modele or '').strip()
    rc = (commercial_ref or '').strip()
    if not rm and not rc:
        return []
    cle = _cle_marque_memo((marque or '').strip())
    if cle:
        marques = {cle: marque}
    else:
        marques = {}
        for ref in (rm, rc):
            if ' ' in ref:
                for mot in _marques_candidates(ref):
                    c = _cle_marque_memo(mot)
                    if c:
                        marques.setdefault(c, mot)
    cles = []
    for c, m in marques.items():
        srm = retirer_marque_collee(rm, m, type_appareil) if ' ' in rm else rm
        src = retirer_marque_collee(rc, m, type_appareil) if ' ' in rc else rc
        retire = (srm, src) != (rm, rc)
        if not cle and not retire:
            continue            # marque inconnue et rien de retiré : pas une clé
        cles.append((c, srm.upper(), src.upper(), retire))
    return cles
