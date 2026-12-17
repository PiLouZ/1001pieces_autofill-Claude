"""
Accès à l'API EveryParts (documentation : https://1001pieces.every.parts/doc/api/).

- Jeton Sanctum (en-tête `Authorization: Bearer …`), lu dans `data/everyparts.env`
  (EP_URL, EP_TOKEN, EP_QUOTA) ou dans l'environnement ; jamais journalisé.
- Les paramètres passent dans le corps JSON, même en GET.
- `meta.code` fait foi : un refus (droits, quota du mois) revient en HTTP 200 ;
  seule la limite de débit (60 requêtes par minute) revient en vrai HTTP 429.
- Chaque requête compte dans le quota mensuel du forfait (500 par défaut, réglable
  dans le panel) : `compter` est appelé avant chaque requête.
- `transport(méthode, url, en-têtes, corps) → (code, corps)` est remplaçable
  (tests, sans réseau).
"""

import json
import os
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

USER_AGENT = '1001pieces-autofill (Ukoo)'
DELAI = 300                       # une page de 10 000 modèles met près de 2 minutes
URL_PAR_DEFAUT = 'https://1001pieces.every.parts'
QUOTA_PAR_DEFAUT = 500
TAILLE_LOT = 1000                 # compatibilités au plus par envoi groupé
CODES_SUCCES = (200, 201, 202, 207)


class ErreurEveryParts(Exception):
    """Réponse en erreur de l'API (le message ne contient jamais le jeton)."""

    def __init__(self, message: str, code: Optional[int] = None, details: Any = None):
        super().__init__(message)
        self.code = code
        self.details = details


class ConfigAbsente(ErreurEveryParts):
    """data/everyparts.env absent ou incomplet."""


class QuotaEveryParts(ErreurEveryParts):
    """Quota mensuel épuisé, ou limite de débit encore atteinte après une pause."""


def _dossier_data(dossier_data: Optional[str]) -> str:
    if dossier_data is not None:
        return dossier_data
    from src.core.config import Config
    return os.path.dirname(os.path.abspath(Config.DB_FILE))


def _valeurs_fichier(dossier_data: Optional[str] = None) -> Dict[str, str]:
    chemin = os.path.join(_dossier_data(dossier_data), 'everyparts.env')
    if not os.path.exists(chemin):
        return {}
    with open(chemin, encoding='utf-8') as f:
        return {k.strip(): v.strip().strip('"\'') for k, v in
                (l.strip().split('=', 1) for l in f if '=' in l and not l.lstrip().startswith('#'))}


def lire_config(dossier_data: Optional[str] = None) -> Tuple[str, str, int]:
    """(adresse, jeton, quota mensuel), d'après EP_URL / EP_TOKEN / EP_QUOTA
    (environnement, sinon fichier). Sans jeton : ConfigAbsente."""
    valeurs = _valeurs_fichier(dossier_data)
    lire = lambda cle: (os.environ.get(cle) or valeurs.get(cle) or '').strip().strip('"\'')
    url = (lire('EP_URL') or URL_PAR_DEFAUT).rstrip('/')
    jeton = lire('EP_TOKEN')
    try:
        quota = int(lire('EP_QUOTA') or QUOTA_PAR_DEFAUT)
    except ValueError:
        quota = QUOTA_PAR_DEFAUT
    if not jeton:
        raise ConfigAbsente("API EveryParts non configurée (data/everyparts.env : EP_TOKEN=…)")
    return url, jeton, quota


def quota_configure(dossier_data: Optional[str] = None) -> int:
    """Quota mensuel annoncé (EP_QUOTA), même sans jeton."""
    try:
        return int(_valeurs_fichier(dossier_data).get('EP_QUOTA') or os.environ.get('EP_QUOTA')
                   or QUOTA_PAR_DEFAUT)
    except ValueError:
        return QUOTA_PAR_DEFAUT


def _transport_urllib(methode: str, url: str, entetes: Dict[str, str],
                      corps: Optional[bytes]) -> Tuple[int, bytes]:
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    try:
        from src.utils.certificats import contexte_ssl
        contexte = contexte_ssl()
    except Exception:
        contexte = None
    requete = Request(url, data=corps, headers=entetes, method=methode)
    try:
        with urlopen(requete, timeout=DELAI, context=contexte) as r:
            return r.status, r.read()
    except HTTPError as e:
        return e.code, e.read() or b''


def _message(meta: Dict[str, Any], doc: Any, code: int) -> str:
    morceaux = []
    for cle in ('errorType', 'errorDetails', 'message'):
        valeur = meta.get(cle) if isinstance(meta, dict) else None
        if valeur in (None, '', []):
            continue
        morceaux.append(', '.join(map(str, valeur)) if isinstance(valeur, list) else str(valeur))
    if not morceaux and isinstance(doc, dict) and doc.get('message'):
        morceaux.append(str(doc['message']))
    return f"EveryParts {code} : " + (' ; '.join(morceaux) or 'erreur sans détail')


class ClientEveryParts:
    """Les quelques routes utiles à l'outil : synchro d'un produit, vérification
    de produits, envoi groupé de compatibilités."""

    def __init__(self, url: str, jeton: str,
                 transport: Optional[Callable[[str, str, Dict[str, str], Optional[bytes]],
                                              Tuple[int, bytes]]] = None,
                 compter: Optional[Callable[[str, str], None]] = None,
                 pause: Callable[[float], None] = time.sleep):
        self.url = url.rstrip('/')
        self._jeton = jeton
        self.transport = transport or _transport_urllib
        self.compter = compter
        self.pause = pause

    @classmethod
    def depuis_config(cls, compter: Optional[Callable[[str, str], None]] = None,
                      dossier_data: Optional[str] = None) -> 'ClientEveryParts':
        url, jeton, _quota = lire_config(dossier_data)
        return cls(url, jeton, compter=compter)

    # --- Appel et enveloppe ---------------------------------------------------------------
    def appel(self, methode: str, chemin: str, corps: Optional[dict] = None,
              accepter: Iterable[int] = ()) -> Tuple[Dict[str, Any], Any]:
        """(meta, response). `meta.code` hors succès et hors `accepter` : ErreurEveryParts."""
        entetes = {'Authorization': f'Bearer {self._jeton}', 'Accept': 'application/json',
                   'Content-Type': 'application/json', 'User-Agent': USER_AGENT}
        donnees = json.dumps(corps if corps is not None else {}).encode('utf-8')
        url = f"{self.url}/api/{chemin.lstrip('/')}"
        for essai in range(2):
            if self.compter is not None:
                self.compter(methode, chemin)
            code, brut = self.transport(methode, url, entetes, donnees)
            if code == 429 and essai == 0:          # limite de débit : une pause, un essai
                self.pause(61)
                continue
            break
        if code == 429:
            raise QuotaEveryParts("EveryParts : limite de 60 requêtes par minute atteinte", 429)
        try:
            doc = json.loads((brut or b'').decode('utf-8') or 'null')
        except ValueError:
            raise ErreurEveryParts(f"EveryParts {code} : réponse illisible", code)
        meta = doc.get('meta') if isinstance(doc, dict) and isinstance(doc.get('meta'), dict) else {}
        try:
            mcode = int(meta.get('code', code))
        except (TypeError, ValueError):
            mcode = code
        reponse = doc.get('response') if isinstance(doc, dict) and 'response' in doc else doc
        if mcode == 429:
            raise QuotaEveryParts(_message(meta, doc, mcode) + " (quota mensuel)", 429,
                                  meta.get('errorDetails'))
        if mcode in CODES_SUCCES or mcode in tuple(accepter):
            meta = dict(meta, code=mcode)
            return meta, reponse
        message = _message(meta, doc, mcode)
        if mcode == 403:
            message += " (droit du jeton manquant : read, create et update sont nécessaires)"
        raise ErreurEveryParts(message, mcode, meta.get('errorDetails'))

    # --- Produits ------------------------------------------------------------------------
    def forcer_synchro(self, id_produit: int) -> None:
        """Comme le bouton du module : EveryParts relit le produit dans PrestaShop
        (produits désactivés compris) et le crée ou le met à jour. Demande le droit
        `update` du jeton (la documentation annonce `read`, à tort : essai du 11/12/2026)."""
        self.appel('GET', f'products/forceSyncProduct/{int(id_produit)}')

    def produits_absents(self, ids: List[int]) -> List[int]:
        """Parmi `ids` (1 000 au plus), ceux qu'EveryParts ne connaît pas encore."""
        meta, _ = self.appel('POST', 'products/bulkcheck',
                             {'product_ids': [int(i) for i in ids]}, accepter=(404,))
        if meta.get('code') != 404:
            return []
        details = meta.get('errorDetails') or []
        return sorted({int(i) for i in details if str(i).isdigit()})

    def modeles_compatibles(self, id_produit: int) -> Optional[set]:
        """N° des modèles compatibles avec le produit chez EveryParts (compatibilités
        supprimées exclues), toutes années confondues ; None si EveryParts ne connaît pas
        le produit. Réponse non paginée, en liste de listes (essai du 17/12/2026)."""
        meta, reponse = self.appel('GET', f'compats/products/{int(id_produit)}', accepter=(404,))
        if meta.get('code') == 404:
            texte = _message(meta, None, 404).lower()
            return set() if 'association' in texte else None

        def aplatir(x):
            if isinstance(x, dict):
                yield x
            elif isinstance(x, list):
                for e in x:
                    yield from aplatir(e)
        return {int(c['modele_id']) for c in aplatir(reponse)
                if c.get('modele_id') is not None and not c.get('deleted_at')}

    # --- Référentiel : modèles, types, constructeurs -------------------------------------
    @staticmethod
    def _liste(reponse: Any) -> List[dict]:
        """Les listes de l'API arrivent parfois emballées dans une liste ([[...]])."""
        if isinstance(reponse, list) and len(reponse) == 1 and isinstance(reponse[0], list):
            return reponse[0]
        return reponse if isinstance(reponse, list) else []

    def modeles(self, offset: int, limit: int) -> Tuple[List[dict], int]:
        """Une page des modèles, dans l'ordre de création (inactifs compris) :
        (modèles, nombre total de modèles)."""
        meta, reponse = self.appel('GET', 'modeles', {'offset': int(offset), 'limit': int(limit)})
        return self._liste(reponse), int(meta.get('total_count') or 0)

    def types(self) -> Dict[int, str]:
        _, reponse = self.appel('GET', 'types')
        return {int(t['ps_id']): str(t.get('name') or '') for t in self._liste(reponse) if t.get('ps_id')}

    def constructeurs(self) -> Dict[int, str]:
        _, reponse = self.appel('GET', 'manufacturers')
        return {int(m['ps_id']): str(m.get('name') or '') for m in self._liste(reponse) if m.get('ps_id')}

    # --- Compatibilités ------------------------------------------------------------------
    def envoyer_compats(self, paires: List[Tuple[int, int]]) -> Tuple[int, str]:
        """Envoi groupé (1 000 au plus) de (n° de produit, n° de modèle) : (code, détail).
        202 : tout accepté (traité en tâche de fond) ; 207 : en partie, détail global."""
        if len(paires) > TAILLE_LOT:
            raise ValueError(f"{len(paires)} compatibilités : {TAILLE_LOT} au plus par envoi")
        compats = [{'modele_id': int(m), 'product_id': int(p)} for p, m in paires]
        meta, _ = self.appel('PUT', 'compats/bulkstore', {'compats': compats})
        details = meta.get('errorDetails')
        if isinstance(details, list):
            details = ' ; '.join(map(str, details))
        return int(meta.get('code', 202)), str(details or '')
