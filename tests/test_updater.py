"""Vérifications du flux de mise à jour sans réseau et sans données réelles."""
import argparse
import base64
import copy
import ctypes
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launcher
import publisher
import updater_core as core


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.feed = self.root / 'feed'
        self.feed.mkdir()
        self.cache = self.root / 'cache'
        self.checked = []
        self.installer = core.Installer(self.cache, validator=self.validate)

    def tearDown(self):
        self.tmp.cleanup()

    def validate(self, directory, manifest):
        self.assertEqual((directory / 'TechProcess.exe').read_bytes(), ('program-' + manifest['version']).encode())
        self.checked.append(manifest['version'])

    def release(self, version='0.2.1', entries=None):
        executable = ('program-' + version).encode()
        package = self.feed / ('TechProcess-client-' + version + '.zip')
        with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, data in (entries or [('TechProcess.exe', executable), ('_internal/runtime.dll', b'runtime')]):
                # ZipInfo normalizes backslashes on Windows; keep the raw name
                # so malformed archives exercise the same validation on every OS.
                member = zipfile.ZipInfo('placeholder')
                member.filename = name
                archive.writestr(member, data)
        manifest = dict(format=1, app='tech-process', version=version,
                        launcher_protocol=1, data_schema=1,
                        entry_sha256=hashlib.sha256(executable).hexdigest(),
                        package=dict(file=package.name, size=package.stat().st_size, sha256=core.sha256(package)))
        core.atomic_json(self.feed / 'channel.json', manifest)
        return manifest

    def prepare(self):
        return self.installer.prepare(core.Feed(str(self.feed)))


class InstallationTests(Fixture):
    def test_initial_update_noop_and_previous(self):
        self.release()
        first, warning = self.prepare()
        self.assertFalse(warning)
        self.assertEqual(self.checked, ['0.2.1'])
        self.assertTrue((first / '_internal/runtime.dll').is_file())
        self.prepare()
        self.assertEqual(self.checked, ['0.2.1'])
        self.release('0.2.2')
        second, warning = self.prepare()
        self.assertFalse(warning)
        self.assertNotEqual(first, second)
        self.assertEqual(self.installer.previous(), first)
        self.assertEqual(self.installer.rollback(), first)
        self.assertTrue((second / 'TechProcess.exe').is_file())

    def test_offline_keeps_working_current(self):
        self.release()
        current, _ = self.prepare()
        (self.feed / 'channel.json').unlink()
        result, warning = self.prepare()
        self.assertEqual(result, current)
        self.assertIn('conservée', warning)
        self.assertEqual(self.installer.state()['current']['version'], '0.2.1')

    def test_bad_hash_never_activates_and_preserves_data(self):
        data = self.cache / 'demonstration' / 'tech_process.sqlite3'
        data.parent.mkdir(parents=True)
        data.write_bytes(b'private-existing-data')
        self.release()
        current, _ = self.prepare()
        manifest = self.release('0.2.2')
        (self.feed / manifest['package']['file']).write_bytes(b'broken archive')
        result, warning = self.prepare()
        self.assertEqual(result, current)
        self.assertTrue(warning)
        self.assertEqual(data.read_bytes(), b'private-existing-data')
        self.assertEqual(self.installer.state()['current']['version'], '0.2.1')
        self.assertFalse(list(self.cache.glob('.install-*')))

    def test_health_failure_keeps_current(self):
        self.release()
        current, _ = self.prepare()
        self.release('0.2.2')
        self.installer.validator = mock.Mock(side_effect=core.UpdateError('Health check failed'))
        result, warning = self.prepare()
        self.assertEqual(result, current)
        self.assertIn('Health check failed', warning)
        self.assertEqual(self.installer.state()['current']['version'], '0.2.1')

    def test_initial_failure_does_not_create_state(self):
        manifest = self.release()
        manifest['package']['sha256'] = '0' * 64
        core.atomic_json(self.feed / 'channel.json', manifest)
        with self.assertRaises(core.UpdateError):
            self.prepare()
        self.assertFalse(self.installer.state_path.exists())

    def test_same_version_replacement_and_downgrade_refused(self):
        self.release('0.2.2')
        current, _ = self.prepare()
        manifest = self.release('0.2.2')
        manifest['package']['sha256'] = 'f' * 64
        core.atomic_json(self.feed / 'channel.json', manifest)
        result, warning = self.prepare()
        self.assertEqual(result, current)
        self.assertIn('remplacée', warning)
        self.release('0.2.1')
        result, _ = self.prepare()
        self.assertEqual(result, current)
        self.assertEqual(self.checked, ['0.2.2'])

    def test_incompatible_schema_and_launcher_keep_current(self):
        self.release()
        current, _ = self.prepare()
        for field in ('data_schema', 'launcher_protocol'):
            manifest = self.release('0.2.2')
            manifest[field] = 2
            core.atomic_json(self.feed / 'channel.json', manifest)
            result, warning = self.prepare()
            self.assertEqual(result, current)
            self.assertTrue(warning)

    def test_atomic_state_failure_preserves_old_pointer(self):
        self.release()
        current, _ = self.prepare()
        before = self.installer.state_path.read_bytes()
        self.release('0.2.2')
        with mock.patch('updater_core.atomic_json', side_effect=OSError('disk full')):
            result, warning = self.prepare()
        self.assertEqual(result, current)
        self.assertTrue(warning)
        self.assertEqual(self.installer.state_path.read_bytes(), before)

    def test_rolled_back_crashing_package_is_not_reinstalled(self):
        self.release()
        first, _ = self.prepare()
        self.release('0.2.2')
        self.prepare()
        self.assertEqual(self.installer.rollback(), first)
        before = list(self.checked)
        result, warning = self.prepare()
        self.assertEqual(result, first)
        self.assertTrue(warning)
        self.assertEqual(self.checked, before)
        self.release('0.2.3')
        newest, warning = self.prepare()
        self.assertFalse(warning)
        self.assertNotEqual(newest, first)
        self.assertNotIn('rejected_sha256', self.installer.state())


class PackageTests(Fixture):
    def test_unsafe_paths_are_rejected(self):
        for name in ['../escape', '/absolute', 'C:/escape', 'a\\escape', 'NUL.txt', 'a/CON',
                     'a/../escape', 'a/./file', 'a//file', 'trailing. ', 'file:stream', 'a\x00suffix']:
            with self.subTest(name=name):
                manifest = self.release(entries=[('TechProcess.exe', b'program-0.2.1'), (name, b'bad')])
                target = self.root / 'stage'
                target.mkdir(exist_ok=True)
                with self.assertRaises((core.UpdateError, FileExistsError)):
                    core.safe_extract(self.feed / manifest['package']['file'], target)
                import shutil
                shutil.rmtree(target)
        self.assertFalse((self.root / 'escape').exists())

    def test_windows_zip_normalization_is_rejected(self):
        manifest = self.release(entries=[('TechProcess.exe', b'program-0.2.1'), ('a\\escape', b'bad')])
        with mock.patch.object(zipfile.os, 'sep', '\\'), self.assertRaises(core.UpdateError):
            core.safe_extract(self.feed / manifest['package']['file'], self.root / 'stage-windows')

    def test_symlink_and_case_collisions_rejected(self):
        archive = self.root / 'unsafe.zip'
        info = zipfile.ZipInfo('link')
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('TechProcess.exe', b'app')
            z.writestr(info, '../escape')
        with self.assertRaises(core.UpdateError):
            core.safe_extract(archive, self.root / 'stage-link')
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('TechProcess.exe', b'app')
            z.writestr('techprocess.EXE', b'other')
        with self.assertRaises(core.UpdateError):
            core.safe_extract(archive, self.root / 'stage-case')

    def test_limits_and_missing_executable(self):
        manifest = self.release(entries=[('other.txt', b'data')])
        archive = self.feed / manifest['package']['file']
        with self.assertRaises(core.UpdateError):
            core.safe_extract(archive, self.root / 'stage-missing')
        manifest = self.release()
        archive = self.feed / manifest['package']['file']
        with mock.patch('updater_core.MAX_UNPACKED', 5), self.assertRaises(core.UpdateError):
            core.safe_extract(archive, self.root / 'stage-size')
        with mock.patch('updater_core.MAX_FILES', 1), self.assertRaises(core.UpdateError):
            core.safe_extract(archive, self.root / 'stage-count')

    def test_feed_transport_and_manifest_validation(self):
        for address in ['http://internal/updates', 'ftp://example/updates', 'https://user:secret@example/updates', 'https://example/updates?token=secret']:
            with self.subTest(address=address), self.assertRaises(core.UpdateError):
                core.Feed(address)
        manifest = self.release()
        for field, value in [('version', '../escape'), ('package', {'file': '../escape', 'size': 1, 'sha256': 'a'*64}), ('entry_sha256', 'invalid')]:
            bad = copy.deepcopy(manifest)
            bad[field] = value
            with self.assertRaises(core.UpdateError):
                core.validate_manifest(bad)
        with self.assertRaises(core.UpdateError):
            core.Feed(str(self.feed)).open('../outside')

    def test_lock_excludes_another_process_and_releases(self):
        lock = self.root / 'instance.lock'
        program = "from updater_core import FileLock,AlreadyRunning\nimport sys\ntry:\n with FileLock(sys.argv[1]): pass\nexcept AlreadyRunning: sys.exit(9)\n"
        environment = dict(os.environ, PYTHONPATH=str(Path(core.__file__).parent))
        with core.FileLock(lock):
            result = subprocess.run([sys.executable, '-c', program, str(lock)], env=environment, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 9, result.stderr)
        result = subprocess.run([sys.executable, '-c', program, str(lock)], env=environment, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


class FakeGitHub:
    def __init__(self, manifest, archive, callback=None):
        self.manifest = manifest
        self.archive = archive
        self.callback = callback
        self.calls = []

    def latest(self):
        return {'tag_name': 'v' + self.manifest['version'], 'assets': [
            {'id': 1, 'name': 'channel.json', 'size': 100},
            {'id': 2, 'name': self.manifest['package']['file'], 'size': self.manifest['package']['size']}]}

    def asset(self, item):
        self.calls.append(item['id'])
        if self.callback:
            self.callback(item)
        return io.BytesIO(json.dumps(self.manifest).encode() if item['id'] == 1 else self.archive)


class PublisherTests(Fixture):
    def github(self, manifest):
        return FakeGitHub(manifest, (self.feed / manifest['package']['file']).read_bytes())

    def test_mirror_publishes_package_before_pointer_and_reuses(self):
        first = self.release()
        destination = self.root / 'published'
        publisher.mirror(self.github(first), destination)
        old = (destination / 'channel.json').read_bytes()
        second = self.release('0.2.2')
        github = self.github(second)
        github.callback = lambda _item: self.assertEqual((destination / 'channel.json').read_bytes(), old)
        self.assertEqual(publisher.mirror(github, destination), '0.2.2')
        self.assertEqual(core.read_json(destination / 'channel.json')['version'], '0.2.2')
        self.assertEqual(core.sha256(destination / second['package']['file']), second['package']['sha256'])
        github.callback = None
        github.calls = []
        publisher.mirror(github, destination)
        self.assertEqual(github.calls, [1])

    def test_broken_download_does_not_change_live_channel(self):
        first = self.release()
        destination = self.root / 'published'
        publisher.mirror(self.github(first), destination)
        before = (destination / 'channel.json').read_bytes()
        github = self.github(self.release('0.2.2'))
        github.archive = b'incomplete'
        with self.assertRaises(core.UpdateError):
            publisher.mirror(github, destination)
        self.assertEqual((destination / 'channel.json').read_bytes(), before)
        self.assertFalse((destination / github.manifest['package']['file']).exists())
        self.assertFalse(list(destination.glob('.incoming-*')))

    @unittest.skipUnless(os.name == 'nt', 'Verification des ACL Windows')
    def test_published_package_inherits_shared_read_permissions(self):
        manifest = self.release()
        destination = self.root / 'shared-windows'
        destination.mkdir()
        subprocess.run(['icacls.exe', str(destination), '/grant', '*S-1-5-11:(OI)(CI)(RX)'],
                       check=True, capture_output=True, timeout=20)
        publisher.mirror(self.github(manifest), destination)
        environment = os.environ.copy()
        environment['TP_TEST_ACL_PATH'] = str(destination / manifest['package']['file'])
        script = """
$ErrorActionPreference = 'Stop'
$acl = Get-Acl -LiteralPath $env:TP_TEST_ACL_PATH
ConvertTo-Json -Compress -InputObject @($acl.Access | ForEach-Object {
    [pscustomobject]@{
        sid = $_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
        inherited = $_.IsInherited
        rights = [int]$_.FileSystemRights
        type = $_.AccessControlType.ToString()
    }
})
"""
        command = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        shell = shutil.which('pwsh') or 'powershell.exe'
        result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
                                text=True, env=environment, capture_output=True,
                                timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        access = json.loads(result.stdout)
        readers = [ace for ace in access if ace['sid'] == 'S-1-5-11' and ace['type'] == 'Allow']
        self.assertTrue(any(ace['inherited'] and ace['rights'] & 1 for ace in readers), access)
        self.assertFalse(any(ace['rights'] & 2 for ace in readers), access)
        self.assertFalse(list(destination.glob('.incoming-*')))

    def test_mirror_rejects_wrong_tag_missing_asset_and_downgrade(self):
        manifest = self.release('0.2.2')
        destination = self.root / 'published'
        publisher.mirror(self.github(manifest), destination)
        github = self.github(self.release('0.2.1'))
        with self.assertRaises(core.UpdateError):
            publisher.mirror(github, destination)
        github = self.github(manifest)
        with mock.patch.object(github, 'latest', return_value={'tag_name': 'v0.2.2', 'assets': []}), self.assertRaises(core.UpdateError):
            publisher.mirror(github, self.root / 'empty')
        release = github.latest()
        release['tag_name'] = 'v0.9.9'
        with mock.patch.object(github, 'latest', return_value=release), self.assertRaises(core.UpdateError):
            publisher.mirror(github, self.root / 'wrong-tag')

    def test_redirect_strips_token_and_refuses_http(self):
        req = Request('https://api.github.com/private', headers={'Authorization': 'Bearer secret'})
        handler = publisher.GitHubRedirect()
        redirected = handler.redirect_request(req, None, 302, '', {}, 'https://objects.example/file')
        self.assertIsNone(redirected.get_header('Authorization'))
        with self.assertRaises(core.UpdateError):
            handler.redirect_request(req, None, 302, '', {}, 'http://objects.example/file')

    def test_invalid_repo_and_asset_do_not_send_requests(self):
        with self.assertRaises(core.UpdateError):
            publisher.GitHub('owner/repo/../../other', 'secret')
        client = publisher.GitHub('owner/repo', 'secret')
        with self.assertRaises(core.UpdateError):
            client.asset({'id': '../secret'})

    def test_windows_credential_api_keeps_token_out_of_json(self):
        captured = {}
        def write(pointer, _flags):
            item = ctypes.cast(pointer, ctypes.POINTER(publisher.CREDENTIALW)).contents
            captured.update(target=item.TargetName, blob=ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize))
            return True
        api = mock.Mock()
        api.CredWriteW.side_effect = write
        with mock.patch('publisher.credential_api', return_value=api):
            publisher.save_token('owner/repo', 'private-token')
        self.assertEqual(captured, {'target': 'TechProcess/GitHub/owner/repo', 'blob': b'private-token'})
        core.atomic_json(self.root / 'publisher.json', {'repo': 'owner/repo', 'feed_directory': str(self.feed)})
        self.assertNotIn('private-token', (self.root / 'publisher.json').read_text())


class LauncherConfigurationTests(Fixture):
    def args(self, **values):
        return argparse.Namespace(feed=values.get('feed'), server=values.get('server'), ca_file=values.get('ca_file'))

    def test_shared_relative_config_and_local_override(self):
        base = self.root / 'launcher'
        core.atomic_json(base / 'techprocess-launcher.json', {'feed': 'updates', 'server': 'https://internal:8765', 'ca_file': 'company.crt'})
        config = launcher.load_config(self.args(), self.cache, base)
        self.assertEqual(config['feed'], str((base / 'updates').resolve()))
        self.assertEqual(config['ca_file'], str((base / 'company.crt').resolve()))
        self.assertEqual(launcher.child_arguments(config), ['--server', 'https://internal:8765', '--ca-file', str((base / 'company.crt').resolve())])
        core.atomic_json(self.cache / 'launcher/config.json', {'feed': str(self.feed)})
        self.assertEqual(launcher.load_config(self.args(), self.cache, base)['feed'], str(self.feed))

    def test_locked_config_ignores_local_and_demo_has_no_server(self):
        base = self.root / 'launcher'
        core.atomic_json(base / 'techprocess-launcher.json', {'feed': 'updates', 'locked': True})
        core.atomic_json(self.cache / 'launcher/config.json', {'feed': 'other'})
        self.assertEqual(launcher.load_config(self.args(), self.cache, base)['feed'], str((base / 'updates').resolve()))
        self.assertEqual(launcher.child_arguments({}), ['--demo'])

    def test_insecure_server_is_rejected(self):
        with self.assertRaises(core.UpdateError):
            launcher.load_config(self.args(server='http://internal:8765'), self.cache, self.root)


class ReleasePackagingTests(Fixture):
    def test_package_is_installable_and_bootstrap_has_no_sources(self):
        from scripts.build_release import package_release
        client = self.root / 'client'
        client.mkdir()
        (client / 'TechProcess.exe').write_bytes(b'program-0.2.7')
        (client / '_internal').mkdir()
        (client / '_internal/runtime.dll').write_bytes(b'runtime')
        server = self.root / 'server'
        server.mkdir()
        (server / 'TechProcessServeur.exe').write_bytes(b'service')
        launch = self.root / 'launcher.exe'
        launch.write_bytes(b'launcher')
        publication = self.root / 'publisher.exe'
        publication.write_bytes(b'publisher')
        output = self.root / 'release'
        manifest = package_release(client, launch, publication, server, output, '0.2.7')
        self.assertEqual((output / 'TechProcessPublication.exe').read_bytes(), b'publisher')
        self.assertEqual(manifest['package']['sha256'], core.sha256(output / manifest['package']['file']))
        installed, warning = self.installer.prepare(core.Feed(str(output)))
        self.assertFalse(warning)
        self.assertEqual((installed / 'TechProcess.exe').read_bytes(), b'program-0.2.7')
        with zipfile.ZipFile(output / 'TechProcess-Installation-0.2.7.zip') as z:
            names = z.namelist()
            self.assertIn('TechProcessDemarrer.exe', names)
            self.assertIn('administration/TechProcessPublication.exe', names)
            self.assertIn('updates/channel.json', names)
            self.assertIn('updates/' + manifest['package']['file'], names)
            self.assertFalse(any(name.endswith('.py') for name in names))
            self.assertEqual(json.loads(z.read('techprocess-launcher.json')), {'feed': 'updates'})


class LaunchFailureClassificationTests(unittest.TestCase):
    def test_service_outage_does_not_reject_good_release(self):
        installer = mock.Mock()
        process = mock.Mock()
        process.wait.return_value = 75
        with mock.patch.object(launcher.subprocess, 'Popen', return_value=process):
            code = launcher.start_application(installer, Path('/fake/app'), {})
        self.assertEqual(code, 75)
        installer.rollback.assert_not_called()

    def test_invalid_configuration_does_not_reject_good_release(self):
        installer = mock.Mock()
        process = mock.Mock()
        process.wait.return_value = 78
        with mock.patch.object(launcher.subprocess, 'Popen', return_value=process):
            self.assertEqual(launcher.start_application(installer, Path('/fake/app'), {}), 78)
        installer.rollback.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
