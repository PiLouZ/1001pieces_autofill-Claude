"""
Apparence claire de l'application sous macOS, quel que soit le réglage du Mac.

L'application n'a pas de thème sombre : ses feuilles de style fixent des fonds
clairs et laissent au système les couleurs qu'elles ne citent pas. Quand macOS
passe en sombre (réglage « Auto », le soir), Qt reprend du texte blanc et des
fonds noirs : libellés invisibles, une ligne du tableau sur deux blanc sur blanc.

L'apparence est demandée à macOS (NSAppearance) plutôt que fixée par une palette
Qt : la barre de titre et les fenêtres natives suivent, et le passage du Mac en
sombre pendant l'utilisation reste sans effet.
"""

import ctypes
import ctypes.util
import sys

from src.core.logger import app_logger


def imposer_apparence_claire() -> bool:
    """Affiche cette seule application en clair. À appeler juste après la
    création de la QApplication, avant toute fenêtre.

    Sans effet hors macOS ou hors affichage natif (tests « offscreen »).
    Un échec n'empêche jamais le démarrage. Renvoie True si l'apparence est posée."""
    from PyQt5.QtGui import QGuiApplication

    if sys.platform != 'darwin' or QGuiApplication.platformName() != 'cocoa':
        return False
    try:
        return _poser_apparence_aqua()
    except (OSError, AttributeError, ValueError, ctypes.ArgumentError) as e:
        app_logger.warning(f"Apparence claire non appliquée : {e}")
        return False


def _poser_apparence_aqua() -> bool:
    """[NSApp setAppearance:[NSAppearance appearanceNamed:NSAppearanceNameAqua]]

    Par ctypes, pour ne pas ajouter PyObjC aux dépendances."""
    objc = ctypes.CDLL(ctypes.util.find_library('objc'))
    pointeur = ctypes.c_void_p
    objc.objc_getClass.restype = pointeur
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = pointeur
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    adresse = ctypes.cast(objc.objc_msgSend, pointeur).value

    def envoyer(cible, message, *args, types=(), retour=pointeur):
        # objc_msgSend doit être appelé avec la signature exacte du message
        # (convention d'appel des Mac Apple Silicon).
        fonction = ctypes.CFUNCTYPE(retour, pointeur, pointeur, *types)(adresse)
        return fonction(cible, objc.sel_registerName(message), *args)

    application = envoyer(objc.objc_getClass(b'NSApplication'), b'sharedApplication')
    # setAppearance: date de macOS 10.14, comme le mode sombre : rien à faire avant.
    if not envoyer(application, b'respondsToSelector:',
                   objc.sel_registerName(b'setAppearance:'),
                   types=(pointeur,), retour=ctypes.c_bool):
        return False
    nom = envoyer(objc.objc_getClass(b'NSString'), b'stringWithUTF8String:',
                  b'NSAppearanceNameAqua', types=(ctypes.c_char_p,))
    apparence = envoyer(objc.objc_getClass(b'NSAppearance'), b'appearanceNamed:',
                        nom, types=(pointeur,))
    if not apparence:
        return False
    envoyer(application, b'setAppearance:', apparence, types=(pointeur,), retour=None)
    return True
