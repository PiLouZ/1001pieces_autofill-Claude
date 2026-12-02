"""
Différences mot à mot entre deux textes, mises en forme en HTML (texte riche Qt).

Sert à la fenêtre d'envoi vers PrestaShop (src/ui/prestashop_envoi.py) : mots ajoutés
surlignés en vert, mots retirés en rouge barré. Trois usages :
  - `en_ligne(avant, apres)` : une seule ligne, retraits et ajouts mêlés (champs courts) ;
  - `cote_a_cote(avant, apres)` : (avant avec ses retraits, après avec ses ajouts) ;
  - `rendu_html=True` : le texte est du HTML (description) ; les balises passent telles
    quelles et seuls les mots sont marqués, pour un aperçu rendu. Sans lui, tout est
    échappé : on voit le code HTML, balises comprises.
Les styles (StyleManager.DIFF_AJOUT / DIFF_RETRAIT) sont fournis par l'appelant :
ce module ne dépend pas de Qt.
"""

import difflib
import html
import re
from typing import List, Tuple

# Une balise, une suite d'espaces, un nombre (« 0,65 »), un mot (« d'origine », « AWO/D »)
# ou un signe isolé : la ponctuation collée à un mot ne le fait pas compter comme changé
_JETONS = re.compile(r"<[^>]*>|\s+|\d+(?:[.,]\d+)*|\w+(?:['’\-/]\w+)*|[^\s<\w]|<")

# En dessous de cette ressemblance, mêler retraits et ajouts devient illisible :
# en_ligne montre « ancien (barré) → nouveau »
RESSEMBLANCE_MINI = 0.5


def jetons(texte: str) -> List[str]:
    return _JETONS.findall(texte or '')


def _est_balise(jeton: str) -> bool:
    return jeton.startswith('<') and jeton.endswith('>')


def _ecrire(morceaux: List[str], rendu_html: bool, style: str = '') -> str:
    """Jetons mis bout à bout ; avec `style`, chaque mot est marqué (jamais les balises
    ni les espaces, pour que le rendu HTML reste valide)."""
    sortie = []
    for j in morceaux:
        brut = j if rendu_html else html.escape(j, quote=False)
        if style and not j.isspace() and not (rendu_html and _est_balise(j)):
            sortie.append(f'<span style="{style}">{brut}</span>')
        else:
            sortie.append(brut)
    return ''.join(sortie)


def _comparer(avant: str, apres: str):
    a, b = jetons(avant), jetons(apres)
    return a, b, difflib.SequenceMatcher(None, a, b, autojunk=False)


def cote_a_cote(avant: str, apres: str, style_ajout: str, style_retrait: str,
                rendu_html: bool = False) -> Tuple[str, str]:
    a, b, comparaison = _comparer(avant, apres)
    gauche, droite = [], []
    for op, i1, i2, j1, j2 in comparaison.get_opcodes():
        if op == 'equal':
            gauche.append(_ecrire(a[i1:i2], rendu_html))
            droite.append(_ecrire(b[j1:j2], rendu_html))
            continue
        if op in ('delete', 'replace'):
            gauche.append(_ecrire(a[i1:i2], rendu_html, style_retrait))
        if op in ('insert', 'replace'):
            droite.append(_ecrire(b[j1:j2], rendu_html, style_ajout))
    return ''.join(gauche), ''.join(droite)


def en_ligne(avant: str, apres: str, style_ajout: str, style_retrait: str) -> str:
    """Une ligne : ce qui reste, ce qui part (barré) puis ce qui arrive (surligné) ;
    deux textes trop différents : « ancien (barré) → nouveau »."""
    a, b, comparaison = _comparer(avant, apres)
    if a and b and comparaison.ratio() < RESSEMBLANCE_MINI:
        return f"{_ecrire(a, False, style_retrait)} → {_ecrire(b, False)}"
    sortie = []
    for op, i1, i2, j1, j2 in comparaison.get_opcodes():
        if op == 'equal':
            sortie.append(_ecrire(b[j1:j2], False))
            continue
        if op in ('delete', 'replace'):
            sortie.append(_ecrire(a[i1:i2], False, style_retrait))
            if op == 'replace':
                sortie.append(' ')
        if op in ('insert', 'replace'):
            sortie.append(_ecrire(b[j1:j2], False, style_ajout))
    return ''.join(sortie)


__all__ = ['cote_a_cote', 'en_ligne', 'jetons']
