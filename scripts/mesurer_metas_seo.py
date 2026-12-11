"""
Banc de mesure des métas SEO (méta title et méta description) sur la base réelle.

Tire au hasard des pièces de la base (libellé renseigné, non obsolètes, au moins un
appareil associé), prépare leurs données comme les boutons Méta (SEOService : lignée,
supersession, équivalentes) et mesure les métas produites : largeur affichée,
caractères, raccourcissements. La base est ouverte en LECTURE SEULE.

Usage :
    python3 scripts/mesurer_metas_seo.py [--base data/appareils.db] [--n 600]
                                         [--graine 1] [--sortie metas.json]
                                         [--comparer avant.json]

--sortie   enregistre chaque méta (JSON) pour une comparaison ultérieure ;
--comparer compare avec un JSON enregistré : métas changées, exemples avant/après.
"""

import argparse
import json
import os
import random
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from src.data.database_manager import DatabaseManager  # noqa: E402
from src.ui.seo_service import SEOService  # noqa: E402
from src.utils.seo_generator import SEOGenerator  # noqa: E402


class _BaseLectureSeule(DatabaseManager):
    """DatabaseManager sur une connexion en lecture seule, sans migration."""

    def __init__(self, chemin: str):
        self._chemin_lecture = chemin
        super().__init__(chemin)

    def _connect(self):
        self.conn = sqlite3.connect(f"file:{self._chemin_lecture}?mode=ro", uri=True,
                                    check_same_thread=False)
        self.cursor = self.conn.cursor()

    def _setup_database(self):
        pass

    def _activer_cles_etrangeres(self):
        pass


class _Texte:
    def __init__(self, texte: str):
        self._texte = texte

    def text(self) -> str:
        return self._texte


class _Tableau:
    def rowCount(self) -> int:
        return 1


class _FenetreFactice:
    """Le strict nécessaire de la fenêtre principale pour SEOService."""

    def __init__(self, db):
        self.db_manager = db
        self.table = _Tableau()
        self.search_input = _Texte("")


def _mesurer(base: str, n: int, graine: int) -> list:
    fenetre = _FenetreFactice(_BaseLectureSeule(base))
    seo = SEOService(fenetre)
    seo._signaler_refus = lambda *a, **k: None
    seo._signaler_absence_de_donnees = lambda *a, **k: None

    refs = [r[0] for r in fenetre.db_manager.conn.execute(
        "SELECT p.ref_piece FROM pieces p "
        "WHERE p.description IS NOT NULL AND TRIM(p.description) <> '' AND p.is_obsolete = 0 "
        "AND EXISTS (SELECT 1 FROM piece_associations pa WHERE pa.piece_id = p.id) "
        "ORDER BY p.ref_piece").fetchall()]
    random.Random(graine).shuffle(refs)

    mesures = []
    for ref in refs[:n]:
        fenetre.search_input = _Texte(ref)
        donnees = seo._get_current_search_data_for_reference(ref)
        if not donnees:
            continue
        ref_obsolete = seo._resolve_supersession(donnees)
        if ref_obsolete:
            donnees = seo._enrich_with_supersession_data(donnees, ref_obsolete)
        seo._completer_avec_equivalentes(donnees)
        title = seo.calculer_meta_title(donnees)
        desc = seo.calculer_meta_description(donnees)
        mesures.append({
            'reference': donnees['reference'],
            'title': title['title'],
            'title_px': title['info']['largeur_px'],
            'title_raccourci': title['info']['truncated'],
            'title_marques': title['info']['fabricants_count'],
            'description': desc['description'],
            'description_px': desc['info']['largeur_px'],
            'description_raccourcie': desc['info']['truncated'],
            'gabarit': desc['info']['template_used'],
            'complements': desc['info'].get('complements', []),
            'description_marques': desc['info'].get('fabricants_used', ''),
            'description_refs_liees': (len(desc['info'].get('anciennes_refs') or [])
                                       + len(desc['info'].get('equivalentes') or [])),
        })
    return mesures


def _repartition(valeurs: list) -> str:
    v = sorted(valeurs)
    n = len(v)
    return (f"min {v[0]}  p10 {v[n // 10]}  médiane {v[n // 2]}  p90 {v[9 * n // 10]}  "
            f"max {v[-1]}")


def _rapport(mesures: list) -> None:
    n = len(mesures)
    print(f"{n} fiches mesurées\n")
    print(f"Title        px : {_repartition([m['title_px'] for m in mesures])}"
          f"   (limite {SEOGenerator.TITLE_MAX_PX})")
    print(f"             car. : {_repartition([len(m['title']) for m in mesures])}")
    print(f"             raccourcis : {sum(m['title_raccourci'] for m in mesures)}")
    print(f"Description  px : {_repartition([m['description_px'] for m in mesures])}"
          f"   (limite {SEOGenerator.DESCRIPTION_MAX_PX})")
    print(f"             car. : {_repartition([len(m['description']) for m in mesures])}")
    for seuil in (700, 750, 800):
        print(f"             sous {seuil} px : "
              f"{sum(m['description_px'] < seuil for m in mesures)}")
    print(f"             raccourcies : {sum(m['description_raccourcie'] for m in mesures)}")
    print(f"             complétées : {sum(bool(m['complements']) for m in mesures)}")


def _nb_marques_citees(marques: str) -> int:
    """Marques d'une liste rédigée « A, B et C » (0 si vide)."""
    return len([m for m in marques.replace(" et ", ", ").split(", ") if m.strip()])


def _comparer(mesures: list, chemin_avant: str) -> None:
    with open(chemin_avant, encoding='utf-8') as f:
        avant = {m['reference']: m for m in json.load(f)}
    communes = [m for m in mesures if m['reference'] in avant]
    titles = [m for m in communes if m['title'] != avant[m['reference']]['title']]
    descs = [m for m in communes if m['description'] != avant[m['reference']]['description']]
    print(f"\nComparaison avec {chemin_avant} ({len(communes)} fiches communes)")
    print(f"  titles changés : {len(titles)}")
    print(f"  descriptions changées : {len(descs)}")
    # Une description changée doit commencer par l'ancienne (complément ajouté au bout)
    autres = [m for m in descs
              if not m['description'].startswith(avant[m['reference']]['description'])]
    print(f"  dont changées ailleurs qu'à la fin : {len(autres)}")
    # Marques et réfs liées citées : une réécriture ne doit pas en faire perdre
    # (champs absents des JSON enregistrés avant leur ajout : comparaison sautée)
    for champ, compter in (('description_marques', _nb_marques_citees),
                           ('description_refs_liees', int)):
        paires = [(compter(avant[m['reference']][champ]), compter(m[champ]))
                  for m in communes if champ in avant[m['reference']] and champ in m]
        if paires:
            print(f"  {champ} : {sum(a > b for a, b in paires)} en moins, "
                  f"{sum(a < b for a, b in paires)} en plus")
    for m in (autres or descs)[:10]:
        a = avant[m['reference']]
        print(f"\n  {m['reference']}\n    avant {a['description_px']:>3} px : {a['description']}"
              f"\n    après {m['description_px']:>3} px : {m['description']}")


def main() -> None:
    racine = os.path.join(os.path.dirname(__file__), '..')
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument('--base', default=os.path.join(racine, 'data', 'appareils.db'))
    parser.add_argument('--n', type=int, default=600)
    parser.add_argument('--graine', type=int, default=1)
    parser.add_argument('--sortie')
    parser.add_argument('--comparer')
    args = parser.parse_args()

    mesures = _mesurer(os.path.abspath(args.base), args.n, args.graine)
    _rapport(mesures)
    if args.sortie:
        with open(args.sortie, 'w', encoding='utf-8') as f:
            json.dump(mesures, f, ensure_ascii=False, indent=1)
    if args.comparer:
        _comparer(mesures, args.comparer)


if __name__ == '__main__':
    main()
