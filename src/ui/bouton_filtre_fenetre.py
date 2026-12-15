"""Bouton accolé « filtre | fenêtre » de la barre d'état.

Sur le modèle des boutons Titre et Fiche (action principale + petite zone à
droite) :
- moitié gauche, à cocher : filtre le tableau sur ces appareils (un seul
  filtre de la barre d'état actif à la fois, cf. SortingFilteringService) ;
- case d'icône accolée : ouvre la fenêtre de validation (une seule fois,
  cf. fenetre_unique).

Deux QPushButton aux coins arrondis d'un seul côté plutôt qu'un QToolButton
à menu : sur macOS, le clic sur la flèche d'un MenuButtonPopup est consommé
par la fermeture du menu (cf. FlecheGabarits).

`suite` : widget accolé après la case (« Tout valider » des auto-complétés),
qui prend alors le côté droit.
"""

import qtawesome as qta

from ..utils.qt_imports import QHBoxLayout, QPushButton, QWidget
from .style_manager import StyleManager


class BoutonFiltreFenetre(QWidget):

    def __init__(self, couleurs, infobulle_filtre: str, infobulle_fenetre: str,
                 sur_filtre, sur_fenetre, suite: QWidget = None, parent=None):
        super().__init__(parent)
        fond, survol, enfonce, texte, trait = couleurs
        cadre = QHBoxLayout(self)
        cadre.setContentsMargins(0, 0, 0, 0)
        cadre.setSpacing(0)

        self.filtre = QPushButton()
        self.filtre.setCheckable(True)
        self.filtre.setIcon(qta.icon('fa5s.filter', color=texte))
        self.filtre.setStyleSheet(StyleManager.bouton_barre_etat_moitie(
            fond, survol, enfonce, texte, trait, 'gauche'))
        self.filtre.setToolTip(infobulle_filtre)
        # Clic : la bascule est décidée par le service, qui resynchronise les cases
        self.filtre.clicked.connect(lambda *_: sur_filtre())
        cadre.addWidget(self.filtre)

        self.fenetre = QPushButton()
        self.fenetre.setIcon(qta.icon('fa5s.window-restore', color=texte))
        self.fenetre.setStyleSheet(StyleManager.bouton_barre_etat_moitie(
            fond, survol, enfonce, texte, trait,
            'milieu' if suite is not None else 'droite', icone_seule=True))
        self.fenetre.setToolTip(infobulle_fenetre)
        self.fenetre.clicked.connect(lambda *_: sur_fenetre())
        cadre.addWidget(self.fenetre)

        if suite is not None:
            cadre.addWidget(suite)

    def setText(self, texte: str) -> None:
        """Libellé du filtre (« Suggestions à valider (N) »)."""
        self.filtre.setText(texte)

    def text(self) -> str:
        return self.filtre.text()

    def set_actif(self, actif: bool) -> None:
        """Filtre affiché enfoncé (actif) ou relâché, sans émettre de clic."""
        self.filtre.setChecked(bool(actif))

    def est_actif(self) -> bool:
        return self.filtre.isChecked()
