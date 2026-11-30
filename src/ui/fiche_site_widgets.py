"""
Petits composants de la fenêtre « Fiche PrestaShop et Cogilog » (src/ui/agora_fiche.py) :
jauge de longueur des métas et méta description sur plusieurs lignes.
"""

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QPainter
from PyQt5.QtWidgets import QPlainTextEdit, QWidget

from .style_manager import StyleManager

# Repères Google : (mini idéal, maxi idéal, échelle de la barre)
LONGUEURS_META = {'title': (50, 60, 70), 'description': (120, 155, 180)}


class JaugeLongueur(QWidget):
    """Barre fine : zone idéale en vert pâle, remplissage vert / orange / rouge, et
    « 53 / 60 · longueur idéale » à droite."""

    LARGEUR_TEXTE = 230

    def __init__(self, bornes, parent=None):
        super().__init__(parent)
        self.mini, self.maxi, self.limite = bornes
        self.n = 0
        self.setFixedHeight(18)

    def regler(self, n: int) -> None:
        self.n = n
        self.setToolTip(f"{n} caractères — idéal entre {self.mini} et {self.maxi}")
        self.update()

    def etat(self):
        if not self.n:
            return 'vide', "à saisir"
        if self.n < self.mini:
            return 'court', f"trop court ({self.mini}–{self.maxi} idéal)"
        if self.n > self.maxi:
            return 'long', f"tronqué par Google au-delà de {self.maxi}"
        return 'ok', "longueur idéale"

    def texte(self) -> str:
        return f"{self.n} / {self.maxi}  ·  {self.etat()[1]}"

    def paintEvent(self, _):
        couleurs = StyleManager.COULEURS_JAUGE
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        largeur = max(40, self.width() - self.LARGEUR_TEXTE)
        y, h = 6, 6
        k = largeur / self.limite
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(couleurs['piste']))
        p.drawRoundedRect(QRectF(0, y, largeur, h), 3, 3)
        p.setBrush(QColor(couleurs['zone']))
        p.drawRect(QRectF(self.mini * k, y, (self.maxi - self.mini) * k, h))
        cle, _ = self.etat()
        p.setBrush(QColor(couleurs[cle]))
        p.drawRoundedRect(QRectF(0, y, min(self.n, self.limite) * k, h), 3, 3)
        police = QFont(self.font())
        police.setPixelSize(11)
        p.setFont(police)
        p.setPen(QColor(couleurs[cle] if cle != 'vide' else couleurs['texte_vide']))
        p.drawText(QRectF(largeur + 10, 0, self.LARGEUR_TEXTE - 10, 18),
                   Qt.AlignVCenter | Qt.AlignLeft, self.texte())


class TexteMeta(QPlainTextEdit):
    """Méta description sur 3 lignes avec l'API d'un QLineEdit (text, setText,
    setCursorPosition, textChanged) : le reste de la fenêtre n'y voit pas de différence.
    Une méta tient sur une ligne : les retours à la ligne sont remplacés par des espaces."""

    def __init__(self, texte: str = '', parent=None):
        super().__init__(texte, parent)
        self.setTabChangesFocus(True)
        lignes = self.fontMetrics().lineSpacing() * 3
        self.setFixedHeight(lignes + 14)

    def text(self) -> str:
        return ' '.join(self.toPlainText().split('\n'))

    def setText(self, texte: str) -> None:
        self.setPlainText(texte or '')

    def setCursorPosition(self, position: int) -> None:
        curseur = self.textCursor()
        curseur.setPosition(min(position, len(self.toPlainText())))
        self.setTextCursor(curseur)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers():
            event.ignore()             # pas de retour à la ligne dans une méta
            return
        super().keyPressEvent(event)


__all__ = ['JaugeLongueur', 'TexteMeta', 'LONGUEURS_META']
