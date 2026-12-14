"""Accord en nombre des messages : « 3 compatibilités envoyées » plutôt que « 3 compatibilité(s) envoyée(s) ».

Règle française : 0 et 1 au singulier, pluriel à partir de 2.

Le pluriel automatique accorde CHAQUE mot du groupe donné : on n'y met donc que les mots qui
s'accordent (nom + adjectifs/participes), le reste du message reste en dehors.
    f"{accorder(n, 'fiche ajoutée')} depuis minuit, {forme(n, 'envoyée')} demain"
Pour un pluriel irrégulier ou un groupe coupé par un mot invariable, donner le pluriel en entier :
    accorder(n, "modèle inconnu d'EveryParts écarté", "modèles inconnus d'EveryParts écartés")
"""

from typing import Optional


def _pluriel_mot(mot: str) -> str:
    if not mot or mot[-1] in 'sxzSXZ.' or not mot[-1].isalpha():
        return mot                                   # déjà pluriel, abréviation (« réf. »)…
    if mot.endswith(('eau', 'eu')):
        return mot + 'x'
    return mot + 's'


def forme(n: int, singulier: str, pluriel: Optional[str] = None) -> str:
    """Les mots seuls, accordés à n (sans le nombre)."""
    if n is not None and n > 1:
        return pluriel if pluriel is not None else ' '.join(_pluriel_mot(m) for m in singulier.split(' '))
    return singulier


def accorder(n: int, singulier: str, pluriel: Optional[str] = None, affiche: Optional[str] = None) -> str:
    """« n mots accordés » ; affiche remplace l'écriture du nombre (séparateur de milliers…)."""
    return f"{n if affiche is None else affiche} {forme(n, singulier, pluriel)}"
