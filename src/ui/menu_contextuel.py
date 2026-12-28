"""Menus du clic droit : construction, position et règles communes à toutes les fenêtres.

Un menu se décrit par ses groupes d'entrées, séparés par un trait, toujours dans cet ordre :
copier, chercher ou filtrer, modifier, supprimer. Libellés : la valeur ou le nombre concerné,
et « … » quand une fenêtre s'ouvre. Sans icône, style global (StyleManager), jamais exec_()
(gel macOS).

    ouvrir_menu(self, [
        [entree_copier(ref)],
        [Entree("Modifier la pièce…", lambda: self.modifier(ref))],
    ], position_globale(vue, position))
"""

from typing import Callable, Iterable, List, NamedTuple, Optional

from ..utils.qt_imports import QApplication, QKeySequence, QMenu, QPoint, Qt


class Entree(NamedTuple):
    texte: str
    action: Callable[[], object]
    actif: bool = True
    raccourci: Optional[object] = None      # rappel affiché ; la touche reste gérée par la fenêtre


def abreger(valeur: str, longueur: int = 28) -> str:
    """Valeur sur une ligne, coupée si elle élargirait trop le menu."""
    valeur = ' '.join(str(valeur).split())
    return valeur if len(valeur) <= longueur else valeur[:longueur - 1].rstrip() + "…"


def entree_copier(valeur: str, raccourci=None) -> Entree:
    """« Copier « valeur » » : la valeur entière est copiée, même abrégée à l'écran."""
    return Entree(f"Copier « {abreger(valeur)} »",
                  lambda: QApplication.clipboard().setText(valeur), raccourci=raccourci)


def position_globale(vue, position: QPoint) -> QPoint:
    """Point d'écran d'un customContextMenuRequested. Pour un tableau ou une liste, la position
    est donnée dans la zone des cellules (viewport), pas dans le widget : passer par le widget
    décale le menu de la hauteur de l'en-tête et de la largeur des numéros de ligne."""
    return (vue.viewport() if hasattr(vue, 'viewport') else vue).mapToGlobal(position)


def remplir_menu(menu: QMenu, groupes: Iterable[Iterable[Entree]]) -> QMenu:
    """Ajoute les groupes au menu ; un groupe vide ne laisse pas de trait."""
    for groupe in groupes:
        entrees = list(groupe)
        if not entrees:
            continue
        if menu.actions():
            menu.addSeparator()
        for entree in entrees:
            # « & » doublé : Qt en ferait un raccourci clavier et ne l'afficherait pas
            action = menu.addAction(entree.texte.replace('&', '&&'))
            action.setEnabled(entree.actif)
            if entree.raccourci is not None:
                action.setShortcut(QKeySequence(entree.raccourci))
                action.setShortcutVisibleInContextMenu(True)    # masqué par défaut sur macOS
            action.triggered.connect(lambda _=False, a=entree.action: a())
    return menu


def ouvrir_menu(parent, groupes: List[Iterable[Entree]], point: QPoint) -> Optional[QMenu]:
    """Ouvre le menu à ce point de l'écran. Sans aucune entrée, rien ne s'ouvre (None)."""
    menu = QMenu(parent)
    remplir_menu(menu, groupes)
    if menu.isEmpty():
        menu.deleteLater()
        return None
    menu.setAttribute(Qt.WA_DeleteOnClose)
    menu.popup(point)
    return menu
