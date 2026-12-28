"""Textes intégrés à Qt en français : menu du clic droit des champs de saisie
(« Undo », « Cut », « Paste »…), boutons standards des boîtes de dialogue.

Qt ne charge jamais ses traductions tout seul, même sur un système en français.

Sur macOS, Qt s'en sert aussi pour reconnaître les entrées de la barre de menus
à déplacer dans le menu de l'application (« Configuration… ») : les entrées de
ToolbarService sont en QAction.NoRole, donc jamais déplacées.
"""

from PyQt5.QtCore import QLibraryInfo, QTranslator

from src.core.logger import app_logger


def installer_traduction_francaise(app) -> bool:
    """À appeler juste après la création de la QApplication, avant toute fenêtre.

    Un fichier absent n'empêche jamais le démarrage : les textes restent en anglais.
    Renvoie True si la traduction est installée."""
    traducteur = QTranslator(app)          # parent : Qt ne le garde pas en vie
    dossier = QLibraryInfo.location(QLibraryInfo.TranslationsPath)
    if not traducteur.load('qtbase_fr', dossier):
        app_logger.warning(f"Traduction française de Qt introuvable dans {dossier}")
        return False
    return app.installTranslator(traducteur)
