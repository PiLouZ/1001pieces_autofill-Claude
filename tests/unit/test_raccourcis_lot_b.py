"""
Tests : raccourcis de la fenêtre principale (lot B de la revue UX, 2026-12-11)

- nouveaux raccourcis de menu (Cmd+I, Cmd+E, Cmd+Maj+P/H/N, Cmd+?, Cmd+Alt+F,
  Cmd+R, Cmd+G / Cmd+Maj+G) et touches passées du KeyboardShortcutService aux
  menus (Cmd+N, Cmd+F, Cmd+Maj+L, F12) ;
- Cmd+D, Cmd+↑↓ et Échap restent hors des menus (une entrée de menu passe avant
  les champs texte) ; Cmd+C / Cmd+V / Cmd+A n'appartiennent à aucun menu ;
- sur macOS, un raccourci de menu part aussi depuis une fenêtre fille : il est
  relayé au raccourci identique de cette fenêtre (⌘I de la fiche, ⌘F du gestionnaire) ;
- Échap en deux temps : la recherche, puis les filtres de colonne ;
- « Nouvelle pièce » : une seule fenêtre, partagée par le gestionnaire et la
  fenêtre principale, création par creer_piece_seule ;
- ligne à traiter suivante / précédente, tous types confondus.
"""

import types

import pytest
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (QAction, QApplication, QDialog, QLineEdit, QMainWindow,
                             QPushButton, QShortcut, QToolButton)

from src.services.advanced_search_service import AdvancedSearchService
from src.ui.main_refactored import MainWindow
from src.ui.piece_management_service import PieceManagementService
from src.ui.pieces_manager import ouvrir_nouvelle_piece
from src.ui.table_controller import TableController
from src.ui.toolbar_service import ToolbarService
from tests.unit.test_barre_menus import _METHODES

pytestmark = pytest.mark.usefixtures('qapp')


@pytest.fixture
def barre():
    fen = QMainWindow()
    fen.appels = []
    for nom in _METHODES:
        setattr(fen, nom, lambda *a, n=nom: fen.appels.append(n))
    lances = []
    fen.keyboard_shortcut_service = types.SimpleNamespace(executer=lances.append)
    fen.table_controller = types.SimpleNamespace(
        aller_ligne_a_traiter=lambda d: lances.append(f"tous:{d}"))
    service = ToolbarService(fen)
    service.setup_toolbar()
    fen.lances = lances
    yield fen, service
    fen.deleteLater()


def _actions_de_menu(fen):
    """Toutes les entrées de la barre de menus, sous-menus compris."""
    def parcourir(menu):
        for action in menu.actions():
            if action.menu() is not None:
                yield from parcourir(action.menu())
            elif not action.isSeparator():
                yield action
    for titre in fen.menuBar().actions():
        yield from parcourir(titre.menu())


def _par_texte(fen):
    return {a.text(): a for a in _actions_de_menu(fen)}


# ── Raccourcis des menus ───────────────────────────────────────────────────────

ATTENDUS = {
    "Fiche 1001pieces…": "Ctrl+I",
    "Exporter en CSV…": "Ctrl+E",
    "Pièces": "Ctrl+Shift+P",
    "Historique des modifications…": "Ctrl+Shift+H",
    "Nouvelle pièce…": "Ctrl+Shift+N",
    "Aller aux filtres de colonne": "Ctrl+Alt+F",
    "Nouvel appareil": "Ctrl+N",
    "Libellé de la pièce recherchée…": "Ctrl+Shift+L",
    "Journal": "F12",
    "Ligne à traiter suivante": "Ctrl+G",
    "Ligne à traiter précédente": "Ctrl+Shift+G",
}


def test_raccourcis_des_menus(barre):
    fen, service = barre
    actions = _par_texte(fen)
    for texte, touche in ATTENDUS.items():
        assert actions[texte].shortcut() == QKeySequence(touche), texte
    assert actions["Rechercher une pièce"].shortcut() == QKeySequence(QKeySequence.Find)
    assert service.guide_action.shortcut() == QKeySequence(QKeySequence.HelpContents)
    assert [s.toString() for s in service.refresh_action.shortcuts()] == ["F5", "Ctrl+R"]


def test_aucun_raccourci_en_double(barre):
    """Deux actions sur la même touche : Qt n'en déclencherait aucune (ambiguïté)."""
    fen, _ = barre
    vues = {}
    for action in list(_actions_de_menu(fen)) + fen.actions():
        for sequence in action.shortcuts():
            cle = sequence.toString()
            assert cle not in vues or vues[cle] is action, (cle, vues.get(cle), action.text())
            vues[cle] = action


def test_touches_laissees_aux_champs_et_au_tableau(barre):
    """Une entrée de menu passe avant le widget : Échap fermerait l'éditeur d'une
    cellule, ⌘↑ ne placerait plus le curseur au début d'un champ, ⌘C/⌘V/⌘A ne
    copieraient plus. Aucune de ces touches n'appartient à un menu."""
    fen, _ = barre
    interdites = {QKeySequence(t).toString() for t in (
        "Ctrl+D", "Ctrl+Up", "Ctrl+Down", "Esc", "Ctrl+C", "Ctrl+V", "Ctrl+A")}
    for action in _actions_de_menu(fen):
        for sequence in action.shortcuts():
            assert sequence.toString() not in interdites, action.text()
    # Rappelées dans le libellé, à la mode du système (⌘D sur Mac, Ctrl+D ailleurs)
    textes = list(_par_texte(fen))
    for libelle, touche in (("Valeurs de la colonne…", "Ctrl+D"),
                            ("Cellule vide précédente", "Ctrl+Up"),
                            ("Cellule vide suivante", "Ctrl+Down")):
        natif = QKeySequence(touche).toString(QKeySequence.NativeText)
        assert any(t.startswith(libelle) and t.endswith(natif) for t in textes), libelle


def test_entrees_lancent_leur_action(barre):
    fen, _ = barre
    actions = _par_texte(fen)
    actions["Nouvel appareil"].trigger()
    actions["Rechercher une pièce"].trigger()
    actions["Libellé de la pièce recherchée…"].trigger()
    actions["Ligne à traiter suivante"].trigger()
    actions["Ligne à traiter précédente"].trigger()
    next(a for t, a in actions.items() if t.startswith("Cellule vide suivante")).trigger()
    assert fen.lances == ["new_row", "find", "edit_piece_label", "tous:down", "tous:up",
                          "smart_navigate_down"]
    for texte in ("Exporter en CSV…", "Nouvelle pièce…", "Aller aux filtres de colonne",
                  "Historique des modifications…", "Journal", "Fiche 1001pieces…"):
        actions[texte].trigger()
    assert {'_exporter_csv_raccourci', '_nouvelle_piece_sans_appareil', '_aller_aux_filtres',
            '_open_history_view', '_open_log_viewer', '_open_fiche_site_agora'} <= set(fen.appels)


# ── Raccourci tapé dans une autre fenêtre ──────────────────────────────────────

@pytest.fixture
def fenetre_fille(barre, monkeypatch):
    fen, service = barre
    fille = QDialog(fen)
    recus = []
    QShortcut(QKeySequence("Ctrl+I"), fille, activated=lambda: recus.append("fiche"),
              context=Qt.WindowShortcut)
    monkeypatch.setattr(QApplication, 'activeWindow', staticmethod(lambda: fille))
    return fen, service, fille, recus


def test_relaye_au_raccourci_identique_de_la_fenetre_fille(fenetre_fille, monkeypatch):
    fen, _, _, recus = fenetre_fille
    monkeypatch.setattr(QApplication, 'keyboardModifiers',
                        staticmethod(lambda: Qt.ControlModifier))
    _par_texte(fen)["Fiche 1001pieces…"].trigger()
    assert recus == ["fiche"] and '_open_fiche_site_agora' not in fen.appels


def test_touche_inconnue_de_la_fenetre_fille_sans_effet(fenetre_fille, monkeypatch):
    """Comme avant : Cmd+N tapé dans une autre fenêtre n'ajoute pas de ligne."""
    fen, _, _, recus = fenetre_fille
    monkeypatch.setattr(QApplication, 'keyboardModifiers',
                        staticmethod(lambda: Qt.ControlModifier))
    _par_texte(fen)["Nouvel appareil"].trigger()
    _par_texte(fen)["Exporter en CSV…"].trigger()
    assert fen.lances == [] and '_exporter_csv_raccourci' not in fen.appels and recus == []


def test_clic_dans_le_menu_agit_toujours(fenetre_fille, monkeypatch):
    fen, _, _, _ = fenetre_fille
    monkeypatch.setattr(QApplication, 'keyboardModifiers', staticmethod(lambda: Qt.NoModifier))
    _par_texte(fen)["Exporter en CSV…"].trigger()
    assert '_exporter_csv_raccourci' in fen.appels


# ── Échap en deux temps ────────────────────────────────────────────────────────

class _Controleur:
    def __init__(self, filtres):
        self.filtres, self.vidages = filtres, 0

    def _live_column_filters(self):
        return dict(self.filtres)

    def _clear_all_column_filters(self):
        self.filtres.clear()
        self.vidages += 1


def _service_relie_au_champ(champ):
    """Vrai service, branché au champ comme dans MainWindow ; relève les
    recherches réellement lancées (search_completed → load_data)."""
    from unittest.mock import MagicMock
    from src.services.search_service import SearchService
    service = AdvancedSearchService(SearchService(MagicMock()))
    lancees = []
    service.search_completed.connect(lambda _r, terme: lancees.append(terme))
    champ.textChanged.connect(service.search_with_debounce)
    return service, lancees


def test_echap_vide_la_recherche_puis_les_filtres():
    champ = QLineEdit()
    service, lancees = _service_relie_au_champ(champ)
    champ.setText("AS6018811")
    service._execute_search()        # fin du délai de frappe
    fen = types.SimpleNamespace(search_input=champ, table_controller=_Controleur({0: "Lave"}))
    assert service.effacer_recherche_puis_filtres(fen) == 'recherche'
    assert champ.text() == "" and fen.table_controller.filtres == {0: "Lave"}
    # Le tableau est rechargé sans recherche (avant : pris pour un doublon, rien)
    assert lancees == ["AS6018811", ""]   # signal str : None arrive en ""
    assert service.get_current_search_term() is None
    assert service.effacer_recherche_puis_filtres(fen) == 'filtres'
    assert fen.table_controller.filtres == {} and fen.table_controller.vidages == 1
    assert service.effacer_recherche_puis_filtres(fen) == ''


# ── Cmd+Alt+F ──────────────────────────────────────────────────────────────────

def test_aller_aux_filtres_les_affiche_et_place_le_curseur():
    entonnoir = QToolButton()
    entonnoir.setCheckable(True)
    affiches = []
    entonnoir.toggled.connect(affiches.append)
    filtres = {0: QLineEdit("Lave"), 1: QLineEdit(), 4: QLineEdit()}
    index = types.SimpleNamespace(isValid=lambda: True, column=lambda: 4)
    fen = types.SimpleNamespace(
        table_controller=types.SimpleNamespace(filters_toggle_btn=entonnoir, filter_widgets=filtres),
        table=types.SimpleNamespace(currentIndex=lambda: index))
    focus = []
    for c, champ in filtres.items():
        champ.setFocus = lambda *a, c=c: focus.append(c)
    MainWindow._aller_aux_filtres(fen)
    assert entonnoir.isChecked() and affiches == [True] and focus == [4]
    # Colonne sans filtre (Référence…) : le premier filtre ; filtres déjà affichés
    index.column = lambda: 2
    MainWindow._aller_aux_filtres(fen)
    assert focus == [4, 0] and affiches == [True]
    assert filtres[0].selectedText() == "Lave"


# ── Cmd+E ──────────────────────────────────────────────────────────────────────

def test_cmd_e_grise_dit_pourquoi():
    messages, exports = [], []
    fen = types.SimpleNamespace(
        export_csv_btn=QPushButton(), _export_data=exports.append,
        statusbar=types.SimpleNamespace(showMessage=lambda m, *a: messages.append(m)))
    fen.export_csv_btn.setEnabled(False)
    MainWindow._exporter_csv_raccourci(fen)
    assert exports == [] and "Recherche par pièce" in messages[0]
    fen.export_csv_btn.setEnabled(True)
    MainWindow._exporter_csv_raccourci(fen)
    assert len(exports) == 1


# ── Nouvelle pièce ─────────────────────────────────────────────────────────────

class _Base:
    def __init__(self, resultat):
        self.resultat, self.appels = resultat, []

    def creer_piece_seule(self, ref, libelle=None):
        self.appels.append((ref, libelle))
        return self.resultat

    def create_piece_standalone(self, *a):
        raise AssertionError("la fenêtre passe par creer_piece_seule")


def _remplir_et_creer(dlg, ref, libelle=""):
    champs = dlg.findChildren(QLineEdit)
    champs[0].setText(ref)
    champs[1].setText(libelle)
    next(b for b in dlg.findChildren(QPushButton) if b.text() == "Créer").click()


def test_nouvelle_piece_partagee_et_creer_piece_seule():
    base, suites = _Base('promue'), []
    dlg = ouvrir_nouvelle_piece(None, base, lambda ref, res: suites.append((ref, res)))
    assert dlg.windowTitle() == "Nouvelle pièce"
    _remplir_et_creer(dlg, " C00308019 ", "Pompe de vidange")
    assert base.appels == [("C00308019", "Pompe de vidange")]
    assert suites == [("C00308019", 'promue')] and not dlg.isVisible()


def test_nouvelle_piece_reference_vide_ou_invalide(monkeypatch):
    from src.ui import pieces_manager
    monkeypatch.setattr(pieces_manager.QMessageBox, 'warning', lambda *a: None)
    base, suites = _Base('creee'), []
    dlg = ouvrir_nouvelle_piece(None, base, lambda *a: suites.append(a))
    _remplir_et_creer(dlg, "  ")
    _remplir_et_creer(dlg, "A||B")
    assert base.appels == [] and suites == []
    dlg.close()


def test_gestionnaire_et_fenetre_principale_ouvrent_la_meme_fenetre(monkeypatch):
    from src.ui import pieces_manager
    ouvertures = []
    monkeypatch.setattr(pieces_manager, 'ouvrir_nouvelle_piece',
                        lambda parent, db, suite: ouvertures.append((parent, db, suite)))
    gestionnaire = types.SimpleNamespace(db_manager="db", _apres_nouvelle_piece="suite-g")
    pieces_manager.PiecesManagerWindow._show_new_piece_dialog(gestionnaire)
    annonces = types.SimpleNamespace(annoncer_piece_seule="suite-p")
    principale = types.SimpleNamespace(db_manager="db", piece_management_service=annonces)
    MainWindow._nouvelle_piece_sans_appareil(principale)
    assert ouvertures == [(gestionnaire, "db", "suite-g"), (principale, "db", "suite-p")]


def test_annonce_piece_seule():
    historique, infos, erreurs = [], [], []
    uis = types.SimpleNamespace(add_to_history=historique.append, show_status_message=lambda *a: None,
                                show_info=infos.append, show_error=erreurs.append)
    service = PieceManagementService.__new__(PieceManagementService)
    service.main_window = types.SimpleNamespace(user_interaction_service=uis)
    assert service.annoncer_piece_seule("R1", 'creee')
    assert service.annoncer_piece_seule("R2", 'promue')
    assert not service.annoncer_piece_seule("R3", 'existante')
    assert not service.annoncer_piece_seule("R4", None)
    assert historique == ["Pièce 'R1' créée (sans appareil)",
                          "Pièce 'R2' créée (sans appareil, réf. connue par une succession)"]
    assert "existe déjà" in infos[0] and "n'a pas pu être créée" in erreurs[0]


# ── Ligne à traiter, tous types confondus ──────────────────────────────────────

class _Nav:
    """Le strict nécessaire de TableController pour aller_ligne_a_traiter."""
    _CRITERES_NAV = TableController._CRITERES_NAV
    aller_ligne_a_traiter = TableController.aller_ligne_a_traiter

    def __init__(self, actifs, page=None, positions=None, ligne=10, pages=3):
        self.actifs, self.page, self.positions = actifs, page or {}, positions or {}
        self.model = types.SimpleNamespace(loaded_record_count=lambda: 50)
        self.table = types.SimpleNamespace(
            currentIndex=lambda: types.SimpleNamespace(row=lambda: ligne))
        self.page_size, self.total_pages = 50, pages
        self.focus, self.sauts, self.messages = [], [], []
        self.parent_window = types.SimpleNamespace(
            statusbar=types.SimpleNamespace(showMessage=lambda m, *a: self.messages.append(m)))

    def _critere_actif(self, critere, direction):
        return critere in self.actifs

    def _ligne_dans_la_page(self, critere, row, direction):
        return self.page.get((critere, direction))

    def _find_position_beyond_page(self, critere, direction):
        position = self.positions.get((critere, direction))
        if isinstance(position, Exception):
            raise position
        return position

    def _focus_cell(self, row, col):
        self.focus.append((row, col))

    def _sauter_vers(self, critere, direction):
        self.sauts.append((critere, direction))


def test_la_plus_proche_sur_la_page():
    nav = _Nav({'incomplete', 'a_verifier', 'type_propose'},
               page={('incomplete', 'down'): (30, 0), ('a_verifier', 'down'): (12, 1),
                     ('type_propose', 'down'): (20, 0), ('incomplete', 'up'): (2, 0),
                     ('a_verifier', 'up'): (8, 1)})
    nav.aller_ligne_a_traiter('down')
    nav.aller_ligne_a_traiter('up')
    assert nav.focus == [(12, 1), (8, 1)]


def test_type_inactif_ignore():
    nav = _Nav({'incomplete'}, page={('incomplete', 'down'): (30, 0), ('a_verifier', 'down'): (12, 1)})
    nav.aller_ligne_a_traiter('down')
    assert nav.focus == [(30, 0)]


def test_au_dela_de_la_page_le_type_le_plus_proche():
    nav = _Nav({'incomplete', 'a_verifier', 'type_propose'},
               positions={('incomplete', 'down'): 900, ('a_verifier', 'down'): 120,
                          ('type_propose', 'down'): None, ('incomplete', 'up'): 3,
                          ('type_propose', 'up'): 40})
    nav.aller_ligne_a_traiter('down')
    nav.aller_ligne_a_traiter('up')
    assert nav.focus == [] and nav.sauts == [('a_verifier', 'down'), ('type_propose', 'up')]


def test_requete_en_echec_repli_sur_le_parcours():
    nav = _Nav({'incomplete', 'a_verifier'},
               positions={('incomplete', 'down'): RuntimeError("tri Nb pièces")})
    nav.aller_ligne_a_traiter('down')
    assert nav.sauts == [('incomplete', 'down')]


def test_plus_rien_message_dans_la_barre_d_etat():
    nav = _Nav(set())
    nav.aller_ligne_a_traiter('down')
    nav = _Nav({'incomplete'}, pages=1)
    nav.aller_ligne_a_traiter('up')
    assert nav.focus == [] and nav.sauts == []
    assert nav.messages == ["Plus de ligne à traiter vers le haut"]
