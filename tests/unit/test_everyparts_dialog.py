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
    assert [p['libelle'] for p in base_ep.produits_en_file()] == ['Relais']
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
    from src.ui import everyparts_dialog as ed
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _FauxClient()
    monkeypatch.setattr(ed, 'client_compte', lambda base: client)
    base_ep.ajouter(1, 'HIER', [101, 102], maintenant=datetime.now() - timedelta(days=1), libelle='Relais')
    base_ep.ajouter(2, 'AUJOURDHUI', [101])
    d = ed.EveryPartsDialog(None, base=base_ep)
    d.show()
    # À l'ouverture : l'onglet des fiches prêtes, la fiche d'hier choisie et détaillée
    assert d.onglet == ed.PRETS and d.tuiles[ed.PRETS].isChecked()
    assert d.table.rowCount() == 1 and d.table.item(0, 0).text() == 'HIER'
    assert d.table.item(0, 1).text() == 'Relais' and d.table.item(0, 4).text() == 'Prête'
    assert d.tuiles[ed.PRETS].chiffre.text() == '2' and d.tuiles[ed.NUIT].chiffre.text() == '1'
    assert d.detail_titre.text() == 'Relais' and d.nb_marques.text() == '1 marque'
    assert "<b>2</b> modèles" in d.texte_referentiel.text()
    assert d.bouton_envoyer.text() == "Envoyer 2 compatibilités" and d.bouton_envoyer.isEnabled()
    assert "1 fiche demain" in d.resume.text()
    assert not d.bouton_forcer.isVisibleTo(d) and d.bouton_retirer.isVisibleTo(d)
    d.envoyer(forcer=False)
    _attendre(qapp, d)
    assert client.envois == [[(1, 101), (1, 102)]] and client.synchros == []
    assert "2 compatibilités envoyées pour 1 produit" in d.etat.text()
    # Fiche du jour : onglet « cette nuit », synchro forcée depuis son détail
    assert d.tuiles[ed.PRETS].chiffre.text() == '0'
    d.choisir_onglet(ed.NUIT)
    assert d.table.rowCount() == 1 and d.table.item(0, 4).text() == 'Demain matin'
    assert d.bouton_forcer.isVisibleTo(d) and d.bouton_forcer.isEnabled()
    assert "Rien ne peut partir avant l'import de cette nuit" in d.resume.text()
    assert not d.bouton_envoyer.isEnabled()
    d.envoyer(forcer=True)
    _attendre(qapp, d)
    assert client.synchros == [2] and client.envois[-1] == [(2, 101)]
    d.choisir_onglet(ed.ENVOYEES)
    assert sorted(d.table.item(i, 0).text() for i in range(d.table.rowCount())) == ['AUJOURDHUI', 'HIER']
    d.choisir_onglet(ed.PRETS)
    assert d.pile_liste.currentIndex() == 1 and "Rien n'attend" in d.vide.text()
    d.close()


class _RefusClient(_FauxClient):
    """EveryParts refuse le modèle 102 (supprimé chez lui), accepte le reste."""

    def envoyer_compats(self, paires):
        from src.utils.everyparts.client import ErreurEveryParts
        if any(m == 102 for _, m in paires):
            self.envois.append(list(paires))
            raise ErreurEveryParts("HTTP 400", code=400,
                                   details="Process aborted: No modele found matching modele_id: 102")
        return super().envoyer_compats(paires)


def test_fenetre_modele_refuse_part_dans_le_csv(qapp, base_ep, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import everyparts_dialog as ed
    from src.utils.everyparts.envoi import mettre_en_file
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _RefusClient()
    monkeypatch.setattr(ed, 'client_compte', lambda base: client)
    lignes = [('Lave-linge', 'Whirlpool', 'AWO/D 7012', 'AWOD7012', '', 'C1'),
              ('Lave-linge', 'Whirlpool', '857049110010', 'FL 5064', '', 'C1')]
    mettre_en_file(base_ep, lignes, 30, 'SCS30', maintenant=datetime.now() - timedelta(days=1), libelle='Joint')
    fenetre = QWidget()
    fenetre.user_interaction_service = _Historique()
    fenetre.export_manager = _Export([])
    d = ed.EveryPartsDialog(fenetre, base=base_ep)
    d.show()
    d.envoyer(forcer=False)
    _attendre(qapp, d)
    # Comme à la création d'une fiche : l'appareil refusé part dans le CSV EveryParts
    [(data, code, ident)] = fenetre.export_manager.csv
    assert [l[2] for l in data] == ['857049110010'] and (code, ident) == ('SCS30', 30)
    assert "1 appareil refusé dans le CSV EveryParts" in d.etat.text()
    assert any("mis dans le CSV pour SCS30" in e for e in fenetre.user_interaction_service.entrees)
    d.choisir_onglet(ed.REFUS)
    assert d.table.item(0, 4).text() == 'CSV généré' and not d.bouton_csv.isEnabled()
    assert "Appareils mis dans le CSV EveryParts" in d.detail_etat.text()
    assert "n° 102" in d.detail_etat.text() and d.nb_marques.text() == '1 marque'
    # Rien en double : un second passage ne refait pas de CSV
    assert d.generer_csv(base_ep.produits_en_file()) == 0 and len(fenetre.export_manager.csv) == 1
    d.close()
    fenetre.close()


def test_fenetre_csv_genere_a_la_main(qapp, base_ep, monkeypatch):
    """Refus d'un envoi passé sans CSV (export absent à ce moment-là) : bouton « Générer le CSV »."""
    from PyQt5.QtWidgets import QWidget
    from src.ui import everyparts_dialog as ed
    from src.utils.everyparts.base import MODELE_INCONNU
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    base_ep.ajouter(31, 'SCS31', [102], lignes={102: ('Lave-linge', 'Whirlpool', '857049110010', 'FL 5064', '', 'C')})
    base_ep.marquer([(31, 102)], MODELE_INCONNU, "modèle n° 102 inconnu d'EveryParts")
    fenetre = QWidget()
    fenetre.user_interaction_service = _Historique()
    fenetre.export_manager = _Export([])
    d = ed.EveryPartsDialog(fenetre, base=base_ep)
    assert d.onglet == ed.REFUS and d.table.item(0, 4).text() == 'CSV à générer'
    assert "CSV à générer" in d.tuiles[ed.REFUS].sous.text()
    assert d.bouton_csv.isEnabled()
    d.generer_csv()
    assert len(fenetre.export_manager.csv) == 1 and d.table.item(0, 4).text() == 'CSV généré'
    d.close()
    fenetre.close()


def test_fenetre_marquer_comme_confirmee(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog as ed
    from src.utils.everyparts.base import ENVOYEE
    from src.utils.everyparts.envoi import NOTE_COUPEE
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    base_ep.ajouter(40, 'COUPE', [101, 102])
    base_ep.marquer([(40, 101), (40, 102)], ENVOYEE, NOTE_COUPEE)
    d = ed.EveryPartsDialog(None, base=base_ep)
    d.show()
    assert d.onglet == ed.ENVOYEES and d.table.item(0, 4).text() == 'À confirmer'
    assert "2 à confirmer" in d.tuiles[ed.ENVOYEES].sous.text()
    assert "<b>À confirmer</b>" in d.detail_etat.text() and d.bouton_confirmer.isEnabled()
    d.confirmer()
    assert d.table.item(0, 4).text() == 'Envoyée' and not d.bouton_confirmer.isEnabled()
    assert "2 compatibilités confirmées" in d.etat.text()
    d.close()


def test_fenetre_liste_complete_filtree(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog as ed
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    base_ep.ajouter(50, 'L', [101, 102], maintenant=datetime.now() - timedelta(days=1))
    d = ed.EveryPartsDialog(None, base=base_ep)
    d.show()
    d.champ_modele.setText('fl 5064')
    d.liste_complete()
    [liste] = d._listes
    assert liste.modele.rowCount() == 2 and liste.proxy.rowCount() == 1
    assert liste.proxy.index(0, 2).data() == '857049110010' and liste.proxy.index(0, 5).data() == 'En attente'
    liste.filtre.clear()
    assert liste.proxy.rowCount() == 2 and liste.compte.text() == '2 modèles'
    liste.close()
    d.close()


def test_gros_envoi_signale(qapp, base_ep, monkeypatch):
    from src.ui import everyparts_dialog as ed
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    monkeypatch.setattr(ed, 'GROS_ENVOI', 1)
    base_ep.ajouter(60, 'GROS', [101, 102])
    d = ed.EveryPartsDialog(None, base=base_ep)
    assert d.onglet == ed.NUIT and d.detail_gros.isVisibleTo(d)
    assert "1 lot de 1 000, environ 1 appel et 1 s" in d.detail_gros.text()
    assert ed.duree_envoi(2500) == ed.attente_estimee(1000) * 2 + ed.attente_estimee(500)
    d.close()


def test_classer_par_onglet():
    from src.ui.everyparts_dialog import ENVOYEES, NUIT, PRETS, REFUS, classer
    base = dict(attente=0, envoyees=0, refusees=0, origine='fiche', ajoute_le='', envoye_le='', refuse_le='')
    hier = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    maintenant = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    produits = [dict(base, id_product=1, attente=2, ajoute_le=hier),
                dict(base, id_product=2, attente=1, ajoute_le=maintenant),
                dict(base, id_product=3, attente=1, ajoute_le=maintenant, origine='reprise'),
                dict(base, id_product=4, envoyees=3, refusees=1)]
    o = classer(produits)
    assert [p['id_product'] for p in o[PRETS]] == [3, 1] and [p['id_product'] for p in o[NUIT]] == [2]
    assert [p['id_product'] for p in o[ENVOYEES]] == [4] and [p['id_product'] for p in o[REFUS]] == [4]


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
    from src.ui import everyparts_suivi
    monkeypatch.setattr(everyparts_suivi, 'attente_estimee', lambda n: 0.5)
    suivi = everyparts_suivi.suivi()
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
        if suivi.lot_en_cours:
            vus.append((d.barre.value(), d.etat.text()))
        time.sleep(0.02)
    assert not d._occupe
    assert any("Envoi de 20 compatibilités :" in t and "patience" in t for _, t in vus)
    assert max(v for v, _ in vus) >= 10                   # la barre a bougé pendant l'appel
    assert not suivi.lot_en_cours and not suivi.minuterie.isActive()
    assert "20 compatibilités envoyées" in d.etat.text()
    d.close()


def _FenetreHistorique():
    from PyQt5.QtWidgets import QWidget
    fenetre = QWidget()
    fenetre.user_interaction_service = _Historique()
    return fenetre


class _Lent2(_FauxClient):
    def envoyer_compats(self, paires):
        time.sleep(0.6)
        return super().envoyer_compats(paires)


def test_envoi_poursuivi_fenetre_fermee_puis_rouverte(qapp, base_ep, monkeypatch):
    """Fenêtre fermée pendant l'envoi : il continue ; la fenêtre rouverte reprend la barre,
    grise « Envoyer » (pas de second envoi en parallèle) et reçoit seule la fin."""
    from src.ui import everyparts_dialog as ed
    from src.ui.everyparts_suivi import suivi
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _Lent2()
    monkeypatch.setattr(ed, 'client_compte', lambda base: client)
    base_ep.ajouter(1, 'HIER', [101, 102], maintenant=datetime.now() - timedelta(days=1))
    fenetre = _FenetreHistorique()
    d1 = ed.EveryPartsDialog(fenetre, base=base_ep)
    d1.show()
    d1.envoyer(forcer=False)
    assert suivi().en_cours and suivi().nature == 'envoi'
    d1.close()
    d2 = ed.EveryPartsDialog(fenetre, base=base_ep)
    d2.show()
    assert d2._occupe and not d2.bouton_envoyer.isEnabled() and d2.barre.isVisibleTo(d2)
    _attendre(qapp, d2)
    assert client.envois == [[(1, 101), (1, 102)]]           # envoyé une seule fois
    assert "2 compatibilités envoyées" in d2.etat.text() and not d2.barre.isVisibleTo(d2)
    assert len([e for e in fenetre.user_interaction_service.entrees if e.startswith("EveryParts :")]) == 1
    assert not d2.bouton_envoyer.isEnabled()                  # plus rien à envoyer
    d2.close()


def test_barre_etat_pendant_un_envoi(qapp, base_ep, monkeypatch):
    """La barre d'état montre l'envoi en cours, fenêtre ouverte ou non, puis disparaît."""
    from src.ui import everyparts_dialog as ed
    from src.ui.quotas_barre_etat import QuotasBarreEtat
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _Lent2()
    monkeypatch.setattr(ed, 'client_compte', lambda base: client)
    base_ep.ajouter(1, 'HIER', [101, 102], maintenant=datetime.now() - timedelta(days=1))
    ouvertures, relus = [], []
    barre = QuotasBarreEtat(lambda: None, lambda: ouvertures.append(1),
                            lire_agora=lambda: None, lire_everyparts=lambda: relus.append(1) or (400, 500))
    barre.show()
    tache = barre.tache_everyparts
    assert not tache.isVisibleTo(barre)
    d = ed.EveryPartsDialog(None, base=base_ep)
    d.show()
    d.envoyer(forcer=False)
    d.close()
    vus = []
    fin = time.time() + 10
    while d._occupe and time.time() < fin:
        qapp.processEvents()
        if tache.isVisibleTo(barre):
            vus.append(tache.texte.text())
        time.sleep(0.02)
    qapp.processEvents()
    assert any(t.startswith("Envoi EveryParts") for t in vus)
    assert not tache.isVisibleTo(barre) and len(relus) >= 2   # quota relu à la fin
    from PyQt5.QtCore import QPoint, Qt
    from PyQt5.QtTest import QTest
    QTest.mouseClick(tache, Qt.LeftButton, pos=QPoint(2, 2))
    assert ouvertures == [1]
    barre.close()


def test_quitter_pendant_un_envoi(qapp, monkeypatch):
    """Tâche en cours : la fermeture est retenue, « Quitter à la fin » attend la fin."""
    from PyQt5.QtWidgets import QWidget
    from src.ui import everyparts_dialog as ed
    from src.ui import everyparts_suivi as es
    parent = QWidget()
    quittes = []
    assert not es.retenir_fermeture(parent, lambda: quittes.append(1))   # rien ne tourne
    tache = ed._Tache(lambda avancer: time.sleep(0.4))
    es.suivi().demarrer(tache, es.ENVOI, "Envoi à EveryParts…", None)
    tache.start()
    try:
        assert es.retenir_fermeture(parent, lambda: quittes.append(1))
        boite = parent._boite_tache_everyparts
        assert es.retenir_fermeture(parent, lambda: quittes.append(1))   # même boîte, pas deux
        a_la_fin = next(b for b in boite.buttons() if b.text() == es.QUITTER_A_LA_FIN)
        a_la_fin.click()
        assert quittes == []
        fin = time.time() + 5
        while es.tache_en_cours() and time.time() < fin:
            qapp.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            qapp.processEvents()
        assert quittes == [1]
    finally:
        tache.wait(2000)


def test_copier_les_references_pour_le_panel(qapp, base_ep, monkeypatch):
    """Codes, n° et références copiés (un par ligne) pour contrôler dans le panel EveryParts."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QKeySequence
    from PyQt5.QtWidgets import QApplication
    from src.ui import everyparts_dialog as ed
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    hier = datetime.now() - timedelta(days=1)
    base_ep.ajouter(70, 'GAU778368', [101, 102], maintenant=hier, libelle='Panier')
    base_ep.ajouter(71, 'EL140180056172', [101], maintenant=hier - timedelta(hours=1))
    d = ed.EveryPartsDialog(None, base=base_ep)
    d.show()
    d.table.selectAll()
    assert d._copie.key().matches(QKeySequence(QKeySequence.Copy)) and d._copie.context() == Qt.WidgetShortcut
    d._copie.activated.emit()                     # Cmd+C (offscreen : la fenêtre n'est jamais active)
    assert QApplication.clipboard().text() == 'GAU778368\nEL140180056172'
    assert d.etat.text() == "2 valeurs copiées (une par ligne)"
    [code, numero, libelle] = [f for _, f in d._entrees_copie()]
    numero()
    assert QApplication.clipboard().text() == '70\n71'
    d.table.selectRow(0)
    d.bouton_copier.click()
    assert QApplication.clipboard().text() == 'GAU778368' and d.etat.text() == "Copié : GAU778368"
    # Liste complète : références, n° EveryParts, lignes entières
    d.liste_complete()
    [liste] = d._listes
    liste.vue.selectAll()
    liste._copie.activated.emit()
    assert QApplication.clipboard().text() == '857049110010\nAWO/D 7012'
    liste.copier_colonne(4)
    assert QApplication.clipboard().text() == '102\n101'
    liste.filtre.setText('FL 5064')
    liste.vue.selectAll()
    liste.copier_colonne(None)
    assert QApplication.clipboard().text().split('\t')[:3] == ['Whirlpool', 'Lave-linge', '857049110010']
    assert liste.message.text().startswith("Copié : Whirlpool")
    liste.close()
    d.close()


class _ClientVerif(_FauxClient):
    def __init__(self, presents):
        super().__init__()
        self.presents, self.lus = presents, []

    def modeles_compatibles(self, ident):
        self.lus.append(ident)
        return self.presents.get(ident)


def test_verification_a_l_ouverture_puis_bouton(qapp, base_ep, monkeypatch):
    """Envoi coupé depuis plus de 10 minutes : vérifié tout seul à l'ouverture ; un envoi coupé
    récent attend, « Vérifier » le fait tout de suite."""
    from src.ui import everyparts_dialog as ed
    from src.utils.everyparts.base import ENVOYEE
    from src.utils.everyparts.envoi import NOTE_COUPEE
    monkeypatch.setattr(ed, 'lire_config', lambda: ('https://ep.test', 'J', 500))
    client = _ClientVerif({40: {101, 102}, 41: {101}})
    monkeypatch.setattr(ed, 'client_compte', lambda base: client)
    vieux = datetime.now() - timedelta(minutes=30)
    base_ep.ajouter(40, 'ANCIEN', [101, 102], maintenant=vieux - timedelta(days=1))
    base_ep.marquer([(40, 101), (40, 102)], ENVOYEE, NOTE_COUPEE, maintenant=vieux)
    base_ep.ajouter(41, 'RECENT', [101, 102], maintenant=vieux)
    base_ep.marquer([(41, 101), (41, 102)], ENVOYEE, NOTE_COUPEE)
    fenetre = _FenetreHistorique()
    d = ed.EveryPartsDialog(fenetre, base=base_ep)
    d.show()
    qapp.processEvents()                                     # la vérification part après l'ouverture
    _attendre(qapp, d)
    assert client.lus == [40]
    assert "1 produit vérifié chez EveryParts · 2 compatibilités confirmées" in d.etat.text()
    assert any("2 compatibilités confirmées" in e for e in fenetre.user_interaction_service.entrees)
    etats = {p['id_product']: p for p in base_ep.produits_en_file()}
    assert etats[40]['a_confirmer'] == 0 and etats[41]['a_confirmer'] == 2
    d.choisir_onglet(ed.ENVOYEES)
    ligne = next(i for i in range(d.table.rowCount()) if d.table.item(i, 0).text() == 'RECENT')
    d.table.selectRow(ligne)
    assert d.bouton_verifier.isVisibleTo(d) and d.bouton_verifier.isEnabled()
    d.bouton_verifier.click()
    _attendre(qapp, d)
    assert client.lus == [40, 41]
    etats = {p['id_product']: p for p in base_ep.produits_en_file()}
    assert etats[41]['a_confirmer'] == 0 and etats[41]['attente'] == 1   # 102 absent : repart
    assert "1 compatibilité absente, remise en file" in d.etat.text()
    d.close()
