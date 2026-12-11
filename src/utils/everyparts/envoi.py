"""
Mise en file d'une fiche et envoi groupé de la file vers EveryParts.

Le circuit, économe en appels (quota mensuel de quelques centaines de requêtes) :
1. la fiche est créée (ou mise à jour) sur PrestaShop, désactivée ;
2. ses appareils rapprochés des modèles EveryParts entrent dans la file ; le reste part
   dans le CSV habituel ;
3. EveryParts importe les produits de PrestaShop chaque nuit à minuit (produits
   désactivés compris) : le lendemain, « Envoyer la file » envoie toutes les
   compatibilités des produits ajoutés avant minuit, par lots de 1 000 mélangeant
   plusieurs produits (environ 1 appel pour 1 000 compatibilités) ;
4. pour une fiche pressée, « Synchro forcée » demande d'abord à EveryParts de relire
   le produit (1 appel de plus par produit), puis l'envoie aussitôt.

Un modèle refusé par EveryParts (« No modele found matching modele_id ») annule tout
le lot : il est retiré du lot et du référentiel, et le lot repart (3 fois au plus).
"""

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from .base import ATTENTE, ENVOYEE, ERREUR, MODELE_INCONNU, BaseEveryParts
from .client import TAILLE_LOT, ClientEveryParts, ErreurEveryParts, QuotaEveryParts
from .rapprochement import Rapprochement, rapprocher

ESSAIS_MODELE_INCONNU = 3
_MODELE_INCONNU = re.compile(r'modele_id\D{0,5}(\d+)', re.I)

Progression = Callable[[int, int, str], None]


def debut_du_jour(maintenant: Optional[datetime] = None) -> datetime:
    """Minuit du jour (heure locale) : l'import nocturne d'EveryParts est passé."""
    m = maintenant or datetime.now()
    return m.replace(hour=0, minute=0, second=0, microsecond=0)


# --- Mise en file d'une fiche ------------------------------------------------------------
def mettre_en_file(base: BaseEveryParts, lignes: Sequence[Sequence], id_produit: int, code: str,
                   maintenant: Optional[datetime] = None) -> Tuple[Rapprochement, int]:
    """Rapproche les lignes d'appareils d'une fiche et met en file celles qui sont liées.
    (rapprochement, compatibilités ajoutées à la file)."""
    resultat = rapprocher(base, lignes)
    ajoutees = base.ajouter(id_produit, code, resultat.ids_modeles, maintenant) if resultat.liees else 0
    return resultat, ajoutees


# --- Envoi de la file --------------------------------------------------------------------
@dataclass
class ResultatEnvoi:
    envoyees: int = 0
    produits: List[int] = field(default_factory=list)          # produits envoyés
    reportes: List[int] = field(default_factory=list)          # ajoutés depuis minuit
    synchronises: List[int] = field(default_factory=list)      # synchro forcée réussie
    modeles_inconnus: int = 0
    erreurs: List[str] = field(default_factory=list)
    partiels: List[str] = field(default_factory=list)
    appels: int = 0
    arret: str = ''                                            # envoi interrompu (quota…)

    def resume(self) -> str:
        morceaux = [f"{self.envoyees} compatibilité(s) envoyée(s) pour {len(self.produits)} produit(s)",
                    f"{self.appels} appel(s)"]
        if self.synchronises:
            morceaux.append(f"{len(self.synchronises)} synchro(s) forcée(s)")
        if self.reportes:
            morceaux.append(f"{len(self.reportes)} produit(s) ajouté(s) depuis minuit, envoyé(s) demain")
        if self.modeles_inconnus:
            morceaux.append(f"{self.modeles_inconnus} modèle(s) inconnu(s) d'EveryParts écarté(s)")
        if self.partiels:
            morceaux.append("envoi partiel : " + ' ; '.join(self.partiels))
        if self.erreurs:
            morceaux.append(f"{len(self.erreurs)} erreur(s)")
        if self.arret:
            morceaux.append(f"interrompu : {self.arret}")
        return ' · '.join(morceaux)


def appels_estimes(nb_compats: int, nb_synchros: int = 0) -> int:
    return math.ceil(nb_compats / TAILLE_LOT) + nb_synchros


def a_envoyer(base: BaseEveryParts, forcer: Iterable[int] = (),
              maintenant: Optional[datetime] = None) -> Tuple[List[int], List[int], int]:
    """(produits envoyables, produits reportés à demain, compatibilités envoyables)."""
    minuit = debut_du_jour(maintenant).strftime('%Y-%m-%d %H:%M:%S')
    forcer = {int(i) for i in forcer}
    prets, reportes = [], []
    for p in base.produits_en_file():
        if not p['attente']:
            continue
        if p['id_product'] in forcer or p['ajoute_le'] < minuit:
            prets.append(p['id_product'])
        else:
            reportes.append(p['id_product'])
    return prets, reportes, len(base.en_attente(prets))


def envoyer_file(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                 forcer: Iterable[int] = (), maintenant: Optional[datetime] = None,
                 progression: Optional[Progression] = None) -> ResultatEnvoi:
    """Envoie les compatibilités en attente des produits synchronisés (import de la nuit,
    ou synchro forcée pour `forcer`). Rien ne part si le quota du mois ne suffit pas."""
    res = ResultatEnvoi()
    forcer = [int(i) for i in forcer]
    appels_avant = base.appels_du_mois(maintenant)
    prets, res.reportes, nb = a_envoyer(base, forcer, maintenant)
    synchros = [i for i in forcer if i in prets]
    besoin = appels_estimes(nb, len(synchros))
    if besoin == 0:
        return res
    if appels_avant + besoin > quota:
        res.arret = (f"quota mensuel insuffisant ({appels_avant} appel(s) sur {quota} ce mois-ci, "
                     f"{besoin} nécessaire(s))")
        return res

    def avancer(texte: str):
        if progression is not None:
            progression(res.envoyees, nb, texte)

    try:
        for id_produit in synchros:
            avancer(f"Synchro forcée du produit n° {id_produit}")
            try:
                client.forcer_synchro(id_produit)
                res.synchronises.append(id_produit)
            except QuotaEveryParts:
                raise
            except ErreurEveryParts as e:
                res.erreurs.append(f"produit n° {id_produit} : synchro refusée ({e})")
                prets.remove(id_produit)
        paires = base.en_attente(prets)
        for debut in range(0, len(paires), TAILLE_LOT):
            lot = paires[debut:debut + TAILLE_LOT]
            avancer(f"Envoi de {len(lot)} compatibilité(s)")
            essais = 0
            while lot:
                try:
                    code, detail = client.envoyer_compats(lot)
                except QuotaEveryParts:
                    raise
                except ErreurEveryParts as e:
                    trouve = _MODELE_INCONNU.search(f"{e} {e.details or ''}")
                    if e.code == 400 and trouve and essais < ESSAIS_MODELE_INCONNU:
                        inconnu = int(trouve.group(1))
                        ecartees = [x for x in lot if x[1] == inconnu]
                        base.marquer(ecartees, MODELE_INCONNU, f"modèle n° {inconnu} inconnu d'EveryParts",
                                     maintenant)
                        base.oublier_modele(inconnu)
                        res.modeles_inconnus += 1
                        lot = [x for x in lot if x[1] != inconnu]
                        essais += 1
                        if ecartees:
                            continue
                    base.marquer(lot, ERREUR, str(e), maintenant)
                    res.erreurs.append(str(e))
                    break
                base.marquer(lot, ENVOYEE, detail if code == 207 else '', maintenant)
                res.envoyees += len(lot)
                for p in dict.fromkeys(p for p, _ in lot):
                    if p not in res.produits:
                        res.produits.append(p)
                if code == 207 and detail:
                    res.partiels.append(detail)
                break
    except QuotaEveryParts as e:
        res.arret = str(e)
    res.appels = base.appels_du_mois(maintenant) - appels_avant
    return res


def client_compte(base: BaseEveryParts, **kwargs) -> ClientEveryParts:
    """Client de la configuration, chaque requête notée pour le quota du mois."""
    return ClientEveryParts.depuis_config(compter=lambda methode, chemin: base.noter_appel(methode, chemin),
                                          **kwargs)
