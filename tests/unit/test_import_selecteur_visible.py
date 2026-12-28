"""
Tests — Le sélecteur « Importer un fichier » est dessiné par Qt

Signalement de l'utilisateur (2026-12-04) : le bouton « Importer » ouvrait un
sélecteur natif macOS resté invisible (100×30 px, jamais activé) qui bloquait la
fenêtre. Même remède qu'Agora et l'export de l'application : natif=False. Le
sélecteur s'ouvre dans le dernier dossier d'import, comme le faisait le natif.
"""

import os

import pytest

from src.services import import_export_service as ies
from src.utils.qt_imports import QFileDialog
from src.utils.reglages import reglages_application


pytestmark = pytest.mark.usefixtures('qapp')


@pytest.fixture
def service(monkeypatch):
    s = ies.ImportExportService.__new__(ies.ImportExportService)
    s.parent_window = None
    s._service_name = 'ImportExportService'
    s.importes = []
    monkeypatch.setattr(s, 'import_pdf_from_path', lambda chemin: s.importes.append(chemin),
                        raising=False)
    monkeypatch.setattr(s, '_process_import_file', lambda chemin: s.importes.append(chemin),
                        raising=False)
    reglages_application().remove(ies._CLE_DOSSIER_IMPORT)
    yield s
    reglages_application().remove(ies._CLE_DOSSIER_IMPORT)


def _dialogue(qapp):
    return [d for d in qapp.topLevelWidgets()
            if isinstance(d, QFileDialog) and d.isVisible()][-1]


def test_selecteur_dessine_par_qt_et_import_a_la_validation(service, qapp, tmp_path):
    pdf = tmp_path / "C00308019.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    reglages_application().setValue(ies._CLE_DOSSIER_IMPORT, str(tmp_path))

    service._safe_import_file()
    dlg = _dialogue(qapp)
    assert dlg.testOption(QFileDialog.DontUseNativeDialog)        # jamais le natif
    assert dlg.isModal()
    assert os.path.samefile(dlg.directory().absolutePath(), tmp_path)   # dernier dossier

    dlg.selectFile(str(pdf))
    dlg.accept()
    qapp.processEvents()
    assert service.importes == [str(pdf)]
    assert reglages_application().value(ies._CLE_DOSSIER_IMPORT) == str(tmp_path)


def test_dossier_initial_sans_memoire_ou_dossier_disparu(tmp_path):
    attendu = os.path.expanduser('~/Desktop')
    if not os.path.isdir(attendu):
        attendu = os.path.expanduser('~')
    reglages_application().remove(ies._CLE_DOSSIER_IMPORT)
    assert ies.dossier_import_initial() == attendu
    reglages_application().setValue(ies._CLE_DOSSIER_IMPORT, str(tmp_path / "parti"))
    assert ies.dossier_import_initial() == attendu
    reglages_application().remove(ies._CLE_DOSSIER_IMPORT)
