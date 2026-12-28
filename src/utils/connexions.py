"""
Ce que partagent les accès aux services en ligne (EveryParts, PrestaShop, Agora) :
la lecture de leur fichier `data/<service>.env` et l'envoi HTTPS par urllib.

Une clé lue ici n'est jamais journalisée ni citée dans un message. Chaque client garde
ce qui lui est propre : nettoyage des valeurs, priorité entre fichier et environnement,
délai, erreurs. Agora garde aussi son propre envoi (`TransportUrllib`) : les certificats
y sont chargés avant de compter l'appel, et leur absence y arrête tout.
"""

import os
from typing import Dict, List, Optional, Tuple


def lignes_env(nom_fichier: str, dossier_data: Optional[str] = None) -> List[Tuple[str, str]]:
    """Lignes « CLE=valeur » du fichier, dans l'ordre ; commentaires (#) ignorés, [] sans
    fichier. Espaces en bout de ligne et autour du nom de la clé retirés (« CLE =valeur »
    est accepté) ; la valeur est laissée à chaque client.
    `dossier_data` : par défaut, le dossier de la base."""
    if dossier_data is None:
        from src.core.config import Config
        dossier_data = os.path.dirname(os.path.abspath(Config.DB_FILE))
    chemin = os.path.join(dossier_data, nom_fichier)
    if not os.path.exists(chemin):
        return []
    with open(chemin, encoding='utf-8') as f:
        paires = [ligne.strip().split('=', 1) for ligne in f
                  if '=' in ligne and not ligne.lstrip().startswith('#')]
    return [(cle.strip(), valeur) for cle, valeur in paires]


def envoyer_https(methode: str, url: str, entetes: Dict[str, str], corps: Optional[bytes],
                  delai: float) -> Tuple[int, bytes]:
    """(code, corps) de la réponse, refus HTTP compris ; une panne de réseau lève.
    Certificats introuvables : l'appel part avec les réglages de Python."""
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    try:
        from src.utils.certificats import contexte_ssl
        contexte = contexte_ssl()
    except Exception:
        contexte = None
    requete = Request(url, data=corps, headers=entetes, method=methode)
    try:
        with urlopen(requete, timeout=delai, context=contexte) as r:
            return r.status, r.read()
    except HTTPError as e:
        return e.code, e.read() or b''


__all__ = ['lignes_env', 'envoyer_https']
