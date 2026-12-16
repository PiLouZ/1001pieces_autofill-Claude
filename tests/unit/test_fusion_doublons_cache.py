"""Fusion de doublons : le cache de recherche de load_data est vidé.

Bug du 2026-12-16 : après la fusion (fenêtre de nettoyage des doublons), le
rechargement du tableau resservait la page d'avant depuis le cache ; le
doublon supprimé restait affiché, et lui ajouter une pièce échouait
(« Erreur lors de l'ajout de la pièce », FOREIGN KEY).
"""

from src.core.config import Config


def _appareil(db, modele):
    return db.insert_appareil({'type_appareil': 'Chauffage', 'marque': 'Siemens',
                               'ref_modele': modele, 'nom_commercial': '',
                               'code_usine': '', 'code_fabricant': '',
                               'remarques': ''})


def _ids_affiches(db, terme):
    return {ligne[0] for ligne in db.load_data(terme, {}, 200, 0)}


def test_fusion_vide_le_cache_de_recherche(test_db_manager, monkeypatch):
    db = test_db_manager
    monkeypatch.setattr(Config, 'SMART_CACHE_ENABLED', True)
    if db.search_cache is None:
        import pytest
        pytest.skip("cache de recherche désactivé dans la configuration")

    maitre = _appareil(db, 'ASN107.3.FT.01')
    doublon = _appareil(db, 'ASN107.3.FT.01X')

    # Page mise en cache avec les deux appareils
    assert {maitre, doublon} <= _ids_affiches(db, 'ASN107')
    assert len(db.search_cache.cache) >= 1

    assert db.fusionner_appareils(maitre, [doublon])

    # Le rechargement ne doit plus montrer l'appareil supprimé
    ids = _ids_affiches(db, 'ASN107')
    assert doublon not in ids
    assert maitre in ids


def test_fusion_previent_les_abonnes(test_db_manager):
    """Le préchargement de page du tableau s'abonne aux invalidations."""
    db = test_db_manager
    raisons = []
    db.cache_invalidation.register_invalidation_callback(raisons.append)

    maitre = _appareil(db, 'KFN267.5.FTAJ')
    doublon = _appareil(db, 'KFN267.5.FTAJX')
    raisons.clear()
    assert db.fusionner_appareils(maitre, [doublon])
    assert raisons
