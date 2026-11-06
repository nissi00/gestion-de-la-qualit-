"""Champs clients, compatibilité des anciennes fiches et droits sur le logo partagé."""
import base64
import binascii
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Error, Store
from transport import Client, Server


def logo_png(width=4, height=2):
    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', binascii.crc32(tag + body) & 0xffffffff)
    return base64.b64encode(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress((b'\0' + b'\x00\x6a\x7b\xff' * min(width, 100)) * min(height, 100)))
        + chunk(b'IEND', b'')).decode('ascii')


class SpaceBrandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory(); Store(cls.template.name, demo=True)

    @classmethod
    def tearDownClass(cls): cls.template.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); shutil.copytree(self.template.name, self.temp.name, dirs_exist_ok=True)
        self.s = Store(self.temp.name)
        self.token = self.s.login(dict(username='admin', password='Demo-2026!'))['token']

    def tearDown(self): self.temp.cleanup()

    def create(self, **changes):
        data = dict(title='Projet exemple', kind='Projet', description='Description publique', owner_id=2, parent_id=None)
        data.update(changes)
        return self.s.create_process(self.token, data)['id']

    def test_client_fields_required_and_iso_dates_validated(self):
        for changes in [{}, {'case_number': 'AFF-2026-001'}, {'project_start': '2026-11-06'},
                {'case_number': ' ', 'project_start': '2026-11-06'},
                {'case_number': 'AFF', 'project_start': '2026-02-30'},
                {'case_number': 'AFF', 'project_start': '20261106'}]:
            with self.subTest(changes=changes), self.assertRaises(Error):
                self.create(project_type='Client', **changes)
        pid = self.create(project_type='Client', case_number=' AFF-2026-001 ', project_start='2026-11-06')
        p = self.s.detail(self.token, pid)['process']
        self.assertEqual((p['project_type'], p['case_number'], p['project_start']), ('Client', 'AFF-2026-001', '2026-11-06'))
        public = next(p for p in self.s.cards() if p['id'] == pid)
        self.assertNotIn('case_number', public); self.assertNotIn('project_start', public)

    def test_legacy_edit_preserves_client_attributes_and_change_of_kind_clears_them(self):
        pid = self.create(project_type='Client', case_number='AFF-42', project_start='2026-11-06')
        self.s.update_process(self.token, pid, {'title': 'Titre corrigé'})
        self.assertEqual(self.s.detail(self.token, pid)['process']['case_number'], 'AFF-42')
        self.s.update_process(self.token, pid, {'kind': 'Processus qualité', 'process_family': 'Support'})
        p = self.s.detail(self.token, pid)['process']
        self.assertEqual((p['case_number'], p['project_start'], p['project_type'], p['process_family']), ('', '', '', 'Support'))
        self.s.update_process(self.token, pid, {'kind': 'Projet'})
        self.assertEqual(self.s.detail(self.token, pid)['process']['project_type'], 'Interne')

    def test_families_apply_to_processes_and_subprocesses_without_imposed_inheritance(self):
        parent = self.create(kind='Processus qualité', process_family='Management')
        child = self.create(kind='Sous-processus', parent_id=parent, process_family='Réalisation')
        self.assertEqual(self.s.detail(self.token, child)['process']['process_family'], 'Réalisation')
        with self.assertRaises(Error): self.create(kind='Processus qualité', process_family='Autre')
        with self.assertRaises(Error): self.create(project_type='Autre')
        alice = self.s.login(dict(username='alice', password='Demo-2026!'))['token']
        self.s.update_process(alice, child, {'process_family': 'Support'})
        self.s.archive_process(self.token, child, {'archived': True})
        with self.assertRaises(Error): self.s.update_process(alice, child, {'process_family': 'Management'})

    def test_additive_migration_preserves_existing_tasks_documents_and_accounts(self):
        before = self.s.detail(self.token, 1)
        with self.s.connect() as c:
            for name in ('project_type', 'case_number', 'project_start', 'process_family'):
                c.execute('ALTER TABLE processes DROP COLUMN ' + name)
            c.execute('DROP TABLE branding')
        migrated = Store(self.temp.name)
        token = migrated.login(dict(username='admin', password='Demo-2026!'))['token']
        after = migrated.detail(token, 1)
        self.assertEqual(before['tasks'], after['tasks']); self.assertEqual(before['documents'], after['documents'])
        self.assertEqual(after['process']['project_type'], 'Interne')
        self.assertEqual(migrated.get_branding(token), dict(name='', content='', version=0))

    def test_logo_admin_write_authenticated_read_and_optimistic_conflict(self):
        from branding import decode_logo
        payload = dict(name='logo.png', content=logo_png(), version=0)
        with self.assertRaises(Error) as cm: self.s.get_branding('')
        self.assertEqual(cm.exception.status, 401)
        member = self.s.login(dict(username='bruno', password='Demo-2026!'))['token']
        with self.assertRaises(Error) as cm: self.s.save_branding(member, payload)
        self.assertEqual(cm.exception.status, 403)
        saved = self.s.save_branding(self.token, payload)
        self.assertEqual(saved['version'], 1)
        self.assertEqual(decode_logo(self.s.get_branding(member)['content']), base64.b64decode(payload['content']))
        with self.assertRaises(Error) as cm: self.s.save_branding(self.token, payload)
        self.assertEqual(cm.exception.status, 409)
        restarted = Store(self.temp.name)
        token = restarted.login(dict(username='admin', password='Demo-2026!'))['token']
        self.assertEqual(restarted.get_branding(token)['content'], payload['content'])

    def test_corrupt_or_oversized_images_never_replace_valid_logo(self):
        self.s.save_branding(self.token, dict(name='logo.png', content=logo_png(), version=0))
        for content in ['no base64!', base64.b64encode(b'not an image').decode(), logo_png(9000, 1), logo_png()[:-8]]:
            with self.subTest(content=content[:20]), self.assertRaises(Error):
                self.s.save_branding(self.token, dict(name='logo.png', content=content, version=1))
        self.assertEqual(self.s.get_branding(self.token)['version'], 1)

    def test_http_feature_flags_and_logo_routes(self):
        server = Server(('127.0.0.1', 0), self.s)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            api = Client(f'http://127.0.0.1:{server.server_port}'); api.login('admin', 'Demo-2026!')
            self.assertIn('space_details', api.request('/health')['features'])
            self.assertIn('branding', api.request('/health')['features'])
            api.request('/branding', dict(name='logo.png', content=logo_png(), version=0))
            self.assertEqual(api.request('/branding')['version'], 1)
            pid = api.request('/processes', dict(title='Client HTTP', description='Exemple', kind='Projet', owner_id=2,
                project_type='Client', case_number='HTTP-1', project_start='2026-11-06'))['id']
            self.assertEqual(api.request(f'/processes/{pid}')['process']['case_number'], 'HTTP-1')
        finally:
            server.shutdown(); server.server_close()


if __name__ == '__main__': unittest.main()
