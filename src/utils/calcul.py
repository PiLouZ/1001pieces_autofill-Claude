"""
Calcul saisi dans un champ de prix : « 10*1,2 », « 10/1,2 », « (12+3)*2 ».

Seuls les nombres, + - * / et les parenthèses sont acceptés (arbre syntaxique
lu nœud par nœud, jamais eval) ; virgule ou point comme séparateur décimal,
symbole € et espaces ignorés.
"""

import ast
import operator
import re
from typing import Optional

_OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub,
               ast.Mult: operator.mul, ast.Div: operator.truediv}
_CARACTERES = re.compile(r'^[0-9.+\-*/() ]+$')


def _valeur(noeud) -> float:
    if isinstance(noeud, ast.Expression):
        return _valeur(noeud.body)
    if isinstance(noeud, ast.Constant) and type(noeud.value) in (int, float):
        return float(noeud.value)
    if isinstance(noeud, ast.UnaryOp) and isinstance(noeud.op, (ast.UAdd, ast.USub)):
        v = _valeur(noeud.operand)
        return -v if isinstance(noeud.op, ast.USub) else v
    if isinstance(noeud, ast.BinOp) and type(noeud.op) in _OPERATIONS:
        return _OPERATIONS[type(noeud.op)](_valeur(noeud.left), _valeur(noeud.right))
    raise ValueError("expression non reconnue")


def evaluer(texte: str) -> Optional[float]:
    """Valeur du nombre ou du calcul saisi, None si vide ou incompréhensible."""
    t = (texte or '').replace('€', '').replace(' ', ' ').replace(',', '.').strip()
    if not t or len(t) > 100 or not _CARACTERES.match(t) or '**' in t or '//' in t:
        return None
    try:
        return _valeur(ast.parse(t, mode='eval'))
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
        return None


def prix_saisi(texte: str) -> Optional[float]:
    """Prix saisi, nombre ou calcul (« 10*1,2 », « 10/1,2 »), au centime ; None si
    vide, incompréhensible, nul ou négatif. Règle commune à « Importer depuis
    Agora » et à la fiche."""
    valeur = evaluer(texte)
    return (round(valeur, 2) or None) if valeur is not None and valeur > 0 else None


def est_un_calcul(texte: str) -> bool:
    """Le texte contient une opération (pas seulement un nombre, même négatif)."""
    t = (texte or '').replace(',', '.').strip().lstrip('+-')
    return any(op in t for op in '+-*/()')


__all__ = ['evaluer', 'prix_saisi', 'est_un_calcul']
