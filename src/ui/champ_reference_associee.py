"""
Champ « Réf. associée » de la fenêtre d'import (CDC docs/cdc_import_fiches_site.md,
§ 10.17) : pour une pièce Whirlpool, Indesit ou Beko, la référence jumelle dans
l'un des deux autres groupes, à droite de la référence de la pièce. Facultative.

Le champ s'affiche d'office si la référence de la pièce a la forme de l'un de ces
groupes (table des formats) ou a déjà été déclarée de l'un d'eux. Il se
préremplit avec la réponse mémorisée, sinon avec l'équivalente de code produit
d'une fiche reprise, ou la 2ᵉ réf. du code produit d'une fiche en cours
d'import. Laissée vide, rien n'est retenu.

Référence de forme inconnue (§ 10.17 bis, Beko `210480241`) : un lien
« Associer… » laisse déclarer son groupe, puis le champ s'affiche. De même, une
réf. associée de forme inconnue fait apparaître le choix de son groupe. Les
groupes choisis sont écrits par l'import (`origines_declarees`).
"""

from typing import Callable, Dict, Optional, Tuple

from PyQt5.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)
from PyQt5.QtCore import Qt
import qtawesome as qta

from src.utils.rapprochement_fiche.associee import (ORIGINES_ASSOCIEES, autres_origines,
                                                    origine_associable)
from .ref_chips_input import RefChipsInput
from .style_manager import StyleManager

# (réponse connue, référence associée ou None) pour une réf. de pièce
Memoire = Callable[[str], Tuple[bool, Optional[str]]]
# Inversion des rôles : (nouvelle référence de la pièce, nouvelle référence associée)
Inversion = Callable[[str, str], None]

_SANS_GROUPE = "Groupe ?"
_TITRES = _TITRE_ASSOCIEE, _TITRE_PRINCIPALE = "Réf. associée :", "Réf. principale :"

# Résultat de `proposer` (collage d'un bloc fournisseur, après l'ouverture)
PROPOSEE_REMPLIE = 'remplie'            # champ vide : la proposition y est posée
PROPOSEE_DEJA_LA = 'deja_la'            # le champ porte déjà cette référence
PROPOSEE_AUTRE = 'autre'                # le champ porte une autre réf. (saisie ou mémoire) : gardée
PROPOSEE_IMPOSSIBLE = 'impossible'      # pièce hors des trois groupes : pas de champ


class ChampReferenceAssociee(QWidget):
    """Réf. associée d'une pièce, à droite de sa référence : facultative, elle ne
    bloque rien ; laissée vide, rien n'est retenu."""

    def __init__(self, memoire: Optional[Memoire] = None, proposee: str = '',
                 largeur: int = 165, petit: bool = False, parent=None,
                 inversion: Optional[Inversion] = None, garde_la_piece: bool = False):
        super().__init__(parent)
        # True : « ⇄ » n'échange pas la pièce (réf. du fichier, qui garde ses appareils) ;
        # seule la paire s'inverse : le champ de droite devient la réf. PRINCIPALE
        self._garde_la_piece = garde_la_piece
        self._inversee = False
        self._memoire = memoire
        self._proposee = proposee or ''
        self._reference = ''
        self._inversion = inversion
        # Groupes choisis ici pour des réf. de forme inconnue (réf. → groupe)
        self._groupes_choisis: Dict[str, str] = {}
        self._choix_ouvert = False          # « Associer… » cliqué
        colonne = QVBoxLayout(self)
        colonne.setContentsMargins(0, 0, 0, 0)
        colonne.setSpacing(3)
        disposition = QHBoxLayout()
        disposition.setSpacing(6)
        colonne.addLayout(disposition)
        # Réf. de forme inconnue : « Associer… » puis le choix de son groupe
        self.lien_associer = QPushButton("Associer…")
        self.lien_associer.setStyleSheet(StyleManager.REF_ASSOCIEE_LIEN)
        self.lien_associer.setCursor(Qt.PointingHandCursor)
        self.lien_associer.setToolTip(
            "Cette référence n'a la forme ni d'une réf. Whirlpool, ni Indesit, ni Beko. "
            "Indiquez son groupe pour lui donner une réf. associée (jumelle).")
        self.lien_associer.clicked.connect(self._sur_associer)
        self.lien_associer.setVisible(False)
        disposition.addWidget(self.lien_associer)
        self.groupe_piece = self._choix_groupe(
            "Groupe de cette référence (sa forme n'est pas reconnue) : retenu à l'import")
        self.groupe_piece.currentIndexChanged.connect(self._sur_groupe_piece)
        # Dans une carte, les choix de groupe vont sous le champ : sur la même ligne, ils la
        # faisaient déborder de sa colonne, qui s'élargissait (« Obsolète » coupé)
        groupes = QHBoxLayout() if petit else disposition
        groupes.addWidget(self.groupe_piece)
        # ⇄ : la réf. associée devient la pièce (appareils, libellé), et inversement
        self.bouton_inverser = QPushButton(qta.icon('fa5s.exchange-alt', color='#0066cc'), '')
        self.bouton_inverser.setStyleSheet(StyleManager.ICON_BUTTON)
        self.bouton_inverser.setToolTip(
            "Inverser les rôles : la référence associée devient la référence principale "
            "(elle vient en premier dans le code produit). Pour un fichier, les appareils "
            "restent sur la référence du fichier.")
        self.bouton_inverser.setFixedWidth(24)
        self.bouton_inverser.clicked.connect(self.inverser)
        self.bouton_inverser.setVisible(False)
        disposition.addWidget(self.bouton_inverser)
        self.libelle = QLabel(_TITRE_ASSOCIEE)
        self.libelle.setStyleSheet(StyleManager.LIBELLE_PETIT_TRANSPARENT if petit
                                   else StyleManager.TEXTE_GRAS_TRANSPARENT)
        # Même largeur pour « associée » et « principale » : « ⇄ » ne déplace pas le champ
        self.libelle.ensurePolished()
        self.libelle.setMinimumWidth(max(
            self.libelle.fontMetrics().horizontalAdvance(t) for t in _TITRES) + 2)
        disposition.addWidget(self.libelle)
        # Dépôt d'une réf glissée (tuile « Non groupées », pastille d'un autre champ)
        self.champ = RefChipsInput("Réf. jumelle", max_refs=1, accepte_depot=True)
        # Largeur fixe : la même vide, rempli, ou avec le choix du groupe
        self.champ.setFixedWidth(largeur)
        self.champ.changed.connect(self._maj_bouton)
        disposition.addWidget(self.champ)
        # Réf. associée de forme inconnue : le choix de son groupe, à sa droite
        self.groupe_associee = self._choix_groupe(
            "Groupe de la réf. associée (sa forme n'est pas reconnue) : retenu à l'import")
        self.groupe_associee.currentIndexChanged.connect(self._sur_groupe_associee)
        if petit:
            groupes.addStretch(1)
            colonne.addLayout(groupes)
        groupes.addWidget(self.groupe_associee)
        # Juste après la référence de la pièce : le champ ne prend que sa place
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.setVisible(False)

    @staticmethod
    def _choix_groupe(aide: str) -> QComboBox:
        choix = QComboBox()
        choix.setStyleSheet(StyleManager.CHOIX_GROUPE)
        choix.setToolTip(aide)
        choix.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        choix.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        choix.setVisible(False)
        return choix

    @staticmethod
    def _remplir(choix: QComboBox, groupes, actuel: str = ''):
        """Liste « Groupe ? » + `groupes`, `actuel` sélectionné, sans signal."""
        choix.blockSignals(True)
        choix.clear()
        choix.addItem(_SANS_GROUPE, '')
        for g in groupes:
            choix.addItem(g, g)
        index = choix.findData(actuel) if actuel else 0
        choix.setCurrentIndex(max(index, 0))
        choix.blockSignals(False)
        # Largeur du texte le plus long réservée : sinon la ligne de la carte
        # écrase la liste jusqu'à sa flèche, et le menu déroulant coupe les noms
        metriques = choix.fontMetrics()
        largeur = max(metriques.horizontalAdvance(choix.itemText(i))
                      for i in range(choix.count())) + 34
        choix.setMinimumWidth(largeur)
        choix.view().setMinimumWidth(largeur)

    # --- Origines -------------------------------------------------------------------
    def _origine(self, reference: str) -> str:
        """Groupe d'une référence : déclaré ou lu par sa forme, sinon choisi ici."""
        return origine_associable(reference) or self._groupes_choisis.get(reference, '')

    def _a_declarer(self, reference: str) -> bool:
        """Forme inconnue et aucune déclaration mémorisée : le groupe se choisit ici."""
        return bool(reference) and not origine_associable(reference)

    # --- Référence de la pièce ------------------------------------------------------
    def definir_reference(self, reference: str):
        """La référence de la pièce change (fichier, ou saisie d'un collage) : le
        champ s'affiche si elle est Whirlpool, Indesit ou Beko (forme ou groupe
        déclaré) et se préremplit ; sinon, le lien « Associer… »."""
        reference = (reference or '').strip()
        if reference == self._reference:
            return
        self._reference = reference
        self._inversee = False
        self._afficher()

    def proposer(self, reference: str) -> str:
        """Propose une réf. associée après l'ouverture (bloc fournisseur collé). Ne
        remplace jamais ce que le champ porte déjà (saisie, réponse mémorisée,
        proposition de la source) : rend PROPOSEE_REMPLIE, _DEJA_LA, _AUTRE ou
        _IMPOSSIBLE, pour que l'aperçu signale ce qui n'a pas été posé."""
        reference = (reference or '').strip()
        issue = self.issue_proposition(reference)
        if issue == PROPOSEE_REMPLIE:
            self._proposee = reference
            self.champ.set_refs([reference])
            self._maj_bouton()
        return issue

    @property
    def peut_porter_principale(self) -> bool:
        """« ⇄ » qui garde la pièce (réf. d'un fichier, ses appareils restent) : le
        champ peut porter la réf. PRINCIPALE de la paire."""
        return self._garde_la_piece and self._inversion is not None

    def proposer_principale(self, reference: str) -> str:
        """Bloc fournisseur : la pièce est la JUMELLE de `reference`, écrite en premier
        dans le bloc. Proposée puis « ⇄ » : elle devient la principale de la paire,
        la pièce garde ses appareils. Même retour que `proposer` ; IMPOSSIBLE si le
        champ ne peut pas porter la principale (la paire est alors écrite à part)."""
        if not self.peut_porter_principale:
            return PROPOSEE_IMPOSSIBLE
        issue = self.proposer(reference)
        if issue == PROPOSEE_REMPLIE and not self._inversee:
            self.inverser()
        return issue

    def retenir_origines(self, origines: Dict[str, str]):
        """Groupes déduits ailleurs (bloc fournisseur : réf. Beko de forme inconnue)
        pour la pièce ou sa réf. associée : comme choisis ici (affichés, et retenus
        à l'import avec la paire). Un choix déjà fait ici n'est pas remplacé."""
        nouveaux = {r: g for r, g in (origines or {}).items()
                    if g in ORIGINES_ASSOCIEES and self._a_declarer(r)
                    and r not in self._groupes_choisis}
        if not nouveaux:
            return
        self._groupes_choisis.update(nouveaux)
        if self._reference in nouveaux:
            self._afficher()
        else:
            self._maj_groupe_associee()

    def issue_proposition(self, reference: str, origines: Optional[Dict[str, str]] = None) -> str:
        """Ce que `proposer` ferait de cette référence, sans rien poser (aperçu).
        `origines` : groupes que `retenir_origines` poserait avant."""
        reference = (reference or '').strip()
        if not reference:
            return PROPOSEE_IMPOSSIBLE
        actuelles = self.champ.refs()
        if actuelles:
            return PROPOSEE_DEJA_LA if actuelles[0] == reference else PROPOSEE_AUTRE
        if not self._reference or not (self._origine(self._reference)
                                       or (origines or {}).get(self._reference)):
            return PROPOSEE_IMPOSSIBLE
        return PROPOSEE_REMPLIE

    def valeur(self) -> str:
        """Réf. que le champ porte (saisie en cours comprise), sinon ''."""
        refs = self.champ.refs()
        return refs[0] if refs else ''

    @property
    def a_completer(self) -> bool:
        """Pièce Whirlpool / Indesit / Beko dont le champ est vide, sans réponse
        mémorisée (« aucune » comprise) : la ligne de contrôle la compte."""
        if not self._reference or not self._origine(self._reference) or self.champ.refs():
            return False
        connue = self._memoire(self._reference)[0] if self._memoire is not None else False
        return not connue

    def _afficher(self):
        reference = self._reference
        if not reference:
            self.setVisible(False)
            return
        a_declarer = self._a_declarer(reference)
        origine = self._origine(reference)
        # (isVisible() est faux tant que la fenêtre n'est pas montrée : drapeau)
        montrer_choix = a_declarer and (self._choix_ouvert or bool(origine))
        if montrer_choix:
            self._remplir(self.groupe_piece, ORIGINES_ASSOCIEES, origine)
        self.groupe_piece.setVisible(montrer_choix)
        self.lien_associer.setVisible(a_declarer and not montrer_choix)
        for w in (self.libelle, self.champ):
            w.setVisible(bool(origine))
        # « ⇄ » n'apparaît qu'une fois la réf. saisie : sa place est gardée tant que le
        # champ est affiché, il ne le pousse pas pendant la frappe
        politique = self.bouton_inverser.sizePolicy()
        politique.setRetainSizeWhenHidden(self._inversion is not None and bool(origine))
        self.bouton_inverser.setSizePolicy(politique)
        self.setVisible(True)
        if not origine:
            self.champ.set_refs([])
            self._maj_bouton()
            return
        self.libelle.setToolTip(f"Référence jumelle {autres_origines(origine)} de cette pièce "
                                f"{origine}. Facultative : laissée vide, rien n'est retenu.")
        self.champ.definir_aide(f"Réf. {autres_origines(origine)}")
        _, associee = (self._memoire(reference) if self._memoire is not None else (False, None))
        valeur = associee or self._proposee
        self.champ.set_refs([valeur] if valeur else [])
        self._maj_bouton()

    def _sur_associer(self):
        """« Associer… » : choisir le groupe de la référence de forme inconnue."""
        self._choix_ouvert = True
        self._afficher()
        if self.groupe_piece.isVisible():
            self.groupe_piece.showPopup()

    def _sur_groupe_piece(self, *_):
        groupe = self.groupe_piece.currentData() or ''
        if groupe:
            self._groupes_choisis[self._reference] = groupe
        else:
            self._groupes_choisis.pop(self._reference, None)
        self._afficher()

    def _maj_bouton(self):
        if not self.champ.refs():
            self._inversee = False              # plus d'associée : rien n'est inversé
        self.bouton_inverser.setVisible(self._inversion is not None and bool(self.champ.refs()))
        self.libelle.setText(_TITRE_PRINCIPALE if self._inversee else _TITRE_ASSOCIEE)
        self._maj_groupe_associee()

    def _maj_groupe_associee(self):
        """Réf. associée de forme inconnue : choix de son groupe (les deux autres)."""
        refs = self.champ.refs()
        associee = refs[0] if refs else ''
        origine = self._origine(self._reference)
        if not associee or not origine or not self._a_declarer(associee):
            self.groupe_associee.setVisible(False)
            return
        autres = [g for g in ORIGINES_ASSOCIEES if g != origine]
        self._remplir(self.groupe_associee, autres, self._groupes_choisis.get(associee, ''))
        self.groupe_associee.setVisible(True)

    def _sur_groupe_associee(self, *_):
        refs = self.champ.refs()
        if not refs:
            return
        groupe = self.groupe_associee.currentData() or ''
        if groupe:
            self._groupes_choisis[refs[0]] = groupe
        else:
            self._groupes_choisis.pop(refs[0], None)

    def inverser(self):
        """La référence associée devient la principale ; la principale, l'associée."""
        refs = self.champ.refs()
        if not refs or self._inversion is None or refs[0] == self._reference:
            return
        nouvelle, ancienne = refs[0], self._reference
        if self._garde_la_piece:
            # La pièce (et ses appareils) ne bouge pas : seul le rôle du champ change
            self._inversee = not self._inversee
            self._inversion(nouvelle if self._inversee else ancienne, ancienne)
            self._maj_bouton()
            return
        self._inversion(nouvelle, ancienne)     # la fenêtre change la réf. de la pièce
        self._reference = nouvelle
        # Le groupe choisi suit chaque référence (clé = la référence)
        a_declarer = self._a_declarer(nouvelle)
        self._choix_ouvert = self._choix_ouvert or a_declarer
        self.lien_associer.setVisible(False)
        self.groupe_piece.setVisible(a_declarer)
        if a_declarer:
            self._remplir(self.groupe_piece, ORIGINES_ASSOCIEES,
                          self._groupes_choisis.get(nouvelle, ''))
        self.champ.set_refs([ancienne])
        self._maj_bouton()

    # --- Réponse --------------------------------------------------------------------
    @property
    def reference(self) -> str:
        return self._reference

    @property
    def inversee(self) -> bool:
        """« ⇄ » sur une réf. de fichier : le champ de droite est la réf. principale,
        la réf. du fichier (qui garde les appareils) en est l'associée."""
        return self._inversee

    def reponse(self) -> Tuple[bool, Optional[str]]:
        """(répondu, référence associée). Pièce hors des trois groupes (ni par sa
        forme, ni déclarée, ni choisie ici), ou champ laissé vide : pas de réponse."""
        if not self._origine(self._reference):
            return False, None
        refs = self.champ.refs()
        return (True, refs[0]) if refs else (False, None)

    def origines_declarees(self) -> Dict[str, str]:
        """Groupes choisis ici, pour la pièce et sa réf. associée de forme inconnue
        (à écrire par l'import ; vide si rien n'est à déclarer)."""
        concernees = [self._reference] + self.champ.refs()[:1]
        return {r: self._groupes_choisis[r] for r in concernees
                if r in self._groupes_choisis and self._a_declarer(r)}
