"""Quotas Agora / EveryParts dans la barre d'état (src/ui/quotas_barre_etat.py)."""

import os
from pathlib import Path

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QLabel, QStatusBar

from src.ui.quotas_barre_etat import QuotasBarreEtat, niveau, quota_everyparts, quotas_agora
from src.ui.style_manager import StyleManager
from src.utils.agora.client import APPAREILS, INFO
from src.utils.agora.stockage import BaseAgora
from src.utils.everyparts.base import BaseEveryParts
from src.utils.everyparts.client import ConfigAbsente


def test_niveau():
    assert niveau(0, 2) == 'epuise'
    assert niveau(2, 2) == 'bas'
    assert niveau(3, 2) == 'ok'


def test_quotas_agora_lus_en_local(tmp_path):
    base = BaseAgora(str(tmp_path / 'agora.db'))
    for _ in range(3):
        base.compter_appel(APPAREILS)
    base.marquer_epuise(INFO)
    assert quotas_agora(base, cle='k') == {APPAREILS: (7, 10), INFO: (0, 10)}


def test_quotas_agora_sans_cle(monkeypatch):
    monkeypatch.setattr('src.utils.agora.client.lire_cle', lambda *a: None)
    assert quotas_agora() is None


def test_quota_everyparts(tmp_path):
    base = BaseEveryParts(str(tmp_path / 'ep.db'))
    for _ in range(4):
        base.noter_appel('GET', 'x')
    assert quota_everyparts(base, configure=lambda: ('u', 'j', 500)) == (496, 500)

    def absente():
        raise ConfigAbsente("non configurée")
    assert quota_everyparts(base, configure=absente) is None


def _clic(label):
    for t in (QEvent.MouseButtonPress,):
        label.mousePressEvent(QMouseEvent(t, QPoint(2, 2), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))


def test_widget_logos_couleurs_infobulles_et_clic(qapp, tmp_path):
    qapp.setStyleSheet(StyleManager.get_modern_style())
    ouverts = []
    w = QuotasBarreEtat(lambda: ouverts.append('agora'), lambda: ouverts.append('ep'),
                        lire_agora=lambda: {APPAREILS: (7, 10), INFO: (1, 10)},
                        lire_everyparts=lambda: (4812, 5000))
    assert 'logo_agora.png' in w.agora.text() and 'logo_everyparts.png' in w.everyparts.text()
    assert '>7<' in w.agora.text() and '>1<' in w.agora.text() and '>4 812<' in w.everyparts.text()
    assert StyleManager.COULEURS_QUOTA['bas'] in w.agora.text()            # prix : 1 restant
    assert 'Agora' not in w.agora.text() and 'EveryParts' not in w.everyparts.text()
    assert 'Appareils compatibles : 7/10 restants' in w.agora.toolTip()
    assert 'Prix et disponibilité : 1/10 restant' in w.agora.toolTip()
    assert '4 812 appels restants sur 5 000' in w.everyparts.toolTip()
    _clic(w.agora)
    _clic(w.everyparts)
    assert ouverts == ['agora', 'ep']

    # Rendu dans une barre d'état, à côté de la version (vérification visuelle)
    barre = QStatusBar()
    barre.addPermanentWidget(w)
    version = QLabel("v3.115.0")
    version.setStyleSheet("color: #90a4ae; font-size: 11px; padding: 0 6px 0 2px;")
    barre.addPermanentWidget(version)
    barre.resize(420, 26)
    barre.show()
    qapp.processEvents()
    rendus = Path(os.environ.get('AUTOFILL_RENDUS') or tmp_path)
    rendus.mkdir(parents=True, exist_ok=True)
    barre.grab().save(str(rendus / 'quotas_barre_etat.png'))
    barre.close()


def test_widget_plateforme_non_configuree_masquee(qapp):
    w = QuotasBarreEtat(lambda: None, lambda: None,
                        lire_agora=lambda: None, lire_everyparts=lambda: (0, 500))
    assert w.agora.isHidden() and not w.everyparts.isHidden()
    assert StyleManager.COULEURS_QUOTA['epuise'] in w.everyparts.text()


def test_widget_base_illisible_ne_plante_pas(qapp):
    def casse():
        raise OSError("disque")
    w = QuotasBarreEtat(lambda: None, lambda: None, lire_agora=casse, lire_everyparts=casse)
    assert w.agora.isHidden() and w.everyparts.isHidden()
