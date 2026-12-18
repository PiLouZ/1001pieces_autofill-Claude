"""
Tests — Preuve « Référentiel MySpace » des suggestions Type/Marque (lot 2 MySpace)

Le référentiel produits d'Agora donne la marque et la désignation d'un appareil
par sa référence ; les correspondances apprises sur la base les traduisent en Type
et Marque de l'outil. Champs vides seulement. Mesure du 2026-12-18 (appris avant
le 2026-07-01, 76 548 appareils créés depuis) : pré-cochées ≈ 17 300 → 30 700,
justes 97,8 %.

Sûre (pré-cochée) : une seule marque MySpace pour la référence, champs proposés
par vote net, aucun candidat contraire.
"""

import types

import pytest

from src.core.config import Config
from src.core.import_manager import (
    ImportConfiguration, ImportFile, ImportManager, ImportType, FileType,
)
from src.services.reference_similarity_service import (
    LIBELLE_PREUVE, ORDRE_PREUVE, TIER_MYSPACE, candidat_autre_ref, candidat_myspace,
    candidat_type_piece, cle_paire, decrire_candidat, est_myspace, fusionner_myspace,
    infobulle_candidat, provenance_candidat, retirer_candidats_refuses, risques_suggestion,
    texte_preuve,
)
from src.ui.main_refactored import MainWindow
from src.ui.suggestion_validation_dialog import is_safe_default, tier_label
from src.utils.agora import suggestions as module_suggestions
from src.utils.agora.apprentissage import apprendre
from src.utils.agora.myspace import charger_fichiers
from src.utils.agora.stockage import BaseAgora
from src.utils.agora.suggestions import (
    ajouter_suggestions_myspace, base_si_presente, lignes_produits, propositions,
)


def _sure(**k):
    base = dict(ref='WTX87', designation='Lave-linge séchant', marque_myspace='Whirlpool',
                nb_marques=1, type_='Lavante-séchante', origine_type='vote', part_type=0.98,
                marque='Whirlpool', origine_marque='vote', part_marque=0.995)
    base.update(k)
    return candidat_myspace(**base)


# ── Candidat ──────────────────────────────────────────────────────────────────

class TestCandidat:

    def test_sur_score_part_la_plus_faible(self):
        c = _sure()
        assert est_myspace(c) and c['sure'] and c['score'] == 0.98
        assert c['type'] == 'Lavante-séchante' and c['manufacturer'] == 'Whirlpool'
        assert is_safe_default({'candidates': [c]})

    def test_rien_a_proposer(self):
        assert _sure(type_='', marque='') is None

    def test_type_seul_sur(self):
        c = _sure(marque='')
        assert c['manufacturer'] == '' and c['origine_marque'] == '' and c['sure']
        assert c['score'] == 0.98

    def test_type_par_regle_jamais_precoche(self):
        c = _sure(type_='Plaque', origine_type='règle', part_type=0.0)
        assert not c['sure'] and c['score'] < 0.90
        assert not is_safe_default({'candidates': [c]})
        assert texte_preuve(c) == "MySpace règle"

    def test_regle_de_designation_pas_sure(self):
        c = _sure(origine_marque='règle', part_marque=0.0)
        assert not c['sure'] and not is_safe_default({'candidates': [c]})
        assert "marque déduite d'une règle, pas des appareils de la base" in risques_suggestion([c])

    def test_plusieurs_marques_pour_la_reference(self):
        c = _sure(nb_marques=2)
        assert not c['sure'] and c['score'] == 0.85
        assert texte_preuve(c) == "MySpace 2 marques"
        assert "référence rangée sous 2 marques dans MySpace" in risques_suggestion([c])

    def test_collision_bsh_marque_de_l_appareil_contredite(self):
        """Réf. « 3CB… » rangée Balay, appareil saisi De Dietrich : le type reste
        proposé, mais jamais pré-coché."""
        c = _sure(marque='', marque_myspace='Balay', marque_contredite=True)
        assert c['type'] and not c['sure'] and not is_safe_default({'candidates': [c]})
        assert any("Balay" in r for r in risques_suggestion([c]))


class TestLibelles:

    def test_libelles(self):
        c = _sure()
        assert LIBELLE_PREUVE[TIER_MYSPACE] == "Référentiel MySpace"
        assert ORDRE_PREUVE[TIER_MYSPACE] == 2
        assert tier_label(TIER_MYSPACE) == "Référentiel MySpace"
        assert texte_preuve(c) == "MySpace 98 %"
        assert decrire_candidat(c) == ("Lavante-séchante / Whirlpool  (référentiel MySpace "
                                       "« Lave-linge séchant » (Whirlpool, réf. WTX87))")
        assert provenance_candidat(c) == ("référentiel MySpace « Lave-linge séchant » "
                                          "(Whirlpool, réf. WTX87, 98\u00a0%)")
        assert provenance_candidat(_sure(nb_marques=2)).endswith("réf. WTX87, 2 marques)")
        assert "clic pour voir les candidats" in infobulle_candidat(c)
        assert risques_suggestion([c]) == []

    def test_refus_memorise(self):
        c = _sure()
        refus = {(5, 'paire', cle_paire(c))}
        assert retirer_candidats_refuses({5: [c]}, refus) == {}


# ── Fusion ────────────────────────────────────────────────────────────────────

SIM = {'ref': 'WTX870', 'type': 'Lavante-séchante', 'manufacturer': 'Whirlpool',
       'score': 0.86, 'confidence_tier': 'B_fuzzy_alpha', 'source': 'ref_modele', 'db_id': 3}


class TestFusion:

    def test_seule(self):
        (c,) = fusionner_myspace([], _sure())
        assert est_myspace(c) and 'appuis' not in c

    def test_aucun_candidat(self):
        assert fusionner_myspace([SIM], None) is None

    def test_sure_et_d_accord_remplace(self):
        """Deux preuves concordantes : une seule ligne, pré-cochée."""
        piece = candidat_type_piece('Lavante-séchante', ['P1'], 1.0, 6)
        res = fusionner_myspace([SIM, piece], _sure())
        assert len(res) == 1 and est_myspace(res[0])
        assert res[0]['appuis'] == ["réf. 86 %", "pièce 6/6"]
        assert is_safe_default({'candidates': res})

    def test_contraire_en_concurrent(self):
        autre = dict(SIM, manufacturer='Ikea')
        res = fusionner_myspace([autre], _sure())
        assert res == [autre, _sure()]
        assert not is_safe_default({'candidates': res})
        assert risques_suggestion(res)[0].startswith("2 candidats concurrents (marques")

    def test_type_contraire_d_un_palier_type_seul(self):
        autre = candidat_autre_ref('Lave-linge', 'Lave-linge séchant', 1.0, 9)
        assert len(fusionner_myspace([autre], _sure())) == 2

    def test_pas_sure_deja_proposee(self):
        assert fusionner_myspace([SIM], _sure(nb_marques=2)) is None

    def test_pas_sure_ajoutee_sans_precocher(self):
        piece = candidat_type_piece('Lavante-séchante', ['P1'], 1.0, 6)
        res = fusionner_myspace([piece], _sure(nb_marques=2))
        assert len(res) == 2 and not is_safe_default({'candidates': res})

    def test_entree_non_modifiee(self):
        existants = [dict(SIM)]
        fusionner_myspace(existants, _sure())
        assert existants == [SIM]


# ── Lecture du référentiel ────────────────────────────────────────────────────

def _produit(tech, com, marque, designation):
    return f"{tech:<18}{com:<18}{'5':<4}{marque:<48}FR{designation:<40}"


PRODUITS = [
    *[_produit(f'LS{i}', '', 'for Ikea from Whirlpool', 'Lave-linge séchant') for i in range(5)],
    *[_produit(f'CE{i}', '', 'HOTPOINT', 'Cuisinière électrique encastrable') for i in range(5)],
    *[_produit(f'BA{i}', '', 'Balay', 'Lave-vaisselle') for i in range(3)],
    _produit('NEWLS', 'NEWLS-COM', 'for Ikea from Whirlpool', 'Lave-linge séchant'),
    _produit('', 'SEULE-COM', 'for Ikea from Whirlpool', 'Lave-linge séchant'),
    _produit('NEWCE', '', 'HOTPOINT', 'Cuisinière électrique encastrable'),
    _produit('3CB999', '', 'Balay', 'Lave-vaisselle'),
    _produit('MULTI', '', 'Balay', 'Lave-vaisselle'),
    _produit('MULTI', '', 'Neff', 'Lave-vaisselle'),
    _produit('INDUC', '', 'Marque inconnue', 'Plaque de cuisson induction'),
]

APPAREILS = [
    *[('Lavante-séchante', 'Ikea', f'LS{i}', '') for i in range(5)],
    *[('Four', 'Hotpoint-Ariston', f'CE{i}', '') for i in range(5)],
    *[('Lave-vaisselle', 'Balay', f'BA{i}', '') for i in range(3)],
]


@pytest.fixture
def agora(tmp_path):
    b = BaseAgora(str(tmp_path / 'agora.db'))
    chemin = tmp_path / 'Products_2.txt'
    chemin.write_bytes('\r\n'.join(PRODUITS).encode('latin-1'))
    charger_fichiers(b, [('Products', 2, str(chemin))])
    apprendre(b, APPAREILS)
    return b


def _props(agora, appareils):
    return propositions(appareils, agora, lambda: {})


class TestPropositions:

    def test_lignes_par_ref_technique_puis_commerciale(self, agora):
        lues = lignes_produits(agora, [(1, 'newls', 'X'), (2, 'INCONNUE', 'seule-com'),
                                       (3, 'MULTI', ''), (4, 'ABSENTE', '')])
        assert lues[1] == ('newls', [('for Ikea from Whirlpool', 'Lave-linge séchant')])
        assert lues[2][0] == 'seule-com'
        assert sorted(m for m, _ in lues[3][1]) == ['Balay', 'Neff']
        assert 4 not in lues

    def test_appareil_vide_type_et_marque_surs(self, agora):
        (c,) = _props(agora, [(1, 'NEWLS', '', '', '')]).values()
        assert (c['type'], c['manufacturer'], c['sure'], c['score']) == \
            ('Lavante-séchante', 'Ikea', True, 1.0)
        assert c['ref'] == 'NEWLS' and c['designation'] == 'Lave-linge séchant'

    def test_champs_vides_seulement(self, agora):
        props = _props(agora, [(1, 'NEWLS', '', 'Lave-linge', ''),
                               (2, 'NEWLS', '', '', 'Ikea'),
                               (3, 'NEWLS', '', 'Four', 'Ikea')])
        assert (props[1]['type'], props[1]['manufacturer']) == ('', 'Ikea')
        assert (props[2]['type'], props[2]['manufacturer']) == ('Lavante-séchante', '')
        assert 3 not in props                                  # complet : rien

    def test_cuisiniere_encastrable_en_four(self, agora):
        """Décision utilisateur 2026-12-18 : un four encastrable (comme la base)."""
        (c,) = _props(agora, [(1, 'NEWCE', '', '', '')]).values()
        assert (c['type'], c['manufacturer']) == ('Four', 'Hotpoint-Ariston')
        assert c['origine_type'] == 'vote' and c['sure']

    def test_collision_bsh(self, agora):
        (c,) = _props(agora, [(1, '3CB999', '', '', 'De Dietrich')]).values()
        assert c['type'] == 'Lave-vaisselle' and c['manufacturer'] == ''
        assert c['marque_contredite'] and not c['sure']

    def test_marque_saisie_identique_pas_de_contradiction(self, agora):
        (c,) = _props(agora, [(1, '3CB999', '', '', 'balay')]).values()
        assert not c['marque_contredite'] and c['sure']

    def test_plusieurs_marques(self, agora):
        (c,) = _props(agora, [(1, 'MULTI', '', '', '')]).values()
        assert c['nb_marques'] == 2 and not c['sure']

    def test_regle_de_designation(self, agora):
        (c,) = _props(agora, [(1, 'INDUC', '', '', '')]).values()
        assert c['type'] == 'Plaque' and c['origine_type'] == 'règle' and not c['sure']

    def test_absente_du_referentiel(self, agora):
        assert _props(agora, [(1, 'ABSENTE', 'ABS-COM', '', '')]) == {}


class TestBaseAbsente:

    def test_fichier_absent_jamais_cree(self, tmp_path):
        chemin = tmp_path / 'agora.db'
        assert base_si_presente(str(chemin)) is None
        assert not chemin.exists()

    def test_referentiel_non_charge(self, tmp_path):
        BaseAgora(str(tmp_path / 'agora.db'))
        assert base_si_presente(str(tmp_path / 'agora.db')) is None

    def test_ajout_sans_base(self, tmp_path, monkeypatch):
        monkeypatch.setattr(module_suggestions, 'chemin_par_defaut',
                            lambda: str(tmp_path / 'absente.db'))
        deja = {1: [dict(SIM)]}
        assert ajouter_suggestions_myspace(deja, [(1, 'NEWLS', '', '', '')], None) == 0
        assert deja == {1: [SIM]}

    def test_interrupteur(self, agora, monkeypatch):
        monkeypatch.setattr(Config, 'ENABLE_MYSPACE_SUGGESTION', False)
        found = {}
        assert ajouter_suggestions_myspace(found, [(1, 'NEWLS', '', '', '')], None, agora) == 0
        assert found == {}


# ── Import et hors import ─────────────────────────────────────────────────────

@pytest.fixture
def manager(test_db_manager, agora, monkeypatch):
    monkeypatch.setattr(module_suggestions, 'chemin_par_defaut', lambda: agora.chemin)
    return ImportManager(db_manager=test_db_manager, parent_widget=None)


def _importer(manager, lignes):
    manager._preload_existing_devices()
    config = ImportConfiguration(
        files=[ImportFile(path='Collage', type=FileType.CLIPBOARD,
                          suggested_reference='PZZ', suggested_label='PZZ', data=lignes)],
        import_type=ImportType.SINGLE_FILE,
        column_mapping={2: ['ref_modele', 'commercial_ref']},
    )
    return manager._run_import_files(config)


def _myspace(results):
    return {db_id: cands for db_id, cands in (results.get('similarity_suggestions') or {}).items()
            if any(est_myspace(c) for c in cands)}


class TestImport:

    def test_ligne_importee_recoit_la_preuve(self, manager):
        (cands,) = _myspace(_importer(manager, [['NEWLS', 'NEWLS-COM']])).values()
        assert len(cands) == 1 and cands[0]['type'] == 'Lavante-séchante'
        assert cands[0]['manufacturer'] == 'Ikea' and is_safe_default({'candidates': cands})

    def test_jamais_ecrit_en_base(self, manager):
        _importer(manager, [['NEWLS', 'NEWLS-COM']])
        rows = manager.db_manager.execute_query(
            "SELECT COALESCE(type, ''), COALESCE(manufacturer, '') FROM appareils "
            "WHERE ref_modele = 'NEWLS'")
        assert rows == [('', '')]

    def test_interrupteur(self, manager, monkeypatch):
        monkeypatch.setattr(Config, 'ENABLE_MYSPACE_SUGGESTION', False)
        assert _myspace(_importer(manager, [['NEWLS', 'NEWLS-COM']])) == {}

    def test_erreur_non_bloquante(self, manager, monkeypatch):
        def boom(*_a, **_k):
            raise RuntimeError("référentiel illisible")
        monkeypatch.setattr(module_suggestions, 'propositions', boom)
        manager._pending_similarity_candidates = [{'id': 1, 'ref_modele': 'NEWLS'}]
        deja = {1: [dict(SIM)]}
        assert manager._ajouter_suggestions_myspace(deja) == {1: [SIM]}


def _fenetre(db_manager):
    return types.SimpleNamespace(db_manager=db_manager)


class TestHorsImport:

    def _cible(self, manager, type_='', marque=''):
        (i,) = manager._batch_insert_devices([{
            'type': type_, 'manufacturer': marque, 'ref_modele': 'NEWLS', 'commercial_ref': '',
            'other_ref': '', 'notes': '', 'category': ''}])
        return i

    def test_appareil_incomplet(self, manager):
        cible = self._cible(manager, marque='Ikea')
        found = MainWindow._ajouter_suggestions_myspace(_fenetre(manager.db_manager), {}, [cible])
        (c,) = found[cible]
        assert est_myspace(c) and (c['type'], c['manufacturer']) == ('Lavante-séchante', '')

    def test_appareil_complet_ignore(self, manager):
        cible = self._cible(manager, 'Lave-linge', 'Ikea')
        assert MainWindow._ajouter_suggestions_myspace(
            _fenetre(manager.db_manager), {}, [cible]) == {}

    def test_erreur_non_bloquante(self):
        def boom(_ids):
            raise RuntimeError("base indisponible")
        deja = {1: [dict(SIM)]}
        fenetre = _fenetre(types.SimpleNamespace(lire_appareils_par_id=boom))
        assert MainWindow._ajouter_suggestions_myspace(fenetre, deja, [1]) == {1: [SIM]}


# ── Fenêtre de validation ─────────────────────────────────────────────────────

class TestFenetreValidation:

    def test_ligne_myspace(self, qapp):
        from src.ui.fenetre_revue import VALIDE, entree
        from src.ui.suggestion_validation_dialog import COL_PREUVE, SuggestionValidationDialog
        cand = fusionner_myspace([dict(SIM)], _sure())[0]
        snap = [{'db_id': 7, 'ref_modele': 'WTX87', 'commercial_ref': '',
                 'current_type': '', 'current_manufacturer': '', 'candidates': [cand]}]
        dlg = SuggestionValidationDialog(None, snap, lambda d: None)
        (feuille,) = dlg._feuilles
        assert dlg.etat(feuille) == VALIDE
        assert feuille.text(COL_PREUVE) == "MySpace 98 %"
        assert dlg._boutons_puces[TIER_MYSPACE].text().endswith("1")
        assert dlg._cle_groupe(entree(feuille), 'voisin') == (1, "MySpace « Lave-linge séchant »")
        assert dlg._cle_groupe(entree(feuille), 'preuve') == (2, "Référentiel MySpace")
        phrase = SuggestionValidationDialog._phrase_preuve(cand)
        assert "Lave-linge séchant" in phrase and "Confirmée par : réf. 86" in phrase
        ((db_id, decision),) = dlg.collecter_decisions([feuille])
        assert db_id == 7 and decision['manufacturer'] == 'Whirlpool'
        assert provenance_candidat(decision).startswith("référentiel MySpace « Lave-linge séchant »")

    def test_contraire_en_attente(self, qapp):
        from src.ui.fenetre_revue import ATTENTE
        from src.ui.suggestion_validation_dialog import SuggestionValidationDialog
        cands = fusionner_myspace([dict(SIM, manufacturer='Ikea')], _sure())
        snap = [{'db_id': 8, 'ref_modele': 'WTX87', 'commercial_ref': '',
                 'current_type': '', 'current_manufacturer': '', 'candidates': cands}]
        dlg = SuggestionValidationDialog(None, snap, lambda d: None)
        assert dlg.etat(dlg._feuilles[0]) == ATTENTE
