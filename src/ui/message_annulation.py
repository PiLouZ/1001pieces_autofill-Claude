"""Message de la barre d'état après un Annuler / Rétablir du tableau.

Un appareil affiché montre lui-même sa valeur : rien à dire. Le message ne sert que
si quelque chose échappe à l'œil : appareil hors du tableau (autre page, filtre,
recherche), appareil supprimé entre-temps, enregistrement refusé par la base.
"""

from typing import Dict, List, NamedTuple, Optional

from ..utils.pluriel import accorder

# Sort d'une cellule
AFFICHE = 'affiche'              # fait, visible dans le tableau
HORS_TABLEAU = 'hors_tableau'    # fait en base, appareil absent du tableau
SUPPRIME = 'supprime'            # rien fait : l'appareil n'existe plus
REFUSE = 'refuse'                # rien fait : la base a refusé l'écriture


class ResultatCellule(NamedTuple):
    db_id: Optional[int]
    colonne: str                 # titre affiché de la colonne
    sort: str


def message_annulation(resultats: List[ResultatCellule], libelles: Dict[int, str],
                       retablir: bool = False) -> Optional[str]:
    """Un seul message pour toute l'action, None si tout se voit dans le tableau.

    « Annulé sur WW001 : Notes »
    « Rétabli sur 4 appareils, dont 1 non affiché : Type ; 1 appareil supprimé entre-temps »
    « Annulation impossible : enregistrement refusé pour WW001 (Notes) »
    """
    if all(r.sort == AFFICHE for r in resultats):
        return None

    faits = [r for r in resultats if r.sort in (AFFICHE, HORS_TABLEAU)]
    refuses = [r for r in resultats if r.sort == REFUSE]
    supprimes = _appareils([r for r in resultats if r.sort == SUPPRIME])

    echecs = []
    if supprimes:
        echecs.append(f"{accorder(len(supprimes), 'appareil supprimé')} entre-temps")
    if refuses:
        echecs.append(f"enregistrement refusé pour {_qui(refuses, libelles)} ({_colonnes(refuses)})")

    if not faits:
        titre = "Rétablissement impossible" if retablir else "Annulation impossible"
        return f"{titre} : {' ; '.join(echecs)}"

    qui = _qui(faits, libelles)
    caches = _appareils([r for r in faits if r.sort == HORS_TABLEAU])
    if 0 < len(caches) < len(_appareils(faits)):
        qui += f", dont {accorder(len(caches), 'non affiché')}"
    debut = f"{'Rétabli' if retablir else 'Annulé'} sur {qui} : {_colonnes(faits)}"
    return ' ; '.join([debut] + echecs)


def _appareils(resultats: List[ResultatCellule]) -> List[Optional[int]]:
    return list(dict.fromkeys(r.db_id for r in resultats))


def _qui(resultats: List[ResultatCellule], libelles: Dict[int, str]) -> str:
    appareils = _appareils(resultats)
    if len(appareils) > 1:
        return accorder(len(appareils), 'appareil')
    return libelles.get(appareils[0]) or "un appareil sans référence"


def _colonnes(resultats: List[ResultatCellule]) -> str:
    return ', '.join(dict.fromkeys(r.colonne for r in resultats))
