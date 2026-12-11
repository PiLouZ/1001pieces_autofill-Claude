"""
Fenêtre « Compatibilités EveryParts » (menu Site) : référentiel des modèles, quota
du mois, file d'attente et envoi par l'API (src/utils/everyparts/).

- Référentiel : l'export SQL des modèles EveryParts de la boutique (requête à copier),
  chargé dans data/everyparts.db ; sans lui, rien n'entre dans la file et la fiche
  garde son CSV complet.
- File : un produit par ligne (compatibilités en attente, envoyées, refusées).
- « Envoyer la file » : produits ajoutés avant minuit, importés par EveryParts cette
  nuit (environ 1 appel pour 1 000 compatibilités).
- « Synchro forcée et envoi » : la sélection, même ajoutée aujourd'hui
  (1 appel de plus par produit).

Non bloquant : show() + callbacks, jamais exec_() ; chargement et envoi dans un thread
sans parent, gardé dans un ensemble du module (la fenêtre peut se fermer pendant).
"""

import os
from typing import Callable, List, Optional

from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QProgressBar,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from src.core.logger import app_logger
from src.utils.boites import choisir_fichier_a_ouvrir
from src.utils.everyparts.base import REQUETE_EXPORT, BaseEveryParts
from src.utils.everyparts.client import ConfigAbsente, lire_config, quota_configure
from src.utils.everyparts.envoi import a_envoyer, appels_estimes, client_compte, envoyer_file
from .style_manager import StyleManager

_COLONNES = ("N° du produit", "Code", "En attente", "Envoyées", "Refusées", "Ajouté le", "Dernier envoi")
_TACHES = set()


class _Tache(QThread):
    progression = pyqtSignal(int, int, str)
    termine = pyqtSignal(object, str)

    def __init__(self, fonction: Callable):
        super().__init__()
        self.fonction = fonction

    def run(self):
        try:
            self.termine.emit(self.fonction(lambda i, n, t: self.progression.emit(i, n, t)), '')
        except Exception as e:
            app_logger.error(f"[EveryParts] {type(e).__name__} : {e}", exc_info=True)
            self.termine.emit(None, f"{type(e).__name__} : {e}")


def _date(texte: str) -> str:
    """« 2026-12-10 12:52:03 » → « 10/12/2026 12:52 »."""
    if len(texte or '') < 16:
        return texte or ''
    return f"{texte[8:10]}/{texte[5:7]}/{texte[:4]} {texte[11:16]}"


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
        self.jeton, self.quota = False, quota_configure()
        self.setWindowTitle("Compatibilités EveryParts")
        self.resize(860, 560)
        self._construire()
        self.charger()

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
        copier = QPushButton("Copier la requête SQL")
        copier.setToolTip("Export des modèles EveryParts de la boutique (préfixe emg_) : "
                          "à exécuter puis enregistrer en CSV, en-têtes en première ligne")
        copier.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        copier.clicked.connect(self.copier_requete)
        self.bouton_charger = QPushButton("Charger l'export…")
        self.bouton_charger.setStyleSheet(StyleManager.SECONDARY_COMPACT_BUTTON)
        self.bouton_charger.clicked.connect(self.choisir_export)
        ligne_ref.addWidget(copier)
        ligne_ref.addWidget(self.bouton_charger)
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

        self.barre = QProgressBar()
        self.barre.setStyleSheet(StyleManager.BARRE_PROGRESSION_DISCRETE)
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
        nb = self.base.nb_modeles()
        if nb:
            self.texte_referentiel.setText(
                f"Référentiel : <b>{nb:,}</b> modèles EveryParts".replace(',', ' ')
                + f" (export {self.base.meta('export_fichier') or ''}, chargé le "
                  f"{_date(self.base.meta('export_le') or '')})")
        else:
            self.texte_referentiel.setText("<b>Référentiel absent</b> : copiez la requête SQL, exportez "
                                           "le résultat en CSV puis chargez-le. Sans lui, les fiches "
                                           "gardent leur CSV complet.")
        self.produits = self.base.produits_en_file()
        self.table.setRowCount(len(self.produits))
        for i, p in enumerate(self.produits):
            valeurs = (str(p['id_product']), p['code'], str(p['attente']), str(p['envoyees']),
                       str(p['refusees']), _date(p['ajoute_le']), _date(p['traite_le']))
            for col, valeur in enumerate(valeurs):
                item = QTableWidgetItem(valeur)
                if p['erreur']:
                    item.setToolTip(p['erreur'])
                self.table.setItem(i, col, item)
        self._maj_quota()
        self._activer()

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
        libre = not self._occupe
        prets, reportes, nb = a_envoyer(self.base)
        self.bouton_envoyer.setText(f"Envoyer la file ({nb})")
        self.bouton_envoyer.setEnabled(libre and self.jeton and nb > 0)
        a_forcer = [p for p in sel if p['attente']]
        self.bouton_forcer.setEnabled(libre and self.jeton and bool(a_forcer))
        self.bouton_retirer.setEnabled(libre and any(p['attente'] or p['refusees'] for p in sel))
        self.bouton_remettre.setEnabled(libre and any(p['refusees'] for p in sel))
        self.bouton_charger.setEnabled(libre)
        if libre:
            texte = (f"{nb} compatibilité(s) prête(s) pour {len(prets)} produit(s), environ "
                     f"{appels_estimes(nb)} appel(s)" if nb else "Rien à envoyer pour l'instant.")
            if reportes:
                texte += f" · {len(reportes)} produit(s) ajouté(s) depuis minuit : demain, ou synchro forcée"
            self.etat.setText(texte)
            self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)

    def _signaler(self, texte: str, style=StyleManager.TEXTE_SECONDAIRE):
        self.etat.setText(texte)
        self.etat.setStyleSheet(style)

    def _historique(self, texte: str):
        historique = getattr(self.main_window, 'user_interaction_service', None)
        if historique is not None:
            historique.add_to_history(texte)

    # --- Référentiel ---------------------------------------------------------------------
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
                         chemin, lambda n: avancer(n, 0, f"{n:,} modèles lus".replace(',', ' '))),
                     self._export_charge)

    def _export_charge(self, nb, erreur: str):
        if erreur:
            self._signaler(f"Export non chargé : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
        else:
            self._signaler(f"{nb:,} modèles EveryParts chargés.".replace(',', ' '), StyleManager.TEXTE_SUCCES)
            self._historique(f"EveryParts : référentiel de {nb:,} modèles chargé".replace(',', ' '))
        self.charger()

    # --- File -----------------------------------------------------------------------------
    def retirer(self):
        n = sum(self.base.retirer(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{n} compatibilité(s) retirée(s) de la file.")

    def remettre(self):
        n = sum(self.base.remettre_en_file(p['id_product']) for p in self.selection())
        self.charger()
        self._signaler(f"{n} compatibilité(s) remise(s) en file.")

    def envoyer(self, forcer: bool):
        ids = [p['id_product'] for p in self.selection() if p['attente']] if forcer else []
        base, quota = self.base, self.quota
        self._signaler("Envoi à EveryParts…")
        app_logger.info(f"[EveryParts] envoi de la file{' (synchro forcée : ' + str(ids) + ')' if ids else ''}")
        self._lancer(lambda avancer: envoyer_file(base, client_compte(base), quota, forcer=ids,
                                                  progression=avancer),
                     self._envoye)

    def _envoye(self, res, erreur: str):
        if erreur:
            self._signaler(f"Envoi impossible : {erreur}", StyleManager.TEXTE_ERREUR_SOMBRE)
            self.charger()
            return
        resume = res.resume()
        app_logger.info(f"[EveryParts] {resume}")
        self._historique(f"EveryParts : {resume}"
                         + ''.join(f"\n[!] {e}" for e in res.erreurs[:5]))
        self.charger()
        self._signaler(resume, StyleManager.TEXTE_ERREUR_SOMBRE if (res.erreurs or res.arret)
                       else StyleManager.TEXTE_SUCCES)

    # --- Tâche de fond ------------------------------------------------------------------------
    def _lancer(self, fonction: Callable, suite: Callable):
        self._occupe = True
        self._activer()
        self.barre.setVisible(True)
        self.barre.setRange(0, 0)
        tache = _Tache(fonction)

        def _progression(i, n, texte):
            if _vivant(self):
                if n:
                    self.barre.setRange(0, n)
                    self.barre.setValue(i)
                self.etat.setText(texte)

        def _fin(resultat, erreur):
            if not _vivant(self):
                return
            self._occupe = False
            self.barre.setVisible(False)
            suite(resultat, erreur)

        tache.progression.connect(_progression)
        tache.termine.connect(_fin)
        tache.finished.connect(lambda: _TACHES.discard(tache))
        _TACHES.add(tache)
        tache.start()
