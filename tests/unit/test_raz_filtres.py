"""RAZ des filtres rendue visible, et loupe d'une pièce qui montre TOUS les
appareils compatibles (filtres de colonne et filtre de la barre d'état retirés)."""

import types

import pytest
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QLineEdit, QPushButton, QWidget

from src.data.filtre_traitement import INCOMPLETES, SUGGESTIONS
from src.services.advanced_search_service import AdvancedSearchService
from src.ui import raz_filtres
from src.ui.combo_recherche import ComboFiltreColonne
from src.ui.raz_filtres import (
    VoileRaz, faire_clignoter, message_compatibles, message_filtres_retires,
    rechercher_appareils_compatibles, retirer_filtre_barre_etat, vider_filtres_colonne)
from src.ui.table_controller import TableController


class _Barre:
    def __init__(self):
        self.messages = []

    def showMessage(self, texte, delai=0):
        self.messages.append(texte)


@pytest.fixture
def controleur(qapp):
    parent = QWidget()
    type_ = ComboFiltreColonne(lambda: ["Four", "Lave-linge"], parent)
    type_.rafraichir_valeurs()
    type_.setEditText("Four")
    marque = ComboFiltreColonne(lambda: ["Bosch"], parent)
    marque.rafraichir_valeurs()
    modele = QLineEdit(parent)
    modele.setText("HBA")
    autre = QLineEdit(parent)
    signaux = []
    for w in (modele, autre):
        w.textChanged.connect(lambda t: signaux.append(t))
    type_.currentTextChanged.connect(lambda t: signaux.append(t))
    minuterie = QTimer()
    minuterie.start(400)
    c = types.SimpleNamespace(
        filter_widgets={0: type_, 1: marque, 2: modele, 4: autre, 3: None},
        raz_btn=QPushButton(parent), filters_toggle_btn=QPushButton(parent),
        column_filter_timer=minuterie, pending_column_filter=(2, "HBA"),
        _parent=parent, signaux=signaux)
    parent.show()
    yield c
    parent.close()


def test_vider_filtres_colonne_nomme_et_vide_sans_signal(controleur):
    libelles, widgets = vider_filtres_colonne(controleur)
    assert libelles == ["Type « Four »", "Référence modèle « HBA »"]
    assert all(w is None or (w.currentText() if hasattr(w, 'currentText') else w.text()) == ""
               for w in controleur.filter_widgets.values())
    # Signaux bloqués : l'appelant recharge une seule fois
    assert controleur.signaux == []
    # Un filtre en attente (délai de 400 ms) ne revient pas
    assert not controleur.column_filter_timer.isActive()
    assert controleur.pending_column_filter is None
    # Champs vidés + bouton ✕ clignotent
    assert widgets == [controleur.filter_widgets[0], controleur.filter_widgets[2],
                       controleur.raz_btn]


def test_filtre_masque_signale_par_l_entonnoir(controleur):
    controleur.filter_widgets[2].hide()
    _, widgets = vider_filtres_colonne(controleur)
    assert controleur.filters_toggle_btn in widgets
    assert controleur.filter_widgets[2] not in widgets


def test_rien_a_vider(controleur):
    controleur.filter_widgets[0].vider_saisie()
    controleur.filter_widgets[2].clear()
    controleur.signaux.clear()
    assert vider_filtres_colonne(controleur) == ([], [])


def _fenetre(genre):
    service = types.SimpleNamespace(filtre_actif=genre)
    bouton_incompletes, bouton_suggestions = object(), types.SimpleNamespace(filtre=object())
    synchro = []
    mw = types.SimpleNamespace(
        sorting_filtering_service=service, incomplete_filter_btn=bouton_incompletes,
        _boutons_filtre_traitement=lambda: {SUGGESTIONS: bouton_suggestions},
        _synchroniser_boutons_filtre=lambda: synchro.append(service.filtre_actif))
    return mw, bouton_incompletes, bouton_suggestions.filtre, synchro


def test_retirer_filtre_barre_etat_incompletes():
    mw, b_inc, _, synchro = _fenetre(INCOMPLETES)
    assert retirer_filtre_barre_etat(mw) == (["Lignes à traiter"], [b_inc])
    assert mw.sorting_filtering_service.filtre_actif is None
    assert synchro == [None]


def test_retirer_filtre_barre_etat_suggestions():
    mw, _, b_sug, _ = _fenetre(SUGGESTIONS)
    assert retirer_filtre_barre_etat(mw) == (["Suggestions à valider"], [b_sug])


def test_retirer_filtre_barre_etat_aucun():
    mw, _, _, synchro = _fenetre(None)
    assert retirer_filtre_barre_etat(mw) == ([], [])
    assert synchro == []


def test_messages():
    assert message_filtres_retires(["Type « Four »"], 1234) == \
        "Filtre retiré (Type « Four ») : 1 234 appareils affichés"
    assert message_compatibles("481241738026", 1, []) == \
        "1 appareil compatible avec 481241738026"
    assert message_compatibles("X1", 42, ["Type « Four »", "Lignes à traiter"]) == \
        "Filtres retirés (Type « Four », Lignes à traiter) : 42 appareils compatibles avec X1"


def test_voile_se_pose_puis_disparait(qapp, controleur):
    cible = controleur.raz_btn
    voiles = faire_clignoter([cible, cible, None])
    assert len(voiles) == 1 and isinstance(voiles[0], VoileRaz)
    assert voiles[0].parent() is cible and voiles[0].isVisible()
    voiles[0]._animation.setCurrentTime(raz_filtres.DUREE_CLIGNOTEMENT)
    qapp.processEvents()
    assert not voiles[0].isVisible()


def test_loupe_retire_tout_et_force_la_recherche(qapp, controleur):
    """Même réf. déjà dans le champ : la recherche est quand même relancée."""
    charges = []
    controleur.load_data = lambda terme, is_search=False: charges.append(terme)
    controleur.total_rows = 3
    mw, b_inc, _, _ = _fenetre(INCOMPLETES)
    mw.table_controller = controleur
    mw.search_input = QLineEdit("REF1")
    mw.statusbar = _Barre()
    recherches = []
    mw.advanced_search_service = types.SimpleNamespace(
        rechercher_maintenant=lambda t: (recherches.append(t), controleur.load_data(t)))

    rechercher_appareils_compatibles(mw, "REF1")

    assert recherches == ["REF1"] and charges == ["REF1"]
    assert mw.search_input.text() == "REF1"
    assert controleur.filter_widgets[0].currentText() == ""
    assert mw.sorting_filtering_service.filtre_actif is None
    assert mw.statusbar.messages[-1] == (
        "Filtres retirés (Type « Four », Référence modèle « HBA », Lignes à traiter) : "
        "3 appareils compatibles avec REF1")


def test_rechercher_maintenant_force_un_terme_deja_cherche(qapp):
    recherche = types.SimpleNamespace(
        is_piece_reference_search=lambda t: True,
        format_search_term_for_display=lambda t: t)
    service = AdvancedSearchService(recherche)
    termines = []
    service.search_completed.connect(lambda r, t: termines.append(t))
    service.search_with_debounce("REF1", debounce_ms=0)
    service.search_timer.stop()
    service._execute_search()
    service._execute_search()          # même terme : ignoré (comportement historique)
    assert termines == ["REF1"]
    service.rechercher_maintenant("REF1")
    assert termines == ["REF1", "REF1"]
    assert not service.search_timer.isActive()


def test_bouton_raz_clignote_et_nomme(qapp, controleur):
    """Bouton ✕ / Échap : mêmes filtres vidés qu'avant, un seul rechargement,
    puis clignotement et message."""
    charges = []
    controleur.load_data = lambda terme, is_search=False: charges.append((terme, is_search))
    controleur.current_search_term = "abc"
    controleur.total_rows = 7
    controleur.parent_window = types.SimpleNamespace(statusbar=_Barre())
    TableController._clear_all_column_filters(controleur)
    assert charges == [("abc", True)]
    assert controleur.filter_widgets[2].text() == ""
    assert controleur.parent_window.statusbar.messages == [
        "Filtres retirés (Type « Four », Référence modèle « HBA ») : 7 appareils affichés"]
    assert controleur.raz_btn.findChildren(VoileRaz)


def test_bouton_raz_sans_filtre_reste_silencieux(qapp, controleur):
    controleur.filter_widgets[0].vider_saisie()
    controleur.filter_widgets[2].clear()
    controleur.load_data = lambda terme, is_search=False: None
    controleur.current_search_term = None
    controleur.total_rows = 7
    controleur.parent_window = types.SimpleNamespace(statusbar=_Barre())
    TableController._clear_all_column_filters(controleur)
    assert controleur.parent_window.statusbar.messages == []
    assert not controleur.raz_btn.findChildren(VoileRaz)
