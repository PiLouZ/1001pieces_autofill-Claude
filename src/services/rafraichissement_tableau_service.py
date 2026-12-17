"""
Rafraîchissement du tableau de la fenêtre principale.

Deux usages :
- `recharger(raison)` : après une écriture faite depuis la fenêtre principale
  (pièce ajoutée ou retirée d'appareils) ou à la fermeture du gestionnaire de
  pièces. Caches vidés puis tableau relu avec la recherche, les filtres et la
  page en cours ; la sélection est rétablie sur les mêmes appareils s'ils sont
  encore affichés, sinon sur la ligne qui a pris la place de la courante.
- retour sur la fenêtre principale (activation) : si la base a bougé pendant
  que la fenêtre n'était pas au premier plan, même rechargement. Le compteur
  d'écritures de la connexion partagée (sqlite3 `total_changes`), relevé quand
  on quitte la fenêtre et comparé au retour, dit si elle a bougé : ce qui
  s'écrit depuis la fenêtre principale elle-même (saisie, poignée de
  remplissage, Cmd+D, sauvegarde automatique…) ne compte pas, le tableau
  l'affiche déjà ; rien n'est relu quand rien n'a changé.
"""

from contextlib import nullcontext

from ..utils.qt_imports import QApplication, QEvent, QTimer
from PyQt5.QtCore import QItemSelection, QItemSelectionModel
from PyQt5.QtWidgets import QAbstractItemView

from ..core.logger import app_logger
from ..utils.error_handler import handle_ui_errors
from .base_service import BaseService


def compteur_ecritures(db_manager):
    """Lignes écrites par la connexion partagée depuis son ouverture
    (sqlite3 total_changes), hors écritures sans relecture (historique des
    modifications, saisies faites dans le tableau : cf.
    DatabaseHistoriquesMixin.ecritures_sans_relecture) ; None si la connexion
    est inaccessible."""
    conn = getattr(db_manager, 'conn', None)
    total = getattr(conn, 'total_changes', None)
    hors_compteur = getattr(db_manager, 'nb_ecritures_sans_relecture', 0)
    if not isinstance(total, int) or not isinstance(hors_compteur, int):
        return None      # connexion fermée ou factice : jamais d'échec du chargement
    return total - hors_compteur


def sans_relecture(db_manager):
    """Bloc dont les écritures ne font pas relire le tableau au retour sur la
    fenêtre principale (saisie faite dans le tableau, qui montre déjà la
    valeur). Base sans ce compteur (factice, tests) : bloc neutre."""
    bloc = getattr(db_manager, 'ecritures_sans_relecture', None)
    return bloc() if callable(bloc) else nullcontext()


class RafraichissementTableauService(BaseService):
    """Garde le tableau de la fenêtre principale en accord avec la base."""

    def __init__(self, main_window):
        super().__init__(main_window, main_window)
        self.main_window = main_window
        # Retour sur la fenêtre : un seul contrôle en attente à la fois
        self._controle_prevu = False
        # Compteur relevé quand on quitte la fenêtre (None : pas encore quittée)
        self._ecritures_au_depart = None
        # Relecture remise à plus tard (moment mal choisi) : chargement du
        # tableau à cette date ; un chargement depuis la rend inutile
        self._relecture_en_attente = None
        main_window.installEventFilter(self)

    # ── Rechargement ────────────────────────────────────────────────────────
    @handle_ui_errors(log_prefix="Erreur rechargement du tableau", show_message=False)
    def recharger(self, raison: str) -> None:
        """Vider les caches puis relire le tableau (recherche, filtres et page
        conservés), sélection rétablie."""
        mw = self.main_window
        etat = self._memoriser_selection()
        db = mw.db_manager
        cache = getattr(db, 'cache_invalidation', None)
        if cache is not None:
            # Vide aussi le préchargement de la page suivante (callback du tableau)
            cache.invalidate_search_cache(raison)
        db.invalidate_search_cache(invalidate_total_count=True)
        boutons_incompletes = getattr(mw, 'incomplete_button_service', None)
        if boutons_incompletes is not None:
            boutons_incompletes.invalidate_cache(raison)
        mw._force_refresh_display()
        self._retablir_selection(etat)
        app_logger.info(f"Tableau rechargé : {raison}")

    def _memoriser_selection(self):
        """Appareils sélectionnés, ligne et colonne courantes, défilement."""
        table = self.main_window.table
        modele = table.model()
        sm = table.selectionModel()
        if modele is None or sm is None:
            return None
        courant = table.currentIndex()
        ids = []
        for ligne in sorted({i.row() for i in sm.selectedIndexes()}):
            db_id = modele.get_db_id(ligne) if hasattr(modele, 'get_db_id') else None
            if db_id is not None:
                ids.append(db_id)
        id_courant = None
        if courant.isValid() and hasattr(modele, 'get_db_id'):
            id_courant = modele.get_db_id(courant.row())
        return {
            'ids': ids,
            'id_courant': id_courant,
            'ligne': courant.row() if courant.isValid() else -1,
            'colonne': courant.column() if courant.isValid() else 0,
            'defilement': table.verticalScrollBar().value(),
        }

    def _retablir_selection(self, etat) -> None:
        """Mêmes appareils s'ils sont encore là ; sinon la ligne qui a pris la
        place de la courante (bornée au tableau) ; défilement conservé."""
        if not etat or etat['ligne'] < 0:
            return
        table = self.main_window.table
        modele = table.model()
        sm = table.selectionModel()
        if modele is None or sm is None or modele.rowCount() == 0:
            return
        colonne = min(etat['colonne'], modele.columnCount() - 1)
        lignes = [r for r in (modele.find_row_by_db_id(i) for i in etat['ids']) if r is not None]
        ligne_courante = modele.find_row_by_db_id(etat['id_courant']) if etat['id_courant'] is not None else None
        if ligne_courante is None:
            ligne_courante = lignes[0] if lignes else min(etat['ligne'], self._nb_lignes_chargees(modele) - 1)
        if not lignes:
            lignes = [ligne_courante]
        # Défilement virtuel : le rechargement n'expose que les premières lignes
        # (Config.FETCH_INITIAL) ; afficher jusqu'aux lignes à resélectionner,
        # sinon leurs index sont invalides et la sélection part ailleurs.
        reveler = getattr(modele, 'reveal_row', None)
        if callable(reveler):
            reveler(max(lignes + [ligne_courante]))
        lignes = [l for l in lignes if l < modele.rowCount()] or [min(ligne_courante, modele.rowCount() - 1)]
        ligne_courante = min(ligne_courante, modele.rowCount() - 1)

        table.verticalScrollBar().setValue(etat['defilement'])
        selection = QItemSelection()
        derniere = modele.columnCount() - 1
        for ligne in lignes:
            selection.select(modele.index(ligne, 0), modele.index(ligne, derniere))
        # Curseur d'abord (il relance le panneau des pièces), puis les lignes
        sm.setCurrentIndex(modele.index(ligne_courante, colonne), QItemSelectionModel.ClearAndSelect)
        sm.select(selection, QItemSelectionModel.ClearAndSelect)
        sm.setCurrentIndex(modele.index(ligne_courante, colonne), QItemSelectionModel.NoUpdate)
        table.scrollTo(modele.index(ligne_courante, colonne))
        panneau = getattr(self.main_window, 'pieces_panel_service', None)
        if panneau is not None:
            panneau.update_pieces_panel()

    @staticmethod
    def _nb_lignes_chargees(modele) -> int:
        """Lignes chargées de la page (affichées ou non encore, défilement
        virtuel) ; à défaut, lignes affichées."""
        compter = getattr(modele, 'loaded_record_count', None)
        return compter() if callable(compter) else modele.rowCount()

    # ── Retour sur la fenêtre principale ────────────────────────────────────
    def eventFilter(self, source, event):
        if source is self.main_window:
            if event.type() == QEvent.WindowDeactivate:
                # Départ vers une autre fenêtre : ce qui s'écrira d'ici le retour
                # vient d'ailleurs. Relevé seulement s'il n'y en a pas déjà un
                # (deux départs sans retour entre eux : le premier compte).
                if self._ecritures_au_depart is None:
                    self._ecritures_au_depart = compteur_ecritures(self.main_window.db_manager)
            elif event.type() == QEvent.WindowActivate and not self._controle_prevu:
                # Après l'activation : la fenêtre quittée (feuille, boîte) a fini de se fermer
                self._controle_prevu = True
                QTimer.singleShot(0, self._controler_au_retour)
        return False

    @handle_ui_errors(log_prefix="Erreur contrôle au retour sur la fenêtre", show_message=False)
    def _controler_au_retour(self) -> None:
        self._controle_prevu = False
        a_bouge = self.base_a_bouge()
        # Prochain départ : nouveau relevé
        self._ecritures_au_depart = None
        tc = getattr(self.main_window, 'table_controller', None)
        chargement = getattr(tc, 'ecritures_au_chargement', None)
        if self._relecture_en_attente is not None:
            if self._relecture_en_attente == chargement:
                a_bouge = True           # remise au retour précédent, rien relu depuis
            else:
                self._relecture_en_attente = None   # tableau relu entre-temps
        if not a_bouge:
            return
        if not self._moment_propice():
            # Rien de perdu : le prochain retour sur la fenêtre recontrôlera
            self._relecture_en_attente = chargement
            return
        self._relecture_en_attente = None
        self.recharger("base modifiée ailleurs, retour sur la fenêtre principale")

    def base_a_bouge(self) -> bool:
        """Écritures pendant que la fenêtre principale n'était pas au premier
        plan (depuis le dernier départ) ? Pas de départ relevé ou compteur
        illisible : non (pas de rechargement à chaque activation)."""
        avant = self._ecritures_au_depart
        apres = compteur_ecritures(self.main_window.db_manager)
        return avant is not None and apres is not None and apres != avant

    def _moment_propice(self) -> bool:
        """Pas de rechargement sous les pieds de l'utilisateur : fenêtre
        active, aucune boîte modale ni menu ouvert, aucune cellule en cours
        d'édition, aucun chargement en cours."""
        mw = self.main_window
        if not mw.isActiveWindow():
            return False
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return False
        table = getattr(mw, 'table', None)
        if table is None or table.state() == QAbstractItemView.EditingState:
            return False
        tc = getattr(mw, 'table_controller', None)
        if tc is None or getattr(tc, 'loading_in_progress', False):
            return False
        return True
