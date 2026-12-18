"""
« Chercher une fiche du site » : depuis le bandeau de la fenêtre « Fiche PrestaShop
et Cogilog » (src/ui/agora_fiche.py), quand l'anti-doublon n'a pas trouvé la fiche à
mettre à jour (référence d'une autre forme, code mal formé…).

Un seul champ : un n° de fiche, un morceau de référence ou des mots du nom
(SitePrestaShop.chercher_fiches). La fiche choisie rejoint la liste « Mettre à jour
n° … » du bandeau : la suite est la mise à jour habituelle, bloc par bloc.
Non bloquant : show() + callback, appel au site dans un thread (conventions du projet).
"""

import html
from typing import Callable, List

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from src.utils.pluriel import accorder
from .style_manager import StyleManager


class ChercherFicheDialog(QDialog):
    """Recherche d'une fiche du site ; `sur_choix(produit)` reçoit la fiche choisie."""

    COLONNES = ("N°", "Référence", "Nom", "État")

    def __init__(self, parent, site, sur_choix: Callable, texte: str = '', lancer: Callable = None):
        super().__init__(parent)
        self.site, self.sur_choix = site, sur_choix
        # lancer(fonction, suite) : appel au site hors du thread Qt (remplaçable dans les tests)
        self.lancer = lancer or self._lancer_tache
        self.produits: List = []
        env = site.client.environnement
        self.setWindowTitle(f"Chercher une fiche du site ({env})")
        self.resize(760, 460)
        pose = QVBoxLayout(self)
        aide = QLabel("N° de fiche, morceau de référence ou mots du nom. "
                      "La fiche choisie sera mise à jour, après comparaison bloc par bloc.")
        aide.setWordWrap(True)
        aide.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        pose.addWidget(aide)
        ligne = QHBoxLayout()
        self.champ = QLineEdit(texte)
        self.champ.setPlaceholderText("ex. 18056, AA2294, joint de porte")
        self.champ.setClearButtonEnabled(True)
        self.champ.returnPressed.connect(self.chercher)
        ligne.addWidget(self.champ, 1)
        self.bouton_chercher = QPushButton("Chercher")
        self.bouton_chercher.setStyleSheet(StyleManager.SECONDARY_ACTION_BUTTON)
        self.bouton_chercher.setAutoDefault(False)
        self.bouton_chercher.clicked.connect(self.chercher)
        ligne.addWidget(self.bouton_chercher)
        pose.addLayout(ligne)
        self.resultats = QTreeWidget()
        self.resultats.setHeaderLabels(self.COLONNES)
        self.resultats.setRootIsDecorated(False)
        self.resultats.setSelectionMode(QAbstractItemView.SingleSelection)
        self.resultats.header().setSectionResizeMode(2, QHeaderView.Stretch)
        self.resultats.setColumnWidth(0, 70)
        self.resultats.setColumnWidth(1, 190)
        self.resultats.itemSelectionChanged.connect(self._maj_boutons)
        self.resultats.itemDoubleClicked.connect(lambda *_: self.choisir())
        pose.addWidget(self.resultats, 1)
        pied = QHBoxLayout()
        self.etat = QLabel()
        self.etat.setStyleSheet(StyleManager.TEXTE_SECONDAIRE)
        pied.addWidget(self.etat, 1)
        self.bouton_voir = QPushButton("Voir sur le site")
        self.bouton_voir.setAutoDefault(False)
        self.bouton_voir.clicked.connect(self._voir)
        pied.addWidget(self.bouton_voir)
        annuler = QPushButton("Annuler")
        annuler.setAutoDefault(False)
        annuler.clicked.connect(self.close)
        pied.addWidget(annuler)
        self.bouton_choisir = QPushButton("Mettre à jour cette fiche")
        self.bouton_choisir.setStyleSheet(StyleManager.PRIMARY_ACTION_BUTTON)
        self.bouton_choisir.setAutoDefault(False)
        self.bouton_choisir.clicked.connect(self.choisir)
        pied.addWidget(self.bouton_choisir)
        pose.addLayout(pied)
        self._maj_boutons()
        self.champ.selectAll()

    # --- Recherche ---------------------------------------------------------------------------
    def _lancer_tache(self, fonction: Callable, suite: Callable):
        from .agora_fiche import lancer_tache       # suite ignorée si la fenêtre est fermée entre-temps
        lancer_tache(fonction, suite, self)

    def chercher(self):
        texte = self.champ.text().strip()
        if not texte:
            self.etat.setText("Tapez un n° de fiche, une référence ou des mots du nom.")
            return
        self.bouton_chercher.setEnabled(False)
        self.etat.setText("Recherche sur le site…")
        site = self.site
        self.lancer(lambda: site.chercher_fiches(texte), self._trouve)

    def _trouve(self, produits, erreur: str):
        self.bouton_chercher.setEnabled(True)
        if erreur:
            self.etat.setText(f"Site injoignable : {erreur}")
            return
        self.afficher(produits or [])

    def afficher(self, produits: List):
        self.produits = list(produits)
        self.resultats.clear()
        for p in self.produits:
            ligne = QTreeWidgetItem([str(p.id), p.reference, p.nom,
                                     "active" if p.actif else "désactivée"])
            ligne.setToolTip(2, html.escape(p.nom))
            self.resultats.addTopLevelItem(ligne)
        if self.produits:
            self.resultats.setCurrentItem(self.resultats.topLevelItem(0))
            self.etat.setText(accorder(len(self.produits), 'fiche trouvée', 'fiches trouvées'))
        else:
            self.etat.setText("Aucune fiche trouvée.")
        self._maj_boutons()

    # --- Choix -------------------------------------------------------------------------------
    def selection(self):
        ligne = self.resultats.currentItem()
        if ligne is None or not ligne.isSelected():
            return None
        return self.produits[self.resultats.indexOfTopLevelItem(ligne)]

    def _maj_boutons(self):
        choisie = self.selection() is not None
        self.bouton_choisir.setEnabled(choisie)
        self.bouton_voir.setEnabled(choisie and bool(getattr(self.site.client, 'url', '')))

    def _voir(self):
        from src.utils.prestashop.site import liens_fiche
        produit = self.selection()
        if produit is not None:
            url, *_ = liens_fiche(self.site.client.url, produit.id, '')[-1]
            QDesktopServices.openUrl(QUrl(url))

    def choisir(self):
        produit = self.selection()
        if produit is None:
            return
        self.close()
        self.sur_choix(produit)
