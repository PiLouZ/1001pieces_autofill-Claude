"""
Rapprochement des appareils de l'outil avec les modèles EveryParts (référentiel local).

Mêmes règles que CompatsRadar, réduites à ce qui peut partir sans relecture :
- même constructeur, même type, même référence technique et même nom commercial,
  à la ponctuation et aux accents près : lié automatiquement (modèle actif d'abord) ;
- référence trouvée mais nom commercial différent : « à valider » ;
- rien sous ce constructeur et ce type : « absent ».

Les lignes « à valider » et « absent » repartent dans le CSV EveryParts habituel :
son import crée les modèles manquants sans consommer d'appel à l'API.
Une ligne d'appareil est celle de l'export CSV : (type, marque, réf. modèle,
nom commercial, autre réf., réf. de la pièce).
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .base import BaseEveryParts, cle_modele, cle_texte
from src.utils.pluriel import accorder, forme

LIE, A_VALIDER, ABSENT, SANS_REFERENCE = 'lie', 'a_valider', 'absent', 'sans_reference'

# Écritures de l'outil → constructeur d'EveryParts, essayées quand l'écriture de l'outil
# n'existe pas chez EveryParts (mêmes alias que CompatsRadar)
ALIAS_CONSTRUCTEURS = {
    'HOTPOINT': ('HOTPOINTARISTON',),
    'ARISTON': ('HOTPOINTARISTON',),
    'ARTHURMARTIN': ('ARTHURMARTINELECTROLUX',),
    'ELECTROLUXARTHURMARTIN': ('ARTHURMARTINELECTROLUX',),
    'BSH': ('BOSCH',),
}


def nom_commercial(nom: str, reference: str) -> str:
    """Nom commercial d'un modèle EveryParts nommé « réf. technique - nom commercial »."""
    nom, reference = nom or '', reference or ''
    if reference and nom.startswith(reference + ' - '):
        return nom[len(reference) + 3:]
    if ' - ' in nom:
        return nom.split(' - ', 1)[1]
    return nom


@dataclass
class Rapprochement:
    liees: List[Tuple[Sequence, int]] = field(default_factory=list)     # (ligne, n° de modèle)
    restantes: List[Sequence] = field(default_factory=list)              # lignes pour le CSV
    statuts: Dict[str, int] = field(default_factory=dict)

    @property
    def ids_modeles(self) -> List[int]:
        return list(dict.fromkeys(m for _, m in self.liees))

    def compter(self, statut: str) -> None:
        self.statuts[statut] = self.statuts.get(statut, 0) + 1

    def _raisons_csv(self) -> List[Tuple[int, str]]:
        """(nombre, raison accordée) des lignes qui partent dans le CSV, dans l'ordre fixe."""
        return [(n, forme(n, sing, plur)) for statut, sing, plur in
                ((A_VALIDER, 'à valider', None),
                 (ABSENT, "absente d'EveryParts", "absentes d'EveryParts"),
                 (SANS_REFERENCE, 'sans référence', 'sans référence'))
                if (n := self.statuts.get(statut))]

    def resume(self) -> str:
        restantes = len(self.restantes)
        texte = accorder(len(self.ids_modeles), 'compatibilité rapprochée')
        if restantes:
            detail = ', '.join(f"{n} {raison}" for n, raison in self._raisons_csv())
            texte += f", {accorder(restantes, 'ligne')} pour le CSV ({detail})"
        return texte

    def lignes_historique(self, ajoutees: int) -> List[str]:
        """Lignes de la carte d'historique, sans redite : ce qui part par l'API, puis ce
        qui part dans le CSV (une seule raison : nommée sans répéter le nombre)."""
        lignes = [f"{accorder(len(self.ids_modeles), 'compatibilité rapprochée')} · "
                  f"{accorder(ajoutees, 'nouvelle')} en file d'attente"]
        if self.restantes:
            raisons = self._raisons_csv()
            detail = (raisons[0][1] if len(raisons) == 1
                      else ', '.join(f"{n} {raison}" for n, raison in raisons))
            lignes.append(f"{accorder(len(self.restantes), 'ligne')} pour le CSV : {detail}")
        return lignes


def _candidats(base: BaseEveryParts, marque: str, type_: str, reference: str) -> List[Dict]:
    cle_marque = cle_texte(marque)
    for marque_ep in (cle_marque,) + ALIAS_CONSTRUCTEURS.get(cle_marque, ()):
        modeles = base.modeles_par_cle(f"{marque_ep}|{cle_texte(type_)}|{cle_texte(reference)}")
        if modeles:
            return modeles
    return []


def rapprocher_ligne(base: BaseEveryParts, ligne: Sequence) -> Tuple[str, Optional[int]]:
    type_, marque, reference, commercial = (list(ligne) + [''] * 4)[:4]
    if not (reference or '').strip() or not (marque or '').strip() or not (type_ or '').strip():
        return SANS_REFERENCE, None
    candidats = _candidats(base, marque, type_, reference)
    if not candidats:
        return ABSENT, None
    cle_com = cle_texte(commercial)
    memes = [m for m in candidats
             if not cle_com or cle_com in (cle_texte(m.get('commercial')),
                                           cle_texte(nom_commercial(m['nom'], m['reference'])))]
    if memes:
        return LIE, memes[0]['id']           # trié : actif d'abord, puis n° le plus ancien
    return A_VALIDER, None


def rapprocher(base: BaseEveryParts, lignes: Sequence[Sequence]) -> Rapprochement:
    resultat = Rapprochement()
    for ligne in lignes:
        statut, id_modele = rapprocher_ligne(base, ligne)
        resultat.compter(statut)
        if statut == LIE:
            resultat.liees.append((ligne, id_modele))
        else:
            resultat.restantes.append(ligne)
    return resultat
