"""
Tests unitaires pour ImportExportService
Validation des opérations d'import/export sans régression
"""

import pytest
from unittest.mock import Mock, patch

from src.services.import_export_service import ImportExportService


@pytest.mark.unit
@pytest.mark.critical
class TestImportExportService:
    """Tests critiques pour ImportExportService"""

    @pytest.fixture
    def mock_parent_window(self):
        """Fixture fenêtre parent mockée"""
        parent = Mock()

        # Mock tous les services requis
        parent.export_manager = Mock()
        parent.import_manager = Mock()
        parent.db_manager = Mock()
        parent.user_interaction_service = Mock()
        parent.dialog_service = Mock()
        parent.file_processing_service = Mock()
        parent.table_controller = Mock()
        parent.undo_manager = Mock()

        return parent

    @pytest.fixture
    def import_export_service(self, mock_parent_window, qapp):
        """Fixture service d'import/export"""
        service = ImportExportService(
            parent_window=mock_parent_window,
            parent=None
        )

        # Initialiser les services
        service.initialize_services()

        return service

    def test_service_initialization(self, import_export_service, mock_parent_window):
        """Test initialisation du service"""
        assert import_export_service.parent_window == mock_parent_window
        assert import_export_service.export_manager == mock_parent_window.export_manager
        assert import_export_service.import_manager == mock_parent_window.import_manager
        assert import_export_service.db_manager == mock_parent_window.db_manager

    def test_initialize_services(self, mock_parent_window):
        """Test initialisation des références de services"""
        service = ImportExportService(mock_parent_window)

        # Après initialisation, les services sont injectés depuis parent_window
        service.initialize_services()
        assert service.export_manager == mock_parent_window.export_manager
        assert service.import_manager == mock_parent_window.import_manager

    def test_export_data(self, import_export_service):
        """Test export de données principal"""
        # Test avec export_manager disponible
        import_export_service.export_data()
        import_export_service.export_manager.export_data.assert_called_once()

    def test_export_data_no_manager(self, mock_parent_window):
        """Test export sans export_manager disponible"""
        mock_parent_window.export_manager = None
        service = ImportExportService(mock_parent_window)
        service.initialize_services()

        # Ne doit pas lever d'exception
        service.export_data()

    def test_import_file_csv(self, import_export_service):
        """Test import fichier CSV"""
        test_file = "/tmp/test.csv"

        with patch('src.services.import_export_service.choisir_fichier_a_ouvrir', side_effect=lambda p, t, d, f, sur_chemin, **_: sur_chemin(test_file)):
            with patch.object(import_export_service, '_process_import_file') as mock_process:
                import_export_service.import_file()

                mock_process.assert_called_once_with(test_file)

    def test_import_file_pdf(self, import_export_service):
        """Test import fichier PDF"""
        test_file = "/tmp/test.pdf"

        with patch('src.services.import_export_service.choisir_fichier_a_ouvrir', side_effect=lambda p, t, d, f, sur_chemin, **_: sur_chemin(test_file)):
            with patch.object(import_export_service, 'import_pdf_from_path') as mock_import:
                import_export_service.import_file()

                mock_import.assert_called_once_with(test_file)

    def test_import_file_cancelled(self, import_export_service):
        """Test import fichier annulé"""
        with patch('PyQt5.QtWidgets.QFileDialog.getOpenFileName', return_value=("", "")):
            with patch.object(import_export_service, '_process_import_file') as mock_process:
                import_export_service.import_file()

                # Aucun traitement ne doit être lancé
                mock_process.assert_not_called()

    def test_import_csv_from_path_with_import_manager(self, import_export_service):
        """Import CSV (glisser/déposer) : délègue à ImportManager.import_files
        avec ouverture du dialogue et callback de fin d'import."""
        test_file = "/tmp/test.csv"

        with patch('os.path.exists', return_value=True):
            import_export_service.import_csv_from_path(test_file)

        # ImportManager.import_files appelé avec le fichier, le dialogue et le callback
        import_export_service.import_manager.import_files.assert_called_once()
        args, kwargs = import_export_service.import_manager.import_files.call_args
        assert args[0] == [test_file]
        assert kwargs.get('show_dialog') is True
        assert kwargs.get('callback') == import_export_service.parent_window._on_import_complete

    def test_import_csv_from_path_no_file(self, import_export_service):
        """Test import CSV avec fichier inexistant"""
        test_file = "/tmp/nonexistent.csv"

        with patch('os.path.exists', return_value=False):
            import_export_service.import_csv_from_path(test_file)

            # ImportManager ne doit pas être appelé
            import_export_service.import_manager.import_file.assert_not_called()

    def test_import_pdf_from_path(self, import_export_service):
        """Import PDF : délègue à FileProcessingService.import_pdf_files"""
        test_file = "/tmp/test.pdf"

        import_export_service.import_pdf_from_path(test_file)

        # Vérifier que FileProcessingService a été appelé
        import_export_service.file_processing_service.import_pdf_files.assert_called_once_with(test_file)

    def test_import_pdf_from_path_no_service(self, import_export_service):
        """Test import PDF sans FileProcessingService"""
        import_export_service.file_processing_service = None
        test_file = "/tmp/test.pdf"

        # Ne doit pas lever d'exception
        import_export_service.import_pdf_from_path(test_file)

    def test_process_import_file_csv(self, import_export_service):
        """Test traitement fichier CSV"""
        test_file = "/tmp/test.csv"

        with patch.object(import_export_service, 'import_csv_from_path') as mock_import:
            import_export_service._process_import_file(test_file)

            mock_import.assert_called_once_with(test_file)

    def test_process_import_file_pdf(self, import_export_service):
        """Test traitement fichier PDF"""
        test_file = "/tmp/test.pdf"

        with patch.object(import_export_service, 'import_pdf_from_path') as mock_import:
            import_export_service._process_import_file(test_file)

            mock_import.assert_called_once_with(test_file)

    def test_process_import_file_unsupported(self, import_export_service):
        """Test traitement fichier non supporté"""
        test_file = "/tmp/test.txt"

        # Ne doit pas lever d'exception
        import_export_service._process_import_file(test_file)
