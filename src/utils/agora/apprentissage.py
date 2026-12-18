"""
Correspondances MySpace apprises par vote sur la base de l'outil.

Chaque appareil de `appareils.db` retrouvé dans le référentiel produits MySpace
(réf. technique, sinon réf. commerciale, comme FamillesMySpace.produits) vote :
- sa désignation MySpace pour le type qu'il porte dans l'outil ;
- sa marque MySpace pour la marque qu'il porte dans l'outil (« for Ikea from
  Whirlpool » → Ikea, « HOTPOINT » → Hotpoint-Ariston).

Les comptes sont rangés dans `agora.db` (myspace_vote_types, myspace_vote_marques),
recalculés au chargement des fichiers MySpace et à la demande. Le seuil n'est
appliqué qu'à la lecture (Config.MYSPACE_VOTE_PART_MIN / _APPAREILS_MIN) : on peut
le changer sans recalculer.

Lecture d'un type : règle imposée par l'utilisateur, sinon vote net, sinon les
règles de désignation (conversion._TYPES). D'une marque : vote net, sinon
marque_canonique puis marque_dans_designation.
"""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional, Tuple

from .conversion import (cle_marque, marque_canonique, marque_dans_designation,
                         sans_accents, type_depuis_designation, type_impose)
from .stockage import BaseAgora, cle_ref

# Origine d'une valeur lue (pour la preuve affichée par les lots suivants)
IMPOSEE, VOTE, REGLE = 'règle imposée', 'vote', 'règle'
_DETAIL_MAX = 5           # voix gardées par clé, pour la preuve


def cle_designation(designation: str) -> str:
    """Clé de vote d'une désignation : sans accents, minuscules, espaces réduits."""
    return re.sub(r'\s+', ' ', sans_accents((designation or '').lower())).strip()


@dataclass(frozen=True)
class Vote:
    valeur: str           # type ou marque de l'outil
    part: float           # part des voix de la valeur
    appareils: int        # appareils qui ont voté


@dataclass
class BilanApprentissage:
    appareils: int = 0            # appareils lus dans la base de l'outil
    rapproches: int = 0           # retrouvés dans le référentiel produits
    designations: int = 0         # clés apprises
    marques: int = 0

    def texte(self) -> str:
        return (f"{self.designations:,} désignations et {self.marques} marques apprises "
                f"sur {self.rapproches:,} appareils retrouvés dans MySpace").replace(',', '\u202f')


def _seuils(part_min: Optional[float], appareils_min: Optional[int]) -> Tuple[float, int]:
    if part_min is None or appareils_min is None:
        from src.core.config import Config
        part_min = Config.MYSPACE_VOTE_PART_MIN if part_min is None else part_min
        appareils_min = Config.MYSPACE_VOTE_APPAREILS_MIN if appareils_min is None else appareils_min
    return part_min, appareils_min


# --- Apprentissage ----------------------------------------------------------------

def lire_appareils(chemin_base: str) -> Iterable[Tuple[str, str, str, str]]:
    """(type, marque, réf. technique, réf. commerciale) des appareils de
    `appareils.db`, lus en lecture seule (sûr depuis un autre fil)."""
    uri = Path(chemin_base).resolve().as_uri() + "?mode=ro"
    c = sqlite3.connect(uri, uri=True)
    try:
        return c.execute("SELECT COALESCE(type, ''), COALESCE(manufacturer, ''), "
                         "COALESCE(ref_modele, ''), COALESCE(commercial_ref, '') "
                         "FROM appareils").fetchall()
    finally:
        c.close()


def _produits_des_appareils(c: sqlite3.Connection, cles: list) -> Dict[int, Tuple[str, str]]:
    """{n° d'appareil: (marque, désignation)} : même choix que FamillesMySpace.produits
    (réf. technique d'abord, puis réf. commerciale ; une ligne avec marque d'abord)."""
    c.execute("CREATE TEMP TABLE IF NOT EXISTS vote_app (n INTEGER, ct TEXT, cc TEXT)")
    c.execute("DELETE FROM vote_app")
    c.executemany("INSERT INTO vote_app VALUES (?, ?, ?)", cles)
    meilleur: Dict[int, Tuple[tuple, str, str]] = {}
    for rang, colonne, cle in ((0, 'ref_tech_cle', 'ct'), (1, 'ref_com_cle', 'cc')):
        for n, marque, designation in c.execute(
                f"SELECT a.n, p.marque, p.designation FROM vote_app a "
                f"JOIN myspace_produits p ON p.{colonne} = a.{cle} WHERE a.{cle} != ''"):
            marque, designation = (marque or '').strip(), (designation or '').strip()
            priorite = (rang, marque == '')
            if n not in meilleur or priorite < meilleur[n][0]:
                meilleur[n] = (priorite, marque, designation)
    c.execute("DROP TABLE vote_app")
    return {n: (m, d) for n, (_p, m, d) in meilleur.items()}


def _lignes_vote(votes: Dict[str, Counter], ecritures: Dict[str, Counter]) -> list:
    lignes = []
    for cle, compte in votes.items():
        total = sum(compte.values())
        valeur, n = compte.most_common(1)[0]
        lignes.append((cle, ecritures[cle].most_common(1)[0][0], valeur, n / total, total,
                       json.dumps(compte.most_common(_DETAIL_MAX), ensure_ascii=False)))
    return lignes


def apprendre(base: BaseAgora, appareils: Iterable[Tuple[str, str, str, str]],
              progression: Optional[Callable[[str], None]] = None) -> BilanApprentissage:
    """Recalcule les deux tables de vote d'après les appareils (type, marque,
    réf. technique, réf. commerciale), en une transaction. Les appareils sans
    type ni marque ne votent pas. Sans référentiel produits chargé : tables vidées."""
    bilan = BilanApprentissage()
    cles, valeurs = [], {}
    for n, (type_, marque, tech, com) in enumerate(appareils):
        bilan.appareils += 1
        type_, marque = (type_ or '').strip(), (marque or '').strip()
        if type_ or marque:
            cles.append((n, cle_ref(tech), cle_ref(com)))
            valeurs[n] = (type_, marque)
    with base.connexion() as c:
        c.execute("BEGIN")
        produits_charges = c.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'myspace_produits'").fetchone()
        if progression:
            progression("Rapprochement des appareils…")
        produits = _produits_des_appareils(c, cles) if produits_charges else {}
        bilan.rapproches = len(produits)
        v_types, e_types = defaultdict(Counter), defaultdict(Counter)
        v_marques, e_marques = defaultdict(Counter), defaultdict(Counter)
        for n, (marque_ms, designation) in produits.items():
            type_, marque = valeurs[n]
            kd, km = cle_designation(designation), cle_marque(marque_ms)
            if type_ and kd:
                v_types[kd][type_] += 1
                e_types[kd][designation] += 1
            if marque and km:
                v_marques[km][marque] += 1
                e_marques[km][marque_ms] += 1
        if progression:
            progression("Enregistrement des correspondances…")
        c.execute("DELETE FROM myspace_vote_types")
        c.execute("DELETE FROM myspace_vote_marques")
        c.executemany("INSERT INTO myspace_vote_types VALUES (?, ?, ?, ?, ?, ?)",
                      _lignes_vote(v_types, e_types))
        c.executemany("INSERT INTO myspace_vote_marques VALUES (?, ?, ?, ?, ?, ?)",
                      _lignes_vote(v_marques, e_marques))
        bilan.designations, bilan.marques = len(v_types), len(v_marques)
        base.ecrire_meta(c, 'votes_le', datetime.now(timezone.utc).isoformat(timespec='seconds'))
        base.ecrire_meta(c, 'votes_bilan', json.dumps(bilan.__dict__))
    return bilan


def apprendre_depuis_base(base: BaseAgora, chemin_appareils: str,
                          progression: Optional[Callable[[str], None]] = None) -> BilanApprentissage:
    if progression:
        progression("Lecture des appareils…")
    return apprendre(base, lire_appareils(chemin_appareils), progression)


def dernier_apprentissage(base: BaseAgora) -> Tuple[str, Optional[BilanApprentissage]]:
    """(date AAAA-MM-JJ, bilan) du dernier apprentissage ; ('', None) s'il n'y en a pas."""
    date = (base.meta('votes_le') or '')[:10]
    try:
        bilan = BilanApprentissage(**json.loads(base.meta('votes_bilan') or ''))
    except (ValueError, TypeError):
        bilan = None
    return date, bilan


# --- Lecture ----------------------------------------------------------------------

class Correspondances:
    """Tables de vote chargées en mémoire (≈ 40 000 désignations, une centaine de
    marques) ; seuil appliqué à la lecture."""

    def __init__(self, base: BaseAgora, part_min: Optional[float] = None,
                 appareils_min: Optional[int] = None):
        self.part_min, self.appareils_min = _seuils(part_min, appareils_min)
        self._types: Dict[str, Vote] = {}
        self._marques: Dict[str, Vote] = {}
        with base.connexion() as c:
            for cle, valeur, part, appareils in c.execute(
                    "SELECT designation_cle, type, part, appareils FROM myspace_vote_types"):
                self._types[cle] = Vote(valeur, part, appareils)
            for cle, valeur, part, appareils in c.execute(
                    "SELECT marque_cle, marque, part, appareils FROM myspace_vote_marques"):
                self._marques[cle] = Vote(valeur, part, appareils)

    def _net(self, vote: Optional[Vote]) -> Optional[Vote]:
        if vote and vote.appareils >= self.appareils_min and vote.part >= self.part_min:
            return vote
        return None

    def vote_type(self, designation: str) -> Optional[Vote]:
        """Vote net de la base pour cette désignation MySpace (None sinon)."""
        return self._net(self._types.get(cle_designation(designation)))

    def vote_marque(self, marque_myspace: str) -> Optional[Vote]:
        """Vote net de la base pour cette marque MySpace (None sinon)."""
        return self._net(self._marques.get(cle_marque(marque_myspace)))

    def type_appareil(self, designation: str) -> Tuple[str, str]:
        """(type, origine) : règle imposée, vote net, règles de désignation ; ('', '')."""
        impose = type_impose(designation)
        if impose:
            return impose, IMPOSEE
        vote = self.vote_type(designation)
        if vote:
            return vote.valeur, VOTE
        regle = type_depuis_designation(designation)
        return (regle, REGLE) if regle else ('', '')

    def marque_appareil(self, marque_myspace: str, designation: str,
                        marques_connues: Dict[str, str]) -> Tuple[str, str]:
        """(marque, origine) : vote net, sinon marque_canonique puis marque citée
        dans la désignation ; ('', '') si rien."""
        vote = self.vote_marque(marque_myspace)
        if vote:
            return vote.valeur, VOTE
        regle = (marque_canonique(marque_myspace, marques_connues)
                 or marque_dans_designation(designation, marques_connues))
        return (regle, REGLE) if regle else ('', '')
