"""Proposition Type / Fabricant d'un appareil d'après ses références — règle unique.

Partagée par l'import (chemin standard, `ImportManager._try_auto_complete`) et par
le bouton « Données → Autocomplétion » (`DataManagementService`). Auparavant chacun
portait sa copie de la requête, et celle du bouton n'avait pas suivi la v3.89.0 :
elle prenait des auto-complétés non vérifiés comme source et ne disait pas d'où
venait la valeur proposée.

Règle :
- correspondance exacte sur les références non vides (ref_modele, commercial_ref),
  puis, pour ce qui reste vide, à la casse près (« ww001 » = « WW001 ») parmi les
  écritures connues en base (`EcrituresReferences`) ;
- seuls les appareils ayant Type ET Fabricant servent de source ;
- un appareil auto-complété non encore vérifié ne sert pas de source : sa valeur
  n'est qu'une déduction, la recompter gonflerait la confiance (« 3/3 » pour « 1/1 ») ;
- la combinaison la plus fréquente l'emporte, ex aequo départagés par valeur
  (choix reproductible) ; l'accord / total donne l'indice de confiance tracé.

Pur Python : lit via `db_manager.combinaisons_type_fabricant`, n'écrit rien.
"""

from dataclasses import dataclass
from typing import Any, Dict

# Champs que la règle sait compléter, dans l'ordre d'application.
CHAMPS_PROPOSABLES = ('type', 'manufacturer')


@dataclass(frozen=True)
class PropositionChamp:
    """Valeur proposée pour un champ vide, avec sa provenance."""
    valeur: str
    source: str     # référence d'un appareil source (exemple affiché à la revue)
    accord: int     # appareils sources donnant cette valeur
    total: int      # appareils sources trouvés


class EcrituresReferences:
    """Écritures en base d'une référence qui ne diffèrent que par la casse.

    Remplie une fois (par lot ou par session d'import), sans lecture par appareil.
    Seules les références qui ne sont pas tout en majuscules sont retenues : l'écriture
    en majuscules, de loin la plus fréquente, se déduit. La casse est pliée par Python :
    lettres accentuées comprises, ce que NOCASE ne fait pas."""

    def __init__(self, references=()):
        self._autres = {}       # réf. en minuscules → écritures non tout en majuscules
        for ref in references:
            self.ajouter(ref)

    def ajouter(self, ref) -> None:
        if ref and ref != ref.upper():
            self._autres.setdefault(ref.lower(), set()).add(ref)

    def __call__(self, ref: str) -> set:
        return {ref, ref.upper()} | self._autres.get(ref.lower(), set())

    def utiles(self, appareil_data: Dict[str, Any]) -> bool:
        """Une référence de l'appareil a-t-elle une autre écriture possible ? Sinon,
        la comparaison sans la casse ne donnerait rien de plus que l'exacte."""
        return any(len(self(str(appareil_data.get(colonne) or '').strip())) > 1
                   for colonne in ('ref_modele', 'commercial_ref'))


def proposer_type_fabricant(db_manager, appareil_data: Dict[str, Any],
                            ecritures=None) -> Dict[str, PropositionChamp]:
    """Propositions pour les champs Type / Fabricant VIDES de l'appareil.

    Args:
        db_manager: expose `combinaisons_type_fabricant(references)`.
        appareil_data: champs de l'appareil (au moins type, manufacturer,
            ref_modele, commercial_ref ; valeurs absentes ou None = vides).
        ecritures: fonction réf. → écritures acceptées (casses différentes) ;
            None = l'écriture exacte seulement.
    Returns:
        {champ: PropositionChamp} pour chaque champ vide complétable ; {} si les
        deux champs sont remplis, si aucune référence n'est renseignée ou si
        aucun appareil source ne correspond.
    """
    vides = [champ for champ in CHAMPS_PROPOSABLES
             if not str(appareil_data.get(champ) or '').strip()]
    if not vides:
        return {}

    references = {}
    for colonne in ('ref_modele', 'commercial_ref'):
        valeur = str(appareil_data.get(colonne) or '').strip()
        if valeur:
            references[colonne] = sorted(ecritures(valeur)) if ecritures else [valeur]
    if not references:
        return {}

    resultats = db_manager.combinaisons_type_fabricant(references)
    if not resultats:
        return {}

    gagnante = resultats[0]
    exemple = gagnante[3]
    total = sum(r[2] for r in resultats)
    position = {'type': 0, 'manufacturer': 1}
    propositions = {}
    for champ in vides:
        valeur = gagnante[position[champ]]
        accord = sum(r[2] for r in resultats if r[position[champ]] == valeur)
        propositions[champ] = PropositionChamp(valeur, exemple or '', accord, total)
    return propositions
