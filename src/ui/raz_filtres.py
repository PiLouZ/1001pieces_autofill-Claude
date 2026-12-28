"""Remise à zéro des filtres du tableau des appareils, rendue visible.

Trois chemins vident les filtres :
- le bouton ✕ de la rangée des filtres et Échap (filtres de colonne seuls) ;
- la loupe d'une pièce du panneau (« appareils compatibles ») : filtres de
  colonne ET filtre de la barre d'état, pour montrer TOUS les appareils
  compatibles avec la pièce.

Dans tous les cas, ce qui vient d'être vidé clignote brièvement (voile coloré
qui s'estompe) et la barre d'état dit quels filtres ont été retirés.
"""

from typing import List, Tuple

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PyQt5.QtWidgets import QComboBox, QGraphicsOpacityEffect, QWidget

from ..core.config import Config
from ..data.filtre_traitement import INCOMPLETES, LIBELLES
from ..utils.pluriel import accorder
from .style_manager import StyleManager

# Durée du fondu du voile (ms)
DUREE_CLIGNOTEMENT = 1500


class VoileRaz(QWidget):
    """Voile coloré posé SUR un widget, qui s'estompe puis disparaît.

    Un voile enfant plutôt qu'un changement de feuille de style : les champs de
    filtre et les boutons ont chacun la leur, qu'on écraserait. Le voile laisse
    passer les clics (WA_TransparentForMouseEvents) et se détruit à la fin du
    fondu, ou avec son parent s'il est détruit avant.
    """

    def __init__(self, cible: QWidget):
        super().__init__(cible)
        self.setObjectName("voileRaz")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setStyleSheet(StyleManager.VOILE_RAZ_FILTRE)
        self.setGeometry(cible.rect())
        effet = QGraphicsOpacityEffect(self)
        effet.setOpacity(1.0)
        self.setGraphicsEffect(effet)
        self._animation = QPropertyAnimation(effet, b"opacity", self)
        self._animation.setDuration(DUREE_CLIGNOTEMENT)
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.setEasingCurve(QEasingCurve.InQuad)
        self._animation.finished.connect(self.close)
        self.raise_()
        self.show()
        self._animation.start()


def faire_clignoter(widgets) -> List[VoileRaz]:
    """Poser un voile qui s'estompe sur chaque widget (doublons ignorés)."""
    voiles, vus = [], set()
    for widget in widgets:
        if not isinstance(widget, QWidget) or id(widget) in vus:
            continue
        vus.add(id(widget))
        try:
            voiles.append(VoileRaz(widget))
        except RuntimeError:
            pass  # widget détruit entre-temps
    return voiles


def texte_filtre(widget) -> str:
    """Texte saisi dans un champ de filtre (liste Type / Marque ou champ texte)."""
    if isinstance(widget, QComboBox):
        return widget.currentText().strip()
    return widget.text().strip()


def vider_filtres_colonne(controleur) -> Tuple[List[str], List[QWidget]]:
    """Vider les filtres de colonne SANS recharger le tableau.

    Retourne (libellés des filtres retirés, widgets à faire clignoter). Un champ
    masqué (filtres repliés) est signalé par le bouton entonnoir qui les déplie.
    """
    from .combo_recherche import ComboFiltreColonne
    libelles, widgets = [], []
    for col, widget in sorted(getattr(controleur, 'filter_widgets', {}).items()):
        if widget is None:
            continue
        try:
            texte = texte_filtre(widget)
            if texte:
                entete = (Config.UI_HEADERS[col] if col < len(Config.UI_HEADERS)
                          else f"Colonne {col + 1}")
                libelles.append(f"{entete} « {texte} »")
                widgets.append(widget if widget.isVisible()
                               else getattr(controleur, 'filters_toggle_btn', None))
            # Signaux bloqués : un seul rechargement, fait par l'appelant
            widget.blockSignals(True)
            try:
                if isinstance(widget, ComboFiltreColonne):
                    widget.vider_saisie()
                elif isinstance(widget, QComboBox):
                    widget.setCurrentText("")
                else:
                    widget.clear()
            finally:
                widget.blockSignals(False)
        except RuntimeError:
            continue  # widget détruit
    # Un filtre tapé juste avant (délai de 400 ms) ne doit pas revenir
    minuterie = getattr(controleur, 'column_filter_timer', None)
    if minuterie is not None:
        minuterie.stop()
    controleur.pending_column_filter = None
    if libelles:
        widgets.append(getattr(controleur, 'raz_btn', None))
    return libelles, [w for w in widgets if w is not None]


def retirer_filtre_barre_etat(main_window) -> Tuple[List[str], List[QWidget]]:
    """Désactiver le filtre de la barre d'état (« Lignes à traiter »,
    suggestions…) SANS recharger, et resynchroniser ses boutons."""
    service = getattr(main_window, 'sorting_filtering_service', None)
    genre = getattr(service, 'filtre_actif', None) if service else None
    if not isinstance(genre, str):
        return [], []
    # Bouton enfoncé AVANT la resynchronisation (c'est lui qu'on fait clignoter)
    if genre == INCOMPLETES:
        bouton = getattr(main_window, 'incomplete_filter_btn', None)
    else:
        boutons = (main_window._boutons_filtre_traitement()
                   if hasattr(main_window, '_boutons_filtre_traitement') else {})
        bouton = getattr(boutons.get(genre), 'filtre', None)
    service.filtre_actif = None
    if hasattr(main_window, '_synchroniser_boutons_filtre'):
        main_window._synchroniser_boutons_filtre()
    libelle = LIBELLES.get(genre, genre)
    return [libelle[:1].upper() + libelle[1:]], [bouton] if bouton is not None else []


def _nombre(total: int, libelle: str) -> str:
    """« 1 234 appareils affichés » (espace fine des milliers, comme le compteur)."""
    return accorder(total, libelle, affiche=f"{total:,}".replace(",", "\u202f"))


def message_filtres_retires(libelles: List[str], total: int) -> str:
    """Après le bouton ✕ ou Échap :
    « Filtres retirés (Type « Four », Fabricant « Bosch ») : 1 234 appareils affichés »."""
    return f"{_titre_retires(libelles)} : {_nombre(total, 'appareil affiché')}"


def message_compatibles(ref: str, total: int, libelles: List[str]) -> str:
    """Après la loupe d'une pièce :
    « Filtres retirés (Lignes à traiter) : 42 appareils compatibles avec 123 »."""
    base = f"{_nombre(total, 'appareil compatible')} avec {ref}"
    return f"{_titre_retires(libelles)} : {base}" if libelles else base


def _titre_retires(libelles: List[str]) -> str:
    titre = 'Filtre retiré' if len(libelles) == 1 else 'Filtres retirés'
    return f"{titre} ({', '.join(libelles)})"


def rechercher_appareils_compatibles(main_window, ref: str):
    """Loupe d'une pièce : tout réafficher (filtres de colonne et filtre de la
    barre d'état retirés) puis chercher la pièce, même si elle est déjà dans
    le champ de recherche."""
    controleur = getattr(main_window, 'table_controller', None)
    champ = getattr(main_window, 'search_input', None)
    recherche = getattr(main_window, 'advanced_search_service', None)
    if champ is None:
        return
    libelles, widgets = ([], []) if controleur is None else vider_filtres_colonne(controleur)
    lib_barre, wid_barre = retirer_filtre_barre_etat(main_window)
    libelles += lib_barre
    widgets += wid_barre

    # setText laissé émettre (aperçu d'export abonné) ; la recherche différée
    # qu'il lance est remplacée par une recherche immédiate et forcée
    champ.setText(ref)
    if recherche is not None and hasattr(recherche, 'rechercher_maintenant'):
        recherche.rechercher_maintenant(ref)
    elif controleur is not None:
        controleur.load_data(ref, is_search=True)
    champ.setFocus()

    faire_clignoter(widgets)
    barre = getattr(main_window, 'statusbar', None)
    if barre is not None:
        total = getattr(controleur, 'total_rows', 0) or 0
        barre.showMessage(message_compatibles(ref, total, libelles),
                          Config.SEARCH_STATUS_MESSAGE_TIMEOUT)
