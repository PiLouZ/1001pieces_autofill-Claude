"""
Preuve « Référentiel MySpace » des suggestions Type/Marque (lot 2 MySpace).

Pour chaque appareil incomplet, la référence est cherchée dans le référentiel
produits MySpace (réf. technique, sinon réf. commerciale, comme
FamillesMySpace.produits) ; la désignation et la marque MySpace sont traduites par
les correspondances apprises (Correspondances.type_appareil / marque_appareil).
Seuls les champs vides de l'appareil sont proposés.

Partagé par l'import PDF/CSV, le clic droit « Suggérer » et le menu Données. Sans
base Agora ou sans référentiel chargé : rien, sans erreur ni création de base.
"""

import os
import sqlite3
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .apprentissage import VOTE, Correspondances
from .conversion import cle_marque
from .stockage import BaseAgora, chemin_par_defaut, cle_ref

# (n° d'appareil, réf. modèle, réf. commerciale, type actuel, marque actuelle)
Appareil = Tuple[int, str, str, str, str]


def base_si_presente(chemin: Optional[str] = None) -> Optional[BaseAgora]:
    """La base Agora si son fichier existe et que le référentiel produits y est
    chargé, sinon None (jamais de création de fichier)."""
    chemin = chemin or chemin_par_defaut()
    if not os.path.isfile(chemin):
        return None
    c = sqlite3.connect(chemin, timeout=30)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'myspace_produits'").fetchone():
            return None
    finally:
        c.close()
    return BaseAgora(chemin)


def lignes_produits(base: BaseAgora, refs: Iterable[Tuple[int, str, str]]
                    ) -> Dict[int, Tuple[str, List[Tuple[str, str]]]]:
    """{n° : (réf. retrouvée, [(marque, désignation)…])} : toutes les lignes du
    référentiel pour la réf. technique, sinon pour la réf. commerciale."""
    cles = [(n, cle_ref(tech), cle_ref(com), tech, com) for n, tech, com in refs]
    trouvees: Dict[int, Tuple[int, str, List[Tuple[str, str]]]] = {}
    with base.connexion() as c:
        c.execute("CREATE TEMP TABLE IF NOT EXISTS sugg_app (n INTEGER, ct TEXT, cc TEXT)")
        c.execute("DELETE FROM sugg_app")
        c.executemany("INSERT INTO sugg_app VALUES (?, ?, ?)", [k[:3] for k in cles])
        refs_lues = {k[0]: (k[3], k[4]) for k in cles}
        for rang, colonne, cle in ((0, 'ref_tech_cle', 'ct'), (1, 'ref_com_cle', 'cc')):
            for n, marque, designation in c.execute(
                    f"SELECT a.n, p.marque, p.designation FROM sugg_app a "
                    f"JOIN myspace_produits p ON p.{colonne} = a.{cle} WHERE a.{cle} != ''"):
                if n in trouvees and trouvees[n][0] < rang:
                    continue
                if n not in trouvees:
                    trouvees[n] = (rang, refs_lues[n][rang], [])
                trouvees[n][2].append(((marque or '').strip(), (designation or '').strip()))
        c.execute("DROP TABLE sugg_app")
    return {n: (ref, lignes) for n, (_rang, ref, lignes) in trouvees.items()}


def propositions(appareils: List[Appareil], base: BaseAgora,
                 marques_connues: Callable[[], Dict[str, str]],
                 correspondances: Optional[Correspondances] = None) -> Dict[int, dict]:
    """{n° d'appareil : candidat MySpace} pour les appareils incomplets retrouvés.
    `marques_connues` n'est appelé qu'au besoin (règle de repli de la marque)."""
    from src.services.reference_similarity_service import candidat_myspace
    incomplets = [a for a in appareils
                  if not ((a[3] or '').strip() and (a[4] or '').strip())]
    if not incomplets:
        return {}
    trouvees = lignes_produits(base, [(a[0], a[1], a[2]) for a in incomplets])
    if not trouvees:
        return {}
    corr = correspondances or Correspondances(base)
    connues: List[Dict[str, str]] = []

    def marques():
        if not connues:
            connues.append(marques_connues() or {})
        return connues[0]

    resultat = {}
    for n, _tech, _com, type_actuel, marque_actuelle in incomplets:
        if n not in trouvees:
            continue
        ref, lignes = trouvees[n]
        marque_ms, designation = sorted(lignes, key=lambda l: l[0] == '')[0]
        nb_marques = len({cle_marque(m) for m, _d in lignes if cle_marque(m)})
        type_actuel, marque_actuelle = (type_actuel or '').strip(), (marque_actuelle or '').strip()
        type_ = origine_type = ''
        part_type = 0.0
        if not type_actuel:
            type_, origine_type = corr.type_appareil(designation)
            vote = corr.vote_type(designation) if origine_type == VOTE else None
            part_type = vote.part if vote else 0.0
        vote_m = corr.vote_marque(marque_ms)
        if vote_m:
            marque_lue, origine_marque = vote_m.valeur, VOTE
        else:
            marque_lue, origine_marque = corr.marque_appareil(marque_ms, designation, marques())
        contredite = bool(marque_actuelle and marque_lue
                          and cle_marque(marque_lue) != cle_marque(marque_actuelle))
        candidat = candidat_myspace(
            ref, designation, marque_ms, nb_marques,
            type_=type_, origine_type=origine_type, part_type=part_type,
            marque='' if marque_actuelle else marque_lue, origine_marque=origine_marque,
            part_marque=vote_m.part if vote_m else 0.0, marque_contredite=contredite)
        if candidat:
            resultat[n] = candidat
    return resultat


def marques_de_la_base(db_manager) -> Callable[[], Dict[str, str]]:
    """Lecture différée des marques de l'outil (clé → écriture la plus fréquente)."""
    def lire():
        rows = db_manager.execute_query(
            "SELECT manufacturer, COUNT(*) AS n FROM appareils WHERE manufacturer != '' "
            "GROUP BY manufacturer ORDER BY n DESC") or []
        marques: Dict[str, str] = {}
        for marque, _n in rows:
            marques.setdefault(cle_marque(marque), marque)
        return marques
    return lire


def ajouter_suggestions_myspace(suggestions: Dict[int, list], appareils: List[Appareil],
                                db_manager, base: Optional[BaseAgora] = None) -> int:
    """Fusionne la preuve MySpace dans `suggestions` ({n° : candidats}, modifié en
    place) ; renvoie le nombre d'appareils dont les candidats ont changé.
    Interrupteur Config.ENABLE_MYSPACE_SUGGESTION ; base absente : 0."""
    from src.core.config import Config
    from src.services.reference_similarity_service import fusionner_myspace
    if not Config.ENABLE_MYSPACE_SUGGESTION or not appareils:
        return 0
    base = base or base_si_presente()
    if base is None:
        return 0
    changes = 0
    for n, candidat in propositions(appareils, base, marques_de_la_base(db_manager)).items():
        fusion = fusionner_myspace(suggestions.get(n, []), candidat)
        if fusion is not None:
            suggestions[n] = fusion
            changes += 1
    return changes
