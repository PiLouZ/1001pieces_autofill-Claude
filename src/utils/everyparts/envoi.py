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

EveryParts enregistre les compatibilités pendant l'appel (≈ 0,55 s chacune, mesuré le
14/12/2026) : un lot de plus de 150 à 180 dépasse les 100 s de Cloudflare, placé devant
le serveur, qui coupe la réponse (HTTP 524) alors que le serveur finit l'enregistrement.
Un 524 sur l'envoi compte donc comme envoyé, « réponse coupée, à confirmer dans le panel ».

Vérification (`verifier_envois`) : 10 minutes après, les compatibilités « à confirmer »
d'un produit sont relues chez EveryParts (1 appel par produit) ; présentes, elles sont
confirmées ; absentes, elles repartent en file (EveryParts ignore sans erreur une
compatibilité déjà là : un renvoi ne crée pas de doublon).
"""

import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .base import ENVOYEE, ERREUR, FICHE, MODELE_INCONNU, REPRISE, BaseEveryParts, maintenant_texte
from .client import TAILLE_LOT, ClientEveryParts, ErreurEveryParts, QuotaEveryParts
from .rapprochement import Rapprochement, rapprocher
from src.core.logger import app_logger
from src.utils.pluriel import accorder, forme

ESSAIS_MODELE_INCONNU = 3
RESERVE = 50                     # appels gardés pour les fiches quand le rattrapage envoie
SECONDES_PAR_COMPAT = 0.55       # durée d'enregistrement chez EveryParts, pendant l'appel
ATTENTE_MAX = 125                # au-delà, Cloudflare a coupé la réponse (524)
CODE_COUPE = 524
NOTE_COUPEE = ("réponse coupée par Cloudflare après 100 s (524), EveryParts a poursuivi "
               "l'enregistrement : à confirmer dans le panel")
DELAI_VERIFICATION = timedelta(minutes=10)   # EveryParts finit le lot coupé en tâche de fond
_MODELE_INCONNU = re.compile(r'modele_id\D{0,5}(\d+)', re.I)

Progression = Callable[[int, int, str], None]


def attente_estimee(nb_compats: int) -> float:
    """Secondes d'attente prévues pour un lot : l'enregistrement, ou la coupure de Cloudflare."""
    return min(nb_compats * SECONDES_PAR_COMPAT, ATTENTE_MAX)


def debut_du_jour(maintenant: Optional[datetime] = None) -> datetime:
    """Minuit du jour (heure locale) : l'import nocturne d'EveryParts est passé."""
    m = maintenant or datetime.now()
    return m.replace(hour=0, minute=0, second=0, microsecond=0)


def limite_ajout(maintenant: Optional[datetime] = None) -> str:
    """Minuit du jour, écrit comme `ajoute_le` : à calculer une fois pour toute la file."""
    return debut_du_jour(maintenant).strftime('%Y-%m-%d %H:%M:%S')


def fiche_prete(p: Dict, limite: str) -> bool:
    """Règle unique de l'envoi et de la fenêtre : EveryParts connaît déjà le produit, parce
    que la fiche est reprise du site (déjà sur la boutique) ou ajoutée avant minuit."""
    return p['origine'] == REPRISE or p['ajoute_le'] < limite


# --- Mise en file --------------------------------------------------------------------------
def mettre_en_file(base: BaseEveryParts, lignes: Sequence[Sequence], id_produit: int, code: str,
                   maintenant: Optional[datetime] = None,
                   origine: str = FICHE, libelle: str = '') -> Tuple[Rapprochement, int]:
    """Rapproche les lignes d'appareils d'un produit et met en file celles qui sont liées,
    avec leur ligne d'appareil (CSV si EveryParts refuse le modèle) et le libellé de la fiche.
    (rapprochement, compatibilités ajoutées à la file)."""
    resultat = rapprocher(base, lignes)
    ajoutees = 0
    if resultat.liees:
        lignes_par_modele = {}
        for ligne, id_modele in resultat.liees:
            lignes_par_modele.setdefault(id_modele, ligne)
        ajoutees = base.ajouter(id_produit, code, resultat.ids_modeles, maintenant, origine,
                                libelle=libelle, lignes=lignes_par_modele)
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
    coupees: int = 0                                           # envoyées, réponse coupée (524)
    erreurs: List[str] = field(default_factory=list)
    partiels: List[str] = field(default_factory=list)
    appels: int = 0
    arret: str = ''                                            # envoi interrompu (quota…)
    verification: Optional['ResultatVerification'] = None      # envois coupés relus avant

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
        if self.coupees:
            morceaux.append(f"réponse coupée après 100 s pour {accorder(self.coupees, 'compatibilité')}, "
                            f"à confirmer dans le panel EveryParts")
        if self.partiels:
            morceaux.append("envoi partiel : " + ' ; '.join(self.partiels))
        if self.erreurs:
            morceaux.append(accorder(len(self.erreurs), 'erreur'))
        if self.arret:
            morceaux.append(f"interrompu : {self.arret}")
        if self.verification is not None and self.verification.produits:
            morceaux.append("avant l'envoi, " + self.verification.resume())
        return ' · '.join(morceaux)


def appels_estimes(nb_compats: int, nb_synchros: int = 0, nb_produits: int = 0) -> int:
    return math.ceil(nb_compats / TAILLE_LOT) + nb_synchros + math.ceil(nb_produits / TAILLE_LOT)


def a_envoyer(base: BaseEveryParts, forcer: Iterable[int] = (),
              maintenant: Optional[datetime] = None) -> Tuple[List[int], List[int], int]:
    """(produits envoyables, fiches reportées à demain, compatibilités envoyables).
    `forcer` : produits envoyés sans attendre l'import de la nuit (« Synchro forcée »)."""
    limite = limite_ajout(maintenant)
    forcer = {int(i) for i in forcer}
    prets, reportes = [], []
    for p in base.produits_en_file():
        if not p['attente']:
            continue
        if p['id_product'] in forcer or fiche_prete(p, limite):
            prets.append(p['id_product'])
        else:
            reportes.append(p['id_product'])
    return prets, reportes, len(base.en_attente(prets))


def envoyer_file(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                 forcer: Iterable[int] = (), maintenant: Optional[datetime] = None,
                 progression: Optional[Progression] = None,
                 debut_lot: Optional[Callable[[int], None]] = None) -> ResultatEnvoi:
    """Envoie ce qui est envoyable, dans la limite du quota du mois (voir le module).
    `debut_lot(taille)` : appelé juste avant chaque envoi d'un lot (attente affichée)."""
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
                app_logger.warning(f"[EveryParts] synchro forcée du produit n° {id_produit} refusée : {e}")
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
                if debut_lot is not None:
                    debut_lot(len(lot))
                erreur = None
                try:
                    code, detail = client.envoyer_compats(lot)
                except QuotaEveryParts:
                    raise
                except ErreurEveryParts as e:
                    erreur = e
                if erreur is not None and erreur.code == CODE_COUPE:
                    n = len(lot)
                    app_logger.warning(f"[EveryParts] {erreur} : {accorder(n, 'compatibilité')} "
                                       f"{forme(n, 'comptée')} comme {forme(n, 'envoyée')}, {NOTE_COUPEE}")
                    code, detail, erreur = CODE_COUPE, NOTE_COUPEE, None
                    res.coupees += n
                if erreur is not None:
                    trouve = _MODELE_INCONNU.search(f"{erreur} {erreur.details or ''}")
                    if erreur.code == 400 and trouve and essais < ESSAIS_MODELE_INCONNU and restant() >= 1:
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
                    app_logger.warning(f"[EveryParts] lot de {accorder(len(lot), 'compatibilité')} "
                                       f"en erreur : {erreur} (détails : {erreur.details or 'aucun'})")
                    base.marquer(lot, ERREUR, str(erreur), maintenant)
                    res.erreurs.append(str(erreur))
                    break
                base.marquer(lot, ENVOYEE, detail if code in (207, CODE_COUPE) else '', maintenant)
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


# --- Vérification des envois à la réponse coupée ---------------------------------------------
@dataclass
class ResultatVerification:
    produits: int = 0                                          # produits relus chez EveryParts
    confirmees: int = 0
    remises: int = 0                                           # absentes chez EveryParts : en file
    produits_remis: List[int] = field(default_factory=list)
    inconnus: List[int] = field(default_factory=list)          # produit inconnu d'EveryParts
    erreurs: List[str] = field(default_factory=list)
    restants: int = 0                                          # pas vérifiés (quota)

    def resume(self) -> str:
        morceaux = [f"{accorder(self.produits, 'produit vérifié')} chez EveryParts",
                    f"{accorder(self.confirmees, 'compatibilité confirmée')}"]
        if self.remises:
            morceaux.append(f"{accorder(self.remises, 'compatibilité absente')}, "
                            f"{forme(self.remises, 'remise')} en file pour "
                            f"{accorder(len(self.produits_remis), 'produit')}")
        if self.inconnus:
            morceaux.append(f"{accorder(len(self.inconnus), 'produit inconnu')} d'EveryParts, "
                            f"{forme(len(self.inconnus), 'resté')} à confirmer")
        if self.restants:
            morceaux.append(f"{accorder(self.restants, 'produit')} à vérifier plus tard (quota)")
        if self.erreurs:
            morceaux.append(accorder(len(self.erreurs), 'erreur'))
        return ' · '.join(morceaux)


def a_verifier(base: BaseEveryParts, maintenant: Optional[datetime] = None) -> List[int]:
    """Produits « à confirmer » envoyés depuis au moins DELAI_VERIFICATION."""
    avant = maintenant_texte((maintenant or datetime.now()) - DELAI_VERIFICATION)
    return base.a_verifier(avant)


def verifier_envois(base: BaseEveryParts, client: ClientEveryParts, quota: int,
                    ids: Optional[Iterable[int]] = None, maintenant: Optional[datetime] = None,
                    progression: Optional[Progression] = None) -> ResultatVerification:
    """Relit chez EveryParts les produits « à confirmer » (`ids`, sinon ceux envoyés depuis
    au moins 10 minutes) : présentes confirmées, absentes remises en file. 1 appel par produit,
    jamais au-delà du quota du mois."""
    res = ResultatVerification()
    a_faire = [int(i) for i in ids] if ids is not None else a_verifier(base, maintenant)
    a_faire = [p for p in a_faire if p in set(base.a_verifier())]
    for rang, id_produit in enumerate(a_faire):
        if quota - base.appels_du_mois(maintenant) < 1:
            res.restants = len(a_faire) - rang
            break
        if progression is not None:
            progression(rang, len(a_faire), f"Vérification chez EveryParts : produit n° {id_produit}")
        try:
            presents = client.modeles_compatibles(id_produit)
        except QuotaEveryParts as e:
            res.erreurs.append(str(e))
            res.restants = len(a_faire) - rang
            break
        except ErreurEveryParts as e:
            app_logger.warning(f"[EveryParts] vérification du produit n° {id_produit} : {e}")
            res.erreurs.append(f"produit n° {id_produit} : {e}")
            continue
        res.produits += 1
        if presents is None:
            res.inconnus.append(id_produit)
            continue
        confirmees, remises = base.verifier(id_produit, presents, maintenant)
        res.confirmees += confirmees
        res.remises += remises
        if remises:
            res.produits_remis.append(id_produit)
            app_logger.warning(f"[EveryParts] produit n° {id_produit} : "
                               f"{accorder(remises, 'compatibilité absente')} après une réponse coupée, "
                               f"{forme(remises, 'remise')} en file")
    return res
