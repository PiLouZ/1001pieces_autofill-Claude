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


# Fin de segment : un retour à la ligne, ou la fermeture d'un bloc HTML (description
# écrite sur une seule ligne). Les segments sont comparés d'abord, les mots ensuite.
_FIN_DE_BLOC = re.compile(r"</(?:p|div|li|ul|ol|h[1-6]|tr|table)\s*>|<br\s*/?>", re.IGNORECASE)

# Au-delà de ce produit (jetons retirés × jetons ajoutés), un bloc de lignes remplacé
# n'est plus détaillé mot à mot : il est montré retiré puis ajouté en entier. Le coût
# de difflib croît bien plus vite que la taille sur ces textes très répétitifs
# (espaces, <div>) : 14 000 jetons comparés d'un bloc figeaient l'outil un quart d'heure.
PRODUIT_MAX_MOT_A_MOT = 1_000_000
# Même filet pour les segments (environ 5 000 lignes de chaque côté)
PRODUIT_MAX_SEGMENTS = 25_000_000

Opcode = Tuple[str, int, int, int, int]


def _segments(jetons_: List[str]) -> List[Tuple[int, int]]:
    """Bornes [début, fin) des segments : chacun se termine par un retour à la ligne
    ou par la fermeture d'un bloc HTML, espaces qui la suivent compris (sinon
    « <div>…</div> » et son « \\n » feraient deux segments, et les milliers de « \\n »
    identiques ralentiraient la comparaison des segments comme celle des mots)."""
    bornes, debut, n = [], 0, len(jetons_)
    for i, j in enumerate(jetons_):
        if i < debut:                                   # espaces déjà rattachés
            continue
        if (j.isspace() and '\n' in j) or _FIN_DE_BLOC.fullmatch(j):
            fin = i + 1
            while fin < n and jetons_[fin].isspace():
                fin += 1
            bornes.append((debut, fin))
            debut = fin
    if debut < len(jetons_):
        bornes.append((debut, len(jetons_)))
    return bornes


def _mot_a_mot(a: List[str], b: List[str], a1: int, a2: int, b1: int, b2: int) -> List[Opcode]:
    """Différences mot à mot de a[a1:a2] et b[b1:b2], indices ramenés aux textes entiers."""
    if (a2 - a1) * (b2 - b1) > PRODUIT_MAX_MOT_A_MOT:
        return [('replace', a1, a2, b1, b2)]
    comparaison = difflib.SequenceMatcher(None, a[a1:a2], b[b1:b2], autojunk=False)
    return [(op, a1 + i1, a1 + i2, b1 + j1, b1 + j2) for op, i1, i2, j1, j2 in comparaison.get_opcodes()]


def _opcodes(a: List[str], b: List[str]) -> List[Opcode]:
    """Opérations au format difflib (op, i1, i2, j1, j2) sur les jetons, en deux temps :
    segments (lignes) d'abord, puis mots à l'intérieur des seuls segments remplacés —
    comme `git diff --word-diff`. Un texte d'un seul segment revient à la comparaison
    mot à mot directe."""
    sa, sb = _segments(a), _segments(b)
    if len(sa) * len(sb) > PRODUIT_MAX_SEGMENTS:        # filet : textes démesurés
        return _mot_a_mot(a, b, 0, len(a), 0, len(b))
    lignes =difflib.SequenceMatcher(None, [tuple(a[i:j]) for i, j in sa],
                                     [tuple(b[i:j]) for i, j in sb], autojunk=False)

    def bornes(s, i1, i2, total):
        debut = s[i1][0] if i1 < len(s) else total
        return debut, (s[i2 - 1][1] if i2 > i1 else debut)

    operations = []
    for op, i1, i2, j1, j2 in lignes.get_opcodes():
        (a1, a2), (b1, b2) = bornes(sa, i1, i2, len(a)), bornes(sb, j1, j2, len(b))
        if op == 'replace' and (a2 - a1) * (b2 - b1) > PRODUIT_MAX_MOT_A_MOT:
            # Bloc trop grand (balisage changé sur toutes les lignes…) : lignes comparées
            # deux à deux dans l'ordre, le surplus d'un côté retiré ou ajouté
            paires = min(i2 - i1, j2 - j1)
            for k in range(paires):
                operations += _mot_a_mot(a, b, *sa[i1 + k], *sb[j1 + k])
            (r1, r2), (s1, s2) = bornes(sa, i1 + paires, i2, len(a)), bornes(sb, j1 + paires, j2, len(b))
            if r2 > r1:
                operations.append(('delete', r1, r2, s1, s1))
            if s2 > s1:
                operations.append(('insert', r2, r2, s1, s2))
        elif op == 'replace':
            operations += _mot_a_mot(a, b, a1, a2, b1, b2)
        else:
            operations.append((op, a1, a2, b1, b2))
    return operations


def _comparer(avant: str, apres: str):
    a, b = jetons(avant), jetons(apres)
    return a, b, _opcodes(a, b)


def _ressemblance(a: List[str], b: List[str], operations: List[Opcode]) -> float:
    """Comme SequenceMatcher.ratio() : 2 × jetons communs / jetons des deux textes."""
    communs = sum(i2 - i1 for op, i1, i2, _j1, _j2 in operations if op == 'equal')
    total = len(a) + len(b)
    return 2.0 * communs / total if total else 1.0


def cote_a_cote(avant: str, apres: str, style_ajout: str, style_retrait: str,
                rendu_html: bool = False) -> Tuple[str, str]:
    a, b, operations = _comparer(avant, apres)
    gauche, droite = [], []
    for op, i1, i2, j1, j2 in operations:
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
    a, b, operations = _comparer(avant, apres)
    if a and b and _ressemblance(a, b, operations) < RESSEMBLANCE_MINI:
        return f"{_ecrire(a, False, style_retrait)} → {_ecrire(b, False)}"
    sortie = []
    for op, i1, i2, j1, j2 in operations:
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
