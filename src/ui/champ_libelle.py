"""
Libellé d'une pièce dans la fenêtre d'import : si la pièce est déjà connue, le champ
reprend son libellé en base ; il suit la référence tant que rien n'est saisi.

`valeur` ne rend que ce qui est à écrire ('' : le libellé en base est gardé). Un libellé
seulement affiché n'écrase donc rien, ni celui de la référence commune quand un fichier
porte la même référence.
"""

from typing import Callable, Optional

from PyQt5.QtWidgets import QLineEdit


class ChampLibelle(QLineEdit):
    """Pendant de `ChampSecondLibelle` pour le libellé principal."""

    def __init__(self, lire: Optional[Callable[[str], str]] = None, propose: str = '',
                 parent=None):
        """lire(référence) : libellé déjà en base ('' sinon). propose : libellé donné par
        la source (Agora, fiche du site), pour une pièce qui n'en a pas en base."""
        super().__init__(parent)
        self._lire = lire
        self._propose = (propose or '').strip()
        self._en_base = ''
        self.reinitialiser()

    def texte(self) -> str:
        return self.text().strip()

    def _de_depart(self) -> str:
        return self._en_base or self._propose

    def valeur(self) -> str:
        """Libellé à enregistrer ; '' si celui de la base n'a pas changé."""
        texte = self.texte()
        return '' if texte == self._en_base else texte

    def saisie(self) -> str:
        """Texte saisi par l'utilisateur ; '' si le champ ne montre que son texte de départ."""
        return self.texte() if self.isModified() or self.texte() != self._de_depart() else ''

    def definir_reference(self, reference: str):
        """Référence de la pièce : reprend son libellé en base, sauf saisie en cours."""
        libre = self.texte() in ('', self._de_depart())
        reference = (reference or '').strip()
        self._en_base = ((self._lire(reference) or '').strip()
                         if self._lire and reference else '')
        if libre:
            self.reinitialiser()

    def reinitialiser(self):
        self.setText(self._de_depart())
        self.setCursorPosition(0)

    def reprendre(self, texte: str):
        """Texte commun à toutes les cartes ; vide, chacune retrouve le sien."""
        if texte.strip():
            self.setText(texte)
        else:
            self.reinitialiser()
