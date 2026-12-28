"""
Service centralisé pour les opérations d'import et d'export
Extrait de main_refactored.py pour centraliser la logique d'import/export
"""

import os
from ..utils.qt_imports import pyqtSignal

from ..core.logger import app_logger
from .base_service import BaseService, service_operation, safe_operation
from ..utils.boites import choisir_fichier_a_ouvrir
from ..utils.reglages import reglages_application

_CLE_DOSSIER_IMPORT = 'import/dernier_dossier'


def dossier_import_initial() -> str:
    """Dossier où s'ouvre le sélecteur d'import : le dernier utilisé s'il existe
    encore (comme le faisait le sélecteur natif), sinon le Bureau."""
    dossier = reglages_application().value(_CLE_DOSSIER_IMPORT, '') or ''
    if dossier and os.path.isdir(dossier):
        return dossier
    bureau = os.path.expanduser('~/Desktop')
    return bureau if os.path.isdir(bureau) else os.path.expanduser('~')


def memoriser_dossier_import(chemin: str):
    dossier = os.path.dirname(chemin or '')
    if dossier:
        reglages_application().setValue(_CLE_DOSSIER_IMPORT, dossier)

class ImportExportService(BaseService):
    """Service centralisé pour les opérations d'import et d'export"""

    # Signaux pour notifier les changements
    export_completed = pyqtSignal(str)   # chemin_fichier_exporté
    operation_progress = pyqtSignal(int)  # pourcentage

    def __init__(self, parent_window, parent=None):
        super().__init__(parent_window=parent_window, parent=parent)

        # Services requis pour l'injection automatique (seulement les essentiels disponibles)
        self._required_services = [
            'export_manager', 'db_manager',
            'import_manager', 'file_processing_service'
        ]

    @property
    def table_controller(self):
        """Lu au besoin : la fenêtre crée le tableau après ce service."""
        return getattr(self.parent_window, 'table_controller', None)

    def initialize_services(self):
        """Initialiser les références aux services depuis la fenêtre parent"""
        # Utiliser l'injection automatique de BaseService
        self.inject_required_services()
        self.log_operation("initialize_services", "ImportExportService services initialisés", "debug")

    # ================================
    # MÉTHODES D'EXPORT
    # ================================

    @service_operation("export_donnees")
    def export_data(self):
        """Point d'entrée principal pour export avec sélection de format"""
        if not self.export_manager:
            self.handle_error(Exception("ExportManager non disponible"), "export_data")
            return

        # Déléguer à l'ExportManager
        self.export_manager.export_data()

    # ================================
    # MÉTHODES D'IMPORT
    # ================================

    def import_file(self):
        """Dialogue de sélection de fichiers et délégation à ImportManager"""
        return self._safe_import_file()

    @safe_operation("import_file_dialog")
    def _safe_import_file(self):
        """Helper sécurisé pour dialogue import"""
        # Rappel à la validation (boîte modale non bloquante, jamais de boucle imbriquée)
        def _suite(file_path):
            # Même garde que @safe_operation("import_file_dialog") de la méthode
            # (le décorateur, écrit pour une méthode, ne s'applique pas à ce rappel)
            try:
                memoriser_dossier_import(file_path)
                # Déléguer au système d'import approprié
                if file_path.lower().endswith('.pdf'):
                    self.import_pdf_from_path(file_path)
                else:
                    self._process_import_file(file_path)
            except Exception as e:
                app_logger.error(f"{self._service_name}.Erreur import_file_dialog: {e}")

        # Sélecteur dessiné par Qt (natif=False) : le natif macOS, ouvert depuis la
        # barre d'outils ou la barre de menus, pouvait rester invisible tout en
        # bloquant la fenêtre (même remède qu'Agora et l'export de l'application)
        choisir_fichier_a_ouvrir(self.parent_window, 'Importer un fichier', dossier_import_initial(), 'Fichiers supportés (*.csv *.xlsx *.json *.pdf);;Fichiers CSV (*.csv);;Fichiers Excel (*.xlsx);;Fichiers JSON (*.json);;Fichiers PDF (*.pdf)', _suite,
                                 natif=False)

    def import_csv_from_path(self, file_path: str):
        """Import CSV par glisser/déposer avec fallback legacy"""
        return self._safe_import_csv_from_path(file_path)

    @safe_operation("import_csv_path")
    def _safe_import_csv_from_path(self, file_path: str):
        """Helper sécurisé pour import CSV"""
        if not os.path.exists(file_path):
            app_logger.error(f"Fichier non trouvé: {file_path}")
            return

        if self.import_manager:
            app_logger.info(f"Import CSV via ImportManager: {file_path}")
            self.import_manager.import_files(
                [file_path],
                show_dialog=True,
                callback=self.parent_window._on_import_complete
            )
        else:
            app_logger.error("ImportManager non disponible")

    def import_pdf_from_path(self, file_path: str):
        """Délégation au FileProcessingService"""
        return self._safe_import_pdf_from_path(file_path)

    @safe_operation("import_pdf_path")
    def _safe_import_pdf_from_path(self, file_path: str):
        """Helper sécurisé pour import PDF"""
        if self.file_processing_service:
            self.file_processing_service.import_pdf_files(file_path)
        else:
            app_logger.error("FileProcessingService non disponible")

    # ================================
    # MÉTHODES DE SUPPORT
    # ================================

    def _process_import_file(self, file_path: str):
        """Traiter un fichier d'import selon son extension"""
        return self._safe_process_import_file(file_path)

    @safe_operation("process_import_file")
    def _safe_process_import_file(self, file_path: str):
        """Helper sécurisé pour traitement fichier import"""
        ext = os.path.splitext(file_path)[1].lower()

        if ext == '.csv':
            self.import_csv_from_path(file_path)
        elif ext in ['.xlsx', '.xls']:
            # Dette technique connue : import Excel non implémenté (cf. CLAUDE.md).
            # Formats supportés à ce jour : CSV et PDF.
            app_logger.warning("Import Excel non supporté (dette technique connue) : utilisez CSV ou PDF")
        elif ext == '.json':
            # Dette technique connue : import JSON non implémenté (cf. CLAUDE.md).
            app_logger.warning("Import JSON non supporté (dette technique connue) : utilisez CSV ou PDF")
        elif ext == '.pdf':
            self.import_pdf_from_path(file_path)
        else:
            app_logger.error(f"Format de fichier non supporté: {ext}")

    # ================================
    # MÉTHODES HÉRITÉES (À ADAPTER)
    # ================================
