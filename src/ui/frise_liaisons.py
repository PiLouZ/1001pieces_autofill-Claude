"""
Frise des liaisons d'une pièce importée : ce qu'elle remplace à gauche, la pièce au
centre, sa remplaçante à droite, ses équivalentes dessous. On écrit directement dans
la zone voulue, la position donne le sens de la liaison (maquette 1 de
docs/maquettes/liaisons_import.html).

Sans liaison, la frise se réduit à trois boutons. Les liaisons déjà en base sont des
pastilles à cadenas : l'import en ajoute, il n'en modifie ni n'en retire aucune.
"""

from typing import Dict, List, Tuple

import qtawesome as qta
from PyQt5.QtCore import QPointF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QSizePolicy, QVBoxLayout, QWidget)

from .menu_contextuel import Entree, entree_copier, ouvrir_menu
from .ref_chips_input import RefChipsInput
from .style_manager import StyleManager

REMPLACE, REMPLACEE_PAR, EQUIVALENTES = 'remplace', 'remplacee_par', 'equivalentes'
FAMILLES = (REMPLACE, REMPLACEE_PAR, EQUIVALENTES)

# (titre, précision, aide du champ, icône)
_ZONES = {
    REMPLACE: ("Remplace", "anciennes réf.", "Ancienne réf.", 'fa5s.history'),
    REMPLACEE_PAR: ("Remplacée par", "une seule", "Réf. qui la remplace", 'fa5s.arrow-right'),
    EQUIVALENTES: ("Équivalente à", "", "Réf. équivalente", 'fa5s.exchange-alt'),
}
# Au-delà, les réf. en base sont résumées par « +N » (liste dans l'infobulle)
_MAX_FIXES = 8


class _Trait(QWidget):
    """Flèche (ou double trait vertical) entre deux zones : pleine et colorée quand
    la liaison existe, grise et en pointillés sinon."""

    def __init__(self, couleur: str, vertical: bool = False, parent=None, haut: int = 0):
        """`haut` : hauteur de la flèche depuis le haut (0 : au milieu)."""
        super().__init__(parent)
        self._haut = haut
        self._couleur, self._vertical, self._actif = couleur, vertical, False
        if vertical:
            self.setFixedHeight(16)
        else:
            self.setMinimumWidth(30)
            self.setMaximumWidth(44)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def activer(self, actif: bool):
        if actif != self._actif:
            self._actif = actif
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        crayon = QPen(QColor(self._couleur if self._actif else '#adb5bd'),
                      2.5 if self._actif else 1.5)
        if not self._actif:
            crayon.setStyle(Qt.DashLine)
        p.setPen(crayon)
        x, y = self.width() / 2, self._haut or self.height() / 2
        if self._vertical:
            for dx in (-4, 4):
                p.drawLine(QPointF(x + dx, 1), QPointF(x + dx, self.height() - 1))
            return
        fin = self.width() - 4
        p.drawLine(QPointF(4, y), QPointF(fin, y))
        crayon.setStyle(Qt.SolidLine)
        p.setPen(crayon)
        p.drawPolyline(QPolygonF([QPointF(fin - 7, y - 6), QPointF(fin, y), QPointF(fin - 7, y + 6)]))


class FriseLiaisons(QWidget):
    changed = pyqtSignal()
    ouverture_changee = pyqtSignal()
    gestionnaire_demande = pyqtSignal(str)      # réf. à ouvrir dans le gestionnaire
    _PRECISIONS = True                          # « anciennes réf. », « une seule »
    _HAUT_FLECHES = 0                           # 0 : à mi-hauteur

    def __init__(self, parent=None):
        super().__init__(parent)
        self._piece = ''
        self._ouverte = False
        self._repliee = False
        self._construire()
        for champ in self.champs.values():
            champ.definir_zones_soeurs(self.champs.values())
            champ.changed.connect(self._sur_change)
        self._maj()

    # --- Construction ---------------------------------------------------------------
    def _construire(self):
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(6)

        # Ligne de titre ; la fenêtre y ajoute « Coller les références du fournisseur… »
        self.entete = QHBoxLayout()
        self.entete.setSpacing(8)
        self.titre = QLabel()
        self.titre.setStyleSheet(StyleManager.TEXTE_GRAS_TRANSPARENT)
        self.entete.addWidget(self.titre)
        self.boutons: Dict[str, QPushButton] = {}
        for famille in FAMILLES:
            bouton = QPushButton(qta.icon('fa5s.plus', color=StyleManager.COULEURS_LIAISONS[famille][1]),
                                 f" {_ZONES[famille][0]}…")
            bouton.setStyleSheet(StyleManager.bouton_liaison(famille))
            bouton.setAutoDefault(False)
            bouton.setCursor(Qt.PointingHandCursor)
            bouton.clicked.connect(lambda _=False, f=famille: self.ouvrir(f))
            self.boutons[famille] = bouton
            self.entete.addWidget(bouton)
        self.entete.addStretch(1)
        disposition.addLayout(self.entete)

        self.corps = QWidget()
        grille = QGridLayout(self.corps)
        grille.setContentsMargins(0, 0, 0, 0)
        grille.setHorizontalSpacing(2)
        grille.setVerticalSpacing(2)
        for colonne, texte in ((0, "Avant"), (2, "Pièce importée"), (4, "Après")):
            legende = QLabel(texte)
            legende.setAlignment(Qt.AlignCenter)
            legende.setStyleSheet(StyleManager.LEGENDE_FRISE)
            grille.addWidget(legende, 0, colonne)
        self._poser_zones(grille)
        disposition.addWidget(self.corps)

    def _poser_zones(self, grille: QGridLayout):
        """Anciennes, pièce, remplaçante sur la ligne 1 ; équivalentes dessous."""
        for colonne in (0, 2, 4):
            grille.setColumnStretch(colonne, 1)
        self.champs: Dict[str, RefChipsInput] = {}
        self.zones: Dict[str, QFrame] = {}
        couleurs = StyleManager.COULEURS_LIAISONS
        self.traits = {REMPLACE: _Trait(couleurs[REMPLACE][0], haut=self._HAUT_FLECHES),
                       REMPLACEE_PAR: _Trait(couleurs[REMPLACEE_PAR][0],
                                              haut=self._HAUT_FLECHES),
                       EQUIVALENTES: _Trait(couleurs[EQUIVALENTES][0], vertical=True)}
        grille.addWidget(self._zone(REMPLACE), 1, 0)
        grille.addWidget(self.traits[REMPLACE], 1, 1)
        grille.addWidget(self._centre(), 1, 2)
        grille.addWidget(self.traits[REMPLACEE_PAR], 1, 3)
        grille.addWidget(self._zone(REMPLACEE_PAR), 1, 4)
        grille.addWidget(self.traits[EQUIVALENTES], 2, 2)
        grille.addWidget(self._zone(EQUIVALENTES), 3, 0, 1, 5)

    def _zone(self, famille: str) -> QFrame:
        titre, precision, aide, icone = _ZONES[famille]
        zone = QFrame()
        zone.setObjectName('zoneLiaison')
        en_ligne = famille == EQUIVALENTES
        contenu = QHBoxLayout(zone) if en_ligne else QVBoxLayout(zone)
        contenu.setContentsMargins(8, 6, 8, 7)
        contenu.setSpacing(8 if en_ligne else 5)
        tete = QHBoxLayout()
        tete.setSpacing(5)
        image = QLabel()
        image.setPixmap(qta.icon(icone, color=StyleManager.COULEURS_LIAISONS[famille][1]).pixmap(12, 12))
        image.setStyleSheet(StyleManager.CONTENU_SANS_CADRE.replace('QWidget', 'QLabel'))
        tete.addWidget(image)
        etiquette = QLabel(titre)
        etiquette.setStyleSheet(StyleManager.titre_liaison(famille))
        tete.addWidget(etiquette)
        if not en_ligne:
            sous = QLabel(precision if self._PRECISIONS else "")
            sous.setStyleSheet(StyleManager.LEGENDE_FRISE)
            sous.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            # À l'étroit, la précision cède la place au titre de la zone
            sous.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            tete.addWidget(sous, 1)
        contenu.addLayout(tete)
        champ = RefChipsInput(aide, max_refs=1 if famille == REMPLACEE_PAR else None,
                              accepte_depot=True)
        champ.setMinimumHeight(30)
        champ.garder_aide()
        champ.menu_demande.connect(lambda ref, point, f=famille: self._menu(f, ref, point))
        self.champs[famille] = champ
        contenu.addWidget(champ, 1 if en_ligne else 0)
        if famille == REMPLACEE_PAR:
            # Remplaçante déjà en base : elle se change dans le gestionnaire de pièces
            self.lien_gestionnaire = QPushButton(
                qta.icon('fa5s.external-link-alt', color='#0a58ca'),
                " Ouvrir le gestionnaire…")
            self.lien_gestionnaire.setStyleSheet(StyleManager.LIEN_A_GAUCHE)
            # Il ne commande pas la largeur de sa zone : les trois colonnes restent égales
            self.lien_gestionnaire.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.lien_gestionnaire.setCursor(Qt.PointingHandCursor)
            self.lien_gestionnaire.setAutoDefault(False)
            self.lien_gestionnaire.setToolTip(
                "L'import ne change pas une remplaçante enregistrée. Ouvre le gestionnaire "
                "sur cette pièce ; votre import reste ouvert derrière.")
            self.lien_gestionnaire.clicked.connect(
                lambda: self.gestionnaire_demande.emit(self._piece))
            self.lien_gestionnaire.setVisible(False)
            contenu.addWidget(self.lien_gestionnaire)
        if not en_ligne:
            contenu.addStretch(1)
        self.zones[famille] = zone
        return zone

    def _centre(self) -> QFrame:
        centre = QFrame()
        centre.setObjectName('centreFrise')
        centre.setStyleSheet(StyleManager.CENTRE_FRISE)
        centre.setMinimumSize(132, 92)      # une réf. de 12 caractères reste lisible
        contenu = QVBoxLayout(centre)
        contenu.setContentsMargins(8, 6, 8, 6)
        contenu.setSpacing(3)
        contenu.addStretch(1)
        self.centre_ref, self.centre_libelle, self.centre_etat = QLabel(), QLabel(), QLabel()
        for label, style in ((self.centre_ref, StyleManager.REF_FRISE),
                             (self.centre_libelle, StyleManager.TEXTE_FRISE),
                             (self.centre_etat, StyleManager.ETAT_FRISE)):
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(style)
            # Le texte ne commande pas la largeur de la colonne
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            contenu.addWidget(label)
        contenu.addStretch(1)
        return centre

    # --- Raccourcis d'accès ------------------------------------------------------------
    @property
    def remplace(self) -> RefChipsInput:
        return self.champs[REMPLACE]

    @property
    def remplacee_par(self) -> RefChipsInput:
        return self.champs[REMPLACEE_PAR]

    @property
    def equivalentes(self) -> RefChipsInput:
        return self.champs[EQUIVALENTES]

    def nombre(self) -> int:
        """Liaisons déclarées ici (celles de la base ne comptent pas)."""
        return sum(len(c.refs()) for c in self.champs.values())

    # --- État ---------------------------------------------------------------------------
    def definir_piece(self, reference: str, libelle: str = '', obsolete: bool = False):
        self._piece = reference
        self._obsolete = obsolete
        self.titre.setToolTip("")
        self.centre_ref.setText(reference or "Réf. à saisir")
        self.centre_ref.setToolTip(reference)
        self.centre_libelle.setText(libelle if len(libelle) <= 38 else libelle[:37] + "…")
        self.centre_libelle.setToolTip(libelle)
        self.centre_libelle.setVisible(bool(libelle))
        self._maj()

    def definir_fixes(self, fixes: Dict[str, List[Tuple[str, str, str]]], en_base: bool):
        """Liaisons en lecture seule par famille : [(réf., note, infobulle)].
        `en_base` : la remplaçante vient de la base (lien vers le gestionnaire)."""
        for famille, champ in self.champs.items():
            liste = list(fixes.get(famille, []))
            if len(liste) > _MAX_FIXES + 1:
                reste = liste[_MAX_FIXES:]
                liste = liste[:_MAX_FIXES] + [
                    (f"+{len(reste)}", "autres",
                     "Aussi :\n" + "\n".join(f"{r[0]} ({r[1]})" for r in reste))]
            champ.definir_fixes(liste)
        self._remplacante_en_base = en_base
        self._maj()

    def consulter(self, *familles):
        """Frise toujours ouverte où ces familles s'affichent sans se saisir (import de
        plusieurs fichiers : elles se déclarent dans les groupes)."""
        for famille in familles:
            self.champs[famille].definir_lecture_seule()
        self.titre.setVisible(False)        # l'onglet et le centre disent déjà la réf.
        self._ouverte = True
        self._maj()

    def ouvrir(self, famille: str = ''):
        """Montre la frise, curseur dans la zone demandée."""
        self._ouverte = True
        self._maj()
        if famille:
            champ = self.champs[famille]
            if champ.line_edit.isVisibleTo(champ):
                champ.line_edit.setFocus()

    @property
    def ouverte(self) -> bool:
        return self._ouverte

    def replier(self, repliee: bool):
        """Le panneau de collage du fournisseur prend la place de la frise."""
        self._repliee = repliee
        self._maj()

    def _sur_change(self):
        self._maj()
        self.changed.emit()

    def _colorer_zones(self) -> Dict[str, bool]:
        """Zones et traits colorés là où il y a une liaison. Rend {famille : pleine}."""
        pleines = {f: bool(c.refs() or c.fixes()) for f, c in self.champs.items()}
        for famille, pleine in pleines.items():
            style = StyleManager.zone_liaison(famille, pleine)
            if self.zones[famille].styleSheet() != style:       # coûteux : 100 fiches
                self.zones[famille].setStyleSheet(style)
            self.traits[famille].activer(pleine)
        self.lien_gestionnaire.setVisible(bool(self.remplacee_par.fixes())
                                          and getattr(self, '_remplacante_en_base', False))
        return pleines

    def _maj(self):
        pleines = self._colorer_zones()
        # Une fois ouverte, elle le reste : pas de saut quand on retire une pastille
        self._ouverte = self._ouverte or any(pleines.values())
        etait_visible = not self.corps.isHidden()
        visible = self._ouverte and not self._repliee
        self.corps.setVisible(visible)
        for bouton in self.boutons.values():
            bouton.setVisible(not self._ouverte)
        self.titre.setText(f"Liaisons de {self._piece or 'cette pièce'}" if self._ouverte
                           else "Liaisons (facultatif)")
        remplacee = self.remplacee_par.fixes()
        if remplacee:
            etat = ("Déjà remplacée" if getattr(self, '_remplacante_en_base', False)
                    else "Sera remplacée")
        elif self.remplacee_par.refs():
            etat = "Sera remplacée"
        elif getattr(self, '_obsolete', False):
            etat = "Obsolète"
        else:
            etat = "Référence courante"
        self.centre_etat.setText(etat)
        self.centre_etat.setStyleSheet(StyleManager.ETAT_FRISE if etat == "Référence courante"
                                       else StyleManager.ETAT_FRISE_ANCIENNE)
        if visible != etait_visible:
            self.ouverture_changee.emit()

    # --- Clic droit : changer le type d'une liaison ---------------------------------------
    def actions_menu(self, famille: str, ref: str):
        """[(texte, action)] du clic droit sur une pastille."""
        champ = self.champs[famille]
        if ref not in champ.refs():
            if ref.startswith('+'):
                return []
            return [(f"Ouvrir {ref} dans le gestionnaire de pièces",
                     lambda: self.gestionnaire_demande.emit(ref))]
        actions = []
        for autre in FAMILLES:
            if autre == famille:
                continue
            if autre == REMPLACEE_PAR and (self.remplacee_par.refs() or self.remplacee_par.fixes()):
                continue                        # une seule remplaçante
            if self.champs[autre].lecture_seule:
                continue
            actions.append((f"Passer en « {_ZONES[autre][0]} »",
                            lambda a=autre: self.deplacer(famille, a, ref)))
        actions.append((f"Retirer {ref}", lambda: champ.remove_ref(ref)))
        return actions

    def deplacer(self, origine: str, cible: str, ref: str):
        self.champs[cible].add_refs([ref])
        if ref in self.champs[cible].refs() or ref in self.champs[cible].fixes():
            self.champs[origine].remove_ref(ref)

    def _menu(self, famille: str, ref: str, point):
        actions = self.actions_menu(famille, ref)
        if not actions:
            return
        # Changer de zone (ou ouvrir le gestionnaire), puis retirer, à part
        retirer = [a for a in actions if a[0] == f"Retirer {ref}"]
        ouvrir_menu(self, [[entree_copier(ref)],
                           [Entree(*a) for a in actions if a not in retirer],
                           [Entree(*a) for a in retirer]], point)


class FriseCarte(FriseLiaisons):
    """Frise compacte d'une carte (lot de fiches du site) : toujours ouverte, sans titre.
    La référence de la pièce et sa réf. associée sont AU CENTRE, et nulle part ailleurs
    sur la carte. Le contenu des colonnes est aligné en haut."""
    _PRECISIONS = False
    _HAUT_FLECHES = 40                          # en face des champs, sous le titre des zones

    def __init__(self, reference: QWidget, associee: QWidget, parent=None):
        self._elements_centre = (reference, associee)
        super().__init__(parent)

    def _construire(self):
        self._ouverte = True
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(0, 0, 0, 0)
        grille = QGridLayout()
        grille.setHorizontalSpacing(2)
        grille.setVerticalSpacing(1)
        self._poser_zones(grille)
        self.traits[EQUIVALENTES].setFixedHeight(9)
        disposition.addLayout(grille)

    def _centre(self) -> QFrame:
        centre = QFrame()
        centre.setObjectName('centreFrise')
        centre.setStyleSheet(StyleManager.CENTRE_FRISE)
        contenu = QVBoxLayout(centre)
        contenu.setContentsMargins(8, 5, 8, 5)
        contenu.setSpacing(3)
        for element in self._elements_centre:
            contenu.addWidget(element, 0, Qt.AlignHCenter)
        contenu.addStretch(1)
        return centre

    def definir_piece(self, reference: str, libelle: str = '', obsolete: bool = False):
        self._piece = reference

    def ouvrir(self, famille: str = ''):
        if famille:
            self.champs[famille].line_edit.setFocus()

    def _maj(self):
        self._colorer_zones()
