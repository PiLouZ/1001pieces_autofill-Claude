"""
2ᵉ libellé d'une pièce : stockage, répartition entre nom, description et métas,
fenêtre Fiche 1001pieces et « Modifier la pièce » (vraie base temporaire).
"""

import re
import sqlite3
from types import SimpleNamespace

import pytest

from src.data.database_manager import DatabaseManager
from src.services.export_config_service import ExportConfigService
from src.ui.fiche_produit_service import FicheProduitService
from src.ui.seo_service import SEOService
from src.ui.titre_produit_service import TitreProduitService
from src.utils.noms_pieces import ajoute_donnee_technique
from src.utils.qt_imports import QWidget
from tests.unit.attente import attendre_que

REF = "00361127"


@pytest.fixture
def db(tmp_path):
    base = DatabaseManager(str(tmp_path / 'essai.db'))
    c = base.conn
    c.execute("INSERT INTO pieces (ref_piece, description) VALUES (?, 'Joint de hublot')", [REF])
    c.execute("INSERT INTO pieces (ref_piece, description) VALUES ('AUTRE', 'JOINT DE HUBLOT')")
    c.execute("INSERT INTO appareils (id, type, manufacturer, ref_modele) "
              "VALUES (1, 'Lave-linge', 'Bosch', 'WAE28210FF')")
    c.execute("INSERT INTO piece_associations (piece_id, appareil_id) "
              "SELECT id, 1 FROM pieces WHERE ref_piece = ?", [REF])
    c.commit()
    yield base
    base.conn.close()


@pytest.fixture
def fenetre(qapp, db, tmp_path, monkeypatch):
    monkeypatch.setattr(ExportConfigService, '_resolve_config_path',
                        staticmethod(lambda: str(tmp_path / 'export_config.json')))
    f = QWidget()
    f.db_manager = db
    f.export_config_service = ExportConfigService()
    f.search_input = SimpleNamespace(text=lambda: REF)
    f.statusbar = SimpleNamespace(showMessage=lambda *a: None)
    f.historique = []
    f.user_interaction_service = SimpleNamespace(
        add_to_history=lambda texte, lien=None: f.historique.append(texte))
    f.export_manager = SimpleNamespace(
        donnees_tableau=lambda: [("Lave-linge", "Bosch", "WAE28210FF", "", "")])
    f.seo_service = SEOService(f)
    f.titre_produit_service = TitreProduitService(f)
    f.fiche_produit_service = FicheProduitService(f)
    yield f
    f.deleteLater()


# ─── Base ───────────────────────────────────────────────────────────────────

def test_stockage(db):
    assert db.get_second_libelle(REF) == db.get_second_libelle("INCONNUE") == ""
    assert db.set_second_libelle([REF], "  Manchette   de porte ")
    assert db.get_second_libelle(REF) == "Manchette de porte"
    assert db.get_descriptions([REF]) == {REF: "Joint de hublot"}
    assert db.set_second_libelle([REF], "") and db.get_second_libelle(REF) == ""
    assert db.conn.execute("SELECT second_libelle FROM pieces WHERE ref_piece = ?",
                           [REF]).fetchone() == (None,)


def test_migration_d_une_base_existante(tmp_path, db):
    """Base d'avant : colonne ajoutée, pièces intactes ; rejouable."""
    chemin = str(tmp_path / 'ancienne.db')
    DatabaseManager(chemin).conn.close()
    c = sqlite3.connect(chemin)
    c.execute("ALTER TABLE pieces DROP COLUMN second_libelle")
    c.execute("INSERT INTO pieces (ref_piece, description) VALUES ('P', 'Pompe')")
    c.commit()
    c.close()
    for _ in range(2):
        base = DatabaseManager(chemin)
        assert base.get_second_libelle('P') == "" and base.get_descriptions(['P']) == {'P': 'Pompe'}
        base.conn.close()


def test_suit_la_piece_renommee(db):
    db.set_second_libelle([REF], "Manchette")
    assert db.rename_piece_catalog(REF, "NOUVELLE", "Joint de hublot")
    assert db.get_second_libelle("NOUVELLE") == "Manchette"


# ─── Proposition ────────────────────────────────────────────────────────────

def test_proposition(fenetre, db):
    seo = fenetre.seo_service
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Manchette"          # la table
    db.set_second_libelle(["AUTRE"], "Soufflet de porte")
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Manchette"  # autre appareil
    db.conn.execute("INSERT INTO piece_associations (piece_id, appareil_id) "
                    "SELECT id, 1 FROM pieces WHERE ref_piece = 'AUTRE'")
    db.conn.commit()
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Soufflet de porte"  # même appareil
    assert seo.proposer_second_libelle(REF, "") == ""
    assert db.get_second_libelle(REF) == ""                                # jamais écrit d'office


def test_donnee_technique_jamais_reprise(fenetre, db):
    """Le code d'une autre pièce ne sort pas de sa fiche (cas S13FAA2768EZ)."""
    db.conn.execute("INSERT INTO piece_associations (piece_id, appareil_id) "
                    "SELECT id, 1 FROM pieces WHERE ref_piece = 'AUTRE'")
    db.conn.execute("INSERT INTO pieces (ref_piece, description) VALUES ('TROIS', 'Joint de hublot')")
    db.conn.execute("INSERT INTO piece_associations (piece_id, appareil_id) "
                    "SELECT id, 1 FROM pieces WHERE ref_piece = 'TROIS'")
    db.conn.commit()
    seo = fenetre.seo_service
    db.set_second_libelle(["AUTRE"], "Joint de hublot MR359- HT")
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Manchette"          # la table
    db.set_second_libelle(["TROIS"], "Soufflet de porte")
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Soufflet de porte"  # le suivant
    assert db.get_second_libelle("AUTRE") == "Joint de hublot MR359- HT"               # gardé


@pytest.mark.parametrize("libelle, autre, attendu", [
    ("Boitier de commande", "Boitier de commande MR359- HT S11C11SR52D65 SF FS", True),
    ("Résistance de chaleur tournante", "Résistance circulaire 1600W", True),
    ("Boitier de commande", "Boitier de pilotage HT", True),
    ("Résistance 1600W", "Élément chauffant 2000W", True),
    ("Résistance 1600W", "Élément chauffant 1600w", False),
    ("Joint de hublot", "Manchette", False),
    ("Joint de hublot", "MANCHETTE", False),
    ("Joint de hublot", "MANCHETTE 60", True),
    ("Pompe de vidange", "Pompe de relevage", False),
    ("Bandeau équipé", "Bandeau de commande", False),
])
def test_ajoute_donnee_technique(libelle, autre, attendu):
    assert ajoute_donnee_technique(libelle, autre) is attendu


# ─── Répartition ────────────────────────────────────────────────────────────

def _textes(f):
    titre = f.titre_produit_service.contexte(interactif=False)
    fiche = f.fiche_produit_service.contexte(interactif=False)
    donnees = titre['donnees']
    return {'nom': f.titre_produit_service.rendre(titre, None)['html'],
            'description': f.fiche_produit_service.rendre(fiche, None)['html'],
            'meta_title': f.seo_service.calculer_meta_title(donnees)['title'],
            'meta_description': f.seo_service.calculer_meta_description(donnees)['description']}


def test_variation_automatique(fenetre, db):
    """Rien de saisi : la fiche varie toute seule, sans rien écrire en base."""
    textes = _textes(fenetre)
    assert "joint de hublot" in textes['nom'].lower()
    assert "joint de hublot" in textes['meta_title'].lower()
    for cle in ('description', 'meta_description'):
        assert "manchette" in textes[cle].lower() and "joint de hublot" not in textes[cle].lower()
    assert db.get_second_libelle(REF) == ""


def _sans_synonyme(fenetre):
    config = fenetre.export_config_service.get_config()
    config['noms_pieces'] = {"noms": []}
    fenetre.export_config_service.save_config(config)


def test_repartition(fenetre, db):
    _sans_synonyme(fenetre)
    avant = _textes(fenetre)
    for cle, texte in avant.items():
        assert "joint de hublot" in texte.lower(), cle
    db.set_second_libelle([REF], "Manchette de porte")
    apres = _textes(fenetre)
    assert apres['nom'] == avant['nom'] and apres['meta_title'] == avant['meta_title']
    for cle in ('description', 'meta_description'):
        assert "manchette de porte" in apres[cle].lower()
        assert "joint de hublot" not in apres[cle].lower()
    # Le reste de la description ne bouge pas
    assert apres['description'].replace("Manchette de porte", "Joint de hublot") == avant['description']
    db.set_second_libelle([REF], "")
    assert _textes(fenetre) == avant


def test_meme_libelle_saisi_pour_ne_rien_varier(fenetre, db):
    db.set_second_libelle([REF], "Joint de hublot")
    assert "manchette" not in _textes(fenetre)['description'].lower()


def test_ancienne_reference_prend_celui_de_la_courante(fenetre, db):
    db.conn.execute("INSERT INTO pieces (ref_piece, description) VALUES ('VIEILLE', 'Joint')")
    db.conn.commit()
    db.add_supersession('VIEILLE', REF)
    db.set_second_libelle(['VIEILLE'], "Faux")
    db.set_second_libelle([REF], "Manchette")
    fenetre.search_input = SimpleNamespace(text=lambda: 'VIEILLE')
    donnees = fenetre.titre_produit_service.contexte(interactif=False)['donnees']
    assert donnees['reference'] == REF and donnees['second_libelle'] == "Manchette"


def test_reprise_du_site_sans_faux_doute(db):
    from src.utils.rapprochement_fiche.acces_base import AccesBaseLecture
    db.set_second_libelle([REF], "Manchette")
    acces = AccesBaseLecture(db.conn)
    assert acces.libelle(REF) == "Joint de hublot" and acces.second_libelle(REF) == "Manchette"
    assert acces.second_libelle("INCONNUE") == ""


# ─── Fenêtre Fiche 1001pieces ───────────────────────────────────────────────

@pytest.fixture
def fiche(fenetre, monkeypatch):
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr(agora_fiche, 'BaseAgora', lambda: SimpleNamespace(fiche=lambda ref: {'code': 'X1'}))
    d = agora_fiche.ouvrir_fiche_site(fenetre)
    yield d
    d.close()
    d.deleteLater()


def _h_description(d):
    return re.sub(r"<[^>]+>", " ", d.fiche.description).lower()


def test_fiche_deja_variee_a_l_ouverture(fiche, fenetre, db):
    assert "joint de hublot" in fiche.champ_nom.text().lower()
    assert "joint de hublot" in fiche.champ_meta_title.text().lower()
    assert "manchette" in _h_description(fiche) and "joint de hublot" not in _h_description(fiche)
    assert "manchette" in fiche.champ_meta_description.text().lower()
    assert fiche.champ_second_libelle.text() == ""
    assert "Manchette" in fiche.champ_second_libelle.placeholderText()
    fiche._relever()
    assert db.get_second_libelle(REF) == "" and not fenetre.historique      # rien d'écrit


def test_fiche_suit_la_frappe(fiche, fenetre, db):
    nom, title = fiche.champ_nom.text(), fiche.champ_meta_title.text()
    fiche.champ_second_libelle.setText("Soufflet de porte")
    assert attendre_que(lambda: "soufflet de porte" in _h_description(fiche), 5000)
    assert "soufflet de porte" in fiche.champ_meta_description.text().lower()
    assert (fiche.champ_nom.text(), fiche.champ_meta_title.text()) == (nom, title)
    assert db.get_second_libelle(REF) == ""                         # écrit à la sortie du champ
    fiche.champ_second_libelle.editingFinished.emit()
    assert db.get_second_libelle(REF) == "Soufflet de porte"
    assert "2ᵉ libellé: '(vide)' → 'Soufflet de porte'" in fenetre.historique[-1]
    # Vidé : retour à la variante automatique, pris sans quitter le champ
    fiche.champ_second_libelle.setText("")
    assert "manchette" in fiche._relever().description.lower()
    assert db.get_second_libelle(REF) == ""


def test_fiche_second_libelle_replie(fiche, db):
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    ligne = fiche.ligne_second_libelle
    fiche.show()
    fiche.activateWindow()
    QTest.qWaitForWindowActive(fiche)
    hauteur = ligne.height()
    assert not ligne.champ.isVisible()
    assert ligne.bouton.text().strip() == "2ᵉ libellé : Manchette  (automatique)"
    # Entrée enregistre et replie
    ligne.bouton.click()
    assert ligne.champ.isVisible() and ligne.champ.hasFocus() and ligne.height() == hauteur
    QTest.keyClicks(ligne.champ, "Soufflet")
    QTest.keyClick(ligne.champ, Qt.Key_Return)
    assert not ligne.champ.isVisible() and ligne.bouton.text().strip() == "2ᵉ libellé : Soufflet"
    assert db.get_second_libelle(REF) == "Soufflet" and fiche.isVisible()
    # Quitter le champ aussi
    ligne.bouton.click()
    QTest.keyClicks(ligne.champ, "Joint")
    fiche.champ_nom.setFocus()
    assert not ligne.champ.isVisible() and db.get_second_libelle(REF) == "Joint"
    # Un changement d'application enregistre, mais laisse le champ ouvert
    ligne.bouton.click()
    ligne.champ.editingFinished.emit()
    assert ligne.champ.isVisible()


def test_fiche_textes_retouches_gardes(fiche, db):
    fiche._prendre_retouche("<p>À la main</p>")
    fiche.champ_meta_description.setText("Ma méta")
    fiche.champ_second_libelle.setText("Soufflet")
    fiche._appliquer_second_libelle()
    assert fiche.fiche.description == "<p>À la main</p>"
    assert fiche.champ_meta_description.text() == "Ma méta"
    assert "la description et la méta description" in fiche.etat.text()
    assert "Soufflet" in fiche._description_gabarit                  # « Revenir au gabarit » est à jour
    assert db.get_second_libelle(REF) == "Soufflet"


# ─── Modifier la pièce ──────────────────────────────────────────────────────

def test_modifier_la_piece(qapp):
    from src.ui.pieces_manager import PieceEditDialog
    d = PieceEditDialog(None, REF, "Joint de hublot", second_libelle="",
                        proposer_second=lambda lib: "Manchette" if lib == "Joint de hublot" else "")
    assert d.second_libelle() == "" and "Manchette" in d.proposition_second.text()
    d.proposition_second.utiliser()
    assert d.second_libelle() == "Manchette"
    assert d.get_values() == (REF, "Joint de hublot", False)
    d.second_input.clear()
    d.desc_input.setText("Pompe")
    d._maj_proposition()
    assert d.proposition_second.text() == ""
    d.deleteLater()


def test_modifier_la_piece_enregistre_et_propage(fenetre, db, monkeypatch):
    from src.ui import pieces_manager
    db.add_equivalence(REF, "AUTRE")
    boites = []
    monkeypatch.setattr(pieces_manager.PieceEditDialog, 'show', lambda self: boites.append(self))
    faux = QWidget(fenetre)
    faux.db_manager = db
    faux._load_pieces_data = lambda: None

    def modifier(second, propager):
        pieces_manager.PiecesManagerWindow._do_edit_piece(faux, REF, "Joint de hublot")
        boites[-1].second_input.setText(second)
        boites[-1].propagate_checkbox.setChecked(propager)
        boites[-1].accept()
    modifier("Manchette", False)
    assert (db.get_second_libelle(REF), db.get_second_libelle("AUTRE")) == ("Manchette", "")
    assert "2ᵉ libellé" in fenetre.historique[-1]
    modifier("Manchette", True)
    assert db.get_second_libelle("AUTRE") == "Manchette"
    modifier("", True)                                   # vide : n'efface que la pièce
    assert (db.get_second_libelle(REF), db.get_second_libelle("AUTRE")) == ("", "Manchette")


# ─── Import ─────────────────────────────────────────────────────────────────

def _import(fenetre, monkeypatch, fichiers):
    from src.core.import_manager import ImportConfiguration, ImportManager, ImportType
    from src.ui.fenetre_import import ImportDialog
    im = ImportManager(fenetre.db_manager)
    lot = len(fichiers) > 1
    d = ImportDialog(import_config=ImportConfiguration(
        files=fichiers, import_type=ImportType.MULTI_FILE if lot else ImportType.SINGLE_FILE),
        import_manager=im)
    d.show()
    if not d._data_loaded:
        d._populate_data()
        d._data_loaded = True
    return im, d


def _collage(chemin, ref):
    from src.core.import_manager import FileType, ImportFile
    return ImportFile(path=chemin, type=FileType.CLIPBOARD, suggested_reference=ref,
                      data=[["WAE1", "WAE1"], ["WAE2", "WAE2"]])


def test_import_une_source(fenetre, db, monkeypatch):
    db.set_second_libelle([REF], "Manchette")
    im, d = _import(fenetre, monkeypatch, [_collage("presse-papiers", "")])
    panneau = d._piece_principale
    second = panneau.second_libelle
    assert second.isHidden() and second.bouton.text().strip() == "2ᵉ libellé"       # repliée
    second.bouton.click()
    assert second.isVisible()
    second.bouton.click()
    assert second.isHidden()
    panneau.champ_ref.setText(REF)                       # déjà en base : montré, replié
    assert second.bouton.text().strip() == "2ᵉ libellé : Manchette" and second.valeur() is None
    panneau.champ_ref.setText("NEUVE")
    assert second.texte() == ""
    panneau.champ_libelle.setText("Pompe")
    second.champ.setText("Pompe d'évacuation")
    autre = d._ajouter_piece(REF)
    assert autre.second_libelle.texte() == "Manchette"
    d._validate_and_accept()
    assert d.result_config.seconds_libelles == {"NEUVE": "Pompe d'évacuation"}      # REF intacte
    im._run_import_files(d.result_config, dry_run=True)
    assert db.get_second_libelle("NEUVE") == ""
    im._run_import_files(d.result_config)
    assert db.get_descriptions(["NEUVE"]) == {"NEUVE": "Pompe"}
    assert db.get_second_libelle("NEUVE") == "Pompe d'évacuation"
    assert db.get_second_libelle(REF) == "Manchette"
    d.deleteLater()


def test_import_plusieurs_fichiers(fenetre, db, monkeypatch):
    from PyQt5.QtTest import QTest
    db.set_second_libelle([REF], "Manchette")
    im, d = _import(fenetre, monkeypatch, [_collage("a", "NEUVE"), _collage("b", REF)])
    un, deux = (champ for _, champ in d._champs_seconds)
    assert un.isHidden() and deux.isHidden() and d.common_second_libelle.isHidden()
    # Réf. commune déjà en base : son 2ᵉ libellé n'est pas recopié sur les cartes
    d.common_ref_input.setText(REF)
    assert d.common_second_libelle.texte() == "Manchette" and un.texte() == ""
    d.common_ref_input.setText("")
    d.common_second_libelle.ouvrir()
    QTest.keyClicks(d.common_second_libelle.champ, "Lot")
    assert (un.texte(), deux.texte()) == ("Lot", "Lot")
    d.common_second_libelle.champ.selectAll()
    QTest.keyClick(d.common_second_libelle.champ, 0x01000003)
    assert (un.texte(), deux.texte()) == ("", "Manchette")          # vidé : chacune le sien
    un.champ.setText("Durite")
    d._validate_and_accept()
    config = d.result_config
    if config is None:                                              # avertissement affiché
        from src.core.import_manager import ImportConfiguration
        config = ImportConfiguration(files=d.import_config.files, import_type=d.import_config.import_type)
        d._collecter_references_et_libelles(config)
        d._collecter_seconds_libelles(config)
    assert config.seconds_libelles == {"NEUVE": "Durite"}
    d.deleteLater()


def test_reprise_reconnait_la_variante(db):
    """H2 « Manchette » relu sur le site pour un libellé « Joint de hublot »."""
    from src.utils.noms_pieces import NomsPieces
    from src.utils.rapprochement_fiche import charger_configuration
    assert charger_configuration().noms_pieces is None
    assert NomsPieces().est_variante("Joint de hublot", "Manchette")
