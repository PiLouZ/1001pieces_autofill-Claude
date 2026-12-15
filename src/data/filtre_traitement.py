"""Filtres « lignes à traiter » de la barre d'état : un seul actif à la fois.

- INCOMPLETES : Type ou Fabricant vide (bouton « Lignes à traiter ») ; il circule
  toujours sous la forme historique `incomplete_filter=True`.
- SUGGESTIONS : appareils ayant une suggestion Type/Marque en attente (en
  mémoire dans le modèle : leurs identifiants sont passés au filtre).
- AUTOCOMPLETES : appareils auto-complétés à vérifier (table de trace).
- TYPES_PROPOSES : appareils au type proposé par une règle de nomenclature
  (identifiants relus par la revue, comme le compteur du bouton).

Les trois derniers circulent dans le paramètre `incomplete_filter` des
requêtes (pages, total, sauts ▲▼) sous la forme d'un FiltreTraitement : une
seule source pour le périmètre affiché (DatabaseManager._build_load_conditions).
"""

import json
from dataclasses import dataclass
from typing import List, Tuple

INCOMPLETES = 'incompletes'
SUGGESTIONS = 'suggestions'
AUTOCOMPLETES = 'autocompletes'
TYPES_PROPOSES = 'types_proposes'

GENRES = (INCOMPLETES, SUGGESTIONS, AUTOCOMPLETES, TYPES_PROPOSES)

# Libellés courts (barre d'état, « N résultats (filtre : …) »)
LIBELLES = {
    INCOMPLETES: "lignes à traiter",
    SUGGESTIONS: "suggestions à valider",
    AUTOCOMPLETES: "auto-complétés à vérifier",
    TYPES_PROPOSES: "types proposés",
}


@dataclass(frozen=True)
class FiltreTraitement:
    """Filtre autre que les incomplètes. Immuable et hachable : il entre tel quel
    dans les clés de cache de pages (préchargement)."""
    genre: str
    ids: Tuple[int, ...] = ()

    def __bool__(self) -> bool:
        return True

    def condition(self, alias: str = "a") -> Tuple[str, List]:
        """Condition SQL (sur l'alias de la table appareils) et ses paramètres."""
        if self.genre == AUTOCOMPLETES:
            return (f"EXISTS (SELECT 1 FROM appareils_autocompletes t "
                    f"WHERE t.appareil_id = {alias}.id)", [])
        if self.genre in (SUGGESTIONS, TYPES_PROPOSES):
            # Un seul paramètre quel que soit le nombre d'appareils (pas de
            # limite de « ? » de SQLite) : liste JSON dépliée par json_each
            return (f"{alias}.id IN (SELECT value FROM json_each(?))",
                    [json.dumps([int(i) for i in self.ids])])
        raise ValueError(f"filtre de traitement inconnu : {self.genre}")


def genre_du_filtre(valeur):
    """Genre d'une valeur de `incomplete_filter` (True, False/None ou
    FiltreTraitement) : INCOMPLETES, un autre genre, ou None."""
    if isinstance(valeur, FiltreTraitement):
        return valeur.genre
    return INCOMPLETES if valeur else None
