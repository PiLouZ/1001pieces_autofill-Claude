"""
Ligne « Proposition : … · Utiliser » sous un champ de saisie

Le texte proposé n'est jamais écrit d'office : un clic le met dans le champ.
Cachée quand il n'y a rien à proposer ou que le champ le contient déjà.
Sert au 2ᵉ libellé d'une pièce (fiche 1001pieces, « Modifier la pièce »).
"""

import html

from ..utils.qt_imports import QLabel, Qt, pyqtSignal
from .style_manager import StyleManager


TOOLTIP_SECOND_LIBELLE = (
    "Autre façon de nommer la pièce, pour ne pas répéter partout le même libellé :\n"
    "titre dans la description et méta description.\n"
    "Le nom de la fiche et le méta title gardent le libellé. Vide = le libellé partout")


class LigneProposition(QLabel):
    utilisee = pyqtSignal(str)

    def __init__(self, champ, parent=None):
        super().__init__(parent)
        self._champ, self._texte = champ, ''
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        self.linkActivated.connect(lambda *_: self.utiliser())
        champ.textChanged.connect(lambda *_: self._maj())
        self._maj()

    def proposer(self, texte: str):
        self._texte = (texte or '').strip()
        self._maj()

    def proposition(self) -> str:
        """Texte proposé en ce moment ('' si la ligne est vide)."""
        deja = " ".join(self._champ.text().split()).casefold()
        return self._texte if self._texte and self._texte.casefold() != deja else ''

    def utiliser(self):
        texte = self.proposition()
        if texte:
            self._champ.setText(texte)
            self.utilisee.emit(texte)

    def _maj(self):
        texte = self.proposition()
        # Vidée plutôt que cachée : la fenêtre ne change pas de hauteur sous la souris
        self.setText(f"Proposition : « {html.escape(texte)} » · <a href='utiliser'>Utiliser</a>"
                     if texte else "")
