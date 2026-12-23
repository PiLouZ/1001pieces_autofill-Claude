"""Aperçus de fiche avec le CSS du site : à l'écran seulement, réglage enregistré."""

import pytest

from src.utils.apercu_site import (
    CSS_SITE_PAR_DEFAUT, afficher_comme_site, blocs_en_tableaux, css_personnalise)

ENCADRE = ('<div>avant</div><div class="alert alert-info"><h3>Informations :</h3>'
           '<div>Puissance : 1250 W</div></div><div>après</div>')


def test_encadre_devient_un_tableau():
    assert blocs_en_tableaux(ENCADRE) == (
        '<div>avant</div><table width="100%" cellspacing="0"><tr><td class="alert alert-info">'
        '<h3>Informations :</h3><div>Puissance : 1250 W</div></td></tr></table><div>après</div>')


@pytest.mark.parametrize("html", [
    '', 'texte', '<div class="class_perso3">x</div>', '<div class="alertes">x</div>',
    '<div class="alert alert-info">jamais refermé', '</div><b>x</b>',
])
def test_autres_blocs_inchanges(html):
    assert blocs_en_tableaux(html) == html


def test_encadres_imbriques():
    rendu = blocs_en_tableaux("<div class='class_perso5'><div class='alert'>x</div></div>")
    assert rendu.count('<table') == rendu.count('</table>') == 2 and '<div' not in rendu


def test_css_par_defaut_enregistre_vide():
    assert css_personnalise(CSS_SITE_PAR_DEFAUT + '\n') == ''
    assert css_personnalise('  ') == css_personnalise(None) == css_personnalise(12) == ''
    assert css_personnalise(' a { color: red; } ') == 'a { color: red; }'


def _couleur(navigateur, texte):
    curseur = navigateur.document().find(texte)
    assert not curseur.isNull(), texte
    return curseur.charFormat().foreground().color().name()


def test_couleurs_du_site(qapp):
    from PyQt5.QtWidgets import QTextBrowser
    vue = QTextBrowser()
    afficher_comme_site(vue, '<h2 class="class_perso1">Relais</h2>' + ENCADRE)
    assert _couleur(vue, 'Relais') == '#4bbfae'
    assert _couleur(vue, 'Puissance') == '#26416b'
    afficher_comme_site(vue, '<h2 class="class_perso1">Relais</h2>', '.class_perso1 { color: #ff0000; }')
    assert _couleur(vue, 'Relais') == '#ff0000'


@pytest.fixture
def config(qapp, tmp_path, monkeypatch):
    from src.services import export_config_service as module
    monkeypatch.setattr(module.ExportConfigService, '_resolve_config_path',
                        staticmethod(lambda: str(tmp_path / 'export_config.json')))
    return module.ExportConfigService()


def test_reglage_dans_la_configuration(config):
    from src.services.export_config_service import ExportConfigService
    from src.ui.export_config_dialog import ExportConfigDialog
    d = ExportConfigDialog(config)
    onglet = d.fiche_tab
    assert onglet.css_input.toPlainText() == CSS_SITE_PAR_DEFAUT
    assert not onglet.css_defaut_btn.isEnabled()
    assert d._collect_config()['css_apercu'] == ''

    html_avant = onglet.apercu()
    onglet.css_input.setPlainText('.class_perso3 { color: #ff0000; }')
    assert _couleur(onglet.preview, 'Code produit') == '#ff0000'      # aperçu en direct
    assert onglet.apercu() == html_avant                             # HTML de la fiche inchangé
    assert config.save_config(d._collect_config())
    assert ExportConfigService().get_css_apercu() == '.class_perso3 { color: #ff0000; }'

    onglet.css_defaut_btn.click()
    assert d._collect_config()['css_apercu'] == ''
    d.deleteLater()


def test_ancienne_configuration_sans_css(config):
    ancienne = config.get_config()
    del ancienne['css_apercu']
    assert config.save_config(ancienne) and config.get_css_apercu() == ''
