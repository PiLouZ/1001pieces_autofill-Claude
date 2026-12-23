"""
2ᵉ libellé des pièces, mixé dans DatabaseManager.

`pieces.second_libelle` (facultatif) : autre façon de nommer la pièce, pour que
sa fiche ne répète pas partout le même libellé (titre de la description et méta
description, cf. src/utils/noms_pieces.py::avec_second_libelle). Le libellé
principal reste `pieces.description`.
"""

from src.core.logger import app_logger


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

    def second_libelle_connu(self, libelle: str, sauf_ref: str = '') -> str:
        """2ᵉ libellé le plus fréquent des autres pièces qui portent ce libellé ('' sinon)."""
        rows = self.execute_query(
            "SELECT TRIM(second_libelle) AS s, COUNT(*) AS n FROM pieces "
            "WHERE TRIM(description) = ? COLLATE NOCASE AND ref_piece <> ? "
            "AND TRIM(COALESCE(second_libelle, '')) <> '' "
            "GROUP BY s ORDER BY n DESC, s LIMIT 1", [(libelle or '').strip(), sauf_ref or ''])
        return rows[0][0] if rows else ''
