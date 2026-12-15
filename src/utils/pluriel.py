"""Accord en nombre des messages : « 3 compatibilités envoyées » plutôt que « 3 compatibilité(s) envoyée(s) ».

Règle française : 0 et 1 au singulier, pluriel à partir de 2.

Le pluriel automatique accorde chaque mot du groupe donné, sauf « non », et s'arrête à la
première préposition (« à valider », « d'EveryParts » restent tels quels). Mieux vaut n'y mettre
que les mots qui s'accordent (nom + adjectifs/participes), le reste du message en dehors.
    f"{accorder(n, 'fiche ajoutée')} depuis minuit, {forme(n, 'envoyée')} demain"
Pour un pluriel irrégulier ou un groupe coupé par un mot invariable, donner le pluriel en entier :
    accorder(n, "modèle inconnu d'EveryParts écarté", "modèles inconnus d'EveryParts écartés")
"""

from typing import Optional


# Mots qui ne prennent jamais la marque du pluriel (« lignes non importées »)
_INVARIABLES = {'non'}
# Prépositions : ce qui suit est un complément, qui garde son propre nombre
# (« propositions à valider », « lignes pour le CSV ») ; l'accord s'arrête là
_PREPOSITIONS = {'à', 'au', 'aux', 'de', 'du', 'des', 'en', 'pour', 'sans', 'sur', 'par',
                 'avec', 'dans', 'chez', 'sous', 'entre', 'vers'}


def _pluriel_groupe(singulier: str) -> str:
    mots = singulier.split(' ')
    for i, mot in enumerate(mots):
        bas = mot.lower()
        if bas in _PREPOSITIONS or bas.startswith(("d'", "d’")):
            break
        if bas not in _INVARIABLES:
            mots[i] = _pluriel_mot(mot)
    return ' '.join(mots)


def _pluriel_mot(mot: str) -> str:
    if not mot or mot[-1] in 'sxzSXZ.' or not mot[-1].isalpha():
        return mot                                   # déjà pluriel, abréviation (« réf. »)…
    if mot.endswith(('eau', 'eu')):
        return mot + 'x'
    return mot + 's'


def forme(n: int, singulier: str, pluriel: Optional[str] = None) -> str:
    """Les mots seuls, accordés à n (sans le nombre)."""
    if n is not None and n > 1:
        return pluriel if pluriel is not None else _pluriel_groupe(singulier)
    return singulier


def accorder(n: int, singulier: str, pluriel: Optional[str] = None, affiche: Optional[str] = None) -> str:
    """« n mots accordés » ; affiche remplace l'écriture du nombre (séparateur de milliers…)."""
    return f"{n if affiche is None else affiche} {forme(n, singulier, pluriel)}"
