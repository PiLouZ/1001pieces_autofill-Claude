"""
Tâches de fond des fenêtres : une fonction exécutée hors du fil principal.

- `lancer(tache)` démarre n'importe quel QThread et le garde en vie jusqu'à sa fin,
  dans un registre unique. Une tâche n'a jamais de fenêtre pour parent : fermer la
  fenêtre ne la détruit pas (« QThread: Destroyed while thread is still running »
  arrête l'application). La fenêtre qui se ferme décide seule du reste : demander
  l'arrêt, ne plus écouter la fin.
- `TacheFond` : le cas simple, `termine(résultat, erreur)` émis une seule fois,
  quoi qu'il arrive (erreur vide : succès).
- `TacheAnnulable` : `fonction(progression, annule)`, avec avancement et arrêt demandé.

Une fenêtre qui a ses propres signaux ou textes d'erreur dérive de `TacheFond`
(`executer`, `texte_erreur`) ou garde son QThread à elle, lancé par `lancer`.
"""

import threading
from typing import Callable

from ..core.logger import app_logger
from ..utils.qt_imports import QThread, pyqtSignal

_VIVANTES = set()


def lancer(tache: QThread) -> QThread:
    """Démarre la tâche ; elle reste en vie jusqu'à `finished`, fenêtre fermée ou non."""
    tache.finished.connect(lambda: _VIVANTES.discard(tache))
    _VIVANTES.add(tache)
    tache.start()
    return tache


class TacheFond(QThread):
    """Exécute `fonction()` hors du fil principal."""
    termine = pyqtSignal(object, str)          # résultat, erreur

    def __init__(self, fonction: Callable):
        super().__init__()
        self.fonction = fonction

    def executer(self):
        return self.fonction()

    def texte_erreur(self, e: Exception) -> str:
        """Journalise l'erreur et rend le texte transmis à la fenêtre (jamais vide)."""
        raise NotImplementedError

    def run(self):
        try:
            resultat, erreur = self.executer(), ''
        except Exception as e:                 # jamais d'exception hors du fil (arrêt de l'appli)
            resultat, erreur = None, self.texte_erreur(e)
        self.termine.emit(resultat, erreur)


class TacheAnnulable(TacheFond):
    """Exécute `fonction(progression, annule)` ; `arret.set()` demande l'arrêt.
    Erreur transmise : « Type : message » (`journal` : préfixe dans le journal)."""
    progression = pyqtSignal(int, int, str)

    def __init__(self, fonction: Callable, journal: str):
        super().__init__(fonction)
        self.journal = journal
        self.arret = threading.Event()

    def executer(self):
        return self.fonction(lambda i, n, t: self.progression.emit(i, n, t), self.arret.is_set)

    def texte_erreur(self, e: Exception) -> str:
        texte = f"{type(e).__name__} : {e}"
        app_logger.error(f"{self.journal} {texte}")
        return texte
