"""
Fermer le gestionnaire de pièces recharge la fenêtre principale (2026-12-17).

Avant : la fenêtre principale gardait l'affichage d'avant les modifications
faites dans le gestionnaire (pièce renommée, supprimée, libellé changé…)
jusqu'à la prochaine recherche. Maintenant, à la fermeture (✕ ou Échap), si la
base a été écrite pendant que le gestionnaire était ouvert, les caches sont
vidés et le tableau rechargé ; sans écriture, rien ne bouge.
"""

import time
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def db(test_db_manager):
    return test_db_manager


def _vider_boucle(qapp, duree=0.05):
    fin = time.monotonic() + duree
    while time.monotonic() < fin:
        qapp.processEvents()


@pytest.fixture
def fenetre(qapp, db):
    import src.ui.pieces_manager as pm
    db.create_piece_standalone('P_DEPART', 'Pièce de départ')
    fen = pm.PiecesManagerWindow(None, db)
    signaux = []
    fen.donnees_modifiees.connect(lambda: signaux.append(True))
    fen.signaux = signaux
    yield fen
    fen.close()
    _vider_boucle(qapp)


def test_fermer_sans_modification_ne_recharge_pas(qapp, fenetre):
    fenetre.show()
    _vider_boucle(qapp)
    fenetre.close()
    _vider_boucle(qapp)
    assert fenetre.signaux == []


def test_fermer_apres_modification_recharge(qapp, fenetre, db):
    fenetre.show()
    _vider_boucle(qapp)
    db.create_piece_standalone('P_NOUVELLE', 'Créée dans le gestionnaire')
    fenetre.close()
    _vider_boucle(qapp)
    assert fenetre.signaux == [True]


def test_echap_vaut_fermeture(qapp, fenetre, db):
    fenetre.show()
    _vider_boucle(qapp)
    db.create_piece_standalone('P_ECHAP', 'Créée puis Échap')
    fenetre.reject()          # ce que fait la touche Échap d'un QDialog
    _vider_boucle(qapp)
    assert fenetre.signaux == [True]


def test_chaque_ouverture_repart_de_zero(qapp, fenetre, db):
    fenetre.show()
    _vider_boucle(qapp)
    db.create_piece_standalone('P_UNE', 'Première ouverture')
    fenetre.close()
    _vider_boucle(qapp)
    fenetre.show()            # réouverture (fenêtre mise en cache) sans rien changer
    _vider_boucle(qapp)
    fenetre.close()
    _vider_boucle(qapp)
    assert fenetre.signaux == [True]


def test_reaffichage_sans_fermeture_garde_les_modifications(qapp, fenetre, db):
    """Réduite dans le Dock puis rouverte : le relevé d'ouverture ne bouge pas."""
    fenetre.show()
    _vider_boucle(qapp)
    db.create_piece_standalone('P_DOCK', 'Avant réduction')
    fenetre.hide()            # cachée sans être fermée : finished n'est pas émis
    fenetre.show()
    _vider_boucle(qapp)
    assert fenetre.signaux == []
    fenetre.close()
    _vider_boucle(qapp)
    assert fenetre.signaux == [True]


def test_compteur_illisible_recharge_par_prudence(qapp, fenetre):
    fenetre.show()
    _vider_boucle(qapp)
    fenetre._ecritures_a_l_ouverture = None
    fenetre.close()
    _vider_boucle(qapp)
    assert fenetre.signaux == [True]


# ── Le service relie la fermeture au rechargement ────────────────────────────

def _fausse_fenetre_principale(db):
    """Un vrai QWidget : le gestionnaire (QDialog) exige un parent widget."""
    from src.utils.qt_imports import QWidget
    from PyQt5.QtWidgets import QTableView
    from src.services.rafraichissement_tableau_service import RafraichissementTableauService
    db.cache_invalidation = MagicMock()
    db.invalidate_search_cache = MagicMock(wraps=db.invalidate_search_cache)
    mw = QWidget()
    mw.db_manager = db
    mw.pieces_manager = None
    mw.incomplete_button_service = MagicMock()
    mw._force_refresh_display = MagicMock()
    mw.table = QTableView(mw)            # sans modèle : aucune sélection à rétablir
    mw.rafraichissement_tableau = RafraichissementTableauService(mw)
    return mw


def test_le_service_recharge_la_fenetre_principale(qapp, db):
    from src.ui.piece_management_service import PieceManagementService
    mw = _fausse_fenetre_principale(db)
    service = PieceManagementService(mw)
    fen = service._gestionnaire()
    try:
        fen.donnees_modifiees.emit()
        mw.db_manager.cache_invalidation.invalidate_search_cache.assert_called_once()
        mw.db_manager.invalidate_search_cache.assert_called_once_with(invalidate_total_count=True)
        mw.incomplete_button_service.invalidate_cache.assert_called_once()
        mw._force_refresh_display.assert_called_once_with()
    finally:
        fen.close()
        _vider_boucle(qapp)


def test_ouvrir_sur_une_piece_passe_par_le_meme_gestionnaire(qapp, db):
    """Lien de l'historique / double-clic d'une pièce : même fenêtre, même branchement."""
    from src.ui.piece_management_service import PieceManagementService
    from src.utils.qt_imports import QListWidgetItem, Qt
    db.create_piece_standalone('P_LIEN', 'Ouverte depuis la fenêtre principale')
    mw = _fausse_fenetre_principale(db)
    service = PieceManagementService(mw)
    item = QListWidgetItem('P_LIEN')
    item.setData(Qt.UserRole, 'P_LIEN')
    service.edit_piece(item)
    fen = mw.pieces_manager
    try:
        assert fen is not None and fen.isVisible()
        db.create_piece_standalone('P_AUTRE', 'Modif pendant l\'ouverture')
        fen.close()
        _vider_boucle(qapp)
        mw._force_refresh_display.assert_called_once_with()
    finally:
        fen.close()
        _vider_boucle(qapp)
