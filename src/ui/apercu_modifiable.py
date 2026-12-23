"""
Aperçu d'une description, modifiable directement (carte Description de la fiche 1001pieces)

L'aperçu est celui de afficher_comme_site ; clic et frappe corrigent le texte, reporté à
sa place dans le code HTML par Correspondance (src/utils/correspondance_html.py). Le HTML
de Qt n'est jamais lu. Toute modification passe par les méthodes de cette classe : Qt ne
modifie jamais le texte de lui-même (annulation, glisser-déposer et menu de Qt neutralisés).

Un texte introuvable dans le code (HTML mal formé) laisse l'aperçu en lecture seule.
"""

import re

from ..core.logger import app_logger
from ..utils.apercu_site import afficher_comme_site
from ..utils.correspondance_html import Correspondance, NonAlignable
from ..utils.qt_imports import (QApplication, QKeySequence, QMenu, QTextBrowser, QTextCursor,
                                QTimer, Qt, pyqtSignal)
from PyQt5.QtGui import QInputMethodEvent

MAX_ANNULATIONS = 100


class ApercuModifiable(QTextBrowser):
    """sourceModifiee(str) : nouveau code HTML après chaque retouche dans l'aperçu."""

    sourceModifiee = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._source, self._css = None, ''
        self._corr = None                      # None : lecture seule
        self._annuler, self._retablir = [], []
        self._suite = None                     # (nature, position) de la dernière frappe
        self._interne = False
        self.setOpenLinks(False)
        self.setUndoRedoEnabled(False)
        self.setAcceptDrops(False)
        self.setTabChangesFocus(True)
        self.document().contentsChange.connect(self._changement_de_qt)

    # ─── Affichage ───────────────────────────────────────────────────────────

    def modifiable(self) -> bool:
        return self._corr is not None

    def charger(self, source: str, css: str = '') -> None:
        """Affiche une description à modifier. Le même code garde l'historique d'annulation."""
        if source == self._source and css == self._css and self._corr is not None:
            return
        if source != self._source:
            self._annuler, self._retablir = [], []
        self._suite = None
        self._source, self._css = source, css
        self._afficher(source)

    def montrer(self, html: str, css: str = '') -> None:
        """Affiche un autre texte (gabarit survolé), sans rien pouvoir y modifier."""
        self._corr = None
        self._rendre(html, css)
        self.setReadOnly(True)

    def _rendre(self, html, css):
        self._interne = True
        try:
            afficher_comme_site(self, html, css)
        finally:
            self._interne = False

    def _texte_affiche(self) -> str:
        doc = self.document()
        return ''.join(doc.characterAt(i) for i in range(doc.characterCount() - 1))

    def _afficher(self, source, repere=None) -> None:
        barre = self.verticalScrollBar()
        defilement = barre.value()
        self.setUpdatesEnabled(False)
        try:
            self._rendre(source, self._css)
            try:
                self._corr = Correspondance(source, self._texte_affiche())
            except NonAlignable as e:
                app_logger.info(f"Aperçu de fiche en lecture seule : {e}")
                self._corr = None
            self.setReadOnly(self._corr is None)
            if repere is not None and self._corr is not None:
                self._placer(self._corr.position(repere))
                barre.setValue(defilement)
        finally:
            self.setUpdatesEnabled(True)
        if repere is not None:
            self.ensureCursorVisible()

    def _placer(self, position):
        curseur = self.textCursor()
        curseur.setPosition(max(0, min(position, self.document().characterCount() - 1)))
        self.setTextCursor(curseur)

    def _changement_de_qt(self, *_):
        """Qt a touché au texte sans passer par ici (texte glissé vers une autre application…) :
        l'affichage est refait depuis le code."""
        if not self._interne and self._corr is not None:
            QTimer.singleShot(0, self._verifier_affichage)

    def _verifier_affichage(self):
        if self._corr is not None and self._texte_affiche() != ''.join(self._corr.texte):
            self._afficher(self._source, self._corr.repere(
                min(self.textCursor().position(), len(self._corr.texte))))

    # ─── Retouches ───────────────────────────────────────────────────────────

    def _retoucher(self, operation, nature: str) -> None:
        """Applique operation(corr, a, b) → position, puis met à jour l'écran et le code."""
        if self._corr is None:
            return
        curseur = self.textCursor()
        a, b = curseur.selectionStart(), curseur.selectionEnd()
        a, b = self._corr.caractere_entier(a), self._corr.caractere_entier(b, apres=b > a)
        if not self._corr.modifiable(a):
            return
        avant, repere = self._source, self._corr.repere(a)
        try:
            position = operation(self._corr, a, b)
        except Exception as e:                 # une exception ici fermerait l'application (PyQt)
            app_logger.error(f"Aperçu de fiche : retouche abandonnée ({e})", exc_info=True)
            self._afficher(avant, repere)
            return
        source = self._corr.source()
        if source == avant:
            return
        if self._corr.a_reafficher:
            signature_attendue = self._corr.signature()
            self._afficher(source, self._corr.repere(position))
            if self._corr is None or self._corr.signature() != signature_attendue:
                app_logger.warning("Aperçu de fiche : retouche annulée, le code ne redonne pas le texte affiché")
                self._afficher(avant, repere)
                return
        # Une suite de frappes s'annule d'un coup, comme dans un éditeur de texte
        if not (nature and a == b and self._suite == (nature, a)):
            self._annuler = (self._annuler + [(avant, repere)])[-MAX_ANNULATIONS:]
        self._retablir = []
        self._source = source
        self._suite = (nature, self.textCursor().position())
        self.sourceModifiee.emit(source)

    def _dans_le_document(self, a, b, texte=''):
        """Même remplacement dans le document affiché, sans tout réafficher."""
        self._interne = True
        try:
            curseur = self.textCursor()
            # Mise en forme du texte remplacé, sinon du caractère d'avant (d'après en début de ligne)
            curseur.setPosition(a + 1 if b > a or curseur.block().position() == a else a)
            style = curseur.charFormat()
            if style.isImageFormat():
                style = curseur.blockCharFormat()
            curseur.setPosition(a)
            curseur.setPosition(b, QTextCursor.KeepAnchor)
            curseur.insertText(texte, style)
            self.setTextCursor(curseur)
        finally:
            self._interne = False
        self.ensureCursorVisible()

    def inserer(self, texte: str) -> None:
        """Texte tapé ou collé à la place de la sélection ; un saut de ligne vaut Entrée."""
        lignes = [re.sub(r'[\x00-\x1f\x7f\ufdd0\ufdd1\ufffc]', ' ', l)
                  for l in re.split(r'\r\n|[\r\n\u2028\u2029]', texte)]

        def operation(corr, a, b):
            position = corr.remplacer(a, b, lignes[0])
            reafficher = corr.a_reafficher
            for ligne in lignes[1:]:
                position = corr.nouvelle_ligne(position)
                position = corr.remplacer(position, position, ligne)
            corr.a_reafficher = reafficher or len(lignes) > 1
            if not corr.a_reafficher:
                self._dans_le_document(a, b, lignes[0])
            return position
        self._retoucher(operation, 'frappe' if len(texte) == 1 else '')

    def nouvelle_ligne(self) -> None:
        def operation(corr, a, b):
            reafficher = False
            if b > a:
                a, reafficher = corr.remplacer(a, b), corr.a_reafficher
                if not corr.modifiable(a):     # tout a été retiré jusqu'à la fin
                    corr.a_reafficher = True
                    return a
            position = corr.nouvelle_ligne(a)
            corr.a_reafficher = corr.a_reafficher or reafficher or b > a
            if not corr.a_reafficher:
                self._dans_le_document(position - 1, position - 1, '\u2028')
            return position
        self._retoucher(operation, '')

    def effacer(self, arriere: bool = True, deplacement=None) -> None:
        """Efface la sélection, sinon le caractère voisin (ou jusqu'à `deplacement` :
        mot, début de ligne)."""
        curseur = self.textCursor()
        if not curseur.hasSelection() and deplacement is not None:
            curseur.movePosition(deplacement, QTextCursor.KeepAnchor)
            if curseur.hasSelection() and self._meme_bloc(curseur):
                self.setTextCursor(curseur)

        def operation(corr, a, b):
            avant = len(corr.texte)
            if b > a:
                position = corr.remplacer(a, b)
            else:
                position = corr.effacer_arriere(a) if arriere else corr.effacer_avant(a)
            if not corr.a_reafficher:
                self._dans_le_document(position, position + avant - len(corr.texte))
            return position
        self._retoucher(operation, 'effacement')

    def _meme_bloc(self, curseur) -> bool:
        return (self._corr is not None
                and self._corr.bloc(curseur.selectionStart()) == self._corr.bloc(curseur.selectionEnd()))

    def _revenir(self, depuis, vers):
        if self._corr is None or not depuis:
            return
        vers.append((self._source, self._corr.repere(self.textCursor().position())))
        self._source, repere = depuis.pop()
        self._suite = None
        self._afficher(self._source, repere)
        self.sourceModifiee.emit(self._source)

    def undo(self):
        self._revenir(self._annuler, self._retablir)

    def redo(self):
        self._revenir(self._retablir, self._annuler)

    def cut(self):
        if self.textCursor().hasSelection():
            self.copy()
            self.effacer()

    def insertFromMimeData(self, source):
        if source.hasText():
            self.inserer(source.text())        # texte seul : pas de mise en forme collée

    # ─── Clavier et menu ─────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        if self._corr is None:
            super().keyPressEvent(event)
            return
        touche, modif = event.key(), event.modifiers()
        commandes = (
            (QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo),
            (QKeySequence.Cut, self.cut), (QKeySequence.Paste, self.paste),
            (QKeySequence.DeleteStartOfWord, lambda: self.effacer(True, QTextCursor.PreviousWord)),
            (QKeySequence.DeleteEndOfWord, lambda: self.effacer(False, QTextCursor.EndOfWord)),
            (QKeySequence.DeleteEndOfLine, lambda: self.effacer(False, QTextCursor.EndOfLine)),
        )
        for sequence, commande in commandes:
            if event.matches(sequence):
                commande()
                event.accept()
                return
        if touche in (Qt.Key_Return, Qt.Key_Enter):
            if modif & (Qt.ControlModifier | Qt.MetaModifier | Qt.AltModifier):
                event.ignore()                 # ⌘ Entrée : Créer (raccourci de la fenêtre)
                return
            self.nouvelle_ligne()
        elif touche == Qt.Key_Backspace:
            self.effacer(True, QTextCursor.StartOfLine if modif & Qt.ControlModifier else None)
        elif touche == Qt.Key_Delete:
            self.effacer(False)
        elif event.text() and event.text().isprintable() and not modif & Qt.ControlModifier:
            self.inserer(event.text())
        elif self._reste_a_qt(event):
            super().keyPressEvent(event)       # déplacements, sélection, copie
            return
        else:
            event.ignore()
            return
        event.accept()

    @staticmethod
    def _reste_a_qt(event) -> bool:
        """Touches laissées à Qt : aucune ne modifie le texte."""
        return (event.matches(QKeySequence.Copy) or event.matches(QKeySequence.SelectAll)
                or event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Home,
                                   Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown)
                # Déplacements du Mac au clavier (Ctrl+A, E, B, F, N, P)
                or any(event.matches(s) for s in (
                    QKeySequence.MoveToStartOfBlock, QKeySequence.MoveToEndOfBlock,
                    QKeySequence.MoveToStartOfLine, QKeySequence.MoveToEndOfLine,
                    QKeySequence.MoveToPreviousChar, QKeySequence.MoveToNextChar,
                    QKeySequence.MoveToPreviousLine, QKeySequence.MoveToNextLine)))

    def inputMethodEvent(self, event):
        """Accents composés (^ puis e) et palette d'accents du Mac."""
        if self._corr is None:
            super().inputMethodEvent(event)
            return
        texte, remplace = event.commitString(), event.replacementLength()
        if (texte or event.preeditString()) and self.textCursor().hasSelection() and not remplace:
            self.effacer()                     # sinon Qt retirerait lui-même la sélection
        # Qt n'affiche que la composition en cours, jamais le texte validé
        super().inputMethodEvent(QInputMethodEvent(event.preeditString(), event.attributes()))
        if remplace:
            debut = self.textCursor().position() + event.replacementStart()
            curseur = self.textCursor()
            curseur.setPosition(max(0, debut))
            curseur.setPosition(min(debut + remplace, len(self._corr.texte)), QTextCursor.KeepAnchor)
            self.setTextCursor(curseur)
        if texte:
            self.inserer(texte)
        elif remplace:
            self.effacer()

    def contextMenuEvent(self, event):
        if self._corr is None:
            super().contextMenuEvent(event)
            return
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        selection = self.textCursor().hasSelection()
        for libelle, commande, actif in (
                ("Annuler", self.undo, bool(self._annuler)),
                ("Rétablir", self.redo, bool(self._retablir)),
                (None, None, None),
                ("Couper", self.cut, selection), ("Copier", self.copy, selection),
                ("Coller", self.paste, bool(QApplication.clipboard().text())),
                (None, None, None),
                ("Tout sélectionner", self.selectAll, True)):
            if libelle is None:
                menu.addSeparator()
            else:
                menu.addAction(libelle, commande).setEnabled(actif)
        menu.popup(event.globalPos())
