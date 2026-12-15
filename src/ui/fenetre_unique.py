"""Fenêtres secondaires ouvertes une seule fois.

Un deuxième clic sur le bouton ou l'entrée de menu d'une fenêtre déjà ouverte
la remet au premier plan (et la rouvre si elle était réduite dans le Dock) au
lieu d'en ouvrir une deuxième.

Le registre est porté par le « propriétaire » (en général la fenêtre
principale), sous l'attribut `_fenetres_uniques` : {clé: fenêtre}. Une fenêtre
fermée (masquée ou détruite) n'y compte plus : le clic suivant en recrée une,
comme avant.
"""

from functools import partial
from typing import Callable, Optional

from PyQt5 import sip
from PyQt5.QtCore import Qt

ATTRIBUT_REGISTRE = '_fenetres_uniques'


def _registre(proprietaire) -> dict:
    registre = getattr(proprietaire, ATTRIBUT_REGISTRE, None)
    if registre is None:
        registre = {}
        setattr(proprietaire, ATTRIBUT_REGISTRE, registre)
    return registre


def fenetre_ouverte(proprietaire, cle: str):
    """La fenêtre `cle` si elle est ouverte (visible, non détruite), sinon None."""
    fenetre = _registre(proprietaire).get(cle)
    if fenetre is None:
        return None
    try:
        if sip.isdeleted(fenetre) or not fenetre.isVisible():
            return None
    except RuntimeError:            # objet C++ détruit
        return None
    return fenetre


def _oublier(registre: dict, cle: str, ident: int, *_):
    """Fenêtre détruite : retirée du registre si c'est encore elle qui y figure."""
    if id(registre.get(cle)) == ident:
        registre.pop(cle, None)


def mettre_au_premier_plan(fenetre) -> None:
    """Rouvrir une fenêtre réduite, puis la passer devant et lui donner le focus."""
    if fenetre.isMinimized():
        fenetre.setWindowState(fenetre.windowState() & ~Qt.WindowMinimized)
        fenetre.showNormal()
    fenetre.raise_()
    fenetre.activateWindow()


def ouvrir_unique(proprietaire, cle: str, fabrique: Callable[[], Optional[object]],
                  ramener: Optional[Callable[[object], None]] = None):
    """Ouvre la fenêtre `cle`, ou ramène celle qui l'est déjà.

    fabrique : crée ET affiche la fenêtre (show() + callbacks, jamais exec_) et
        la retourne ; None si elle n'a pas pu s'ouvrir (refus signalé ailleurs).
    ramener : appelé sur la fenêtre déjà ouverte avant de la passer devant
        (ex. sélectionner un onglet demandé) ; jamais sur une fenêtre neuve.

    Retourne la fenêtre (existante ou nouvelle), ou None.
    """
    existante = fenetre_ouverte(proprietaire, cle)
    if existante is not None:
        if ramener is not None:
            ramener(existante)
        mettre_au_premier_plan(existante)
        return existante

    fenetre = fabrique()
    if fenetre is None:
        return None
    registre = _registre(proprietaire)
    registre[cle] = fenetre
    # partial plutôt qu'une fermeture : `destroyed` peut partir pendant le
    # ramasse-miettes, quand les variables d'une fermeture sont déjà effacées
    fenetre.destroyed.connect(partial(_oublier, registre, cle, id(fenetre)))
    mettre_au_premier_plan(fenetre)
    return fenetre
