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
from src.utils.qt_imports import QWidget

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
    assert seo.proposer_second_libelle(REF, "Joint de hublot") == "Soufflet de porte"  # déjà validé
    assert seo.proposer_second_libelle(REF, "") == ""
    assert db.get_second_libelle(REF) == ""                                # jamais écrit d'office


# ─── Répartition ────────────────────────────────────────────────────────────

def _textes(f):
    titre = f.titre_produit_service.contexte(interactif=False)
    fiche = f.fiche_produit_service.contexte(interactif=False)
    donnees = titre['donnees']
    return {'nom': f.titre_produit_service.rendre(titre, None)['html'],
            'description': f.fiche_produit_service.rendre(fiche, None)['html'],
            'meta_title': f.seo_service.calculer_meta_title(donnees)['title'],
            'meta_description': f.seo_service.calculer_meta_description(donnees)['description']}


def test_repartition(fenetre, db):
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


def test_fiche_utiliser_la_proposition(fiche, fenetre, db):
    nom, title = fiche.champ_nom.text(), fiche.champ_meta_title.text()
    assert fiche.champ_second_libelle.text() == ""                  # proposé, pas appliqué
    assert "« Manchette »" in fiche.proposition_second.text()
    assert "joint de hublot" in _h_description(fiche)
    fiche.proposition_second.linkActivated.emit('utiliser')
    assert db.get_second_libelle(REF) == "Manchette"
    assert "manchette" in _h_description(fiche) and "joint de hublot" not in _h_description(fiche)
    assert "manchette" in fiche.champ_meta_description.text().lower()
    assert (fiche.champ_nom.text(), fiche.champ_meta_title.text()) == (nom, title)
    assert fiche.proposition_second.text() == ""
    assert "2ᵉ libellé: '(vide)' → 'Manchette'" in fenetre.historique[-1]
    # Vidé : retour au libellé partout
    fiche.champ_second_libelle.setText("")
    assert "joint de hublot" in fiche._relever().description.lower()   # pris sans quitter le champ
    assert db.get_second_libelle(REF) == ""


def test_fiche_textes_retouches_gardes(fiche, db):
    fiche._prendre_retouche("<p>À la main</p>")
    fiche.champ_meta_description.setText("Ma méta")
    fiche.champ_second_libelle.setText("Manchette")
    fiche._appliquer_second_libelle()
    assert fiche.fiche.description == "<p>À la main</p>"
    assert fiche.champ_meta_description.text() == "Ma méta"
    assert "la description et la méta description" in fiche.etat.text()
    assert "Manchette" in fiche._description_gabarit                 # « Revenir au gabarit » est à jour
    assert db.get_second_libelle(REF) == "Manchette"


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
