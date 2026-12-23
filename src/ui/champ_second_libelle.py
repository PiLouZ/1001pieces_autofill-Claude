"""
2ᵉ libellé d'une pièce dans la fenêtre d'import : un bouton « + 2ᵉ libellé » à droite
du libellé, et sa zone de saisie, repliée au départ.

La réponse est facultative (`valeur` : None = rien à écrire). Si la pièce en a déjà un en
base, le bouton le montre et le champ le reprend : le vider l'efface, ne pas y toucher
le garde.
"""

from typing import Callable, Optional

import qtawesome as qta
from PyQt5.QtCore import QSize, Qt, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from .ligne_proposition import TOOLTIP_SECOND_LIBELLE
from .style_manager import StyleManager


class ChampSecondLibelle(QWidget):
    """`bouton` se pose sur la ligne du libellé, le widget lui-même dessous."""
    ouverture_changee = pyqtSignal()

    def __init__(self, lire: Optional[Callable[[str], str]] = None, petit: bool = False,
                 parent=None):
        """lire(référence) : 2ᵉ libellé déjà en base ('' sinon). petit : dans une carte."""
        super().__init__(parent)
        self._lire = lire
        self._en_base = ''
        ligne = QHBoxLayout(self)
        ligne.setContentsMargins(0, 0, 0, 0)
        ligne.setSpacing(8)
        etiquette = QLabel("2ᵉ libellé :")
        etiquette.setStyleSheet(StyleManager.LIBELLE_PETIT_TRANSPARENT if petit
                                else StyleManager.TEXTE_GRAS_TRANSPARENT)
        ligne.addWidget(etiquette)
        self.champ = QLineEdit()
        self.champ.setPlaceholderText("Autre façon de nommer la pièce (vide : choisi automatiquement)")
        self.champ.setToolTip(TOOLTIP_SECOND_LIBELLE)
        if petit:
            self.champ.setStyleSheet(StyleManager.CHAMP_CARTE_IMPORT)
        self.champ.textChanged.connect(lambda *_: self._maj_bouton())
        ligne.addWidget(self.champ, 1)
        self.bouton = QPushButton()
        self.bouton.setStyleSheet(StyleManager.LIEN_ACTION)
        self.bouton.setIconSize(QSize(9, 9))
        self.bouton.setAutoDefault(False)
        self.bouton.setCursor(Qt.PointingHandCursor)
        self.bouton.clicked.connect(lambda: self.ouvrir(self.isHidden()))
        self.setVisible(False)
        self._maj_bouton()

    def texte(self) -> str:
        return " ".join(self.champ.text().split())

    def valeur(self) -> Optional[str]:
        """Texte à enregistrer ('' : l'effacer) ; None si rien n'a changé."""
        texte = self.texte()
        return None if texte == self._en_base else texte

    def definir_reference(self, reference: str):
        """Référence de la pièce : reprend son 2ᵉ libellé en base, sauf saisie en cours."""
        intact = self.valeur() is None
        reference = (reference or '').strip()
        self._en_base = (self._lire(reference) or '') if self._lire and reference else ''
        if intact:
            self.reinitialiser()

    def reinitialiser(self):
        self.champ.setText(self._en_base)
        self.champ.setCursorPosition(0)
        self._maj_bouton()

    def reprendre(self, texte: str):
        """Texte commun à toutes les cartes ; vide, chacune retrouve le sien."""
        if texte.strip():
            self.champ.setText(texte)
        else:
            self.reinitialiser()

    def ouvrir(self, ouvert: bool = True):
        self.setVisible(ouvert)
        self._maj_bouton()
        if ouvert:
            self.champ.setFocus()
        self.ouverture_changee.emit()

    def _maj_bouton(self):
        """Replié, le bouton dit ce que contient la zone."""
        ouvert, texte = not self.isHidden(), self.texte()
        self.bouton.setIcon(qta.icon('fa5s.minus' if ouvert else 'fa5s.pen' if texte else 'fa5s.plus',
                                     color='#0a58ca'))
        # Court : le bouton prend sa place au libellé, à sa gauche
        court = texte if len(texte) <= 16 else texte[:15].rstrip() + '…'
        self.bouton.setToolTip(f"« {texte} »\n{TOOLTIP_SECOND_LIBELLE}" if texte else TOOLTIP_SECOND_LIBELLE)
        self.bouton.setText(f" 2ᵉ libellé : {court}" if texte and not ouvert else " 2ᵉ libellé")
