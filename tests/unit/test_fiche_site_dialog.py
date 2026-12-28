"""Fenêtre « Fiche PrestaShop et Cogilog » : listes à recherche, gabarits triés,
prix et poids calculés, champs à corriger, export CSV + historique + fermeture
après l'écriture sur le site (faux site, aucun appel réseau)."""

import pytest

from src.utils.agora.fiche import FicheSite
from src.utils.calcul import est_un_calcul, evaluer
from src.utils.prestashop.site import Referentiels, liens_fiche
from src.utils.reglages import reglages_application


# --- Calcul -----------------------------------------------------------------------------
@pytest.mark.parametrize("texte, attendu", [
    ("10*1,2", 12.0), ("10/1,2", 10 / 1.2), ("12,50 €", 12.5), ("(12+3)*2", 30.0),
    ("-5+10", 5.0), ("  7 ", 7.0),
])
def test_evaluer(texte, attendu):
    assert evaluer(texte) == pytest.approx(attendu)


@pytest.mark.parametrize("texte", ["", "abc", "10/0", "2**8", "__import__('os')", "10*", "1e9"])
def test_evaluer_refuse(texte):
    assert evaluer(texte) is None


def test_est_un_calcul():
    assert est_un_calcul("10*1,2") and est_un_calcul("(3)")
    assert not est_un_calcul("12,50") and not est_un_calcul("-3")


def test_liens_fiche():
    bo, fo = liens_fiche("https://dev.exemple.fr/", 123, "admin42")
    assert bo[0] == ("https://dev.exemple.fr/admin42/index.php?controller=AdminProducts"
                     "&id_product=123&updateproduct")
    assert fo[0] == "https://dev.exemple.fr/index.php?controller=product&id_product=123"
    assert len(liens_fiche("https://dev.exemple.fr", 5, "")) == 1       # sans PS_ADMIN : boutique seule


# --- Fenêtre ----------------------------------------------------------------------------
class _Client:
    environnement = 'dev'
    url = 'https://dev.exemple.fr'


class _Site:
    client = _Client()


class _Historique:
    def __init__(self):
        self.entrees = []

    def add_to_history(self, texte, lien=None, liens=None, type_action=None):
        self.entrees.append((texte, liens))
        self.type_action = type_action


class _Export:
    def __init__(self, resultat='genere'):
        self.appels, self.resultat = [], resultat

    def exporter_csv_fiche(self, recherche, code, id_produit=None):
        self.appels.append((recherche, code, id_produit))
        return self.resultat


class _Config:
    def get_titre_profile_names(self):
        return ['Zèbre', 'défaut titre', 'abc 10', 'abc 2']

    def get_default_titre_profile_name(self):
        return 'défaut titre'

    def get_fiche_profile_names(self):
        return ['b', 'A']

    def get_css_apercu(self):
        return ''

    def get_default_fiche_profile_name(self):
        return 'b'


@pytest.fixture
def dialogue(qapp, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: 'admin42')
    fenetre = QWidget()
    fenetre.user_interaction_service = _Historique()
    fenetre.export_manager = _Export()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code='SCS866459', nom='Relais', libelle='Relais', reference='C00866459',
                      prix_ttc=29.6, categorie='', fabricant='', description='<p>x</p>')
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, recherche='C00866459', site=_Site())
    d._garde = fenetre
    d.show()
    referentiels = Referentiels(categories={'Relais - Réfrigérateur': 157, 'Divers - Four': 9},
                                fabricants={'Beko': 6, 'Arcelik': 7},
                                types_piece={'Relais': 366, 'Moteur': 12})
    d._site_lu((referentiels, []), '')
    yield d
    if d.isVisible():
        d.close()


def test_listes_a_recherche(dialogue):
    from src.ui.combo_recherche import ComboFiltreColonne
    for champ in (dialogue.champ_categorie, dialogue.champ_fabricant, dialogue.champ_type_piece):
        assert isinstance(champ, ComboFiltreColonne)
        assert champ.completer().filterMode() is not None
    fab = dialogue.champ_fabricant
    assert [fab.itemText(i) for i in range(fab.count())] == ['Arcelik', 'Beko']   # valeurs du site


def test_gabarits_tries(dialogue):
    g = dialogue.gabarit_titre
    assert [g.itemText(i) for i in range(g.count())] == ['défaut titre', 'abc 2', 'abc 10', 'Zèbre']
    assert g.currentText() == 'défaut titre'


def test_gabarits_boutons_accessibles(dialogue):
    from src.ui.bouton_gabarit import BoutonGabarit
    assert isinstance(dialogue.gabarit_titre, BoutonGabarit)
    assert isinstance(dialogue.gabarit_fiche, BoutonGabarit)
    assert dialogue.gabarit_titre.accessibleName() == "Gabarit du nom"
    assert dialogue.gabarit_fiche.accessibleName() == "Gabarit de la description"
    assert dialogue.gabarit_titre.text() == '\u2605 défaut titre'      # défaut repéré par l'étoile


def test_colonnes_stables_avec_un_long_fabricant(dialogue):
    """Un fabricant à rallonge passe à la ligne dans l'aperçu au lieu d'élargir la
    colonne de droite (qui tassait le formulaire à chaque saisie)."""
    from PyQt5.QtWidgets import QApplication
    dialogue.resize(1320, 840)
    QApplication.processEvents()
    droite = dialogue.separateur.widget(1)
    avant, minimum_avant = dialogue.separateur.sizes(), droite.minimumSizeHint().width()
    dialogue.champ_categorie.setEditText('Carte électronique - Lave-vaisselle')
    dialogue.champ_fabricant.setEditText('Electrolux Zanussi Arthur Martin Faure AEG Rosières Candy')
    QApplication.processEvents()
    assert 'Electrolux Zanussi' in dialogue.apercu_classement.text()
    assert droite.minimumSizeHint().width() == minimum_avant
    dialogue.resize(1321, 840)                  # le séparateur réapplique les minimums
    dialogue.resize(1320, 840)
    QApplication.processEvents()
    assert dialogue.separateur.sizes() == avant


def test_description_aux_couleurs_du_site_sans_changer_le_html(dialogue):
    """Le CSS du site ne sert qu'à l'écran : description et longueur affichée intactes."""
    html = '<h2 class="class_perso1">Relais</h2><div class="alert alert-info">Info</div>'
    dialogue._remplacer_description(html)
    curseur = dialogue.apercu_description.document().find('Info')
    assert curseur.charFormat().foreground().color().name() == '#26416b'
    assert dialogue.fiche.description == html
    assert dialogue.resume_description.text().startswith(f"{len(html)} caractères")
    dialogue.bouton_modifier_description.click()
    assert dialogue.editeur_description.text() == html


def test_prix_calcule(dialogue):
    dialogue.champ_prix.setText("10*1,2")
    assert "= 12,00 € TTC" in dialogue.prix_ht.text() and "10,00 € HT" in dialogue.prix_ht.text()
    dialogue.champ_prix.editingFinished.emit()
    assert dialogue.champ_prix.text() == "12,00"
    dialogue.champ_prix.setText("10/")
    assert dialogue.prix_ht.text() == "calcul incompréhensible"


def test_poids(dialogue):
    dialogue.champ_poids.setText("350/1000")
    dialogue.champ_poids.editingFinished.emit()
    assert dialogue.champ_poids.text() == "0,35"
    assert dialogue._relever().poids == pytest.approx(0.35)


def test_champs_a_corriger(dialogue):
    dialogue.champ_code.setText('')
    dialogue.champ_fabricant.setEditText('Inconnu')
    dialogue.champ_categorie.setEditText('')
    assert not dialogue._verifier(dialogue._relever())
    for champ in (dialogue.champ_code, dialogue.champ_categorie, dialogue.champ_fabricant):
        assert champ.property('a_corriger') and champ.toolTip().startswith("À corriger")
    assert not dialogue.champ_nom.property('a_corriger')
    dialogue.champ_code.setText('SCS1')                        # corrigé : marque retirée
    assert not dialogue.champ_code.property('a_corriger')
    assert dialogue.champ_code.toolTip().startswith("Référence PrestaShop")


def test_apres_creation_export_historique_fermeture(dialogue):
    dialogue.champ_categorie.setEditText('Relais - Réfrigérateur')
    f = dialogue._relever()
    assert dialogue._verifier(f)
    dialogue._cree(f, (123, 'refusée'), '')
    fenetre = dialogue._garde
    assert fenetre.export_manager.appels == [('C00866459', 'SCS866459', 123)]
    texte, liens = fenetre.user_interaction_service.entrees[-1]
    assert texte.startswith("SCS866459 créée en dev · produit n° 123") and 'Sans cover' in texte
    assert fenetre.user_interaction_service.type_action == 'prestashop'
    assert [(t, g) for _, t, g in liens] == [("Back-office", 'back_office'),
                                             ("Voir sur 1001pieces", 'site_1001pieces')]
    assert texte.endswith("Fichier CSV everyparts généré")
    assert not dialogue.isVisible()


def test_export_en_echec_fenetre_reste_ouverte(dialogue):
    from src.ui.user_interaction_service import LIGNE_CSV_NON_GENERE
    dialogue._garde.export_manager.resultat = 'echec'
    dialogue.champ_categorie.setEditText('Relais - Réfrigérateur')
    dialogue._cree(dialogue._relever(), (124, ''), '')
    assert dialogue.isVisible() and "Exporter CSV" in dialogue.etat.text()
    # La raison remonte dans la carte PrestaShop de l'historique
    texte, _ = dialogue._garde.user_interaction_service.entrees[-1]
    assert texte.endswith(LIGNE_CSV_NON_GENERE)


def test_piece_sans_appareil_ferme_comme_avec(dialogue):
    """Sans appareil, pas de fichier everyparts (une ligne par appareil) : ce n'est
    pas un échec, les fenêtres se ferment comme après un export réussi."""
    from src.ui.user_interaction_service import LIGNE_CSV_SANS_APPAREIL
    dialogue._garde.export_manager.resultat = 'sans_appareil'
    dialogue.champ_categorie.setEditText('Relais - Réfrigérateur')
    dialogue._cree(dialogue._relever(), (125, ''), '')
    assert not dialogue.isVisible()
    texte, _ = dialogue._garde.user_interaction_service.entrees[-1]
    assert texte.endswith(LIGNE_CSV_SANS_APPAREIL)


def test_creation_refusee_marque_le_champ(dialogue):
    dialogue._cree(dialogue._relever(), None, "price : valeur invalide")
    assert dialogue.isVisible() and dialogue.champ_prix.property('a_corriger')
    assert dialogue._garde.export_manager.appels == []


# --- Poids vers PrestaShop -----------------------------------------------------------------
def test_poids_creation_et_mise_a_jour():
    import xml.etree.ElementTree as ET
    from src.utils.prestashop.site import appliquer_blocs, comparer, xml_produit
    f = FicheSite(code='X1', nom='N', libelle='L', reference='R', prix_ttc=12.0, poids=0.35)
    assert '<weight><![CDATA[0.350000]]></weight>' in xml_produit(f, 1, None, [], {})
    assert f.ligne_prestashop()[10] == '0.35'
    sans = FicheSite(code='X1', nom='N', libelle='L', reference='R', prix_ttc=12.0)
    assert '<weight><![CDATA[0]]></weight>' in xml_produit(sans, 1, None, [], {})
    assert sans.ligne_prestashop()[10] == ''
    blocs = {b.cle: b for b in comparer({'weight': '1.200000'}, f, '')}
    assert blocs['poids'].different and blocs['poids'].avant == '1,2 kg' and blocs['poids'].apres == '0,35 kg'
    assert not {b.cle: b for b in comparer({'weight': '1.2'}, sans, '')}['poids'].different
    racine = ET.fromstring('<prestashop><product><price>1</price><weight>1.2</weight></product></prestashop>')
    appliquer_blocs(racine, f, ['poids'], None)
    assert racine.findtext('product/weight') == '0.350000'


# --- Code EAN ------------------------------------------------------------------------------
def test_erreur_ean():
    from src.utils.agora.fiche import erreur_ean
    assert erreur_ean('') == '' and erreur_ean('4006381333931') == ''       # EAN-13
    assert erreur_ean('96385074') == '' and erreur_ean('036000291452') == ''  # EAN-8, UPC-A
    assert 'clé' in erreur_ean('4006381333932')
    assert 'chiffres seulement' in erreur_ean('40063813339A1')
    assert '8, 12 ou 13' in erreur_ean('12345')


def test_ean_creation_et_mise_a_jour():
    import xml.etree.ElementTree as ET
    from src.utils.prestashop.site import appliquer_blocs, comparer, xml_produit
    f = FicheSite(code='X1', nom='N', libelle='L', reference='R', prix_ttc=12.0, ean='4006381333931')
    assert '<ean13><![CDATA[4006381333931]]></ean13>' in xml_produit(f, 1, None, [], {})
    assert f.ligne_cogilog()[-1] == '4006381333931'
    assert comparer({'ean13': ''}, f, '')[5].cle == 'ean'
    assert {b.cle: b for b in comparer({'ean13': ''}, f, '')}['ean'].different
    sans = FicheSite(code='X1', nom='N', libelle='L', reference='R', prix_ttc=12.0)
    assert not {b.cle: b for b in comparer({'ean13': '123'}, sans, '')}['ean'].different
    racine = ET.fromstring('<prestashop><product><price>1</price><ean13></ean13></product></prestashop>')
    appliquer_blocs(racine, f, ['ean'], None)
    assert racine.findtext('product/ean13') == '4006381333931'


def test_ean_a_corriger(dialogue):
    dialogue.champ_categorie.setEditText('Relais - Réfrigérateur')
    dialogue.champ_ean.setText('4006381333932')
    assert not dialogue._verifier(dialogue._relever())
    assert dialogue.champ_ean.property('a_corriger') and 'clé' in dialogue.champ_ean.toolTip()
    dialogue.champ_ean.setText('4006381333931')
    assert dialogue._verifier(dialogue._relever())


# --- Fabricant par défaut ------------------------------------------------------------------
def test_fabricant_correspondant():
    r = Referentiels(fabricants={'Beko': 1, 'Indesit Ariston Scholtès Hotpoint': 2, 'Whirlpool': 3})
    assert r.fabricant_correspondant('beko') == 'Beko'                                # graphie du site
    assert r.fabricant_correspondant('Electrolux Zanussi', ['Ariston']) == 'Indesit Ariston Scholtès Hotpoint'
    assert r.fabricant_correspondant('Electrolux Zanussi', ['Inconnue']) == ''          # rien : vide
    assert r.fabricant_correspondant('', []) == ''


def test_fabricant_par_defaut_dans_la_fenetre(qapp, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    for proposition, marques, attendu in (('beko', [], 'Beko'), ('Absent', ['Arcelik'], 'Arcelik'),
                                          ('Absent', ['Inconnue'], '')):
        fiche = FicheSite(code='X', nom='N', libelle='L', reference='R', prix_ttc=10.0, fabricant=proposition)
        d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=_Site(), marques=marques)
        d._site_lu((Referentiels(fabricants={'Beko': 6, 'Arcelik': 7}), []), '')
        assert d.champ_fabricant.currentText() == attendu
        d.close()


def test_code_produit_repris_de_la_fiche_en_ligne(qapp, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    from src.utils.prestashop.site import ProduitSite
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code='', nom='N', libelle='L', reference='C00866459', prix_ttc=10.0)
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=_Site())
    d._site_lu((Referentiels(), [ProduitSite(id=77, reference='BEO866459', actif=True)]), '')
    assert d.champ_code.text() == 'BEO866459' and d.cible_maj.id == 77
    assert 'Mettre à jour la fiche n° 77' in d.bouton_creer.text()
    assert not d.choix_cible.isHidden() and d.choix_cible.currentData() == 77
    d.close()


def _dialogue_deux_fiches(monkeypatch, code='S13FAA2768EZ'):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    from src.utils.prestashop.site import ProduitSite
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code=code, nom='N', libelle='L', reference='AA2768EZ', prix_ttc=10.0)
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=_Site())
    d._garde = fenetre
    d._site_lu((Referentiels(), [ProduitSite(13022, 'NOTS136AA2768EZ', True, 'Joint A'),
                                 ProduitSite(13013, 'NOTS136AA1871EZ', False, 'Joint B')]), '')
    return d


def test_plusieurs_fiches_a_choisir(qapp, monkeypatch):
    """Deux fiches sans code identique : rien d'office, le bouton attend le choix."""
    d = _dialogue_deux_fiches(monkeypatch)
    assert d.cible_maj is None and not d.bouton_creer.isEnabled()
    assert d.bouton_creer.text() == "Choisissez la fiche à mettre à jour"
    assert [d.choix_cible.itemData(i) for i in range(d.choix_cible.count())] == [-1, 13022, 13013, 0]
    assert d.choix_cible.itemData(2, 3) == 'Joint B'       # Qt.ToolTipRole : nom de la fiche
    assert d.champ_code.text() == 'S13FAA2768EZ'
    d.close()


def test_choisir_la_fiche_puis_revenir(qapp, monkeypatch):
    d = _dialogue_deux_fiches(monkeypatch)
    appels = []
    d.mettre_a_jour = lambda: appels.append('maj')
    d.creer = lambda: appels.append('creer')
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13013))
    assert d.cible_maj.id == 13013 and d.bouton_creer.isEnabled()
    assert d.champ_code.text() == 'NOTS136AA1871EZ' and d.fiche.code == 'NOTS136AA1871EZ'
    assert 'Mettre à jour la fiche n° 13013' in d.bouton_creer.text()
    d._action_site()
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13022))      # d'une fiche à l'autre
    assert d.champ_code.text() == 'NOTS136AA2768EZ'
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))          # nouvelle fiche
    assert d.cible_maj is None and d.champ_code.text() == 'S13FAA2768EZ'
    assert d.bouton_creer.text() == 'Créer sur PrestaShop (dev)' and d.bouton_creer.isEnabled()
    d._action_site()
    assert appels == ['maj', 'creer']
    d.choix_cible.setCurrentIndex(0)                                  # retour à « Choisir… »
    assert not d.bouton_creer.isEnabled()
    d.close()


def test_consigne_suit_le_choix(qapp, monkeypatch):
    """La consigne du bandeau change avec la liste, les liens restent."""
    d = _dialogue_deux_fiches(monkeypatch)
    assert 'Choisissez à droite' in d.etat_site.text()
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13013))
    assert 'La fiche n° 13013 sera mise à jour' in d.etat_site.text()
    assert 'Choisissez' not in d.etat_site.text() and d.etat_site.text().count('<br>• ') == 2
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))
    assert 'Une nouvelle fiche sera créée' in d.etat_site.text()
    assert 'back-office' in d.etat_site.toolTip()          # infobulle gardée (fiche désactivée)
    d.choix_cible.setCurrentIndex(0)
    assert 'Choisissez à droite' in d.etat_site.text()
    d.close()


def test_code_modifie_a_la_main_garde(qapp, monkeypatch):
    d = _dialogue_deux_fiches(monkeypatch)
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13022))
    d.champ_code.setText('MANUEL1')
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))
    assert d.champ_code.text() == 'MANUEL1'
    d.close()


def test_fiche_du_meme_code_proposee_parmi_plusieurs(qapp, monkeypatch):
    d = _dialogue_deux_fiches(monkeypatch, code='NOTS136AA1871EZ')
    assert d.cible_maj.id == 13013 and d.bouton_creer.isEnabled()
    assert d.choix_cible.findData(-1) == -1                 # pas d'entrée « Choisir… »
    d.close()


def _dialogue_prix(monkeypatch, produits, prix_ttc=24.9, admin='admin42'):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    from src.utils.prestashop import client
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr(client, 'lire_dossier_admin', lambda *a: admin)
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code='S13FAA2768EZ', nom='N', libelle='L', reference='AA2768EZ', prix_ttc=prix_ttc)
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {'prix_ttc': prix_ttc}, site=_Site())
    d._garde = fenetre
    d._site_lu((Referentiels(), produits), '')
    return d


def test_liens_vers_les_fiches_en_ligne(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(13022, 'NOTS136AA2768EZ', True, 'A'),
                                     ProduitSite(13013, 'NOTS136AA1871EZ', False, 'B')])
    texte = d.etat_site.text()
    assert d.etat_site.openExternalLinks()
    assert 'href="https://dev.exemple.fr/index.php?controller=product&amp;id_product=13022"' in texte
    assert ('href="https://dev.exemple.fr/admin42/index.php?controller=AdminProducts'
            '&amp;id_product=13013&amp;updateproduct"') in texte
    assert texte.index('voir sur le site') < texte.index('back-office')
    assert 'back-office' in d.etat_site.toolTip()          # fiche désactivée : prévenir
    assert texte.count('<br>• ') == 2 and '2 fiches' in texte   # une ligne par fiche
    d.close()


def test_liens_sans_ps_admin(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(77, 'S13FAA2768EZ', True, 'A')], admin='')
    assert 'voir sur le site' in d.etat_site.text() and 'back-office' not in d.etat_site.text()
    assert '<br>' not in d.etat_site.text()                # une seule fiche : sur la ligne du bandeau
    assert d.etat_site.toolTip() == ''
    d.close()


def test_prix_repris_de_la_fiche_en_ligne(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(13022, 'NOTS136AA2768EZ', True, 'A', 22.916667),
                                     ProduitSite(13013, 'NOTS136AA1871EZ', True, 'B', 25.0)])
    assert d.champ_prix.text() == '24,90'                   # rien choisi : prix d'Agora
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13022))
    assert d.champ_prix.text() == '27,50' and 'prix Agora : 24,90' in d.prix_ht.text()
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13013))      # d'une fiche à l'autre
    assert d.champ_prix.text() == '30,00'
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))          # nouvelle fiche
    assert d.champ_prix.text() == '24,90' and 'prix' not in d.prix_ht.text().split('HT')[-1]
    d.close()


def test_prix_modifie_a_la_main_garde(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(77, 'S13FAA2768EZ', True, 'A', 22.916667)])
    assert d.champ_prix.text() == '27,50'                   # même code : proposée et reprise
    d.champ_prix.setText('29')
    assert 'prix du site : 27,50' in d.prix_ht.text()
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))
    assert d.champ_prix.text() == '29'
    d.close()


def test_prix_nul_sur_le_site_garde_agora(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(77, 'S13FAA2768EZ', True, 'A', 0.0)])
    assert d.cible_maj.id == 77 and d.champ_prix.text() == '24,90'
    d.close()


# --- Poids et EAN repris du site ------------------------------------------------------------
def _choisir(d, ident):
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(ident))


def _produit(ident, reference, **champs):
    from src.utils.prestashop.site import ProduitSite
    return ProduitSite(ident, reference, True, 'A', 10.0, **champs)


def test_poids_et_ean_repris_de_la_fiche_en_ligne(qapp, monkeypatch):
    d = _dialogue_prix(monkeypatch, [_produit(13022, 'NOTS136AA2768EZ', poids=0.35, ean='4006381333931'),
                                     _produit(13013, 'NOTS136AA1871EZ')])
    assert d.champ_poids.text() == '' and d.champ_ean.text() == ''      # rien choisi
    _choisir(d, 13022)
    assert d.champ_poids.text() == '0,35' and d.champ_ean.text() == '4006381333931'
    f = d._relever()
    assert f.poids == 0.35 and f.ean == '4006381333931'
    _choisir(d, 13013)                          # fiche sans poids ni EAN : rien de l'autre fiche
    assert d.champ_poids.text() == '' and d.champ_ean.text() == ''
    _choisir(d, 13022)
    _choisir(d, 0)                              # nouvelle fiche
    assert d.champ_poids.text() == '' and d.champ_ean.text() == ''
    d.close()


def test_poids_et_ean_modifies_a_la_main_gardes(qapp, monkeypatch):
    d = _dialogue_prix(monkeypatch, [_produit(77, 'S13FAA2768EZ', poids=1.2, ean='4006381333931')])
    assert d.champ_poids.text() == '1,2'        # même code : proposée et reprise
    d.champ_poids.setText('0,5')
    d.champ_ean.setText('96385074')
    _choisir(d, 0)
    assert d.champ_poids.text() == '0,5' and d.champ_ean.text() == '96385074'
    d.close()


def test_ean_du_site_invalide_signale_sans_bloquer(qapp, monkeypatch):
    d = _dialogue_prix(monkeypatch, [_produit(77, 'S13FAA2768EZ', poids=0.35, ean='4006381333932')])
    assert d.champ_ean.text() == '' and d.champ_poids.text() == '0,35'
    assert d.note_ean.text() == 'EAN du site invalide'
    assert '4006381333932' in d.note_ean.toolTip() and 'clé' in d.note_ean.toolTip()
    d._verifier(d._relever(), pour_maj=True)
    assert not d.champ_ean.property('a_corriger')
    _choisir(d, 0)
    assert d.note_ean.text() == '' and d.note_ean.toolTip() == ''
    d.close()


def test_rien_ne_reste_de_la_fiche_choisie_avant(qapp, monkeypatch):
    """D'une fiche en ligne à une autre à 0 €, sans fabricant ni référence : retour aux
    valeurs de l'outil, jamais celles de la première fiche."""
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_prix(monkeypatch, [ProduitSite(1, 'XXAAA11', True, 'A', 25.0, 6),
                                     ProduitSite(2, '', True, 'B', 0.0, None)])
    d.referentiels.fabricants['Beko'] = 6
    _choisir(d, 1)
    assert (d.champ_code.text(), d.champ_prix.text(), d.champ_fabricant.currentText()) == (
        'XXAAA11', '30,00', 'Beko')
    _choisir(d, 2)
    assert (d.champ_code.text(), d.champ_prix.text(), d.champ_fabricant.currentText()) == (
        'S13FAA2768EZ', '24,90', '')
    assert d.fiche.code == 'S13FAA2768EZ'
    _choisir(d, 1)
    d.champ_prix.setText('29')                  # retouché à la main : gardé
    _choisir(d, 2)
    assert d.champ_prix.text() == '29'
    d.close()


def test_poids_du_site_au_gramme_reste_identique():
    """Le site garde 6 décimales, le champ 3 : la reprise ne crée pas de fausse différence."""
    from src.ui.agora_fiche import _kilos, _poids
    from src.utils.prestashop.site import comparer
    for brut in ('0.350400', '0.350500', '12.345678', '0.000400'):
        f = FicheSite(code='X1', nom='N', libelle='L', reference='R', prix_ttc=12.0,
                      poids=_poids(_kilos(round(float(brut), 3))))
        assert not {b.cle: b for b in comparer({'weight': brut}, f, '')}['poids'].different


def _dialogue_fabricant(monkeypatch, produits, fabricant='Beko'):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: '')
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code='S13FAA2768EZ', nom='N', libelle='L', reference='AA2768EZ', prix_ttc=24.9,
                      fabricant=fabricant)
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {'prix_ttc': 24.9}, site=_Site())
    d._garde = fenetre
    d._site_lu((Referentiels(fabricants={'Beko': 6, 'Whirlpool': 3, 'Electrolux': 4}), produits), '')
    return d


def test_fabricant_repris_de_la_fiche_en_ligne(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_fabricant(monkeypatch, [ProduitSite(13022, 'NOTS136AA2768EZ', True, 'A', 20.0, 3),
                                          ProduitSite(13013, 'NOTS136AA1871EZ', True, 'B', 20.0, 4)])
    assert d.champ_fabricant.currentText() == 'Beko'                 # rien choisi : proposition
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13022))
    assert d.champ_fabricant.currentText() == 'Whirlpool' and d._relever().fabricant == 'Whirlpool'
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(13013))      # d'une fiche à l'autre
    assert d.champ_fabricant.currentText() == 'Electrolux'
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))          # nouvelle fiche
    assert d.champ_fabricant.currentText() == 'Beko'
    d.close()


def test_fabricant_modifie_a_la_main_garde(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_fabricant(monkeypatch, [ProduitSite(77, 'S13FAA2768EZ', True, 'A', 20.0, 3)])
    assert d.champ_fabricant.currentText() == 'Whirlpool'             # même code : proposée et reprise
    d.champ_fabricant.setEditText('Electrolux')
    d.choix_cible.setCurrentIndex(d.choix_cible.findData(0))
    assert d.champ_fabricant.currentText() == 'Electrolux'
    d.close()


def test_fiche_en_ligne_sans_fabricant_garde_la_proposition(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    for id_fab in (None, 99):                                          # aucun, ou inconnu du site
        d = _dialogue_fabricant(monkeypatch, [ProduitSite(77, 'S13FAA2768EZ', True, 'A', 20.0, id_fab)])
        assert d.cible_maj.id == 77 and d.champ_fabricant.currentText() == 'Beko'
        d.close()


def test_aucune_fiche_liste_cachee(dialogue):
    assert dialogue.choix_cible.isHidden() and dialogue.cible_maj is None
    assert dialogue.bouton_creer.isEnabled() and dialogue.bouton_creer.text() == 'Créer sur PrestaShop (dev)'


# --- Refonte visuelle ----------------------------------------------------------------------
def test_apostrophe_dans_l_apercu_google(dialogue):
    from PyQt5.QtCore import Qt
    dialogue.champ_meta_title.setText("Relais d'origine")
    dialogue.champ_meta_description.setText("Pièce d'origine & garantie")
    for libelle in (dialogue.apercu_meta_title, dialogue.apercu_meta_description):
        assert libelle.textFormat() == Qt.RichText                 # entités interprétées
    assert "&#x27;" in dialogue.apercu_meta_title.text()             # échappé, rendu « ' »


def test_jauges_meta(dialogue):
    dialogue.champ_meta_title.setText("x" * 55)
    assert dialogue.compteur_meta_title.etat()[0] == 'ok'
    dialogue.champ_meta_title.setText("x" * 20)
    assert dialogue.compteur_meta_title.etat()[0] == 'court'
    dialogue.champ_meta_description.setText("y" * 170)
    assert dialogue.compteur_meta_description.etat()[0] == 'long'
    assert dialogue.compteur_meta_description.texte().startswith("170 / 155")


def test_meta_description_sur_plusieurs_lignes(dialogue):
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    m = dialogue.champ_meta_description
    m.setText("ligne")
    m.setFocus()
    m.setCursorPosition(5)
    QTest.keyClick(m, Qt.Key_Return)                                 # pas de retour à la ligne
    assert m.text() == "ligne" and '\n' not in m.toPlainText()
    m.setPlainText("a\nb")
    assert dialogue._relever().meta_description == "a b"


def test_erreur_sous_le_champ(dialogue):
    dialogue.champ_code.setText('')
    dialogue.champ_categorie.setEditText('')
    dialogue._verifier(dialogue._relever())
    ligne = dialogue._erreurs_en_ligne[id(dialogue.champ_code)]
    assert not ligne.isHidden() and ligne.text() == "Code produit à saisir"
    assert "2 champs à corriger" in dialogue.etat.text()
    dialogue.champ_code.setText('SCS1')
    assert ligne.isHidden()


def test_aucun_bouton_par_defaut(dialogue):
    from PyQt5.QtWidgets import QPushButton
    for b in dialogue.findChildren(QPushButton):
        assert not b.autoDefault() and not b.isDefault(), b.text()  # Entrée ne ferme ni ne crée


def test_raccourcis(dialogue, monkeypatch):
    from PyQt5.QtWidgets import QShortcut
    touches = {s.key().toString() for s in dialogue.findChildren(QShortcut)}
    assert {"Ctrl+Return", "Ctrl+I"} <= touches


def test_pastille_environnement(dialogue):
    assert dialogue.pastille_env.text() == "DEV" and not dialogue.pastille_env.isHidden()


def test_taille_memorisee(dialogue):
    from src.ui.agora_fiche import FicheSiteDialog
    assert dialogue.minimumWidth() == FicheSiteDialog.TAILLE_MINIMALE[0]
    dialogue.resize(1234, 777)
    dialogue.close()
    reglages = reglages_application()
    assert reglages.value(FicheSiteDialog.CLE_GEOMETRIE) is not None
    assert reglages.value(FicheSiteDialog.CLE_SEPARATEUR) is not None


def test_ouverture_avec_le_style_global(qapp, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    from src.ui.style_manager import StyleManager
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    ancien = qapp.styleSheet()
    qapp.setStyleSheet(StyleManager.get_modern_style())
    try:
        fenetre = QWidget()
        fenetre.export_config_service = _Config()
        fiche = FicheSite(code='X', nom='N', libelle='L', reference='R', prix_ttc=10.0)
        d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=_Site())
        d.show()
        qapp.processEvents()
        d._site_lu((Referentiels(categories={'C': 1}), []), '')
        d.close()
    finally:
        qapp.setStyleSheet(ancien)


def test_nom_historique_sans_la_reference_du_titre():
    """La carte d'historique titre déjà sur le code : le nom ne le répète pas."""
    from src.ui.agora_fiche import FicheSiteDialog
    nom = FicheSiteDialog._nom_historique
    assert nom(FicheSite(code='93X5373', nom='Verin rayflex 400N - 93X5373', libelle='L',
                         reference='R', prix_ttc=1.0)) == 'Verin rayflex 400N'
    assert nom(FicheSite(code='X1', nom='Relais - Y2', libelle='L', reference='R', prix_ttc=1.0)) == 'Relais - Y2'
    assert nom(FicheSite(code='', nom='Relais', libelle='L', reference='R', prix_ttc=1.0)) == 'Relais'


# --- Description modifiable (code HTML) ---------------------------------------------------
class _FicheProduit:
    def rendre(self, ctx, gabarit):
        return {'html': f'<p>gabarit {gabarit}</p>'}


def _repondre(qapp, texte_bouton: str):
    """Clique le bouton de la boîte de confirmation ouverte (non bloquante)."""
    from PyQt5.QtWidgets import QApplication, QMessageBox
    boites = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    assert len(boites) == 1
    bouton = next(b for b in boites[0].buttons() if b.text() == texte_bouton)
    bouton.click()
    qapp.processEvents()


def _avec_gabarits(dialogue):
    dialogue.ctx_fiche = object()
    dialogue.main_window.fiche_produit_service = _FicheProduit()
    return dialogue


def test_description_modifiable_en_html(dialogue):
    d = dialogue
    assert not d.editeur_description.isVisible() and d.apercu_description.isVisible()
    assert d.bouton_modifier_description.text().strip() == "Code HTML"
    d.bouton_modifier_description.click()
    assert d.editeur_description.isVisible() and not d.apercu_description.isVisible()
    assert d.editeur_description.toPlainText() == '<p>x</p>'          # le HTML brut, pas celui de Qt
    assert d.bouton_modifier_description.text().strip() == "Aperçu"
    d.editeur_description.setPlainText('<p>retouchée <b>ici</b></p>')
    assert d.fiche.description == '<p>retouchée <b>ici</b></p>'     # part tel quel
    assert d._relever().description == '<p>retouchée <b>ici</b></p>'
    assert "modifiée à la main" in d.resume_description.text()
    assert f"{len(d.fiche.description)} caractères" in d.resume_description.text()
    d.bouton_modifier_description.click()                          # retour à l'aperçu
    assert d.apercu_description.isVisible()
    assert 'retouchée' in d.apercu_description.toPlainText()
    assert d.fiche.description == '<p>retouchée <b>ici</b></p>'     # l'aperçu ne réécrit rien


def test_description_corrigee_dans_l_apercu(qapp, dialogue):
    from src.ui.style_manager import StyleManager
    d = dialogue
    qapp.setStyleSheet(StyleManager.get_modern_style())
    try:
        assert "cliquez dans le texte" in d.resume_description.text()
        d.apercu_description.selectAll()
        d.apercu_description.inserer('corrigé')
        assert d.fiche.description == d._relever().description == '<p>corrigé</p>'
        assert d._description_retouchee and "modifiée à la main" in d.resume_description.text()
        d.bouton_modifier_description.click()                      # le code suit l'aperçu
        assert d.editeur_description.text() == '<p>corrigé</p>'
        d.bouton_modifier_description.click()
        d.apercu_description.undo()
        assert d.fiche.description == '<p>x</p>' and not d._description_retouchee
    finally:
        qapp.setStyleSheet('')


def test_retouche_annulee_redevient_gabarit(dialogue):
    d = dialogue
    d.bouton_modifier_description.click()
    d.editeur_description.setPlainText('<p>y</p>')
    d.editeur_description.setPlainText('<p>x</p>')                 # même texte que le gabarit
    assert not d._description_retouchee
    assert "modifiée" not in d.resume_description.text()


def test_gabarit_sans_retouche_remplace_sans_question(qapp, dialogue):
    d = _avec_gabarits(dialogue)
    d.gabarit_fiche.setCurrentText('A')
    assert d.fiche.description == '<p>gabarit A</p>'


def test_gabarit_change_demande_avant_d_ecraser(qapp, dialogue):
    d = _avec_gabarits(dialogue)
    d.bouton_modifier_description.click()
    d.editeur_description.setPlainText('<p>mes retouches</p>')
    d.gabarit_fiche.setCurrentText('A')
    _repondre(qapp, "Garder mes retouches")
    assert d.fiche.description == '<p>mes retouches</p>'
    assert d.gabarit_fiche.currentText() == 'b'                    # la liste revient au gabarit d'avant
    d.gabarit_fiche.setCurrentText('A')
    _repondre(qapp, "Reprendre le gabarit")
    assert d.fiche.description == '<p>gabarit A</p>'
    assert d.editeur_description.toPlainText() == '<p>gabarit A</p>'   # éditeur ouvert : à jour
    assert not d._description_retouchee


def test_revenir_au_gabarit(qapp, dialogue):
    d = dialogue
    d.bouton_modifier_description.click()
    d.editeur_description.setPlainText('<p>z</p>')
    d.resume_description.linkActivated.emit('gabarit')
    _repondre(qapp, "Reprendre le gabarit")
    assert d.fiche.description == '<p>x</p>'
    assert "modifiée" not in d.resume_description.text()


def test_cmd_entree_depuis_l_editeur(qapp, dialogue):
    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    d = dialogue
    appels = []
    d.bouton_creer.setEnabled(True)
    d.bouton_creer.clicked.disconnect()
    d.bouton_creer.clicked.connect(lambda: appels.append(1))
    d.bouton_modifier_description.click()
    d.editeur_description.setFocus()
    QTest.keyClick(d.editeur_description, Qt.Key_Return, Qt.ControlModifier)
    assert appels == [1]
    assert '\n' not in d.editeur_description.toPlainText()
    d.bouton_modifier_description.click()                          # même raccourci depuis l'aperçu
    d.apercu_description.setFocus()
    QTest.keyClick(d.apercu_description, Qt.Key_Return, Qt.ControlModifier)
    assert appels == [1, 1]
    assert d.fiche.description == '<p>x</p>'


# --- Aperçu en direct des gabarits -------------------------------------------------------

class _FicheProduitCompteur:
    def __init__(self):
        self.appels = []

    def rendre(self, ctx, nom):
        self.appels.append(nom)
        return {'html': f'<p>gabarit {nom}</p>'}


def test_apercu_description_sans_rien_appliquer(dialogue):
    d = dialogue
    d.ctx_fiche = object()
    d.main_window.fiche_produit_service = service = _FicheProduitCompteur()
    d.gabarit_fiche.apercuDemande.emit('A')
    assert 'gabarit A' in d.apercu_description.toPlainText()
    assert d.bandeau_apercu_description.isVisible()
    assert "Aperçu : A" in d.bandeau_apercu_description.text()
    assert d.fiche.description == '<p>x</p>'                       # la fiche ne change pas
    assert d.gabarit_fiche.currentText() == 'b'
    d.gabarit_fiche.apercuDemande.emit('A')                        # 2e survol : rendu en cache
    assert service.appels == ['A']
    d.gabarit_fiche.apercuDemande.emit('')                         # fin : rendu d'avant
    assert not d.bandeau_apercu_description.isVisible()
    assert d.apercu_description.toPlainText().strip() == 'x'


def test_apercu_garde_les_retouches(dialogue):
    d = dialogue
    d.ctx_fiche = object()
    d.main_window.fiche_produit_service = _FicheProduitCompteur()
    d.bouton_modifier_description.click()
    d.editeur_description.setPlainText('<p>mes retouches</p>')
    d.gabarit_fiche.apercuDemande.emit('A')                        # mode Modifier : pas d'aperçu
    assert not d.bandeau_apercu_description.isVisible()
    assert d.editeur_description.toPlainText() == '<p>mes retouches</p>'
    d.bouton_modifier_description.click()                          # retour à l'aperçu rendu
    d.gabarit_fiche.apercuDemande.emit('A')
    assert 'gabarit A' in d.apercu_description.toPlainText()
    d.gabarit_fiche.apercuDemande.emit('')
    assert 'mes retouches' in d.apercu_description.toPlainText()
    assert d.fiche.description == '<p>mes retouches</p>' and d._description_retouchee


def test_apercu_du_nom_dans_la_carte_seulement(dialogue):
    d = dialogue

    class _Titre:
        def rendre(self, ctx, nom):
            return {'html': f'Titre <{nom}>'}

    d.ctx_titre = object()
    d.main_window.titre_produit_service = _Titre()
    nom_avant = d.champ_nom.text()
    d.gabarit_titre.apercuDemande.emit('Zèbre')
    assert d.apercu_nom.text() == '<b>Titre &lt;Zèbre&gt;</b>'
    assert d.bandeau_apercu_nom.isVisible()
    assert d.champ_nom.text() == nom_avant                         # le champ ne change pas
    d.gabarit_titre.apercuDemande.emit('')
    assert not d.bandeau_apercu_nom.isVisible()
    assert nom_avant in d.apercu_nom.text()


# --- Chercher une fiche du site (bandeau) ---------------------------------------------------
def test_bouton_chercher_visible_une_fois_le_site_lu(dialogue):
    assert not dialogue.bouton_chercher.isHidden()
    dialogue._afficher_etat_site('erreur', "Site injoignable", reessayer=True)
    assert dialogue.bouton_chercher.isHidden()


def test_fiche_cherchee_choisie_pour_la_mise_a_jour(dialogue):
    """Aucune fiche trouvée par l'outil : la fiche cherchée à la main rejoint la liste et
    devient la cible de la mise à jour, code repris du site comme une fiche trouvée."""
    from src.utils.prestashop.site import ProduitSite
    produit = ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint', 10.0)
    dialogue._fiche_cherchee(produit)
    assert dialogue.cible_maj is produit and dialogue.champ_code.text() == 'NOTS136AA2294EZ'
    assert not dialogue.choix_cible.isHidden() and dialogue.choix_cible.currentData() == 18056
    assert [dialogue.choix_cible.itemData(i) for i in range(dialogue.choix_cible.count())] == [18056, 0]
    assert 'Mettre à jour la fiche n° 18056' in dialogue.bouton_creer.text()
    assert 'n° 18056' in dialogue.etat_site.text()
    dialogue._fiche_cherchee(produit)                   # déjà dans la liste : pas de doublon
    assert dialogue.choix_cible.count() == 2


def test_fiche_cherchee_parmi_des_fiches_trouvees(qapp, monkeypatch):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_deux_fiches(monkeypatch)
    d._fiche_cherchee(ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint'))
    assert [d.choix_cible.itemData(i) for i in range(d.choix_cible.count())] == [13022, 13013, 18056, 0]
    assert d.cible_maj.id == 18056 and d.bouton_creer.isEnabled()
    d.close()


def test_fenetre_de_recherche(qapp):
    from src.ui.chercher_fiche_site import ChercherFicheDialog
    from src.utils.prestashop.site import ProduitSite
    produits = [ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint'), ProduitSite(7, 'X', False, 'Autre')]

    class Site:
        client = _Client()

        def chercher_fiches(self, texte):
            self.texte = texte
            return produits
    site, choisis = Site(), []
    d = ChercherFicheDialog(None, site, choisis.append, texte='AA2294',
                            lancer=lambda fonction, suite: suite(fonction(), ''))
    assert not d.bouton_choisir.isEnabled()
    d.chercher()
    assert site.texte == 'AA2294' and d.resultats.topLevelItemCount() == 2
    assert d.etat.text() == '2 fiches trouvées' and d.bouton_choisir.isEnabled()
    assert d.resultats.topLevelItem(1).text(3) == 'désactivée'
    d.resultats.setCurrentItem(d.resultats.topLevelItem(1))
    d.choisir()
    assert choisis == [produits[1]]


def test_fenetre_de_recherche_sans_resultat_ni_site(qapp):
    from src.ui.chercher_fiche_site import ChercherFicheDialog

    class Site:
        client = _Client()
    d = ChercherFicheDialog(None, Site(), lambda p: None, lancer=lambda f, suite: suite(None, 'délai dépassé'))
    d.chercher()
    assert 'Tapez' in d.etat.text()                       # champ vide : rien demandé au site
    d.champ.setText('zzz')
    d.chercher()
    assert 'injoignable' in d.etat.text() and d.bouton_chercher.isEnabled()
    d._trouve([], '')
    assert d.etat.text() == 'Aucune fiche trouvée.' and not d.bouton_choisir.isEnabled()
    d.close()


def test_icone_du_bandeau_alignee_sur_la_premiere_ligne(dialogue):
    """NON-RÉGRESSION (2026-12-18) : texte sur une ligne à côté de la liste des fiches,
    centré dans sa hauteur, et icône collée en haut : décalée de plusieurs pixels.
    Icône et 1re ligne reçoivent le même décalage, centré sur les contrôles de droite."""
    from PyQt5.QtCore import Qt
    from src.utils.prestashop.site import ProduitSite
    dialogue._fiche_cherchee(ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint'))
    icone, texte = dialogue.icone_etat_site, dialogue.etat_site
    assert texte.alignment() & Qt.AlignTop
    decalage = icone.contentsMargins().top()
    assert decalage == texte.contentsMargins().top() > 0
    ligne = texte.fontMetrics().lineSpacing()
    hauteur = max(dialogue.choix_cible.sizeHint().height(), dialogue.bouton_chercher.sizeHint().height())
    assert abs(decalage + max(16, ligne) / 2 - hauteur / 2) <= 1


# --- Fiche liée à la main : retenue d'une fois sur l'autre ------------------------------------
class _SiteLie:
    """Faux site : aucune fiche trouvée par l'anti-doublon, fiches lues par leur n°."""
    client = _Client()

    def __init__(self, fiches):
        self.fiches = {p.id: p for p in fiches}

    def referentiels(self):
        return Referentiels()

    def produits_existants(self, refs, codes=()):
        return []

    def produits_par_id(self, ids):
        return [self.fiches[i] for i in ids if i in self.fiches], [i for i in ids if i not in self.fiches]


def _dialogue_lie(monkeypatch, tmp_path, site):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    from src.utils.agora.stockage import BaseAgora
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_lancer', lambda self, f, suite: suite(f(), ''))
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, 'base_agora', BaseAgora(str(tmp_path / 'agora.db')))
    fenetre = QWidget()
    fenetre.export_config_service = _Config()
    fiche = FicheSite(code='S136AA2294EZ', nom='N', libelle='L', reference='AA2294EZ', prix_ttc=10.0)
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, site=site, famille=['AA2294EZ', 'AA2294'])
    d._garde = fenetre
    return d


def test_fiche_choisie_a_la_main_retenue_apres_la_mise_a_jour(qapp, monkeypatch, tmp_path):
    """La fiche cherchée à la main est retenue après une mise à jour réussie, et
    proposée d'office à la réouverture (bandeau « liée à la main »)."""
    from src.utils.prestashop.site import ProduitSite
    produit = ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint', 10.0)
    site = _SiteLie([produit])
    d = _dialogue_lie(monkeypatch, tmp_path, site)
    assert d.choix_cible.isHidden()                         # rien trouvé par l'outil
    d._fiche_cherchee(produit)
    assert 'liée à la main' in d.etat_site.text()
    base = d.base_agora
    assert base.fiches_site_liees('dev', ['AA2294EZ']) == []   # rien retenu avant l'écriture
    d._retenir_liaison(d.cible_maj)
    assert base.fiches_site_liees('dev', ['AA2294EZ']) == [18056]
    assert base.fiches_site_liees('dev', ['S136AA2294EZ']) == [18056]   # code d'ouverture, pas celui repris
    d.close()
    d2 = _dialogue_lie(monkeypatch, tmp_path, site)
    assert d2.cible_maj is not None and d2.cible_maj.id == 18056
    assert d2.choix_cible.currentData() == 18056 and 'liée à la main' in d2.etat_site.text()
    assert 'Mettre à jour la fiche n° 18056' in d2.bouton_creer.text()
    d2.close()


def test_fiche_liee_passe_avant_la_fiche_du_meme_code(qapp, monkeypatch, tmp_path):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_lie(monkeypatch, tmp_path, _SiteLie([]))
    d._site_lu((Referentiels(), [ProduitSite(1, 'S136AA2294EZ', True), ProduitSite(2, 'X', True)], [2]), '')
    assert d.cible_maj.id == 2
    d.close()


def test_fiche_liee_disparue_oubliee(qapp, monkeypatch, tmp_path):
    from src.utils.agora.stockage import BaseAgora
    base = BaseAgora(str(tmp_path / 'agora.db'))
    base.lier_fiche_site('dev', ['AA2294EZ'], 999, 'X')
    d = _dialogue_lie(monkeypatch, tmp_path, _SiteLie([]))
    assert d.cible_maj is None and d.choix_cible.isHidden()
    assert base.fiches_site_liees('dev', ['AA2294EZ']) == []
    d.close()


def test_mise_a_jour_sans_choix_a_la_main_ne_retient_rien(qapp, monkeypatch, tmp_path):
    from src.utils.prestashop.site import ProduitSite
    d = _dialogue_lie(monkeypatch, tmp_path, _SiteLie([]))
    d._site_lu((Referentiels(), [ProduitSite(77, 'S136AA2294EZ', True)]), '')
    d._retenir_liaison(d.cible_maj)
    assert d.base_agora.fiches_site_liees('dev', ['AA2294EZ']) == []
    d.close()


def test_liaison_retenue_par_la_fin_de_la_mise_a_jour(qapp, monkeypatch, tmp_path):
    """Le rappel « apres » de la fenêtre Envoyer (mise à jour réussie) retient la liaison,
    puis enchaîne l'export et l'historique comme avant."""
    from src.ui import prestashop_envoi
    from src.utils.prestashop.site import ProduitSite
    produit = ProduitSite(18056, 'NOTS136AA2294EZ', True, 'Joint', 10.0)
    d = _dialogue_lie(monkeypatch, tmp_path, _SiteLie([produit]))
    d._fiche_cherchee(produit)
    rappels, ecritures = [], []

    class Envoi:
        def __init__(self, parent, site, ident, fiche, categorie, apres):
            rappels.append(apres)

        def show(self):
            pass
    monkeypatch.setattr(prestashop_envoi, 'MiseAJourFicheDialog', Envoi)
    monkeypatch.setattr(d, '_verifier', lambda f, pour_maj=False: True)
    monkeypatch.setattr(d, '_apres_ecriture', lambda f, ident, texte: ecritures.append(ident))
    d.mettre_a_jour()
    assert d.base_agora.fiches_site_liees('dev', ['AA2294EZ']) == []
    rappels[0]("Nom")
    assert d.base_agora.fiches_site_liees('dev', ['AA2294EZ']) == [18056] and ecritures == [18056]
    d.close()
