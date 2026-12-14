"""EveryParts côté fenêtres : après la création d'une fiche en production, file
d'attente et CSV des seules lignes restantes ; fenêtre « Compatibilités EveryParts »
(référentiel, file, envoi dans un thread). Faux site, faux client : aucun appel réseau."""

import time
from datetime import datetime, timedelta

import pytest

from src.utils.agora.fiche import FicheSite
from src.utils.everyparts.base import BaseEveryParts
from src.utils.prestashop.site import Referentiels

EXPORT = """id_modele;id_type;type;id_constructeur;constructeur;reference;nom;actif
101;4;Lave-linge;3;Whirlpool;AWO/D 7012;AWO/D 7012 - AWOD7012;1
102;4;Lave-linge;3;Whirlpool;857049110010;857049110010 - FL 5064;1
"""
LIGNES = [('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012', '', 'C00866459'),
          ('Lave-linge', 'Whirlpool', 'INCONNU', 'X', '', 'C00866459')]


@pytest.fixture
def base_ep(tmp_path, monkeypatch):
    chemin = str(tmp_path / 'everyparts.db')
    monkeypatch.setattr('src.utils.everyparts.base.chemin_par_defaut', lambda: chemin)
    b = BaseEveryParts(chemin)
    export = tmp_path / 'modeles.csv'
    export.write_text(EXPORT, encoding='utf-8')
    b.charger_export(str(export))
    return b


class _Client:
    environnement = 'production'
    url = 'https://www.1001pieces.com'


class _Site:
    client = _Client()


class _Historique:
    def __init__(self):
        self.entrees = []

    def add_to_history(self, texte, lien=None, liens=None, type_action=None):
        self.entrees.append(texte)


class _Export:
    def __init__(self, lignes):
        self.lignes, self.csv, self.csv_complet = lignes, [], []

    def donnees_recherche(self, recherche):
        return list(self.lignes)

    def exporter_csv_lignes(self, data, code, id_produit=None):
        self.csv.append((list(data), code, id_produit))
        return True

    def exporter_csv_fiche(self, recherche, code, id_produit=None):
        from src.services.export_manager import CSV_FICHE_GENERE
        self.csv_complet.append((recherche, code, id_produit))
        return CSV_FICHE_GENERE


def _fiche_dialogue(monkeypatch, lignes):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: '')
    fenetre = QWidget()
    fenetre.user_interaction_service = _Historique()
    fenetre.export_manager = _Export(lignes)
    fiche = FicheSite(code='SCS866459', nom='Relais', libelle='Relais', reference='C00866459',
                      prix_ttc=29.6, categorie='Relais - Lave-linge', fabricant='', description='<p>x</p>')
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, recherche='C00866459', site=_Site())
    d._garde = fenetre
    d.show()
    d._site_lu((Referentiels(categories={'Relais - Lave-linge': 157}, fabricants={}, types_piece={}), []), '')
    return d


def test_creation_en_production_file_et_csv_restant(qapp, base_ep, monkeypatch):
    d = _fiche_dialogue(monkeypatch, LIGNES)
    d._cree(d._relever(), (20900, ''), '')
    fenetre = d._garde
    assert base_ep.en_attente([20900]) == [(20900, 101)]
    [(data, code, ident)] = fenetre.export_manager.csv
    assert [l[2] for l in data] == ['INCONNU'] and (code, ident) == ('SCS866459', 20900)
    assert fenetre.export_manager.csv_complet == []
    texte = fenetre.user_interaction_service.entrees[-1]
    # Carte d'historique : lignes à étiquette « EveryParts » (API, puis CSV et sa raison)
    assert ("EveryParts\t1 compatibilité rapprochée · 1 nouvelle en file d'attente\n"
            "EveryParts\t1 ligne pour le CSV : absente d'EveryParts\n") in texte
    assert texte.endswith("Fichier CSV everyparts généré")
    assert not d.isVisible()


def test_tout_rapproche_pas_de_csv(qapp, base_ep, monkeypatch):
    d = _fiche_dialogue(monkeypatch, LIGNES[:1])
    d._cree(d._relever(), (20901, ''), '')
    fenetre = d._garde
    assert fenetre.export_manager.csv == [] and fenetre.export_manager.csv_complet == []
    texte = fenetre.user_interaction_service.entrees[-1]
    assert "1 nouvelle en file d'attente" in texte and "CSV" not in texte
    assert not d.isVisible()


def test_sans_referentiel_csv_complet(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr('src.utils.everyparts.base.chemin_par_defaut', lambda: str(tmp_path / 'absent.db'))
    d = _fiche_dialogue(monkeypatch, LIGNES)
    d._cree(d._relever(), (20902, ''), '')
    assert d._garde.export_manager.csv_complet == [('C00866459', 'SCS866459', 20902)]
    assert not (tmp_path / 'absent.db').exists()


# --- Fenêtre « Compatibilités EveryParts » -----------------------------------------------
class _FauxClient:
    def __init__(self):
        self.envois, self.synchros = [], []

    def forcer_synchro(self, ident):
        self.synchros.append(ident)

    def produits_absents(self, ids):
        return []

    def envoyer_compats(self, paires):
        self.envois.append(list(paires))
        return 202, ''


def _attendre(qapp, dialogue, delai=10):
    fin = time.time() + delai
    while dialogue._occupe and time.time() < fin:
        qapp.processEvents()
        time.sleep(0.01)
    assert not dialogue._occupe


def test_fenetre_envoi_de_la_file(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog
    monkeypatch.setattr(everyparts_dialog, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _FauxClient()
    monkeypatch.setattr(everyparts_dialog, 'client_compte', lambda base: client)
    base_ep.ajouter(1, 'HIER', [101, 102], maintenant=datetime.now() - timedelta(days=1))
    base_ep.ajouter(2, 'AUJOURDHUI', [101])
    d = everyparts_dialog.EveryPartsDialog(None, base=base_ep)
    d.show()
    assert d.table.rowCount() == 2 and "<b>2</b> modèles" in d.texte_referentiel.text()
    assert d.bouton_envoyer.text() == "Envoyer la file (2)" and d.bouton_envoyer.isEnabled()
    assert "1 produit ajouté depuis minuit" in d.etat.text()
    d.envoyer(forcer=False)
    _attendre(qapp, d)
    assert client.envois == [[(1, 101), (1, 102)]] and client.synchros == []
    assert "2 compatibilités envoyées pour 1 produit" in d.etat.text()
    ligne = next(i for i, p in enumerate(d.produits) if p['id_product'] == 2)
    d.table.selectRow(ligne)
    assert d.bouton_forcer.isEnabled()
    d.envoyer(forcer=True)
    _attendre(qapp, d)
    assert client.synchros == [2] and client.envois[-1] == [(2, 101)]
    d.close()


def test_fenetre_sans_jeton(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog
    from src.utils.everyparts.client import ConfigAbsente

    def absente():
        raise ConfigAbsente("x")
    monkeypatch.setattr(everyparts_dialog, 'lire_config', absente)
    base_ep.ajouter(1, 'HIER', [101], maintenant=datetime.now() - timedelta(days=1))
    d = everyparts_dialog.EveryPartsDialog(None, base=base_ep)
    assert "jeton absent" in d.texte_quota.text() and not d.bouton_envoyer.isEnabled()
    d.close()


# --- Référentiel par l'API depuis la fenêtre ------------------------------------------------
class _ClientModeles(_FauxClient):
    def __init__(self, modeles):
        super().__init__()
        self.liste, self.pages = modeles, []

    def modeles(self, offset, limit):
        self.pages.append((offset, limit))
        return self.liste[offset:offset + limit], len(self.liste)

    def types(self):
        return {4: 'Lave-linge'}

    def constructeurs(self):
        return {3: 'Whirlpool'}


def _m(ps_id, ref, com):
    return {'ps_id': ps_id, 'type_id': 4, 'manufacturer_id': 3, 'reference': ref,
            'commercial_reference': com, 'name': f"{ref} - {com}", 'active': 1, 'deleted_at': None}


def test_fenetre_chargement_complet_puis_mise_a_jour(qapp, tmp_path, monkeypatch):
    from src.ui import everyparts_dialog
    import src.utils.everyparts.referentiel as ref
    monkeypatch.setattr(ref, 'TAILLE_PAGE', 2)
    monkeypatch.setattr(everyparts_dialog, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    base = BaseEveryParts(str(tmp_path / 'vide.db'))
    client = _ClientModeles([_m(i, f'R{i}', f'C{i}') for i in (5, 3, 9)])
    monkeypatch.setattr(everyparts_dialog, 'client_compte', lambda b: client)
    d = everyparts_dialog.EveryPartsDialog(None, base=base)
    d.show()
    assert "Référentiel vide" in d.texte_referentiel.text() and not d.bouton_maj.isEnabled()
    d.chargement_complet()                                   # 1er clic : le coût
    assert d.bouton_complet.text().startswith("Confirmer") and base.nb_modeles() == 0
    d.chargement_complet()                                   # 2e clic : c'est parti
    fin = time.time() + 10
    while everyparts_dialog._CHARGEMENT['tache'] is not None and time.time() < fin:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert base.nb_modeles() == 3 and "chargés depuis l'API EveryParts" in d.texte_referentiel.text()
    assert "référentiel rechargé" in d.etat.text() and d.bouton_maj.isEnabled()
    client.liste.append(_m(11, 'R11', 'C11'))
    d.mettre_a_jour()
    _attendre(qapp, d)
    assert base.nb_modeles() == 4 and "référentiel mis à jour" in d.etat.text()
    d.close()


def test_fenetre_rouverte_pendant_un_chargement(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog
    monkeypatch.setattr(everyparts_dialog, 'lire_config', lambda: ('https://ep.test', 'J', 500))

    tache = everyparts_dialog._Tache(lambda avancer: time.sleep(0.3))
    monkeypatch.setitem(everyparts_dialog._CHARGEMENT, 'tache', tache)
    monkeypatch.setitem(everyparts_dialog._CHARGEMENT, 'dernier', (5, 10, "Modèles 6 à 7 sur 10…"))
    d = everyparts_dialog.EveryPartsDialog(None, base=base_ep)
    assert d.bouton_arreter.isVisibleTo(d) and not d.bouton_complet.isVisibleTo(d)
    assert "Modèles 6 à 7" in d.etat.text() and not d.bouton_envoyer.isEnabled()
    d.close()


def test_fenetre_attente_visible_pendant_un_lot(qapp, base_ep, monkeypatch):
    """Pendant l'appel (lent), la barre avance et le temps écoulé s'affiche."""
    from src.ui import everyparts_dialog
    monkeypatch.setattr(everyparts_dialog, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    monkeypatch.setattr(everyparts_dialog, 'attente_estimee', lambda n: 0.5)
    vus = []

    class _Lent(_FauxClient):
        def envoyer_compats(self, paires):
            fin = time.time() + 1.5
            while time.time() < fin:
                time.sleep(0.05)
            return super().envoyer_compats(paires)

    client = _Lent()
    monkeypatch.setattr(everyparts_dialog, 'client_compte', lambda base: client)
    base_ep.ajouter(1, 'HIER', range(101, 121), maintenant=datetime.now() - timedelta(days=1))
    d = everyparts_dialog.EveryPartsDialog(None, base=base_ep)
    d.show()
    d.envoyer(forcer=False)
    fin = time.time() + 10
    while d._occupe and time.time() < fin:
        qapp.processEvents()
        if d._lot is not None:
            vus.append((d.barre.value(), d.etat.text()))
        time.sleep(0.02)
    assert not d._occupe
    assert any("Envoi de 20 compatibilités :" in t and "patience" in t for _, t in vus)
    assert max(v for v, _ in vus) >= 10                   # la barre a bougé pendant l'appel
    assert d._lot is None and not d._minuterie.isActive()
    assert "20 compatibilités envoyées" in d.etat.text()
    d.close()
