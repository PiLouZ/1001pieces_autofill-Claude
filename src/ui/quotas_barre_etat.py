"""Quotas d'API restants dans la barre d'état, à côté du numéro de version.

    [logo Agora] 7 · 3   [logo EveryParts] 4 812   v3.115.0

- Agora : deux quotas du jour (appareils compatibles · prix et disponibilité), remis
  à zéro à minuit UTC ;
- EveryParts : appels restants du mois.

Les deux compteurs sont tenus en local (agora.db, everyparts.db) : les lire ne coûte
aucun appel. Logo seul dans la barre, nom de la plateforme et détail dans l'infobulle.
Une plateforme sans clé configurée n'est pas affichée. Un clic ouvre sa fenêtre.

Pendant un envoi EveryParts (ou une mise à jour du référentiel), une petite barre de
progression s'affiche juste après le logo EveryParts, que la fenêtre EveryParts soit
ouverte ou non (`BarreTacheEveryParts`, alimentée par `everyparts_suivi`).
"""

from typing import Callable, Dict, Optional, Tuple

from src.core.logger import app_logger
from src.utils.pluriel import accorder, forme

from ..utils.qt_imports import QHBoxLayout, QLabel, QProgressBar, Qt, QTimer, QWidget
from .style_manager import StyleManager, logo_path

SEUIL_AGORA = 2                  # appels restants (par service) à partir desquels on prévient
RAFRAICHIR_MS = 60_000           # relecture des compteurs (passage de minuit UTC compris)

Quota = Tuple[int, int]          # (restants, quota)


# --- Lecture des compteurs (sans Qt) ---------------------------------------------------------
def quotas_agora(base=None, cle: Optional[str] = None) -> Optional[Dict[str, Quota]]:
    """{service: (restants, quota)} ; None sans clé d'API Agora."""
    from src.utils.agora.client import APPAREILS, INFO, ClientAgora, lire_cle
    if not (cle or lire_cle()):
        return None
    if base is None:
        from src.utils.agora.stockage import BaseAgora
        base = BaseAgora()
    client = ClientAgora(base, cle='-')
    return {s: (client.restants(s), client.quota) for s in (APPAREILS, INFO)}


def quota_everyparts(base=None, configure: Optional[Callable] = None) -> Optional[Quota]:
    """(restants, quota) du mois ; None sans jeton d'API EveryParts."""
    from src.utils.everyparts.client import ConfigAbsente, lire_config
    try:
        _, _, quota = (configure or lire_config)()
    except ConfigAbsente:
        return None
    if base is None:
        from src.utils.everyparts.base import BaseEveryParts
        base = BaseEveryParts()
    return max(0, quota - base.appels_du_mois()), quota


def niveau(restants: int, seuil: int) -> str:
    """'epuise' à zéro, 'bas' sous le seuil, 'ok' sinon."""
    return 'epuise' if restants <= 0 else 'bas' if restants <= seuil else 'ok'


def nombre(n: int) -> str:
    return f"{n:,}".replace(',', ' ')


# --- Widget ---------------------------------------------------------------------------------
class _QuotaCliquable(QLabel):
    """Logo + chiffres en texte riche ; un clic ouvre la fenêtre de la plateforme."""

    def __init__(self, ouvrir: Callable[[], None], parent=None):
        super().__init__(parent)
        self._ouvrir = ouvrir
        self.setTextFormat(Qt.RichText)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(StyleManager.QUOTA_BARRE_ETAT)

    def mousePressEvent(self, evenement):
        if evenement.button() == Qt.LeftButton:
            self._ouvrir()
        else:
            super().mousePressEvent(evenement)


def _html(logo: str, morceaux) -> str:
    """`<img>` du logo puis les chiffres, chacun dans sa couleur ; « · » entre eux."""
    chemin = logo_path(logo)
    image = f"<img src='{chemin}' style='vertical-align: middle'>&nbsp;" if chemin else ''
    gris = StyleManager.COULEURS_QUOTA['ok']
    chiffres = f"<span style='color:{gris}'> · </span>".join(
        f"<span style='color:{StyleManager.COULEURS_QUOTA[n]}'>{texte}</span>" for texte, n in morceaux)
    return image + chiffres


class BarreTacheEveryParts(QWidget):
    """« Envoi EveryParts 12 000 / 39 448 » et sa barre, visibles le temps de la tâche ;
    le détail (lot en cours, attente) dans l'infobulle ; un clic ouvre la fenêtre."""

    def __init__(self, ouvrir: Callable[[], None], parent=None, suivi=None):
        super().__init__(parent)
        from .everyparts_suivi import suivi as suivi_unique
        self._ouvrir = ouvrir
        self._suivi = suivi or suivi_unique()
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(4)
        self.texte = QLabel(self)
        self.texte.setStyleSheet(StyleManager.QUOTA_BARRE_ETAT)
        self.barre = QProgressBar(self)
        self.barre.setTextVisible(False)
        self.barre.setFixedSize(120, 8)
        self.barre.setStyleSheet(StyleManager.BARRE_PROGRESSION_DISCRETE)
        disposition.addWidget(self.texte)
        disposition.addWidget(self.barre)
        self.setCursor(Qt.PointingHandCursor)
        self._suivi.progression.connect(self._afficher)
        self._suivi.fin.connect(self._masquer)
        if self._suivi.en_cours:
            self._afficher(*self._suivi.dernier)
        else:
            self._masquer()

    def _afficher(self, valeur: int, maximum: int, detail: str):
        if not self._suivi.en_cours:
            return
        libelle = self._suivi.libelle()
        if maximum:
            self.barre.setRange(0, maximum)
            self.barre.setValue(min(valeur, maximum))
            self.texte.setText(f"{libelle} {nombre(valeur)} / {nombre(maximum)}")
        else:
            self.barre.setRange(0, 0)                # indéterminée (préparation)
            self.texte.setText(libelle)
        self.setToolTip(f"<b>{libelle}</b>"
                        + (f"<br>{detail}" if detail else '')
                        + "<br><i>Se poursuit fenêtre fermée. Clic : compatibilités EveryParts.</i>")
        self.setVisible(True)

    def _masquer(self):
        self.setVisible(False)

    def mousePressEvent(self, evenement):
        if evenement.button() == Qt.LeftButton:
            self._ouvrir()
        else:
            super().mousePressEvent(evenement)


class QuotasBarreEtat(QWidget):
    """Les deux quotas côte à côte ; `rafraichir()` relit les compteurs locaux."""

    def __init__(self, ouvrir_agora: Callable[[], None], ouvrir_everyparts: Callable[[], None],
                 parent=None, lire_agora=quotas_agora, lire_everyparts=quota_everyparts):
        super().__init__(parent)
        self._lire_agora, self._lire_everyparts = lire_agora, lire_everyparts
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(6)
        self.agora = _QuotaCliquable(ouvrir_agora, self)
        self.everyparts = _QuotaCliquable(ouvrir_everyparts, self)
        disposition.addWidget(self.agora)
        disposition.addWidget(self.everyparts)
        self.tache_everyparts = BarreTacheEveryParts(ouvrir_everyparts, self)
        disposition.addWidget(self.tache_everyparts)
        self.tache_everyparts._suivi.fin.connect(self.rafraichir)     # appels consommés
        self._minuteur = QTimer(self)
        self._minuteur.timeout.connect(self.rafraichir)
        self._minuteur.start(RAFRAICHIR_MS)
        self.rafraichir()

    def rafraichir(self):
        try:
            self._afficher_agora(self._lire_agora())
        except Exception as e:                       # base illisible : rien plutôt qu'un plantage
            app_logger.warning(f"[Quotas] Agora illisible : {e}")
            self.agora.setVisible(False)
        try:
            self._afficher_everyparts(self._lire_everyparts())
        except Exception as e:
            app_logger.warning(f"[Quotas] EveryParts illisible : {e}")
            self.everyparts.setVisible(False)

    def _afficher_agora(self, quotas: Optional[Dict[str, Quota]]):
        self.agora.setVisible(quotas is not None)
        if quotas is None:
            return
        from src.utils.agora.client import APPAREILS, INFO, LIBELLES
        ordre = (APPAREILS, INFO)
        self.agora.setText(_html('agora', [(str(quotas[s][0]), niveau(quotas[s][0], SEUIL_AGORA))
                                           for s in ordre]))
        lignes = ''.join(f"<br>{LIBELLES[s].capitalize()} : {quotas[s][0]}/{quotas[s][1]} "
                         f"{forme(quotas[s][0], 'restant')}" for s in ordre)
        self.agora.setToolTip(f"<b>Agora</b>, appels du jour{lignes}"
                              "<br><i>Remis à zéro à minuit UTC. Clic : importer depuis Agora.</i>")

    def _afficher_everyparts(self, quota: Optional[Quota]):
        self.everyparts.setVisible(quota is not None)
        if quota is None:
            return
        from src.utils.everyparts.envoi import RESERVE
        restants, total = quota
        self.everyparts.setText(_html('everyparts', [(nombre(restants), niveau(restants, RESERVE))]))
        self.everyparts.setToolTip(
            f"<b>EveryParts</b>, appels du mois<br>"
            f"{accorder(restants, 'appel restant', affiche=nombre(restants))} sur {nombre(total)}"
            f"<br><i>Clic : compatibilités EveryParts.</i>")
