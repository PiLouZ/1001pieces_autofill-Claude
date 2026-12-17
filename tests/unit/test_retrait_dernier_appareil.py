"""
Retrait d'une pièce de son dernier appareil (panneau Pièces de la fenêtre principale).

La pièce reste au catalogue comme une pièce seule : libellé, successions,
équivalences et réf. associée sont conservés. Avant, la ligne `pieces` était
supprimée et les clés étrangères emportaient ses relations en cascade.
"""

import sqlite3

import pytest


def _piece(db, ref):
    db.cursor.execute(
        "SELECT description, is_phantom FROM pieces WHERE ref_piece = ?", (ref,))
    return db.cursor.fetchone()


@pytest.mark.unit
@pytest.mark.database
class TestRetraitDernierAppareil:

    def test_piece_gardee_avec_son_libelle(self, test_db_manager, sample_device_data):
        db = test_db_manager
        appareil = db.insert_appareil(sample_device_data)
        db.add_piece('22006747', appareil, 'Tambour 1000-SK')

        assert db.delete_piece('22006747', appareil)

        assert db.get_pieces_count_for_appareil(appareil) == 0
        assert _piece(db, '22006747') == ('Tambour 1000-SK', 0)

    def test_relations_conservees(self, test_db_manager, sample_device_data):
        db = test_db_manager
        appareil = db.insert_appareil(sample_device_data)
        db.add_piece('NOUVELLE', appareil, 'Panier')
        assert db.add_supersession('ANCIENNE', 'NOUVELLE')[0]
        assert db.add_supersession('NOUVELLE', 'SUIVANTE')[0]
        assert db.add_equivalence('NOUVELLE', 'EQUIV')[0]

        assert db.delete_piece('NOUVELLE', appareil)

        db.cursor.execute(
            "SELECT ref_old, ref_new FROM piece_supersessions ORDER BY ref_old")
        assert db.cursor.fetchall() == [('ANCIENNE', 'NOUVELLE'), ('NOUVELLE', 'SUIVANTE')]
        db.cursor.execute(
            "SELECT COUNT(*) FROM piece_equivalence_groups WHERE ref_piece IN ('NOUVELLE', 'EQUIV')")
        assert db.cursor.fetchone()[0] == 2
        assert _piece(db, 'NOUVELLE') == ('Panier', 0)

    def test_autres_appareils_intacts(self, test_db_manager, sample_device_data):
        db = test_db_manager
        a1 = db.insert_appareil(sample_device_data)
        a2 = db.insert_appareil(dict(sample_device_data, ref_modele='AUTRE'))
        db.add_piece('P1', a1, 'Joint')
        db.add_piece('P1', a2, 'Joint')

        assert db.delete_piece('P1', a1)

        assert db.get_pieces_count_for_appareil(a1) == 0
        assert db.get_pieces_count_for_appareil(a2) == 1

    def test_association_absente(self, test_db_manager, sample_device_data):
        db = test_db_manager
        appareil = db.insert_appareil(sample_device_data)
        assert db.delete_piece('INCONNUE', appareil) is False

    def test_erreur_annule_le_retrait(self, test_db_manager, sample_device_data):
        """Une erreur au commit ne laisse pas le DELETE en attente d'un commit ultérieur."""
        db = test_db_manager
        appareil = db.insert_appareil(sample_device_data)
        db.add_piece('P1', appareil, 'Joint')

        vraie = db.conn

        class ConnexionCommitEnEchec:
            def __getattr__(self, nom):
                return getattr(vraie, nom)

            def commit(self):
                raise sqlite3.OperationalError("commit simulé en échec")

        db.conn = ConnexionCommitEnEchec()
        try:
            assert db.delete_piece('P1', appareil) is False
        finally:
            db.conn = vraie

        assert not vraie.in_transaction
        vraie.commit()
        assert db.get_pieces_count_for_appareil(appareil) == 1
