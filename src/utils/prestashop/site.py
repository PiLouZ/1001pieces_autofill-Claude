"""
Le site vu par l'outil : référentiels (catégories, fabricants, caractéristiques,
réglages d'une fiche récente), anti-doublon par référence et création d'une fiche.

Une fiche est créée **désactivée**, avec la cover par défaut d'EMG
(data/cover_par_defaut.jpg) en attendant les photos du studio. Le stock reste à
Cogilog. Les références lues ou écrites sont celles du site (code produit EMG).
"""

import collections
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from src.core.constants import Prix

from . import caracteristiques as carac
from .client import ClientPrestaShop, ErreurPrestaShop

ID_LANGUE = 1                 # français, seule langue du site
CARACTERISTIQUE_TYPE_PIECE = carac.TYPE_PIECE
CARACTERISTIQUE_TYPE_APPAREIL = carac.TYPE_APPAREIL
MAX_REFS_DOUBLON = 12
MAX_RESULTATS_RECHERCHE = 30
# Champs d'un produit lus pour l'anti-doublon et la recherche d'une fiche
CHAMPS_PRODUIT = '[id,reference,active,name,price,id_manufacturer,weight,ean13]'


def cle(texte: str) -> str:
    return re.sub(r'[^a-z0-9]', '', ''.join(
        c for c in unicodedata.normalize('NFD', (texte or '').lower()) if unicodedata.category(c) != 'Mn'))


def lien_reecrit(nom: str) -> str:
    """URL simplifiée de la fiche, comme PrestaShop la calcule depuis le nom
    (« Relais pour réfrigérateur Beko - C00866459 » → « relais-pour-refrigerateur-beko-c00866459 »)."""
    sans = ''.join(c for c in unicodedata.normalize('NFD', (nom or '').lower())
                   if unicodedata.category(c) != 'Mn')
    return re.sub(r'[^a-z0-9]+', '-', sans).strip('-')[:128]


@dataclass
class ProduitSite:
    id: int
    reference: str
    actif: bool
    nom: str = ''
    prix_ht: Optional[float] = None         # prix HT en ligne (None : absent ou illisible)
    id_fabricant: Optional[int] = None      # fabricant en ligne (None : aucun)
    poids: Optional[float] = None           # poids en ligne, en kg (None : absent ou nul)
    ean: str = ''                           # code EAN en ligne, tel quel (clé non vérifiée)

    @property
    def prix_ttc(self) -> Optional[float]:
        """Prix TTC au centime, comme le champ Prix TTC de la fiche (None si nul)."""
        return (round(self.prix_ht * Prix.TVA, 2) or None) if self.prix_ht else None


@dataclass
class Referentiels:
    categories: Dict[str, int] = field(default_factory=dict)       # nom → id (actives)
    fabricants: Dict[str, int] = field(default_factory=dict)       # nom → id
    types_piece: Dict[str, int] = field(default_factory=dict)      # valeur → id (caractéristique 42)
    types_appareil: Dict[str, int] = field(default_factory=dict)   # valeur → id (caractéristique 47)
    modele: Dict[str, str] = field(default_factory=dict)           # réglages d'une fiche récente
    # Caractéristiques gérées présentes sur le site (src/utils/prestashop/caracteristiques.py)
    caracteristiques: Dict[int, carac.ValeursCaracteristique] = field(default_factory=dict)
    peut_creer_valeurs: bool = False       # droit de la clé d'ajouter une valeur à une liste

    def valeur_connue(self, id_car: int, texte: str) -> Optional[Tuple[str, int]]:
        """(écriture du site, id) d'une valeur utilisable sur n'importe quelle fiche."""
        types = {carac.TYPE_PIECE: self.types_piece, carac.TYPE_APPAREIL: self.types_appareil}.get(id_car)
        if types is not None:
            return (texte, types[texte]) if texte in types else None
        valeurs = self.caracteristiques.get(id_car)
        if not valeurs:
            return None
        connue = valeurs.trouver(texte)
        if connue is None and id_car == carac.MARQUE and cle(texte):
            # Marque : ponctuation et accents ne comptent pas (« Essentiel-B » = « Essentiel B »),
            # puis les marques liées (« Westinghouse » → « White-Westinghouse »)
            from src.core.constants import AliasMarques
            liee = next((cle(b) for a, b in AliasMarques.SITE.items() if cle(a) == cle(texte)), None)
            connue = next(((t, i) for c in (cle(texte), liee) if c
                           for t, i in valeurs.predefinies.items() if cle(t) == c), None)
        return connue

    def marques_du_site(self, marques: Optional[List[str]]) -> Tuple[List[str], List[str]]:
        """Marques des appareils → (celles de la liste du site, dans son écriture ; les absentes)."""
        connues, absentes = [], []
        for marque in filter(None, marques or []):
            connue = self.valeur_connue(carac.MARQUE, marque)
            liste, texte = (connues, connue[0]) if connue else (absentes, marque)
            if texte not in liste:
                liste.append(texte)
        return connues, absentes

    def valeurs_a_creer(self, caracteristiques: Optional[carac.Caracteristiques],
                        actuelles: Optional[carac.Caracteristiques] = None) -> List[Tuple[int, str]]:
        """Valeurs absentes des listes du site (hors celles que la fiche porte déjà)."""
        return [(i, t) for i, textes in (caracteristiques or {}).items() for t in textes
                if t not in ((actuelles or {}).get(i) or []) and not self.valeur_connue(i, t)]

    def id_categorie(self, nom: str) -> Optional[int]:
        return self.categories.get(nom) or next(
            (i for n, i in self.categories.items() if cle(n) == cle(nom)), None)

    def id_fabricant(self, nom: str) -> Optional[int]:
        return self.fabricants.get(nom) or next(
            (i for n, i in self.fabricants.items() if cle(n) == cle(nom)), None)

    def nom_fabricant(self, id_fabricant) -> str:
        """Nom du fabricant du site pour son numéro ('' : aucun ou inconnu)."""
        try:
            ident = int(id_fabricant or 0)
        except (TypeError, ValueError):
            return ''
        return next((n for n, i in self.fabricants.items() if ident and i == ident), '')

    def fabricant_correspondant(self, proposition: str, marques: Optional[List[str]] = None) -> str:
        """Fabricant du site pour la fiche : la proposition (constructeur Agora, préfixe du
        code) s'il existe sur le site, sinon le premier groupe du site qui contient une
        marque des appareils (« Indesit » → « Indesit Ariston Scholtès Hotpoint »),
        sinon '' (à choisir soi-même)."""
        if proposition and self.id_fabricant(proposition):
            return next((n for n in self.fabricants if cle(n) == cle(proposition)), proposition)
        for marque in marques or []:
            c = cle(marque)
            if not c:
                continue
            exact = next((n for n in self.fabricants if cle(n) == c), None)
            if exact:
                return exact
            groupe = next((n for n in sorted(self.fabricants)
                           if c in (cle(mot) for mot in re.split(r'[\s/,-]+', n))), None)
            if groupe:
                return groupe
        return ''

    def id_type_appareil(self, type_appareil: str) -> Optional[int]:
        """« Plaque » → « Plaque de cuisson » : égalité, sinon une valeur qui commence pareil."""
        c = cle(type_appareil)
        if not c:
            return None
        for valeur, i in self.types_appareil.items():
            if cle(valeur) == c:
                return i
        return next((i for v, i in self.types_appareil.items() if cle(v).startswith(c)), None)


def _recherche_reference(ref: str) -> Tuple[str, Callable[[str], bool]]:
    """(texte à chercher dans les références du site, test d'une référence trouvée)
    pour une clé de référence ou de code. Une fiche dont la référence finit par la
    clé est retenue. Pour une clé à zéros de tête, la recherche se fait sans eux et
    retient aussi une fiche faite de lettres, de zéros puis du reste de la clé : une
    règle de code peut avoir retiré des zéros (BSH « 00 » : 00066323 → GAU066323,
    fiche n° 11370 jamais trouvée sans constructeur Agora, 2026-12-17), mais pas
    SCS866323, autre pièce."""
    fin = re.compile(rf'{re.escape(ref)}$')
    coeur = ref.lstrip('0')
    if coeur == ref or len(coeur) < 5:
        return ref, lambda r: bool(fin.search(r))
    sans_zeros = re.compile(rf'[A-Z]*0*{re.escape(coeur)}')
    return coeur, lambda r: bool(fin.search(r) or sans_zeros.fullmatch(r))


class SitePrestaShop:
    def __init__(self, client: Optional[ClientPrestaShop] = None):
        self.client = client or ClientPrestaShop()
        self._referentiels: Optional[Referentiels] = None

    # --- Lecture -----------------------------------------------------------------------
    def referentiels(self) -> Referentiels:
        if self._referentiels is None:
            c, r = self.client, Referentiels()
            r.categories = {x['name']: int(x['id']) for x in c.lister('categories', '[id,name,active]')
                            if str(x.get('active')) == '1' and x.get('name')}
            r.fabricants = {x['name']: int(x['id']) for x in c.lister('manufacturers', '[id,name]')
                            if x.get('name')}
            self._lire_caracteristiques(r)
            r.modele = self._reglages_recents()
            self._referentiels = r
        return self._referentiels

    def _lire_caracteristiques(self, r: Referentiels) -> None:
        """Noms et valeurs des caractéristiques gérées, en deux lectures."""
        c, ids = self.client, '|'.join(str(i) for i in carac.GEREES)
        for x in c.lister('product_features', '[id,name]', {'id': f'[{ids}]'}):
            if int(x['id']) in carac.GEREES:
                r.caracteristiques[int(x['id'])] = carac.ValeursCaracteristique(
                    _texte(x.get('name')) or carac.GEREES[int(x['id'])])
        types = {CARACTERISTIQUE_TYPE_PIECE: r.types_piece, CARACTERISTIQUE_TYPE_APPAREIL: r.types_appareil}
        predefinis = set()
        for x in c.lister('product_feature_values', '[id,id_feature,value,custom]', {'id_feature': f'[{ids}]'}):
            id_car, ident, texte = int(x['id_feature']), int(x['id']), _texte(x.get('value'))
            libre = str(x.get('custom')) == '1'
            if not texte:
                continue
            if id_car in r.caracteristiques:
                r.caracteristiques[id_car].ajouter(ident, texte, libre)
            # Types : toutes les valeurs ; à texte égal, la prédéfinie plutôt qu'une libre
            if id_car in types and (not libre or (id_car, texte) not in predefinis):
                types[id_car][texte] = ident
                if not libre:
                    predefinis.add((id_car, texte))
        try:
            r.peut_creer_valeurs = c.peut_creer('product_feature_values')
        except ErreurPrestaShop:
            r.peut_creer_valeurs = False

    def caracteristiques_fiche(self, id_produit: int) -> carac.Caracteristiques:
        """Caractéristiques gérées d'une fiche en ligne : numéro → valeurs."""
        return carac.textes_des_liens(carac.liens_du_produit(self.client.lire('products', id_produit)),
                                      self.referentiels().caracteristiques)

    def _liens_caracteristiques(self, voulues: Optional[carac.Caracteristiques],
                                actuels: List[Tuple[int, int]] = ()) -> List[Tuple[int, int]]:
        """Textes → [(caractéristique, valeur)] : la valeur que la fiche porte déjà, sinon
        celle de la liste du site, sinon une nouvelle valeur ajoutée à cette liste."""
        r, liens = self.referentiels(), []
        for id_car, textes in (voulues or {}).items():
            portees = {carac.texte_valeur(r.caracteristiques.get(id_car), v): v
                       for c, v in actuels if c == id_car}
            for texte in textes:
                connue = r.valeur_connue(id_car, texte)
                ident = portees.get(texte) or (connue[1] if connue else self._creer_valeur(id_car, texte))
                if (id_car, ident) not in liens:
                    liens.append((id_car, ident))
        return liens

    def _creer_valeur(self, id_car: int, texte: str) -> int:
        """Ajoute une valeur prédéfinie à la liste d'une caractéristique du site."""
        import logging
        r = self.referentiels()
        nom = r.caracteristiques[id_car].nom if id_car in r.caracteristiques else carac.GEREES.get(id_car, id_car)
        if id_car in (carac.TYPE_PIECE, carac.TYPE_APPAREIL) or not r.peut_creer_valeurs:
            raise ValueError(f"{nom} : « {texte} » absente des valeurs du site")
        ident = self.client.creer('product_feature_values', (
            '<?xml version="1.0" encoding="UTF-8"?>\n<prestashop><product_feature_value>'
            f'<id_feature>{int(id_car)}</id_feature><custom>0</custom>{_langue("value", texte)}'
            '</product_feature_value></prestashop>'))
        r.caracteristiques[id_car].ajouter(ident, texte, False)
        logging.getLogger('1001pieces').info(f"[Site] valeur « {texte} » (n° {ident}) ajoutée à {nom}")
        return ident

    def _reglages_recents(self) -> Dict[str, str]:
        """Réglages des fiches récentes, repris à la création : groupe de taxe le plus
        fréquent, délais et mentions de disponibilité de la dernière fiche active."""
        recents = self.client.lister('products', '[id,id_tax_rules_group,active]', tri='[id_DESC]',
                                     limite='100')
        taxes = collections.Counter(p['id_tax_rules_group'] for p in recents if str(p.get('active')) == '1')
        modele = {'id_tax_rules_group': taxes.most_common(1)[0][0] if taxes else '1'}
        actif = next((p for p in recents if str(p.get('active')) == '1'), None)
        if actif:
            p = self.client.lire('products', actif['id'])
            for champ in ('additional_delivery_times', 'delivery_out_stock', 'delivery_in_stock',
                          'available_now', 'available_later'):
                if p.get(champ) not in (None, ''):
                    modele[champ] = p[champ]
        return modele

    def produits_existants(self, references: List[str], codes: List[str] = ()) -> List[ProduitSite]:
        """Produits du site dont la référence finit par un code produit ou une des
        références (code produit EMG = préfixe + référence) : l'anti-doublon avant de
        créer une fiche. Les codes passent en premier, avec leur propre limite : ce
        sont les clés exactes des fiches. Mêlés en fin de liste aux références d'une
        longue famille, ils étaient coupés par la limite (GAU778368 cherché en 14ᵉ
        position d'une lignée de 13 références : fiche n° 14866 jamais trouvée)."""
        trouves: Dict[int, ProduitSite] = {}
        vues = set()
        for lot in (codes, references):
            cles = [r for r in dict.fromkeys(cle(x).upper() for x in lot or ())
                    if len(r) >= 5 and r not in vues][:MAX_REFS_DOUBLON]
            vues.update(cles)
            for ref in cles:
                cherche, correspond = _recherche_reference(ref)
                for p in self.client.lister('products', CHAMPS_PRODUIT,
                                            {'reference': f'%[{cherche}]%'}, limite='20'):
                    if correspond(cle(p.get('reference')).upper()):
                        trouves[int(p['id'])] = _produit_site(p)
        return list(trouves.values())

    def chercher_fiches(self, texte: str, limite: int = MAX_RESULTATS_RECHERCHE) -> List[ProduitSite]:
        """Recherche libre d'une fiche du site, quand l'anti-doublon ne l'a pas trouvée :
        un n° de fiche, un morceau de référence ou des mots du nom. Dans cet ordre, sans
        doublon, au plus `limite` fiches. Plus large que l'anti-doublon : c'est
        l'utilisateur qui choisit ensuite la fiche à mettre à jour."""
        texte = (texte or '').strip()
        trouves: Dict[int, ProduitSite] = {}
        numero = texte.lstrip('#').strip()
        if numero.isdigit() and len(numero) <= 7:       # un n° de fiche (au-delà : une référence)
            try:
                p = self.client.lire('products', int(numero))
            except ErreurPrestaShop as e:
                if e.code != 404:                       # aucune fiche de ce n° : rien ; sinon l'erreur
                    raise
                p = {}
            if p.get('id'):
                trouves[int(p['id'])] = _produit_site(p)
        ref = cle(texte).upper()
        if len(ref) >= 3:
            for p in self.client.lister('products', CHAMPS_PRODUIT, {'reference': f'%[{ref}]%'},
                                        limite=str(limite), tri='[id_DESC]'):
                if ref in cle(p.get('reference')).upper():
                    trouves.setdefault(int(p['id']), _produit_site(p))
        # Nom : le mot le plus long au site (filtre d'un seul tenant), tous les mots ensuite
        # (crochets, % et | retirés : syntaxe des filtres du webservice)
        bruts = [re.sub(r'[\[\]%|]', '', m) for m in texte.split()]
        bruts = [m for m in bruts if len(cle(m)) >= 2]
        mots = [cle(m) for m in bruts]
        if mots:
            plus_long = max(bruts, key=len)
            for p in self.client.lister('products', CHAMPS_PRODUIT, {'name': f'%[{plus_long}]%'},
                                        limite=str(limite * 2), tri='[id_DESC]'):
                nom = cle(_texte(p.get('name')))
                if all(m in nom for m in mots):
                    trouves.setdefault(int(p['id']), _produit_site(p))
        return list(trouves.values())[:limite]

    def produits_par_id(self, ids: List[int]) -> Tuple[List[ProduitSite], List[int]]:
        """(fiches lues, n° absents du site) : fiches retenues à la main, relues par leur n°.
        Seule une fiche introuvable (404) compte comme absente ; un site injoignable lève."""
        lus, absents = [], []
        for ident in dict.fromkeys(int(i) for i in ids):
            try:
                p = self.client.lire('products', ident)
            except ErreurPrestaShop as e:
                if e.code != 404:
                    raise
                p = {}
            if p.get('id'):
                lus.append(_produit_site(p))
            else:
                absents.append(ident)
        return lus, absents

    def type_piece_propose(self, id_categorie: int) -> Optional[str]:
        """Type de pièce le plus fréquent parmi les fiches de la catégorie."""
        produits = self.client.lister('products', 'full', {'id_category_default': f'[{int(id_categorie)}]'},
                                      limite='60')
        compte = collections.Counter(
            int(f['id_feature_value']) for p in produits
            for f in (p.get('associations') or {}).get('product_features') or []
            if int(f.get('id', 0)) == CARACTERISTIQUE_TYPE_PIECE)
        if not compte:
            return None
        valeurs = {i: v for v, i in self.referentiels().types_piece.items()}
        return valeurs.get(compte.most_common(1)[0][0])

    # --- Création ------------------------------------------------------------------------
    def creer_fiche(self, fiche, id_categorie: int, id_fabricant: Optional[int],
                    caracteristiques: Optional[List[Tuple[int, int]]],
                    cover: Optional[bytes]) -> Tuple[int, str]:
        """Crée la fiche désactivée, puis sa cover : (id du produit, erreur de la cover
        ou ''). Une cover refusée ne masque pas la fiche créée. Refus si un produit du
        site porte déjà ce code. `caracteristiques` None : celles de la fiche."""
        import logging
        journal = logging.getLogger('1001pieces')
        if self.client.lister('products', '[id]', {'reference': f'[{fiche.code}]'}):
            raise ValueError(f"le code {fiche.code} existe déjà sur le site")
        if caracteristiques is None:
            caracteristiques = self._liens_caracteristiques(fiche.caracteristiques)
        xml = xml_produit(fiche, id_categorie, id_fabricant, caracteristiques, self.referentiels().modele)
        id_produit = self.client.creer('products', xml)
        journal.info(f"[Site] produit n° {id_produit} créé ({fiche.code})")
        erreur_cover = ''
        if cover:
            try:
                self.client.envoyer_image(id_produit, cover)
                journal.info(f"[Site] cover envoyée pour le produit n° {id_produit}")
            except Exception as e:
                erreur_cover = str(e) or type(e).__name__
                journal.warning(f"[Site] cover refusée pour le produit n° {id_produit} : {erreur_cover}")
        else:
            erreur_cover = "cover par défaut introuvable (data/cover_par_defaut.jpg)"
        return id_produit, erreur_cover

    def comparer_fiche(self, id_produit: int, fiche) -> List['BlocMaj']:
        produit = self.client.lire('products', id_produit)
        noms = {i: n for n, i in self.referentiels().categories.items()}
        return comparer(produit, fiche, noms.get(int(produit.get('id_category_default') or 0), ''),
                        self.referentiels().nom_fabricant(produit.get('id_manufacturer')), self.referentiels())

    def mettre_a_jour_fiche(self, id_produit: int, fiche, blocs, id_categorie: Optional[int]) -> List[str]:
        """Met à jour les blocs choisis d'une fiche en ligne (relue juste avant) ; ne
        touche ni à l'activation, ni à l'URL, ni aux images, ni au stock. Retourne les
        blocs écrits."""
        import logging
        blocs = [b for b, _l in BLOCS if b in set(blocs)]
        if not blocs:
            return []
        racine = self.client.lire_xml('products', id_produit)
        id_fabricant = self.referentiels().id_fabricant(getattr(fiche, 'fabricant', '') or '')
        liens = None
        if 'caracteristiques' in blocs and fiche.caracteristiques is not None:
            liens = self._liens_caracteristiques(fiche.caracteristiques,
                                                 carac.liens_du_xml(racine.find('product')))
        appliquer_blocs(racine, fiche, blocs, id_categorie, id_fabricant, liens)
        self.client.modifier('products', id_produit, racine)
        logging.getLogger('1001pieces').info(
            f"[Site] produit n° {id_produit} ({fiche.code}) mis à jour : {', '.join(blocs)}")
        return blocs

    def envoyer_cover(self, id_produit: int, cover: bytes) -> None:
        self.client.envoyer_image(id_produit, cover)


# --- Mise à jour d'une fiche en ligne ------------------------------------------------------

# Blocs modifiables : nom, description, métas, prix, catégorie, fabricant, caractéristiques. Jamais l'URL (le nom
# réécrit garde l'ancienne adresse, référencée), ni l'activation, ni le stock (Cogilog).
BLOCS = (('nom', "Nom"), ('description', "Description"), ('metas', "Méta title et description"),
         ('prix', "Prix"), ('poids', "Poids"), ('ean', "Code EAN"), ('categorie', "Catégorie"),
         ('fabricant', "Fabricant"), ('caracteristiques', "Caractéristiques"))


@dataclass
class BlocMaj:
    cle: str
    libelle: str
    avant: str
    apres: str
    note: str = ''            # précision affichée sous le contenu (valeurs ajoutées au site)

    @property
    def different(self) -> bool:
        return _normaliser(self.avant) != _normaliser(self.apres)


def _normaliser(texte: str) -> str:
    return re.sub(r'\s+', ' ', (texte or '').replace('\r', '')).strip()


def euros_ttc_ht(ht) -> str:
    """« 45,00 € TTC (37,50 € HT) » d'après le prix HT, nombre ou texte du site
    (« 37.500000 ») ; '' sans prix."""
    if not ht:
        return ''
    ht = float(ht)
    return f"{ht * Prix.TVA:.2f} € TTC ({ht:.2f} € HT)".replace('.', ',')


def _kg(poids) -> str:
    try:
        poids = float(poids or 0)
    except (TypeError, ValueError):
        return ''
    return f"{poids:.3f}".rstrip('0').rstrip('.').replace('.', ',') + ' kg' if poids else ''


def comparer(produit: dict, fiche, categorie_actuelle: str, fabricant_actuel: str = '',
             referentiels: Optional[Referentiels] = None) -> List[BlocMaj]:
    """Avant (fiche en ligne, lue en JSON) / après (fiche préparée par l'outil), bloc par bloc.
    `fabricant_actuel` : nom du fabricant en ligne (id_manufacturer traduit par le site).
    Caractéristiques : bloc présent seulement si l'outil les a lues (jamais effacées sinon)."""
    metas_avant = f"{_texte(produit.get('meta_title'))}\n{_texte(produit.get('meta_description'))}"
    blocs = [
        BlocMaj('nom', "Nom", _texte(produit.get('name')), fiche.nom),
        BlocMaj('description', "Description", _texte(produit.get('description')), fiche.description),
        BlocMaj('metas', "Méta title et description", metas_avant,
                f"{fiche.meta_title}\n{fiche.meta_description}"),
        BlocMaj('prix', "Prix", euros_ttc_ht(produit.get('price')), euros_ttc_ht(fiche.prix_ht)),
        # Sans poids saisi dans l'outil, le poids du site reste (bloc identique)
        BlocMaj('poids', "Poids", _kg(produit.get('weight')),
                _kg(fiche.poids) if getattr(fiche, 'poids', None) else _kg(produit.get('weight'))),
        # Sans EAN saisi dans l'outil, celui du site reste (bloc identique)
        BlocMaj('ean', "Code EAN", _texte(produit.get('ean13')),
                getattr(fiche, 'ean', '') or _texte(produit.get('ean13'))),
        BlocMaj('categorie', "Catégorie", categorie_actuelle, fiche.categorie),
        # Sans fabricant dans l'outil, celui du site reste (bloc identique)
        BlocMaj('fabricant', "Fabricant", fabricant_actuel,
                getattr(fiche, 'fabricant', '') or fabricant_actuel),
    ]
    voulues = getattr(fiche, 'caracteristiques', None)
    if voulues is not None and referentiels is not None:
        connues = referentiels.caracteristiques
        actuelles = {i: v for i, v in carac.textes_des_liens(carac.liens_du_produit(produit), connues).items()
                     if i in voulues}
        blocs.append(BlocMaj('caracteristiques', "Caractéristiques", carac.resume(actuelles, connues),
                             carac.resume(voulues, connues, ordre=actuelles),
                             note_valeurs_creees(referentiels, voulues, actuelles)))
    return blocs


def note_valeurs_creees(referentiels: Referentiels, voulues, actuelles=None) -> str:
    """Phrase qui nomme les valeurs à créer sur le site ('' s'il n'y en a pas)."""
    a_creer = referentiels.valeurs_a_creer(voulues, actuelles)
    return ("Nouvelles valeurs, qui seront ajoutées aux listes du site : " + ', '.join(
        f"{referentiels.caracteristiques[i].nom if i in referentiels.caracteristiques else carac.GEREES.get(i, i)}"
        f" « {t} »" for i, t in a_creer) + ".") if a_creer else ''


def _langue_xml(objet, balise: str, texte: str) -> None:
    noeud = objet.find(f'{balise}/language[@id="{ID_LANGUE}"]')
    if noeud is None:
        noeud = objet.find(f'{balise}/language')
    if noeud is not None:
        noeud.text = texte


def appliquer_blocs(racine, fiche, blocs, id_categorie: Optional[int],
                    id_fabricant: Optional[int] = None,
                    liens_carac: Optional[List[Tuple[int, int]]] = None) -> None:
    """Reporte les blocs choisis dans le XML complet du produit (lu par lire_xml)."""
    import xml.etree.ElementTree as ET
    produit = racine.find('product')
    if 'nom' in blocs:
        _langue_xml(produit, 'name', fiche.nom[:128])
    if 'description' in blocs:
        _langue_xml(produit, 'description', fiche.description)
    if 'metas' in blocs:
        _langue_xml(produit, 'meta_title', fiche.meta_title[:255])
        _langue_xml(produit, 'meta_description', fiche.meta_description[:512])
    if 'prix' in blocs and fiche.prix_ht:
        produit.find('price').text = f"{fiche.prix_ht:.6f}"
    if 'ean' in blocs and getattr(fiche, 'ean', '') and produit.find('ean13') is not None:
        produit.find('ean13').text = fiche.ean
    if 'poids' in blocs and getattr(fiche, 'poids', None) and produit.find('weight') is not None:
        produit.find('weight').text = f"{fiche.poids:.6f}"
    if 'fabricant' in blocs and id_fabricant and produit.find('id_manufacturer') is not None:
        produit.find('id_manufacturer').text = str(int(id_fabricant))
    if 'caracteristiques' in blocs and liens_carac is not None:
        carac.remplacer_dans_xml(produit, fiche.caracteristiques, liens_carac)
    if 'categorie' in blocs and id_categorie:
        # La fiche change de catégorie : l'ancienne catégorie par défaut est retirée de
        # ses catégories, les autres (ajoutées à la main) restent
        ancienne = (produit.findtext('id_category_default') or '').strip()
        produit.find('id_category_default').text = str(int(id_categorie))
        categories = produit.find('associations/categories')
        if categories is not None:
            for c in list(categories):
                if (c.findtext('id') or '').strip() == ancienne and ancienne != str(int(id_categorie)):
                    categories.remove(c)
            if not any((c.findtext('id') or '').strip() == str(int(id_categorie)) for c in categories):
                nouvelle = ET.SubElement(categories, 'category')
                ET.SubElement(nouvelle, 'id').text = str(int(id_categorie))


def _texte(valeur) -> str:
    """Champ multilingue lu en JSON : chaîne, ou [{'id': 1, 'value': …}]."""
    if isinstance(valeur, list):
        return next((str(v.get('value', '')) for v in valeur if str(v.get('id')) == str(ID_LANGUE)), '')
    return str(valeur or '')


def _produit_site(p: dict) -> ProduitSite:
    """Produit lu sur le site (liste ou fiche complète) → ProduitSite."""
    return ProduitSite(int(p['id']), p.get('reference', '') or '', str(p.get('active')) == '1',
                       _texte(p.get('name')), _nombre(p.get('price')),
                       int(_nombre(p.get('id_manufacturer')) or 0) or None,
                       _nombre(p.get('weight')) or None, _texte(p.get('ean13')).strip())


def _nombre(valeur) -> Optional[float]:
    """Nombre lu en JSON (« 22.916667 »), None s'il est absent ou illisible."""
    try:
        return float(valeur) if valeur not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _cdata(texte: str) -> str:
    return '<![CDATA[' + (texte or '').replace(']]>', ']]]]><![CDATA[>') + ']]>'


def _langue(balise: str, texte: str) -> str:
    return f'<{balise}><language id="{ID_LANGUE}">{_cdata(texte)}</language></{balise}>'


def xml_produit(fiche, id_categorie: int, id_fabricant: Optional[int],
                caracteristiques: List[Tuple[int, int]], modele: Dict[str, str]) -> str:
    """Corps XML de la création (fiche désactivée, produit standard, état neuf)."""
    simples = {
        'id_manufacturer': id_fabricant or 0, 'id_category_default': id_categorie,
        'id_tax_rules_group': modele.get('id_tax_rules_group', '1'),
        'reference': fiche.code, 'supplier_reference': fiche.ref_fournisseur or fiche.reference,
        'ean13': fiche.ean or '', 'price': f"{fiche.prix_ht:.6f}" if fiche.prix_ht else '0',
        'weight': f"{fiche.poids:.6f}" if getattr(fiche, 'poids', None) else '0',
        'active': 0, 'state': 1, 'visibility': 'both', 'condition': 'new', 'show_price': 1,
        'available_for_order': 1, 'indexed': 1, 'minimal_quantity': 1, 'product_type': 'standard',
        'additional_delivery_times': modele.get('additional_delivery_times', '1'),
    }
    lignes = [f'<{k}>{_cdata(str(v))}</{k}>' for k, v in simples.items()]
    lignes += [_langue('name', fiche.nom[:128]), _langue('link_rewrite', lien_reecrit(fiche.nom)),
               _langue('description', fiche.description),
               _langue('meta_title', fiche.meta_title[:255]),
               _langue('meta_description', fiche.meta_description[:512])]
    for champ in ('delivery_out_stock', 'delivery_in_stock', 'available_now', 'available_later'):
        if modele.get(champ):
            lignes.append(_langue(champ, _texte(modele[champ])))
    assoc = f'<categories><category><id>{int(id_categorie)}</id></category></categories>'
    if caracteristiques:
        assoc += '<product_features>' + ''.join(
            f'<product_feature><id>{int(f)}</id><id_feature_value>{int(v)}</id_feature_value></product_feature>'
            for f, v in caracteristiques) + '</product_features>'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<prestashop xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<product>' + ''.join(lignes) + f'<associations>{assoc}</associations></product></prestashop>')


def liens_fiche(url_site: str, id_produit: int, dossier_admin: str = '') -> List[Tuple[str, str, str]]:
    """Liens (adresse, texte, genre) pour contrôler la fiche : back-office (si PS_ADMIN est
    renseigné ; adresse « legacy », redirigée par toutes les versions de PrestaShop)
    puis boutique (redirigée vers l'adresse réécrite ; fiche désactivée = visible
    seulement connecté au back-office). Le genre ('back_office', 'site_1001pieces')
    donne au lien de l'historique son bouton (couleur, logo : StyleManager)."""
    base = url_site.rstrip('/')
    liens = []
    if dossier_admin:
        liens.append((f"{base}/{dossier_admin}/index.php?controller=AdminProducts"
                      f"&id_product={int(id_produit)}&updateproduct", "Back-office", 'back_office'))
    liens.append((f"{base}/index.php?controller=product&id_product={int(id_produit)}",
                  "Voir sur 1001pieces", 'site_1001pieces'))
    return liens


__all__ = ['SitePrestaShop', 'liens_fiche', 'Referentiels', 'ProduitSite', 'xml_produit', 'lien_reecrit', 'escape']
