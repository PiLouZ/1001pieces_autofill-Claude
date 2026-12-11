"""Fenêtre « Envoyer sur PrestaShop » (src/ui/prestashop_envoi.py) : cartes précochées
dès que le contenu diffère, identiques regroupées, prix vide jamais envoyé en mise à
jour, création sans prix possible, aucune confirmation en plus (faux site, aucun réseau)."""

import pytest

from src.utils.agora.fiche import FicheSite
from src.utils.prestashop.site import BlocMaj, Referentiels


class _Client:
    def __init__(self, env='production'):
        self.environnement = env
        self.url = 'https://dev.exemple.fr'


class _Site:
    def __init__(self, env='production', blocs=None):
        self.client = _Client(env)
        self.blocs = blocs or []
        self.ecrits = []

    def comparer_fiche(self, id_produit, fiche):
        return self.blocs

    def mettre_a_jour_fiche(self, id_produit, fiche, blocs, id_categorie):
        self.ecrits.append(list(blocs))
        return list(blocs)


def _blocs():
    return [
        BlocMaj('nom', "Nom", "Joint de hublot", "Joint de hublot AWO/D 7012"),
        BlocMaj('description', "Description", "<p>a</p>", "<p>a b</p>"),
        BlocMaj('metas', "Méta title et description", "T\nD", "T2\nD"),
        BlocMaj('prix', "Prix", "35,88 € TTC (29,90 € HT)", "35,88 € TTC (29,90 € HT)"),
        BlocMaj('poids', "Poids", "0,8 kg", "0,65 kg"),
        BlocMaj('ean', "Code EAN", "123", "123"),
        BlocMaj('categorie', "Catégorie", "Lave-linge > Joints", "Lave-linge > Joints de hublot"),
    ]


def _fiche(prix=35.88):
    return FicheSite(code='WHI1', nom='Joint de hublot AWO/D 7012', libelle='Joint', reference='C1',
                     prix_ttc=prix, categorie='Lave-linge > Joints de hublot', description='<p>a b</p>',
                     meta_title='T2', meta_description='D')


@pytest.fixture
def synchrone(monkeypatch):
    """Les tâches de fond s'exécutent tout de suite."""
    from src.ui import agora_fiche

    def lancer(fonction, suite, fenetre=None):
        try:
            resultat, erreur = fonction(), ''
        except Exception as e:
            resultat, erreur = None, str(e)
        suite(resultat, erreur)
    monkeypatch.setattr(agora_fiche, 'lancer_tache', lancer)


def _maj(qapp, site, fiche=None, id_categorie=12, **kw):
    from src.ui.prestashop_envoi import MiseAJourFicheDialog
    d = MiseAJourFicheDialog(None, site, 4321, fiche or _fiche(), id_categorie, **kw)
    d.show()
    qapp.processEvents()
    return d


def test_modifies_precoches_y_compris_nom_et_description(qapp, synchrone):
    d = _maj(qapp, _Site(blocs=_blocs()))
    assert d._choisis() == ['nom', 'description', 'metas', 'poids', 'categorie']
    assert 'prix' not in d.par_cle and 'ean' not in d.par_cle          # identiques regroupés
    assert d.detail_identiques.isHidden()
    d.voir_identiques.click()
    assert not d.detail_identiques.isHidden()
    assert d.bouton.text() == "Mettre à jour 5 champs en production"
    assert "Nom, Description" in d.etat.text()
    d.close()


def test_decocher_estompe_la_carte(qapp, synchrone):
    d = _maj(qapp, _Site(blocs=_blocs()))
    carte = d.par_cle['nom']
    assert carte.etat() == 'on' and carte.sort.text() == "sera envoyé"
    carte.case.setChecked(False)
    assert carte.etat() == 'off' and carte.sort.text() == "reste tel quel sur le site"
    assert carte.corps_widget.graphicsEffect() is not None
    d._cocher_tout(False)
    assert not d.bouton.isEnabled() and d.bouton.text() == "Mettre à jour"
    d._cocher_tout(True)
    assert len(d._choisis()) == 5
    d.close()


def test_prix_vide_et_categorie_inconnue_jamais_envoyes(qapp, synchrone):
    blocs = _blocs()
    blocs[3] = BlocMaj('prix', "Prix", "35,88 € TTC (29,90 € HT)", "")
    d = _maj(qapp, _Site(blocs=blocs), fiche=_fiche(prix=None), id_categorie=None)
    for cle in ('prix', 'categorie'):
        carte = d.par_cle[cle]
        assert not carte.case.isEnabled() and not carte.choisie()
        assert "conservé" in carte.sort.text()
    assert 'prix' not in d._choisis() and 'categorie' not in d._choisis()
    d.close()


def test_mise_a_jour_sans_confirmation_puis_envoye(qapp, synchrone, monkeypatch):
    import src.utils.boites as boites
    monkeypatch.setattr(boites, 'demander_oui_non', lambda *a, **k: pytest.fail("confirmation inattendue"))
    resumes = []
    site = _Site(blocs=_blocs())
    d = _maj(qapp, site, apres=resumes.append)
    d.par_cle['metas'].case.setChecked(False)
    d.bouton.click()
    assert site.ecrits == [['nom', 'description', 'poids', 'categorie']]
    assert resumes == ["Nom, Description, Poids, Catégorie"]
    assert d.par_cle['nom'].etat() == 'envoye' and d.par_cle['metas'].etat() == 'off'
    assert not d.bouton.isEnabled() and d.bouton.text() == "Mise à jour faite"
    d.close()


def test_identique_rien_a_envoyer(qapp, synchrone):
    d = _maj(qapp, _Site(env='dev', blocs=[BlocMaj('nom', "Nom", "A", "A")]))
    assert not d.bouton.isEnabled() and "rien à envoyer" in d.etat.text()
    d.close()


def test_fiche_illisible(qapp, monkeypatch):
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche, 'lancer_tache', lambda f, suite, fen=None: suite(None, "HTTP 500"))
    d = _maj(qapp, _Site())
    assert "illisible" in d.etat.text() and not d.bouton.isEnabled()
    d.close()


def test_description_apercu_et_code(qapp, synchrone):
    d = _maj(qapp, _Site(blocs=_blocs()))
    carte = d.par_cle['description']
    avant, apres = carte.panneaux
    assert '<p>' not in apres.toPlainText() and 'a b' in apres.toPlainText()
    carte.boutons_vue[1].click()                                   # « Code HTML »
    assert '<p>a b</p>' in apres.toPlainText()
    d.close()


# --- Création -------------------------------------------------------------------------------
def _creation(qapp, fiche, env='production', creer=lambda: None):
    from src.ui.prestashop_envoi import CreationFicheDialog
    classement = {"Catégorie": fiche.categorie, "Fabricant": "Whirlpool", "Type d'appareil": "",
                  "Type de pièce": "Joint", "Poids": "", "Code EAN": ""}
    d = CreationFicheDialog(None, _Site(env), fiche, classement, avec_cover=True, creer=creer)
    d.show()
    qapp.processEvents()
    return d


def test_creation_sans_prix_signalee(qapp):
    appels = []
    d = _creation(qapp, _fiche(prix=None), creer=lambda: appels.append(1))
    assert d.bouton.isEnabled() and d.bouton.text() == "Créer en production (désactivée)"
    prix = next(c for c in d.cartes if c.cle == 'prix')
    assert prix.pastille.text() == "Sans prix"
    d.bouton.click()
    assert appels == [1] and not d.bouton.isEnabled()
    d.refusee("price : invalide")
    assert d.bouton.isEnabled() and "non créée" in d.etat.text()
    d.creee(77, '')
    assert d.bouton.text() == "Créée : n° 77" and all(c.etat() == 'envoye' for c in d.cartes)
    d.close()


def test_creation_avec_prix(qapp):
    d = _creation(qapp, _fiche(), env='dev')
    prix = next(c for c in d.cartes if c.cle == 'prix')
    assert prix.pastille.text() == "Nouveau"
    assert d.bouton.text() == "Créer en dev (désactivée)"
    d.close()


def test_rendu_avec_le_style_global(qapp, synchrone):
    from src.ui.style_manager import StyleManager
    ancien = qapp.styleSheet()
    qapp.setStyleSheet(StyleManager.get_modern_style())
    try:
        d = _maj(qapp, _Site(blocs=_blocs()))
        assert not d.grab().isNull()
        d.close()
        c = _creation(qapp, _fiche(prix=None))
        assert not c.grab().isNull()
        c.close()
    finally:
        qapp.setStyleSheet(ancien)


# --- Depuis la fenêtre « Fiche PrestaShop et Cogilog » --------------------------------------
@pytest.fixture
def fiche_site(qapp, monkeypatch):
    from PyQt5.QtWidgets import QWidget
    from src.ui import agora_fiche
    monkeypatch.setattr(agora_fiche.FicheSiteDialog, '_charger_site', lambda self: None)
    monkeypatch.setattr('src.utils.prestashop.client.lire_dossier_admin', lambda *a: '')
    fenetre = QWidget()

    class _Export:
        appels = []

        def exporter_csv_fiche(self, recherche, code, id_produit=None):
            self.appels.append(code)
            return 'genere'
    fenetre.export_manager = _Export()
    fiche = FicheSite(code='SCS1', nom='Relais', libelle='Relais', reference='C1', prix_ttc=None,
                      categorie='Relais - Réfrigérateur', description='<p>x</p>')
    d = agora_fiche.FicheSiteDialog(fenetre, fiche, {}, recherche='C1', site=_Site('production'))
    d._garde = fenetre
    d.show()
    d._site_lu((Referentiels(categories={'Relais - Réfrigérateur': 157}, fabricants={'Beko': 6},
                             types_piece={'Relais': 366}), []), '')
    yield d
    if d.isVisible():
        d.close()


def test_prix_facultatif_a_la_creation_seulement(fiche_site):
    d = fiche_site
    d.champ_categorie.setEditText('Relais - Réfrigérateur')
    for texte in ('', '0'):
        d.champ_prix.setText(texte)
        assert d._verifier(d._relever())                         # création : sans prix accepté
        assert not d._verifier(d._relever(), pour_maj=True)      # mise à jour : prix obligatoire
        assert "création seulement" in d.prix_ht.text()
    d.champ_prix.setText('10/')
    assert not d._verifier(d._relever())


def test_creer_ouvre_le_recapitulatif_sans_oui_non(fiche_site, monkeypatch):
    import src.utils.boites as boites
    from src.ui.prestashop_envoi import CreationFicheDialog
    monkeypatch.setattr(boites, 'demander_oui_non', lambda *a, **k: pytest.fail("confirmation inattendue"))
    d = fiche_site
    d.champ_categorie.setEditText('Relais - Réfrigérateur')
    d.champ_type_piece.setEditText('Relais')
    d.champ_prix.setText('')
    lances = []
    monkeypatch.setattr(d, '_creer', lambda f, id_cat: lances.append((f.code, id_cat)))
    d.creer()
    envoi = d.dialogue_envoi
    assert isinstance(envoi, CreationFicheDialog) and envoi.isVisible()
    envoi.bouton.click()
    assert lances == [('SCS1', 157)]
    d._cree(d._relever(), None, "price : invalide")              # refus : la fenêtre d'envoi le dit
    assert envoi.isVisible() and envoi.bouton.isEnabled() and "non créée" in envoi.etat.text()
    d._cree(d._relever(), (88, ''), '')                          # créée : tout se ferme
    assert not d.isVisible()
    assert d._dialogue_envoi() is None or not d._dialogue_envoi().isVisible()


# --- Traitement visible : lecture, mise à jour, création ------------------------------------
@pytest.fixture
def differe(monkeypatch):
    """Les tâches de fond attendent : on voit la fenêtre pendant l'échange avec le site."""
    from src.ui import agora_fiche
    attente = []
    monkeypatch.setattr(agora_fiche, 'lancer_tache',
                        lambda fonction, suite, fenetre=None: attente.append((fonction, suite)))

    def terminer():
        fonction, suite = attente.pop(0)
        suite(fonction(), '')
    return terminer


def _en_cours(d, texte):
    from src.ui.style_manager import StyleManager
    assert d.traitement.actif and not d.bouton.isEnabled()
    assert d.bouton.text().strip() == texte
    assert not d.barre_traitement.isHidden()
    style = (StyleManager.PRODUCTION_ACTION_BUTTON_EN_COURS if d.env == 'production'
             else StyleManager.PRIMARY_ACTION_BUTTON_EN_COURS)
    assert d.bouton.styleSheet() == style


def _fini(d):
    assert not d.traitement.actif and d.barre_traitement.isHidden()


def test_lecture_puis_mise_a_jour_visibles(qapp, differe):
    from src.ui.style_manager import StyleManager
    d = _maj(qapp, _Site(blocs=_blocs()))
    _en_cours(d, "Lecture…")
    assert "Lecture de la fiche en ligne" in d.etat.text()
    differe()                                                   # fiche en ligne lue
    _fini(d)
    assert d.bouton.isEnabled() and d.bouton.styleSheet() == StyleManager.PRODUCTION_ACTION_BUTTON
    d.bouton.click()
    _en_cours(d, "Mise à jour…")
    assert all(not c.case.isEnabled() for c in d.par_cle.values())     # choix figés
    differe()                                                   # écrit
    _fini(d)
    assert d.bouton.text() == "Mise à jour faite" and d.par_cle['nom'].etat() == 'envoye'
    d.close()


def test_mise_a_jour_refusee_rend_la_main(qapp, monkeypatch):
    from src.ui import agora_fiche
    attente = []
    monkeypatch.setattr(agora_fiche, 'lancer_tache', lambda f, suite, fen=None: attente.append((f, suite)))
    d = _maj(qapp, _Site(env='dev', blocs=_blocs()))
    f, suite = attente.pop(0)
    suite(f(), '')
    d.bouton.click()
    _en_cours(d, "Mise à jour…")
    attente.pop(0)[1](None, "HTTP 401")
    _fini(d)
    assert d.bouton.isEnabled() and "refusée" in d.etat.text()
    assert d.par_cle['nom'].case.isEnabled() and not d.par_cle['categorie'].raison
    d.close()


def test_creation_visible(qapp):
    d = _creation(qapp, _fiche(), env='dev')
    d.bouton.click()
    _en_cours(d, "Création…")
    d.refusee("price : invalide")
    _fini(d)
    assert d.bouton.isEnabled() and d.bouton.text() == "Créer en dev (désactivée)"
    d.bouton.click()
    d.creee(12)
    _fini(d)
    assert d.bouton.text() == "Créée : n° 12"
    d.close()


def test_fabricant_modifie_precoche_et_envoye(qapp, synchrone):
    site = _Site(blocs=_blocs() + [BlocMaj('fabricant', "Fabricant", "Electrolux", "Whirlpool")])
    d = _maj(qapp, site)
    assert 'fabricant' in d._choisis() and not d.par_cle['fabricant'].raison
    d._valider()
    assert 'fabricant' in site.ecrits[0]
    d.close()
