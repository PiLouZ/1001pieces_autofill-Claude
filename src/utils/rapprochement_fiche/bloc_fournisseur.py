"""
Bloc de références collé depuis un fournisseur, à la fenêtre d'import
(proposition A « Coller les références du fournisseur », lot 1 : la lecture seule)

Le bloc donne la pièce (la courante) et sa réf. associée, puis ses anciennes
références et ses équivalentes, chacune souvent suivie de sa jumelle :

    C00507320 488000507320
    Remplace les références :
    C00259740 482000023060
    C00508039 488000508039
    Références équivalentes :
    93467637 72X0079

Trois écritures sont lues de la même façon :
- un en-tête, puis une référence (ou une paire) par ligne ;
- un en-tête suivi de toutes ses références sur la même ligne ;
- aucun en-tête : tout sur une ligne. La 1ʳᵉ référence est la courante (avec
  sa jumelle si la 2ᵉ en est une) ; les suivantes, dont on ne sait pas si elles
  sont anciennes ou équivalentes, sont « à classer ».

En-têtes reconnus, n'importe où dans le texte : « Remplace (les) références »,
« Remplace : », « Références équivalentes », « Équivalentes : », « Remplacée
par ». Les mots sans chiffre ne sont pas des références (libellés, « : »).

Paires : la règle des lignes « Remplace » et « Équivalentes » d'une fiche du
site (`paires_fiche.paires_de_la_ligne`) : une suite de références Whirlpool,
Indesit ou Beko qui se suivent est liée deux par deux, sinon elle est rendue
non liée avec sa raison. Dans une paire, la principale est du groupe de la
courante. Une référence déjà citée plus haut n'est pas reprise (`ignorees`).

Rien n'est écrit : la fenêtre se sert du résultat pour pré-remplir.
Sans Qt, sans base.
"""

import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Set, Tuple

from src.utils.rapprochement_fiche.associee import ORIGINES_ASSOCIEES, origine_associable
from src.utils.rapprochement_fiche.paires_fiche import SuiteNonLiee, paires_de_la_ligne

# Rôles des références après la courante, dans l'ordre d'affichage
REMPLACE, EQUIVALENTES, REMPLACEE_PAR, A_CLASSER = (
    'remplace', 'equivalentes', 'remplacee_par', 'a_classer')
ROLES = (REMPLACE, EQUIVALENTES, REMPLACEE_PAR, A_CLASSER)
LIBELLES_ROLES = {
    REMPLACE: "Remplace",
    EQUIVALENTES: "Équivalentes",
    REMPLACEE_PAR: "Remplacée par",
    A_CLASSER: "À classer",
}

RAISONS_IGNOREE = {
    'deja_citee': "déjà citée plus haut",
}

_REF = r"r[ée]f[ée]rences?"
# Ordre utile : « Remplacée par » avant « Remplace », sinon elle serait lue en ancienne
_EN_TETES = re.compile(
    rf"(?P<{REMPLACEE_PAR}>\bremplac[ée]e?s?\s+par\b(?:\s+(?:la|les))?(?:\s+{_REF})?\s*:?)"
    rf"|(?P<{REMPLACE}>\bremplacen?t?\s+(?:les\s+|la\s+)?(?:anciennes?\s+)?{_REF}\b\s*:?"
    r"|\bremplacen?t?\s*:)"
    rf"|(?P<{EQUIVALENTES}>\b{_REF}\s+[ée]quivalentes?\b\s*:?|\b[ée]quivalentes?\s*:)",
    re.I)
_MOT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")


@dataclass
class RefLue:
    """Une référence du bloc, avec sa jumelle si elle en a une dans le bloc."""
    reference: str
    jumelle: str = ''


@dataclass
class BlocFournisseur:
    courante: str = ''
    associee: str = ''                  # jumelle de la courante ('' : aucune dans le bloc)
    anciennes: List[RefLue] = field(default_factory=list)
    equivalentes: List[RefLue] = field(default_factory=list)
    remplacee_par: List[RefLue] = field(default_factory=list)
    a_classer: List[RefLue] = field(default_factory=list)
    non_liees: List[SuiteNonLiee] = field(default_factory=list)
    ignorees: List[Tuple[str, str]] = field(default_factory=list)   # (réf., raison)

    @property
    def vide(self) -> bool:
        return not self.courante and not any(self.du_role(r) for r in ROLES)

    def du_role(self, role: str) -> List[RefLue]:
        return {REMPLACE: self.anciennes, EQUIVALENTES: self.equivalentes,
                REMPLACEE_PAR: self.remplacee_par, A_CLASSER: self.a_classer}[role]

    def paires(self) -> List[Tuple[str, str]]:
        """Toutes les paires de réf. associées du bloc (principale, associée),
        celle de la courante d'abord."""
        paires = [(self.courante, self.associee)] if self.courante and self.associee else []
        for role in ROLES:
            paires += [(r.reference, r.jumelle) for r in self.du_role(role) if r.jumelle]
        return paires

    def references(self) -> List[str]:
        """Toutes les références lues, jumelles comprises, dans l'ordre du bloc."""
        refs = [r for r in (self.courante, self.associee) if r]
        for role in ROLES:
            for r in self.du_role(role):
                refs += [x for x in (r.reference, r.jumelle) if x]
        return refs


def references_du_texte(texte: str) -> List[str]:
    """Références d'un morceau de texte : les mots qui ont au moins un chiffre."""
    return [m.rstrip('.') for m in _MOT.findall(texte or '') if any(c.isdigit() for c in m)]


def _sections(texte: str) -> Tuple[List[str], dict]:
    """(références avant tout en-tête, {rôle : références}) ; un rôle repris
    plusieurs fois cumule ses références."""
    tete, par_role = [], {}
    position, role = 0, None
    for m in _EN_TETES.finditer(texte):
        morceau = references_du_texte(texte[position:m.start()])
        (par_role.setdefault(role, []) if role else tete).extend(morceau)
        role, position = m.lastgroup, m.end()
    morceau = references_du_texte(texte[position:])
    (par_role.setdefault(role, []) if role else tete).extend(morceau)
    return tete, par_role


def _forment_une_paire(a: str, b: str, origine: Callable[[str], str]) -> bool:
    ga, gb = origine(a), origine(b)
    return ga in ORIGINES_ASSOCIEES and gb in ORIGINES_ASSOCIEES and ga != gb


def _lire_role(role: str, refs: Sequence[str], courante: str,
               origine: Callable[[str], str], vues: Set[str], bloc: BlocFournisseur):
    # Une réf. déjà citée plus haut coupe la suite, comme une autre marque : la
    # paire de la courante recopiée dans « Remplace » ne fait pas rejeter la ligne
    avant = set(vues)
    masquee = lambda ref: '' if ref in avant else origine(ref)
    paires, non_liees = paires_de_la_ligne(role, refs, '', masquee)
    bloc.non_liees.extend(non_liees)
    groupe = origine(courante) if courante else ''
    jumelles = {}
    for p in paires:
        a, b = p.principale, p.associee
        if groupe and origine(b) == groupe:
            a, b = b, a                 # principale : du groupe de la courante
        jumelles[a] = jumelles[b] = (a, b)
    lues = bloc.du_role(role)
    rendues: Set[str] = set()
    for ref in refs:
        if ref in rendues:
            continue                    # 2ᵉ moitié d'une paire déjà rendue, ou répétée
        principale, jumelle = jumelles.get(ref, (ref, ''))
        membres = [x for x in (principale, jumelle) if x]
        rendues.update(membres)
        deja = [x for x in membres if x in vues]
        for x in deja:
            if (x, 'deja_citee') not in bloc.ignorees:
                bloc.ignorees.append((x, 'deja_citee'))
        if deja:
            # Une moitié déjà citée plus haut : l'autre reste seule, sans paire
            for x in membres:
                if x not in vues:
                    lues.append(RefLue(x))
                    vues.add(x)
            continue
        lues.append(RefLue(principale, jumelle))
        vues.update(membres)


def lire_bloc(texte: str, origine: Optional[Callable[[str], str]] = None) -> BlocFournisseur:
    """Lit un bloc collé (cf. en-tête du module). `origine(ref)` : Whirlpool,
    Indesit, Beko ou autre ; par défaut, l'origine déclarée ou la forme."""
    origine = origine or origine_associable
    bloc = BlocFournisseur()
    tete, par_role = _sections(texte or '')
    reste: List[str] = []
    if tete:
        bloc.courante = tete[0]
        if len(tete) >= 2 and tete[1] != tete[0] and _forment_une_paire(tete[0], tete[1], origine):
            bloc.associee = tete[1]
            reste = tete[2:]
        else:
            reste = tete[1:]
    vues = {r for r in (bloc.courante, bloc.associee) if r}
    for role in (REMPLACE, EQUIVALENTES, REMPLACEE_PAR):
        if par_role.get(role):
            _lire_role(role, par_role[role], bloc.courante, origine, vues, bloc)
    if reste:
        _lire_role(A_CLASSER, reste, bloc.courante, origine, vues, bloc)
    return bloc


# --- Aperçu et plan d'application (lot 3) -----------------------------------------
COURANTE = 'courante'
LIBELLES_LIGNES = {COURANTE: "Courante", REMPLACE: "Ancienne", EQUIVALENTES: "Équivalente",
                   REMPLACEE_PAR: "Remplacée par", A_CLASSER: "À classer"}
# Une ligne « à classer » (bloc sans en-tête) se range en ancienne par défaut
ROLES_A_CLASSER = (REMPLACE, EQUIVALENTES)
ROLE_A_CLASSER_DEFAUT = REMPLACE


@dataclass
class LigneBloc:
    """Une ligne de l'aperçu : une référence (avec sa jumelle) et son rôle."""
    role: str                           # COURANTE ou un rôle de ROLES
    reference: str
    jumelle: str = ''

    @property
    def cle(self) -> str:
        return self.reference


@dataclass
class PlanBloc:
    """Ce que « Appliquer » pose dans la fenêtre (rien n'est écrit en base)."""
    courante: str = ''
    anciennes: List[str] = field(default_factory=list)
    equivalentes: List[str] = field(default_factory=list)
    remplacee_par: List[str] = field(default_factory=list)
    paires: List[Tuple[str, str]] = field(default_factory=list)     # (principale, jumelle)


def lignes_du_bloc(bloc: BlocFournisseur) -> List[LigneBloc]:
    """Lignes de l'aperçu, dans l'ordre : courante, puis chaque rôle."""
    lignes = [LigneBloc(COURANTE, bloc.courante, bloc.associee)] if bloc.courante else []
    for role in ROLES:
        lignes += [LigneBloc(role, r.reference, r.jumelle) for r in bloc.du_role(role)]
    return lignes


def planifier_bloc(lignes: Sequence[LigneBloc], decochees: Set[str] = frozenset(),
                   roles_choisis: Optional[dict] = None) -> PlanBloc:
    """Plan des lignes cochées. `roles_choisis` : {clé : REMPLACE ou EQUIVALENTES}
    pour les lignes à classer (défaut : ancienne). Une ligne décochée n'apporte
    rien, ni relation ni paire. Sans courante (décochée ou absente), les
    anciennes et équivalentes n'ont pas de cible : seules leurs paires restent."""
    roles_choisis = roles_choisis or {}
    plan = PlanBloc()
    for ligne in lignes:
        if ligne.cle in decochees:
            continue
        role = ligne.role
        if role == A_CLASSER:
            role = roles_choisis.get(ligne.cle, ROLE_A_CLASSER_DEFAUT)
            if role not in ROLES_A_CLASSER:
                role = ROLE_A_CLASSER_DEFAUT
        if role == COURANTE:
            plan.courante = ligne.reference
        elif role == REMPLACE:
            plan.anciennes.append(ligne.reference)
        elif role == EQUIVALENTES:
            plan.equivalentes.append(ligne.reference)
        elif role == REMPLACEE_PAR:
            plan.remplacee_par.append(ligne.reference)
        if ligne.jumelle:
            plan.paires.append((ligne.reference, ligne.jumelle))
    if not plan.courante:
        plan.anciennes, plan.equivalentes, plan.remplacee_par = [], [], []
    return plan


def repartir_paires(paires: Sequence[Tuple[str, str]], refs_cartes: Set[str]
                    ) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """(paires à poser sur une carte du lot, paires hors lot). Sur une carte :
    (réf. de la carte, réf. associée), la principale d'abord si elle a sa carte,
    sinon la jumelle (la paire part alors dans l'autre sens). Hors lot : aucune
    des deux n'a de carte, la paire est écrite à l'import."""
    sur_cartes, hors_lot = [], []
    for principale, jumelle in paires:
        if principale in refs_cartes:
            sur_cartes.append((principale, jumelle))
        elif jumelle in refs_cartes:
            sur_cartes.append((jumelle, principale))
        else:
            hors_lot.append((principale, jumelle))
    return sur_cartes, hors_lot
