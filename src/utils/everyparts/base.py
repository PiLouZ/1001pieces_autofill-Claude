"""
Base locale d'EveryParts : `data/everyparts.db` (à côté de `appareils.db`, non suivie par git).

- `ep_modeles` : référentiel des modèles EveryParts (n° de modèle = `ps_id` de l'API =
  `id_ukooparts_engine` de la boutique, constructeur, type, référence, nom, nom commercial),
  lu dans l'API (chargement complet, puis mise à jour des derniers modèles créés : voir
  `referentiel.py`) ou, en secours, chargé depuis un export SQL de PrestaShop ; le
  rapprochement se fait sans appel à l'API ;
- `ep_types`, `ep_constructeurs` : noms des types et des constructeurs par n° ;
- `ep_modeles_charge` : chargement complet par l'API en cours (repris s'il est interrompu) ;
- `ep_file` : file d'attente des compatibilités (n° de produit, n° de modèle), leur origine
  (fiche créée ou mise à jour, ou fiche du site reprise) et leur état ; le libellé de la
  fiche, la ligne d'appareil de l'outil (JSON, pour le CSV d'un modèle refusé), la date
  du CSV de ce refus et celle de la confirmation d'un envoi à la réponse coupée ;
- `ep_appels` : requêtes faites à l'API, pour le quota mensuel ;
- `ep_meta` : date et taille de l'export chargé.

Une connexion par opération : la base est lue depuis le thread principal et depuis
les threads d'envoi.
"""

import csv
import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

ATTENTE, ENVOYEE, MODELE_INCONNU, ERREUR = 'attente', 'envoyee', 'modele_inconnu', 'erreur'
# Origine d'une compatibilité en file : fiche créée ou mise à jour (prioritaire), ou fiche
# du site reprise (rattrapage, envoyé avec le quota qui reste)
FICHE, REPRISE = 'fiche', 'reprise'
# Début du message d'un envoi dont la réponse a été coupée (524) : à confirmer dans le panel
PREFIXE_COUPEE = 'réponse coupée'
MESSAGE_ABSENTE = "absente chez EveryParts à la vérification d'un envoi coupé : renvoyée"
REFUSEES = (MODELE_INCONNU, ERREUR)
# Colonnes ajoutées à ep_file après sa création (bases existantes migrées à l'ouverture)
_COLONNES_FILE = (('origine', "TEXT NOT NULL DEFAULT 'fiche'"), ('libelle', 'TEXT'), ('ligne', 'TEXT'),
                  ('csv_le', 'TEXT'), ('confirme_le', 'TEXT'))
_NON_ALNUM = re.compile(r'[^A-Z0-9]')


def cle_texte(texte: Optional[str]) -> str:
    """Clé de rapprochement : sans accents, majuscules, sans ponctuation ni espace."""
    sans_accents = ''.join(c for c in unicodedata.normalize('NFD', texte or '')
                           if not unicodedata.combining(c))
    return _NON_ALNUM.sub('', sans_accents.upper())


def cle_modele(constructeur: str, type_: str, reference: str) -> str:
    return f"{cle_texte(constructeur)}|{cle_texte(type_)}|{cle_texte(reference)}"


def maintenant_texte(maintenant: Optional[datetime] = None) -> str:
    return (maintenant or datetime.now()).strftime('%Y-%m-%d %H:%M:%S')


def chemin_par_defaut() -> str:
    from src.core.config import Config
    return os.path.join(os.path.dirname(os.path.abspath(Config.DB_FILE)), 'everyparts.db')


_SCHEMA = """
CREATE TABLE IF NOT EXISTS ep_modeles (
    id INTEGER PRIMARY KEY, id_type INTEGER, type TEXT, id_constructeur INTEGER,
    constructeur TEXT, reference TEXT, nom TEXT, actif INTEGER NOT NULL DEFAULT 1,
    cle TEXT NOT NULL, commercial TEXT);
CREATE INDEX IF NOT EXISTS ep_modeles_cle ON ep_modeles (cle);
CREATE TABLE IF NOT EXISTS ep_modeles_charge (
    id INTEGER PRIMARY KEY, id_type INTEGER, type TEXT, id_constructeur INTEGER,
    constructeur TEXT, reference TEXT, nom TEXT, actif INTEGER NOT NULL DEFAULT 1,
    cle TEXT NOT NULL, commercial TEXT);
CREATE TABLE IF NOT EXISTS ep_types (id INTEGER PRIMARY KEY, nom TEXT);
CREATE TABLE IF NOT EXISTS ep_constructeurs (id INTEGER PRIMARY KEY, nom TEXT);
CREATE TABLE IF NOT EXISTS ep_meta (cle TEXT PRIMARY KEY, valeur TEXT);
CREATE TABLE IF NOT EXISTS ep_file (
    id_product INTEGER NOT NULL, id_modele INTEGER NOT NULL, code TEXT,
    ajoute_le TEXT NOT NULL, statut TEXT NOT NULL DEFAULT 'attente',
    traite_le TEXT, message TEXT, PRIMARY KEY (id_product, id_modele));
CREATE INDEX IF NOT EXISTS ep_file_statut ON ep_file (statut, id_product);
CREATE TABLE IF NOT EXISTS ep_appels (le TEXT NOT NULL, mois TEXT NOT NULL,
    methode TEXT, chemin TEXT);
CREATE INDEX IF NOT EXISTS ep_appels_mois ON ep_appels (mois);
"""

# Colonnes de l'export des modèles (sql/export_modeles_everyparts.sql) et leurs synonymes
COLONNES_EXPORT = {
    'id': ('id_modele', 'id_ukooparts_engine', 'id_appareil', 'id'),
    'id_type': ('id_type', 'id_ukooparts_engine_type'),
    'type': ('type', 'type_appareil'),
    'id_constructeur': ('id_constructeur', 'id_ukooparts_manufacturer'),
    'constructeur': ('constructeur', 'manufacturer', 'marque', 'marque_appareil'),
    'reference': ('reference', 'reference_appareil'),
    'nom': ('nom', 'model', 'modele', 'modele_appareil'),
    'actif': ('actif', 'active', 'appareil_actif'),
}
OBLIGATOIRES = ('id', 'type', 'constructeur', 'reference', 'nom')

REQUETE_EXPORT = """SELECT
    e.id_ukooparts_engine        AS id_modele,
    e.id_ukooparts_engine_type   AS id_type,
    etl.name                     AS type,
    e.id_ukooparts_manufacturer  AS id_constructeur,
    m.name                       AS constructeur,
    e.reference                  AS reference,
    e.model                      AS nom,
    e.active                     AS actif
FROM emg_ukooparts_engine e
JOIN emg_ukooparts_manufacturer m
  ON m.id_ukooparts_manufacturer = e.id_ukooparts_manufacturer
LEFT JOIN emg_ukooparts_engine_type_lang etl
  ON etl.id_ukooparts_engine_type = e.id_ukooparts_engine_type
 AND etl.id_lang = 1
ORDER BY e.id_ukooparts_engine;"""


class ErreurExport(Exception):
    """Fichier d'export des modèles illisible ou incomplet."""


def _lire_texte(chemin: str) -> str:
    brut = open(chemin, 'rb').read()
    for encodage in ('utf-8-sig', 'cp1252'):
        try:
            return brut.decode(encodage)
        except UnicodeDecodeError:
            continue
    return brut.decode('latin-1')


class BaseEveryParts:
    """Accès à `everyparts.db`."""

    def __init__(self, chemin: Optional[str] = None):
        self.chemin = chemin or chemin_par_defaut()
        with self.connexion() as c:
            c.executescript(_SCHEMA)
            colonnes = {r[1] for r in c.execute("PRAGMA table_info(ep_modeles)")}
            if 'commercial' not in colonnes:            # base d'avant la lecture par l'API
                c.execute("ALTER TABLE ep_modeles ADD COLUMN commercial TEXT")
            colonnes = {r[1] for r in c.execute("PRAGMA table_info(ep_file)")}
            for nom, definition in _COLONNES_FILE:
                if nom not in colonnes:
                    c.execute(f"ALTER TABLE ep_file ADD COLUMN {nom} {definition}")

    @contextmanager
    def connexion(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.chemin, timeout=30)
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # --- Métadonnées -------------------------------------------------------------------
    def meta(self, cle: str) -> Optional[str]:
        with self.connexion() as c:
            row = c.execute("SELECT valeur FROM ep_meta WHERE cle = ?", (cle,)).fetchone()
        return row[0] if row else None

    def ecrire_meta(self, cle: str, valeur: str) -> None:
        with self.connexion() as c:
            c.execute("INSERT OR REPLACE INTO ep_meta VALUES (?, ?)", (cle, valeur))

    # --- Référentiel des modèles ----------------------------------------------------------
    def nb_modeles(self) -> int:
        with self.connexion() as c:
            return c.execute("SELECT COUNT(*) FROM ep_modeles").fetchone()[0]

    def charger_export(self, chemin: str,
                       progression: Optional[Callable[[int], None]] = None) -> int:
        """Remplace le référentiel par l'export CSV des modèles (séparateur détecté,
        en-têtes en première ligne). Renvoie le nombre de modèles chargés."""
        texte = _lire_texte(chemin)
        premiere = texte.split('\n', 1)[0]
        separateur = max((';', ',', '\t'), key=premiere.count)
        lecteur = csv.reader(texte.splitlines(), delimiter=separateur)
        try:
            entetes = [h.strip().strip('`').lower() for h in next(lecteur)]
        except StopIteration:
            raise ErreurExport("fichier vide")
        index = {}
        for champ, noms in COLONNES_EXPORT.items():
            index[champ] = next((entetes.index(n) for n in noms if n in entetes), -1)
        manquants = [c for c in OBLIGATOIRES if index[c] < 0]
        if manquants:
            raise ErreurExport("colonnes absentes : " + ', '.join(manquants)
                               + " (requête : Données → EveryParts, « Copier la requête SQL »)")

        def valeur(ligne, champ):
            i = index[champ]
            return ligne[i].strip() if 0 <= i < len(ligne) else ''

        lignes, total, types, constructeurs = [], 0, {}, {}
        with self.connexion() as c:
            c.execute("DELETE FROM ep_modeles")
            for ligne in lecteur:
                ident = valeur(ligne, 'id')
                if not ident.isdigit():
                    continue
                actif = valeur(ligne, 'actif')
                constructeur, type_, reference = (valeur(ligne, 'constructeur'), valeur(ligne, 'type'),
                                                  valeur(ligne, 'reference'))
                id_type = int(valeur(ligne, 'id_type') or 0) or None
                id_constructeur = int(valeur(ligne, 'id_constructeur') or 0) or None
                if id_type and type_:
                    types[id_type] = type_
                if id_constructeur and constructeur:
                    constructeurs[id_constructeur] = constructeur
                lignes.append((int(ident), id_type, type_, id_constructeur, constructeur,
                               reference, valeur(ligne, 'nom'), 0 if actif == '0' else 1,
                               cle_modele(constructeur, type_, reference), None))
                if len(lignes) >= 20000:
                    c.executemany("INSERT OR REPLACE INTO ep_modeles VALUES (?,?,?,?,?,?,?,?,?,?)", lignes)
                    total += len(lignes)
                    lignes = []
                    if progression is not None:
                        progression(total)
            if lignes:
                c.executemany("INSERT OR REPLACE INTO ep_modeles VALUES (?,?,?,?,?,?,?,?,?,?)", lignes)
                total += len(lignes)
            c.executemany("INSERT OR REPLACE INTO ep_types VALUES (?, ?)", types.items())
            c.executemany("INSERT OR REPLACE INTO ep_constructeurs VALUES (?, ?)", constructeurs.items())
            for cle, valeur_meta in (('export_le', maintenant_texte()), ('export_fichier', os.path.basename(chemin)),
                                     ('source', 'SQL'), ('charge_le', maintenant_texte())):
                c.execute("INSERT OR REPLACE INTO ep_meta VALUES (?, ?)", (cle, valeur_meta))
            # Position dans la liste de l'API inconnue : la mise à jour repartira du nombre
            # de modèles chargés (avec sa marge), ce qui reste prudent
            c.execute("DELETE FROM ep_meta WHERE cle = 'api_position'")
        if total == 0:
            raise ErreurExport("aucun modèle dans le fichier")
        return total

    def modeles_par_cle(self, cle: str) -> List[Dict]:
        with self.connexion() as c:
            rows = c.execute("SELECT id, constructeur, type, reference, nom, actif, commercial "
                             "FROM ep_modeles WHERE cle = ? ORDER BY actif DESC, id", (cle,)).fetchall()
        return [dict(id=r[0], constructeur=r[1], type=r[2], reference=r[3], nom=r[4], actif=r[5],
                     commercial=r[6]) for r in rows]

    # --- Référentiel lu dans l'API -------------------------------------------------------------
    def noms(self, table: str) -> Dict[int, str]:
        assert table in ('ep_types', 'ep_constructeurs')
        with self.connexion() as c:
            return {r[0]: r[1] for r in c.execute(f"SELECT id, nom FROM {table}")}

    def ecrire_noms(self, table: str, noms: Dict[int, str]) -> None:
        assert table in ('ep_types', 'ep_constructeurs')
        with self.connexion() as c:
            c.executemany(f"INSERT OR REPLACE INTO {table} VALUES (?, ?)", noms.items())

    def ecrire_modeles(self, lignes: List[Tuple], en_chargement: bool = False) -> None:
        """Lignes (n°, n° type, type, n° constructeur, constructeur, référence, nom, actif,
        nom commercial) écrites dans le référentiel, ou dans le chargement en cours."""
        table = 'ep_modeles_charge' if en_chargement else 'ep_modeles'
        with self.connexion() as c:
            c.executemany(f"INSERT OR REPLACE INTO {table} VALUES (?,?,?,?,?,?,?,?,?,?)",
                          [l[:8] + (cle_modele(l[4], l[2], l[5]), l[8]) for l in lignes])

    def commencer_chargement(self) -> None:
        with self.connexion() as c:
            c.execute("DELETE FROM ep_modeles_charge")
            c.execute("INSERT OR REPLACE INTO ep_meta VALUES ('charge_position', '0')")
            c.execute("INSERT OR REPLACE INTO ep_meta VALUES ('charge_debut', ?)", (maintenant_texte(),))

    def terminer_chargement(self, position: int) -> int:
        """Le chargement complet remplace le référentiel. Renvoie le nombre de modèles."""
        with self.connexion() as c:
            c.execute("DELETE FROM ep_modeles")
            c.execute("INSERT INTO ep_modeles SELECT * FROM ep_modeles_charge")
            c.execute("DELETE FROM ep_modeles_charge")
            c.execute("DELETE FROM ep_meta WHERE cle IN ('charge_position', 'charge_debut', "
                      "'export_fichier', 'export_le')")
            for cle, valeur in (('source', 'API'), ('charge_le', maintenant_texte()),
                                ('api_position', str(position)), ('maj_le', maintenant_texte())):
                c.execute("INSERT OR REPLACE INTO ep_meta VALUES (?, ?)", (cle, valeur))
            return c.execute("SELECT COUNT(*) FROM ep_modeles").fetchone()[0]

    def oublier_modele(self, id_modele: int) -> None:
        """Modèle refusé par EveryParts (supprimé depuis l'export) : retiré du référentiel."""
        with self.connexion() as c:
            c.execute("DELETE FROM ep_modeles WHERE id = ?", (int(id_modele),))

    # --- File d'attente ----------------------------------------------------------------
    def ajouter(self, id_product: int, code: str, ids_modeles: Iterable[int],
                maintenant: Optional[datetime] = None, origine: str = FICHE, libelle: str = '',
                lignes: Optional[Dict[int, Sequence]] = None) -> int:
        """Met en file les compatibilités d'un produit ; une déjà en file ou envoyée
        n'est pas dupliquée. `lignes` : ligne d'appareil de l'outil par n° de modèle, gardée
        pour le CSV si EveryParts refuse le modèle. Renvoie le nombre de compatibilités ajoutées."""
        le = maintenant_texte(maintenant)
        lignes = lignes or {}
        with self.connexion() as c:
            avant = c.total_changes
            c.executemany(
                "INSERT OR IGNORE INTO ep_file (id_product, id_modele, code, ajoute_le, origine, libelle, ligne) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(int(id_product), int(m), code, le, origine, libelle or None,
                  json.dumps(list(lignes[m]), ensure_ascii=False) if m in lignes else None)
                 for m in dict.fromkeys(ids_modeles)])
            ajoutees = c.total_changes - avant
            if libelle:                           # une fiche mise à jour garde son dernier libellé
                c.execute("UPDATE ep_file SET libelle = ? WHERE id_product = ?", (libelle, int(id_product)))
            return ajoutees

    def produits_en_file(self) -> List[Dict]:
        """Un résumé par produit : compatibilités en attente, envoyées (dont « à confirmer » :
        réponse coupée, pas encore confirmée), refusées (dont celles sans CSV)."""
        with self.connexion() as c:
            rows = c.execute(
                "SELECT id_product, MAX(code), "
                "SUM(statut = 'attente'), SUM(statut = 'envoyee'), "
                "SUM(statut IN ('modele_inconnu', 'erreur')), "
                "MIN(CASE WHEN statut = 'attente' THEN ajoute_le END), MAX(traite_le), "
                "MAX(CASE WHEN statut = 'erreur' THEN message END), MIN(origine), MAX(libelle), "
                "SUM(statut = 'envoyee' AND confirme_le IS NULL AND message LIKE ? || '%'), "
                "MAX(CASE WHEN statut = 'envoyee' THEN traite_le END), "
                "SUM(statut = 'modele_inconnu'), SUM(statut = 'erreur'), "
                "SUM(statut = 'modele_inconnu' AND csv_le IS NULL AND ligne IS NOT NULL), "
                "SUM(statut = 'modele_inconnu' AND ligne IS NULL), "
                "MAX(CASE WHEN statut IN ('modele_inconnu', 'erreur') THEN traite_le END), "
                "MAX(csv_le), MIN(ajoute_le) "
                "FROM ep_file GROUP BY id_product ORDER BY MIN(ajoute_le) DESC",
                (PREFIXE_COUPEE,)).fetchall()
        return [dict(id_product=r[0], code=r[1] or '', attente=r[2] or 0, envoyees=r[3] or 0,
                     refusees=r[4] or 0, ajoute_le=r[5] or r[18] or '', traite_le=r[6] or '',
                     erreur=r[7] or '', origine=r[8] or FICHE, libelle=r[9] or '', a_confirmer=r[10] or 0,
                     envoye_le=r[11] or '', inconnus=r[12] or 0, en_erreur=r[13] or 0,
                     sans_csv=r[14] or 0, sans_ligne=r[15] or 0, refuse_le=r[16] or '', csv_le=r[17] or '')
                for r in rows]

    def definir_libelle(self, id_product: int, libelle: str) -> None:
        with self.connexion() as c:
            c.execute("UPDATE ep_file SET libelle = ? WHERE id_product = ?", (libelle, int(id_product)))

    def repartition(self, id_product: int, statuts: Sequence[str]) -> List[Tuple[str, int]]:
        """(marque, compatibilités) d'un produit pour ces statuts, la plus fournie d'abord.
        Un modèle refusé n'est plus au référentiel : sa marque vient de la ligne gardée."""
        q = ','.join('?' * len(statuts))
        with self.connexion() as c:
            rows = c.execute(
                "SELECT COALESCE(m.constructeur, json_extract(f.ligne, '$[1]'), '(modèle inconnu)') AS marque, "
                f"COUNT(*) FROM ep_file f LEFT JOIN ep_modeles m ON m.id = f.id_modele "
                f"WHERE f.id_product = ? AND f.statut IN ({q}) GROUP BY marque ORDER BY 2 DESC, marque",
                (int(id_product), *statuts)).fetchall()
        return [(r[0], r[1]) for r in rows]

    def modeles_du_produit(self, id_product: int) -> List[Dict]:
        """Compatibilités d'un produit, modèle par modèle (liste complète de la fenêtre)."""
        with self.connexion() as c:
            rows = c.execute(
                "SELECT f.id_modele, f.statut, f.traite_le, f.message, f.confirme_le, f.ligne, "
                "m.constructeur, m.type, m.reference, m.nom, m.commercial "
                "FROM ep_file f LEFT JOIN ep_modeles m ON m.id = f.id_modele "
                "WHERE f.id_product = ? ORDER BY m.constructeur, m.reference, f.id_modele",
                (int(id_product),)).fetchall()
        resultat = []
        for ident, statut, traite, message, confirme, ligne, marque, type_, ref, nom, commercial in rows:
            outil = json.loads(ligne) if ligne else []
            if marque is None and outil:                   # modèle refusé : la ligne de l'outil
                type_, marque, ref, commercial = (outil + [''] * 4)[:4]
            resultat.append(dict(id_modele=ident, statut=statut, traite_le=traite or '', message=message or '',
                                 confirme_le=confirme or '', constructeur=marque or '', type=type_ or '',
                                 reference=ref or '', commercial=commercial or nom or ''))
        return resultat

    def lignes_refusees(self, id_product: int) -> List[List[str]]:
        """Lignes d'appareil de l'outil des modèles refusés pas encore mis dans un CSV."""
        with self.connexion() as c:
            rows = c.execute("SELECT ligne FROM ep_file WHERE id_product = ? AND statut = 'modele_inconnu' "
                             "AND csv_le IS NULL AND ligne IS NOT NULL ORDER BY id_modele",
                             (int(id_product),)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def marquer_csv(self, id_product: int, maintenant: Optional[datetime] = None) -> int:
        """Modèles refusés du produit mis dans un CSV. Renvoie leur nombre."""
        with self.connexion() as c:
            avant = c.total_changes
            c.execute("UPDATE ep_file SET csv_le = ? WHERE id_product = ? AND statut = 'modele_inconnu' "
                      "AND csv_le IS NULL AND ligne IS NOT NULL", (maintenant_texte(maintenant), int(id_product)))
            return c.total_changes - avant

    def confirmer(self, id_product: int, maintenant: Optional[datetime] = None) -> int:
        """Envois à la réponse coupée du produit vérifiés dans le panel. Renvoie leur nombre."""
        with self.connexion() as c:
            avant = c.total_changes
            c.execute("UPDATE ep_file SET confirme_le = ? WHERE id_product = ? AND statut = 'envoyee' "
                      "AND confirme_le IS NULL AND message LIKE ? || '%'",
                      (maintenant_texte(maintenant), int(id_product), PREFIXE_COUPEE))
            return c.total_changes - avant

    def a_verifier(self, avant: Optional[str] = None) -> List[int]:
        """Produits aux compatibilités « à confirmer » (réponse coupée), envoyées au plus tard
        `avant` (texte de date : laisser à EveryParts le temps de finir le lot)."""
        with self.connexion() as c:
            rows = c.execute(
                "SELECT id_product FROM ep_file WHERE statut = 'envoyee' AND confirme_le IS NULL "
                "AND message LIKE ? || '%' GROUP BY id_product "
                "HAVING ? IS NULL OR MAX(traite_le) <= ? ORDER BY MIN(traite_le)",
                (PREFIXE_COUPEE, avant, avant)).fetchall()
        return [r[0] for r in rows]

    def verifier(self, id_product: int, presents: Iterable[int],
                 maintenant: Optional[datetime] = None) -> Tuple[int, int]:
        """Compatibilités « à confirmer » du produit comparées à ce qu'EveryParts a
        (`presents` : n° de modèles) : présentes confirmées, absentes remises en file.
        (confirmées, remises en file)."""
        presents = {int(m) for m in presents}
        le = maintenant_texte(maintenant)
        with self.connexion() as c:
            ids = [r[0] for r in c.execute(
                "SELECT id_modele FROM ep_file WHERE id_product = ? AND statut = 'envoyee' "
                "AND confirme_le IS NULL AND message LIKE ? || '%'", (int(id_product), PREFIXE_COUPEE))]
            confirmes = [m for m in ids if m in presents]
            absents = [m for m in ids if m not in presents]
            c.executemany("UPDATE ep_file SET confirme_le = ? WHERE id_product = ? AND id_modele = ?",
                          [(le, int(id_product), m) for m in confirmes])
            c.executemany("UPDATE ep_file SET statut = 'attente', traite_le = ?, message = ? "
                          "WHERE id_product = ? AND id_modele = ?",
                          [(le, MESSAGE_ABSENTE, int(id_product), m) for m in absents])
        return len(confirmes), len(absents)

    def en_attente(self, ids_produits: Iterable[int], avec_origine: bool = False) -> List[Tuple]:
        """(n° de produit, n° de modèle[, origine]) en attente : fiches d'abord, rattrapage ensuite."""
        ids = [int(i) for i in ids_produits]
        if not ids:
            return []
        lignes = []
        with self.connexion() as c:
            for debut in range(0, len(ids), 900):             # limite des paramètres SQLite
                morceau = ids[debut:debut + 900]
                q = ','.join('?' * len(morceau))
                lignes += [tuple(r) for r in c.execute(
                    f"SELECT id_product, id_modele, origine FROM ep_file WHERE statut = 'attente' "
                    f"AND id_product IN ({q})", morceau)]
        lignes.sort(key=lambda r: (r[2] != FICHE, r[0], r[1]))
        return lignes if avec_origine else [(p, m) for p, m, _ in lignes]

    def marquer(self, paires: Iterable[Tuple[int, int]], statut: str, message: str = '',
                maintenant: Optional[datetime] = None) -> None:
        le = maintenant_texte(maintenant)
        with self.connexion() as c:
            c.executemany("UPDATE ep_file SET statut = ?, traite_le = ?, message = ? "
                          "WHERE id_product = ? AND id_modele = ?",
                          [(statut, le, message or None, int(p), int(m)) for p, m in paires])

    def remettre_en_file(self, id_product: int) -> int:
        """Compatibilités en erreur d'un produit repassées en attente."""
        with self.connexion() as c:
            avant = c.total_changes
            c.execute("UPDATE ep_file SET statut = 'attente', message = NULL "
                      "WHERE id_product = ? AND statut = 'erreur'", (int(id_product),))
            return c.total_changes - avant

    def retirer(self, id_product: int) -> int:
        """Retire de la file ce qui n'est pas encore envoyé pour ce produit."""
        with self.connexion() as c:
            avant = c.total_changes
            c.execute("DELETE FROM ep_file WHERE id_product = ? AND statut != 'envoyee'",
                      (int(id_product),))
            return c.total_changes - avant

    # --- Appels et quota mensuel -------------------------------------------------------------
    def noter_appel(self, methode: str, chemin: str, maintenant: Optional[datetime] = None) -> None:
        quand = maintenant or datetime.now()
        with self.connexion() as c:
            c.execute("INSERT INTO ep_appels VALUES (?, ?, ?, ?)",
                      (maintenant_texte(quand), quand.strftime('%Y-%m'), methode, chemin))

    def appels_du_mois(self, maintenant: Optional[datetime] = None) -> int:
        mois = (maintenant or datetime.now()).strftime('%Y-%m')
        with self.connexion() as c:
            return c.execute("SELECT COUNT(*) FROM ep_appels WHERE mois = ?", (mois,)).fetchone()[0]
