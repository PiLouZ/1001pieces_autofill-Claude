"""Tâche EveryParts en cours (envoi de la file, mise à jour du référentiel, export SQL),
suivie hors de la fenêtre EveryParts.

La tâche n'appartient pas à la fenêtre : la fermer ne l'arrête pas. Ce suivi unique
garde son avancement pour :
- la fenêtre rouverte, qui reprend la barre et le texte, et reçoit la fin de la tâche
  (historique, CSV des refusés) : une seule fois, par la dernière fenêtre rattachée ;
- la barre d'état de la fenêtre principale (`BarreEnvoiEveryParts`) ;
- la fermeture de l'application, qui prévient tant qu'une tâche tourne.

Une seule tâche à la fois : tant qu'elle tourne, la fenêtre (même rouverte) grise
« Envoyer » et les autres boutons qui écrivent, ce qui évite deux envois de la même file.

Pendant l'envoi d'un lot, EveryParts ne répond qu'à la fin (jusqu'à 2 minutes) : la
barre avance d'après la durée prévue (`attente_estimee`), sans dépasser 95 % du lot.
"""

import time
from typing import Callable, Optional, Tuple

from src.utils.everyparts.envoi import attente_estimee
from src.utils.pluriel import accorder

from ..utils.qt_imports import QObject, QTimer, pyqtSignal

ENVOI, REFERENTIEL, EXPORT, VERIFICATION = 'envoi', 'referentiel', 'export', 'verification'
LIBELLES = {ENVOI: "Envoi EveryParts", REFERENTIEL: "Référentiel EveryParts",
            EXPORT: "Export EveryParts", VERIFICATION: "Vérification EveryParts"}
TIC_MS = 500


def duree(secondes: float) -> str:
    s = int(secondes)
    if s >= 3600:
        return f"{s // 3600} h {(s % 3600) // 60:02d}"
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


class SuiviTache(QObject):
    """La tâche qui occupe la fenêtre EveryParts, et son avancement."""
    progression = pyqtSignal(int, int, str)      # valeur, maximum (0 : indéterminé), texte
    debut = pyqtSignal()
    fin = pyqtSignal()                           # émis après la suite de la tâche

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tache = None
        self.nature = ''
        self.dernier: Tuple[int, int, str] = (0, 0, '')
        self._fait = 0                           # compatibilités déjà envoyées (départ du lot)
        self._lot = None                         # (départ, taille, début, texte)
        self._suite: Optional[Callable] = None
        self.minuterie = QTimer(self)
        self.minuterie.setInterval(TIC_MS)
        self.minuterie.timeout.connect(self._tic_lot)

    @property
    def en_cours(self) -> bool:
        return self.tache is not None

    @property
    def lot_en_cours(self) -> bool:
        return self._lot is not None

    def libelle(self) -> str:
        return LIBELLES.get(self.nature, "EveryParts")

    def demarrer(self, tache, nature: str, texte: str, suite: Optional[Callable]):
        """`tache` : un `_Tache` pas encore démarré ; `suite(resultat, erreur)` à la fin."""
        self.tache, self.nature, self._suite = tache, nature, suite
        self._fait, self._lot = 0, None
        tache.progression.connect(self._progresser)
        tache.lot.connect(self._debut_lot)
        tache.termine.connect(self._termine)
        self.debut.emit()
        self._publier(0, 0, texte)

    def rattacher(self, suite: Optional[Callable]):
        """Fenêtre rouverte : c'est elle qui reçoit la fin (l'ancienne, masquée, plus rien)."""
        self._suite = suite

    # --- Avancement -------------------------------------------------------------------
    def _publier(self, valeur: int, maximum: int, texte: str):
        self.dernier = (valeur, maximum, texte)
        self.progression.emit(valeur, maximum, texte)

    def _progresser(self, i: int, n: int, texte: str):
        self._arreter_lot()
        self._fait = min(i, n) if n else 0
        self._publier(self._fait, n, texte)

    def _debut_lot(self, taille: int):
        if taille <= 0:
            return
        self._lot = (self._fait, taille, time.monotonic(), f"Envoi de {accorder(taille, 'compatibilité')}")
        self._tic_lot()
        self.minuterie.start()

    def _tic_lot(self):
        if self._lot is None:
            self.minuterie.stop()
            return
        depart, taille, debut, texte = self._lot
        ecoule = time.monotonic() - debut
        prevu = attente_estimee(taille)
        maximum = self.dernier[1]
        valeur = self.dernier[0]
        if maximum > 0:
            part = min(0.95, ecoule / prevu) if prevu else 0.95
            valeur = min(maximum, depart + int(taille * part))
        self._publier(valeur, maximum, f"{texte} : {duree(ecoule)} sur environ {duree(prevu)}. "
                                       "EveryParts les enregistre une à une pendant l'appel, patience…")

    def _arreter_lot(self):
        self._lot = None
        self.minuterie.stop()

    def _termine(self, resultat, erreur: str):
        self._arreter_lot()
        suite = self._suite
        self.tache, self.nature, self._suite = None, '', None
        self.dernier = (0, 0, '')
        try:
            if suite is not None:
                suite(resultat, erreur)
        finally:
            self.fin.emit()


_SUIVI: Optional[SuiviTache] = None


def suivi() -> SuiviTache:
    """Le suivi unique (créé au premier appel, QApplication déjà là)."""
    global _SUIVI
    if _SUIVI is None:
        _SUIVI = SuiviTache()
    return _SUIVI


def tache_en_cours() -> bool:
    return _SUIVI is not None and _SUIVI.en_cours


# --- Fermeture de l'application pendant une tâche ------------------------------------------
QUITTER_A_LA_FIN = "Quitter à la fin"
QUITTER_MAINTENANT = "Quitter maintenant"
CONTINUER = "Ne pas quitter"


def retenir_fermeture(parent, quitter: Callable[[], None]) -> bool:
    """Une tâche tourne : demande (sans bloquer) quoi faire et renvoie True, la fermeture
    est alors à annuler ; `quitter()` relance la fermeture quand c'est voulu. Sinon False.

    Quitter pendant un lot coupe la tâche : EveryParts finit d'enregistrer le lot, mais la
    file locale ne le sait pas et le renverra au prochain envoi."""
    if not tache_en_cours():
        return False
    from ..utils.qt_imports import QMessageBox, Qt
    s = suivi()
    boite = getattr(parent, '_boite_tache_everyparts', None)
    if boite is not None:
        try:
            boite.raise_()
            boite.activateWindow()
            return True
        except RuntimeError:                     # boîte détruite
            pass
    envoi = s.nature == ENVOI
    boite = QMessageBox(QMessageBox.Warning, f"{s.libelle()} en cours",
                        f"{s.libelle()} en cours : {s.dernier[2] or 'préparation'}", QMessageBox.NoButton, parent)
    boite.setInformativeText(
        "Quitter maintenant coupe la tâche. EveryParts finit d'enregistrer le lot en cours, mais "
        "la file ne le saura pas et le renverra au prochain envoi." if envoi else
        "Quitter maintenant coupe la mise à jour du référentiel : elle sera à relancer.")
    a_la_fin = boite.addButton(QUITTER_A_LA_FIN, QMessageBox.AcceptRole)
    maintenant = boite.addButton(QUITTER_MAINTENANT, QMessageBox.DestructiveRole)
    continuer = boite.addButton(CONTINUER, QMessageBox.RejectRole)
    boite.setDefaultButton(a_la_fin)
    boite.setEscapeButton(continuer)

    def _choix(bouton):
        parent._boite_tache_everyparts = None
        if bouton is maintenant:
            quitter()
        elif bouton is a_la_fin:
            if tache_en_cours():
                s.fin.connect(_a_la_fin)
            else:
                quitter()

    def _a_la_fin():
        try:
            s.fin.disconnect(_a_la_fin)
        except TypeError:
            pass
        QTimer.singleShot(0, quitter)            # après la suite (historique, CSV)

    boite.buttonClicked.connect(_choix)
    boite.setAttribute(Qt.WA_DeleteOnClose, True)
    parent._boite_tache_everyparts = boite
    boite.show()
    return True
