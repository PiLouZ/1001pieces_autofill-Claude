"""
Coller le bloc d'un fournisseur, lot 2 : préparation de la fenêtre d'import,
sans rien de visible tant qu'aucune source ne propose de relations.

- `lignee_proposee` : la lignée proposée par une source, sortie de la fenêtre
  (même résultat que le pré-remplissage Agora d'avant) ;
- `ChampReferenceAssociee.proposer` : une proposition posée après l'ouverture,
  jamais par-dessus ce que le champ porte déjà ;
- cartes PDF d'un import multi-fichiers : la réf. associée proposée par la
  source, comme pour les cartes de collage ; sans source, rien ne change.
"""

import pytest

from src.core.import_manager import (
    FileType, ImportConfiguration, ImportFile, ImportManager, ImportType,
)
from src.services.import_relations import lignee_proposee
from src.ui.champ_reference_associee import (
    PROPOSEE_AUTRE, PROPOSEE_DEJA_LA, PROPOSEE_IMPOSSIBLE, PROPOSEE_REMPLIE,
)

COURANTE, JUMELLE = 'C00507320', '488000507320'
ANCIENNE, JUMELLE_ANCIENNE = 'C00259740', '482000023060'


class TestLigneeProposee:
    REFS = {'a': '4298130200', 'b': 'C00868066', 'c': '4298130100'}

    def test_cas_agora(self):
        proposees = {'a': {'remplace': ['4298130100', '4298130000'], 'associee': 'C00868066'},
                     'b': {'associee': '4298130200'},
                     'c': {'remplacee_par': ['4298130200']}}
        assert lignee_proposee(proposees, self.REFS) == (
            '4298130200', ['4298130200', '4298130100', '4298130000'])

    def test_courante_sans_fichier(self):
        proposees = {'c': {'remplacee_par': ['4298130200']},
                     'b': {'remplacee_par': ['4298130200']}}
        refs = {'b': '4298130000', 'c': '4298130100'}
        # Anciennes dans l'ordre des fichiers ; courante absente du lot : pas membre
        assert lignee_proposee(proposees, refs) == ('4298130200', ['4298130100', '4298130000'])

    def test_remplacee_par_vers_deux_courantes_rien(self):
        proposees = {'b': {'remplacee_par': ['X1']}, 'c': {'remplacee_par': ['X2']}}
        assert lignee_proposee(proposees, self.REFS) is None

    def test_deux_fichiers_qui_remplacent_rien(self):
        proposees = {'a': {'remplace': ['R1']}, 'b': {'remplace': ['R2']}}
        assert lignee_proposee(proposees, self.REFS) is None

    def test_sans_ancienne_rien(self):
        assert lignee_proposee({'a': {'remplace': [], 'associee': 'C00868066'}}, self.REFS) is None
        assert lignee_proposee({}, self.REFS) is None

    def test_sans_doublon_ni_courante_en_ancienne(self):
        proposees = {'a': {'remplace': ['4298130100', '4298130200', '4298130100', '']},
                     'c': {'remplacee_par': ['4298130200']}}
        assert lignee_proposee(proposees, self.REFS) == ('4298130200', ['4298130200', '4298130100'])


class TestProposer:
    @staticmethod
    def _champ(qapp, memoire=None):
        from src.ui.champ_reference_associee import ChampReferenceAssociee
        champ = ChampReferenceAssociee(memoire or (lambda ref: (False, None)))
        champ.definir_reference(COURANTE)
        return champ

    def test_champ_vide_rempli(self, qapp):
        champ = self._champ(qapp)
        assert champ.proposer(JUMELLE) == PROPOSEE_REMPLIE
        assert champ.reponse() == (True, JUMELLE)

    def test_meme_reference_deja_la(self, qapp):
        champ = self._champ(qapp)
        champ.proposer(JUMELLE)
        assert champ.proposer(JUMELLE) == PROPOSEE_DEJA_LA

    def test_reponse_memorisee_gardee(self, qapp):
        champ = self._champ(qapp, memoire=lambda ref: (True, '488000999999'))
        assert champ.proposer(JUMELLE) == PROPOSEE_AUTRE
        assert champ.reponse() == (True, '488000999999')

    def test_saisie_en_cours_gardee(self, qapp):
        champ = self._champ(qapp)
        champ.champ.line_edit.setText('48800050')          # tapée, pas encore validée
        assert champ.proposer(JUMELLE) == PROPOSEE_AUTRE
        assert champ.champ.line_edit.text() == '48800050'

    def test_piece_hors_des_trois_groupes(self, qapp):
        from src.ui.champ_reference_associee import ChampReferenceAssociee
        champ = ChampReferenceAssociee(lambda ref: (False, None))
        champ.definir_reference('AS6015830')
        assert champ.proposer(JUMELLE) == PROPOSEE_IMPOSSIBLE
        assert champ.reponse() == (False, None)

    def test_sans_reference(self, qapp):
        champ = self._champ(qapp)
        assert champ.proposer('  ') == PROPOSEE_IMPOSSIBLE
        assert champ.reponse() == (False, None)


class TestCartesPdf:
    """Les cartes PDF d'un import multi-fichiers ne recevaient pas la réf.
    associée proposée par la source (seules les cartes de collage la
    recevaient)."""

    @staticmethod
    def _dialog(test_db_manager, relations):
        from src.ui.fenetre_import import ImportDialog
        im = ImportManager(db_manager=test_db_manager, parent_widget=None)
        files = []
        for i, (ref, rs) in enumerate(relations.items()):
            f = ImportFile(path=f"/faux/{ref}.pdf", type=FileType.PDF, suggested_reference=ref,
                           suggested_label='Joint', relations_source=rs)
            f.data = [['Ref technique', 'Marque', 'Type'], [f'MOD{i}', 'Indesit', 'Lave-linge']]
            files.append(f)
        cfg = ImportConfiguration(files=files, has_headers=True, import_type=ImportType.MULTI_FILE)
        dlg = ImportDialog(None, cfg, im)
        dlg._load_data_deferred()
        return dlg

    @staticmethod
    def _champs(dlg):
        return {f.suggested_reference: champ for f, champ in dlg._champs_associes}

    def test_proposition_de_la_source_sur_la_carte_pdf(self, qapp, test_db_manager):
        dlg = self._dialog(test_db_manager, {
            COURANTE: {'remplace': [ANCIENNE], 'associee': JUMELLE},
            ANCIENNE: {'remplacee_par': [COURANTE]}})
        champs = self._champs(dlg)
        assert champs[COURANTE].reponse() == (True, JUMELLE)
        assert champs[ANCIENNE].reponse() == (False, None)

    def test_non_regression_sans_source(self, qapp, test_db_manager):
        dlg = self._dialog(test_db_manager, {COURANTE: None, ANCIENNE: None})
        assert all(champ.reponse() == (False, None) for champ in self._champs(dlg).values())
        assert dlg._relations_groups_zone.groups() == []

    def test_proposer_apres_ouverture_part_a_l_import(self, qapp, test_db_manager):
        dlg = self._dialog(test_db_manager, {COURANTE: None, ANCIENNE: None})
        champs = self._champs(dlg)
        assert champs[ANCIENNE].proposer(JUMELLE_ANCIENNE) == PROPOSEE_REMPLIE
        config = dlg.import_config
        # La référence que la pièce aura vraiment : celle du fichier
        config.individual_references = {f.path: f.suggested_reference for f in config.files}
        dlg._collecter_associees(config)
        assert config.references_associees == {ANCIENNE: JUMELLE_ANCIENNE}
