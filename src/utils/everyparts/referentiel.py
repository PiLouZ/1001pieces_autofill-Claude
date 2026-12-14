"""
Référentiel des modèles EveryParts lu dans l'API (à la source), plutôt que dans un export
SQL de la boutique.

- `GET /api/modeles` rend les modèles dans l'ordre de création, par pages (10 000 au plus,
  près de 2 minutes et 10 Mo par page). Les n° (ps_id) ne se suivent pas toujours : on
  avance donc par position dans la liste, jamais par n°.
- **Chargement complet** : toutes les pages (≈ 76 appels pour ≈ 755 000 modèles,
  ≈ 2 h 20), écrites à part puis basculées d'un coup ; repris là où il s'est arrêté
  (interruption, quota, coupure). Il remplace le référentiel, modèles supprimés compris.
- **Mise à jour** : relit la fin de la liste depuis la dernière position connue (moins
  une marge, pour les modèles supprimés entre-temps), par pages de 2 000 : 1 appel par
  jour en général. Après un export SQL, la position repart du nombre de modèles chargés.
- Les noms des types et des constructeurs viennent de `GET /api/types` et
  `GET /api/manufacturers` (2 appels), seulement quand un n° est inconnu.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from .base import BaseEveryParts
from .client import ClientEveryParts
from src.utils.pluriel import accorder

TAILLE_PAGE = 10000
TAILLE_MAJ = 2000
MARGE = 1000
PAGES_MAJ_MAX = 10                      # au-delà : chargement complet conseillé
MAJ_RECENTE = timedelta(hours=12)

Progression = Callable[[int, int, str], None]


def _nombre(n: int) -> str:
    return f"{n:,}".replace(',', ' ')


class QuotaInsuffisant(Exception):
    """Le quota du mois ne suffit pas pour l'opération demandée."""


@dataclass
class ResultatReferentiel:
    modeles: int = 0                    # modèles lus
    appels: int = 0
    total: int = 0                      # modèles chez EveryParts
    termine: bool = True                # chargement complet allé au bout
    interrompu: str = ''

    def resume(self, complet: bool = False) -> str:
        if complet and not self.termine:
            return (f"chargement interrompu ({self.interrompu or 'arrêt demandé'}) : "
                    f"{accorder(self.modeles, 'modèle lu', affiche=_nombre(self.modeles))}, "
                    f"{accorder(self.appels, 'appel')} ; il reprendra là où il s'est arrêté")
        quoi = "référentiel rechargé" if complet else "référentiel mis à jour"
        return (f"{quoi} : {accorder(self.modeles, 'modèle lu', affiche=_nombre(self.modeles))} "
                f"sur {_nombre(self.total)}, {accorder(self.appels, 'appel')}")


def lignes_modeles(items: List[dict], types: Dict[int, str],
                   constructeurs: Dict[int, str]) -> List[Tuple]:
    lignes = []
    for m in items:
        if not m.get('ps_id') or m.get('deleted_at'):
            continue
        id_type, id_cons = int(m.get('type_id') or 0), int(m.get('manufacturer_id') or 0)
        lignes.append((int(m['ps_id']), id_type or None, types.get(id_type, ''), id_cons or None,
                       constructeurs.get(id_cons, ''), m.get('reference') or '', m.get('name') or '',
                       1 if m.get('active') in (1, '1', True) else 0, m.get('commercial_reference') or None))
    return lignes


def _noms(base: BaseEveryParts, client: ClientEveryParts, items: List[dict]) -> Tuple[Dict, Dict]:
    """Noms des types et constructeurs ; relus dans l'API si un n° est inconnu."""
    types, constructeurs = base.noms('ep_types'), base.noms('ep_constructeurs')
    if any(int(m.get('type_id') or 0) not in types for m in items if m.get('type_id')):
        types.update(client.types())
        base.ecrire_noms('ep_types', types)
    if any(int(m.get('manufacturer_id') or 0) not in constructeurs for m in items if m.get('manufacturer_id')):
        constructeurs.update(client.constructeurs())
        base.ecrire_noms('ep_constructeurs', constructeurs)
    return types, constructeurs


def _verifier_quota(base: BaseEveryParts, quota: int, besoin: int) -> None:
    deja = base.appels_du_mois()
    if deja + besoin > quota:
        raise QuotaInsuffisant(f"quota mensuel insuffisant ({accorder(deja, 'appel')} sur {quota} ce mois-ci, "
                               f"{accorder(besoin, 'nécessaire')})")


def appels_chargement_complet(base: BaseEveryParts, total: Optional[int] = None) -> int:
    """Appels restant à faire pour un chargement complet (ou sa reprise), noms compris."""
    total = total or int(base.meta('api_total') or 0) or base.nb_modeles() or 760000
    deja = int(base.meta('charge_position') or 0)
    return math.ceil(max(total - deja, 1) / TAILLE_PAGE) + 2


def maj_recente(base: BaseEveryParts, maintenant: Optional[datetime] = None) -> bool:
    le = base.meta('maj_le') or ''
    try:
        return (maintenant or datetime.now()) - datetime.strptime(le, '%Y-%m-%d %H:%M:%S') < MAJ_RECENTE
    except ValueError:
        return False


def mettre_a_jour(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                  progression: Optional[Progression] = None) -> ResultatReferentiel:
    """Relit la fin de la liste des modèles depuis la dernière position connue."""
    res = ResultatReferentiel()
    if not base.nb_modeles():
        raise ValueError("référentiel vide : faites d'abord un chargement complet")
    avant = base.appels_du_mois()
    _verifier_quota(base, quota, 1)
    position = int(base.meta('api_position') or 0) or base.nb_modeles()
    offset = max(0, position - MARGE)
    for _ in range(PAGES_MAJ_MAX):
        if progression is not None:
            progression(0, 0, f"Lecture des modèles récents (à partir du n° {offset + 1} de la liste)…")
        items, res.total = client.modeles(offset, TAILLE_MAJ)
        types, constructeurs = _noms(base, client, items)
        base.ecrire_modeles(lignes_modeles(items, types, constructeurs))
        res.modeles += len(items)
        offset += len(items)
        if len(items) < TAILLE_MAJ or offset >= res.total:
            break
        _verifier_quota(base, quota, 1)
    base.ecrire_meta('api_position', str(max(offset, res.total)))
    base.ecrire_meta('api_total', str(res.total))
    base.ecrire_meta('maj_le', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    res.appels = base.appels_du_mois() - avant
    return res


def charger_complet(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                    progression: Optional[Progression] = None,
                    arret: Callable[[], bool] = lambda: False) -> ResultatReferentiel:
    """Toutes les pages, écrites à part puis basculées ; reprise après une interruption."""
    res = ResultatReferentiel(termine=False)
    avant = base.appels_du_mois()
    if base.meta('charge_position') is None:
        base.commencer_chargement()
    offset = int(base.meta('charge_position') or 0)
    total = int(base.meta('api_total') or 0)
    try:
        while True:
            # Le quota doit couvrir toutes les pages restantes : sinon rien ne part (total connu)
            reste = math.ceil(max(total - offset, 1) / TAILLE_PAGE) if total else 1
            _verifier_quota(base, quota, reste)
            if arret():
                res.interrompu = 'arrêt demandé'
                break
            if progression is not None:
                progression(offset, total, f"Modèles {_nombre(offset + 1)} à {_nombre(offset + TAILLE_PAGE)}"
                                           + (f" sur {_nombre(total)}…" if total else "…"))
            items, total = client.modeles(offset, TAILLE_PAGE)
            types, constructeurs = _noms(base, client, items)
            base.ecrire_modeles(lignes_modeles(items, types, constructeurs), en_chargement=True)
            offset += len(items)
            res.modeles += len(items)
            base.ecrire_meta('charge_position', str(offset))
            base.ecrire_meta('api_total', str(total))
            if len(items) < TAILLE_PAGE or offset >= total:
                res.termine = True
                break
    except QuotaInsuffisant as e:
        res.interrompu = str(e)
    except Exception as e:
        res.interrompu = str(e) or type(e).__name__
        if not isinstance(e, (OSError,)) and not hasattr(e, 'code'):
            raise
    res.total = total
    if res.termine:
        base.terminer_chargement(total)
        if progression is not None:
            progression(total, total, "Chargement terminé")
    res.appels = base.appels_du_mois() - avant
    return res
