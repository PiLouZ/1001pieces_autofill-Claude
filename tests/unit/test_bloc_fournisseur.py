"""
Lecture d'un bloc de références collé depuis un fournisseur (proposition A,
lot 1) : courante et sa réf. associée, anciennes et équivalentes avec leurs
jumelles, quelle que soit l'écriture du bloc (en-tête puis une paire par ligne,
en-tête et paires sur la même ligne, tout sur une ligne sans en-tête).
Sans Qt, sans base.
"""

import pytest

from src.utils.rapprochement_fiche.bloc_fournisseur import (
    A_CLASSER, EQUIVALENTES, REMPLACE, REMPLACEE_PAR, RefLue, lire_bloc, references_du_texte,
)

from tests.unit.test_enregistrement_fiche import CONFIG

ORIGINE = lambda ref: CONFIG.origine(ref).etiquette

ANCIENNES = [RefLue('C00259740', '482000023060'), RefLue('C00508039', '488000508039'),
             RefLue('C00518024', '488000518024')]
# Équivalentes : une paire Indesit / Whirlpool, puis deux autres marques seules
EQUIV = [RefLue('C00316028', '481246688999'), RefLue('93467637'), RefLue('72X0079')]

PAR_LIGNES = """C00507320 488000507320
Remplace les références :
C00259740 482000023060
C00508039 488000508039
C00518024 488000518024
Références équivalentes :
C00316028 481246688999
93467637
72X0079
"""
EN_LIGNE = """C00507320 488000507320
Remplace les références :  C00259740 482000023060 C00508039 488000508039 C00518024 488000518024
Références équivalentes : C00316028 481246688999 93467637 72X0079"""
SANS_EN_TETE = ("C00507320 488000507320 C00259740 482000023060 C00508039 488000508039 "
                "C00518024 488000518024 C00316028 481246688999 93467637 72X0079")


def _lire(texte):
    return lire_bloc(texte, ORIGINE)


class TestTroisEcritures:
    @pytest.mark.parametrize('texte', [PAR_LIGNES, EN_LIGNE], ids=['par_lignes', 'en_ligne'])
    def test_avec_en_tetes(self, texte):
        bloc = _lire(texte)
        assert (bloc.courante, bloc.associee) == ('C00507320', '488000507320')
        assert bloc.anciennes == ANCIENNES
        assert bloc.equivalentes == EQUIV
        assert not bloc.a_classer and not bloc.non_liees and not bloc.ignorees

    def test_sans_en_tete_tout_est_a_classer_apres_la_courante(self):
        bloc = _lire(SANS_EN_TETE)
        assert (bloc.courante, bloc.associee) == ('C00507320', '488000507320')
        assert bloc.a_classer == ANCIENNES + EQUIV
        assert not bloc.anciennes and not bloc.equivalentes

    def test_cas_utilisateur_sans_equivalentes(self):
        bloc = _lire("C00507320 488000507320\nRemplace les références : \n"
                     "C00259740 482000023060\nC00508039 488000508039\nC00518024 488000518024")
        assert bloc.anciennes == ANCIENNES
        assert bloc.paires() == [('C00507320', '488000507320'), ('C00259740', '482000023060'),
                                 ('C00508039', '488000508039'), ('C00518024', '488000518024')]

    def test_references_dans_l_ordre_du_bloc(self):
        assert _lire(PAR_LIGNES).references() == references_du_texte(SANS_EN_TETE)


class TestEnTetes:
    @pytest.mark.parametrize('en_tete', [
        "Remplace les références :", "REMPLACE LES RÉFÉRENCES", "Remplace la référence :",
        "Remplace :", "Remplacent les anciennes références :", "remplace les references",
    ])
    def test_variantes_remplace(self, en_tete):
        bloc = _lire(f"C00507320 488000507320\n{en_tete} C00259740 482000023060")
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]

    @pytest.mark.parametrize('en_tete', [
        "Références équivalentes :", "Référence équivalente", "Équivalentes :", "references equivalentes",
    ])
    def test_variantes_equivalentes(self, en_tete):
        bloc = _lire(f"C00507320 488000507320\n{en_tete} 93467637")
        assert bloc.equivalentes == [RefLue('93467637')]

    def test_remplacee_par_n_est_pas_une_ancienne(self):
        bloc = _lire("C00259740 482000023060\nRemplacée par : C00507320 488000507320")
        assert bloc.remplacee_par == [RefLue('C00507320', '488000507320')]
        assert not bloc.anciennes

    def test_en_tete_au_milieu_d_une_ligne(self):
        bloc = _lire("C00507320 488000507320 Remplace : C00259740 482000023060")
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]
        assert not bloc.a_classer

    def test_en_tete_repete_cumule(self):
        bloc = _lire("C00507320\nRemplace : C00259740 482000023060\nRemplace : C00508039 488000508039")
        assert bloc.anciennes == ANCIENNES[:2]

    def test_les_mots_sans_chiffre_ne_sont_pas_des_references(self):
        bloc = _lire("Référence : C00507320, 488000507320.\nRemplace les références : C00259740 ; 482000023060")
        assert (bloc.courante, bloc.associee) == ('C00507320', '488000507320')
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]


class TestPaires:
    def test_ordre_du_texte_fait_foi(self):
        # Paire écrite Whirlpool d'abord : la Whirlpool est la principale (ordre du bloc),
        # même si la courante est Indesit
        bloc = _lire("C00507320 488000507320\nRemplace : 482000023060 C00259740")
        assert bloc.anciennes == [RefLue('482000023060', 'C00259740')]

    def test_courante_sans_jumelle(self):
        bloc = _lire("C00507320\nRemplace : C00259740 482000023060")
        assert (bloc.courante, bloc.associee) == ('C00507320', '')
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]

    def test_courante_suivie_d_une_reference_du_meme_groupe(self):
        # C00259740 n'est pas la jumelle de C00507320 (même groupe) : à classer, avec sa paire
        bloc = _lire("C00507320 C00259740 482000023060")
        assert bloc.associee == ''
        assert bloc.a_classer == [RefLue('C00259740', '482000023060')]

    def test_ancienne_sans_jumelle_entre_deux_autres_marques(self):
        bloc = _lire("C00507320 488000507320\nRemplace : 93467637 C00259740 72X0079")
        assert bloc.anciennes == [RefLue('93467637'), RefLue('C00259740'), RefLue('72X0079')]
        assert not bloc.non_liees

    def test_suite_impaire_non_liee_mais_references_gardees(self):
        bloc = _lire("C00507320 488000507320\nRemplace : C00259740 482000023060 C00508039")
        assert [r.reference for r in bloc.anciennes] == ['C00259740', '482000023060', 'C00508039']
        assert all(not r.jumelle for r in bloc.anciennes)
        assert [(n.ligne, n.raison) for n in bloc.non_liees] == [(REMPLACE, 'impair')]

    def test_deux_du_meme_groupe_cote_a_cote(self):
        bloc = _lire("C00507320\nRemplace : C00259740 C00508039")
        assert [(n.ligne, n.raison) for n in bloc.non_liees] == [(REMPLACE, 'meme_groupe')]

    def test_suite_non_liee_dans_les_a_classer(self):
        bloc = _lire("C00507320 488000507320 C00259740 482000023060 C00508039")
        assert [(n.ligne, n.raison) for n in bloc.non_liees] == [(A_CLASSER, 'impair')]


class TestDejaCitees:
    def test_paire_de_la_courante_recopiee_dans_remplace(self):
        bloc = _lire("C00507320 488000507320\nRemplace : C00507320 488000507320 C00259740 482000023060")
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]
        assert bloc.ignorees == [('C00507320', 'deja_citee'), ('488000507320', 'deja_citee')]
        assert not bloc.non_liees

    def test_ancienne_aussi_citee_en_equivalente(self):
        bloc = _lire("C00507320\nRemplace : C00259740 482000023060\n"
                     "Équivalentes : C00259740 482000023060 93467637")
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]
        assert bloc.equivalentes == [RefLue('93467637')]

    def test_repetee_dans_la_meme_ligne(self):
        bloc = _lire("C00507320\nÉquivalentes : 93467637 72X0079 93467637")
        assert bloc.equivalentes == [RefLue('93467637'), RefLue('72X0079')]


class TestBordures:
    @pytest.mark.parametrize('texte', ['', '   ', None, 'Remplace les références :', 'aucune référence'])
    def test_vide(self, texte):
        assert _lire(texte).vide

    def test_sans_courante_si_le_bloc_commence_par_un_en_tete(self):
        bloc = _lire("Remplace les références : C00259740 482000023060")
        assert bloc.courante == ''
        assert bloc.anciennes == [RefLue('C00259740', '482000023060')]
        assert not bloc.vide

    def test_origine_par_defaut_sans_erreur(self):
        # Sans origine fournie : origine déclarée, sinon la table des formats
        bloc = lire_bloc("C00507320 488000507320")
        assert bloc.courante == 'C00507320'

    def test_roles_complets(self):
        bloc = _lire(PAR_LIGNES)
        assert bloc.du_role(REMPLACE) is bloc.anciennes
        assert bloc.du_role(EQUIVALENTES) is bloc.equivalentes
        assert bloc.du_role(REMPLACEE_PAR) == [] and bloc.du_role(A_CLASSER) == []


# --- Aperçu et plan (lot 3) -------------------------------------------------------
from src.utils.rapprochement_fiche.bloc_fournisseur import (  # noqa: E402
    COURANTE, LigneBloc, lignes_du_bloc, planifier_bloc, repartir_paires,
)

CAS_UTILISATEUR = ("C00507320 488000507320\nRemplace les références : \n"
                   "C00259740 482000023060\nC00508039 488000508039\nC00518024 488000518024")


class TestLignesEtPlan:
    def test_lignes_dans_l_ordre(self):
        lignes = lignes_du_bloc(_lire(PAR_LIGNES))
        assert [(l.role, l.reference, l.jumelle) for l in lignes][:2] == [
            (COURANTE, 'C00507320', '488000507320'), (REMPLACE, 'C00259740', '482000023060')]
        assert [l.role for l in lignes].count(EQUIVALENTES) == 3

    def test_plan_cas_utilisateur(self):
        plan = planifier_bloc(lignes_du_bloc(_lire(CAS_UTILISATEUR)))
        assert plan.courante == 'C00507320'
        assert plan.anciennes == ['C00259740', 'C00508039', 'C00518024']
        assert plan.paires == [('C00507320', '488000507320'), ('C00259740', '482000023060'),
                               ('C00508039', '488000508039'), ('C00518024', '488000518024')]

    def test_a_classer_en_ancienne_par_defaut(self):
        plan = planifier_bloc(lignes_du_bloc(_lire(SANS_EN_TETE)))
        assert plan.anciennes == ['C00259740', 'C00508039', 'C00518024', 'C00316028',
                                  '93467637', '72X0079']
        assert plan.equivalentes == []

    def test_a_classer_choisi_en_equivalente(self):
        choix = {'C00316028': EQUIVALENTES, '93467637': EQUIVALENTES, '72X0079': 'nimporte'}
        plan = planifier_bloc(lignes_du_bloc(_lire(SANS_EN_TETE)), roles_choisis=choix)
        assert plan.equivalentes == ['C00316028', '93467637']
        assert plan.anciennes[-1] == '72X0079'          # rôle inconnu : défaut

    def test_ligne_decochee_n_apporte_rien(self):
        plan = planifier_bloc(lignes_du_bloc(_lire(CAS_UTILISATEUR)), decochees={'C00508039'})
        assert 'C00508039' not in plan.anciennes
        assert ('C00508039', '488000508039') not in plan.paires

    def test_courante_decochee_garde_les_paires_seules(self):
        plan = planifier_bloc(lignes_du_bloc(_lire(CAS_UTILISATEUR)), decochees={'C00507320'})
        assert plan.courante == '' and plan.anciennes == []
        assert len(plan.paires) == 3

    def test_remplacee_par(self):
        plan = planifier_bloc([LigneBloc(COURANTE, 'C00259740'),
                               LigneBloc(REMPLACEE_PAR, 'C00507320', '488000507320')])
        assert plan.remplacee_par == ['C00507320']


class TestRepartirPaires:
    PAIRES = [('C00507320', '488000507320'), ('C00259740', '482000023060'),
              ('C00518024', '488000518024'), ('C00999999', '488000999999')]

    def test_cas_utilisateur(self):
        cartes, hors_lot = repartir_paires(self.PAIRES[:3], {'C00508039', 'C00507320', 'C00259740'})
        assert cartes == [('C00507320', '488000507320', True), ('C00259740', '482000023060', True)]
        assert hors_lot == [('C00518024', '488000518024')]

    def test_seule_la_jumelle_a_sa_carte(self):
        cartes, hors_lot = repartir_paires(self.PAIRES[3:], {'488000999999'})
        # La carte n'est que la jumelle : l'autre réf. y sera la PRINCIPALE
        assert cartes == [('488000999999', 'C00999999', False)] and hors_lot == []


# --- Ordre des principales et associée Beko de forme inconnue (2026-12-17) ------
BLOC_BEKO = """C00939985 S262900090
Remplace les références : C00903641 262510005
C00865333 262900090
C00868516 262900074"""


class TestOrdreEtBekoDeduite:
    def test_cas_utilisateur(self):
        """La 1ʳᵉ de chaque ligne est la principale ; S262900090 (forme inconnue,
        après l'Indesit C00939985) est sa jumelle Beko, pas une ancienne à classer."""
        bloc = _lire(BLOC_BEKO)
        assert (bloc.courante, bloc.associee) == ('C00939985', 'S262900090')
        assert bloc.anciennes == [RefLue('C00903641', '262510005'),
                                  RefLue('C00865333', '262900090'),
                                  RefLue('C00868516', '262900074')]
        assert not bloc.a_classer and not bloc.non_liees
        assert bloc.origines_deduites == {'S262900090': 'Beko'}
        plan = planifier_bloc(lignes_du_bloc(bloc), origines=bloc.origines_deduites)
        assert plan.paires[0] == ('C00939985', 'S262900090')
        assert plan.origines == {'S262900090': 'Beko'}

    def test_beko_ecrite_en_premier_reste_principale(self):
        bloc = _lire("C00939985 S262900090\nRemplace : 262510005 C00903641")
        assert bloc.anciennes == [RefLue('262510005', 'C00903641')]

    def test_forme_whirlpool_inconnue_pas_deduite_beko(self):
        # Commence par 48 : forme Whirlpool, jamais Beko
        bloc = _lire("C00939985 48X99")
        assert bloc.origines_deduites == {} and bloc.associee == ''

    def test_reference_avant_l_indesit_pas_deduite(self):
        # Une équivalente d'une autre marque écrite AVANT l'Indesit n'est pas sa jumelle
        bloc = _lire("C00507320 488000507320\nRéférences équivalentes : 93467637 C00316028 481246688999")
        assert bloc.origines_deduites == {}
        assert bloc.equivalentes == [RefLue('93467637'), RefLue('C00316028', '481246688999')]

    def test_moins_de_9_chiffres_autre_marque(self):
        # 93467637 (8 chiffres) après une Indesit : une équivalente d'une autre marque
        bloc = _lire("C00507320 488000507320\nRéférences équivalentes : C00508039 93467637")
        assert bloc.origines_deduites == {}
        assert bloc.equivalentes == [RefLue('C00508039'), RefLue('93467637')]

    def test_deduction_par_ligne_seulement(self):
        # Fin de ligne Indesit, ligne suivante une réf. inconnue : rien n'est déduit
        bloc = _lire("C00507320 488000507320\nRemplace : C00259740\nX123456789")
        assert bloc.origines_deduites == {}

    def test_plan_sans_la_paire_decochee_sans_origine(self):
        bloc = _lire(BLOC_BEKO)
        plan = planifier_bloc(lignes_du_bloc(bloc), {'C00939985'}, origines=bloc.origines_deduites)
        assert plan.origines == {}
