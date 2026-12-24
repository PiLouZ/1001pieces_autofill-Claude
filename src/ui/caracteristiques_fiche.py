"""
Caractéristiques de la fiche PrestaShop et Cogilog (src/ui/agora_fiche.py) :
  - ChampValeurs : liste à recherche acceptant plusieurs valeurs (« + » garde la valeur
    et vide la liste pour en saisir une autre) ;
  - PanneauCaracteristiques : les caractéristiques du site hors types de pièce et
    d'appareil (qui sont dans la carte Classement), sur deux colonnes. Les sous-types
    (carte, filtre, pompe) suivent le type de pièce, le reste vient par « Ajouter… ».
    Repliées à l'ouverture : une ligne résume les valeurs, « Afficher » montre les champs.
"""

import html
from typing import Callable, Dict, List, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
                             QVBoxLayout, QWidget)

from src.utils.prestashop import caracteristiques as carac
from src.utils.text_utils import cle_tri_naturel
from .style_manager import StyleManager


class ChampValeurs(QWidget):
    """Une caractéristique : la liste (1re valeur) et, dessous, les valeurs en plus."""

    modifie = pyqtSignal()

    def __init__(self, combo: QComboBox, nom: str, parent=None):
        super().__init__(parent)
        self.combo, self.en_plus = combo, []
        combo.setAccessibleName(nom)
        pose = QVBoxLayout(self)
        pose.setContentsMargins(0, 0, 0, 0)
        pose.setSpacing(2)
        ligne = QHBoxLayout()
        ligne.setSpacing(4)
        ligne.addWidget(combo, 1)
        self.bouton_plus = QPushButton("+")
        self.bouton_plus.setAutoDefault(False)
        self.bouton_plus.setStyleSheet(StyleManager.LIEN_ACTION)
        self.bouton_plus.setToolTip("Garder cette valeur et en ajouter une autre")
        self.bouton_plus.setAccessibleName(f"Ajouter une valeur : {nom}")
        self.bouton_plus.clicked.connect(self._ajouter)
        ligne.addWidget(self.bouton_plus)
        pose.addLayout(ligne)
        self.liste = QLabel()
        self.liste.setTextFormat(Qt.RichText)
        self.liste.setWordWrap(True)
        self.liste.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.liste.setStyleSheet(StyleManager.AIDE_CHAMP)
        self.liste.linkActivated.connect(lambda lien: self._retirer(int(lien)))
        pose.addWidget(self.liste)
        combo.currentTextChanged.connect(self._change)
        self._change()

    def valeurs(self) -> List[str]:
        """Valeurs saisies, sans vide ni doublon, celle de la liste en premier."""
        vues = {}
        for v in [self.combo.currentText().strip()] + self.en_plus:
            if v:
                vues.setdefault(carac.cle_valeur(v), v)
        return list(vues.values())

    def regler(self, valeurs: List[str]) -> None:
        self.en_plus = list(valeurs[1:])
        self.combo.setEditText(valeurs[0] if valeurs else '')
        self._change()

    def _ajouter(self):
        texte = self.combo.currentText().strip()
        if texte and carac.cle_valeur(texte) not in map(carac.cle_valeur, self.en_plus):
            self.en_plus.append(texte)
        self.combo.setEditText('')
        self._change()
        self.combo.setFocus()

    def _retirer(self, rang: int):
        if 0 <= rang < len(self.en_plus):
            del self.en_plus[rang]
            self._change()

    def _change(self, *_):
        self.bouton_plus.setEnabled(bool(self.combo.currentText().strip()))
        self.liste.setText("Aussi : " + ' · '.join(
            f"{html.escape(v)}&nbsp;<a href=\"{i}\">retirer</a>" for i, v in enumerate(self.en_plus)))
        self.liste.setVisible(bool(self.en_plus))
        self.modifie.emit()


class PanneauCaracteristiques(QWidget):
    """Grille des caractéristiques, remplie une fois le site lu (`regler_referentiels`)."""

    COLONNES = 2
    MARQUES_RESUME, ABSENTES_CITEES = 3, 8       # au-delà : « et N autres »

    def __init__(self, creer_combo: Callable, remplacer_valeurs: Callable, parent=None):
        """`creer_combo(valeurs, courant)` et `remplacer_valeurs(combo, valeurs)` : listes à
        recherche de la fenêtre."""
        super().__init__(parent)
        self._creer_combo, self._remplacer_valeurs = creer_combo, remplacer_valeurs
        self.referentiels = None
        self.champs: Dict[int, ChampValeurs] = {}
        self.blocs: Dict[int, QWidget] = {}
        self.titres: Dict[int, QLabel] = {}
        self.erreurs: Dict[int, QLabel] = {}         # id(liste) → ligne d'erreur sous le champ
        self._notes: Dict[int, QLabel] = {}
        self._demandees = set()                      # ajoutées par « Ajouter… »
        self._type_piece = ''
        self._marques: List[str] = []                # marques des appareils, écrites comme sur le site
        self._marques_absentes: List[str] = []       # celles que le site n'a pas
        self._marques_recues = False
        self.du_libelle: carac.Caracteristiques = {}             # lues dans le libellé, connues du site
        self._libelle_absentes: carac.Caracteristiques = {}      # celles que le site n'a pas
        self._libelle_recu = False
        pose = QVBoxLayout(self)
        pose.setContentsMargins(0, 0, 0, 0)
        pose.setSpacing(6)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet(StyleManager.AIDE_CHAMP)
        pose.addWidget(self.message)
        self.resume = QLabel()
        self.resume.setWordWrap(True)
        self.resume.setTextFormat(Qt.PlainText)
        self.resume.setStyleSheet(StyleManager.AIDE_CHAMP)
        pose.addWidget(self.resume)
        self.corps = QWidget()
        pose.addWidget(self.corps)
        self.grille = QGridLayout(self.corps)
        self.grille.setContentsMargins(0, 0, 0, 0)
        self.grille.setHorizontalSpacing(14)
        self.grille.setVerticalSpacing(6)
        for c in range(self.COLONNES):
            self.grille.setColumnStretch(c, 1)
        # À placer dans l'en-tête de la carte par la fenêtre
        self.bouton_replier = QPushButton()
        self.bouton_replier.setAutoDefault(False)
        self.bouton_replier.setStyleSheet(StyleManager.LIEN_ACTION)
        self.bouton_replier.clicked.connect(lambda: self.replier(not self.replie))
        self.bouton_ajouter = QPushButton("Ajouter…", self.corps)
        self.bouton_ajouter.setAutoDefault(False)
        self.bouton_ajouter.setStyleSheet(StyleManager.LIEN_ACTION)
        self.bouton_ajouter.clicked.connect(self._menu_ajouter)
        # Sous le champ Marque : complète une fiche qui n'a pas toutes les marques
        self.bouton_marques = QPushButton(self.corps)
        self.bouton_marques.setAutoDefault(False)
        self.bouton_marques.setStyleSheet(StyleManager.LIEN_ACTION)
        self.bouton_marques.setVisible(False)
        self.bouton_marques.clicked.connect(self._ajouter_marques)
        self.signaler('')
        self.replier(True)

    def replier(self, replie: bool) -> None:
        self.replie = replie
        self.corps.setVisible(not replie)
        self.bouton_replier.setText("Afficher" if replie else "Masquer")
        self.bouton_replier.setAccessibleName(f"{self.bouton_replier.text()} les caractéristiques")
        self._resumer()

    def _resumer(self) -> None:
        """Repliée : « Marque : Bosch · Puissance : 1000 W », les longues listes abrégées."""
        remplies = [f"{self.titres[i].text()} : {carac.abreger(c.valeurs(), self.MARQUES_RESUME)}"
                    for i, c in self.champs.items() if c.valeurs()]
        self.resume.setText(' · '.join(remplies) or "Aucune caractéristique renseignée")
        self.resume.setVisible(self.replie and not self.message.text())

    def signaler(self, texte: str):
        self.message.setText(texte)
        self.message.setVisible(bool(texte))
        if hasattr(self, 'replie'):
            self._resumer()

    # --- Site lu ----------------------------------------------------------------------------
    def regler_referentiels(self, referentiels) -> None:
        self.referentiels = r = referentiels
        for ident in carac.GEREES:
            valeurs = r.caracteristiques.get(ident)
            if valeurs is None or ident in (carac.TYPE_PIECE, carac.TYPE_APPAREIL):
                continue
            if ident not in self.champs:
                self._construire_champ(ident, valeurs.nom)
            self.titres[ident].setText(valeurs.nom)
            choix = sorted(valeurs.choix(avec_libres=r.peut_creer_valeurs), key=cle_tri_naturel)
            combo = self.champs[ident].combo
            self._remplacer_valeurs(combo, choix)
            vide = not choix and not r.peut_creer_valeurs
            combo.lineEdit().setPlaceholderText("aucune valeur commune" if vide else '')
            combo.setToolTip("Cette caractéristique n'a que des valeurs propres à une fiche, et la clé du "
                             "webservice ne peut pas en ajouter de communes" if vide else '')
        self.disposer()
        self._resumer()

    def _construire_champ(self, ident: int, nom: str) -> None:
        combo = self._creer_combo([], '')
        combo.setMinimumContentsLength(10)
        champ = ChampValeurs(combo, nom)
        # Rattaché dès sa création : affiché sans parent (setVisible dans `disposer`), un
        # bloc devient une vraie fenêtre, le temps d'être posé dans la grille
        bloc = QWidget(self.corps)
        pose = QVBoxLayout(bloc)
        pose.setContentsMargins(0, 0, 0, 0)
        pose.setSpacing(2)
        titre, note, erreur = QLabel(nom), QLabel(), QLabel()
        titre.setStyleSheet(StyleManager.LIBELLE_CHAMP)
        note.setStyleSheet(StyleManager.AIDE_CHAMP)
        erreur.setStyleSheet(StyleManager.ERREUR_CHAMP)
        for etiquette in (note, erreur):
            etiquette.setWordWrap(True)
            etiquette.setVisible(False)
        for w in (titre, champ, note, erreur):
            pose.addWidget(w)
        if ident == carac.MARQUE:
            pose.addWidget(self.bouton_marques, 0, Qt.AlignLeft)
        pose.addStretch(1)
        self.champs[ident], self.blocs[ident], self.titres[ident] = champ, bloc, titre
        self._notes[ident], self.erreurs[id(combo)] = note, erreur
        champ.modifie.connect(lambda i=ident: self._annoter(i))

    def _annoter(self, ident: int) -> None:
        """« Nouvelle valeur » sous le champ quand elle serait ajoutée à la liste du site."""
        self._resumer()
        r = self.referentiels
        nouvelles = r is not None and r.peut_creer_valeurs and self.a_creer(ident)
        lignes = ["Nouvelle valeur : sera ajoutée à la liste du site"] if nouvelles else []
        if ident == carac.MARQUE:
            if self._marques_absentes:
                lignes.append(f"Absentes du site : {carac.abreger(self._marques_absentes, self.ABSENTES_CITEES)}")
            self._montrer_lien_marques()
        saisies = set(map(carac.cle_valeur, self.champs[ident].valeurs()))
        absentes = [v for v in self._libelle_absentes.get(ident, []) if carac.cle_valeur(v) not in saisies]
        if absentes:
            lignes.append(f"Dans le libellé, absent du site : {carac.SEPARATEUR.join(absentes)}")
        self._notes[ident].setText('\n'.join(lignes))
        self._notes[ident].setVisible(bool(lignes))

    # --- Valeurs écrites dans le libellé --------------------------------------------------------
    def proposer_du_libelle(self, lues: carac.Caracteristiques) -> None:
        """Site lu : les champs vides reçoivent les valeurs du libellé que le site connaît, les
        autres sont citées. Une seule fois, comme les marques."""
        self.du_libelle, self._libelle_absentes = {}, {}
        for ident, textes in lues.items():
            if ident not in self.champs:
                continue
            for texte in textes:
                connue = self.referentiels.valeur_connue(ident, texte)
                liste = self.du_libelle if connue else self._libelle_absentes
                liste.setdefault(ident, []).append(connue[0] if connue else texte)
            if not self._libelle_recu and ident in self.du_libelle and not self.champs[ident].valeurs():
                self.champs[ident].regler(self.du_libelle[ident])
            self._annoter(ident)
        self._libelle_recu = True

    # --- Marques des appareils compatibles ----------------------------------------------------
    def proposer_marques(self, marques: List[str]) -> None:
        """Site lu : le champ Marque, s'il est vide, reçoit les marques des appareils que le
        site connaît. Une seule fois : une nouvelle lecture ne remet pas une marque retirée."""
        champ = self.champs.get(carac.MARQUE)
        if champ is None:
            return
        self._marques, self._marques_absentes = self.referentiels.marques_du_site(marques)
        self._notes[carac.MARQUE].setToolTip(carac.SEPARATEUR.join(self._marques_absentes))
        if not self._marques_recues and self._marques and not champ.valeurs():
            champ.regler(self._marques)
        self._marques_recues = True
        self._annoter(carac.MARQUE)

    def marques_manquantes(self) -> List[str]:
        """Marques des appareils, connues du site, qui ne sont pas dans le champ."""
        if carac.MARQUE not in self.champs:
            return []
        presentes = set(self.valeurs(carac.MARQUE))
        return [m for m in self._marques if m not in presentes]

    def _montrer_lien_marques(self) -> None:
        manquantes = self.marques_manquantes() if self._marques else []
        n = len(manquantes)
        self.bouton_marques.setText(f"Ajouter les marques manquantes ({n})" if n > 1
                                    else "Ajouter la marque manquante")
        self.bouton_marques.setToolTip(f"Marques des appareils compatibles : {carac.SEPARATEUR.join(manquantes)}")
        self.bouton_marques.setVisible(bool(manquantes))

    def _ajouter_marques(self) -> None:
        self.champs[carac.MARQUE].regler(self.valeurs(carac.MARQUE) + self.marques_manquantes())

    def a_creer(self, ident: int) -> List[str]:
        """Valeurs du champ qui ne sont ni dans la liste du site, ni déjà sur la fiche."""
        return [t for _i, t in self.referentiels.valeurs_a_creer(
            {ident: self.valeurs(ident)}, {ident: self._d_origine.get(ident, [])})]

    # --- Valeurs ----------------------------------------------------------------------------
    _d_origine: carac.Caracteristiques = {}          # celles de la fiche en ligne choisie

    def valeurs(self, ident: int) -> List[str]:
        """Valeurs saisies, dans l'écriture du site (« 230v » → « 230 V »)."""
        origine = {carac.cle_valeur(v): v for v in self._d_origine.get(ident, [])}
        resultat = []
        for texte in self.champs[ident].valeurs():
            connue = self.referentiels.valeur_connue(ident, texte)
            resultat.append(origine.get(carac.cle_valeur(texte)) or (connue[0] if connue else texte))
        return resultat

    def toutes(self) -> carac.Caracteristiques:
        return {i: self.valeurs(i) for i in self.champs}

    def regler(self, valeurs: carac.Caracteristiques, en_ligne: bool = False,
               proposees: Optional[carac.Caracteristiques] = None) -> None:
        """Remplit les champs ; `en_ligne` : valeurs lues sur la fiche à mettre à jour.
        `proposees` : pour les champs que la fiche laisse vides (elles comptent comme un ajout)."""
        self._d_origine = {i: list(v) for i, v in valeurs.items()} if en_ligne else {}
        for ident, champ in self.champs.items():
            champ.regler(valeurs.get(ident) or (proposees or {}).get(ident) or [])
        self.disposer()

    # --- Affichage --------------------------------------------------------------------------
    def suivre_type_piece(self, type_piece: str) -> None:
        self._type_piece = type_piece.casefold()
        self.disposer()

    def affichees(self) -> List[int]:
        def visible(ident):
            if ident in self._demandees or self.champs[ident].valeurs():
                return True
            if ident in carac.SOUS_TYPES:
                return carac.SOUS_TYPES[ident] in self._type_piece
            return ident not in carac.SUR_DEMANDE
        return [i for i in self.champs if visible(i)]

    def disposer(self) -> None:
        """Champs affichés sur deux colonnes ; « Ajouter… » à la suite du dernier."""
        affichees = self.affichees()
        # Un champ en cours de saisie reste, même vidé
        actif = next((i for i, c in self.champs.items() if c.combo.hasFocus()), None)
        if actif is not None and actif not in affichees:
            affichees = [i for i in self.champs if i in affichees or i == actif]
        for w in list(self.blocs.values()) + [self.bouton_ajouter]:
            self.grille.removeWidget(w)
        for ident, bloc in self.blocs.items():
            bloc.setVisible(ident in affichees)
        for rang, ident in enumerate(affichees):
            self.grille.addWidget(self.blocs[ident], rang // self.COLONNES, rang % self.COLONNES, Qt.AlignTop)
        rang = len(affichees)
        self.grille.addWidget(self.bouton_ajouter, rang // self.COLONNES, rang % self.COLONNES,
                              Qt.AlignLeft | Qt.AlignBottom)
        self.bouton_ajouter.setVisible(len(affichees) < len(self.champs))

    def _menu_ajouter(self):
        """Caractéristiques gérées qui ne sont pas affichées (jamais les anciennes du site)."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        affichees = self.affichees()
        for ident in self.champs:
            if ident not in affichees:
                menu.addAction(self.titres[ident].text(), lambda i=ident: self.demander(i))
        menu.popup(self.bouton_ajouter.mapToGlobal(self.bouton_ajouter.rect().bottomLeft()))

    def demander(self, ident: int) -> None:
        self._demandees.add(ident)
        self.disposer()
        self.champs[ident].combo.setFocus()


__all__ = ['ChampValeurs', 'PanneauCaracteristiques']
