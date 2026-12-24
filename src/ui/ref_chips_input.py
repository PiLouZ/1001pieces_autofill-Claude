"""
Saisie de plusieurs références de pièces sous forme de pastilles.

- `RefSaisieLineEdit` : champ qui transforme sa saisie en références dès
  l'espace, l'Entrée, un choix dans la complétion ou un collage contenant des
  espaces, et les émet par `refs_saisies(list)`. Réutilisé tel quel par les
  cadres de relations de l'import multi-fichiers (import_relations_panel.py).
- `RefChipsInput` : ce champ + les pastilles des réfs déjà saisies (✕ pour en
  retirer une, Retour arrière dans le champ vide retire la dernière). Sert aux
  champs « Succession » de l'import d'un seul fichier.

Les pastilles reprennent le style des réfs de l'import multi-fichiers
(`_RefList` : badge blanc arrondi).
"""

from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QSize, QRect, QPoint, QMimeData
from PyQt5.QtGui import QDrag
from PyQt5.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QToolButton, QSizePolicy,
)

import qtawesome as qta

from ..utils.text_utils import decouper_refs

# Style des pastilles : identique aux réfs du réservoir multi-fichiers (_RefList)
_STYLE_PASTILLE = ("QFrame#pastilleRef { background: #ffffff; border: 1px solid #cfd8dc;"
                   " border-radius: 10px; }")
_STYLE_PASTILLE_FIXE = ("QFrame#pastilleRef { background: #eceff1; border: 1px dashed #90a4ae;"
                        " border-radius: 10px; }")
_STYLE_PASTILLE_CONFLIT = ("QFrame#pastilleRef { background: #fdecea; border: 2px solid #c0392b;"
                           " border-radius: 10px; }")


class RefSaisieLineEdit(QLineEdit):
    """QLineEdit qui découpe sa saisie en références (séparateur : espace).

    Espace / Entrée / Tab-collage / choix de complétion → `refs_saisies(list)`
    puis le champ se vide. L'Entrée n'est consommée que si le champ contient du
    texte : un champ vide la laisse passer (bouton par défaut du dialogue).
    """
    refs_saisies = pyqtSignal(list)
    retour_arriere_vide = pyqtSignal()

    def __init__(self, parent=None, valider_en_sortant: bool = True):
        super().__init__(parent)
        # False : quitter le champ ne valide rien (gestionnaire de pièces, où une
        # validation écrit aussitôt en base — un clic ailleurs n'écrit pas une
        # réf. tapée à moitié)
        self._valider_en_sortant = valider_en_sortant
        self.textChanged.connect(self._sur_texte_change)

    def setCompleter(self, completer):
        super().setCompleter(completer)
        if completer is not None:
            # Différé : QLineEdit recopie la complétion dans le champ via sa propre
            # connexion ; on valide une fois ce texte en place.
            completer.activated[str].connect(
                lambda *_: QTimer.singleShot(0, self.valider_saisie))

    def valider_saisie(self):
        """Transformer le texte en cours en références. Renvoie la liste émise."""
        refs = decouper_refs(self.text())
        if refs:
            self.blockSignals(True)
            self.clear()
            self.blockSignals(False)
            self.refs_saisies.emit(refs)
        return refs

    def _sur_texte_change(self, texte):
        # Collage contenant des espaces (ou des retours à la ligne)
        if texte and any(c.isspace() for c in texte.strip()):
            self.valider_saisie()

    def keyPressEvent(self, event):
        key = event.key()
        popup = self.completer().popup() if self.completer() is not None else None
        popup_visible = popup is not None and popup.isVisible()
        if key == Qt.Key_Space and not popup_visible:
            self.valider_saisie()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and not popup_visible and self.text().strip():
            self.valider_saisie()
            event.accept()
            return
        if key == Qt.Key_Backspace and not self.text():
            self.retour_arriere_vide.emit()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        # Ne rien laisser en suspens si l'utilisateur quitte le champ sans espace
        # (sauf vers le popup de complétion, qui prend le focus un instant).
        popup = self.completer().popup() if self.completer() is not None else None
        if self._valider_en_sortant and (popup is None or not popup.isVisible()):
            self.valider_saisie()
        super().focusOutEvent(event)


class _PastilleRef(QFrame):
    """Une référence saisie : texte + bouton ✕.

    `deplacable` : la pastille peut être glissée (texte = la réf, copie) vers un
    autre champ ou un cadre de relations — sans être retirée d'ici.
    `note` : précision en petit après la réf. `fixe` : lecture seule (déjà en base),
    cadenas et ni ✕ ni glisser. `conflit` : contour rouge et triangle."""
    retrait_demande = pyqtSignal(str)
    double_clic = pyqtSignal(str)
    menu_demande = pyqtSignal(str, QPoint)
    glissee = pyqtSignal(str, object)       # réf., champ où elle a été déposée

    def __init__(self, ref, parent=None, deplacable=False, note='', fixe=False,
                 conflit=False, infobulle=''):
        super().__init__(parent)
        self.ref = ref
        self._deplacable = deplacable
        self._depart_glisser = None
        if deplacable:
            self.setCursor(Qt.OpenHandCursor)
            self.setToolTip(f"Glisser {ref} vers une lignée, un groupe ou un autre champ.\n"
                            "Double-clic : en faire la courante de la lignée.")
        self.setObjectName("pastilleRef")
        self.setStyleSheet(_STYLE_PASTILLE_FIXE if fixe else
                           _STYLE_PASTILLE_CONFLIT if conflit else _STYLE_PASTILLE)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 1, 3, 1)
        lay.setSpacing(2)
        if fixe or conflit:
            icone = QLabel()
            icone.setPixmap(qta.icon('fa5s.lock' if fixe else 'fa5s.exclamation-triangle',
                                     color='#546e7a' if fixe else '#c0392b').pixmap(10, 10))
            icone.setStyleSheet("border: none; background: transparent;")
            lay.addWidget(icone)
        lbl = QLabel(ref)
        lbl.setStyleSheet("border: none; background: transparent; color: #263238;")
        lay.addWidget(lbl)
        if note:
            precision = QLabel(note)
            precision.setStyleSheet("border: none; background: transparent; color: #546e7a;"
                                    " font-size: 10px;")
            lay.addWidget(precision)
        if infobulle:
            self.setToolTip(infobulle)
        if fixe:
            lay.setContentsMargins(8, 1, 9, 1)
            self.setCursor(Qt.ArrowCursor)
            return
        btn = QToolButton()
        btn.setText("✕")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip(f"Retirer {ref}")
        btn.setAutoRaise(True)
        btn.setStyleSheet("QToolButton { border: none; background: transparent;"
                          " color: #90a4ae; font-size: 10px; padding: 0 2px; }"
                          "QToolButton:hover { color: #c0392b; }")
        btn.clicked.connect(lambda: self.retrait_demande.emit(self.ref))
        lay.addWidget(btn)

    def mousePressEvent(self, event):
        if self._deplacable and event.button() == Qt.LeftButton:
            self._depart_glisser = event.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self._depart_glisser is None
                or (event.pos() - self._depart_glisser).manhattanLength()
                < QApplication.startDragDistance()):
            return super().mouseMoveEvent(event)
        self._depart_glisser = None
        mime = QMimeData()
        mime.setText(self.ref)
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.exec_(Qt.CopyAction)
        if drag.target() is not None:
            self.glissee.emit(self.ref, drag.target())

    def contextMenuEvent(self, event):
        self.menu_demande.emit(self.ref, event.globalPos())
        event.accept()

    def mouseReleaseEvent(self, event):
        self._depart_glisser = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self._deplacable:
            self._depart_glisser = None
            self.double_clic.emit(self.ref)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class RefChipsInput(QFrame):
    """Champ de saisie de références multiples, affichées en pastilles.

    Disposition faite à la main (et non par layout) : pastilles en ligne, puis le
    champ de saisie sur la place restante de la dernière ligne, ou sur une ligne
    à lui s'il reste moins de `_LARGEUR_MIN_SAISIE`. La hauteur découle de cette
    disposition (`heightForWidth`) et la politique verticale est fixe : dans un
    dialogue à hauteur contrainte, le cadre ne peut plus être écrasé sous sa
    taille utile (v3.91.1 — pastilles rognées et champ disparu en réel).

    Args:
        placeholder: texte d'aide du champ (affiché tant qu'aucune réf n'est saisie).
        max_refs: nombre maximal de réfs (None = illimité). Atteint, le champ se
            masque ; retirer une pastille le fait réapparaître.
        accepte_depot: accepter le dépôt d'une réf glissée (pastille d'un cadre
            de relations, d'un autre champ) et rendre ses pastilles glissables
            (v3.97.1). Champ plein à 1 réf : la réf déposée remplace l'ancienne.
    """
    changed = pyqtSignal()
    menu_demande = pyqtSignal(str, QPoint)      # clic droit sur une pastille
    pastille_double_cliquee = pyqtSignal(str)   # avec accepte_depot uniquement

    _MARGE_H, _MARGE_V = 4, 3
    _ESPACE = 4
    _HAUTEUR_SAISIE = 22
    _LARGEUR_MIN_SAISIE = 140

    def __init__(self, placeholder="", max_refs=None, parent=None, accepte_depot=False):
        super().__init__(parent)
        self._accepte_depot = accepte_depot
        self._refs = []
        self._pastilles = []
        self._fixes = []            # (réf., note, infobulle) en lecture seule, cf. definir_fixes
        self._annoter = None        # réf. -> précision affichée sur sa pastille
        self._conflits = frozenset()
        self._aide_permanente = False
        self._lecture_seule = False
        self._zones_soeurs = []     # glisser vers l'une d'elles DÉPLACE la réf.
        self._max = max_refs
        self._placeholder = placeholder
        self.setObjectName("refChipsInput")
        self.setStyleSheet("QFrame#refChipsInput { background: white; border: 1px solid #ced4da;"
                           " border-radius: 4px; }")
        sp = self.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Expanding)
        sp.setVerticalPolicy(QSizePolicy.Fixed)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

        self.line_edit = RefSaisieLineEdit(self)
        self.line_edit.setFixedHeight(self._HAUTEUR_SAISIE)
        self.line_edit.setStyleSheet("QLineEdit { border: none; background: transparent; padding: 2px 2px; }")
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.refs_saisies.connect(self.add_refs)
        self.line_edit.retour_arriere_vide.connect(self._retirer_derniere)

        # Clic dans le cadre (hors champ) → focus dans le champ
        self.setCursor(Qt.IBeamCursor)

        if accepte_depot:
            self.setAcceptDrops(True)
            # Le dépôt est traité par le cadre (découpe en réfs), pas inséré
            # comme du texte brut dans le champ de saisie.
            self.line_edit.setAcceptDrops(False)

    # ── API ─────────────────────────────────────────────────────────────────

    def refs(self):
        """Réfs saisies, y compris le texte tapé mais pas encore validé (aucune
        perte si l'utilisateur clique « Importer » sans appuyer sur Espace)."""
        refs = list(self._refs)
        for r in decouper_refs(self.line_edit.text()):
            if r not in refs and (self._max is None or len(refs) < self._max):
                refs.append(r)
        return refs

    def add_refs(self, refs):
        ajout = False
        fixes = {f[0] for f in self._fixes}
        for r in decouper_refs(refs):
            if r in self._refs or r in fixes:
                continue
            if self._max is not None and len(self._refs) >= self._max:
                break
            self._refs.append(r)
            ajout = True
        if ajout:
            self._reconstruire()
            self.changed.emit()

    def garder_aide(self):
        """L'aide reste affichée après la première réf. (zones de la frise)."""
        self._aide_permanente = True
        self._maj_aide()

    def _maj_aide(self):
        self.line_edit.setPlaceholderText(
            self._placeholder if self._aide_permanente or not self._refs else "")

    def definir_aide(self, texte: str):
        """Change le texte d'aide (affiché tant qu'aucune réf n'est saisie)."""
        self._placeholder = texte or ''
        self._maj_aide()

    def definir_fixes(self, fixes):
        """Réfs en lecture seule, avant les pastilles : [(réf., note, infobulle)]. Elles
        ne sont jamais rendues par `refs()`. Une réf. déjà saisie n'est pas répétée."""
        fixes = [f for f in fixes if f[0] not in self._refs]
        if fixes != self._fixes:
            self._fixes = fixes
            self._reconstruire()

    def refs_validees(self):
        """Pastilles seules, sans le texte en cours de frappe (cf. `refs`)."""
        return list(self._refs)

    def definir_lecture_seule(self, texte_vide="Aucune"):
        """Champ d'affichage : pastilles de `definir_fixes`, ou `texte_vide`."""
        self._lecture_seule = True
        self.setAcceptDrops(False)
        self.setCursor(Qt.ArrowCursor)
        self.line_edit.setReadOnly(True)
        self.line_edit.setFocusPolicy(Qt.NoFocus)
        self.line_edit.setCursor(Qt.ArrowCursor)
        self.definir_aide(texte_vide)
        self._reconstruire()

    @property
    def lecture_seule(self):
        return self._lecture_seule

    def fixes(self):
        return [f[0] for f in self._fixes]

    def definir_annotation(self, annoter):
        """`annoter(réf.)` : précision affichée sur la pastille (« à créer »), ou ''."""
        self._annoter = annoter

    def actualiser(self, conflits=()):
        """Redessine les pastilles : annotations relues, `conflits` signalés."""
        self._conflits = frozenset(conflits)
        etat = [(r, self._note(r), r in self._conflits) for r in self._refs]
        if etat != getattr(self, '_etat_dessine', None):
            self._reconstruire()

    def _note(self, ref):
        return (self._annoter(ref) if self._annoter is not None else '') or ''

    def definir_zones_soeurs(self, zones):
        """Champs du même formulaire : y glisser une pastille la déplace (sinon copie)."""
        self._zones_soeurs = [z for z in zones if z is not self]

    def _sur_glissee(self, ref, cible):
        if cible in self._zones_soeurs and ref in cible.refs():
            self.remove_ref(ref)

    def set_refs(self, refs):
        self._refs = []
        self.line_edit.clear()
        self.add_refs(refs)
        self._reconstruire()

    def remove_ref(self, ref):
        if ref in self._refs:
            self._refs.remove(ref)
            self._reconstruire()
            self.changed.emit()

    def setCompleter(self, completer):
        self.line_edit.setCompleter(completer)

    def text(self):
        """Compatibilité avec l'ancien QLineEdit : réfs séparées par un espace."""
        return " ".join(self.refs())

    # ── Taille ──────────────────────────────────────────────────────────────

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, largeur):
        return self._disposer(largeur, appliquer=False)

    def sizeHint(self):
        largeur = self.width() if self.width() > 50 else 400
        return QSize(largeur, self._disposer(largeur, appliquer=False))

    def minimumSizeHint(self):
        return QSize(self._LARGEUR_MIN_SAISIE + 2 * self._MARGE_H, self.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        hauteur = self._disposer(self.width(), appliquer=True)
        if hauteur != self.height():
            # Largeur changée → nombre de lignes changé : redemander la hauteur.
            self.updateGeometry()

    # ── Interne ─────────────────────────────────────────────────────────────

    def _saisie_affichee(self):
        if self._lecture_seule:
            return not self._refs and not self._fixes
        if self._max == 1 and self._fixes:
            return False
        return self._max is None or len(self._refs) < self._max

    def _disposer(self, largeur, appliquer):
        """Place pastilles + champ ; renvoie la hauteur totale du cadre."""
        cadre = self.frameWidth()
        x0 = self._MARGE_H + cadre
        y0 = self._MARGE_V + cadre
        droite = max(largeur - self._MARGE_H - cadre, x0 + self._LARGEUR_MIN_SAISIE)
        x, y, h_ligne = x0, y0, 0
        for p in self._pastilles:
            t = p.sizeHint()
            if x > x0 and x + t.width() > droite:
                x, y, h_ligne = x0, y + h_ligne + self._ESPACE, 0
            if appliquer:
                p.setGeometry(QRect(QPoint(x, y), t))
            x += t.width() + self._ESPACE
            h_ligne = max(h_ligne, t.height())
        # Une seule ligne sans champ de saisie (réf. unique posée) : même hauteur que vide,
        # sinon le formulaire remonte de 2 pixels à chaque saisie
        if y == y0 and h_ligne < self._HAUTEUR_SAISIE:
            if appliquer:
                for p in self._pastilles:
                    p.move(p.x(), y + (self._HAUTEUR_SAISIE - h_ligne) // 2)
            h_ligne = self._HAUTEUR_SAISIE
        if self._saisie_affichee():
            if x > x0 and droite - x < self._LARGEUR_MIN_SAISIE:
                x, y, h_ligne = x0, y + h_ligne + self._ESPACE, 0
            h_ligne = max(h_ligne, self._HAUTEUR_SAISIE)
            if appliquer:
                # Champ centré verticalement sur la ligne des pastilles
                self.line_edit.setGeometry(QRect(
                    x, y + (h_ligne - self._HAUTEUR_SAISIE) // 2,
                    max(droite - x, 10), self._HAUTEUR_SAISIE))
        return y + h_ligne + self._MARGE_V + cadre

    def _refs_deposees(self, event):
        md = event.mimeData()
        if not self._accepte_depot or not md.hasText() or (self._max == 1 and self._fixes):
            return []
        source = event.source()
        if isinstance(source, _PastilleRef) and source.parent() is self:
            return []          # pastille reposée sur son propre champ
        return decouper_refs(md.text())

    def dragEnterEvent(self, event):
        if self._refs_deposees(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._refs_deposees(event):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        refs = self._refs_deposees(event)
        if not refs:
            return super().dropEvent(event)
        event.setDropAction(Qt.CopyAction)   # ne pas vider la liste source
        event.accept()
        if self._max == 1:
            if refs[0] not in self._refs:
                self._refs = []
                self.line_edit.clear()
                self.add_refs(refs[:1])
        else:
            self.add_refs(refs)

    def mousePressEvent(self, event):
        if self._saisie_affichee() and not self._lecture_seule:
            self.line_edit.setFocus()
        super().mousePressEvent(event)

    def _retirer_derniere(self):
        if self._refs:
            self.remove_ref(self._refs[-1])

    def _reconstruire(self):
        for p in self._pastilles:
            p.setParent(None)
            p.deleteLater()
        self._pastilles = []
        for r, note, infobulle in self._fixes:
            p = _PastilleRef(r, self, note=note, fixe=True, infobulle=infobulle)
            p.menu_demande.connect(self.menu_demande)
            p.show()
            self._pastilles.append(p)
        self._etat_dessine = [(r, self._note(r), r in self._conflits) for r in self._refs]
        for r, note, conflit in self._etat_dessine:
            p = _PastilleRef(r, self, deplacable=self._accepte_depot, note=note, conflit=conflit)
            p.menu_demande.connect(self.menu_demande)
            p.glissee.connect(self._sur_glissee)
            p.retrait_demande.connect(self.remove_ref)
            p.double_clic.connect(self.pastille_double_cliquee)
            p.show()
            self._pastilles.append(p)
        self.line_edit.setVisible(self._saisie_affichee())
        self._maj_aide()
        self._disposer(self.width(), appliquer=True)
        self.updateGeometry()
