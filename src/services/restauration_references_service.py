"""
Restauration des références d'appareils amputées (2026-12-24).

Le ménage des marques du 2026-11-24 avait retiré la marque collée dans les
références (« EDSON FEE10NB » → « FEE10NB »). L'import garde depuis les
références telles quelles : le même appareil est revenu sous sa forme complète,
en doublon que « Nettoyer les doublons » ne voit pas (réf. modèle différente).

La liste figée du ménage (`menage_marques.csv`) donne les valeurs d'avant ; elles
sont remises et leur présence dans Agora, sur le site ou dans EveryParts est notée.
Seules les références sont reprises : les marques renommées (Concorde, Glem Gas)
le restent.

Doublon (mêmes références complètes, même marque) : **l'appareil le plus ancien
est gardé et prend le type du plus récent** (décision utilisateur 2026-12-24) ;
les pièces des deux sont réunies. Marques différentes : pas de fusion, à relire.

Une valeur changée depuis la liste n'est jamais écrasée. Tout est écrit en une
seule transaction ; le retour arrière se fait en restaurant la sauvegarde.
"""

import csv
import json
from collections import Counter, defaultdict
from dataclasses import astuple, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from ..core.logger import app_logger
from ..utils.marque_collee import cle_marque
from .base_service import BaseService
from .menage_marques_service import NATURE_REFERENCE, LigneMenage

SOURCE_AUCUNE = 'aucune'
# Remarque portée à la main dans la liste : le type du doublon est faux, l'ancien reste
TYPE_GARDE = "type gardé"
PROVENANCE = "restauration des références"

# Colonnes lues, dans cet ordre, par `calculer_restauration`
COLONNES = ('id', 'type', 'manufacturer', 'ref_modele', 'commercial_ref', 'created_at')

_TAILLE_PAQUET = 500


@dataclass(frozen=True)
class LigneRestauration:
    """Un appareil à restaurer, avec son doublon éventuel."""
    id: int
    marque: str
    ref_avant: str
    com_avant: str
    ref_apres: str
    com_apres: str
    source: str                     # où la forme complète a été retrouvée
    doublon: Optional[int] = None   # appareil plus récent, fusionné dans `id`
    type_avant: str = ''
    type_apres: str = ''            # type du doublon s'il en a un
    remarque: str = ''              # à relire


ENTETES = tuple(f.name for f in fields(LigneRestauration))


@dataclass
class BilanRestauration:
    a_faire: List[LigneRestauration] = field(default_factory=list)
    deja_faites: List[LigneRestauration] = field(default_factory=list)
    ignorees: List[Tuple[LigneRestauration, str]] = field(default_factory=list)
    nb_appareils_avant: int = 0
    nb_appareils_apres: Optional[int] = None
    ecrit: bool = False

    @property
    def fusions(self) -> List[LigneRestauration]:
        return [l for l in self.a_faire if l.doublon is not None]

    @property
    def types_changes(self) -> List[LigneRestauration]:
        return [l for l in self.a_faire if l.type_apres != l.type_avant]

    @property
    def comptage_conforme(self) -> bool:
        return (self.nb_appareils_apres is not None
                and self.nb_appareils_avant - self.nb_appareils_apres == len(self.fusions))


# ── Liste ──────────────────────────────────────────────────────────────────

def cle_paire(ref: Optional[str], com: Optional[str]) -> Tuple[str, str]:
    return (ref or '').strip().upper(), (com or '').strip().upper()


def calculer_restauration(lignes_menage: Iterable[LigneMenage], appareils: Iterable[Tuple],
                          chercher_sources: Callable[[set], Dict[Tuple[str, str], str]]
                          ) -> List[LigneRestauration]:
    """Liste à relire puis figer. `appareils` : tuples dans l'ordre de COLONNES ;
    `chercher_sources` : clés de paires → source qui les connaît."""
    changements: Dict[int, Dict[str, LigneMenage]] = defaultdict(dict)
    for l in lignes_menage:
        if l.nature == NATURE_REFERENCE:
            changements[l.appareil_id][l.champ] = l

    par_id = {a[0]: dict(zip(COLONNES, a)) for a in appareils}
    par_paire = defaultdict(list)
    for a in par_id.values():
        par_paire[cle_paire(a['ref_modele'], a['commercial_ref'])].append(a)

    restaures = {}
    for ident, champs in changements.items():
        a = par_id.get(ident)
        # Valeur changée depuis le ménage (ou déjà remise) : on n'y touche pas
        if a is None or any((a[c] or '').strip() != l.apres for c, l in champs.items()):
            continue
        restaures[ident] = tuple(champs[c].avant if c in champs else (a[c] or '').strip()
                                 for c in ('ref_modele', 'commercial_ref'))
    sources = chercher_sources({cle_paire(*p) for p in restaures.values()})

    resultat = []
    for ident, (ref, com) in sorted(restaures.items()):
        a = par_id[ident]
        type_avant = type_apres = (a['type'] or '').strip()
        source = sources.get(cle_paire(ref, com), SOURCE_AUCUNE)
        remarques = [] if source != SOURCE_AUCUNE else ["forme complète absente des sources"]
        doublon = None
        jumeaux = [j for j in par_paire.get(cle_paire(ref, com), ()) if j['id'] != ident]
        if len(jumeaux) > 1:
            remarques.append("plusieurs doublons : " + ", ".join(str(j['id']) for j in jumeaux))
        elif jumeaux:
            j = jumeaux[0]
            if cle_marque(j['manufacturer'] or '') != cle_marque(a['manufacturer'] or ''):
                remarques.append(f"doublon {j['id']} d'une autre marque ({j['manufacturer']})")
            elif _anciennete(j) < _anciennete(a):
                remarques.append(f"doublon {j['id']} plus ancien")
            else:
                doublon = j['id']
                type_apres = (j['type'] or '').strip() or type_avant
        resultat.append(LigneRestauration(
            ident, (a['manufacturer'] or '').strip(), (a['ref_modele'] or '').strip(),
            (a['commercial_ref'] or '').strip(), ref, com, source, doublon,
            type_avant, type_apres, " ; ".join(remarques)))
    return resultat


def _anciennete(appareil: Dict) -> Tuple[str, int]:
    return str(appareil['created_at'] or ''), appareil['id']


def ecrire_liste(chemin, lignes: Iterable[LigneRestauration]) -> None:
    with Path(chemin).open('w', encoding='utf-8', newline='') as fichier:
        ecrivain = csv.writer(fichier, delimiter=';', lineterminator='\n')
        ecrivain.writerow(ENTETES)
        for l in lignes:
            ecrivain.writerow('' if v is None else v for v in astuple(l))


def lire_liste(chemin) -> List[LigneRestauration]:
    """Lire et contrôler la liste figée (ValueError, message en français)."""
    chemin = Path(chemin)
    lignes, vus = [], set()
    with chemin.open(encoding='utf-8', newline='') as fichier:
        lecteur = csv.DictReader(fichier, delimiter=';')
        if tuple(lecteur.fieldnames or ()) != ENTETES:
            raise ValueError(f"{chemin.name} : en-tête inattendu")
        for v in lecteur:
            ou = f"{chemin.name}, ligne {lecteur.line_num}"
            if None in v or None in v.values():
                raise ValueError(f"{ou} : nombre de colonnes inattendu")
            try:
                v['id'] = int(v['id'])
                v['doublon'] = int(v['doublon']) if v['doublon'].strip() else None
            except ValueError:
                raise ValueError(f"{ou} : identifiant invalide") from None
            l = LigneRestauration(**v)
            if not l.ref_apres.strip() and not l.com_apres.strip():
                raise ValueError(f"{ou} : références vides")
            if l.doublon is None and l.type_apres != l.type_avant:
                raise ValueError(f"{ou} : type changé sans doublon")
            idents = {l.id} | ({l.doublon} if l.doublon is not None else set())
            if l.id == l.doublon or idents & vus:
                raise ValueError(f"{ou} : appareil cité deux fois")
            vus |= idents
            lignes.append(l)
    return lignes


# ── Service ────────────────────────────────────────────────────────────────

class RestaurationReferencesService(BaseService):
    """Applique la liste figée de restauration."""

    def __init__(self, db_manager, parent_window=None, parent=None):
        super().__init__(parent_window, parent)
        self.db = db_manager

    def _nb_appareils(self) -> int:
        return self.db.execute_query("SELECT COUNT(*) FROM appareils")[0][0]

    def _lire(self, idents: Iterable[int]) -> Dict[int, Tuple[str, str, str, str]]:
        """id → (type, marque, réf. modèle, réf. commerciale)"""
        idents, trouves = sorted(set(idents)), {}
        for debut in range(0, len(idents), _TAILLE_PAQUET):
            paquet = idents[debut:debut + _TAILLE_PAQUET]
            for r in self.db.execute_query(
                    "SELECT id, type, manufacturer, ref_modele, commercial_ref FROM appareils "
                    f"WHERE id IN ({','.join('?' * len(paquet))})", paquet):
                trouves[r[0]] = tuple((v or '').strip() for v in r[1:])
        return trouves

    def preparer(self, lignes: Iterable[LigneRestauration]) -> BilanRestauration:
        """Comparer la liste à la base ; n'écrit rien."""
        lignes = list(lignes)
        bilan = BilanRestauration(nb_appareils_avant=self._nb_appareils())
        base = self._lire([l.id for l in lignes]
                          + [l.doublon for l in lignes if l.doublon is not None])
        for l in lignes:
            raison = self._ecart(l, base)
            if raison is None:
                bilan.a_faire.append(l)
            elif raison == '':
                bilan.deja_faites.append(l)
            else:
                bilan.ignorees.append((l, raison))
        return bilan

    @staticmethod
    def _ecart(l: LigneRestauration, base) -> Optional[str]:
        """None = à faire, '' = déjà fait, sinon la raison de ne pas y toucher."""
        a = base.get(l.id)
        if a is None:
            return "appareil absent"
        type_, marque, ref, com = a
        j = base.get(l.doublon) if l.doublon is not None else None
        if (ref, com) == (l.ref_apres, l.com_apres) and j is None:
            return ''
        if (ref, com) != (l.ref_avant, l.com_avant):
            return f"références en base « {ref} - {com} »"
        if l.doublon is None:
            return None
        if j is None:
            return f"doublon {l.doublon} absent"
        if type_ != l.type_avant:
            return f"type en base « {type_} »"
        type_garde = l.remarque.startswith(TYPE_GARDE) and l.type_apres == l.type_avant
        if not type_garde and (j[0] or l.type_avant) != l.type_apres:
            return f"type du doublon en base « {j[0]} »"
        if cle_marque(j[1]) != cle_marque(marque):
            return "marques différentes"
        if cle_paire(j[2], j[3]) != cle_paire(l.ref_apres, l.com_apres):
            return f"références du doublon en base « {j[2]} - {j[3]} »"
        return None

    def executer(self, lignes: Iterable[LigneRestauration]) -> BilanRestauration:
        bilan = self.preparer(lignes)
        if bilan.a_faire:
            bilan.ecrit = bool(self.db.restaurer_appareils(
                [(l.id, l.ref_avant, l.ref_apres, l.com_apres,
                  l.type_apres if l.type_apres != l.type_avant else None, l.doublon)
                 for l in bilan.a_faire],
                self._historique(bilan.a_faire)))
        else:
            bilan.ecrit = True
        bilan.nb_appareils_apres = self._nb_appareils()
        app_logger.info(f"[Restauration réf.] écrit={bilan.ecrit}, {len(bilan.a_faire)} appareil(s), "
                        f"{len(bilan.fusions)} fusion(s), {len(bilan.ignorees)} ignorée(s)")
        return bilan

    @staticmethod
    def _historique(lignes: List[LigneRestauration]) -> List[Tuple]:
        """Une ligne par champ changé et une par fusion, comme le ménage."""
        quand = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        details = json.dumps([f"(source : {PROVENANCE})"], ensure_ascii=False)
        histo = []
        for l in lignes:
            appareil = f"{l.ref_apres} - {l.com_apres}" if l.com_apres else l.ref_apres
            for libelle, avant, apres in (
                    ('Référence modèle', l.ref_avant, l.ref_apres),
                    ('Référence commerciale', l.com_avant, l.com_apres),
                    ('Type', l.type_avant, l.type_apres)):
                if avant != apres:
                    histo.append((quand, 'edit', f"[{libelle}]  '{avant}' → '{apres}'",
                                  details, appareil, libelle, avant, apres))
            if l.doublon is not None:
                histo.append((quand, 'delete',
                              f"Doublon « {appareil} » (id {l.doublon}) fusionné dans l'id {l.id}",
                              details, appareil, None, None, None))
        return histo


def resume(lignes: Iterable[LigneRestauration]) -> Counter:
    """Comptages pour l'affichage du script."""
    c = Counter()
    for l in lignes:
        c['appareils'] += 1
        c[f'source {l.source}'] += 1
        c['fusions'] += l.doublon is not None
        c['types repris du plus récent'] += l.type_apres != l.type_avant
        c['à relire'] += bool(l.remarque)
    return c
