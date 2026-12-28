"""
Réglages de l'application mémorisés par poste (taille des fenêtres, colonnes,
dossiers, gabarits récents…) : seul accès à QSettings dans le code.

Toutes les clés vivent dans « 1001pieces / autofill ». Ne pas ouvrir un autre
magasin : ce qui est écrit dans l'un n'est jamais relu dans l'autre.
"""

import os

from PyQt5.QtCore import QSettings

# Fichier .ini à utiliser à la place des vrais réglages (posé par tests/conftest.py)
VARIABLE_FICHIER = 'AUTOFILL_REGLAGES_INI'


def reglages_application() -> QSettings:
    """Les réglages de l'application (fichier à part pendant les tests).

    Relu à chaque appel : la variable peut changer d'un test à l'autre. Jamais
    `QSettings()` sans nom, partagé avec tout programme lancé par le même Python.
    """
    fichier = os.environ.get(VARIABLE_FICHIER)
    if fichier:
        return QSettings(fichier, QSettings.IniFormat)
    return QSettings("1001pieces", "autofill")
