"""Tâches de fond des fenêtres (src/ui/tache_fond.py) : ce que chacune garantit.

Site (`lancer_tache`), import Agora (`ChargementMySpace`, `AppelAgora`), EveryParts,
reprise du site, export des fiches reprises : succès, erreur (son texte exact),
progression, annulation, deux tâches de suite, fenêtre fermée pendant la tâche.
À chaque fois : aucun « QThread: Destroyed while thread is still running » (il
arrête l'application) et plus aucune tâche gardée une fois finie.

Écrits avant le regroupement des classes et verts des deux côtés, sauf le registre
commun et la fermeture à l'instant où la lecture finit. Aucun appel réseau.
"""

import gc
import threading
from unittest.mock import MagicMock, Mock

import pytest
from PyQt5 import sip
from PyQt5.QtCore import qInstallMessageHandler
from PyQt5.QtWidgets import QDialog

from src.ui.tache_fond import _VIVANTES, TacheFond, lancer


@pytest.fixture(autouse=True)
def messages_qt(qapp):
    """Aucun fil détruit en marche pendant le test."""
    recus = []
    ancien = qInstallMessageHandler(lambda _t, _c, texte: recus.append(texte))
    yield recus
    gc.collect()
    qInstallMessageHandler(ancien)
    assert not [m for m in recus if 'QThread' in m]


class Barriere:
    """Fonction de tâche qui attend qu'on la libère."""

    def __init__(self, resultat='fini', erreur=None):
        self.demarre, self.liberer = threading.Event(), threading.Event()
        self.resultat, self.erreur, self.fil, self.annule = resultat, erreur, None, None

    def __call__(self, *args):
        self.fil = threading.current_thread()
        self.demarre.set()
        assert self.liberer.wait(20)
        if len(args) == 2:                    # (progression, annule)
            self.annule = args[1]()
        if self.erreur:
            raise self.erreur
        return self.resultat


def _vide(qtbot):
    qtbot.waitUntil(lambda: not _VIVANTES, timeout=5000)


# ── Registre et classe communs ───────────────────────────────────────────────

def test_registre_garde_une_tache_sans_autre_reference(qapp, qtbot):
    b, recus = Barriere(), []

    class Tache(TacheFond):
        def texte_erreur(self, e):
            return f"vu : {e}"
    b.erreur = ValueError("x")
    tache = lancer(Tache(b))
    tache.termine.connect(lambda r, e: recus.append((r, e)))
    assert tache.parent() is None and b.demarre.wait(5)
    del tache
    gc.collect()
    assert len(_VIVANTES) == 1
    b.liberer.set()
    _vide(qtbot)
    assert recus == [(None, "vu : x")]


# ── Site : lancer_tache ──────────────────────────────────────────────────────

def test_site_succes_erreur_et_deux_de_suite(qapp, qtbot):
    from src.ui import agora_fiche as mod
    recus = []

    def suite(r, e):
        recus.append((r, e, threading.current_thread() is threading.main_thread()))
        if len(recus) == 1:                   # la suite d'une tâche en lance une autre
            mod.lancer_tache(Mock(side_effect=ValueError("HTTP 500")), suite)
        elif len(recus) == 2:                 # erreur sans texte : son type
            mod.lancer_tache(Mock(side_effect=TimeoutError()), suite)
    b = Barriere({'a': 1})
    tache = mod.lancer_tache(b, suite)
    assert b.demarre.wait(5) and tache in _VIVANTES and tache.parent() is None
    b.liberer.set()
    qtbot.waitUntil(lambda: len(recus) == 3, timeout=5000)
    assert b.fil is not threading.main_thread()
    assert recus == [({'a': 1}, '', True), (None, 'HTTP 500', True), (None, 'TimeoutError', True)]
    _vide(qtbot)


def test_site_suite_en_echec_ne_remonte_pas(qapp, qtbot):
    from src.ui import agora_fiche as mod
    suite = Mock(side_effect=RuntimeError("suite"))
    mod.lancer_tache(lambda: 1, suite)
    qtbot.waitUntil(lambda: suite.called, timeout=5000)
    _vide(qtbot)


def test_site_fenetre_detruite_pendant_l_appel(qapp, qtbot):
    from src.ui import agora_fiche as mod
    fenetre, suite, b = QDialog(), Mock(), Barriere()
    tache = mod.lancer_tache(b, suite, fenetre)
    assert b.demarre.wait(5)
    sip.delete(fenetre)
    assert tache.isRunning()
    del tache                                 # plus que le registre pour la retenir
    gc.collect()
    b.liberer.set()
    _vide(qtbot)
    qtbot.wait(20)
    suite.assert_not_called()


# ── Import Agora ─────────────────────────────────────────────────────────────

@pytest.fixture
def saisie(qapp, tmp_path, monkeypatch):
    from PyQt5.QtCore import Qt
    from src.ui import agora_import as mod
    from src.utils.agora.stockage import BaseAgora
    base = BaseAgora(str(tmp_path / 'agora.db'))
    client = MagicMock(quota=100)
    client.restants.return_value = 100
    d = mod.SaisieAgora(None, base=base, client=client)
    d.main_window = MagicMock()
    d.main_window.db_manager.db_file = str(tmp_path / 'appareils.db')
    d.show()
    assert d.testAttribute(Qt.WA_DeleteOnClose)
    yield d
    if not sip.isdeleted(d):
        d.close()


def test_agora_myspace_progression_erreur_puis_succes(saisie, qtbot, monkeypatch):
    from src.ui import agora_import as mod
    etapes = []
    monkeypatch.setattr(saisie, '_etape_myspace', etapes.append)
    b = Barriere()

    def charger(_base, _fichiers, etape):
        etape("lecture 1/2")
        return b()
    monkeypatch.setattr(mod, 'charger_fichiers', charger)
    apprendre = Mock(side_effect=ValueError("votes"))
    monkeypatch.setattr(mod, 'apprendre_depuis_base', apprendre)

    b.erreur = OSError("fichier illisible")
    saisie.charger_myspace(['x'])
    fil = saisie._thread
    assert b.demarre.wait(5) and fil in _VIVANTES
    saisie.charger_myspace(['x'])             # une seule à la fois
    assert saisie._thread is fil and not saisie.bouton_myspace.isEnabled()
    b.liberer.set()
    qtbot.waitUntil(lambda: saisie._thread is None, timeout=5000)
    assert saisie.bandeau_myspace.text() == "Chargement impossible : fichier illisible"
    assert etapes == ["lecture 1/2"] and not apprendre.called
    _vide(qtbot)

    b.erreur, b.resultat = None, {'produits': 2}
    saisie.charger_myspace(['x'])             # apprentissage manqué : le chargement réussit
    qtbot.waitUntil(lambda: saisie._thread is None, timeout=5000)
    assert saisie.bandeau_myspace.text().endswith("Apprentissage impossible : votes")
    assert saisie.bouton_myspace.isEnabled()
    _vide(qtbot)


def test_agora_fermer_pendant_le_chargement(saisie, qtbot, monkeypatch):
    from src.ui import agora_import as mod
    b = Barriere({})
    monkeypatch.setattr(mod, 'charger_fichiers', lambda *a: b())
    monkeypatch.setattr(mod, 'apprendre_depuis_base', Mock(side_effect=ValueError("votes")))
    saisie.charger_myspace(['x'])
    assert b.demarre.wait(5)
    saisie.close()
    qtbot.waitUntil(lambda: sip.isdeleted(saisie), timeout=3000)
    assert _VIVANTES
    b.liberer.set()
    _vide(qtbot)


def test_agora_appel_erreurs_par_service(saisie, qtbot, monkeypatch):
    from src.ui import agora_import as mod
    recus = []
    monkeypatch.setattr(saisie, '_agora_repond',
                        lambda r: (recus.append(r), setattr(saisie, '_thread', None)))
    b = Barriere()
    b.erreur = mod.ErreurAgora("référence inconnue")
    saisie.client.info.side_effect = lambda *a: b()
    saisie.client.appareils.side_effect = KeyError('x')
    saisie.constructeur, saisie.ref_agora, saisie.info_lue = 1, 'R1', None
    saisie.interroger()
    assert b.demarre.wait(5) and saisie._thread in _VIVANTES
    b.liberer.set()
    qtbot.waitUntil(lambda: bool(recus), timeout=5000)
    assert recus[0]['erreurs'] == {mod.INFO: "référence inconnue",
                                   mod.APPAREILS: "erreur inattendue (KeyError)"}
    _vide(qtbot)


def test_agora_fermer_pendant_l_appel(saisie, qtbot):
    b = Barriere(Mock(depuis_cache=False))
    saisie.client.appareils.side_effect = lambda *a: b()
    saisie.constructeur, saisie.ref_agora, saisie.info_lue = 1, 'R1', object()
    saisie.interroger()
    assert b.demarre.wait(5)
    saisie.close()
    qtbot.waitUntil(lambda: sip.isdeleted(saisie), timeout=3000)
    b.liberer.set()
    _vide(qtbot)


# ── EveryParts ───────────────────────────────────────────────────────────────

def test_everyparts_signaux_et_textes_d_erreur(qapp, qtbot):
    from src.ui import everyparts_dialog as mod
    from src.utils.everyparts.referentiel import QuotaInsuffisant

    def jouer(fonction):
        vus, tache = [], mod._Tache(fonction)
        tache.progression.connect(lambda i, n, t: vus.append((i, n, t)))
        tache.lot.connect(lambda n: vus.append(('lot', n)))
        tache.termine.connect(lambda r, e: vus.append((r, e)))
        tache.start()
        qtbot.waitUntil(lambda: bool(vus) and len(vus[-1]) == 2 and vus[-1][0] != 'lot', timeout=5000)
        assert tache.wait(5000)
        return vus

    def envoi(avancer):
        avancer(1, 10, "un")
        avancer.lot(5)
        return 'ok'
    assert jouer(envoi) == [(1, 10, "un"), ('lot', 5), ('ok', '')]
    assert jouer(Mock(side_effect=QuotaInsuffisant("quota atteint"))) == [(None, "quota atteint")]
    assert jouer(Mock(side_effect=ValueError("panne"))) == [(None, "ValueError : panne")]


@pytest.fixture
def everyparts(qapp, tmp_path, monkeypatch):
    from src.ui import everyparts_dialog as mod
    from src.utils.everyparts.base import BaseEveryParts
    chemin = str(tmp_path / 'everyparts.db')
    monkeypatch.setattr('src.utils.everyparts.base.chemin_par_defaut', lambda: chemin)
    monkeypatch.setattr(mod, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    base = BaseEveryParts(chemin)
    return lambda: mod.EveryPartsDialog(None, base=base)


def test_everyparts_fermer_puis_rouvrir_pendant_une_tache(everyparts, qtbot):
    from src.ui.everyparts_suivi import ENVOI, suivi
    b, ancienne, nouvelle = Barriere(), Mock(), Mock()
    d = everyparts()
    d.show()
    tache = d._lancer(b, ancienne, nature=ENVOI)
    assert b.demarre.wait(5) and tache in _VIVANTES and d._occupe
    d.close()
    sip.delete(d)
    assert tache.isRunning()
    d2 = everyparts()
    suivi().rattacher(d2._fin_tache(nouvelle))
    b.liberer.set()
    qtbot.waitUntil(lambda: nouvelle.called, timeout=5000)
    nouvelle.assert_called_once_with('fini', '')
    ancienne.assert_not_called()
    _vide(qtbot)
    suite = Mock()                            # une seconde tâche, sur la même fenêtre
    d2._lancer(lambda avancer: 2, suite, nature=ENVOI)
    qtbot.waitUntil(lambda: suite.called, timeout=5000)
    suite.assert_called_once_with(2, '')
    _vide(qtbot)
    d2.close()


def test_everyparts_chargement_complet_arrete_fenetre_fermee(everyparts, qtbot, monkeypatch):
    from src.ui import everyparts_dialog as mod
    b, arrets = Barriere(), []

    def charger(_base, _client, _quota, avancer, annule):
        avancer(3, 9, "page 3")
        b()
        arrets.append(annule())
    monkeypatch.setattr(mod, 'charger_complet', charger)
    monkeypatch.setattr(mod, 'client_compte', lambda _b: None)
    d = everyparts()
    d.chargement_complet()
    d.chargement_complet()
    assert b.demarre.wait(5)
    qtbot.waitUntil(lambda: mod._CHARGEMENT['dernier'] == (3, 9, "page 3"), timeout=5000)
    d.interrompre()
    d.close()
    sip.delete(d)
    b.liberer.set()
    qtbot.waitUntil(lambda: mod._CHARGEMENT['tache'] is None, timeout=5000)
    assert arrets == [True]
    _vide(qtbot)


def test_everyparts_chargement_complet_ecoute_avant_de_demarrer(everyparts, qtbot, monkeypatch):
    """Tâche plus rapide que la fenêtre : sa première page n'est pas perdue."""
    from src.ui import everyparts_dialog as mod
    b, origine = Barriere(), mod.lancer

    def charger(_base, _client, _quota, avancer, _annule):
        avancer(3, 9, "page 3")
        b()
        return Mock(resume=lambda _complet: "Référentiel chargé")

    def lancer_vite(tache):
        origine(tache)
        assert b.demarre.wait(5)              # la page est annoncée avant de rendre la main
        return tache
    monkeypatch.setattr(mod, 'charger_complet', charger)
    monkeypatch.setattr(mod, 'client_compte', lambda _b: None)
    monkeypatch.setattr(mod, 'lancer', lancer_vite)
    d = everyparts()
    d.chargement_complet()
    d.chargement_complet()
    try:
        qtbot.waitUntil(lambda: mod._CHARGEMENT['dernier'] == (3, 9, "page 3"), timeout=3000)
    finally:
        b.liberer.set()                       # un échec ici ne bloque pas les tests suivants
        _vide(qtbot)
    qtbot.waitUntil(lambda: mod._CHARGEMENT['tache'] is None, timeout=5000)
    d.close()


# ── Reprise du site ──────────────────────────────────────────────────────────

@pytest.fixture
def reprise(qapp):
    from src.ui import reprise_site_dialog as mod
    db = MagicMock()
    db.lots_reprise_site.return_value = []
    db.fiches_de_cote_reprise_site.return_value = []
    db.fiches_a_refaire.return_value = []
    service = MagicMock(signature='s')
    service.etat.return_value = {}
    d = mod.RepriseSiteDialog(db, service=service)
    d.show()
    yield d, service, mod
    if not sip.isdeleted(d):
        d.close()


def test_reprise_progression_fin_erreur_et_arret(reprise, qtbot):
    d, service, mod = reprise

    class AnalyseAnnulee(Exception):
        pass
    vus, a_l_ecoute = [], threading.Event()   # la tâche attend que le test écoute sa progression

    def lire(taille, progression, annule):
        assert a_l_ecoute.wait(5)
        progression(2, 4, "fiche 2")
        vus.append(annule())
    service.analyser_lot_suivant.side_effect = lire
    d._analyser_lot()
    tache = d._tache
    textes = []
    tache.progression.connect(lambda i, n, t: textes.append((i, n, t, d.progression.value())))
    a_l_ecoute.set()
    assert not d.bouton_analyser.isEnabled() and d.bouton_annuler.isEnabled()
    qtbot.waitUntil(lambda: d._tache is None, timeout=5000)
    assert vus == [False] and textes == [(2, 4, "fiche 2", 2)]
    assert d.etat.text().startswith("Export entièrement importé")
    assert d.bouton_analyser.isEnabled() and not d.bouton_annuler.isEnabled()

    service.analyser_lot_suivant.side_effect = ValueError("colonne absente")
    d._analyser_lot()
    qtbot.waitUntil(lambda: d._tache is None, timeout=5000)
    assert d.etat.text() == "Lecture impossible : ValueError : colonne absente"

    b = Barriere(erreur=AnalyseAnnulee("arrêt"))
    service.analyser_fiches_de_cote.side_effect = b
    d._analyser_de_cote()
    assert b.demarre.wait(5)
    d._annuler()
    assert d.texte_progression.text() == "Arrêt demandé…"
    b.liberer.set()
    qtbot.waitUntil(lambda: d._tache is None, timeout=5000)
    assert b.annule is True and d.etat.text() == "Lecture arrêtée."
    service.fermer.assert_not_called()
    _vide(qtbot)
    d.close()
    service.fermer.assert_called_once_with()


@pytest.mark.parametrize('erreur', [None, ValueError("panne")])
def test_reprise_fermer_pendant_la_lecture(reprise, qtbot, monkeypatch, erreur):
    d, service, mod = reprise
    b = Barriere(erreur=erreur)
    service.analyser_lot_suivant.side_effect = lambda taille, prog, annule: b(prog, annule)
    suite = Mock()
    monkeypatch.setattr(d, '_lot_analyse', suite)
    d._analyser_lot()
    assert b.demarre.wait(5)
    tache = d._tache
    d.close()
    qtbot.waitUntil(lambda: sip.isdeleted(d), timeout=3000)
    assert tache.isRunning() and tache in _VIVANTES
    service.fermer.assert_not_called()        # la lecture s'en sert encore
    del tache
    gc.collect()
    b.liberer.set()
    qtbot.waitUntil(lambda: service.fermer.called, timeout=5000)
    assert b.annule is True
    _vide(qtbot)
    service.fermer.assert_called_once_with()
    suite.assert_not_called()


def test_reprise_fermer_ferme_le_service_que_seule_la_fenetre_detenait(reprise, qtbot):
    d, _service, _mod = reprise
    b, fermetures = Barriere(), []

    class Service:                            # PyQt ne retient pas l'objet d'une méthode liée
        signature = 's'

        def analyser_lot_suivant(self, _taille, prog, annule):
            return b(prog, annule)

        def fermer(self):
            fermetures.append(1)
    d.service = Service()
    d._analyser_lot()
    assert b.demarre.wait(5)
    d.close()
    qtbot.waitUntil(lambda: sip.isdeleted(d), timeout=3000)
    d.service = d.__dict__['_tache'] = None
    gc.collect()
    b.liberer.set()
    qtbot.waitUntil(lambda: bool(fermetures), timeout=5000)
    _vide(qtbot)


def test_reprise_fermer_a_l_instant_ou_la_lecture_finit(reprise, qtbot):
    """Tâche finie, sa fin pas encore reçue : ni tâche gardée pour toujours, ni
    service laissé ouvert (cas manqué avant le registre commun)."""
    d, service, _mod = reprise
    service.analyser_lot_suivant.side_effect = lambda *_: None
    d._analyser_lot()
    assert d._tache.wait(5000)
    d.close()
    _vide(qtbot)
    assert service.fermer.called


# ── Export des fiches reprises ───────────────────────────────────────────────

@pytest.fixture
def export(qapp):
    from src.ui import export_fiches_reprises_dialog as mod
    service = MagicMock()
    service.dossier.return_value = '/tmp'
    service.produits.return_value = [{'ref_interne': 'R1', 'ref_piece': 'P1', 'id_product': 1,
                                      'lu_le': '', 'exporte_le': ''}]
    d = mod.ExportFichesReprisesDialog(None, service=service)
    d.main_window = Mock()
    d.show()
    yield d, service, mod
    if not sip.isdeleted(d):
        d.close()


def _resultat():
    from src.services.export_fiches_reprises_service import ResultatExport
    return ResultatExport()


def test_export_progression_fin_puis_erreur(export, qtbot):
    d, service, mod = export
    noter = d.main_window.user_interaction_service.add_to_history

    # Le fil part dans d.exporter() : il attend que le test écoute sa progression
    a_l_ecoute = threading.Event()

    def exporter(_p, _d, _s, progression, annule, vers_api=False):
        assert a_l_ecoute.wait(5)
        progression(1, 1, "R1")
        assert annule() is False
        return _resultat()
    service.exporter.side_effect = exporter
    d.exporter()
    textes = []
    d._export.progression.connect(lambda *_: textes.append(d.etat.text()))
    a_l_ecoute.set()
    assert not d.barre.isHidden()
    qtbot.waitUntil(lambda: d._export is None, timeout=5000)
    assert textes == ["Export : R1"] and d.barre.isHidden()
    assert d.etat.text().startswith("Export EveryParts des fiches reprises : ")
    noter.assert_called_once_with(d.etat.text())
    _vide(qtbot)

    service.exporter.side_effect = OSError("disque plein")
    d.exporter()
    qtbot.waitUntil(lambda: d._export is None, timeout=5000)
    assert d.etat.text() == "Export impossible : OSError : disque plein"
    assert d.bouton_exporter.isEnabled() and noter.call_count == 1
    _vide(qtbot)


def test_export_en_echec_fenetre_fermee_note_l_erreur(export, qtbot):
    d, service, mod = export
    noter = d.main_window.user_interaction_service.add_to_history
    b = Barriere(erreur=OSError("disque plein"))
    service.exporter.side_effect = lambda *a, **k: b(a[3], a[4])
    d.exporter()
    assert b.demarre.wait(5)
    d.close()
    qtbot.waitUntil(lambda: sip.isdeleted(d), timeout=3000)
    assert _VIVANTES
    b.liberer.set()
    qtbot.waitUntil(lambda: noter.called, timeout=5000)
    noter.assert_called_once_with(
        "Export EveryParts des fiches reprises impossible : OSError : disque plein")
    assert b.annule is True
    _vide(qtbot)


@pytest.mark.parametrize('erreur, attendu', [
    (None, "Export EveryParts des fiches reprises : "),
    (OSError("disque plein"), "Export EveryParts des fiches reprises impossible : OSError : disque plein")])
def test_export_fini_juste_avant_la_fermeture_garde_sa_note(export, qtbot, erreur, attendu):
    """Fin émise par le fil, pas encore reçue par la fenêtre quand elle se ferme."""
    d, service, mod = export
    noter = d.main_window.user_interaction_service.add_to_history
    service.exporter.side_effect = erreur or (lambda *a, **k: _resultat())
    d.exporter()
    assert d._export.wait(5000)         # fil fini, aucun événement traité ici
    d.close()
    _vide(qtbot)
    assert noter.call_count == 1 and noter.call_args[0][0].startswith(attendu)
