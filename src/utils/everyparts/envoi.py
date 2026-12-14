"""
Mise en file des compatibilités et envoi groupé de la file vers EveryParts.

Le circuit, économe en appels (quota mensuel de quelques centaines de requêtes) :
1. une fiche est créée (ou mise à jour) sur PrestaShop, désactivée ; ou une fiche du site
   reprise est « envoyée par l'API » depuis l'export des fiches reprises (rattrapage) ;
2. ses appareils rapprochés des modèles EveryParts entrent dans la file ; le reste part
   dans le CSV habituel ;
3. EveryParts importe les produits de PrestaShop chaque nuit à minuit (produits
   désactivés compris) : « Envoyer la file » envoie les compatibilités des fiches ajoutées
   avant minuit, et celles des fiches reprises (déjà sur la boutique, donc déjà chez
   EveryParts), par lots de 1 000 mélangeant plusieurs produits (1 appel par lot) ;
4. pour une fiche pressée, « Synchro forcée » demande d'abord à EveryParts de relire
   le produit (1 appel de plus par produit), puis l'envoie aussitôt.

Avant l'envoi, la présence des produits chez EveryParts est vérifiée (1 appel pour
1 000 produits) : un produit absent reste en attente au lieu de faire échouer un lot.

Quota : rien ne le dépasse. Les fiches passent avant le rattrapage, qui laisse une réserve
(RESERVE appels) pour les fiches du reste du mois ; ce qui ne part pas attend l'envoi suivant.

Un modèle refusé par EveryParts (« No modele found matching modele_id ») annule tout
le lot : il est retiré du lot et du référentiel, et le lot repart (3 fois au plus).
"""

import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from .base import ENVOYEE, ERREUR, FICHE, MODELE_INCONNU, REPRISE, BaseEveryParts
from .client import TAILLE_LOT, ClientEveryParts, ErreurEveryParts, QuotaEveryParts
from .rapprochement import Rapprochement, rapprocher
from src.utils.pluriel import accorder, forme

ESSAIS_MODELE_INCONNU = 3
RESERVE = 50                     # appels gardés pour les fiches quand le rattrapage envoie
_MODELE_INCONNU = re.compile(r'modele_id\D{0,5}(\d+)', re.I)

Progression = Callable[[int, int, str], None]


def debut_du_jour(maintenant: Optional[datetime] = None) -> datetime:
    """Minuit du jour (heure locale) : l'import nocturne d'EveryParts est passé."""
    m = maintenant or datetime.now()
    return m.replace(hour=0, minute=0, second=0, microsecond=0)


# --- Mise en file --------------------------------------------------------------------------
def mettre_en_file(base: BaseEveryParts, lignes: Sequence[Sequence], id_produit: int, code: str,
                   maintenant: Optional[datetime] = None,
                   origine: str = FICHE) -> Tuple[Rapprochement, int]:
    """Rapproche les lignes d'appareils d'un produit et met en file celles qui sont liées.
    (rapprochement, compatibilités ajoutées à la file)."""
    resultat = rapprocher(base, lignes)
    ajoutees = (base.ajouter(id_produit, code, resultat.ids_modeles, maintenant, origine)
                if resultat.liees else 0)
    return resultat, ajoutees


# --- Envoi de la file ------------------------------------------------------------------------
@dataclass
class ResultatEnvoi:
    envoyees: int = 0
    produits: List[int] = field(default_factory=list)          # produits envoyés
    reportes: List[int] = field(default_factory=list)          # fiches ajoutées depuis minuit
    absents: List[int] = field(default_factory=list)           # pas encore chez EveryParts
    synchronises: List[int] = field(default_factory=list)      # synchro forcée réussie
    reportees_quota: int = 0                                   # compatibilités pour le mois prochain
    modeles_inconnus: int = 0
    erreurs: List[str] = field(default_factory=list)
    partiels: List[str] = field(default_factory=list)
    appels: int = 0
    arret: str = ''                                            # envoi interrompu (quota…)

    def resume(self) -> str:
        morceaux = [f"{accorder(self.envoyees, 'compatibilité envoyée')} pour "
                    f"{accorder(len(self.produits), 'produit')}",
                    accorder(self.appels, 'appel')]
        if self.synchronises:
            morceaux.append(accorder(len(self.synchronises), 'synchro forcée'))
        if self.reportes:
            morceaux.append(f"{accorder(len(self.reportes), 'fiche ajoutée')} depuis minuit, "
                            f"{forme(len(self.reportes), 'envoyée')} demain")
        if self.absents:
            morceaux.append(f"{accorder(len(self.absents), 'produit')} pas encore chez EveryParts, "
                            f"{forme(len(self.absents), 'gardé')} en file")
        if self.reportees_quota:
            morceaux.append(f"{accorder(self.reportees_quota, 'compatibilité gardée')} en file pour ménager le quota")
        if self.modeles_inconnus:
            morceaux.append(accorder(self.modeles_inconnus, "modèle inconnu d'EveryParts écarté",
                                     "modèles inconnus d'EveryParts écartés"))
        if self.partiels:
            morceaux.append("envoi partiel : " + ' ; '.join(self.partiels))
        if self.erreurs:
            morceaux.append(accorder(len(self.erreurs), 'erreur'))
        if self.arret:
            morceaux.append(f"interrompu : {self.arret}")
        return ' · '.join(morceaux)


def appels_estimes(nb_compats: int, nb_synchros: int = 0, nb_produits: int = 0) -> int:
    return math.ceil(nb_compats / TAILLE_LOT) + nb_synchros + math.ceil(nb_produits / TAILLE_LOT)


def a_envoyer(base: BaseEveryParts, forcer: Iterable[int] = (),
              maintenant: Optional[datetime] = None) -> Tuple[List[int], List[int], int]:
    """(produits envoyables, fiches reportées à demain, compatibilités envoyables).
    Une fiche reprise est envoyable tout de suite : elle est déjà sur la boutique."""
    minuit = debut_du_jour(maintenant).strftime('%Y-%m-%d %H:%M:%S')
    forcer = {int(i) for i in forcer}
    prets, reportes = [], []
    for p in base.produits_en_file():
        if not p['attente']:
            continue
        if p['id_product'] in forcer or p['origine'] == REPRISE or p['ajoute_le'] < minuit:
            prets.append(p['id_product'])
        else:
            reportes.append(p['id_product'])
    return prets, reportes, len(base.en_attente(prets))


def envoyer_file(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                 forcer: Iterable[int] = (), maintenant: Optional[datetime] = None,
                 progression: Optional[Progression] = None) -> ResultatEnvoi:
    """Envoie ce qui est envoyable, dans la limite du quota du mois (voir le module)."""
    res = ResultatEnvoi()
    forcer = [int(i) for i in forcer]
    appels_avant = base.appels_du_mois(maintenant)
    prets, res.reportes, nb = a_envoyer(base, forcer, maintenant)
    if nb == 0:
        return res
    synchros = [i for i in forcer if i in prets]

    def restant() -> int:
        return quota - base.appels_du_mois(maintenant)

    def avancer(texte: str):
        if progression is not None:
            progression(res.envoyees, nb, texte)

    if restant() < len(synchros) + math.ceil(len(prets) / TAILLE_LOT) + 1:
        res.arret = (f"quota mensuel insuffisant ({accorder(quota - restant(), 'appel')} sur {quota} ce mois-ci)")
        return res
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
        avancer("Vérification des produits chez EveryParts")
        for debut in range(0, len(prets), TAILLE_LOT):
            res.absents += client.produits_absents(prets[debut:debut + TAILLE_LOT])
        prets = [p for p in prets if p not in set(res.absents)]
        paires = base.en_attente(prets, avec_origine=True)
        for debut in range(0, len(paires), TAILLE_LOT):
            lot = paires[debut:debut + TAILLE_LOT]
            fiches = any(origine == FICHE for _, _, origine in lot)
            if restant() < 1 + (0 if fiches else RESERVE):
                res.reportees_quota += len(paires) - debut
                break
            lot = [(p, m) for p, m, _ in lot]
            avancer(f"Envoi de {accorder(len(lot), 'compatibilité')}")
            essais = 0
            while lot:
                try:
                    code, detail = client.envoyer_compats(lot)
                except QuotaEveryParts:
                    raise
                except ErreurEveryParts as e:
                    trouve = _MODELE_INCONNU.search(f"{e} {e.details or ''}")
                    if e.code == 400 and trouve and essais < ESSAIS_MODELE_INCONNU and restant() >= 1:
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
