"""
Fenêtre d'import d'UNE source (collage, PDF, CSV, fiche du site) : ses pièces et leurs
liaisons. Mixin d'`ImportDialog` ; l'import de plusieurs fichiers garde ses cartes et
sa zone de relations (import_relations_panel.py).

Une pièce au départ, d'autres au fil de « Ajouter une pièce » : toutes sont associées
aux mêmes appareils, chacune avec son panneau. La pièce « principale » est celle que la
configuration porte dans `individual_references` ; les autres vont dans
`pieces_supplementaires`. Les attributs historiques de la fenêtre (`champ_associee`,
`succ_replaces_input`…) désignent toujours les champs de la principale.
"""

from typing import List, Optional

from PyQt5.QtCore import QStringListModel, Qt, QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (QCompleter, QGroupBox, QLabel, QShortcut, QVBoxLayout)

from .champ_reference_associee import ChampReferenceAssociee
from .frise_liaisons import EQUIVALENTES, REMPLACE, REMPLACEE_PAR
from .pieces_import import AlertesLiaisons, BarrePieces, PanneauPiece, bouton_ajouter_piece
from .style_manager import StyleManager
from ..core.import_manager import FileType, ImportConfiguration
from ..core.logger import app_logger
from ..services.liaisons_import import LecteurLiaisons, controler
from src.utils.pluriel import accorder

# Mêmes raccourcis que les cartes du gestionnaire de pièces
_RACCOURCIS = {EQUIVALENTES: 'Ctrl+1', REMPLACE: 'Ctrl+2', REMPLACEE_PAR: 'Ctrl+3'}


def fixes_en_base(base) -> dict:
    """Pastilles en lecture seule de la frise pour des `LiaisonsBase`."""
    infobulle = "Déjà en base : l'import ne la modifie pas"
    return {REMPLACE: [(r, "en base", infobulle) for r in base.remplace],
            REMPLACEE_PAR: ([(base.remplacee_par, "en base", infobulle)]
                            if base.remplacee_par else []),
            EQUIVALENTES: [(r, "en base", infobulle) for r in base.equivalentes]}


class PiecesUneSourceMixin:
    """Pièces d'un import à une seule source."""

    # --- Construction -----------------------------------------------------------------
    def _initialiser_pieces(self):
        self._pieces: List[PanneauPiece] = []
        self._piece_principale: Optional[PanneauPiece] = None
        self._piece_active: Optional[PanneauPiece] = None
        self._conflits_liaisons = []
        self._retrait = None                    # (rang, panneau) de la dernière pièce retirée
        self._maj_en_cours = False
        self._modele_refs: Optional[QStringListModel] = None
        self._refs_modele = set()
        self._lecteur_liaisons = LecteurLiaisons(getattr(self.import_manager, 'db_manager', None))

    def _construire_pieces(self, layout):
        """Section « Référence de pièce » : liste des pièces, panneau de la pièce
        choisie, collage du fournisseur, alertes."""
        file = self.import_config.files[0]
        groupe = QGroupBox("Référence de pièce")
        contenu = QVBoxLayout(groupe)
        contenu.setSpacing(8)
        self.barre_pieces = BarrePieces()
        self.barre_pieces.selectionnee.connect(lambda i: self._montrer_piece(self._pieces[i]))
        self.barre_pieces.retiree.connect(lambda i: self._retirer_piece(self._pieces[i]))
        self.barre_pieces.ajout_demande.connect(self._ajouter_piece)
        self.barre_pieces.setVisible(False)
        contenu.addWidget(self.barre_pieces)

        self._pile_pieces = QVBoxLayout()
        self._pile_pieces.setContentsMargins(0, 0, 0, 0)
        contenu.addLayout(self._pile_pieces)
        principale = self._panneau_principal(file)
        self._pieces.append(principale)
        self._pile_pieces.addWidget(principale)
        self._designer_principale(principale)
        self.individual_desc_fields.append(principale.champ_libelle)

        if self._fiche is not None:
            # Relations de la fiche : retirer une référence ne l'écrit pas (une
            # équivalente retirée est écartée), en ajouter une l'écrit
            principale.definir_info("Relations lues sur la fiche. Retirez une référence "
                                    "erronée, ajoutez-en une au besoin.")
            self._suivre_fiche(file, principale.frise, principale.champ_ref)
            contenu.addWidget(self.liste_paires)
            self._construire_alertes_fiches(contenu)
        elif file.relations_source:
            # Relations proposées par la source (Agora) : simples propositions
            proposees = file.relations_source
            principale.definir_info(proposees.get('info') or '')
            principale.frise.remplace.set_refs(proposees.get('remplace') or [])
            principale.frise.remplacee_par.set_refs(proposees.get('remplacee_par') or [])
            principale.frise.equivalentes.set_refs(proposees.get('equivalentes') or [])

        if self._fiche is None:
            # Bloc du fournisseur collé : s'applique à la pièce affichée. Son bouton
            # suit la ligne de titre de la frise, le panneau s'ouvre dessous.
            self._construire_collage_bloc(contenu)
            self._message_retrait = QLabel()
            self._message_retrait.setStyleSheet(StyleManager.AVIS_NEUTRE)
            self._message_retrait.linkActivated.connect(self._annuler_retrait)
            self._message_retrait.setVisible(False)
            contenu.addWidget(self._message_retrait)
            self.controle_associees = QLabel("")
            self.controle_associees.setWordWrap(True)
            self.controle_associees.setTextFormat(Qt.RichText)
            self.controle_associees.linkActivated.connect(self._aller_a_la_carte_a_completer)
            self.controle_associees.setVisible(False)
            contenu.addWidget(self.controle_associees)
            self.alertes_liaisons = AlertesLiaisons()
            self.alertes_liaisons.resolution.connect(self._resoudre_conflit)
            self.alertes_liaisons.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
            contenu.addWidget(self.alertes_liaisons)
            self.bouton_ajouter_piece = bouton_ajouter_piece()
            self.bouton_ajouter_piece.clicked.connect(lambda: self._ajouter_piece())
            contenu.addWidget(self.bouton_ajouter_piece, 0, Qt.AlignLeft)
            self._relecture = QTimer(self)
            self._relecture.setSingleShot(True)
            self._relecture.setInterval(250)
            self._relecture.timeout.connect(self._maj_pieces)
        for famille, touche in _RACCOURCIS.items():
            QShortcut(QKeySequence(touche), self,
                      activated=lambda f=famille: self._piece_active.frise.ouvrir(f))
        self._brancher_piece(principale)
        layout.addWidget(groupe)
        self._montrer_piece(principale, curseur=False)

    def _panneau_principal(self, file) -> PanneauPiece:
        """Pièce de départ : saisie (collage, fiche sans code produit) ou donnée par le
        nom du fichier / la fiche."""
        editable = file.type == FileType.CLIPBOARD or (
            file.type == FileType.FICHE_SITE and not file.suggested_reference)
        # Fiche du site : son libellé tient déjà compte de la base (il peut la corriger)
        fiche = file.type == FileType.FICHE_SITE
        panneau = PanneauPiece(
            file.suggested_reference or '', editable,
            lire_second=self._lire_second_libelle(),
            lire_libelle=None if fiche else self._lire_libelle(),
            libelle_propose=(file.suggested_label or ''
                             if fiche or file.type == FileType.CLIPBOARD else ''))
        panneau.poser_associee(ChampReferenceAssociee(
            self._memoire_associee(),
            proposee=(self._fiche.reference_associee() if self._fiche is not None
                      else (file.relations_source or {}).get('associee', '')),
            inversion=self._inversion(file, panneau.champ_ref, panneau.etiquette_ref),
            garde_la_piece=not editable and file.type != FileType.FICHE_SITE))
        return panneau

    def _designer_principale(self, panneau: PanneauPiece):
        """`panneau` devient la pièce portée par `individual_references`."""
        file = self.import_config.files[0]
        ancienne = self._piece_principale
        if ancienne is not None:
            for champ in (ancienne.champ_ref, ancienne.champ_libelle):
                if champ is not None:
                    champ.setObjectName('')
        self._piece_principale = panneau
        if panneau.champ_ref is not None:
            panneau.champ_ref.setObjectName(f"ref_input_{file.path}")
        else:
            panneau.etiquette_ref.setObjectName(f"ref_display_{file.path}")
        panneau.champ_libelle.setObjectName(f"desc_{file.path}")
        self.champ_associee = panneau.champ_associee
        self._champs_associes = [(file, panneau.champ_associee)]
        self._obsolete_checkbox = panneau.case_obsolete
        self.succ_replaces_input = panneau.frise.remplace
        self.succ_replaced_by_input = panneau.frise.remplacee_par
        self.equiv_input = panneau.frise.equivalentes

    def _brancher_piece(self, panneau: PanneauPiece):
        frise = panneau.frise
        frise.ouverture_changee.connect(self._ajuster_hauteur_plus_tard)
        panneau.second_libelle.ouverture_changee.connect(self._ajuster_hauteur_plus_tard)
        if self._fiche is not None:
            return                      # la fiche a ses propres contrôles et états
        frise.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
        frise.changed.connect(self._maj_pieces)
        panneau.changed.connect(self._relecture.start)
        panneau.references_collees.connect(
            lambda refs: [self._ajouter_piece(r, afficher=False) for r in refs])
        for champ in frise.champs.values():
            champ.definir_annotation(self._annotation)
            champ.changed.connect(self._maj_controle_associees)
        panneau.champ_associee.champ.changed.connect(self._maj_controle_associees)
        self._poser_completion(panneau)

    # --- Ajout, choix, retrait ------------------------------------------------------------
    def _ajouter_piece(self, reference: str = '', afficher: bool = True) -> PanneauPiece:
        panneau = PanneauPiece(reference or '', editable=True,
                               lire_second=self._lire_second_libelle(),
                               lire_libelle=self._lire_libelle())
        panneau.poser_associee(ChampReferenceAssociee(
            self._memoire_associee(),
            inversion=lambda nouvelle, _ancienne: panneau.champ_ref.setText(nouvelle)))
        self._pieces.append(panneau)
        panneau.setVisible(False)
        self._pile_pieces.addWidget(panneau)
        self._brancher_piece(panneau)
        if afficher:
            self._montrer_piece(panneau)
        else:
            self._maj_pieces()
        return panneau

    def _montrer_piece(self, panneau: PanneauPiece, curseur: bool = True):
        """Affiche le panneau d'une pièce ; les saisies des autres sont gardées."""
        if self._fiche is None and self.bouton_coller_bloc.isChecked():
            self.bouton_coller_bloc.setChecked(False)       # collage commencé pour une autre
        for autre in self._pieces:
            autre.setVisible(autre is panneau)
        self._piece_active = panneau
        if self._fiche is None:
            panneau.frise.entete.addWidget(self.bouton_coller_bloc)
            self._maj_pieces()
        if curseur and panneau.champ_ref is not None:
            panneau.champ_ref.setFocus()
        self._ajuster_hauteur_plus_tard()

    def _retirable(self, panneau: PanneauPiece) -> bool:
        """Une pièce au moins ; celle d'un fichier vient de son nom, elle reste."""
        return len(self._pieces) > 1 and panneau.champ_ref is not None

    def _retirer_piece(self, panneau: PanneauPiece):
        if not self._retirable(panneau):
            return
        self._oublier_retrait()
        rang = self._pieces.index(panneau)
        self._pieces.remove(panneau)
        panneau.setVisible(False)
        if not panneau.vide():
            self._retrait = (rang, panneau)
            self._message_retrait.setText(
                f"{panneau.reference() or 'Pièce sans référence'} retirée de l'import. "
                "<a href='annuler'>Annuler</a>")
            self._message_retrait.setVisible(True)
        if panneau is self._piece_principale:
            self._designer_principale(self._pieces[0])
        suivante = (self._pieces[min(rang, len(self._pieces) - 1)]
                    if panneau is self._piece_active else self._piece_active)
        self._montrer_piece(suivante, curseur=False)
        self._maj_controle_associees()

    def _annuler_retrait(self, *_):
        if self._retrait is None:
            return
        rang, panneau = self._retrait
        self._retrait = None
        self._message_retrait.setVisible(False)
        self._pieces.insert(rang, panneau)
        self._montrer_piece(panneau, curseur=False)
        self._maj_controle_associees()

    def _oublier_retrait(self):
        if self._retrait is not None:
            self._retrait[1].deleteLater()
            self._retrait = None
        self._message_retrait.setVisible(False)

    # --- Autocomplétion --------------------------------------------------------------------
    def _charger_completion(self):
        """Références de la base, dans UN modèle partagé par tous les champs."""
        db = getattr(self.import_manager, 'db_manager', None)
        if not self._pieces or db is None:
            return
        try:
            refs = [r[0] for r in db.lister_refs_pieces() or []]
        except Exception as e:
            app_logger.warning(f"Autocomplétion succession non disponible : {e}")
            return
        self._refs_modele = set(refs)
        self._modele_refs = QStringListModel(refs, self)    # rattaché : piège GC du QCompleter
        for panneau in self._pieces:
            self._poser_completion(panneau)

    def _poser_completion(self, panneau: PanneauPiece):
        if self._modele_refs is None:
            return
        champs = list(panneau.frise.champs.values())
        if panneau.champ_ref is not None and self._fiche is None:
            champs.append(panneau.champ_ref)
        for champ in champs:
            completer = QCompleter(self._modele_refs, champ)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setFilterMode(Qt.MatchContains)
            champ.setCompleter(completer)

    # --- Suivi des liaisons ------------------------------------------------------------------
    def _annotation(self, ref: str) -> str:
        if any(p.reference() == ref for p in self._pieces):
            return "pièce de l'import"
        return '' if self._lecteur_liaisons.existe(ref) else "à créer"

    def _maj_pieces(self):
        """Pastilles en lecture seule, contradictions, liste des pièces et résumé."""
        if self._fiche is not None or self._maj_en_cours or not self._pieces:
            return
        self._maj_en_cours = True
        try:
            pieces = [p.piece() for p in self._pieces]
            for panneau in self._pieces:
                self._poser_fixes(panneau, pieces)
            self._conflits_liaisons, infos = controler(
                pieces, self._lecteur_liaisons.chaine, self._lecteur_liaisons.liaisons)
            en_conflit = {r for c in self._conflits_liaisons for r in c.refs}
            for panneau in self._pieces:
                for famille, champ in panneau.frise.champs.items():
                    champ.actualiser(() if famille == EQUIVALENTES else en_conflit)
            self._completer_modele(pieces)
            plusieurs = len(self._pieces) > 1
            self.barre_pieces.definir(
                [{'ref': p.reference, 'liaisons': panneau.frise.nombre(),
                  'conflit': bool(en_conflit & {p.reference, *p.remplace}),
                  'retirable': self._retirable(panneau)}
                 for p, panneau in zip(pieces, self._pieces)],
                self._pieces.index(self._piece_active))
            self.barre_pieces.setVisible(plusieurs)
            self.bouton_ajouter_piece.setVisible(not plusieurs)
            if self.alertes_liaisons.definir(self._conflits_liaisons, infos):
                self._ajuster_hauteur_plus_tard()
            self._maj_resume_pieces()
            self._update_import_button()
        finally:
            self._maj_en_cours = False

    def _poser_fixes(self, panneau: PanneauPiece, pieces):
        """Liaisons de la pièce qui ne se modifient pas ici : celles de la base, et
        celles déclarées depuis une autre pièce de l'import."""
        ref = panneau.reference()
        base = self._lecteur_liaisons.liaisons(ref)
        fixes = fixes_en_base(base)

        def croiser(famille, autre):
            if all(f[0] != autre for f in fixes[famille]):
                fixes[famille].append((autre, "pièce de l'import",
                                       f"Liaison déclarée depuis {autre}"))
        for p in pieces:
            if not ref or not p.reference or p.reference == ref:
                continue
            if p.remplacee_par == ref:
                croiser(REMPLACE, p.reference)
            if ref in p.remplace and not fixes[REMPLACEE_PAR]:
                croiser(REMPLACEE_PAR, p.reference)
            if ref in p.equivalentes:
                croiser(EQUIVALENTES, p.reference)
        panneau.frise.definir_fixes(fixes, en_base=bool(base.remplacee_par))

    def _completer_modele(self, pieces):
        """Les pièces de l'import sont proposées par l'autocomplétion des autres."""
        if self._modele_refs is None or len(pieces) < 2:
            return
        for p in pieces:
            if p.reference and p.reference not in self._refs_modele:
                self._refs_modele.add(p.reference)
                self._modele_refs.insertRow(0)
                self._modele_refs.setData(self._modele_refs.index(0), p.reference)

    def _maj_resume_pieces(self):
        label = getattr(self, 'resume_pieces', None)
        if label is None:
            return
        nommees = {p.reference() for p in self._pieces if p.reference()}
        liaisons = sum(p.frise.nombre() for p in self._pieces)
        morceaux = []
        if len(self._pieces) > 1:
            morceaux.append(accorder(len(nommees), "pièce associée aux appareils",
                                     "pièces associées aux appareils"))
        if liaisons:
            morceaux.append(accorder(liaisons, "liaison à ajouter", "liaisons à ajouter"))
        label.setText(" · ".join(morceaux))

    def _resoudre_conflit(self, liens):
        """Bouton « Garder … » d'une contradiction : retire les liens écartés."""
        for ancienne, nouvelle in liens:
            for panneau in self._pieces:
                if panneau.reference() == nouvelle:
                    panneau.frise.remplace.remove_ref(ancienne)
                if panneau.reference() == ancienne:
                    panneau.frise.remplacee_par.remove_ref(nouvelle)
        self._maj_pieces()

    def _ouvrir_gestionnaire(self, ref: str):
        """Gestionnaire de pièces sur `ref`, par-dessus l'import qui reste ouvert ; à sa
        fermeture, les liaisons « en base » sont relues."""
        fenetre = getattr(self.import_manager, 'main_window', None)
        service = getattr(fenetre, 'piece_management_service', None)
        if service is None or not ref:
            return

        def relire():
            self._lecteur_liaisons.oublier()
            self._maj_pieces()
            self._maj_liaisons_lot()
            self._relire_fiches()
            self.raise_()
            self.activateWindow()
        service.ouvrir_par_dessus(ref, relire)

    # --- Hauteur -------------------------------------------------------------------------------
    def _ajuster_hauteur_plus_tard(self):
        """Au tour suivant de la boucle : les mises en page imbriquées ne sont
        recalculées qu'à la réception de leur LayoutRequest."""
        if self._data_loaded:
            QTimer.singleShot(0, self._ajuster_hauteur_fichier_unique)

    # --- Collecte ---------------------------------------------------------------------------------
    def _preparer_pieces(self) -> bool:
        """Avant la collecte. False : contradiction affichée, l'import ne part pas."""
        if self._fiche is not None or not self._pieces:
            return True
        self._relecture.stop()
        self._maj_pieces()
        if self._conflits_liaisons:
            return False
        if not self._piece_principale.reference():
            # Première ligne laissée vide : une autre porte l'import
            nommee = next((p for p in self._pieces if p.reference()), None)
            if nommee is not None:
                self._designer_principale(nommee)
        return True

    def _pieces_secondaires(self) -> List[PanneauPiece]:
        """Pièces ajoutées qui ont une référence (la principale à part)."""
        return [p for p in self._pieces if p is not self._piece_principale and p.reference()]

    def _collecter_pieces_supplementaires(self, config: ImportConfiguration):
        secondaires = self._pieces_secondaires()
        config.pieces_supplementaires = [p.piece() for p in secondaires] or None
        config.obsolete_refs += [p.reference() for p in secondaires if p.case_obsolete.isChecked()]
