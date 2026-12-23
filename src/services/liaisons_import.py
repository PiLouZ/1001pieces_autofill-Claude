"""
Liaisons des pièces d'un import (une seule source, ou plusieurs fichiers) : lecture de
ce qui est déjà en base et contrôle de ce qui est déclaré, avant toute écriture.

Une réf. n'a qu'UNE remplaçante (`piece_supersessions.ref_old` est clé primaire, écrite
en INSERT OR REPLACE) : une remplaçante déjà en base serait écrasée sans rien dire.
L'import ne la modifie donc pas, elle se change dans le gestionnaire de pièces.
"""

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .import_relations import (KIND_EQUIVALENCE, conflits_des_liens, cross_anchors,
                               liens_lignee, remplacantes_des_cartes)
from ..core.logger import app_logger


@dataclass
class LiaisonsBase:
    """Liaisons déjà enregistrées d'une pièce."""
    remplace: List[str] = field(default_factory=list)
    remplacee_par: Optional[str] = None
    equivalentes: List[str] = field(default_factory=list)


@dataclass
class Conflit:
    """Déclaration impossible à enregistrer. `choix` : (libellé du bouton, liens
    (ancienne, nouvelle) déclarés à retirer). `en_base` : réf. à ouvrir dans le
    gestionnaire de pièces quand la contradiction vient de la base. `fiches` : (libellé,
    chemin) des cartes concernées, dans un lot de fiches du site."""
    texte: str
    refs: List[str] = field(default_factory=list)
    choix: List[Tuple[str, List[Tuple[str, str]]]] = field(default_factory=list)
    en_base: str = ''
    fiches: List[Tuple[str, str]] = field(default_factory=list)


class LecteurLiaisons:
    """Liaisons en base, mémorisées le temps d'une fenêtre d'import."""

    def __init__(self, db):
        self._db = db
        self._chaines: Dict[str, List[str]] = {}
        self._liaisons: Dict[str, LiaisonsBase] = {}
        self._existantes: Dict[str, bool] = {}

    def oublier(self):
        """La base a pu changer (gestionnaire de pièces fermé) : tout sera relu."""
        self._chaines.clear()
        self._liaisons.clear()
        self._existantes.clear()

    def existe(self, ref: str) -> bool:
        """Référence connue de la base (True si la lecture est impossible)."""
        if ref not in self._existantes:
            lire = getattr(self._db, 'get_descriptions', None)
            try:
                connues = lire([ref]) if lire is not None else None
            except Exception:
                connues = None
            self._existantes[ref] = ref in connues if isinstance(connues, dict) else True
        return self._existantes[ref]

    def _lire(self, methode: str, ref: str) -> list:
        lire = getattr(self._db, methode, None)
        try:
            resultat = lire(ref) if lire is not None else []
        except Exception as e:
            app_logger.warning(f"Liaisons de {ref} non lues ({methode}) : {e}")
            return []
        return resultat if isinstance(resultat, list) else []

    def chaine(self, ref: str) -> List[str]:
        """[ref, …, courante] selon la base."""
        if ref not in self._chaines:
            self._chaines[ref] = self._lire('get_supersession_chain', ref) or [ref]
        return self._chaines[ref]

    def liaisons(self, ref: str) -> LiaisonsBase:
        ref = (ref or '').strip()
        if not ref:
            return LiaisonsBase()
        if ref not in self._liaisons:
            chaine = self.chaine(ref)
            self._liaisons[ref] = LiaisonsBase(
                remplace=self._lire('get_all_predecessors', ref),
                remplacee_par=chaine[1] if len(chaine) > 1 else None,
                equivalentes=self._lire('get_equivalents_hors_chaine', ref))
        return self._liaisons[ref]


def liens_declares(pieces) -> List[Tuple[str, str]]:
    """Liens (ancienne, nouvelle) déclarés par les pièces, sans doublon."""
    liens = []
    for p in pieces:
        if p.reference:
            liens += [(o, p.reference) for o in p.remplace if o != p.reference]
            if p.remplacee_par and p.remplacee_par != p.reference:
                liens.append((p.reference, p.remplacee_par))
    return list(dict.fromkeys(liens))


def conflits_avec_base(declares: List[Tuple[str, str]],
                       chaine: Callable[[str], List[str]]) -> List[Conflit]:
    """Contradictions des liens (ancienne, nouvelle) déclarés, entre eux et avec la
    base : deux remplaçantes, remplaçante enregistrée différente, boucle."""
    conflits: List[Conflit] = []
    par_ancienne: Dict[str, List[str]] = {}
    for ancienne, nouvelle in declares:
        par_ancienne.setdefault(ancienne, []).append(nouvelle)

    # Liens de la base autour des réf. déclarées, là où rien n'est déclaré : une
    # boucle peut se fermer par eux
    de_base: Dict[str, str] = {}
    for ref in dict.fromkeys(r for lien in declares for r in lien):
        suite = chaine(ref)
        for a, b in zip(suite, suite[1:]):
            de_base.setdefault(a, b)

    for ancienne, nouvelles in par_ancienne.items():
        if len(nouvelles) > 1:
            conflits.append(Conflit(
                conflits_des_liens([(ancienne, n) for n in nouvelles])[0],
                [ancienne, *nouvelles],
                [(f"Garder {garde}", [(ancienne, n) for n in nouvelles if n != garde])
                 for garde in nouvelles]))
            continue
        en_base = de_base.get(ancienne)
        nouvelle = nouvelles[0]
        if not en_base or en_base == nouvelle:
            continue
        # O → M en base, N déclarée au-dessus de M : même lignée, pas de contradiction
        suivante, vues = en_base, {ancienne}
        while suivante and suivante not in vues and suivante != nouvelle:
            vues.add(suivante)
            suivante = (par_ancienne.get(suivante) or [de_base.get(suivante)])[0]
        if suivante != nouvelle:
            conflits.append(Conflit(
                f"{ancienne} est déjà remplacée par {en_base} en base : l'import ne change pas "
                f"une remplaçante enregistrée ({nouvelle} déclarée ici).",
                [ancienne, nouvelle],
                [(f"Garder {en_base}", [(ancienne, nouvelle)])], en_base=ancienne))

    uniques = [(a, n[0]) for a, n in par_ancienne.items() if len(n) == 1]
    tous = uniques + [(a, b) for a, b in de_base.items() if a not in par_ancienne]
    for texte in conflits_des_liens(tous):
        mots = {m.rstrip('.') for m in texte.split()}
        conflits.append(Conflit(
            texte, [r for lien in uniques for r in lien if r in mots],
            # Boucle fermée par un lien de la base : c'est là qu'elle se défait
            en_base=next((a for a, b in de_base.items()
                          if a not in par_ancienne and a in mots and b in mots), '')))
    return conflits


def liaisons_du_lot(ref: str, groupes, cartes) -> Dict[str, List[Tuple[str, str]]]:
    """Liaisons de `ref` déclarées dans un import de plusieurs fichiers, avec leur
    provenance : {'remplace' | 'remplacee_par' | 'equivalentes': [(réf., source)]}.
    `groupes` : [(nom affiché, Group)]. La remplaçante saisie sur la carte de `ref`
    n'y est pas : elle a son champ."""
    liens: Dict[str, List[Tuple[str, str]]] = {'remplace': [], 'remplacee_par': [],
                                               'equivalentes': []}
    if not ref:
        return liens

    def ajouter(famille, autre, source):
        if autre and autre != ref and all(r != autre for r, _ in liens[famille]):
            liens[famille].append((autre, source))
    for carte in cartes:
        if carte.replaced_by == ref:
            ajouter('remplace', carte.ref, "sa carte")
    remplacantes = remplacantes_des_cartes(cartes)
    for nom, groupe in groupes:
        for ancienne, nouvelle in liens_lignee(groupe, remplacantes):
            if nouvelle == ref:
                ajouter('remplace', ancienne, nom)
            elif ancienne == ref:
                ajouter('remplacee_par', nouvelle, nom)
        if groupe.kind == KIND_EQUIVALENCE and ref in (groupe.courante, *groupe.members):
            for autre in (groupe.courante, *groupe.members):
                ajouter('equivalentes', autre, nom)
    ancres = cross_anchors([g for _, g in groupes])
    if ref in ancres:
        for autre in ancres:
            ajouter('equivalentes', autre, "entre groupes")
    return liens


def controler(pieces, chaine: Callable[[str], List[str]],
              liaisons: Callable[[str], LiaisonsBase]) -> Tuple[List[Conflit], List[str]]:
    """(conflits qui bloquent l'import, avertissements) des liaisons déclarées.

    `pieces` : objets PieceImport. `chaine` / `liaisons` : lectures en base."""
    conflits: List[Conflit] = []
    refs = [p.reference for p in pieces if p.reference]
    for ref in dict.fromkeys(r for r in refs if refs.count(r) > 1):
        conflits.append(Conflit(f"{ref} est ajoutée deux fois : retirez l'une des deux.", [ref]))
    if len(pieces) > 1:
        for p in pieces:
            if not p.reference and (p.remplace or p.remplacee_par or p.equivalentes):
                conflits.append(Conflit("Une pièce sans référence porte des liaisons : "
                                        "saisissez sa référence ou retirez-la."))

    conflits += conflits_avec_base(liens_declares(pieces), chaine)
    return conflits, _avertissements(pieces, liaisons)


def _avertissements(pieces, liaisons) -> List[str]:
    infos = []
    nommees = [p for p in pieces if p.reference]
    for p in nommees:
        for ref in p.equivalentes:
            if ref in p.remplace or ref == p.remplacee_par:
                infos.append(f"{ref} est à la fois liée par un remplacement et équivalente "
                             f"à {p.reference} : les deux liaisons seront enregistrées.")
    groupes = {p.reference: set(p.equivalentes) | set(liaisons(p.reference).equivalentes)
               for p in nommees}
    noms = list(groupes)
    for i, a in enumerate(noms):
        for b in noms[i + 1:]:
            if b in groupes[a] or a in groupes[b]:
                continue
            communes = sorted(groupes[a] & groupes[b])
            if communes:
                infos.append(f"{a} et {b} partagent l'équivalente {communes[0]} : elles "
                             "deviendront équivalentes entre elles.")
    return infos
