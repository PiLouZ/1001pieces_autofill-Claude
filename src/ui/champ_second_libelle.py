"""
2ᵉ libellé d'une pièce dans la fenêtre d'import : un bouton « + 2ᵉ libellé » à droite
du libellé, et sa zone de saisie, repliée au départ.

La réponse est facultative (`valeur` : None = rien à écrire). Si la pièce en a déjà un en
base, le bouton le montre et le champ le reprend : le vider l'efface, ne pas y toucher
le garde.

`LigneSecondLibelle` : le même réglage dans la Fiche 1001pieces, replié en une ligne.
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
    # Largeurs du bouton, les mêmes quel que soit son texte
    _LARGEUR_BOUTON, _LARGEUR_ETROITE = 160, 100

    def __init__(self, lire: Optional[Callable[[str], str]] = None, petit: bool = False,
                 parent=None, bouton_etroit: bool = False):
        """lire(référence) : 2ᵉ libellé déjà en base ('' sinon). petit : dans une carte.
        bouton_etroit : ligne sans place (cartes, référence commune), le bouton montre
        le 2ᵉ libellé sans son titre."""
        super().__init__(parent)
        self._etroit = petit or bouton_etroit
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
        self.bouton.setStyleSheet(StyleManager.LIEN_A_GAUCHE)
        # Largeur fixe : le bouton ne prend pas sa place au libellé, à sa gauche,
        # quand le 2ᵉ libellé d'une pièce connue s'affiche
        self.bouton.setFixedWidth(self._LARGEUR_ETROITE if self._etroit else self._LARGEUR_BOUTON)
        self.bouton.ensurePolished()            # police du style, pour couper au bon endroit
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
        self.bouton.setToolTip(f"« {texte} »\n{TOOLTIP_SECOND_LIBELLE}" if texte else TOOLTIP_SECOND_LIBELLE)
        montre = " 2ᵉ libellé"
        if texte and not ouvert:
            montre = f" {texte}" if self._etroit else f"{montre} : {texte}"
        # Place du texte : sans les marges (2 x 4) ni l'icône et son espace (9 + 4)
        self.bouton.setText(self.bouton.fontMetrics().elidedText(
            montre, Qt.ElideRight, self.bouton.width() - 22))


class LigneSecondLibelle(QWidget):
    """2ᵉ libellé de la Fiche 1001pieces : une ligne grise, que le clic change en champ.
    Entrée ou la sortie du champ la replie. Hauteur fixe : le formulaire ne bouge pas
    sous la souris quand un clic ailleurs replie le champ."""
    _HAUTEUR = 24
    _LONGUEUR_MAX = 60

    def __init__(self, texte: str = '', auto: str = '', parent=None):
        """auto : variante automatique, prise tant que le champ est vide ('' sinon)."""
        super().__init__(parent)
        self._auto = auto
        self.setFixedHeight(self._HAUTEUR)
        ligne = QHBoxLayout(self)
        ligne.setContentsMargins(0, 0, 0, 0)
        ligne.setSpacing(6)
        self.bouton = QPushButton()
        self.bouton.setStyleSheet(StyleManager.LIEN_DISCRET)
        self.bouton.setIconSize(QSize(9, 9))
        self.bouton.setAutoDefault(False)
        self.bouton.setCursor(Qt.PointingHandCursor)
        self.bouton.setMinimumWidth(1)          # un long texte n'élargit pas la colonne
        self.bouton.clicked.connect(self.ouvrir)
        ligne.addWidget(self.bouton)
        self._etiquette = QLabel("2ᵉ libellé :")
        self._etiquette.setStyleSheet(StyleManager.AIDE_CHAMP)
        ligne.addWidget(self._etiquette)
        self.champ = QLineEdit(texte)
        self.champ.setStyleSheet(StyleManager.CHAMP_CARTE_IMPORT)
        self.champ.setPlaceholderText(
            f"{auto}  (automatique)" if auto else "facultatif : autre façon de nommer la pièce")
        self.champ.setToolTip(TOOLTIP_SECOND_LIBELLE)
        self.champ.textChanged.connect(self._maj_bouton)
        self.champ.returnPressed.connect(self._replier)
        self.champ.editingFinished.connect(self._sur_sortie)
        ligne.addWidget(self.champ, 1)
        ligne.addStretch(0)
        self._maj_bouton()
        self._montrer_champ(False)

    def ouvrir(self):
        self._montrer_champ(True)
        self.champ.setFocus()
        self.champ.selectAll()

    def _replier(self):
        self._montrer_champ(False)

    def _sur_sortie(self):
        # Simple changement d'application (copier un texte ailleurs) : le champ reste ouvert
        if self.window().focusWidget() is not self.champ:
            self._replier()

    def _montrer_champ(self, ouvert: bool):
        self.bouton.setVisible(not ouvert)
        self._etiquette.setVisible(ouvert)
        self.champ.setVisible(ouvert)

    def _maj_bouton(self, *_):
        texte = " ".join(self.champ.text().split())
        montre = texte or self._auto
        self.bouton.setToolTip(f"« {montre} »\n{TOOLTIP_SECOND_LIBELLE}" if montre
                               else TOOLTIP_SECOND_LIBELLE)
        self.bouton.setIcon(qta.icon('fa5s.pen' if montre else 'fa5s.plus', color='#6c757d'))
        if len(montre) > self._LONGUEUR_MAX:
            montre = montre[:self._LONGUEUR_MAX - 1].rstrip() + '…'
        self.bouton.setText(" 2ᵉ libellé" + (f" : {montre}" if montre else '')
                            + ("  (automatique)" if montre and not texte else ''))
