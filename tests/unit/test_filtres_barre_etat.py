"""Filtres de la barre d'état : suggestions, auto-complétés, types proposés.

À l'image de « Lignes à traiter », le nom de chaque bouton filtre le tableau sur
ses appareils (un seul filtre actif à la fois) ; la case accolée ouvre la
fenêtre de validation, une seule fois (fenetre_unique).
"""

import os
import tempfile
import types

import pytest

from src.core.config import Config
from src.data.database_manager import DatabaseManager
from src.data.filtre_traitement import (
    FiltreTraitement, genre_du_filtre, INCOMPLETES, SUGGESTIONS, AUTOCOMPLETES, TYPES_PROPOSES)
from src.services.sorting_filtering_service import SortingFilteringService
from src.ui.main_refactored import MainWindow
from src.ui.table_controller import TableController


# ── Périmètre SQL ─────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    chemin = tempfile.mktemp(suffix='.db')
    origine = Config.DB_FILE
    Config.DB_FILE = chemin
    try:
        manager = DatabaseManager()
        conn = manager.get_connection()
        conn.executemany(
            "INSERT INTO appareils (id, type, manufacturer, ref_modele, commercial_ref, "
            "other_ref, notes, category) VALUES (?, ?, ?, ?, ?, '', '', '')",
            [(1, 'Four', 'Bosch', 'HBA123', 'C1'),
             (2, 'Four', 'Siemens', 'HBA456', 'C2'),
             (3, '', 'Bosch', 'WAE100', 'C3'),
             (4, 'Lave-linge', 'Bosch', 'WAE200', 'C4'),
             (5, 'Hotte', 'Elica', 'EL9', 'C5')])
        conn.executemany(
            "INSERT INTO appareils_autocompletes (appareil_id, champ, valeur, source, "
            "accord, total, import_ts) VALUES (?, ?, ?, 'x', 1, 1, '2026-12-15')",
            [(2, 'type', 'Four'), (2, 'manufacturer', 'Siemens'), (4, 'type', 'Lave-linge')])
        conn.commit()
        manager.invalidate_search_cache(invalidate_total_count=True)
        yield manager
        manager.close()
    finally:
        Config.DB_FILE = origine
        if os.path.exists(chemin):
            os.remove(chemin)


def _ids(db, filtre, colonnes=None):
    return sorted(r[0] for r in db._load_data_original(None, colonnes, None, None, None, None,
                                                       filtre))


def test_filtre_auto_completes(db):
    filtre = FiltreTraitement(AUTOCOMPLETES)
    assert _ids(db, filtre) == [2, 4]
    assert db.count_data(None, None, incomplete_filter=filtre) == 2


def test_filtre_par_identifiants(db):
    for genre in (SUGGESTIONS, TYPES_PROPOSES):
        filtre = FiltreTraitement(genre, (1, 5, 99))
        assert _ids(db, filtre) == [1, 5]
        assert db.count_data(None, None, incomplete_filter=filtre) == 2
        assert _ids(db, FiltreTraitement(genre, ())) == []


def test_combine_avec_les_filtres_de_colonne(db):
    filtre = FiltreTraitement(SUGGESTIONS, (1, 2, 3, 5))
    assert _ids(db, filtre, {1: 'bosch'}) == [1, 3]


def test_lignes_a_traiter_inchange(db):
    assert _ids(db, True) == [3]
    assert _ids(db, False) == [1, 2, 3, 4, 5]


def test_saut_vers_une_ligne_du_perimetre_filtre(db):
    # Même WHERE que les pages : la position désigne une ligne de l'écran filtré
    filtre = FiltreTraitement(SUGGESTIONS, (1, 2, 4))
    # Tri par défaut id DESC : 4, 2, 1 → auto-complétés 4 (pos 0) puis 2 (pos 1)
    assert db.find_a_verifier_position(None, None, None, None, filtre, -1, 'down') == 0
    assert db.find_a_verifier_position(None, None, None, None, filtre, 0, 'down') == 1


def test_filtre_hachable_et_vrai():
    filtre = FiltreTraitement(SUGGESTIONS, (3, 1))
    assert filtre and hash(filtre) == hash(FiltreTraitement(SUGGESTIONS, (3, 1)))
    assert genre_du_filtre(filtre) == SUGGESTIONS
    assert genre_du_filtre(True) == INCOMPLETES
    assert genre_du_filtre(False) is None


# ── Un seul filtre actif à la fois ───────────────────────────────────────────

@pytest.fixture
def service(qapp):
    controleur = types.SimpleNamespace(load_data=lambda *a, **k: None)
    s = SortingFilteringService(table_widget=None, table_controller=controleur)
    s.parent_window = types.SimpleNamespace()
    return s


def test_un_seul_filtre_actif(service):
    service.toggle_incomplete_filter()
    assert service.incomplete_filter_active and service.filtre_actif == INCOMPLETES
    service.basculer_filtre(SUGGESTIONS)
    assert service.filtre_actif == SUGGESTIONS and not service.incomplete_filter_active
    service.basculer_filtre(AUTOCOMPLETES)
    assert service.filtre_actif == AUTOCOMPLETES
    service.basculer_filtre(AUTOCOMPLETES)
    assert service.filtre_actif is None


def test_desactiver_incompletes_ne_retire_pas_un_autre_filtre(service):
    service.basculer_filtre(SUGGESTIONS)
    service.incomplete_filter_active = False      # désactivation auto des incomplètes
    assert service.filtre_actif == SUGGESTIONS
    assert not service.desactiver_filtre(AUTOCOMPLETES)
    assert service.desactiver_filtre(SUGGESTIONS) and service.filtre_actif is None


# ── Valeur passée aux requêtes par le tableau ────────────────────────────────

def _controleur(genre, suggestions=(), propositions=()):
    modele = types.SimpleNamespace(ids_suggestions_en_attente=lambda: list(suggestions),
                                   ids_propositions_type=lambda: list(propositions))
    service = types.SimpleNamespace(filtre_actif=genre)
    c = types.SimpleNamespace(model=modele, parent_window=types.SimpleNamespace(
        sorting_filtering_service=service))
    c._valeur_filtre = lambda g: TableController._valeur_filtre(c, g)
    c._current_incomplete_filter = lambda: TableController._current_incomplete_filter(c)
    return c


def test_valeur_du_filtre_pour_les_requetes():
    assert TableController._current_incomplete_filter(_controleur(None)) is False
    assert TableController._current_incomplete_filter(_controleur(INCOMPLETES)) is True
    assert (TableController._current_incomplete_filter(_controleur(SUGGESTIONS, (7, 3)))
            == FiltreTraitement(SUGGESTIONS, (3, 7)))
    assert (TableController._current_incomplete_filter(_controleur(TYPES_PROPOSES, (), (9,)))
            == FiltreTraitement(TYPES_PROPOSES, (9,)))
    assert (TableController._current_incomplete_filter(_controleur(AUTOCOMPLETES))
            == FiltreTraitement(AUTOCOMPLETES))


def test_fleches_a_verifier_actives_sous_un_autre_filtre():
    # Seul « Lignes à traiter » exclut par construction les auto-complétés
    for genre, attendu in ((INCOMPLETES, True), (AUTOCOMPLETES, False), (None, False)):
        assert TableController._filtre_incompletes_actif(_controleur(genre)) is attendu


def test_epingles_gardes_quand_la_liste_des_suggestions_change():
    avant = TableController._contexte_affichage('', {}, FiltreTraitement(SUGGESTIONS, (1, 2)))
    apres = TableController._contexte_affichage('', {}, FiltreTraitement(SUGGESTIONS, (2,)))
    assert avant == apres
    assert avant != TableController._contexte_affichage('', {}, True)


# ── Boutons de la barre d'état ───────────────────────────────────────────────

def _fenetre_avec_boutons(qapp, actif):
    from src.ui.bouton_filtre_fenetre import BoutonFiltreFenetre
    from src.ui.style_manager import StyleManager
    from src.utils.qt_imports import QPushButton

    def bouton(couleurs):
        return BoutonFiltreFenetre(couleurs, "f", "w", lambda: None, lambda: None)
    service = types.SimpleNamespace(filtre_actif=actif, desactiver_filtre=None)
    incompletes = QPushButton()
    incompletes.setCheckable(True)
    f = types.SimpleNamespace(
        sorting_filtering_service=service, incomplete_filter_btn=incompletes,
        suggestions_btn=bouton(StyleManager.COULEURS_FILTRE_SUGGESTIONS),
        autocompletes_btn=bouton(StyleManager.COULEURS_FILTRE_AUTOCOMPLETES),
        revue_nomenclature=types.SimpleNamespace(
            bouton=bouton(StyleManager.COULEURS_FILTRE_TYPES)))
    f._boutons_filtre_traitement = lambda: MainWindow._boutons_filtre_traitement(f)
    return f


@pytest.mark.parametrize('actif', [None, INCOMPLETES, SUGGESTIONS, AUTOCOMPLETES, TYPES_PROPOSES])
def test_un_seul_bouton_enfonce(qapp, actif):
    f = _fenetre_avec_boutons(qapp, actif)
    MainWindow._synchroniser_boutons_filtre(f)
    assert f.incomplete_filter_btn.isChecked() is (actif == INCOMPLETES)
    for genre, b in MainWindow._boutons_filtre_traitement(f).items():
        assert b.est_actif() is (actif == genre)


def test_filtre_retire_quand_il_ne_reste_plus_rien(qapp):
    f = _fenetre_avec_boutons(qapp, SUGGESTIONS)
    retraits = []

    def desactiver(genre, recharger=True):
        retraits.append(genre)
        f.sorting_filtering_service.filtre_actif = None
        return True
    f.sorting_filtering_service.desactiver_filtre = desactiver
    f._synchroniser_boutons_filtre = lambda: MainWindow._synchroniser_boutons_filtre(f)
    f.suggestions_btn.set_actif(True)
    MainWindow._desactiver_filtre_si_vide(f, SUGGESTIONS, 3)   # il en reste : rien
    MainWindow._desactiver_filtre_si_vide(f, AUTOCOMPLETES, 0)  # pas le filtre actif
    assert retraits == []
    MainWindow._desactiver_filtre_si_vide(f, SUGGESTIONS, 0)
    assert retraits == [SUGGESTIONS] and not f.suggestions_btn.est_actif()


def test_bouton_double_libelle_et_clics(qapp):
    from src.ui.bouton_filtre_fenetre import BoutonFiltreFenetre
    from src.ui.style_manager import StyleManager
    appels = []
    b = BoutonFiltreFenetre(StyleManager.COULEURS_FILTRE_SUGGESTIONS, "f", "w",
                            lambda: appels.append('filtre'), lambda: appels.append('fenetre'))
    b.setText("Suggestions à valider (4)")
    assert b.text() == "Suggestions à valider (4)"
    b.filtre.click()
    b.fenetre.click()
    assert appels == ['filtre', 'fenetre']


# ── Fenêtre unique ───────────────────────────────────────────────────────────

def test_fenetre_ouverte_une_seule_fois(qapp):
    from src.ui.fenetre_unique import ouvrir_unique, fenetre_ouverte
    from src.utils.qt_imports import QWidget
    proprietaire = types.SimpleNamespace()
    creees, ramenees = [], []

    def creer():
        w = QWidget()
        w.show()
        creees.append(w)
        return w
    premiere = ouvrir_unique(proprietaire, 'x', creer)
    seconde = ouvrir_unique(proprietaire, 'x', creer, ramener=ramenees.append)
    assert premiere is seconde and len(creees) == 1 and ramenees == [premiere]
    assert fenetre_ouverte(proprietaire, 'x') is premiere

    # Fermée : le clic suivant en ouvre une nouvelle
    premiere.close()
    assert fenetre_ouverte(proprietaire, 'x') is None
    troisieme = ouvrir_unique(proprietaire, 'x', creer)
    assert troisieme is not premiere and len(creees) == 2
    # Une autre clé est une autre fenêtre
    assert ouvrir_unique(proprietaire, 'y', creer) is not troisieme
    troisieme.close()


def test_fenetre_detruite_oubliee(qapp):
    from src.ui.fenetre_unique import ouvrir_unique, fenetre_ouverte
    from src.utils.qt_imports import QWidget, Qt, QApplication
    proprietaire = types.SimpleNamespace()

    def creer():
        w = QWidget()
        w.setAttribute(Qt.WA_DeleteOnClose, True)
        w.show()
        return w
    w = ouvrir_unique(proprietaire, 'x', creer)
    w.close()
    QApplication.sendPostedEvents(None, 0)     # deleteLater
    from PyQt5.QtCore import QEvent
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert fenetre_ouverte(proprietaire, 'x') is None


def test_refus_de_la_fabrique(qapp):
    from src.ui.fenetre_unique import ouvrir_unique, fenetre_ouverte
    proprietaire = types.SimpleNamespace()
    assert ouvrir_unique(proprietaire, 'x', lambda: None) is None
    assert fenetre_ouverte(proprietaire, 'x') is None
