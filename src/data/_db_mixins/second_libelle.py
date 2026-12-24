"""
2ᵉ libellé des pièces, mixé dans DatabaseManager.

`pieces.second_libelle` (facultatif) : autre façon de nommer la pièce, pour que
sa fiche ne répète pas partout le même libellé (titre de la description et méta
description, cf. src/utils/noms_pieces.py::avec_second_libelle). Le libellé
principal reste `pieces.description`.
"""

from src.core.logger import app_logger
from src.utils.noms_pieces import ajoute_donnee_technique


class DatabaseSecondLibelleMixin:

    def _setup_second_libelle(self):
        """Migration idempotente : ADD COLUMN sans défaut, instantané."""
        self._ajouter_colonne_si_absente('pieces', 'second_libelle', 'TEXT')

    def get_second_libelle(self, ref_piece: str) -> str:
        """2ᵉ libellé de la pièce ('' s'il n'y en a pas)."""
        rows = self.execute_query(
            "SELECT COALESCE(TRIM(second_libelle), '') FROM pieces WHERE ref_piece = ?", [ref_piece])
        return rows[0][0] if rows else ''

    def set_second_libelle(self, refs: list, texte: str) -> bool:
        """Enregistrer le 2ᵉ libellé de ces pièces ('' = l'effacer)."""
        refs = list(refs or [])
        texte = " ".join((texte or '').split()) or None
        try:
            with self._query_lock:
                # Par paquets : SQLite limite le nombre de paramètres d'une requête
                for i in range(0, len(refs), 500):
                    paquet = refs[i:i + 500]
                    self.cursor.execute(
                        f"UPDATE pieces SET second_libelle = ? "
                        f"WHERE ref_piece IN ({','.join('?' * len(paquet))})", [texte, *paquet])
                self.conn.commit()
            return True
        except Exception as e:
            self.conn.rollback()
            app_logger.error(f"2ᵉ libellé de {refs} non enregistré : {e}")
            return False

    def second_libelle_connu(self, libelle: str, type_appareil: str, sauf_ref: str = '') -> str:
        """2ᵉ libellé le plus fréquent des autres pièces qui portent ce libellé et vont
        sur ce type d'appareil ('' sinon). Le type compte : la « manchette » d'un
        lave-vaisselle n'est pas celle d'un lave-linge. Un 2ᵉ libellé qui ajoute une
        donnée technique (code, puissance…) ne vaut que pour sa pièce : passé."""
        libelle, type_appareil = (libelle or '').strip(), (type_appareil or '').strip()
        if not libelle or not type_appareil:
            return ''
        rows = self.execute_query(
            "SELECT TRIM(p.second_libelle) AS s, COUNT(*) AS n FROM pieces p "
            "WHERE TRIM(p.description) = ? COLLATE NOCASE AND p.ref_piece <> ? "
            "AND TRIM(COALESCE(p.second_libelle, '')) <> '' "
            "AND EXISTS (SELECT 1 FROM piece_associations pa JOIN appareils a "
            "ON a.id = pa.appareil_id WHERE pa.piece_id = p.id AND a.type = ? COLLATE NOCASE) "
            "GROUP BY s ORDER BY n DESC, s", [libelle, sauf_ref or '', type_appareil])
        return next((s for s, _ in rows if not ajoute_donnee_technique(libelle, s)), '')
