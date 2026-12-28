"""
Lectures sur les pièces, mixées dans DatabaseManager.

Requêtes autrefois écrites dans les fenêtres (gestionnaire de pièces, sélecteur,
import, SEO) et des services (recherche, rapport de supersession), rassemblées
dans la couche données (audit 2026-11-05). Le SQL est repris tel quel.

Chaque méthode passe par execute_query (erreur avalée → []) ou
execute_custom_query (erreur remontée), comme l'appel d'origine : la
mécanique d'erreur et de verrou est inchangée. Elles ne dépendent que de ces
deux méthodes : une base de test simplifiée peut hériter de ce mixin.
"""

from typing import Iterable, List, Tuple

from ...core.config import Config


# Comptages du gestionnaire de pièces, par identifiant de pièce (stable quand
# la référence est renommée) : (id, nb_appareils, types_appareils). Lue hors du
# fil de l'interface (src/ui/chargement_pieces.py) : 2 à 3 s sur 5 millions
# d'associations.
# Types : NULLIF(TRIM(…), '') — un type VIDE (cellule vidée par Suppr, ligne
# Cmd+N non remplie) n'est pas NULL, donc GROUP_CONCAT l'ajoutait et la
# colonne affichait « Lave-vaisselle, » (virgule finale).
REQUETE_COMPTAGES_PIECES = """
        SELECT
            p.id,
            COUNT(DISTINCT pa.appareil_id) as nb_appareils,
            GROUP_CONCAT(DISTINCT NULLIF(TRIM(a.type), '')) as types_appareils
        FROM pieces p
        LEFT JOIN piece_associations pa ON p.id = pa.piece_id
        LEFT JOIN appareils a ON pa.appareil_id = a.id
        GROUP BY p.id
        """


class DatabasePiecesMixin:
    """Lectures sur la table pieces (et ses associations)."""

    # ── Listes de pièces ─────────────────────────────────────────────────────

    def lister_refs_pieces(self) -> List[Tuple]:
        """Références de pièces (5 000 au plus), pour l'autocomplétion de l'import."""
        return self.execute_query("SELECT ref_piece FROM pieces ORDER BY ref_piece LIMIT 5000")

    def lister_toutes_refs_pieces(self) -> List[str]:
        """Toutes les références de pièces (complétion du gestionnaire de pièces :
        `lister_refs_pieces` s'arrête à 5 000)."""
        return [r[0] for r in self.execute_query(
            "SELECT ref_piece FROM pieces ORDER BY ref_piece") or [] if r[0]]

    def lister_pieces_apercu(self) -> List[Tuple]:
        """Premier affichage rapide du gestionnaire de pièces, sans comptages :
        (ref_piece, description, 0, NULL, is_phantom, id)."""
        return self.execute_query("""
        SELECT p.ref_piece, p.description, 0, NULL, COALESCE(p.is_phantom, 0), p.id
        FROM pieces p
        ORDER BY p.ref_piece ASC
        """)

    def lister_comptages_pieces(self) -> List[Tuple]:
        """Gestionnaire de pièces : (id, nb_appareils, types_appareils) de chaque
        pièce, sur la connexion partagée (repli du calcul en arrière-plan)."""
        return self.execute_query(REQUETE_COMPTAGES_PIECES)

    def lister_pieces_selecteur(self) -> List[Tuple]:
        """Sélecteur de pièce : (ref_piece, description, is_obsolete, is_phantom)."""
        return self.execute_query("""
                SELECT p.ref_piece, p.description,
                       COALESCE(p.is_obsolete, 0), COALESCE(p.is_phantom, 0)
                FROM pieces p
                ORDER BY p.ref_piece ASC
            """)

    # ── Une pièce, ou quelques-unes ──────────────────────────────────────────

    def lire_libelle_piece(self, ref_piece: str) -> List[Tuple]:
        """[(description,)] de la pièce, ou [] si absente."""
        return self.execute_query(
            "SELECT description FROM pieces WHERE ref_piece = ? LIMIT 1", [ref_piece])

    def lire_libelles_pieces(self, refs: Iterable[str]) -> List[Tuple]:
        """[(ref_piece, description)] des pièces demandées (en une requête)."""
        refs = list(refs)
        placeholders = ",".join(["?"] * len(refs))
        return self.execute_query(
            f"SELECT ref_piece, description FROM pieces WHERE ref_piece IN ({placeholders})",
            refs
        )

    def lire_piece_exacte(self, reference: str) -> List[Tuple]:
        """[(ref_piece, description)] — casse exacte (erreur SQL remontée)."""
        return self.execute_custom_query(
            "SELECT ref_piece, description FROM pieces WHERE ref_piece = ? LIMIT 1", [reference])

    def lire_piece_sans_casse(self, reference: str) -> List[Tuple]:
        """[(ref_piece, description)], deux au plus — casse ignorée : deux lignes
        signalent une référence ambiguë (erreur SQL remontée)."""
        return self.execute_custom_query(
            "SELECT ref_piece, description FROM pieces WHERE ref_piece = ? COLLATE NOCASE LIMIT 2",
            [reference])

    # ── Comptages pour le SEO (erreurs SQL remontées) ────────────────────────

    def compter_modeles_par_ref(self, refs: List[str]) -> List[Tuple]:
        """[(ref_piece, nb de modèles compatibles)] des références données."""
        placeholders = ','.join('?' * len(refs))
        query = f"""SELECT p.ref_piece, COUNT(DISTINCT pa.appareil_id)
                        FROM pieces p
                        JOIN piece_associations pa ON pa.piece_id = p.id
                        WHERE p.ref_piece IN ({placeholders})
                        GROUP BY p.ref_piece"""
        return self.execute_custom_query(query, refs)

    def compter_modeles_compatibles(self, refs: List[str]) -> List[Tuple]:
        """[(nb de modèles distincts compatibles avec l'une des références,)]."""
        placeholders = ','.join('?' * len(refs))
        query = f"""SELECT COUNT(DISTINCT pa.appareil_id)
                        FROM piece_associations pa
                        JOIN pieces p ON pa.piece_id = p.id
                        WHERE p.ref_piece IN ({placeholders})"""
        return self.execute_custom_query(query, refs)

    def compter_appareils_par_type_marque(self, refs: List[str]) -> List[Tuple]:
        """[(type, fabricant, nb de modèles)] pour l'ensemble des références."""
        query = Config.get_query('device_counts_for_pieces',
                                 placeholders=','.join('?' * len(refs)))
        return self.execute_custom_query(query, refs)

    # ── Supersessions ────────────────────────────────────────────────────────

    def lister_supersessions(self) -> List[Tuple]:
        """[(ref_old, ref_new)] de toutes les supersessions, par ancienne réf."""
        return self.execute_query(
            "SELECT ref_old, ref_new FROM piece_supersessions ORDER BY ref_old"
        )

    # ── Recherche par référence compacte, libellés ───────────────────────────

    # Référence sans espace, tiret ni point, en majuscules (cf. cle_ref d'Agora)
    _REF_COMPACTE = "UPPER(REPLACE(REPLACE(REPLACE(ref_piece, ' ', ''), '-', ''), '.', ''))"

    def pieces_par_ref_compacte(self, cles: List[str]) -> List[Tuple]:
        """[(ref_piece, nb d'appareils)] des pièces dont la forme compacte est dans `cles`."""
        return self.execute_query(
            f"SELECT p.ref_piece, (SELECT COUNT(*) FROM piece_associations a WHERE a.piece_id = p.id) "
            f"FROM pieces p WHERE {self._REF_COMPACTE} IN ({','.join('?' * len(cles))})", cles)

    def produits_site_par_ref_compacte(self, cles: List[str]) -> List[Tuple]:
        """[(ref_interne, id_product, ref_piece)] des produits du site, même comparaison."""
        return self.execute_query(
            f"SELECT ref_interne, id_product, ref_piece FROM produits_site "
            f"WHERE {self._REF_COMPACTE} IN ({','.join('?' * len(cles))})", cles)

    def libelle_produit_site(self, id_product: int) -> str:
        """Libellé de la pièce vendue par un produit repris du site, '' si inconnu."""
        rows = self.execute_query(
            "SELECT p.description FROM produits_site s JOIN pieces p ON p.ref_piece = s.ref_piece "
            "WHERE s.id_product = ? AND COALESCE(p.description, '') != '' LIMIT 1", [id_product])
        return rows[0][0] if rows else ''

    def libelles_pieces(self, refs: List[str]) -> List[Tuple]:
        """[(ref_piece, description)] des pièces de `refs` qui ont un libellé."""
        return self.execute_query(
            f"SELECT ref_piece, description FROM pieces WHERE ref_piece IN ({','.join('?' * len(refs))}) "
            "AND COALESCE(description, '') != ''", refs)
