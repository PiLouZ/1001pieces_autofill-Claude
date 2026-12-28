"""Menus du clic droit : composant commun, tableau, panneau des pièces, gestionnaire."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from PyQt5.QtCore import QItemSelectionModel, QPoint, Qt
from PyQt5.QtGui import QContextMenuEvent, QKeySequence, QStandardItemModel
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMenu

from src.ui.custom_table_view import CustomTableView
from src.ui.main_refactored import MainWindow
from src.ui.menu_contextuel import (Entree, abreger, entree_copier, ouvrir_menu, position_globale,
                                    remplir_menu)
from src.ui.pieces_list_service import PiecesListService

pytestmark = pytest.mark.usefixtures('qapp')


def _textes(groupes):
    return [[e.texte for e in g] for g in groupes if g]


def _entree(groupes, debut):
    [e] = [e for g in groupes for e in g if e.texte.startswith(debut)]
    return e


# ── Composant ────────────────────────────────────────────────────────────────

def test_groupes_traits_et_raccourci():
    appels = []
    menu = remplir_menu(QMenu(), [
        [], [Entree("Smith & Co", lambda: appels.append(1), raccourci=QKeySequence.Copy)],
        [], [Entree("Grisée", lambda: None, False)], []])
    assert [a.isSeparator() for a in menu.actions()] == [False, True, False]
    premiere, _, grisee = menu.actions()
    assert premiere.text() == "Smith && Co" and premiere.isShortcutVisibleInContextMenu()
    assert premiere.shortcut().matches(QKeySequence(QKeySequence.Copy)) and not grisee.isEnabled()
    premiere.trigger()
    assert appels == [1]


def test_rien_a_proposer_rien_ne_s_ouvre():
    assert ouvrir_menu(None, [[], []], QPoint(0, 0)) is None


def test_valeur_longue_abregee_mais_copiee_entiere():
    valeur = "Très longue valeur\nsur plusieurs lignes, avec la fin"
    entree = entree_copier(valeur)
    assert entree.texte == "Copier « Très longue valeur sur plus… »" and len(abreger(valeur)) <= 28
    entree.action()
    assert QApplication.clipboard().text() == valeur


# ── Tableau des appareils ────────────────────────────────────────────────────

LIGNES = [("Lave-linge", "WHIRLPOOL", "AWO1", "Six"), ("", "BOSCH", "WAE2", ""), ("Four", "SMEG", "SF3", "")]


@pytest.fixture
def tableau():
    vue = CustomTableView()
    modele = QStandardItemModel(len(LIGNES), 4)
    for r, ligne in enumerate(LIGNES):
        for c, v in enumerate(ligne):
            modele.setData(modele.index(r, c), v)
    vue.setModel(modele)
    vue.resize(600, 300)
    vue.show()
    fen = SimpleNamespace(table=vue, table_controller=SimpleNamespace(filter_widgets={0: 1, 1: 1}),
                          _handle_copy=Mock(), _set_column_filter=Mock(), _delete_selected_rows=Mock(),
                          _suggest_similarity_for_rows=Mock(), _marquer_lignes_verifiees=Mock())
    fen.groupes = lambda r, c: MainWindow._groupes_menu_tableau(fen, modele.index(r, c))
    yield fen
    vue.close()


def _choisir(fen, *cellules):
    sm = fen.table.selectionModel()
    sm.clearSelection()
    for r, c in cellules:
        sm.select(fen.table.model().index(r, c), QItemSelectionModel.Select)


def test_tableau_une_cellule(tableau):
    _choisir(tableau, (0, 1))
    g = tableau.groupes(0, 1)
    assert _textes(g) == [["Copier « WHIRLPOOL »", "Copier la ligne"], ["Filtrer sur « WHIRLPOOL »"],
                          ["Supprimer l'appareil…"]]
    assert _entree(g, "Copier « ").raccourci == QKeySequence.Copy
    _entree(g, "Copier la ligne").action()
    assert QApplication.clipboard().text() == "Lave-linge\tWHIRLPOOL\tAWO1\tSix"
    _entree(g, "Filtrer").action()
    tableau._set_column_filter.assert_called_once_with(1, "WHIRLPOOL")


def test_tableau_plusieurs_cellules_d_une_ligne(tableau):
    """⌘C copie la sélection : le rappel de touche n'est pas sur la valeur seule."""
    _choisir(tableau, (0, 1), (0, 2))
    g = tableau.groupes(0, 1)
    assert _textes(g)[0] == ["Copier « WHIRLPOOL »", "Copier la sélection", "Copier la ligne"]
    assert _entree(g, "Copier « ").raccourci is None
    assert _entree(g, "Copier la sélection").raccourci == QKeySequence.Copy


def test_tableau_plusieurs_appareils(tableau):
    tableau.table.model().ids_autocompletes = lambda ids: list(ids)
    tableau.table.model().get_db_id = lambda r: 100 + r
    tableau.revue_nomenclature = SimpleNamespace(
        entrees_menu=lambda ids: [Entree(f"Accepter {ids}", lambda: None)])
    _choisir(tableau, (0, 1), (1, 1), (2, 1))
    g = tableau.groupes(1, 1)
    assert _textes(g) == [["Copier la sélection"], ["Filtrer sur « BOSCH »"],
                          ["Suggérer le type et la marque", "Marquer comme vérifiés (3)",
                           "Accepter [100, 101, 102]"],
                          ["Supprimer les 3 appareils…"]]
    _entree(g, "Marquer").action()
    tableau._marquer_lignes_verifiees.assert_called_once_with([100, 101, 102])
    _entree(g, "Suggérer").action()
    tableau._suggest_similarity_for_rows.assert_called_once_with([0, 1, 2])
    _entree(g, "Supprimer").action()
    tableau._delete_selected_rows.assert_called_once_with([0, 1, 2])


def test_tableau_cellule_vide_ou_sans_selection(tableau):
    _choisir(tableau, (1, 0))
    assert _textes(tableau.groupes(1, 0)) == [["Copier la ligne"], ["Suggérer le type et la marque"],
                                              ["Supprimer l'appareil…"]]
    _choisir(tableau)
    assert tableau.groupes(1, 0) == []


def test_position_sous_le_curseur(tableau):
    """Le menu s'ouvrait décalé de l'en-tête et des numéros de ligne."""
    vue, p = tableau.table, QPoint(20, 30)
    assert position_globale(vue, p) == vue.viewport().mapToGlobal(p) != vue.mapToGlobal(p)


# ── Panneau des pièces ───────────────────────────────────────────────────────

@pytest.fixture
def panneau():
    fen = MagicMock()
    fen.service = PiecesListService(fen)        # gardé : PyQt ne retient pas l'objet connecté
    liste = fen.service.create_pieces_list_widget()
    fen.pieces_list = liste
    liste.add_piece_item("REF1", "Joint", {'status': 'current', 'equivalents': 'EQ1,EQ2'})
    liste.resize(320, 200)
    liste.show()
    yield fen
    liste.close()


@pytest.mark.parametrize('nb, dernier', [(1, ["Retirer de l'appareil…"]), (4, ["Retirer des 4 appareils…"]),
                                         (0, ["Modifier la pièce…", "Ouvrir dans le gestionnaire de pièces"])])
def test_piece_selon_la_selection(panneau, nb, dernier):
    panneau.table.lignes_selectionnees.return_value = set(range(nb))
    g = PiecesListService(panneau)._groupes_menu_piece(panneau.pieces_list.item(0))
    assert _textes(g)[:2] == [["Copier « REF1 »"], ["Voir tous les appareils compatibles"]]
    assert _textes(g)[-1] == dernier
    _entree(g, "Modifier").action()
    panneau.piece_management_service.completer_libelle.assert_called_once_with("REF1")


def test_clic_droit_reel_sur_la_piece(panneau, qapp):
    """L'évènement part du widget posé sur la ligne et remonte jusqu'à la liste."""
    panneau.table.lignes_selectionnees.return_value = {0}
    qapp.processEvents()
    liste = panneau.pieces_list
    p = QPoint(4, 8)
    cible = liste.viewport().childAt(p) or liste.viewport()
    local = cible.mapFrom(liste.viewport(), p)
    qapp.sendEvent(cible, QContextMenuEvent(QContextMenuEvent.Mouse, local, cible.mapToGlobal(local)))
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    assert menu.actions()[0].text() == "Copier « REF1 »" and all(a.icon().isNull() for a in menu.actions())
    menu.close()
    QTest.qWait(20)


def test_message_sans_piece(panneau):
    from PyQt5.QtWidgets import QListWidgetItem
    panneau.pieces_list.addItem(QListWidgetItem("Aucune pièce commune"))
    service = PiecesListService(panneau)
    assert service._groupes_menu_piece(panneau.pieces_list.item(1)) == []
    assert service._groupes_menu_piece(None) == []


# ── Gestionnaire de pièces ───────────────────────────────────────────────────

@pytest.fixture
def gestionnaire(qapp, test_db_manager, monkeypatch):
    import src.ui.pieces_manager as pm
    for ref in ("P1", "P2", "P3"):
        test_db_manager.create_piece_standalone(ref, "Joint")
    fen = pm.PiecesManagerWindow(None, test_db_manager)
    fen.show()
    fen._load_pieces_data()
    fen.questions = []
    monkeypatch.setattr(pm, 'demander_oui_non',
                        lambda _p, titre, msg, suite, defaut=None: fen.questions.append((titre, msg)))
    yield fen
    fen.close()
    qapp.processEvents()


def _ligne(fen, ref):
    t = fen.pieces_table
    return next(r for r in range(t.rowCount()) if (t.item(r, 0).data(Qt.UserRole) or t.item(r, 0).text()) == ref)


def test_gestionnaire_une_piece(gestionnaire):
    r = _ligne(gestionnaire, "P1")
    gestionnaire.pieces_table.selectRow(r)
    g = gestionnaire._groupes_menu_piece(r)
    assert _textes(g) == [["Copier « P1 »"], ["Rechercher dans la fenêtre principale"],
                          ["Modifier la pièce…", "Marquer comme obsolète…"], ["Supprimer la pièce…"]]
    _entree(g, "Supprimer").action()
    assert "'P1'" in gestionnaire.questions[-1][1]
    assert gestionnaire._groupes_menu_piece(-1) == []


def test_gestionnaire_retirer_l_obsolescence(gestionnaire):
    """La question demandait « Marquer comme obsolète ? » alors qu'elle la retirait."""
    gestionnaire.db_manager.mark_obsolete("P1")
    r = _ligne(gestionnaire, "P1")
    gestionnaire.pieces_table.selectRow(r)
    _entree(gestionnaire._groupes_menu_piece(r), "Retirer l'obsolescence…").action()
    titre, message = gestionnaire.questions[-1]
    assert titre == "Retirer l'obsolescence" and message.startswith("Retirer l'obsolescence de 'P1' ?")


def test_gestionnaire_plusieurs_pieces(gestionnaire):
    gestionnaire._sticky_selected_refs = {"P1", "P2"}
    g = gestionnaire._groupes_menu_piece(_ligne(gestionnaire, "P1"))
    assert _textes(g) == [["Copier les 2 références"],
                          ["Modifier le libellé commun…", "Marquer comme obsolètes…"], ["Supprimer les 2 pièces…"]]
    _entree(g, "Copier").action()
    assert QApplication.clipboard().text() == "P1\nP2"
    _entree(g, "Marquer").action()
    assert "2 pièces sélectionnées" in gestionnaire.questions[-1][1]
    # Clic droit hors de la sélection : seulement cette pièce
    assert _textes(gestionnaire._groupes_menu_piece(_ligne(gestionnaire, "P3")))[0] == ["Copier « P3 »"]


# ── Autres menus : ouverts pour de vrai ──────────────────────────────────────

def _menu_ouvert():
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    return menu, [a.text() for a in menu.actions() if not a.isSeparator()]


def _fermer(menu):
    menu.close()
    QTest.qWait(20)


def test_historique_rechercher_en_tete():
    from PyQt5.QtWidgets import QTextBrowser
    vue = QTextBrowser()
    vue.setPlainText("REF123")
    vue.resize(300, 100)
    vue.show()
    fen = SimpleNamespace(history_list=vue, _search_piece_from_history=Mock())
    MainWindow._show_history_context_menu(fen, vue.cursorRect().center() + QPoint(5, 0))
    menu, textes = _menu_ouvert()
    assert textes[0] == "Rechercher « REF123 »" and len(textes) > 1 and menu.actions()[1].isSeparator()
    menu.actions()[0].trigger()
    fen._search_piece_from_history.assert_called_once_with("REF123")
    _fermer(menu)
    vue.close()


def test_entete_selectionner_la_colonne(tableau):
    tableau.table._on_header_context_menu(QPoint(5, 5))
    menu, textes = _menu_ouvert()
    assert textes == ["Sélectionner la colonne"]
    menu.actions()[0].trigger()
    assert {i.column() for i in tableau.table.selectionModel().selectedIndexes()} == {0}
    _fermer(menu)


def test_historique_des_recherches():
    from PyQt5.QtWidgets import QLineEdit, QPushButton
    from src.ui.table_controller import TableController
    champ, bouton = QLineEdit(), QPushButton()
    bouton.show()
    fen = SimpleNamespace(search_history=["A&B", "C"], history_btn=bouton, advanced_search_input=None,
                          parent_window=SimpleNamespace(search_input=champ))
    TableController._show_search_history(fen)
    menu, textes = _menu_ouvert()
    assert textes == ["A&&B", "C"]
    menu.actions()[0].trigger()
    assert champ.text() == "A&B"
    _fermer(menu)
    bouton.close()


def test_frise_copier_deplacer_retirer(qapp):
    from src.ui.frise_liaisons import REMPLACE, FriseLiaisons
    frise = FriseLiaisons()
    frise.remplace.add_refs("R1")
    frise._menu(REMPLACE, "R1", QPoint(5, 5))
    menu, textes = _menu_ouvert()
    assert textes[0] == "Copier « R1 »" and textes[-1] == "Retirer R1" and len(textes) == 4
    menu.actions()[-1].trigger()
    assert frise.remplace.refs() == []
    _fermer(menu)


def test_nettoyage_des_doublons():
    from PyQt5.QtWidgets import QTreeWidgetItem
    from src.services import cleanup_ui_service as cu
    classe = next(c for c in vars(cu).values() if isinstance(c, type)
                  and c.__module__ == cu.__name__ and 'contextMenuEvent' in vars(c))
    arbre = classe()
    arbre.setColumnCount(2)
    groupe = QTreeWidgetItem(arbre, ["Groupe", ""])
    appareil = QTreeWidgetItem(groupe, ["AWO1", "Whirlpool"])
    groupe.setExpanded(True)
    arbre.on_group_context_menu = Mock()
    arbre.resize(400, 200)
    arbre.show()
    for item, attendu in ((appareil, "Copier « AWO1 »"),
                          (groupe, "Marquer ce groupe comme distinct (faux doublon)…")):
        p = arbre.visualItemRect(item).center()
        p.setX(arbre.visualItemRect(item).left() + 5)
        arbre.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, p, arbre.viewport().mapToGlobal(p)))
        menu, textes = _menu_ouvert()
        assert textes == [attendu]
        menu.actions()[0].trigger()
        _fermer(menu)
    arbre.on_group_context_menu.assert_called_once_with(groupe)
    assert QApplication.clipboard().text() == "AWO1"
    arbre.close()
