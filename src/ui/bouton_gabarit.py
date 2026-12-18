"""
Bouton de choix d'un gabarit (fiche produit : description et nom).

Remplace la liste déroulante native : sur macOS, son menu s'ouvre centré sur le
gabarit courant et cache le haut de la liste (donc le défaut), sans filtre ni
récents. Ici, un bouton « ★ Fiche standard ▾ » ouvre MenuGabarits en mode
sélecteur, sous le bouton : défaut en tête, filtre par mots, récents, gabarit
courant coché.

Aperçu en direct : parcourir le menu (souris ou ↑/↓) émet apercuDemande(nom)
après un court délai, pour que la fiche affiche le rendu du gabarit en
surbrillance sans rien appliquer ; la fermeture du menu émet apercuDemande('')
avant le choix éventuel (Entrée ou clic), qui passe ensuite par currentTextChanged.

Garde le sous-ensemble de l'API de QComboBox lu par la fiche et ses tests
(currentText, setCurrentText, count, itemText, currentTextChanged) : la logique
de la fiche (confirmation des retouches, retour au gabarit d'avant) ne change pas.
"""

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QPushButton

from src.utils.text_utils import cle_tri_naturel
from .menu_gabarits import MenuGabarits
from .style_manager import StyleManager


class BoutonGabarit(QPushButton):
    """Bouton affichant le gabarit choisi ; clic, Espace ou Entrée ouvrent le menu."""

    currentTextChanged = pyqtSignal(str)
    # Gabarit à montrer pendant le parcours du menu ; '' : revenir au rendu en cours
    apercuDemande = pyqtSignal(str)

    LARGEUR_MIN = 200
    LARGEUR_MAX = 320
    DELAI_APERCU_MS = 150     # parcours rapide au clavier : pas un rendu par ligne

    def __init__(self, noms, defaut, settings_fn, cle_recents, nom_accessible, parent=None):
        """
        Args:
            noms: tous les gabarits configurés (ordre indifférent).
            defaut: gabarit par défaut ('' si aucun), affiché en tête avec une étoile.
            settings_fn: fonction rendant l'objet QSettings des récents.
            cle_recents: clé QSettings des récents de ce bouton.
            nom_accessible: nom lu par VoiceOver (ex. « Gabarit de la description »).
        """
        super().__init__(parent)
        self._defaut = defaut if defaut in noms else ''
        autres = sorted((n for n in noms if n != self._defaut), key=cle_tri_naturel)
        self._noms = ([self._defaut] if self._defaut else []) + autres
        self._courant = ''
        self._nom_accessible = nom_accessible
        self.setStyleSheet(StyleManager.BOUTON_GABARIT)
        self.setAutoDefault(False)
        self.setMinimumWidth(self.LARGEUR_MIN)
        self.setMaximumWidth(self.LARGEUR_MAX)
        self.setAccessibleName(nom_accessible)
        self.menu_gabarits = MenuGabarits(self, self._noms, self._defaut, settings_fn,
                                          cle_recents, selecteur=True)
        self.menu_gabarits.triggered.connect(lambda action: self.setCurrentText(action.data()))
        self.menu_gabarits.aboutToShow.connect(self._preparer_menu)
        self.menu_gabarits.hovered.connect(self._survol)
        self.menu_gabarits.aboutToHide.connect(self._fin_apercu)
        self._en_apercu = ''          # gabarit montré en aperçu ('' : aucun)
        self._a_montrer = ''
        self._minuterie_apercu = QTimer(self)
        self._minuterie_apercu.setSingleShot(True)
        self._minuterie_apercu.setInterval(self.DELAI_APERCU_MS)
        self._minuterie_apercu.timeout.connect(self._montrer_apercu)
        self.setMenu(self.menu_gabarits)
        self.setEnabled(bool(self._noms))
        self.setCurrentText(self._defaut or (self._noms[0] if self._noms else ''))

    # ─── API reprise de QComboBox ────────────────────────────────────────

    def currentText(self) -> str:
        return self._courant

    def setCurrentText(self, nom: str) -> None:
        """Gabarit inconnu ignoré (comme QComboBox non modifiable)."""
        if nom not in self._noms or nom == self._courant:
            return
        self._courant = nom
        self._afficher()
        self.currentTextChanged.emit(nom)

    def count(self) -> int:
        return len(self._noms)

    def itemText(self, index: int) -> str:
        return self._noms[index] if 0 <= index < len(self._noms) else ''

    # ─── Affichage ───────────────────────────────────────────────────────

    def _afficher(self):
        nom = self._courant
        par_defaut = bool(nom) and nom == self._defaut
        texte = f"★ {nom}" if par_defaut else nom
        # Élision au milieu : début et fin du nom restent lisibles (variantes « (2) »)
        largeur = self.LARGEUR_MAX - 40          # marges et flèche du menu
        self.setText(self.fontMetrics().elidedText(texte, Qt.ElideMiddle, largeur))
        self.setToolTip(f"{nom} (par défaut)" if par_defaut else nom)
        self.setAccessibleDescription(f"{nom}, par défaut" if par_defaut else nom)

    def _preparer_menu(self):
        """Gabarit courant coché et en surbrillance, menu aussi large que le bouton."""
        self.menu_gabarits.setMinimumWidth(self.width())
        self.menu_gabarits.cocher(self._courant)
        for action in self.menu_gabarits.actions():
            if action.isChecked():
                self.menu_gabarits.setActiveAction(action)
                break

    # ─── Aperçu en direct ────────────────────────────────────────────────

    def _survol(self, action):
        """Ligne en surbrillance (souris ou clavier) : aperçu après le délai. Les en-têtes,
        le champ de filtre et « Aucun gabarit » ne sont pas des gabarits."""
        nom = action.data() if action.isCheckable() else None
        if not isinstance(nom, str) or not nom:
            return
        self._a_montrer = nom
        self._minuterie_apercu.start()

    def _montrer_apercu(self):
        if not self.menu_gabarits.isVisible():
            return
        # Gabarit en cours : son rendu est déjà affiché, on y revient
        nom = '' if self._a_montrer == self._courant else self._a_montrer
        if nom != self._en_apercu:
            self._en_apercu = nom
            self.apercuDemande.emit(nom)

    def _fin_apercu(self):
        """Menu fermé (choix, Échap ou clic ailleurs) : rendu d'avant rétabli."""
        self._minuterie_apercu.stop()
        if self._en_apercu:
            self._en_apercu = ''
            self.apercuDemande.emit('')
