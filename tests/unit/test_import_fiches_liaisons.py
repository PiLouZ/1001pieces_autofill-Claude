"""
Import des fiches du site (une seule, ou un lot en cartes) : frise de chaque fiche et
contrôle contre la base. La fiche contredit la base : base gardée, et dit. Un ajout à la
main, ou deux fiches du lot, se contredisent : import bloqué.
"""

import pytest

from src.core.import_manager import (FileType, ImportConfiguration, ImportFile, ImportManager,
                                     ImportType)
from src.ui.fenetre_import import ImportDialog
from tests.unit.test_reprise_site import Construite, _produit, _service

A, B, C = '481010595117', '481010595118', '481010595119'
V1, V2, V3, Z = '481010590001', '481010590002', '481010590003', '481010599999'


class Lot:
    """Fiches 101, 102… (réf., anciennes) ouvertes dans la fenêtre d'import."""

    def __init__(self, tmp_path, fiches, base=(), equivalentes=()):
        self.base = Construite(tmp_path)
        self.db = self.base.db
        self.base.appareil('Bosch', 'WAE24/01')
        for ancienne, nouvelle in base:
            assert self.db.add_supersession(ancienne, nouvelle)
        for a, b in equivalentes:
            assert self.db.add_equivalence(a, b)
        p, c = self.base.exports([
            _produit(101 + i, ref, 'Bosch', [('WAE24/01', 'Maxx')], remplace=anciennes,
                     ref_interne=f'ES{i}') for i, (ref, anciennes) in enumerate(fiches)])
        self.service = _service(self.db)
        self.service.adopter_export(self.service.examiner_export(p, c)[0], repartir_de_zero=True)
        self.lot = self.service.analyser_lot_suivant(200)
        self.plan = self.lot.planifier_par_regles()
        self.cartes = self.service.fiches_a_importer(self.lot, self.plan)
        fichiers = [ImportFile(path=f.nom_fichier, type=FileType.FICHE_SITE,
                               suggested_reference=f.reference_proposee, suggested_label=f.libelle,
                               data=[['x']], fiche=f) for _, f in self.cartes]
        self.dlg = ImportDialog(None, ImportConfiguration(
            files=fichiers, import_type=(ImportType.MULTI_FILE if len(fichiers) > 1
                                         else ImportType.SINGLE_FILE)),
            ImportManager(self.db, parent_widget=None))
        self.dlg._load_data_deferred()

    def __getitem__(self, numero):
        return self.dlg._fiches_suivies[f"fiche {numero}"]

    def frise(self, numero):
        return self[numero]['frise']

    def relire(self):
        self.dlg._maj_liaisons_fiches()

    def infos(self):
        return self.dlg.alertes_liaisons._etat[1]

    def ecrire(self):
        """Les relations, comme l'import les écrit après la validation."""
        from src.services.import_relations import CardData, apply_relations
        config = ImportConfiguration(files=self.dlg.import_config.files,
                                     import_type=ImportType.MULTI_FILE)
        self.dlg._collecter_fiches(config)
        for _, f in self.cartes:
            s = config.saisies_fiches[f.nom_fichier]
            if s['importer']:
                p = f.appliquer(s['ref'], s['libelle'], s['remplace'], s['remplacee_par'],
                                s['equivalentes'])
                apply_relations([], [CardData(ref=a, replaced_by=n) for a, n in p.remplacements],
                                self.db)

    def remplacante(self, ref):
        lignes = self.db.execute_query(
            "SELECT ref_new FROM piece_supersessions WHERE ref_old = ?", [ref])
        return lignes[0][0] if lignes else None


@pytest.fixture
def ouvrir(qapp, tmp_path):
    lots = []

    def _ouvrir(*fiches, **options):
        lots.append(Lot(tmp_path, fiches, **options))
        return lots[-1]
    yield _ouvrir
    for lot in lots:
        lot.dlg.close()


# ── La fiche contredit la base : gardée, et dit ──────────────────────────────

@pytest.mark.parametrize('nombre', [1, 2])
def test_fiche_contre_base_gardee_et_dite(ouvrir, nombre):
    lot = ouvrir((A, [V1, V2]), (B, []), base=[(V1, Z)]) if nombre == 2 else \
        ouvrir((A, [V1, V2]), base=[(V1, Z)])
    champ = lot.frise(101).remplace
    assert champ.refs() == [V2] and champ.fixes() == [V1]
    assert len(lot.infos()) == 1
    assert all(m in lot.infos()[0] for m in (V1, A, Z, "La base est gardée"))
    assert lot.dlg.ok_btn.isEnabled() and lot.dlg._preparer_fiches()
    # Toujours transmise à l'écriture : ses paires de réf. associées en dépendent
    assert lot.dlg._refs_du_champ(lot[101]['file'], 'remplace', champ) == [V2, V1]
    if nombre == 2:
        lot.ecrire()
        assert lot.remplacante(V1) == Z and lot.remplacante(V2) == A


def test_fiche_decochee_sans_message(ouvrir):
    lot = ouvrir((A, [V1]), (B, []), base=[(V1, Z)])
    lot[101]['importer'].setChecked(False)
    lot.relire()
    assert lot.infos() == []


def test_base_liberee_dans_le_gestionnaire(ouvrir):
    """La remplaçante est retirée de la base, import ouvert : la réf. redevient une
    pastille ordinaire et s'écrit."""
    lot = ouvrir((A, [V1]), (B, []), base=[(V1, Z)])
    lot.db.remove_supersession(V1)
    lot.dlg._lecteur_liaisons.oublier()
    lot.dlg._relire_fiches()
    assert lot.frise(101).remplace.refs() == [V1] and lot.infos() == []
    lot.ecrire()
    assert lot.remplacante(V1) == A


# ── Ajout à la main ──────────────────────────────────────────────────────────

@pytest.mark.parametrize('nombre', [1, 2])
def test_ajout_contre_base_bloque(ouvrir, nombre):
    lot = ouvrir(*[(A, []), (B, [])][:nombre], base=[(V1, Z)])
    lot.frise(101).remplace.add_refs(V1)
    lot.relire()
    assert not lot.dlg.ok_btn.isEnabled() and not lot.dlg._preparer_fiches()
    boutons = {b.text(): b for b in lot.dlg.alertes_liaisons.boutons}
    assert f"Garder {Z}" in boutons
    assert any("gestionnaire" in t for t in boutons)
    assert ("Voir la fiche 101" in boutons) == (nombre == 2)
    boutons[f"Garder {Z}"].click()
    assert lot.frise(101).remplace.refs() == [] and lot.dlg.ok_btn.isEnabled()


def test_remplacante_ajoutee_alors_que_la_fiche_est_remplacee(ouvrir):
    """Pièce déjà remplacée en base : cadenas, le champ ne se saisit pas."""
    lot = ouvrir((A, []), (B, []), base=[(A, Z)])
    champ = lot.frise(101).remplacee_par
    assert champ.fixes() == [Z] and not champ.line_edit.isVisibleTo(champ)


# ── Entre fiches ─────────────────────────────────────────────────────────────

def test_deux_fiches_se_contredisent(ouvrir):
    lot = ouvrir((A, [V1]), (B, [V1, V2]), (C, []))
    assert not lot.dlg.ok_btn.isEnabled()
    assert [not lot[n]['alerte'].isHidden() for n in (101, 102, 103)] == [True, True, False]
    assert lot.frise(102).remplace._conflits >= {V1}
    boutons = {b.text(): b for b in lot.dlg.alertes_liaisons.boutons}
    assert set(boutons) == {f"Garder {A}", f"Garder {B}", "Voir la fiche 101", "Voir la fiche 102"}
    boutons[f"Garder {B}"].click()
    assert lot.frise(101).remplace.refs() == [] and lot.frise(102).remplace.refs() == [V1, V2]
    assert lot.dlg.ok_btn.isEnabled()
    lot.ecrire()
    assert lot.remplacante(V1) == B


@pytest.mark.parametrize('nombre', [3, 15])
def test_voir_la_fiche(ouvrir, qtbot, nombre):
    """La carte demandée s'encadre (elle peut être déjà à l'écran) et vient en haut."""
    lot = ouvrir(*[(f'48101059{6000 + i}', [V1] if i in (0, 1, nombre - 2) else [])
                   for i in range(nombre)])
    lot.dlg.show()
    qtbot.wait(50)
    encadrees = lambda: [n for n in range(101, 101 + nombre)  # noqa: E731
                         if '#0a58ca' in lot[n]['carte'].styleSheet()]
    barre = lot.dlg._defilement_fiches.verticalScrollBar()
    for numero in (102, 99 + nombre):
        bouton = next(b for b in lot.dlg.alertes_liaisons.boutons
                      if b.text() == f"Voir la fiche {numero}")
        bouton.click()
        assert encadrees() == [numero]
        assert barre.value() == min(lot[numero]['carte'].y() - 10, barre.maximum())
    boutons = {b.text(): b for b in lot.dlg.alertes_liaisons.boutons}
    boutons['Garder 481010596000'].click()
    assert encadrees() == []


def test_fiche_decochee_ne_compte_pas(ouvrir, qtbot):
    lot = ouvrir((A, [V1]), (B, [V1]))
    assert not lot.dlg.ok_btn.isEnabled()
    lot[102]['importer'].setChecked(False)
    qtbot.waitUntil(lot.dlg.ok_btn.isEnabled, timeout=2000)
    lot.ecrire()
    assert lot.remplacante(V1) == A


def test_boucle_entre_fiches(ouvrir):
    lot = ouvrir((A, [B]), (B, []))
    lot.frise(102).remplace.add_refs(A)
    lot.relire()
    assert not lot.dlg.ok_btn.isEnabled()
    assert "Boucle" in lot.dlg._conflits_liaisons[0].texte


def test_paire_cochee_ne_reactive_pas_l_import(ouvrir):
    """L'aperçu du lot, refait à chaque paire cochée, réactivait « Importer »."""
    lot = ouvrir((A, [V1]), (B, [V1]))
    lot.dlg._apercu_lot()
    assert not lot.dlg.ok_btn.isEnabled()


# ── Affichage ────────────────────────────────────────────────────────────────

def test_liaisons_en_base(ouvrir):
    """Citée par la fiche : pastille ordinaire annotée (la verrouiller l'aurait fait passer
    pour retirée, donc écartée). Non citée : cadenas."""
    lot = ouvrir((A, [V1]), (B, []), base=[(V1, A), (V2, A)], equivalentes=[(A, V3)])
    frise = lot.frise(101)
    assert frise.remplace.refs() == [V1] and frise.remplace.fixes() == [V2]
    assert frise.remplace._note(V1) == "en base"
    assert frise.equivalentes.refs() == [] and frise.equivalentes.fixes() == [V3]
    assert lot.dlg.ok_btn.isEnabled() and lot.infos() == []
    assert lot.dlg._equivalentes_ecartees(ImportConfiguration(
        files=lot.dlg.import_config.files, import_type=ImportType.MULTI_FILE)) == []


def test_reference_au_centre_une_seule_fois(ouvrir):
    from PyQt5.QtWidgets import QLabel
    lot = ouvrir((A, []), (B, []))
    carte = lot[101]['carte']
    textes = [e.text() for e in carte.findChildren(QLabel) if e.text() == A]
    assert textes == [A]
    centre = [e for e in carte.findChildren(QLabel) if e.text() == A][0].parentWidget()
    assert centre.objectName() == 'centreFrise'


def test_peu_de_fiches_sans_etirement(ouvrir, qtbot):
    lot = ouvrir((A, []), (B, []))
    lot.dlg.show()
    qtbot.wait(50)
    carte = lot[101]['carte']
    assert carte.height() <= carte.heightForWidth(carte.width()) + 2
    assert lot[102]['carte'].y() > carte.y()


def test_messages_limites(ouvrir):
    refs = [f'48101059{6000 + i}' for i in range(5)]
    vieilles = [f'48101058{6000 + i}' for i in range(5)]
    lot = ouvrir(*[(r, [v]) for r, v in zip(refs, vieilles)], base=[(v, Z) for v in vieilles])
    assert len(lot.infos()) == 4 and lot.infos()[-1].count(" 2 ") == 1


def test_remplacante_retiree_apres_inversion(ouvrir):
    """« ⇄ » : le lien du plan part encore de l'ancienne réf. principale ; retirer la
    remplaçante du champ doit quand même l'empêcher d'être écrit."""
    lot = ouvrir((A, [V1]), (B, []))
    fiche = lot[101]['fiche']
    from src.utils.rapprochement_fiche.resultat import Remplacement
    fiche.rapprochement.remplacements.append(
        Remplacement(A, Z, 'remplacee_par', statut='nouveau'))
    fiche.plan.remplacements.append((A, Z))
    assert (A, Z) in fiche.liens_a_ecrire(C, [V1], [Z])
    assert (A, Z) not in fiche.liens_a_ecrire(C, [V1], [])
