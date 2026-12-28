"""
Tests — Export portable de l'application (export_app.py, v3.90.0)

Couvre : liste blanche (rien de lourd ni de personnel ne part), fichiers de test
d'import, réglages d'export vidés de leur chemin local, instantané de la base
(WAL inclus), dépendances épinglées sans outils de développement, Python
embarqué Windows (._pth), lanceurs .bat, décompression des wheels, archive zip
(droits conservés), nettoyage en cas d'échec, et le service d'interface.
"""

import importlib.util
import json
import os
import sqlite3
import stat
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def exp():
    spec = importlib.util.spec_from_file_location('export_app_teste', RACINE / 'export_app.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ─── Liste blanche ───────────────────────────────────────────────────────────

class TestCopieListeBlanche:

    def test_seuls_les_fichiers_utiles_sont_copies(self, exp, tmp_path):
        nb = exp._copy_source(tmp_path)
        assert nb > 50
        racine = {p.name for p in tmp_path.iterdir()}
        assert racine == {'run.py', 'app_icon.png', 'requirements.txt', 'docs', 'src'}
        assert [p.name for p in (tmp_path / 'docs').iterdir()] == ['guide_utilisation.html']

    def test_src_sans_cache_ni_fichier_systeme(self, exp, tmp_path):
        exp._copy_source(tmp_path)
        fichiers = [p for p in (tmp_path / 'src').rglob('*') if p.is_file()]
        assert fichiers and all(p.suffix in ('.py', '.png') for p in fichiers)
        assert not any('__pycache__' in p.parts for p in fichiers)

    def test_logos_des_plateformes_copies(self, exp, tmp_path):
        """Logos des boutons (src/ui/logos/) : sans eux, boutons et historique sans logo."""
        exp._copy_source(tmp_path)
        attendus = {p.name for p in (RACINE / 'src' / 'ui' / 'logos').glob('*.png')}
        assert attendus and {p.name for p in (tmp_path / 'src' / 'ui' / 'logos').glob('*.png')} == attendus

    def test_tout_le_code_est_copie(self, exp, tmp_path):
        """Aucun module de src/ oublié (sinon l'application ne démarre pas)."""
        exp._copy_source(tmp_path)
        attendus = {p.relative_to(RACINE) for p in (RACINE / 'src').rglob('*.py')
                    if '__pycache__' not in p.parts}
        copies = {p.relative_to(tmp_path) for p in (tmp_path / 'src').rglob('*.py')}
        assert copies == attendus

    def test_fichiers_de_test_import_copies(self, exp, tmp_path):
        nb = exp._copy_test_import_files(tmp_path)
        dossier = tmp_path / 'fichiers_test_import'
        noms = {p.name for p in dossier.iterdir()}
        assert nb == len(noms) >= 2
        assert any(n.endswith('.pdf') for n in noms)
        assert 'whirlpool_suggestions_test.csv' in noms


class TestConfigExport:

    def test_dossier_de_sortie_vide_profils_conserves(self, exp, tmp_path):
        exp._write_export_config(tmp_path)
        config = json.loads((tmp_path / 'data' / 'export_config.json').read_text(encoding='utf-8'))
        assert config['output_dir'] == ''
        assert 'csv' in config and 'html' in config


# ─── Base de données ─────────────────────────────────────────────────────────

class TestInstantaneBase:

    def test_ecritures_du_wal_incluses(self, exp, tmp_path):
        """Une copie de fichier perdrait la ligne encore dans le -wal."""
        source = tmp_path / 'source.db'
        conn = sqlite3.connect(source)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('CREATE TABLE t (x)')
        conn.execute('INSERT INTO t VALUES (42)')
        conn.commit()          # connexion gardée ouverte : la ligne reste dans le WAL
        assert Path(str(source) + '-wal').stat().st_size > 0

        dest = tmp_path / 'export'
        cible = exp._snapshot_database(dest, db_path=source)
        conn.close()

        copie = sqlite3.connect(cible)
        assert copie.execute('SELECT x FROM t').fetchall() == [(42,)]
        copie.close()
        assert not Path(str(cible) + '-wal').exists()

    def test_base_absente_leve_une_erreur(self, exp, tmp_path):
        with pytest.raises(FileNotFoundError):
            exp._snapshot_database(tmp_path, db_path=tmp_path / 'absente.db')


# ─── Dépendances ─────────────────────────────────────────────────────────────

class TestDependances:

    def test_fermeture_sans_outils_de_developpement(self, exp):
        pins = exp._dependances_epinglees()
        for necessaire in ('pyqt5', 'qtawesome', 'camelot-py', 'pandas', 'numpy',
                           'opencv-python-headless', 'pdfminer-six', 'chardet'):
            assert necessaire in pins, necessaire
        for outil in ('pytest', 'pytest-qt', 'py-spy', 'vulture', 'tree-sitter',
                      'git-filter-repo'):
            assert outil not in pins, outil
        assert all('==' in v for v in pins.values())

    def test_requirements_declare_les_dependances_directes(self, exp):
        """camelot-py 2.x n'apporte plus pdfminer.six : une dépendance directe se déclare
        elle-même, sinon une installation neuve ne l'a pas (vu sur GitHub, 2026-12-28)."""
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
        texte = (Path(exp.__file__).parent / 'requirements.txt').read_text(encoding='utf-8')
        declares = {canonicalize_name(Requirement(l).name) for l in texte.splitlines()
                    if l.strip() and not l.startswith('#')}
        assert {canonicalize_name(n) for n in exp.DEPENDANCES_DIRECTES} <= declares

    def test_requirements_frozen_ecrit(self, exp, tmp_path):
        chemin = exp._freeze_requirements(tmp_path)
        lignes = chemin.read_text(encoding='utf-8').split()
        assert any(l.lower().startswith('pyqt5==') for l in lignes)
        assert not any(l.lower().startswith('pytest') for l in lignes)

    def test_exigences_windows(self, exp, tmp_path):
        req, cst = exp._ecrire_exigences_windows(tmp_path)
        directes = req.read_text(encoding='utf-8').split()
        contraintes = cst.read_text(encoding='utf-8').lower()
        assert 'colorama' in directes
        # PyQt5-Qt5 > 5.15.2 n'existe pas pour Windows : jamais épinglé
        assert 'pyqt5-qt5==' not in contraintes
        assert 'numpy==' in contraintes


# ─── Windows ─────────────────────────────────────────────────────────────────

class TestPythonWindows:

    def _faux_python(self, tmp_path):
        archive = tmp_path / 'embed.zip'
        with zipfile.ZipFile(archive, 'w') as zf:
            zf.writestr('python.exe', 'x')
            zf.writestr('python312._pth', 'python312.zip\r\n.\r\n#import site\r\n')
        return archive

    def test_pth_declare_site_packages_et_racine(self, exp, tmp_path):
        dest = tmp_path / 'export'
        dossier = exp._preparer_python_windows(dest, self._faux_python(tmp_path))
        lignes = (dossier / 'python312._pth').read_text(encoding='utf-8').splitlines()
        assert lignes == ['python312.zip', '.', 'Lib\\site-packages', '..', 'import site']
        assert (dossier / 'Lib' / 'site-packages').is_dir()

    def test_telechargement_altere_refuse(self, exp, tmp_path):
        reponse = MagicMock()
        reponse.__enter__.return_value = reponse
        reponse.read.side_effect = [b'faux contenu', b'']
        with patch.object(exp, 'CACHE_DIR', tmp_path), \
                patch.object(exp.urllib.request, 'urlopen', return_value=reponse):
            with pytest.raises(RuntimeError, match='altéré'):
                exp._telecharger_python_windows()
        assert not list(tmp_path.glob('*.zip'))

    def test_cache_utilise_si_empreinte_correcte(self, exp, tmp_path):
        contenu = b'python embarque'
        archive = tmp_path / Path(exp.PYTHON_WIN_URL).name
        archive.write_bytes(contenu)
        import hashlib
        with patch.object(exp, 'CACHE_DIR', tmp_path), \
                patch.object(exp, 'PYTHON_WIN_SHA256', hashlib.sha256(contenu).hexdigest()), \
                patch.object(exp.urllib.request, 'urlopen') as urlopen:
            assert exp._telecharger_python_windows() == archive
        urlopen.assert_not_called()

    def test_wheels_decompresses_sans_repertoire_data(self, exp, tmp_path):
        python_dir = tmp_path / 'python'
        (python_dir / 'Lib' / 'site-packages').mkdir(parents=True)

        def faux_pip(cmd, **kwargs):
            wheels = Path(cmd[cmd.index('-d') + 1])
            wheels.mkdir(parents=True)
            with zipfile.ZipFile(wheels / 'paquet-1.0-py3-none-any.whl', 'w') as zf:
                zf.writestr('paquet/__init__.py', '')
                zf.writestr('paquet-1.0.dist-info/METADATA', 'Name: paquet')
                zf.writestr('paquet-1.0.data/scripts/outil', '')
            assert '--platform' in cmd and 'win_amd64' in cmd
            return MagicMock(returncode=0, stderr='')

        with patch.object(exp.subprocess, 'run', side_effect=faux_pip):
            exp._installer_dependances_windows(python_dir)
        sp = python_dir / 'Lib' / 'site-packages'
        assert (sp / 'paquet' / '__init__.py').exists()
        assert (sp / 'paquet-1.0.dist-info' / 'METADATA').exists()
        assert not (sp / 'paquet-1.0.data').exists()

    def test_echec_pip_remonte(self, exp, tmp_path):
        (tmp_path / 'Lib' / 'site-packages').mkdir(parents=True)
        with patch.object(exp.subprocess, 'run',
                          return_value=MagicMock(returncode=1, stderr='réseau')):
            with pytest.raises(RuntimeError, match='dépendances Windows'):
                exp._installer_dependances_windows(tmp_path)

    def test_lanceurs_bat_ascii_crlf(self, exp, tmp_path):
        exp._ecrire_lanceurs_windows(tmp_path)
        for nom in ('1001pieces_autofill.bat', '1001pieces_autofill_console.bat'):
            brut = (tmp_path / nom).read_bytes()
            brut.decode('ascii')
            assert b'\r\n' in brut and b'\n' not in brut.replace(b'\r\n', b'')
        assert b'pythonw.exe' in (tmp_path / '1001pieces_autofill.bat').read_bytes()

    def test_lisezmoi_windows(self, exp, tmp_path):
        exp._write_readme_windows(tmp_path, '16/10/2026 12:00')
        texte = (tmp_path / 'LISEZMOI.txt').read_bytes().decode('utf-8')
        assert '1001pieces_autofill.bat' in texte and 'fichiers_test_import' in texte


# ─── Cible macOS : install.command et lanceurs ───────────────────────────────

def _lancer_install(dossier: Path, path_env: str):
    """Exécute install.command (stdin fourni pour la pause de fin)."""
    import subprocess
    env = dict(os.environ, PATH=path_env)
    return subprocess.run(['/bin/bash', str(dossier / 'install.command')],
                          input='x', capture_output=True, text=True, env=env, timeout=300)


class TestInstallMacos:

    def test_version_et_architecture_imposees(self, exp, tmp_path):
        with patch.object(exp, '_python_requis', return_value=('3.13', 'arm64')):
            exp._write_install_script(tmp_path)
        script = tmp_path / 'install.command'
        texte = script.read_text(encoding='utf-8')
        assert os.access(script, os.X_OK)
        assert 'PY_REQUIS="3.13"' in texte and 'ARCH_REQUISE="arm64"' in texte
        assert 'xattr -dr com.apple.quarantine' in texte
        assert 'brew install python@$PY_REQUIS' in texte
        # Plus de « python3 -m venv » : c'était le premier python3 venu
        assert 'python3 -m venv' not in texte

    def test_python_absent_message_explicite(self, exp, tmp_path):
        """Aucun Python de la version demandée : erreur claire, pas de venv."""
        _, arch = exp._python_requis()
        with patch.object(exp, '_python_requis', return_value=('3.99', arch)):
            exp._write_install_script(tmp_path)
        res = _lancer_install(tmp_path, '/usr/bin:/bin')
        assert res.returncode == 1
        assert 'Python 3.99 est introuvable' in res.stdout
        assert 'brew install python@3.99' in res.stdout
        assert not (tmp_path / 'venv').exists()

    def test_architecture_differente_message_explicite(self, exp, tmp_path):
        with patch.object(exp, '_python_requis', return_value=('3.99', 'sparc')):
            exp._write_install_script(tmp_path)
        res = _lancer_install(tmp_path, '/usr/bin:/bin')
        assert res.returncode == 1 and 'prévu pour un Mac sparc' in res.stdout

    @pytest.mark.skipif(sys.platform != 'darwin', reason='install.command : macOS')
    def test_bon_python_trouve_et_venv_cree(self, exp, tmp_path):
        """Python de la bonne version trouvé par son nom python3.X, venv recréé."""
        version, _ = exp._python_requis()
        exp._write_install_script(tmp_path)
        (tmp_path / 'wheels').mkdir()
        (tmp_path / 'requirements_frozen.txt').write_text('', encoding='utf-8')
        (tmp_path / 'venv').mkdir()
        (tmp_path / 'venv' / 'reste_d_un_essai_rate').write_text('x')
        bin_dir = tmp_path / 'bin'
        bin_dir.mkdir()
        (bin_dir / f'python{version}').symlink_to(sys.executable)
        res = _lancer_install(tmp_path, f'{bin_dir}:/usr/bin:/bin')
        assert f'Python trouvé : {bin_dir}/python{version}' in res.stdout, res.stdout + res.stderr
        assert res.returncode == 0, res.stdout + res.stderr
        assert (tmp_path / 'venv' / 'bin' / 'python').exists()
        assert not (tmp_path / 'venv' / 'reste_d_un_essai_rate').exists()

    def test_lanceur_console(self, exp, tmp_path):
        exp._write_console_launcher(tmp_path)
        script = tmp_path / '1001pieces_autofill_console.command'
        assert os.access(script, os.X_OK)
        assert 'venv/bin/python run.py' in script.read_text(encoding='utf-8')
        import subprocess
        res = subprocess.run(['/bin/bash', str(script)], input='x',
                             capture_output=True, text=True, timeout=30)
        assert "install.command" in res.stdout

    def test_lisezmoi_macos_version_exacte(self, exp, tmp_path):
        with patch.object(exp, '_python_requis', return_value=('3.13', 'arm64')):
            exp._write_readme(tmp_path, '29/10/2026 12:00')
        texte = (tmp_path / 'README_INSTALL.md').read_text(encoding='utf-8')
        assert 'Python 3.13** exactement' in texte and 'Apple Silicon' in texte
        assert '3.10+' not in texte


@pytest.mark.skipif(sys.platform != 'darwin', reason='osacompile / codesign : macOS')
class TestLanceurAppMacos:

    @staticmethod
    def _script(app: Path) -> str:
        import subprocess
        return subprocess.run(['osadecompile', str(app / 'Contents/Resources/Scripts/main.scpt')],
                              capture_output=True, text=True).stdout

    def test_signature_valide_apres_icone(self, exp, tmp_path):
        """L'icône injectée après osacompile ne doit plus casser le sceau."""
        import subprocess
        import shutil
        shutil.copy2(RACINE / 'app_icon.png', tmp_path / 'app_icon.png')
        assert exp._compile_app_launcher(tmp_path, use_venv=True)
        app = tmp_path / '1001pieces_autofill.app'
        verif = subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)],
                               capture_output=True, text=True)
        assert verif.returncode == 0, verif.stderr
        script = self._script(app)
        assert './venv/bin/python run.py' in script and 'source venv' not in script
        assert "L'installation n'est pas faite" in script

    def test_lanceur_source_sans_garde_venv(self, exp, tmp_path):
        assert exp.create_source_launcher(tmp_path)
        script = self._script(tmp_path / '1001pieces_autofill.app')
        assert 'nohup python3 run.py' in script and 'venv' not in script

    def test_signature_impossible_fait_echouer_l_export(self, exp, tmp_path):
        def faux_snapshot(dest, progress_callback=None, db_path=None):
            (dest / 'data').mkdir(parents=True, exist_ok=True)
            (dest / 'data' / 'appareils.db').write_bytes(b'db')

        with patch.object(exp, '_snapshot_database', side_effect=faux_snapshot), \
                patch.object(exp, '_download_wheels', return_value=True), \
                patch.object(exp, '_signer_bundle', return_value=False):
            result = exp.create_export(tmp_path, cible='macos')
        assert not result['success'] and 'signé' in result['error']
        assert list(tmp_path.iterdir()) == []

    def test_macos_de_bout_en_bout_sans_reseau(self, exp, tmp_path):
        def faux_snapshot(dest, progress_callback=None, db_path=None):
            (dest / 'data').mkdir(parents=True, exist_ok=True)
            (dest / 'data' / 'appareils.db').write_bytes(b'db')

        with patch.object(exp, '_snapshot_database', side_effect=faux_snapshot), \
                patch.object(exp, '_download_wheels', return_value=True):
            result = exp.create_export(tmp_path, cible='macos')
        assert result['success'], result['error']
        with zipfile.ZipFile(result['path']) as zf:
            racines = {n.split('/')[1] for n in zf.namelist()}
            for nom in ('install.command', '1001pieces_autofill_console.command'):
                info = next(i for i in zf.infolist() if i.filename.endswith('/' + nom))
                assert (info.external_attr >> 16) & stat.S_IXUSR
        assert {'install.command', '1001pieces_autofill_console.command',
                '1001pieces_autofill.app', 'README_INSTALL.md', 'run.py'} <= racines


# ─── Archive et orchestration ────────────────────────────────────────────────

class TestArchive:

    def test_zip_conserve_dossier_racine_et_droits(self, exp, tmp_path):
        dossier = tmp_path / '1001pieces_export_macos_test'
        (dossier / 'data').mkdir(parents=True)
        (dossier / 'data' / 'a.txt').write_text('a')
        script = dossier / 'install.command'
        script.write_text('#!/bin/bash')
        script.chmod(0o755)

        archive = exp._zipper(dossier)
        assert not dossier.exists()
        with zipfile.ZipFile(archive) as zf:
            noms = set(zf.namelist())
            assert noms == {'1001pieces_export_macos_test/data/a.txt',
                            '1001pieces_export_macos_test/install.command'}
            mode = zf.getinfo('1001pieces_export_macos_test/install.command').external_attr >> 16
            assert mode & stat.S_IXUSR


class TestCreateExport:

    def test_cible_inconnue(self, exp, tmp_path):
        result = exp.create_export(tmp_path, cible='linux')
        assert not result['success'] and 'linux' in result['error']
        assert list(tmp_path.iterdir()) == []

    def test_echec_ne_laisse_pas_de_dossier(self, exp, tmp_path):
        with patch.object(exp, '_snapshot_database', side_effect=RuntimeError('boum')):
            result = exp.create_export(tmp_path, cible='windows')
        assert not result['success'] and result['error'] == 'boum'
        assert list(tmp_path.iterdir()) == []

    def test_windows_de_bout_en_bout_sans_reseau(self, exp, tmp_path):
        """Orchestration complète, téléchargements et base simulés."""
        def faux_snapshot(dest, progress_callback=None, db_path=None):
            (dest / 'data').mkdir(parents=True, exist_ok=True)
            (dest / 'data' / 'appareils.db').write_bytes(b'db')

        def faux_python(dest, archive):
            (dest / 'python' / 'Lib' / 'site-packages').mkdir(parents=True)
            return dest / 'python'

        with patch.object(exp, '_snapshot_database', side_effect=faux_snapshot), \
                patch.object(exp, '_telecharger_python_windows', return_value=None), \
                patch.object(exp, '_preparer_python_windows', side_effect=faux_python), \
                patch.object(exp, '_installer_dependances_windows'):
            messages = []
            result = exp.create_export(tmp_path, progress_callback=messages.append,
                                       cible='windows')
        assert result['success'], result['error']
        assert result['path'].endswith('.zip') and result['cible'] == 'windows'
        assert [p.suffix for p in tmp_path.iterdir()] == ['.zip']
        with zipfile.ZipFile(result['path']) as zf:
            racines = {n.split('/')[1] for n in zf.namelist()}
        assert {'1001pieces_autofill.bat', 'LISEZMOI.txt', 'data', 'src', 'run.py',
                'fichiers_test_import', 'docs'} <= racines
        assert not racines & {'tests', 'scripts', 'CHANGELOG.md', 'export_app.py', 'wheels'}
        assert messages[-1].startswith('Export terminé')


# ─── Bureau sous Windows (OneDrive) ──────────────────────────────────────────

class TestBureauWindows:

    def test_bureau_systeme_si_desktop_absent(self, qapp, tmp_path):
        """Windows + OneDrive : ~/Desktop n'existe pas, le Bureau est ailleurs."""
        from src.services.export_config_service import ExportConfigService
        from PyQt5.QtCore import QStandardPaths
        bureau_onedrive = tmp_path / 'OneDrive' / 'Bureau'
        bureau_onedrive.mkdir(parents=True)
        with patch('os.path.expanduser', return_value=str(tmp_path)), \
                patch.object(QStandardPaths, 'writableLocation',
                             return_value=str(bureau_onedrive)):
            assert ExportConfigService.get_default_output_dir() == str(bureau_onedrive)

    def test_repli_dossier_personnel(self, qapp, tmp_path):
        from src.services.export_config_service import ExportConfigService
        from PyQt5.QtCore import QStandardPaths
        with patch('os.path.expanduser', return_value=str(tmp_path)), \
                patch.object(QStandardPaths, 'writableLocation',
                             return_value=str(tmp_path / 'inexistant')):
            assert ExportConfigService.get_default_output_dir() == str(tmp_path)


# ─── Service d'interface ─────────────────────────────────────────────────────

class TestAppExportService:

    def test_poste_sans_script_affiche_un_message(self, qapp, tmp_path):
        from src.services import app_export_service as mod
        svc = mod.AppExportService(None)
        with patch.object(mod, '_EXPORT_SCRIPT', tmp_path / 'absent.py'), \
                patch.object(mod.MessageHelper, 'show_info') as info, \
                patch.object(mod, 'QMessageBox') as boite:
            svc.open_dialog()
        info.assert_called_once()
        boite.assert_not_called()

    def test_choix_de_la_cible_transmis(self, qapp, tmp_path):
        from src.services import app_export_service as mod
        svc = mod.AppExportService(None)
        svc.open_dialog()
        boite = svc._boite_cible
        boutons = {b.text(): b for b in boite.buttons()}
        assert set(boutons) == {'Windows', 'macOS', 'Annuler'}
        assert boite.defaultButton() is boutons['Windows']
        with patch.object(svc, '_choisir_dossier_et_exporter') as lancer:
            boutons['macOS'].click()
            # Différé : rien pendant la fermeture de la question…
            lancer.assert_not_called()
            # … le sélecteur part au tour de boucle suivant
            qapp.processEvents()
        lancer.assert_called_once_with('macos')
        boite.close()

    def test_annuler_n_ouvre_pas_le_selecteur(self, qapp):
        from src.services import app_export_service as mod
        svc = mod.AppExportService(None)
        svc.open_dialog()
        boite = svc._boite_cible
        annuler = next(b for b in boite.buttons() if b.text() == 'Annuler')
        with patch.object(svc, '_choisir_dossier_et_exporter') as lancer:
            annuler.click()
            qapp.processEvents()
        lancer.assert_not_called()
        boite.close()

    def test_selecteur_de_dossier_dessine_par_qt(self, qapp):
        """Le sélecteur natif macOS, enchaîné après la question, restait invisible
        et bloquait tous les clics : celui de l'export est dessiné par Qt."""
        from src.services import app_export_service as mod
        svc = mod.AppExportService(None)
        with patch.object(mod, 'choisir_dossier') as choisir:
            svc._choisir_dossier_et_exporter('macos')
        assert choisir.call_args.kwargs.get('natif') is False

    def test_worker_transmet_la_cible(self, qapp, tmp_path):
        from src.services import app_export_service as mod
        faux = MagicMock()
        faux.create_export.return_value = {'success': True}
        with patch.object(mod, '_charger_module_export', return_value=faux):
            worker = mod._ExportWorker(str(tmp_path), 'macos')
            worker.run()
        assert faux.create_export.call_args.kwargs['cible'] == 'macos'
