"""
Module de génération de métadonnées SEO
Inspiré du script.js pour e-commerce pièces détachées électroménager
"""

import random
import re
import zlib
from typing import List, Dict, Tuple, Optional
from .error_handler import handle_seo_generation_errors
from .largeur_texte import largeur_px, largeurs_px, TAILLE_TITLE_PX, TAILLE_DESCRIPTION_PX
from . import decoupe_libelle
from .appellations_appareils import Appellation, MASCULIN

class SEOGenerator:
    """Générateur de métadonnées SEO pour pièces détachées électroménager"""
    
    # Pool unique de méta descriptions (25 templates, angles variés).
    # {description} porte toujours « votre »/« vos » : aucun gabarit n'en ajoute un
    # second (« Réparez votre aspirateur … avec votre moteur », 15 % des fiches
    # avant l'audit 2026-12-09). Réécrire un gabarit sur place ne change pas celui
    # qu'utilise chaque fiche (l'ordre se tire par position, voir _ordre_deterministe).
    META_DESCRIPTION_TEMPLATES = [
        # Achat direct
        "Commandez {description} {reference} pour {type_appareil} {fabricants} chez un spécialiste des pièces détachées",
        "Achetez {description} {reference} pour {type_appareil} {fabricants}, livraison à domicile ou retrait en magasin",
        "Trouvez {description} {reference} pour {type_appareil} {fabricants} chez un expert de la réparation électroménager",
        "Découvrez {description} {reference} pour {type_appareil} {fabricants} chez le spécialiste de la pièce détachée",
        # Réparation
        "{type_appareil_cap} {fabricants} à réparer ? Commandez {description} {reference}, livraison rapide",
        "Retrouvez {description} {reference} pour {type_appareil} {fabricants} et réparez l'appareil vous-même",
        "Redonnez vie à {un_type_appareil} {fabricants} avec {description} {reference}, commande en ligne, expédition rapide",
        # Expédition / qualité (aucune donnée de stock : jamais « en stock » ni « disponible »)
        "{description_cap} {reference} pour {type_appareil} {fabricants}, d'origine ou de qualité équivalente, expédition rapide",
        "{description_cap} {reference} pour {type_appareil} {fabricants}, commandez chez un spécialiste électroménager",
        "{description_cap} {reference}, pièce détachée pour {type_appareil} {fabricants}, expédition rapide",
        # Question / besoin
        "En panne ? {description_cap} {reference} pour {type_appareil} {fabricants}, livraison ou retrait en magasin",
        "Besoin de {description} {reference} pour {type_appareil} {fabricants} ? Trouvez cette pièce chez un spécialiste",
        "{type_appareil_cap} {fabricants} en panne ? Commandez {description} {reference} : la bonne pièce, livrée rapidement",
        "Panne de {type_appareil} {fabricants} ? Commandez {description} {reference}, expédition rapide",
        # Réparer plutôt que remplacer
        "Évitez le remplacement : commandez {description} {reference} pour {type_appareil} {fabricants} chez un spécialiste",
        "Réparer plutôt que jeter : {description} {reference} pour {type_appareil} {fabricants} chez un expert en pièces détachées",
        # DIY
        "{description_cap} {reference} pour {type_appareil} {fabricants}, commandez la pièce et réparez vous-même",
        "Faites-le vous-même : {description} {reference} pour {type_appareil} {fabricants}, la réparation à portée de main",
        # Qualité pièce : d'origine OU équivalente, jamais « d'origine » seul (pas de donnée par pièce),
        # jamais « OEM » (jargon), pas de mention de garantie
        "{description_cap} {reference} pour {type_appareil} {fabricants}, pièce d'origine ou de qualité équivalente",
        # Retour (21 jours après réception, frais à la charge du client → wording factuel)
        "Commandez {description} {reference} pour {type_appareil} {fabricants}, retour possible sous 21 jours après réception",
        # Expédition le jour même (commande validée avant 15h en jour ouvré)
        "En panne ? {description_cap} {reference} pour {type_appareil} {fabricants}, commande avant 15h, expédition le jour même",
        # Livraison express Chronopost (le lendemain avant 13h)
        "{description_cap} {reference} pour {type_appareil} {fabricants}, livraison Chronopost dès le lendemain avant 13h",
        # Retrait en magasin (immédiat après validation de la commande)
        "{description_cap} {reference} pour {type_appareil} {fabricants}, à retirer en magasin dès la commande validée",
        # Livraison standard (La Poste, 48 à 72h en métropole)
        "Trouvez {description} {reference} pour {type_appareil} {fabricants}, livraison à domicile en 48 à 72h en métropole",
        # Écologie / économie (réparer plutôt que remplacer)
        "Économique et écologique : {description} {reference} pour {type_appareil} {fabricants}, réparez au lieu de remplacer",
    ]

    # ── L2 : templates contextuels (rejoignent le pool SEULEMENT si leur signal est actif) ──
    # Forte compatibilité : la pièce équipe beaucoup de modèles d'appareils différents.
    # {nb_modeles} = nombre de modèles compatibles arrondi vers le bas (« 1 200 ») :
    # propre à la fiche, et toujours vrai (décision client : données assez complètes
    # pour publier un chiffre). Remplace « compatible avec de nombreux {type} », qui
    # ne s'accordait pas (« de nombreux plaque ») dans 98 % des cas.
    META_DESCRIPTION_TEMPLATES_COMPAT = [
        "{description_cap} {reference} pour {type_appareil} {fabricants}, compatible avec plus de {nb_modeles} modèles",
        "Pièce multi-modèles : {description} {reference} pour {type_appareil} {fabricants}, compatible avec plus de {nb_modeles} modèles",
    ]
    # Supersession : la référence remplace d'anciennes références, que les clients
    # cherchent encore (c'est souvent celle imprimée sur la pièce usée). Quand il y
    # en a, la description les cite TOUJOURS : ces gabarits forment alors le pool.
    # {anciennes_refs} = « ancienne réf. X » ou « anciennes réf. X et Y » : forme
    # nominale, qui s'accorde avec tout libellé (« vos filtres … remplace » était faux).
    # Depuis la 3.77.0, il porte aussi les réfs équivalentes (« réf. équivalente Z »,
    # cf. _formuler_refs_liees) : mêmes gabarits, toujours cités eux aussi.
    META_DESCRIPTION_TEMPLATES_SUPERSESSION = [
        "{description_cap} {reference} pour {type_appareil} {fabricants}, {anciennes_refs}",
        "{description_cap} {reference} ({anciennes_refs}) pour {type_appareil} {fabricants}",
        "{description_cap} {reference} pour {type_appareil} {fabricants}, {anciennes_refs}. Chronopost J+1 avant 13h",
        "{description_cap} {reference} ({anciennes_refs}) pour {type_appareil} {fabricants}, commande avant 15h, expédition le jour même",
        "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, {anciennes_refs}",
        "{description_cap} {reference} ({anciennes_refs}) pour {type_appareil} {fabricants}, retrait en magasin possible",
    ]
    # Anciennes références citées au plus (les plus compatibles, choisies par seo_service)
    MAX_ANCIENNES_REFS = 2
    # Réfs équivalentes (autres marques, hors chaîne) citées au plus — décision client
    # 2026-10-08 : 2 au plus, et 1 ancienne + 1 équivalente quand la fiche a les deux.
    MAX_EQUIVALENTES = 2
    # Seuil « large compatibilité » (nb de modèles) et poids des templates contextuels
    # dans le tirage pondéré. Réglables : un poids > 1 favorise sans forcer (la diversité
    # du pool générique reste possible).
    COMPAT_MODELS_THRESHOLD = 20
    CONTEXT_TEMPLATE_WEIGHT = 6.0

    # ── Remplissage des descriptions courtes (audit des longueurs 2026-12-09) ──
    # Une description rédigée en entier mais plus étroite que SEUIL_REMPLISSAGE_PX
    # laisse de la place vide dans le résultat Google (jusqu'à la moitié pour
    # « Four Neff : votre ventilateur …, Chronopost J+1 avant 13h »). On y ajoute,
    # à la fin, des arguments vrais (CGV), MAX_COMPLEMENTS au plus, tant qu'ils
    # tiennent. Chaque complément : (formulations de la plus longue à la plus
    # courte, la courte servant quand la longue ne tient pas ; mots qui l'excluent
    # s'ils sont déjà dans la phrase, poids du tirage). Toutes restent vraies : pas
    # de forme courte pour l'expédition du jour même, qui suppose la commande avant
    # 15h. Les descriptions déjà assez larges ne changent pas.
    SEUIL_REMPLISSAGE_PX = 800
    MAX_COMPLEMENTS = 2
    COMPLEMENTS_DESCRIPTION = [
        (("commande avant 15h, expédition le jour même",), ("15h", "jour même", "expédition"), 1.0),
        (("Chronopost J+1 avant 13h", "Chronopost J+1"), ("Chronopost", "J+1", "lendemain"), 1.0),
        (("retrait en magasin possible", "retrait en magasin"), ("magasin",), 1.0),
        (("retour possible sous 21 jours", "retour sous 21 jours"), ("21 jours", "retour"), 1.0),
        (("pièce d'origine ou de qualité équivalente",), ("d'origine",), 1.0),
    ]
    # Rejoint les compléments seulement si la pièce équipe au moins
    # COMPAT_MODELS_THRESHOLD modèles : propre à la fiche, donc favorisé
    COMPLEMENT_COMPAT = (("compatible avec plus de {nb_modeles} modèles",), ("modèles",), 3.0)

    # ── L3 : templates par segment d'appareil ──
    # L'appareil et ses marques en tête (« Lave-linge Candy : … »), comme dans les
    # recherches « pièce lave-linge candy ». Pas d'accroche symptôme (« Ne vidange
    # plus ? ») : choisie selon l'appareil et non la pièce, elle tombait le plus souvent
    # à côté (sur un verrou, un joint…) et ressemblait à un conseil de diagnostic,
    # que le SAV ne fournit pas (décision client 2026-09-24).
    # Clés = sortie de _normalize_type(). Matching par clé la plus longue contenue
    # (via _segment_templates_for) pour gérer "lave-linge top", "four micro-ondes",
    # "four combiné micro-ondes" (segment dédié, plus long que "micro-ondes").
    # Fallback systématique sur le pool générique si le type n'a pas d'entrée.
    SEGMENT_DESCRIPTION_TEMPLATES = {
        "lave-linge": [
            "Lave-linge {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
        ],
        "lave-vaisselle": [
            "Lave-vaisselle {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, retrait en magasin possible",
        ],
        "réfrigérateur": [
            "Réfrigérateur {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, La Poste 48-72h en métropole",
        ],
        "sèche-linge": [
            "Sèche-linge {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, retour possible sous 21 jours",
        ],
        "four": [
            "Four {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, retrait en magasin possible",
        ],
        "hotte": [
            "Hotte {fabricants} : {description} {reference}, retrait en magasin possible",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
        ],
        "congélateur": [
            "Congélateur {fabricants} : {description} {reference}, La Poste 48-72h en métropole",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
        ],
        "micro-ondes": [
            "Micro-ondes {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
        ],
        # Clé plus longue que « micro-ondes » et « four », qu'elle contient : sans elle,
        # le four combiné tombait sur le segment micro-ondes (« Micro-ondes Bosch : … »)
        "four combiné micro-ondes": [
            "Four combiné micro-ondes {fabricants} : {description} {reference}, Chronopost J+1 avant 13h",
            "Pièce détachée {type_appareil} {fabricants} : {description} {reference}, commande avant 15h, expédition le jour même",
        ],
    }

    # Méta title — 2 gabarits, référence (courante) TOUJOURS en position 0 : elle
    # n'est jamais raccourcie. Le type d'appareil précède toujours les marques (un
    # 3ᵉ gabarit « … {fabricants} {type_appareil} » a été retiré : avec des virgules,
    # « Bosch, Siemens, Neff lave-vaisselle » rattachait l'appareil à la seule
    # dernière marque, et le type en fin de title était coupé en premier).
    # Les anciennes références ne sont pas mentionnées (décision produit).
    META_TITLE_TEMPLATES = [
        "{reference} {description} {type_appareil} {fabricants}",
        "{reference} {description} pour {type_appareil} {fabricants}",
    ]

    # Au plus 3 marques, séparées par des virgules (title : « A, B, C » ; description :
    # « A, B et C »). Au-delà, une liste de marques collées se lit comme du bourrage de
    # mots-clés et repousse les arguments commerciaux hors de l'affichage Google.
    MAX_MARQUES = 3

    # Valeur des éléments du title hors libellé, à comparer à celles des blocs du
    # libellé (decoupe_libelle : complément 10, position 6, mot 5, caractéristique
    # ou 1ᵉʳ code 4, mot faible 2, accessoire 1,2, bruit 0,5). Audit SEO + SEA du
    # 2026-12-11 : le type d'appareil ne part qu'en dernier recours (décision
    # client), la marque 2 passe après les mots du libellé mais avant les mots
    # faibles, la marque 3 avant les accessoires, « pour » juste avant le bruit.
    # La marque 1 est toujours gardée.
    VALEURS_TITLE = {'type': 12.0, 'pour': 1.0, 'marques': [0.0, 3.0, 1.5]}
    MAX_BLOCS_TITLE = 12

    # Noms de marque raccourcis dans les métas (décision client) ; la base garde le
    # nom complet. « Arthur-Martin-Electrolux » (24 car.) réduisait le title de la
    # carte 973914527609015 à « Carte lave-linge Arthur-Martin-Electrolux ».
    NOMS_COURTS_MARQUES = {
        "Arthur-Martin-Electrolux": "Arthur Martin",
    }

    # Limites de l'affichage Google sur ordinateur (décision client : régler sur
    # l'ordinateur ; sur mobile, seule la fin, l'argument commercial, est coupée).
    # Google coupe à la largeur en pixels (cadre d'environ 600 px pour le title,
    # 920 px pour la description) : une marge de 10 px absorbe les écarts de rendu.
    # Le thème du site n'ajoute aucun suffixe au <title> quand la méta title est
    # saisie (vérifié en ligne le 2026-12-09). Title à 590 px plutôt que 575
    # (décision client, 2026-12-09) : sur 600 fiches, 45 regagnent une marque.
    # Le plafond en caractères reste un garde-fou.
    TITLE_MAX_PX = 590
    TITLE_MAX_CARACTERES = 65
    DESCRIPTION_MAX_PX = 910
    DESCRIPTION_MAX_CARACTERES = 155

    # Mots sur lesquels un libellé raccourci ne doit pas se terminer
    # (« Façade tiroir congélation intermédiaire ou » → « … intermédiaire »).
    MOTS_DE_LIAISON = {
        "à", "au", "aux", "avec", "d'", "de", "des", "du", "en", "et", "l'", "la",
        "le", "les", "ou", "par", "pour", "sans", "sous", "sur", "dans", "+", "-", "/", "&",
    }

    # Normalisation des types d'appareils (variantes orthographiques → forme canonique)
    TYPE_NORMALIZATION = {
        "lave linge": "lave-linge",
        "lave vaisselle": "lave-vaisselle",
        "seche linge": "sèche-linge",
        "sèche linge": "sèche-linge",
        "seche-linge": "sèche-linge",
        "micro ondes": "micro-ondes",
        "four micro ondes": "four micro-ondes",
        "four micro-ondes": "four micro-ondes",
        "four combine micro-ondes": "four combiné micro-ondes",
        "four combine micro ondes": "four combiné micro-ondes",
        "four combiné micro ondes": "four combiné micro-ondes",
        "refrigerateur": "réfrigérateur",
        "congelateur": "congélateur",
        "lave-vaisselle posable": "lave-vaisselle",
        "lave-linge frontal": "lave-linge",
        "lave-linge hublot": "lave-linge",
        "lave-linge top": "lave-linge top",
    }

    # « Appareils » qui sont des accessoires BSH (kit de recyclage DHZ5325, panier
    # SMZ5100…) : les métas citent l'appareil qu'ils équipent (décision client
    # 2026-12-11). « Kit de recyclage régénérant kit de recyclage Bosch » devient
    # « … hotte Bosch ». La base, les titres de fiche et les appellations gardent
    # le type tel quel.
    APPAREILS_DES_ACCESSOIRES = {
        "kit de recyclage": "hotte",
        "kit d'évacuation": "hotte",
        "kit d’évacuation": "hotte",
        "panier à couverts": "lave-vaisselle",
        "tiroir à couverts": "lave-vaisselle",
    }

    # Terme cité dans le méta title à la place du type en base : celui que tapent
    # les acheteurs (audit SEO + SEA 2026-12-11, décision client le même jour,
    # en sachant que « radiateur » est inexact pour les sèche-serviettes et
    # accumulateurs). La méta description garde ses appellations.
    TERMES_TITLE = {
        "lavante-séchante": "lave-linge séchant",
        "chauffage": "radiateur",
    }

    # ── Titles courts (lot 3 de l'audit SEO + SEA du 2026-12-11) ──
    # Sous SEUIL_ENRICHISSEMENT_PX, le title cite entre parenthèses le nom courant
    # de la pièce quand son libellé en emploie un autre (« Joint de hublot
    # (manchette) ») : une 2ᵉ requête réelle, sans bourrage. Au-dessus, rien n'est
    # ajouté (remplir jusqu'à 590 px avec du générique ressemble à du bourrage).
    # Chaque entrée : (expression du libellé, nom courant, types concernés ou None).
    # Le nom courant n'est ajouté que s'il tient sans rien retirer d'autre.
    SEUIL_ENRICHISSEMENT_PX = 450
    _LINGE = ("lave-linge", "lave-linge top", "lavante-séchante")
    SYNONYMES_PIECES = [
        ("joint de hublot", "manchette", _LINGE),
        ("manchette", "joint de hublot", _LINGE),
        ("soufflet", "joint de hublot", _LINGE),
        ("charbons moteur", "balais moteur", None),
        ("charbons", "balais", None),
        ("balais moteur", "charbons", None),
        ("clayette", "étagère", ("réfrigérateur", "congélateur", "cave à vin")),
        ("aube", "releveur", _LINGE + ("sèche-linge",)),
        ("résistance de sole", "résistance inférieure", None),
        ("résistance de voûte", "résistance supérieure", None),
        ("durite", "tuyau", None),
        ("verrou de porte", "sécurité de porte", _LINGE + ("lave-vaisselle", "sèche-linge")),
        ("sécurité de porte", "verrou de porte", _LINGE + ("lave-vaisselle", "sèche-linge")),
        ("bras de lavage", "bras d'aspersion", ("lave-vaisselle",)),
        ("bras d'aspersion", "bras de lavage", ("lave-vaisselle",)),
        ("pompe de cyclage", "pompe de circulation", ("lave-vaisselle",)),
        ("panier à couverts", "range-couverts", ("lave-vaisselle",)),
        ("tiroir à produits", "bac à lessive", _LINGE),
        ("boîte à produits", "bac à lessive", _LINGE),
        ("filtre à charbon", "filtre anti-odeurs", ("hotte",)),
        ("ampoule", "lampe", None),
    ]

    def __init__(self):
        self.last_generation_info = {}

    def _avec_synonyme(self, libelle: str, type_norm: str) -> Optional[Tuple[str, str]]:
        """Libellé avec le nom courant de la pièce entre parenthèses, juste après
        l'expression qu'il double, et ce nom ; None si aucun ne s'applique."""
        for expression, synonyme, types in self.SYNONYMES_PIECES:
            if types is not None and type_norm not in types:
                continue
            m = re.search(rf"(?<![\w-]){re.escape(expression)}(?![\w-])", libelle, re.IGNORECASE)
            if m is None or synonyme.lower() in libelle.lower():
                continue
            return libelle[:m.end()] + f" ({synonyme})" + libelle[m.end():], synonyme
        return None

    def _type_des_metas(self, type_appareil: str) -> str:
        """Type normalisé, l'accessoire remplacé par l'appareil qu'il équipe."""
        type_norm = self._normalize_type(type_appareil)
        return self.APPAREILS_DES_ACCESSOIRES.get(type_norm, type_norm)

    @staticmethod
    def _type_dans(texte: str, type_appareil: str) -> bool:
        """Le type figure déjà dans le libellé (« Vitre pour porte de four ») : le
        répéter (« … de four four Juno ») se lit comme du bourrage."""
        if not type_appareil:
            return False
        return re.search(rf"(?<![\w-]){re.escape(type_appareil)}(?![\w-])", texte,
                         re.IGNORECASE) is not None

    def _normalize_type(self, type_appareil: str) -> str:
        return self.normaliser_type(type_appareil)

    @classmethod
    def normaliser_type(cls, type_appareil: str) -> str:
        """
        Normalise le type d'appareil : forme canonique + première lettre minuscule.
        Corrige les variantes orthographiques (espaces/tirets, accents manquants).
        """
        t = type_appareil.strip().lower()
        for variant, canonical in cls.TYPE_NORMALIZATION.items():
            if t == variant:
                return canonical
        return t

    def _adjust_first_char(self, s: str, upper: bool) -> str:
        """
        Ajuste uniquement le premier caractère du libellé.
        - upper=True  → première lettre en majuscule (méta title)
        - upper=False → première lettre en minuscule (méta description)
        Si toute la chaîne est en majuscules (ex: "MOTEUR DE POMPE"),
        normalise d'abord en minuscules avant d'ajuster.
        Les majuscules internes (sigles, marques) sont préservées.
        """
        if not s:
            return s
        if s == s.upper() and any(c.isalpha() for c in s):
            s = s.lower()
        return (s[0].upper() + s[1:]) if upper else (s[0].lower() + s[1:])
    
    @handle_seo_generation_errors()
    def generate_meta_title(self, reference: str, description: str, type_appareil: str,
                           fabricants: List[str], max_length: int = TITLE_MAX_CARACTERES,
                           variante: int = 0, appellations=None) -> Dict[str, any]:
        """
        Générer un méta title : référence (courante) en tête, puis libellé,
        type d'appareil et jusqu'à 3 marques, via un gabarit tiré de META_TITLE_TEMPLATES.

        Le libellé est découpé en blocs valorisés (decoupe_libelle) ; les sigles
        internes (« SAV N317 », « HYB. ») ne sont jamais repris. S'il dépasse
        TITLE_MAX_PX ou max_length caractères, on garde l'assemblage qui tient et
        vaut le plus (VALEURS_TITLE) : cotes et codes secondaires partent avant les
        marques, le mot qui distingue la pièce (« de régénération ») après elles,
        et une marque revient si la place le permet. Le type d'appareil ne part
        qu'en dernier recours (décision client). Un « de » peut être retiré
        (« Electrovanne régénération ») pour garder plus du libellé, jamais pour
        une marque. Jamais d'abréviation, jamais de mot ni de marque coupés ; au
        moins une marque tant qu'il y en a une.

        Le gabarit est fixe pour une référence donnée (voir _ordre_deterministe) ;
        `variante` > 0 passe aux formulations suivantes (Maj+clic dans l'interface).

        `appellations` (Appellations, facultatif) : l'appareil peut être cité sous
        une autre appellation (« machine à laver ») si le champ « meta_title » varie ;
        si elle oblige à raccourcir davantage, le type en base est repris.
        """
        reference_clean = reference.strip()
        description_clean = self._adjust_first_char(description.strip(), upper=True)
        type_clean = self._type_des_metas(type_appareil)
        type_title = self.TERMES_TITLE.get(type_clean, type_clean)
        marques = self._marques_uniques(fabricants)[:self.MAX_MARQUES]

        template = self._choose_title_template(reference_clean, variante)

        libelle_complet = self._nettoyer_libelle(" ".join(
            b.texte for b in decoupe_libelle.decouper(description_clean) if b.valeur > 0))

        def _rediger(type_rendu):
            complet = self._rendre_title(template, reference_clean, libelle_complet,
                                         type_rendu, marques)
            court, retenues = self._raccourcir_title(
                template, reference_clean, description_clean, type_rendu, marques, max_length)
            return complet, court, retenues

        appellation = type_title
        title_complet, title, marques_retenues = _rediger(type_title)
        if appellations is not None:
            choix = appellations.choisir(type_clean, reference_clean, 'meta_title')
            if not choix.principal:
                complet_v, title_v, retenues_v = _rediger(choix.terme)
                # L'appellation ne doit rien coûter : retenue seulement si le title
                # tient en entier (aucune marque ni aucun mot du libellé retiré)
                if title_v == complet_v:
                    appellation = choix.terme
                    title_complet, title, marques_retenues = complet_v, title_v, retenues_v

        # Title court : le nom courant de la pièce, s'il tient sans rien coûter
        synonyme = None
        if largeur_px(title, TAILLE_TITLE_PX) < self.SEUIL_ENRICHISSEMENT_PX:
            enrichi = self._avec_synonyme(description_clean, type_clean)
            if enrichi is not None:
                libelle_enrichi, nom = enrichi
                court, retenues = self._raccourcir_title(
                    template, reference_clean, libelle_enrichi, appellation, marques, max_length)
                if f"({nom})" in court and " ".join(court.replace(f" ({nom})", "").split()) == title:
                    title, marques_retenues, synonyme = court, retenues, nom
        fabricants_utilises = ", ".join(marques_retenues)

        generation_info = {
            'template_used': template,
            'original_length': len(title_complet),
            'final_length': len(title),
            'truncated': len(title) < len(title_complet),
            'within_limit': self._tient_title(title, max_length),
            'largeur_px': round(largeur_px(title, TAILLE_TITLE_PX)),
            'fabricants_used': fabricants_utilises,
            'fabricants_count': len(marques_retenues),
            'total_fabricants_available': len(fabricants),
            'brand_guaranteed': bool(marques_retenues),
            'variante': variante % len(self.META_TITLE_TEMPLATES),
            'nb_variantes': len(self.META_TITLE_TEMPLATES),
            'appellation': appellation,
            'synonyme': synonyme,
            # Libellé d'un seul mot et title court : à compléter à la main, aucun
            # ajout automatique ne le rendrait pertinent (« Support four Neff »)
            'libelle_trop_court': (len(description_clean.split()) == 1
                                   and largeur_px(title, TAILLE_TITLE_PX)
                                   < self.SEUIL_ENRICHISSEMENT_PX),
        }

        self.last_generation_info['title'] = generation_info

        return {
            'title': title,
            'length': len(title),
            'info': generation_info
        }

    def _choose_title_template(self, reference: str, variante: int = 0) -> str:
        gabarits = self.META_TITLE_TEMPLATES
        ordre = self._ordre_deterministe(gabarits, [1.0] * len(gabarits), reference)
        return ordre[variante % len(ordre)]

    @staticmethod
    def _ordre_deterministe(gabarits: List[str], poids: List[float], reference: str) -> List[str]:
        """
        Gabarits dans un ordre propre à la référence : tirage pondéré sans remise
        (clé = u ** (1/poids), méthode d'Efraimidis-Spirakis), avec un générateur
        initialisé par crc32(référence). Le premier suit donc la même loi que
        l'ancien tirage au hasard, mais une référence donne toujours le même : la
        méta est reproductible, et régénérer une fiche en ligne ne la change pas.
        Les suivants servent de formulations de rechange, sans répétition avant
        d'avoir fait le tour.
        crc32 et non hash() : hash() d'une chaîne change à chaque lancement de Python.
        Ajouter ou retirer un gabarit redistribue l'ordre de toutes les références.
        """
        rng = random.Random(zlib.crc32(reference.encode('utf-8')))
        cles = [rng.random() ** (1.0 / p) for p in poids]
        return [g for _, g in sorted(zip(cles, gabarits), key=lambda x: -x[0])]

    @classmethod
    def _marques_uniques(cls, fabricants: List[str]) -> List[str]:
        """
        Marques sans doublon ni vide, dans l'ordre reçu (classées par seo_service),
        sous leur nom court pour les métas (NOMS_COURTS_MARQUES).
        """
        vues: set = set()
        marques = []
        for f in fabricants:
            f = f.strip() if isinstance(f, str) else f
            f = cls.NOMS_COURTS_MARQUES.get(f, f)
            if f and f not in vues:
                vues.add(f)
                marques.append(f)
        return marques

    @staticmethod
    def _rendre_title(template: str, reference: str, description: str,
                      type_appareil: str, marques: List[str]) -> str:
        # " ".join(split()) : un champ vide ne laisse pas de double espace ; le
        # type déjà dans le libellé n'est pas répété (ni « pour » devant lui)
        if SEOGenerator._type_dans(description, type_appareil):
            template = template.replace(" pour {type_appareil}", "").replace("{type_appareil}", "")
            type_appareil = ""
        return " ".join(template.format(reference=reference, description=description,
                                        type_appareil=type_appareil,
                                        fabricants=", ".join(marques)).split())

    def _raccourcir_title(self, template: str, reference: str, description: str,
                          type_appareil: str, marques: List[str],
                          max_length: int) -> Tuple[str, List[str]]:
        """
        Title qui tient et vaut le plus (voir generate_meta_title) ; s'il y en a
        plusieurs, le plus large. Rien ne tient même réduit à « réf. tête type
        marque » : on retire des mots à la fin, en dernier recours.
        """
        avec_pour = " pour " in template
        blocs = decoupe_libelle.decouper(description)
        # Le type d'appareil n'est retiré que si rien ne tient avec lui (décision
        # client) : il passe avant tout le libellé sauf le premier mot
        for exiger_type in (True, False):
            if not exiger_type and not type_appareil:
                break
            sans = self._meilleur_title(reference, blocs, type_appareil, marques, avec_pour,
                                        max_length, False, exiger_type)
            avec = self._meilleur_title(reference, blocs, type_appareil, marques, avec_pour,
                                        max_length, True, exiger_type)
            # Retirer « de » n'est permis que pour garder plus de sens dans le
            # libellé, jamais pour une marque, « pour » ou un code (décision client
            # 2026-12-11)
            if avec is not None and (sans is None or avec[1] > sans[1]):
                sans = avec
            if sans is not None:
                return sans[0], sans[2]

        # Dernier recours : retirer des mots entiers à la fin (marque trop longue)
        marques_1 = marques[:1]
        tete = blocs[0].texte if blocs else ""
        coupe = " ".join(" ".join([reference, tete, ", ".join(marques_1)]).split())
        while not self._tient_title(coupe, max_length) and " " in coupe:
            coupe = coupe.rsplit(" ", 1)[0].rstrip(",")
        return coupe, [m for m in marques_1 if m in coupe]

    def _meilleur_title(self, reference: str, blocs: list, type_appareil: str,
                        marques: List[str], avec_pour: bool, max_length: int,
                        contracter: bool, exiger_type: bool = False):
        """
        Parmi tous les assemblages « réf. libellé [pour] [type] marques » (blocs du
        libellé gardés ou non, 1 à 3 marques, avec ou sans « pour » et le type), le
        meilleur qui tient : valeur la plus haute, puis le moins de « de » retirés,
        puis le plus large. Renvoie (title, sens gardé dans le libellé, marques)
        ou None. « pour » n'est jamais répété (« Guide pour panier pour … »).
        Les largeurs s'additionnent (largeurs_px) : aucun texte n'est recomposé
        avant le choix.
        """
        espace = largeurs_px(" ", TAILLE_TITLE_PX)

        def mesure(texte):
            f, h = largeurs_px(texte, TAILLE_TITLE_PX)
            return f, h, len(texte)

        def ajoute(m, morceau):
            # morceau précédé d'une espace
            if morceau is None:
                return m
            return (m[0] + espace[0] + morceau[0], m[1] + espace[1] + morceau[1],
                    m[2] + 1 + morceau[2])

        libelles = self._assemblages_libelle(blocs, contracter)
        ref = mesure(reference)
        m_pour = mesure("pour")
        m_type = mesure(type_appareil) if type_appareil else None
        paliers = list(range(len(marques), 0, -1)) or [0]
        m_marques = {n: (mesure(", ".join(marques[:n])) if n else None) for n in paliers}
        v = self.VALEURS_TITLE

        options = []
        for garde_type in ([True] if exiger_type else [True, False] if m_type else [False]):
            if garde_type and not m_type:
                continue
            for garde_pour in ([True, False] if (avec_pour and garde_type) else [False]):
                for n in paliers:
                    bonus = (v['type'] * garde_type + v['pour'] * garde_pour
                             + sum(v['marques'][1:n]))
                    options.append((bonus, garde_type, garde_pour, n))

        meilleur = None
        for parts, valeur_lib, nb_contr, m_lib, sens, a_pour in libelles:
            base = ajoute(ref, m_lib)
            # Type déjà dans le libellé gardé : il compte comme cité, sans être
            # répété ni précédé de « pour »
            deja = self._type_dans(parts[0] if parts else "", type_appareil)
            for bonus, garde_type, garde_pour, n in options:
                if garde_pour and (a_pour or deja):
                    continue
                cle = (valeur_lib + bonus, -nb_contr)
                if meilleur is not None and cle < meilleur[0][:2]:
                    continue
                m = base
                if garde_pour:
                    m = ajoute(m, m_pour)
                if garde_type and not deja:
                    m = ajoute(m, m_type)
                m = ajoute(m, m_marques[n])
                if m[2] > max_length or max(m[0], m[1]) > self.TITLE_MAX_PX:
                    continue
                cle = cle + (max(m[0], m[1]),)
                if meilleur is None or cle > meilleur[0]:
                    meilleur = (cle, parts, sens, garde_type and not deja, garde_pour, n)
        if meilleur is None:
            return None
        _, parts, sens, garde_type, garde_pour, n = meilleur
        morceaux = [reference, " ".join(parts), "pour" if garde_pour else "",
                    type_appareil if garde_type else "", ", ".join(marques[:n])]
        title = " ".join(" ".join(morceaux).split())
        return title, sens, marques[:n]

    def _assemblages_libelle(self, blocs: list, contracter: bool) -> list:
        """
        Versions possibles du libellé : chaque bloc gardé (en entier ou, si
        `contracter`, sans son « de »), ou retiré ; un bloc n'est gardé que si son
        parent l'est, la tête toujours, un sigle jamais. Chaque version :
        (textes, valeur, nb de « de » retirés, (largeur fract., hintée, car.),
        valeur des blocs de sens, contient « pour »).
        """
        if not blocs:
            return [([], 0.0, 0, (0.0, 0, 0), 0.0, False)]
        # Garde-fou : 2ⁿ versions. Les libellés réels ont au plus une vingtaine de
        # versions ; au-delà de MAX_BLOCS_TITLE blocs, les derniers sont écartés
        # (ils ne tiendraient pas dans le title de toute façon)
        blocs = blocs[:self.MAX_BLOCS_TITLE]
        versions = []
        etats = [None] * len(blocs)   # texte gardé, ou None

        def parcourir(i, valeur, nb_contr):
            if i == len(blocs):
                parts = [t for t in etats if t is not None]
                texte = self._nettoyer_libelle(" ".join(parts))
                f, h = largeurs_px(texte, TAILLE_TITLE_PX)
                sens = sum(b.valeur for b, t in zip(blocs, etats)
                           if t is not None and decoupe_libelle.SENS <= b.valeur < float("inf"))
                a_pour = "pour" in texte.lower().split()
                versions.append(([texte], valeur, nb_contr, (f, h, len(texte)), sens, a_pour))
                return
            bloc = blocs[i]
            parent_garde = bloc.parent is None or etats[bloc.parent] is not None
            if bloc.valeur == float("inf"):
                etats[i] = bloc.texte
                parcourir(i + 1, valeur, nb_contr)
                return
            if parent_garde and bloc.valeur > 0:
                etats[i] = bloc.texte
                parcourir(i + 1, valeur + bloc.valeur, nb_contr)
                if contracter and bloc.contracte:
                    etats[i] = bloc.contracte
                    parcourir(i + 1, valeur + bloc.valeur, nb_contr + 1)
            etats[i] = None
            parcourir(i + 1, valeur, nb_contr)

        parcourir(0, 0.0, 0)
        return versions

    def _nettoyer_libelle(self, texte: str) -> str:
        """Pas de fin sur un mot de liaison ni une ponctuation, pas de parenthèse
        ouverte (« Tuyau, » quand « chambre » est retiré)."""
        mots = texte.split()
        while len(mots) > 1 and (mots[-1].lower().strip(",;:") in self.MOTS_DE_LIAISON
                                 or mots[-1].lower().endswith(("'", "’"))):
            mots = mots[:-1]
        texte = " ".join(mots).rstrip(",;: ")
        if texte.count("(") > texte.count(")"):
            texte = texte[:texte.rindex("(")].rstrip(" ,;:-")
        return texte

    def _tient_title(self, title: str, max_length: int) -> bool:
        return (len(title) <= max_length
                and largeur_px(title, TAILLE_TITLE_PX) <= self.TITLE_MAX_PX)

    def _tient_description(self, texte: str, max_length: int) -> bool:
        return (len(texte) <= max_length
                and largeur_px(texte, TAILLE_DESCRIPTION_PX) <= self.DESCRIPTION_MAX_PX)

    @handle_seo_generation_errors()
    def generate_meta_description(self, reference: str, description: str, type_appareil: str,
                                 fabricants: List[str], max_length: int = DESCRIPTION_MAX_CARACTERES,
                                 n_modeles: int = 0, anciennes_refs: Optional[List[str]] = None,
                                 variante: int = 0,
                                 equivalentes: Optional[List[str]] = None,
                                 appellations=None) -> Dict[str, any]:
        """
        Générer une méta description via un tirage pondéré contextuel (L2/L3) :
        pool générique (unicité à grande échelle) enrichi de templates de segment
        (type d'appareil) et de forte compatibilité (n_modeles), favorisés sans jamais
        évincer la diversité générique.
        La référence est la référence courante (résolue en amont). anciennes_refs, si
        fourni, liste les références qu'elle remplace, les plus pertinentes d'abord :
        les MAX_ANCIENNES_REFS premières sont alors toujours citées (une seule si les
        deux ne laissent la place à aucune marque).
        equivalentes, si fourni, liste ses réfs équivalentes hors chaîne (autres
        marques), les plus pertinentes d'abord : MAX_EQUIVALENTES citées au plus.
        Avec les deux à la fois : 1 ancienne + 1 équivalente (décision client).
        Le gabarit est fixe pour une référence donnée (voir _ordre_deterministe) ;
        `variante` > 0 passe aux formulations suivantes (Maj+clic dans l'interface).

        `appellations` (Appellations, facultatif) : l'appareil peut être cité sous
        une autre appellation si le champ « meta_description » varie, à condition
        de ne coûter ni troncature, ni marque, ni réf. liée ; son genre accorde
        « un » / « une ». Le gabarit (segment compris) suit toujours le type en base.
        """
        reference_clean = reference.strip()
        description_clean = self._adjust_first_char(description.strip(), upper=False)
        type_clean = self._type_des_metas(type_appareil)
        anciennes = [r.strip() for r in (anciennes_refs or []) if r and r.strip()]
        anciennes = anciennes[:self.MAX_ANCIENNES_REFS]
        equivs = [r.strip() for r in (equivalentes or []) if r and r.strip()]
        equivs = equivs[:self.MAX_EQUIVALENTES]
        if anciennes and equivs:
            anciennes, equivs = anciennes[:1], equivs[:1]
        a_des_refs_liees = bool(anciennes or equivs)

        article = self._get_article(description_clean)
        description_with_article = f"{article} {description_clean}"

        template = self._choose_description_template(type_clean, n_modeles, a_des_refs_liees,
                                                     reference_clean, variante)
        pool, poids = self._pool_description(type_clean, n_modeles, a_des_refs_liees)
        nb_variantes = len(pool)
        a_des_marques = bool(self._marques_uniques(fabricants))

        anciennes_prevues, equivs_prevues = anciennes, equivs

        def _rediger(appel):
            # Le gabarit prévu, puis, s'il ne laisse la place à aucune marque ou oblige à
            # couper la phrase (« … compatible avec plus de 200 »), les suivants dans
            # l'ordre propre à la référence : le résultat reste fixe pour une référence.
            ordre = self._ordre_deterministe(pool, poids, reference_clean)
            depart = ordre.index(template) if template in ordre else 0
            candidats = [template] + [ordre[(depart + k) % len(ordre)] for k in range(1, len(ordre))
                                      if ordre[(depart + k) % len(ordre)] != template]
            # Avec des équivalentes, un 1er passage n'accepte qu'un gabarit qui garde TOUTES
            # les réfs prévues : sinon le repli (une seule réf liée) sacrifierait
            # l'équivalente dès le gabarit prévu, alors qu'un suivant tient en entier
            # (34 fiches sur 329 au 2026-10-08). Sans équivalente : un seul passage, comme
            # avant — les métas existantes restent identiques au caractère près.
            nb_prevu = len(anciennes_prevues) + len(equivs_prevues)
            exigences = (True, False) if equivs_prevues else (False,)
            premier = choisi = None
            rendus = {}
            for toutes_les_refs in exigences:
                for candidat in candidats:
                    if candidat not in rendus:
                        rendus[candidat] = self._remplir_description(
                            candidat, fabricants, anciennes_prevues, reference_clean, description_with_article,
                            appel.terme, n_modeles, max_length, equivs_prevues, appel.feminin)
                    rendu = rendus[candidat]
                    premier = premier or (candidat, rendu)
                    texte, fabricants_rendus, a_citees, e_citees = rendu
                    if toutes_les_refs and len(a_citees) + len(e_citees) < nb_prevu:
                        continue
                    if (fabricants_rendus or not a_des_marques) and self._tient_description(texte, max_length):
                        choisi = (candidat, rendu)
                        break
                if choisi:
                    break
            # Aucun ne tient en entier : le gabarit prévu, raccourci
            gabarit, (texte_complet, marques_str, a_citees, e_citees) = choisi or premier

            return (gabarit, texte_complet, marques_str, a_citees, e_citees,
                    self._smart_truncate_description(texte_complet, max_length))

        appellation = Appellation(type_clean, MASCULIN, True)
        if appellations is not None:
            appellation = appellations.principal(type_clean)
        redaction = _rediger(appellation)
        if appellations is not None:
            choix = appellations.choisir(type_clean, reference_clean, 'meta_description')
            if not choix.principal:
                variante_redigee = _rediger(choix)
                # L'appellation ne doit rien coûter : ni troncature, ni marque, ni réf. liée
                if self._redaction_au_moins_aussi_complete(variante_redigee, redaction, fabricants):
                    appellation, redaction = choix, variante_redigee
        template, description_text, fabricants_str, anciennes, equivs, final_description = redaction
        complements = []
        if final_description == description_text:
            final_description, complements = self._completer_description(
                final_description, reference_clean, n_modeles, max_length)
            description_text = final_description

        generation_info = {
            'template_used': template,
            'original_length': len(description_text),
            'final_length': len(final_description),
            'truncated': len(final_description) < len(description_text),
            'within_limit': self._tient_description(final_description, max_length),
            'largeur_px': round(largeur_px(final_description, TAILLE_DESCRIPTION_PX)),
            'fabricants_used': fabricants_str,
            'fabricants_count': len(fabricants),
            'n_modeles': n_modeles,
            'anciennes_refs': anciennes,
            'equivalentes': equivs,
            'is_supersession': '{anciennes_refs}' in template,
            'variante': variante % nb_variantes,
            'nb_variantes': nb_variantes,
            'appellation': appellation.terme,
            'complements': complements,
        }

        self.last_generation_info['description'] = generation_info

        return {
            'description': final_description,
            'length': len(final_description),
            'info': generation_info
        }
    
    def _completer_description(self, texte: str, reference: str, n_modeles: int,
                               max_length: int) -> Tuple[str, List[str]]:
        """
        Description complétée d'arguments si elle est plus étroite que
        SEUIL_REMPLISSAGE_PX : (texte, compléments ajoutés).

        Compléments dans un ordre propre à la référence (même tirage pondéré que
        les gabarits, graine distincte) : une référence donne toujours le même
        résultat. Un complément est écarté si la phrase dit déjà la même chose
        (mots exclusifs) ; sinon sa formulation la plus longue qui tient est
        retenue. Introduit par une virgule, sauf derrière des références
        (« anciennes réf. X et Y, Chronopost J+1 » se lirait comme une référence
        de plus) : la phrase se termine alors, et le complément commence la
        suivante par une majuscule. Jamais de tiret long (décision client
        2026-12-09).
        """
        candidats = list(self.COMPLEMENTS_DESCRIPTION)
        if n_modeles >= self.COMPAT_MODELS_THRESHOLD:
            formulations, exclus, poids = self.COMPLEMENT_COMPAT
            nb = self._formuler_nb_modeles(n_modeles)
            candidats.append((tuple(f.format(nb_modeles=nb) for f in formulations), exclus, poids))
        par_cle = {c[0][0]: c for c in candidats}
        ordre = self._ordre_deterministe(list(par_cle), [c[2] for c in candidats],
                                         f"{reference}#complements")

        ajoutes: List[str] = []
        while (len(ajoutes) < self.MAX_COMPLEMENTS
               and largeur_px(texte, TAILLE_DESCRIPTION_PX) < self.SEUIL_REMPLISSAGE_PX):
            derriere_des_refs = "réf." in re.split(r", |\) | : ", texte)[-1]
            liaison = ". " if derriere_des_refs else ", "
            retenu = None
            for cle in ordre:
                formulations, exclus, _ = par_cle[cle]
                if any(mot.lower() in texte.lower() for mot in exclus):
                    continue
                if derriere_des_refs:
                    formulations = tuple(f[0].upper() + f[1:] for f in formulations)
                retenu = next((f for f in formulations
                               if self._tient_description(f"{texte}{liaison}{f}", max_length)), None)
                if retenu:
                    break
            if not retenu:
                break
            texte = f"{texte}{liaison}{retenu}"
            ajoutes.append(retenu)
        return texte, ajoutes

    def _remplir_description(self, template: str, fabricants: List[str], anciennes: List[str],
                             reference: str, description_with_article: str, type_appareil: str,
                             n_modeles: int, max_length: int,
                             equivalentes: Optional[List[str]] = None, feminin: bool = False
                             ) -> Tuple[str, str, List[str], List[str]]:
        """
        Rend un gabarit : (texte, marques retenues, anciennes réfs citées,
        équivalentes citées).
        Une seule réf liée si deux ne laissent la place à aucune marque : l'ancienne
        est gardée de préférence (décision client initiale : toujours la citer).
        """
        equivalentes = list(equivalentes or [])
        anciennes_str = self._formuler_refs_liees(anciennes, equivalentes)
        fabricants_str = self._select_fabricants_for_description(
            fabricants, template, reference, description_with_article, type_appareil, max_length,
            anciennes_refs=anciennes_str, n_modeles=n_modeles, feminin=feminin
        )
        if not fabricants_str and fabricants and len(anciennes) + len(equivalentes) > 1:
            if anciennes:
                anciennes, equivalentes = anciennes[:1], []
            else:
                equivalentes = equivalentes[:1]
            anciennes_str = self._formuler_refs_liees(anciennes, equivalentes)
            fabricants_str = self._select_fabricants_for_description(
                fabricants, template, reference, description_with_article, type_appareil,
                max_length, anciennes_refs=anciennes_str, n_modeles=n_modeles, feminin=feminin
            )
        texte = template.format(
            description=description_with_article,
            description_cap=self._adjust_first_char(description_with_article, upper=True),
            reference=reference,
            type_appareil=type_appareil,
            type_appareil_cap=self._adjust_first_char(type_appareil, upper=True),
            un_type_appareil=Appellation(type_appareil, 'f' if feminin else MASCULIN,
                                         True).avec_article_indefini(),
            fabricants=fabricants_str,
            anciennes_refs=anciennes_str,
            nb_modeles=self._formuler_nb_modeles(n_modeles),
        )
        # " ".join(split()) : un {fabricants} vide ne laisse pas de double espace ;
        # ni d'espace avant une virgule (« pour congélateur , compatible »)
        return " ".join(texte.split()).replace(" ,", ","), fabricants_str, anciennes, equivalentes

    @classmethod
    def _redaction_au_moins_aussi_complete(cls, autre: tuple, reference: tuple,
                                           fabricants: List[str]) -> bool:
        """Rédaction `autre` (gabarit, texte, marques, anciennes, équivalentes, final)
        sans troncature et avec au moins autant de marques et de réfs liées que `reference`."""
        def _nb_marques(marques_str: str) -> int:
            return sum(1 for m in cls._marques_uniques(fabricants) if m and m in marques_str)
        _, texte, marques, anciennes, equivs, final = autre
        _, _, marques_ref, anciennes_ref, equivs_ref, _ = reference
        return (final == texte
                and _nb_marques(marques) >= _nb_marques(marques_ref)
                and len(anciennes) + len(equivs) >= len(anciennes_ref) + len(equivs_ref))

    def _segment_templates_for(self, type_norm: str) -> List[str]:
        """
        Retourne les templates de segment pour un type d'appareil normalisé.
        Matching par la clé la plus LONGUE contenue dans le type (et non ==), pour
        gérer les variantes ("lave-linge top" → "lave-linge", "four micro-ondes" →
        "micro-ondes" plutôt que "four"). Retourne [] si aucun segment ne correspond.
        """
        if not type_norm:
            return []
        best_key = None
        for key in self.SEGMENT_DESCRIPTION_TEMPLATES:
            if key in type_norm and (best_key is None or len(key) > len(best_key)):
                best_key = key
        return self.SEGMENT_DESCRIPTION_TEMPLATES[best_key] if best_key else []

    def _pool_description(self, type_norm: str, n_modeles: int,
                          a_des_anciennes_refs: bool) -> Tuple[List[str], List[float]]:
        """
        Gabarits de description possibles et leur poids (L2/L3).
        Une référence qui en remplace d'autres n'utilise que les gabarits de
        supersession : ses anciennes références sont toujours citées.
        Le pool générique (25 templates) est TOUJOURS présent — garantie d'unicité
        et de diversité à grande échelle. Les templates contextuels (segment,
        forte compatibilité, supersession) ne rejoignent le pool que si leur signal
        est actif, avec un poids > 1 : favorisés sans jamais évincer le générique.
        """
        if a_des_anciennes_refs:
            pool = list(self.META_DESCRIPTION_TEMPLATES_SUPERSESSION)
            return pool, [1.0] * len(pool)

        pool = list(self.META_DESCRIPTION_TEMPLATES)
        weights = [1.0] * len(pool)

        def _boost(templates: List[str]) -> None:
            for tpl in templates:
                pool.append(tpl)
                weights.append(self.CONTEXT_TEMPLATE_WEIGHT)

        # L3 — segment d'appareil (appareil et marques en tête)
        _boost(self._segment_templates_for(type_norm))
        # L2 — forte compatibilité (la pièce équipe beaucoup de modèles)
        if n_modeles >= self.COMPAT_MODELS_THRESHOLD:
            _boost(self.META_DESCRIPTION_TEMPLATES_COMPAT)

        return pool, weights

    def _choose_description_template(self, type_norm: str, n_modeles: int,
                                     a_des_anciennes_refs: bool = False, reference: str = "",
                                     variante: int = 0) -> str:
        """Gabarit de description, fixe pour une référence (voir _ordre_deterministe)."""
        pool, weights = self._pool_description(type_norm, n_modeles, a_des_anciennes_refs)
        ordre = self._ordre_deterministe(pool, weights, reference)
        return ordre[variante % len(ordre)]

    def _select_fabricants_for_description(self, fabricants: List[str], template: str,
                                         reference: str, description_with_article: str,
                                         type_appareil: str, max_length: int,
                                         anciennes_refs: str = "", n_modeles: int = 0,
                                         feminin: bool = False) -> str:
        """
        Jusqu'à MAX_MARQUES marques (« A, B et C »), autant qu'en laisse la place
        (DESCRIPTION_MAX_PX et max_length caractères, description rendue en entier).
        Retourne "" si même la première ne tient pas : une marque coupée serait pire.
        """
        marques = self._marques_uniques(fabricants)[:self.MAX_MARQUES]
        if not marques:
            return ""

        description_cap = self._adjust_first_char(description_with_article, upper=True)
        fmt_kwargs = dict(
            description=description_with_article,
            description_cap=description_cap,
            reference=reference,
            type_appareil=type_appareil,
            type_appareil_cap=self._adjust_first_char(type_appareil, upper=True),
            un_type_appareil=Appellation(type_appareil, 'f' if feminin else MASCULIN,
                                         True).avec_article_indefini(),
            fabricants="",
            anciennes_refs=anciennes_refs,
            nb_modeles=self._formuler_nb_modeles(n_modeles),
        )
        for n in range(len(marques), 0, -1):
            texte = self._joindre_marques_description(marques[:n])
            fmt_kwargs['fabricants'] = texte
            rendu = " ".join(template.format(**fmt_kwargs).split())
            if self._tient_description(rendu, max_length):
                return texte
        return ""

    @staticmethod
    def _formuler_nb_modeles(n_modeles: int) -> str:
        """
        Nombre de modèles arrondi vers le bas, STRICTEMENT inférieur au vrai nombre
        pour que « plus de X modèles » reste vrai (20 → « 10 », 1 236 → « 1 200 »).
        Pas de 10 sous 100, de 50 sous 1 000, de 100 sous 10 000, de 1 000 au-delà.
        Milliers séparés par une espace (« 12 000 »).
        """
        if n_modeles <= 10:
            return str(max(n_modeles - 1, 0))
        pas = 10 if n_modeles < 100 else 50 if n_modeles < 1000 else 100 if n_modeles < 10000 else 1000
        arrondi = (n_modeles - 1) // pas * pas
        return f"{arrondi:,}".replace(",", " ")

    @classmethod
    def _formuler_refs_liees(cls, anciennes: List[str], equivalentes: List[str]) -> str:
        """Texte du champ {anciennes_refs} : anciennes puis équivalentes, séparées
        par une virgule (« ancienne réf. X, réf. équivalente Z »)."""
        return ", ".join(p for p in (cls._formuler_anciennes_refs(anciennes),
                                     cls._formuler_equivalentes(equivalentes)) if p)

    @staticmethod
    def _formuler_equivalentes(equivalentes: List[str]) -> str:
        """« réf. équivalente X », « réf. équivalentes X et Y » ; "" s'il n'y en a pas."""
        if not equivalentes:
            return ""
        if len(equivalentes) == 1:
            return f"réf. équivalente {equivalentes[0]}"
        return "réf. équivalentes " + ", ".join(equivalentes[:-1]) + " et " + equivalentes[-1]

    @staticmethod
    def _formuler_anciennes_refs(anciennes: List[str]) -> str:
        """« ancienne réf. X », « anciennes réf. X et Y » ; "" s'il n'y en a pas."""
        if not anciennes:
            return ""
        if len(anciennes) == 1:
            return f"ancienne réf. {anciennes[0]}"
        return "anciennes réf. " + ", ".join(anciennes[:-1]) + " et " + anciennes[-1]

    @staticmethod
    def _joindre_marques_description(marques: List[str]) -> str:
        """« Candy », « Candy et Hoover », « Candy, Hoover et Otsein »."""
        if len(marques) <= 1:
            return "".join(marques)
        return ", ".join(marques[:-1]) + " et " + marques[-1]

    def _smart_truncate_description(self, description: str, max_length: int) -> str:
        """
        Retire des mots entiers à la fin jusqu'à tenir (pixels et caractères), sans
        ellipse ni ponctuation pendante (« … pour lave-linge , »).
        """
        while not self._tient_description(description, max_length) and " " in description:
            description = description.rsplit(" ", 1)[0].rstrip(" —–-,:;")
        return description

    # Mots qui commencent le libellé au pluriel sans en être un : finir par -s/-x
    # ne suffit pas (« votre bras de lavage », « votre corps de chauffe »). « clips »
    # reste pluriel (« vos clips de fixation »).
    SINGULIERS_EN_S_X = frozenset({
        "avis", "bras", "châssis", "chassis", "choix", "circlips", "corps", "dessous",
        "dessus", "ens", "ens.", "flux", "gaz", "gros", "index", "jus", "mors", "os",
        "pas", "poids", "prix", "puits", "relais", "tamis", "tapis", "vis",
    })
    # Premiers mots qui annoncent un pluriel
    DETERMINANTS_PLURIELS = frozenset({"des", "les", "deux", "trois", "quatre", "cinq", "six"})

    def _get_article(self, description: str) -> str:
        """
        Article possessif (votre/vos) accordé au PREMIER mot du libellé, le nom de
        la pièce : « vos charbons moteur », « votre lot de 2 filtres », « votre
        évaporateur à plaques ». Pluriel si ce mot est un déterminant pluriel
        (« des », « deux »…), un nombre de 2 à 99 (« 2 filtres », mais « 1/2 cuve »)
        ou finit par -s/-x sans être un singulier connu (SINGULIERS_EN_S_X).
        Avant l'audit 2026-12-09, un mot pluriel n'importe où dans le libellé
        suffisait (« vos lot de 2 filtres »), et « charbons », « balais »,
        « supports » restaient au singulier.
        """
        mots = description.lower().split() if description else []
        if not mots:
            return 'votre'
        premier = mots[0].strip(",;:()")
        if not premier:
            return 'votre'
        if premier in self.DETERMINANTS_PLURIELS:
            return 'vos'
        if premier.isdigit():
            return 'vos' if 1 < int(premier) < 100 else 'votre'
        if (len(premier) > 2 and premier[-1] in "sx"
                and premier not in self.SINGULIERS_EN_S_X):
            return 'vos'
        return 'votre'
