"""
Fenêtre d'import des FICHES DU SITE (une seule, ou un lot en cartes) : liaisons déjà en
base et contradictions, sur la frise de chaque fiche. Mixin d'`ImportDialog`.

Trois situations, toutes jugées sur les liens que l'import écrira vraiment
(`FicheAImporter.liens_a_ecrire`) :
- la FICHE contredit la base : la base est gardée (CDC fiches du site § 5.4). Simple
  information, la réf. est montrée avec un cadenas ;
- un AJOUT à la main contredit la base : l'import est bloqué ;
- deux fiches du lot se contredisent : l'import est bloqué. Une fiche décochée ne compte pas.
"""

from typing import Dict, List

import qtawesome as qta
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QLabel

from .frise_liaisons import EQUIVALENTES, REMPLACE, REMPLACEE_PAR
from .import_une_source import fixes_en_base
from .pieces_import import AlertesLiaisons
from .style_manager import StyleManager
from ..services.liaisons_import import conflits_avec_base

# Au-delà, les messages sont comptés : ils ne chassent pas les cartes
_MAX_ALERTES = 3


class LiaisonsFichesMixin:
    """Frise et contrôle des relations des fiches du site."""

    def _initialiser_liaisons_fiches(self):
        self._fiches_suivies: Dict[str, dict] = {}      # chemin -> éléments de la fiche
        self._defilement_fiches = None
        self._fiche_montree = None                      # chemin, cf. _montrer_fiche
        self._relecture_fiches = QTimer(self)
        self._relecture_fiches.setSingleShot(True)
        self._relecture_fiches.setInterval(80)
        self._relecture_fiches.timeout.connect(self._maj_liaisons_fiches)

    # --- Construction -----------------------------------------------------------------
    def _construire_alertes_fiches(self, disposition, defilement=None):
        self._defilement_fiches = defilement
        self.alertes_liaisons = AlertesLiaisons()
        self.alertes_liaisons.resolution.connect(self._resoudre_conflit_fiches)
        self.alertes_liaisons.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
        self.alertes_liaisons.fiche_demandee.connect(self._montrer_fiche)
        disposition.addWidget(self.alertes_liaisons)

    def _suivre_fiche(self, file, frise, champ_ref=None, importer=None, carte=None, ligne=None):
        """Remplit la frise d'une fiche et la contrôle désormais. `importer`, `carte` et
        `ligne` (où va le triangle d'alerte) : lot seulement."""
        fiche = file.fiche
        suivie = {'file': file, 'fiche': fiche, 'frise': frise, 'champ_ref': champ_ref,
                  'importer': importer, 'carte': carte, 'alerte': None,
                  # Réf. de la fiche montrées avec un cadenas : rien ne sera écrit pour elles
                  'retenues': {REMPLACE: [], REMPLACEE_PAR: []}}
        for famille, refs in ((REMPLACE, fiche.remplace()), (EQUIVALENTES, fiche.equivalentes()),
                              (REMPLACEE_PAR, fiche.remplacee_par())):
            frise.champs[famille].set_refs(refs)
            frise.champs[famille].definir_annotation(
                lambda ref, f=famille: self._note_en_base(suivie, f, ref))
        if ligne is not None:
            suivie['alerte'] = alerte = QLabel()
            alerte.setPixmap(qta.icon('fa5s.exclamation-triangle', color='#c0392b').pixmap(14, 14))
            alerte.setStyleSheet(StyleManager.CONTENU_SANS_CADRE.replace('QWidget', 'QLabel'))
            alerte.setToolTip("Cette fiche est dans une contradiction : voir l'alerte en bas.")
            politique = alerte.sizePolicy()
            politique.setRetainSizeWhenHidden(True)     # le libellé garde sa largeur
            alerte.setSizePolicy(politique)
            alerte.setVisible(False)
            ligne.insertWidget(1, alerte)
        self._fiches_suivies[file.path] = suivie
        frise.changed.connect(self._relecture_fiches.start)
        frise.gestionnaire_demande.connect(self._ouvrir_gestionnaire)
        if champ_ref is not None:
            champ_ref.textChanged.connect(self._relecture_fiches.start)
        if importer is not None:
            importer.toggled.connect(self._relecture_fiches.start)

    # --- Lecture ----------------------------------------------------------------------
    def _ref_suivie(self, suivie) -> str:
        """Référence que la pièce de la fiche aura vraiment (saisie, « ⇄ »)."""
        if suivie['champ_ref'] is not None:
            return suivie['champ_ref'].text().strip()
        file = suivie['file']
        return self._refs_inversees.get(file.path, file.suggested_reference) or ''

    def _note_en_base(self, suivie, famille, ref) -> str:
        base = self._lecteur_liaisons.liaisons(self._ref_suivie(suivie))
        connues = {REMPLACE: base.remplace, EQUIVALENTES: base.equivalentes,
                   REMPLACEE_PAR: [base.remplacee_par]}[famille]
        return "en base" if ref in connues else ''

    def _refs_du_champ(self, file, famille, champ) -> List[str]:
        """Réf. du champ, y compris celles de la fiche montrées avec un cadenas : les
        oublier déferait leurs paires, ou les ferait passer pour retirées."""
        suivie = self._fiches_suivies.get(file.path)
        refs = champ.refs()
        return refs + [r for r in (suivie['retenues'][famille] if suivie else ()) if r not in refs]

    # --- Contrôle ---------------------------------------------------------------------
    def _maj_liaisons_fiches(self):
        """Liaisons en base sur les frises, contradictions, cartes signalées."""
        if not self._fiches_suivies:
            return
        self._relecture_fiches.stop()
        ouvertes = [s['frise'].ouverte for s in self._fiches_suivies.values()]
        liens, infos = {}, []
        for chemin, suivie in self._fiches_suivies.items():
            ref = self._ref_suivie(suivie)
            suivie['frise'].blockSignals(True)
            desaccords = self._poser_liaisons_fiche(suivie, ref)
            suivie['frise'].blockSignals(False)
            importee = suivie['importer'] is None or suivie['importer'].isChecked()
            if ref and importee:
                infos += desaccords
                frise = suivie['frise']
                liens[chemin] = suivie['fiche'].liens_a_ecrire(ref, frise.remplace.refs(),
                                                               frise.remplacee_par.refs())
        conflits = conflits_avec_base(
            list(dict.fromkeys(lien for du_fichier in liens.values() for lien in du_fichier)),
            self._lecteur_liaisons.chaine)
        en_cause: Dict[str, set] = {}
        for conflit in conflits:
            refs = set(conflit.refs)
            for chemin, du_fichier in liens.items():
                touches = {r for lien in du_fichier if refs.issuperset(lien) for r in lien}
                if touches:
                    en_cause.setdefault(chemin, set()).update(touches)
                    if self._fiches_lot:
                        conflit.fiches.append((f"Voir la {self._nom_fiche(chemin)}", chemin))
            del conflit.fiches[_MAX_ALERTES:]
        for chemin, suivie in self._fiches_suivies.items():
            for famille, champ in suivie['frise'].champs.items():
                champ.actualiser(() if famille == EQUIVALENTES else en_cause.get(chemin, ()))
            if suivie['alerte'] is not None:
                suivie['alerte'].setVisible(chemin in en_cause)
        if self._fiche_montree is not None and self._fiche_montree not in en_cause:
            self._encadrer_fiche(None)              # sa contradiction est réglée
        self._conflits_liaisons = conflits
        change = self._afficher_alertes_fiches(conflits, infos)
        if not self._fiches_lot and (
                change or ouvertes != [s['frise'].ouverte for s in self._fiches_suivies.values()]):
            self._ajuster_hauteur_plus_tard()
        self._update_import_button()

    def _poser_liaisons_fiche(self, suivie, ref) -> List[str]:
        """Pastilles à cadenas d'une fiche : liaisons en base qu'elle ne cite pas, et réf.
        qu'elle cite sans que rien soit écrit. Rend ses désaccords avec la base."""
        base = self._lecteur_liaisons.liaisons(ref)
        frise, desaccords = suivie['frise'], []
        gardees = {REMPLACE: [], REMPLACEE_PAR: []}
        for rp in suivie['fiche'].rapprochement.remplacements:
            if rp.statut not in ('conflit', 'deja_present', 'confirme_par_chaine'):
                continue
            suite = self._lecteur_liaisons.chaine(rp.ancienne)
            if len(suite) < 2:
                continue
            if rp.sens == 'remplace':
                famille, cite, retenue = REMPLACE, rp.ancienne, rp.ancienne not in base.remplace
            else:
                famille, cite = REMPLACEE_PAR, rp.nouvelle
                retenue = base.remplacee_par not in (None, rp.nouvelle)
            # (retirée du champ à la main : elle n'y revient pas)
            if not retenue or (cite not in frise.champs[famille].refs_validees()
                               and cite not in suivie['retenues'][famille]):
                continue
            gardees[famille].append((cite, suite[1]))
            if rp.statut == 'conflit':
                qui = (f"{self._nom_fiche(suivie['file'].path).capitalize()} : le site"
                       if self._fiches_lot else "Le site")
                desaccords.append(
                    f"{qui} dit que {rp.ancienne} est remplacée par {rp.nouvelle}, la base dit "
                    f"{suite[1]}. La base est gardée, rien ne sera écrit pour ce remplacement.")
        for famille, retenues in gardees.items():
            refs, champ = [r for r, _ in retenues], frise.champs[famille]
            avant, suivie['retenues'][famille] = suivie['retenues'][famille], refs
            for r in refs:
                champ.remove_ref(r)
            liberees = [r for r in avant if r not in refs]
            if liberees:
                champ.definir_fixes([])         # une réf. fixée ferait ignorer l'ajout
                champ.add_refs(liberees)
        fixes = fixes_en_base(base)
        # Celles de la fiche d'abord : la frise résume les suivantes au-delà de huit
        fixes[REMPLACE] = [
            (r, f"base : {n}", f"En base, {r} est remplacée par {n} : l'import ne la modifie pas")
            for r, n in gardees[REMPLACE]] + fixes[REMPLACE]
        if self._fiches_lot:                    # (fiche seule : son panneau s'en charge)
            frise.definir_piece(ref)
        frise.definir_fixes(fixes, en_base=bool(base.remplacee_par))
        return desaccords

    def _nom_fiche(self, chemin) -> str:
        numero = self._fiches_suivies[chemin]['fiche'].id_product
        return f"fiche {numero}" if numero else "fiche du site"

    def _afficher_alertes_fiches(self, conflits, infos) -> bool:
        autres = []
        if len(conflits) > _MAX_ALERTES:
            autres.append("Autres contradictions à régler ensuite : "
                          f"{len(conflits) - _MAX_ALERTES}.")
        if len(infos) > _MAX_ALERTES:
            autres.append("Autres fiches en désaccord avec la base, qui est gardée : "
                          f"{len(infos) - _MAX_ALERTES} (pastilles à cadenas « base : … »).")
        return self.alertes_liaisons.definir(conflits[:_MAX_ALERTES],
                                             infos[:_MAX_ALERTES] + autres)

    # --- Actions ----------------------------------------------------------------------
    def _resoudre_conflit_fiches(self, liens):
        """Bouton « Garder … » : retire les liens écartés des fiches qui les déclarent."""
        for suivie in self._fiches_suivies.values():
            ref, frise = self._ref_suivie(suivie), suivie['frise']
            a_ecrire = suivie['fiche'].liens_a_ecrire(ref, frise.remplace.refs(),
                                                      frise.remplacee_par.refs())
            for ancienne, nouvelle in set(liens) & set(a_ecrire):
                frise.remplace.remove_ref(ancienne)
                frise.remplacee_par.remove_ref(nouvelle)
        self._maj_liaisons_fiches()

    def _montrer_fiche(self, chemin):
        """« Voir la fiche … » : sa carte vient en haut de la liste et s'encadre. Le cadre
        est nécessaire : déjà visible, ou en fin de liste, la carte ne bouge pas."""
        suivie = self._fiches_suivies.get(chemin)
        if suivie is None or self._defilement_fiches is None:
            return
        self._encadrer_fiche(chemin)
        suivie['frise'].remplace.line_edit.setFocus(Qt.OtherFocusReason)
        # Après le curseur, qui fait défiler la liste au plus juste
        self._defilement_fiches.verticalScrollBar().setValue(suivie['carte'].y() - 10)

    def _encadrer_fiche(self, chemin):
        """Encadre la carte montrée, une seule à la fois ; None : aucune."""
        ancienne = self._fiches_suivies.get(self._fiche_montree)
        if ancienne is not None:
            ancienne['carte'].setStyleSheet(ancienne['style_carte'])
        self._fiche_montree = chemin
        if chemin is not None:
            suivie = self._fiches_suivies[chemin]
            suivie['style_carte'] = suivie['carte'].styleSheet()
            suivie['carte'].setStyleSheet(suivie['style_carte'] + StyleManager.CARTE_FICHE_MONTREE)

    def _relire_fiches(self):
        """Gestionnaire de pièces fermé : la base a pu changer."""
        for suivie in self._fiches_suivies.values():
            suivie['fiche'].relire_remplacements(self._lecteur_liaisons.chaine)
        self._maj_liaisons_fiches()

    def _preparer_fiches(self) -> bool:
        """Avant la collecte. False : contradiction affichée, l'import ne part pas."""
        self._maj_liaisons_fiches()
        return not (self._fiches_suivies and self._conflits_liaisons)
