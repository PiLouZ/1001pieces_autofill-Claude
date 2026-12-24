"""
Fenêtre d'import de PLUSIEURS fichiers : bascule « Groupes / Pièce choisie » de la
colonne des relations. Mixin d'`ImportDialog`.

« Groupes » est la zone des lignées et groupes d'équivalence, où tout se déclare.
« Pièce choisie » montre la frise de la carte choisie : anciennes et équivalentes en
lecture seule, avec leur provenance (lignée, groupe, base). Seule sa remplaçante directe
s'y saisit : c'est le champ « Remplacée par » de la carte, masqué des cartes pendant ce
temps. La carte reste la source, il n'y a jamais deux champs pour la même donnée.
"""

from typing import Dict

import qtawesome as qta
from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtWidgets import (QButtonGroup, QLabel, QLineEdit, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)

from .frise_liaisons import EQUIVALENTES, REMPLACE, FriseLiaisons
from .import_une_source import fixes_en_base
from .pieces_import import AlertesLiaisons
from .ref_chips_input import RefChipsInput
from .style_manager import StyleManager
from ..services.import_relations import (KIND_SUCCESSION, raccords_lignee,
                                         remplacantes_des_cartes, successions_prevues)
from ..services.liaisons_import import conflits_avec_base, liaisons_du_lot

# Au-delà, les contradictions sont comptées : les alertes ne chassent pas la zone
_MAX_ALERTES = 3


class LiaisonsLotMixin:
    """Frise de la carte choisie et contrôle des relations du lot contre la base."""

    def _initialiser_liaisons_lot(self):
        self._cartes_lot: Dict[str, dict] = {}      # chemin -> éléments de la carte
        self._carte_choisie = None                  # chemin
        self._vue_piece = None                      # None : pas de zone de relations
        self._relecture_lot = QTimer(self)
        self._relecture_lot.setSingleShot(True)
        self._relecture_lot.setInterval(80)
        self._relecture_lot.timeout.connect(self._maj_liaisons_lot)

    # --- Construction -----------------------------------------------------------------
    def _construire_bascule_relations(self, rel_layout):
        """Boutons de bascule (sur la ligne de « Coller… »), vue de la pièce, alertes."""
        self.bouton_vue_groupes = QPushButton("Groupes")
        self.bouton_vue_piece = QPushButton("Pièce choisie")
        self.bouton_vue_piece.setToolTip("Toutes les liaisons d'une pièce, y compris celles déjà "
                                         "en base. Cliquez sur une carte à gauche pour la choisir.")
        self._bascule_relations = QButtonGroup(self)
        for rang, bouton in enumerate((self.bouton_vue_groupes, self.bouton_vue_piece)):
            bouton.setCheckable(True)
            bouton.setAutoDefault(False)
            bouton.setCursor(Qt.PointingHandCursor)
            bouton.setStyleSheet(StyleManager.ONGLET_PIECE)
            self._bascule_relations.addButton(bouton)
            self._tete_relations.insertWidget(rang, bouton)
        self.bouton_vue_groupes.setChecked(True)
        self.bouton_vue_piece.toggled.connect(self._changer_vue_relations)

        self._vue_piece = QWidget()
        self._vue_piece.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        contenu = QVBoxLayout(self._vue_piece)
        contenu.setContentsMargins(0, 0, 0, 0)
        self.frise_lot = FriseLiaisons()
        self.frise_lot.consulter(REMPLACE, EQUIVALENTES)
        self.frise_lot.changed.connect(self._reporter_remplacante)
        self.frise_lot.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
        self.frise_lot.remplacee_par.pastille_double_cliquee.connect(
            lambda ref: self._remplacante_comme_courante(
                self._cartes_lot[self._carte_choisie]['file'], ref))
        contenu.addWidget(self.frise_lot)
        aide = QLabel("Les anciennes références et les équivalentes se modifient dans "
                      "<a href='groupes'>Groupes</a>.")
        aide.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        aide.linkActivated.connect(lambda _: self.bouton_vue_groupes.setChecked(True))
        contenu.addWidget(aide)
        contenu.addStretch(1)
        self._vue_piece.setVisible(False)
        rel_layout.addWidget(self._vue_piece)

        self.alertes_liaisons = AlertesLiaisons()
        self.alertes_liaisons.resolution.connect(self._resoudre_conflit_lot)
        self.alertes_liaisons.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
        rel_layout.addWidget(self.alertes_liaisons)
        # Contradictions : dans les alertes ci-dessus, pas une 2ᵉ fois sous le récap
        self._relations_groups_zone.conflits_signales_ailleurs = True
        self._relations_groups_zone.changed.connect(self._relecture_lot.start)

    def _enregistrer_carte_lot(self, file, carte: QWidget, ligne_ref, libelle: QLineEdit, obsolete):
        """Rend la carte d'un fichier choisissable (appelé après `_ligne_remplacee_par`)."""
        if self._vue_piece is None:
            return
        alerte = QLabel()
        alerte.setPixmap(qta.icon('fa5s.exclamation-triangle', color='#c0392b').pixmap(14, 14))
        alerte.setStyleSheet(StyleManager.CONTENU_SANS_CADRE.replace('QWidget', 'QLabel'))
        alerte.setToolTip("Cette pièce est dans une contradiction : voir l'alerte à droite.")
        alerte.setVisible(False)
        # Après la réf. et sa jumelle, dans la place du nom de fichier : rien ne bouge
        ligne_ref.insertWidget(ligne_ref.count() - 1, alerte)
        chips, _ = self._remplacee_par_inputs[-1]
        self._cartes_lot[file.path] = {
            'file': file, 'carte': carte, 'alerte': alerte, 'libelle': libelle,
            'obsolete': obsolete, 'remplacante': chips, 'etiquette': self._etiquette_remplacee_par,
            'style': carte.styleSheet()}
        carte.setObjectName('carteLot')
        carte.setToolTip("Cliquez pour voir toutes les liaisons de cette pièce")
        libelle.textChanged.connect(self._relecture_lot.start)
        for widget in (carte, *carte.findChildren(QLineEdit)):
            widget.setProperty('chemin', file.path)
            widget.installEventFilter(self)

    def eventFilter(self, objet, event):
        """Clic sur une carte : sa frise s'affiche. Écrire dans un de ses champs la
        choisit aussi, sans quitter la vue en cours."""
        if event.type() == QEvent.MouseButtonPress and objet.objectName() == 'carteLot':
            sous = objet.childAt(event.pos())
            while sous is not None and sous is not objet and not isinstance(sous, RefChipsInput):
                sous = sous.parentWidget()
            self._choisir_carte(objet.property('chemin'))
            if not isinstance(sous, RefChipsInput) and not self.bouton_coller_bloc.isChecked():
                self.bouton_vue_piece.setChecked(True)
        elif event.type() == QEvent.FocusIn and isinstance(objet, QLineEdit):
            self._choisir_carte(objet.property('chemin'))
        return super().eventFilter(objet, event)

    # --- Choix et bascule ---------------------------------------------------------------
    def _choisir_carte(self, chemin):
        if chemin not in self._cartes_lot or chemin == self._carte_choisie:
            return
        self._valider_frappe_frise()
        self._carte_choisie = chemin
        self._maj_liaisons_lot()

    def _changer_vue_relations(self, *_):
        self._valider_frappe_frise()
        self._maj_liaisons_lot()
        self._maj_visibilite_relations()

    def _maj_visibilite_relations(self):
        """Une seule vue à la fois, aucune pendant le collage d'un bloc fournisseur."""
        collage = self.bouton_coller_bloc.isChecked()
        en_piece = self._vue_piece is not None and self.bouton_vue_piece.isChecked()
        self._relations_groups_zone.setVisible(not collage and not en_piece)
        if self._vue_piece is None:
            return
        self._vue_piece.setVisible(not collage and en_piece)
        for carte in self._cartes_lot.values():
            carte['etiquette'].setVisible(not en_piece)
            carte['remplacante'].setVisible(not en_piece)
        self._marquer_carte_choisie()

    def _marquer_carte_choisie(self):
        en_piece = self.bouton_vue_piece.isChecked()
        for chemin, carte in self._cartes_lot.items():
            style = carte['style']
            if en_piece and chemin == self._carte_choisie:
                style += StyleManager.CARTE_LOT_CHOISIE
            if carte['carte'].styleSheet() != style:
                carte['carte'].setStyleSheet(style)

    # --- Contenu --------------------------------------------------------------------------
    def _ref_carte_lot(self, carte) -> str:
        return (self._ref_du_fichier(carte['file'], self.auto_file_references_checkbox.isChecked())
                or '').strip()

    def _valider_frappe_frise(self):
        """Remplaçante tapée dans la frise sans Entrée ni Espace : prise en compte."""
        if self._vue_piece is None:
            return
        champ = self.frise_lot.remplacee_par
        frappe = champ.line_edit.text().strip()
        if frappe:
            champ.line_edit.clear()
            champ.add_refs(frappe)

    def _reporter_remplacante(self):
        """Remplaçante changée dans la frise : écrite dans le champ de la carte."""
        carte = self._cartes_lot.get(self._carte_choisie)
        if carte is None:
            return
        saisies, champ = self.frise_lot.remplacee_par.refs_validees(), carte['remplacante']
        if saisies == champ.refs():
            return
        for ref in champ.refs():
            champ.remove_ref(ref)
        champ.add_refs(saisies)

    def _maj_liaisons_lot(self):
        """Contradictions (lot et base), cartes signalées, frise de la carte choisie."""
        if self._vue_piece is None or not self._cartes_lot:
            return
        self._relecture_lot.stop()
        zone = self._relations_groups_zone
        cartes = zone.cartes()
        self._conflits_liaisons = conflits_avec_base(
            successions_prevues(zone.groups(), cartes), self._lecteur_liaisons.chaine)
        reste = len(self._conflits_liaisons) - _MAX_ALERTES
        self.alertes_liaisons.definir(
            self._conflits_liaisons[:_MAX_ALERTES],
            [f"Autres contradictions à régler ensuite : {reste}."] if reste > 0 else [])
        en_conflit = {r for c in self._conflits_liaisons for r in c.refs}
        for carte in self._cartes_lot.values():
            carte['alerte'].setVisible(self._ref_carte_lot(carte) in en_conflit)
        if self._carte_choisie is None:
            self._carte_choisie = next(iter(self._cartes_lot))
        self._remplir_frise_lot(cartes, en_conflit)
        self._marquer_carte_choisie()
        self._update_import_button()

    def _remplir_frise_lot(self, cartes, en_conflit):
        carte = self._cartes_lot[self._carte_choisie]
        ref = self._ref_carte_lot(carte)
        self.bouton_vue_piece.setText(f"Pièce choisie : {ref}" if ref else "Pièce choisie")
        frise, champ = self.frise_lot, self.frise_lot.remplacee_par
        saisies = carte['remplacante'].refs()
        frise.blockSignals(True)
        if champ.refs_validees() != saisies:
            champ.definir_fixes([])                 # une réf. fixée ferait ignorer la saisie
            champ.set_refs(saisies)
        frise.definir_piece(ref, carte['libelle'].text().strip(), carte['obsolete'].isChecked())
        base = self._lecteur_liaisons.liaisons(ref)
        fixes = fixes_en_base(base)
        nommes = [(b.nom(), b.to_group()) for b in self._relations_groups_zone.all_boxes()]
        for famille, liens in liaisons_du_lot(ref, nommes, cartes).items():
            deja = {f[0] for f in fixes[famille]}
            # Déclarées ici d'abord, celles de la base ensuite
            fixes[famille] = [(r, source, f"Déclarée dans cet import ({source})")
                              for r, source in liens if r not in deja] + fixes[famille]
        frise.definir_fixes(fixes, en_base=bool(base.remplacee_par))
        champ.actualiser(en_conflit)
        frise.blockSignals(False)

    # --- Contradictions ---------------------------------------------------------------------
    def _resoudre_conflit_lot(self, liens):
        """Bouton « Garder … » : retire les liens écartés des cartes et des lignées."""
        zone = self._relations_groups_zone
        remplacantes = remplacantes_des_cartes(zone.cartes())
        for ancienne, nouvelle in liens:
            for boite in zone.all_boxes():
                groupe = boite.to_group()
                if groupe.kind != KIND_SUCCESSION or groupe.courante != nouvelle:
                    continue
                raccords = raccords_lignee(groupe, remplacantes)
                zone.retirer_refs(boite, [m for m in groupe.members
                                          if raccords.get(m, m) == ancienne])
            for carte in self._cartes_lot.values():
                if self._ref_carte_lot(carte) == ancienne:
                    carte['remplacante'].remove_ref(nouvelle)
        self._maj_liaisons_lot()
