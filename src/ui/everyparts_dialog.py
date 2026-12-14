"""
Fenêtre « Compatibilités EveryParts » (menu Site) : référentiel des modèles, quota
du mois, file d'attente et envoi par l'API (src/utils/everyparts/).

- Référentiel, lu dans l'API EveryParts (à la source) :
  « Mettre à jour » relit les modèles créés depuis la dernière lecture (1 appel en général,
  fait aussi tout seul avant l'envoi de la file) ; « Chargement complet » relit toute la
  liste (≈ 76 appels, ≈ 2 h 20, en arrière-plan, repris s'il est interrompu). En secours,
  menu « Export SQL » : un export de la base de la boutique se charge en quelques secondes.
  Sans référentiel, rien n'entre dans la file et la fiche garde son CSV complet.
- File : un produit par ligne (compatibilités en attente, envoyées, refusées).
- « Envoyer la file » : fiches ajoutées avant minuit, importées par EveryParts cette
  nuit, et fiches reprises du site (rattrapage, depuis « Exporter les fiches reprises ») :
  environ 1 appel pour 1 000 compatibilités ; les fiches d'abord, le rattrapage avec le
  quota qui reste (réserve gardée pour les fiches du mois).
- « Synchro forcée et envoi » : la sélection, même ajoutée aujourd'hui
  (1 appel de plus par produit).

Non bloquant : show() + callbacks, jamais exec_() ; chargements et envoi dans un thread
sans parent, gardé par le module : la fenêtre peut se fermer pendant un chargement complet,
une fenêtre rouverte le retrouve.
"""

import os
import threading
import time
from typing import Callable, List, Optional

from PyQt5.QtCore import QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
)

from src.core.logger import app_logger
from src.utils.boites import choisir_fichier_a_ouvrir
from src.utils.everyparts.base import REQUETE_EXPORT, BaseEveryParts
from src.utils.everyparts.client import ConfigAbsente, lire_config, quota_configure
from src.utils.everyparts.envoi import (RESERVE, a_envoyer, appels_estimes, attente_estimee, client_compte,
                                        envoyer_file)
from src.utils.everyparts.referentiel import (QuotaInsuffisant, appels_chargement_complet,
                                              charger_complet, maj_recente, mettre_a_jour)
from .style_manager import StyleManager
from src.utils.pluriel import accorder

_COLONNES = ("N° du produit", "Code", "Origine", "En attente", "Envoyées", "Refusées", "Ajouté le",
             "Dernier envoi")
_TACHES = set()
_CHARGEMENT = {'tache': None, 'dernier': (0, 0, ''), 'arret': None}   # chargement complet en cours


class _Tache(QThread):
    progression = pyqtSignal(int, int, str)
    lot = pyqtSignal(int)                    # un lot part : son attente s'affiche
    termine = pyqtSignal(object, str)

    def __init__(self, fonction: Callable):
        super().__init__()
        self.fonction = fonction

    def run(self):
        try:
            def avancer(i, n, t):
                self.progression.emit(i, n, t)
            avancer.lot = self.lot.emit          # appelé juste avant l'envoi d'un lot
            self.termine.emit(self.fonction(avancer), '')
        except QuotaInsuffisant as e:
            self.termine.emit(None, str(e))
        except Exception as e:
            app_logger.error(f"[EveryParts] {type(e).__name__} : {e}", exc_info=True)
            self.termine.emit(None, f"{type(e).__name__} : {e}")


def _date(texte: str) -> str:
    """« 2026-12-10 12:52:03 » → « 10/12/2026 12:52 »."""
    if len(texte or '') < 16:
        return texte or ''
    return f"{texte[8:10]}/{texte[5:7]}/{texte[:4]} {texte[11:16]}"


def _nombre(n: int) -> str:
    return f"{n:,}".replace(',', ' ')


def _duree(secondes: float) -> str:
    s = int(secondes)
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def _vivant(widget) -> bool:
    from PyQt5 import sip
    return widget is not None and not sip.isdeleted(widget)


class EveryPartsDialog(QDialog):
    """Référentiel, quota et file d'attente des compatibilités EveryParts."""

    def __init__(self, main_window=None, base: Optional[BaseEveryParts] = None):
        super().__init__(main_window)
        self.main_window = main_window
        self.base = base or BaseEveryParts()
        self.produits: List[dict] = []
        self._occupe = False
        self._confirmer_complet = False
        self._lot = None                         # (départ de la barre, taille, début, texte)
        self._minuterie = QTimer(self)
        self._minuterie.setInterval(500)
        self._minuterie.timeout.connect(self._tic_lot)
        self.jeton, self.quota = False, quota_configure()
        self.setWindowTitle("Compatibilités EveryParts")
        self.resize(900, 580)
        self._construire()
        self.charger()
        self._rattacher_chargement()

    # --- Construction -----------------------------------------------------------------
    def _construire(self):
        l = QVBoxLayout(self)
        aide = QLabel("Les appareils des fiches créées en production, retrouvés dans le référentiel "
                      "EveryParts, attendent ici. EveryParts importe les produits de PrestaShop chaque "
                      "nuit à minuit : le lendemain, « Envoyer la file » les envoie tous ensemble, "
                      "par lots de 1 000. Les autres lignes partent dans le CSV habituel.")
        aide.setWordWrap(True)
        aide.setStyleSheet(StyleManager.BANDEAU_INFO)
        l.addWidget(aide)

        ligne_ref = QHBoxLayout()
        self.texte_referentiel = QLabel()
        self.texte_referentiel.setWordWrap(True)
        ligne_ref.addWidget(self.texte_referentiel, 1)
        self.bouton_maj = QPushButton("Mettre à jour")
        self.bouton_maj.setToolTip("Lit dans l'API les modèles créés depuis la dernière lecture "
                                   "(1 appel en général ; fait aussi avant chaque envoi de la file)")
        self.bouton_maj.clicked.connect(self.mettre_a_jour)
        self.bouton_complet = QPushButton("Chargement complet…")
        self.bouton_complet.clicked.connect(self.chargement_complet)
        self.bouton_arreter = QPushButton("Interrompre")
        self.bouton_arreter.setToolTip("Arrête le chargement après la page en cours ; il reprendra là")
        self.bouton_arreter.clicked.connect(self.interrompre)
        self.bouton_arreter.setVisible(False)
        self.bouton_sql = QToolButton()
        self.bouton_sql.setText("Export SQL")
        self.bouton_sql.setToolTip("En secours : charger un export de la base de la boutique (quelques secondes)")
        self.bouton_sql.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.bouton_sql)
        menu.addAction("Copier la requête SQL", self.copier_requete)
        menu.addAction("Charger un export SQL…", self.choisir_export)
        self.bouton_sql.setMenu(menu)
        for b in (self.bouton_maj, self.bouton_complet, self.bouton_arreter):
            b.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
            ligne_ref.addWidget(b)
        self.bouton_sql.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        ligne_ref.addWidget(self.bouton_sql)
        l.addLayout(ligne_ref)

        self.texte_quota = QLabel()
        l.addWidget(self.texte_quota)

        self.table = QTableWidget(0, len(_COLONNES))
        self.table.setHorizontalHeaderLabels(_COLONNES)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._activer)
        l.addWidget(self.table, 1)

        self.barre = QProgressBar()             # style global : bleu, bien visible pendant l'envoi
        self.barre.setVisible(False)
        l.addWidget(self.barre)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        l.addWidget(self.etat)

        pied = QHBoxLayout()
        self.bouton_retirer = QPushButton("Retirer de la file")
        self.bouton_retirer.setToolTip("Retire de la file ce qui n'est pas encore envoyé pour la sélection")
        self.bouton_retirer.clicked.connect(self.retirer)
        self.bouton_remettre = QPushButton("Remettre en file")
        self.bouton_remettre.setToolTip("Compatibilités en erreur de la sélection repassées en attente")
        self.bouton_remettre.clicked.connect(self.remettre)
        for b in (self.bouton_retirer, self.bouton_remettre):
            b.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
            pied.addWidget(b)
        pied.addStretch(1)
        self.bouton_forcer = QPushButton("Synchro forcée et envoi")
        self.bouton_forcer.setToolTip("Pour la sélection, même ajoutée aujourd'hui : EveryParts relit "
                                      "le produit dans PrestaShop (1 appel par produit), puis l'envoi suit")
        self.bouton_forcer.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_forcer.clicked.connect(lambda: self.envoyer(forcer=True))
        self.bouton_envoyer = QPushButton("Envoyer la file")
        self.bouton_envoyer.setToolTip("Produits ajoutés avant minuit, déjà importés par EveryParts")
        self.bouton_envoyer.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton_envoyer.clicked.connect(lambda: self.envoyer(forcer=False))
        fermer = QPushButton("Fermer")
        fermer.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        fermer.clicked.connect(self.close)
        for b in (self.bouton_forcer, self.bouton_envoyer, fermer):
            pied.addWidget(b)
        l.addLayout(pied)

    # --- Affichage ----------------------------------------------------------------------
    def charger(self):
        self._maj_referentiel()
        self.produits = self.base.produits_en_file()
        self.table.setRowCount(len(self.produits))
        for i, p in enumerate(self.produits):
            valeurs = (str(p['id_product']), p['code'],
                       "Rattrapage" if p.get('origine') == 'reprise' else "Fiche", str(p['attente']), str(p['envoyees']),
                       str(p['refusees']), _date(p['ajoute_le']), _date(p['traite_le']))
            for col, valeur in enumerate(valeurs):
                item = QTableWidgetItem(valeur)
                if p['erreur']:
                    item.setToolTip(p['erreur'])
                self.table.setItem(i, col, item)
        self._maj_quota()
        self._activer()

    def _maj_referentiel(self):
        nb, b = self.base.nb_modeles(), self.base
        if not nb:
            texte = ("<b>Référentiel vide</b> : lancez le <b>Chargement complet</b> (ou, en secours, "
                     "chargez un export SQL). Sans lui, les fiches gardent leur CSV complet.")
        else:
            source = "l'API EveryParts" if b.meta('source') == 'API' else f"un export SQL ({b.meta('export_fichier') or ''})"
            texte = (f"Référentiel : <b>{_nombre(nb)}</b> modèles, chargés depuis {source} le "
                     f"{_date(b.meta('charge_le') or b.meta('export_le') or '')}")
            if b.meta('maj_le'):
                texte += f", mis à jour le {_date(b.meta('maj_le'))}"
        if b.meta('charge_position') is not None and _CHARGEMENT['tache'] is None:
            texte += (f"<br>Chargement complet interrompu à {_nombre(int(b.meta('charge_position') or 0))} "
                      f"modèles : « Chargement complet… » le reprend.")
        self.texte_referentiel.setText(texte)

    def _maj_quota(self):
        try:
            _, _, quota = lire_config()
            jeton = True
        except ConfigAbsente:
            quota, jeton = quota_configure(), False
        appels = self.base.appels_du_mois()
        self.quota = quota
        texte = f"Appels à l'API ce mois-ci : <b>{appels}</b> sur {quota}"
        style = StyleManager.TEXTE_AVERTISSEMENT if appels >= 0.8 * quota else StyleManager.TEXTE_SECONDAIRE
        if not jeton:
            texte += " · <b>jeton absent</b> (data/everyparts.env : EP_TOKEN=…)"
            style = StyleManager.TEXTE_AVERTISSEMENT
        self.jeton = jeton
        self.texte_quota.setText(texte)
        self.texte_quota.setStyleSheet(style)

    def selection(self) -> List[dict]:
        lignes = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.produits[i] for i in lignes]

    def _activer(self):
        sel = self.selection()
        charge = _CHARGEMENT['tache'] is not None
        libre = not self._occupe and not charge
        prets, reportes, nb = a_envoyer(self.base)
        self.bouton_envoyer.setText(f"Envoyer la file ({nb})")
        self.bouton_envoyer.setEnabled(libre and self.jeton and nb > 0)
        self.bouton_forcer.setEnabled(libre and self.jeton and any(p['attente'] for p in sel))
        self.bouton_retirer.setEnabled(libre and any(p['attente'] or p['refusees'] for p in sel))
        self.bouton_remettre.setEnabled(libre and any(p['refusees'] for p in sel))
        self.bouton_maj.setEnabled(libre and self.jeton and self.base.nb_modeles() > 0)
        self.bouton_complet.setEnabled(libre and self.jeton)
        self.bouton_complet.setVisible(not charge)
        self.bouton_arreter.setVisible(charge)
        self.bouton_sql.setEnabled(libre)
        if not self._confirmer_complet:
            reprise = self.base.meta('charge_position') is not None
            self.bouton_complet.setText("Reprendre le chargement…" if reprise else "Chargement complet…")
            self.bouton_complet.setToolTip(
                f"Relit toute la liste des modèles dans l'API : environ {appels_chargement_complet(self.base)} "
                f"appels et 2 h 20, en arrière-plan (la fenêtre peut se fermer)")
        if libre:
            texte = (f"{accorder(nb, 'compatibilité prête')} pour {accorder(len(prets), 'produit')}, environ "
                     f"{accorder(appels_estimes(nb, nb_produits=len(prets)), 'appel')} ; le rattrapage garde "
                     f"une réserve de {RESERVE} appels pour les fiches du mois" if nb
                     else "Rien à envoyer pour l'instant.")
            if reportes:
                texte += f" · {accorder(len(reportes), 'produit ajouté')} depuis minuit : demain, ou synchro forcée"
            self.etat.setText(texte)
            self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)

    def _signaler(self, texte: str, style=StyleManager.TEXTE_SECONDAIRE):
        self.etat.setText(texte)
        self.etat.setStyleSheet(style)

    def _historique(self, texte: str):
        historique = getattr(self.main_window, 'user_interaction_service', None)
        if historique is not None:
            historique.add_to_history(texte)

    # --- Référentiel par l'API ---------------------------------------------------------------
    def mettre_a_jour(self):
        base, quota = self.base, self.quota
        self._signaler("Mise à jour du référentiel…")
        self._lancer(lambda avancer: mettre_a_jour(base, client_compte(base), quota, avancer),
                     lambda res, erreur: self._referentiel_fini(res, erreur, complet=False))

    def chargement_complet(self):
        """Premier clic : le coût affiché ; second clic : le chargement part."""
        if not self._confirmer_complet:
            self._confirmer_complet = True
            appels = appels_chargement_complet(self.base)
            self.bouton_complet.setText(f"Confirmer ({appels} appels)")
            self._signaler(f"Chargement complet : environ {accorder(appels, 'appel')} sur les "
                           f"{self.quota - self.base.appels_du_mois()} qui restent ce mois-ci, et 2 h 20 environ, "
                           "en arrière-plan. Le référentiel actuel reste utilisé jusqu'à la fin. "
                           "Cliquez sur « Confirmer » pour lancer.", StyleManager.TEXTE_AVERTISSEMENT)
            return
        self._confirmer_complet = False
        base, quota = self.base, self.quota
        arret = threading.Event()
        _CHARGEMENT['arret'] = arret
        app_logger.info("[EveryParts] chargement complet du référentiel")
        tache = self._lancer(lambda avancer: charger_complet(base, client_compte(base), quota, avancer,
                                                             arret.is_set),
                             self._complet_fini, garder=False)
        _CHARGEMENT['tache'] = tache
        _CHARGEMENT['dernier'] = (0, 0, "Chargement complet du référentiel…")
        tache.progression.connect(lambda i, n, t: _CHARGEMENT.__setitem__('dernier', (i, n, t)))
        tache.finished.connect(lambda: _CHARGEMENT.update(tache=None, arret=None))
        self._occupe = False                    # le reste de la fenêtre reste utilisable en lecture
        self._activer()

    def interrompre(self):
        if _CHARGEMENT['arret'] is not None:
            _CHARGEMENT['arret'].set()
            self._signaler("Arrêt demandé : le chargement s'arrête après la page en cours (jusqu'à 2 minutes).")

    def _rattacher_chargement(self):
        """Fenêtre rouverte pendant un chargement complet : sa progression s'affiche ici."""
        tache = _CHARGEMENT['tache']
        if tache is None:
            return
        self._suivre(tache, self._complet_fini)
        i, n, texte = _CHARGEMENT['dernier']
        self._progresser(i, n, texte)
        self._activer()

    def _complet_fini(self, res, erreur: str):
        _CHARGEMENT.update(tache=None, arret=None)
        self._referentiel_fini(res, erreur, complet=True)

    def _referentiel_fini(self, res, erreur: str, complet: bool):
        self.charger()
        if erreur:
            self._signaler(f"Référentiel non {'chargé' if complet else 'mis à jour'} : {erreur}",
                           StyleManager.TEXTE_ERREUR_SOMBRE)
        else:
            resume = res.resume(complet)
            app_logger.info(f"[EveryParts] {resume}")
            self._historique(f"EveryParts : {resume}")
            self._signaler(resume, StyleManager.TEXTE_SUCCES if res.termine else StyleManager.TEXTE_AVERTISSEMENT)

    # --- Référentiel par export SQL (secours) ------------------------------------------------
    def copier_requete(self):
        QApplication.clipboard().setText(REQUETE_EXPORT)
        self._signaler("Requête copiée : exécutez-la sur la base de la boutique, puis enregistrez "
                       "le résultat en CSV (en-têtes en première ligne) et chargez-le ici.")

    def choisir_export(self):
        choisir_fichier_a_ouvrir(self, "Export des modèles EveryParts", os.path.expanduser('~'),
                                 "Fichiers CSV (*.csv *.txt)", self.charger_export, natif=False)

    def charger_export(self, chemin: str):
        if not chemin:
            return
        self._signaler(f"Chargement de {os.path.basename(chemin)}…")
        self._lancer(lambda avancer: self.base.charger_export(
                         chemin, lambda n: avancer(n, 0, f"{_nombre(n)} modèles lus")),
                     self._export_charge)

    def _export_charge(self, nb, erreur: str):
        self.charger()
        if erreur:
            self._signaler(f"Export non chargé : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
        else:
            self._signaler(f"{_nombre(nb)} modèles EveryParts chargés depuis l'export SQL.", StyleManager.TEXTE_SUCCES)
            self._historique(f"EveryParts : référentiel de {_nombre(nb)} modèles chargé depuis un export SQL")

    # --- File -----------------------------------------------------------------------------
    def retirer(self):
        n = sum(self.base.retirer(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{accorder(n, 'compatibilité retirée')} de la file.")

    def remettre(self):
        n = sum(self.base.remettre_en_file(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{accorder(n, 'compatibilité remise')} en file.")

    def envoyer(self, forcer: bool):
        """Le référentiel est d'abord mis à jour s'il ne l'a pas été depuis 12 heures."""
        ids = [p['id_product'] for p in self.selection() if p['attente']] if forcer else []
        base, quota = self.base, self.quota
        self._signaler("Envoi à EveryParts…")
        app_logger.info(f"[EveryParts] envoi de la file{' (synchro forcée : ' + str(ids) + ')' if ids else ''}")

        def envoi(avancer):
            client = client_compte(base)
            if base.nb_modeles() and not maj_recente(base):
                try:
                    mettre_a_jour(base, client, quota, avancer)
                except Exception as e:
                    app_logger.warning(f"[EveryParts] mise à jour du référentiel avant l'envoi : {e}")
            return envoyer_file(base, client, quota, forcer=ids, progression=avancer,
                                debut_lot=getattr(avancer, 'lot', None))
        self._lancer(envoi, self._envoye)

    def _envoye(self, res, erreur: str):
        if erreur:
            self._signaler(f"Envoi impossible : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
            self.charger()
            return
        resume = res.resume()
        app_logger.info(f"[EveryParts] {resume}")
        self._historique(f"EveryParts : {resume}" + ''.join(f"\n[!] {e}" for e in res.erreurs[:5]))
        self.charger()
        self._signaler(resume, StyleManager.TEXTE_ERREUR_SOMBRE if (res.erreurs or res.arret)
                       else StyleManager.TEXTE_AVERTISSEMENT if res.coupees else StyleManager.TEXTE_SUCCES)

    # --- Tâche de fond ------------------------------------------------------------------------
    def _debut_lot(self, taille: int):
        """Un lot part : EveryParts l'enregistre pendant l'appel (jusqu'à 2 minutes). La barre
        avance d'après la durée prévue, sans dépasser 95 % avant la réponse."""
        if not _vivant(self) or taille <= 0:
            return
        depart = self.barre.value() if self.barre.maximum() > 0 else 0
        self._lot = (depart, taille, time.monotonic(), f"Envoi de {accorder(taille, 'compatibilité')}")
        self._tic_lot()
        self._minuterie.start()

    def _tic_lot(self):
        if not _vivant(self) or self._lot is None:
            self._minuterie.stop()
            return
        depart, taille, debut, texte = self._lot
        ecoule = time.monotonic() - debut
        prevu = attente_estimee(taille)
        if self.barre.maximum() > 0:
            fait = min(0.95, ecoule / prevu) if prevu else 0.95
            self.barre.setValue(min(self.barre.maximum(), depart + int(taille * fait)))
        self.etat.setText(f"{texte} : {_duree(ecoule)} sur environ {_duree(prevu)}. "
                          "EveryParts les enregistre une à une pendant l'appel, patience…")

    def _arreter_lot(self):
        self._lot = None
        self._minuterie.stop()

    def _progresser(self, i, n, texte):
        if not _vivant(self):
            return
        self._arreter_lot()
        self.barre.setVisible(True)
        if n:
            self.barre.setRange(0, n)
            self.barre.setValue(min(i, n))
        else:
            self.barre.setRange(0, 0)
        self.etat.setText(texte)

    def _suivre(self, tache: QThread, suite: Callable, garder: bool = True):
        def _fin(resultat, erreur):
            if not _vivant(self):
                return
            if garder:
                self._occupe = False
            self._arreter_lot()
            self.barre.setVisible(False)
            suite(resultat, erreur)
        tache.progression.connect(self._progresser)
        tache.lot.connect(self._debut_lot)
        tache.termine.connect(_fin)

    def _lancer(self, fonction: Callable, suite: Callable, garder: bool = True) -> QThread:
        """`garder` : la fenêtre reste occupée jusqu'à la fin (sauf chargement complet)."""
        if garder:
            self._occupe = True
        self._activer()
        self._progresser(0, 0, self.etat.text())
        tache = _Tache(fonction)
        self._suivre(tache, suite, garder)
        tache.finished.connect(lambda: _TACHES.discard(tache))
        _TACHES.add(tache)
        tache.start()
        return tache
