"""
Indicateur « traitement en cours » d'une fenêtre qui attend le site (lecture, création
ou mise à jour d'une fiche PrestaShop, src/ui/prestashop_envoi.py) : sans lui, la
fenêtre reste figée et l'on croit qu'il ne se passe rien.

Pendant le traitement :
- le bouton d'action garde sa couleur, affiche une roue qui tourne et dit ce qui se fait
  (« Création… ») ; il ne répond plus aux clics ;
- une barre animée fine apparaît sous le pied de la fenêtre ;
- le curseur de la fenêtre passe en « occupé » (les autres fenêtres restent normales) ;
- le message d'état compte les secondes (« Création de la fiche… 4 s »).

`arreter()` rend le bouton (icône, texte, style) tel qu'il était ; l'appelant écrit
ensuite le résultat (texte du bouton, message d'état).
"""
from typing import Optional

from PyQt5.QtCore import QObject, Qt, QTimer
from PyQt5.QtWidgets import QLabel, QProgressBar, QPushButton, QWidget
import qtawesome as qta

from .style_manager import StyleManager


class IndicateurTraitement(QObject):
    def __init__(self, fenetre: QWidget, bouton: QPushButton, etat: QLabel, barre: QProgressBar,
                 style_en_cours: str = StyleManager.PRIMARY_ACTION_BUTTON_EN_COURS):
        """`style_en_cours` : le bouton garde sa couleur pendant le traitement (vert, ou
        rouge pour une écriture en production)."""
        super().__init__(fenetre)
        self.fenetre, self.bouton, self.etat, self.barre = fenetre, bouton, etat, barre
        self.style_en_cours = style_en_cours
        barre.setRange(0, 0)                 # indéterminée : le site ne dit pas où il en est
        barre.setTextVisible(False)
        barre.setFixedHeight(4)
        barre.setStyleSheet(StyleManager.BARRE_PROGRESSION_DISCRETE)
        barre.setVisible(False)
        self._minuteur = QTimer(self)
        self._minuteur.setInterval(1000)
        self._minuteur.timeout.connect(self._tic)
        # Roue tournée à la main (qta.Spin garde son minuteur après le changement d'icône)
        self._rotation = QTimer(self)
        self._rotation.setInterval(80)
        self._rotation.timeout.connect(self._tourner)
        self._angle = 0
        self._message = ''
        self._secondes = 0
        self._avant: Optional[tuple] = None   # (icône, texte, style) du bouton à rendre

    @property
    def actif(self) -> bool:
        return self._avant is not None

    def demarrer(self, texte_bouton: str, message: str) -> None:
        if self._avant is None:
            self._avant = (self.bouton.icon(), self.bouton.text(), self.bouton.styleSheet())
        self._angle = 0
        self._tourner()
        self._rotation.start()
        self.bouton.setText(f" {texte_bouton}")
        self.bouton.setStyleSheet(self.style_en_cours)
        self.bouton.setEnabled(False)
        self.barre.setVisible(True)
        self.fenetre.setCursor(Qt.BusyCursor)
        self._message, self._secondes = message, 0
        self.etat.setText(message)
        self._minuteur.start()

    def _tourner(self):
        self.bouton.setIcon(qta.icon('fa5s.circle-notch', color='white', color_disabled='white',
                                     rotated=self._angle))
        self._angle = (self._angle + 30) % 360

    def _tic(self):
        self._secondes += 1
        self.etat.setText(f"{self._message} {self._secondes} s")

    def arreter(self) -> None:
        self._minuteur.stop()
        self._rotation.stop()
        if self._avant is None:
            return
        icone, texte, style = self._avant
        self._avant = None
        self.bouton.setIcon(icone)
        self.bouton.setText(texte)
        self.bouton.setStyleSheet(style)
        self.barre.setVisible(False)
        self.fenetre.unsetCursor()
