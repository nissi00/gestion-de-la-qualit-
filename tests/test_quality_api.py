"""Parcours HTTP du registre et intégration aux droits existants."""
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from datetime import date
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Store, Error
from quality import default_settings
from transport import Server, Client


def document(**changes):
    data = dict(title='Procédure exemple', doc_type='PR', process_code='SMQ',
                indice='A', effect_date='2026-11-05', writer='Rédacteur exemple',
                approver='Approbateur exemple', status='En rédaction', classification='Interne', location='')
    data.update(changes)
    return data


class QualityAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory()
        Store(cls.template.name, demo=True)

    @classmethod
    def tearDownClass(cls):
        cls.template.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        shutil.copytree(self.template.name, self.temp.name, dirs_exist_ok=True)
        self.store = Store(self.temp.name)
        self.server = Server(('127.0.0.1', 0), self.store)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = Client(f'http://127.0.0.1:{self.server.server_port}')
        self.api.login('admin', 'Demo-2026!')
        self.path = '/quality'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def test_http_create_edit_and_revision_share_one_reference(self):
        self.assertIn('quality_registry', self.api.request('/health')['features'])
        created = self.api.request(self.path + '/documents', document())
        url = self.path + '/documents/' + str(created['id'])
        edited = self.api.request(url, dict(title='Procédure corrigée', version=created['version']))
        class EffectiveDate(date):
            @classmethod
            def today(cls):return cls(2026,11,6)
        with patch('quality.date',EffectiveDate):
            result = self.api.request(url + '/revisions', dict(
                indice='b', effect_date='2099-01-01', status='En vigueur', nature='Correction décrite',
                reason='Révision', writer='Rédacteur exemple', approver='Approbateur exemple', version=edited['version']))
        snapshot = self.api.request(self.path)
        self.assertEqual(len(snapshot['documents']), 1)
        self.assertEqual(result['reference'], created['reference'])
        self.assertEqual(snapshot['documents'][0]['indice'], 'B')
        self.assertEqual(snapshot['documents'][0]['effect_date'], '2026-11-06')
        self.assertEqual(snapshot['documents'][0]['review_date'], '2029-11-06')
        self.assertEqual(snapshot['history'][0]['title'], 'Procédure corrigée')
        self.assertEqual(snapshot['history'][0]['old_snapshot']['indice'], 'A')

    def test_http_permissions_revocation_and_archive(self):
        outsider = Client(self.api.address)
        outsider.login('claire', 'Demo-2026!')
        self.assertTrue(outsider.request(self.path)['can_edit'])
        member = Client(self.api.address)
        member.login('bruno', 'Demo-2026!')
        doc = member.request(self.path + '/documents', document())
        self.api.request('/processes/1/document-register',dict(document_ids=[doc['id']]))
        member.request(self.path + '/settings', default_settings())
        self.store.reset_password(self.api.token, 3, {'password': 'Provisoire-exemple-2026!'})
        with self.assertRaises(Error) as cm:
            member.request(self.path)
        self.assertEqual(cm.exception.status, 401)
        self.api.request('/processes/1/archive', {'archived': True})
        self.assertTrue(self.api.request(self.path)['can_edit'])
        self.assertFalse(outsider.request('/processes/1/document-register')['can_edit'])
        with self.assertRaises(Error) as cm:
            self.api.request('/processes/1/quality/documents', document())
        self.assertEqual(cm.exception.status, 409)

    def test_metadata_import_is_atomic_and_never_overwrites_existing_register(self):
        source = dict(settings=default_settings(), documents=[document(number=17, reference='PR-SMQ-017')], history=[dict(
            reference='PR-SMQ-017', title='Procédure exemple', indice='A', effect_date='2026-11-05',
            nature='Création exemple', reason='Création', writer='Rédacteur exemple', approver='Approbateur exemple')])
        files_before = {p.name for p in self.store.docs.iterdir()}
        result = self.api.request(self.path + '/import', source)
        self.assertEqual((result['documents_imported'], result['history_imported']), (1, 1))
        self.assertEqual({p.name for p in self.store.docs.iterdir()}, files_before)
        with self.assertRaises(Error) as cm:
            self.api.request(self.path + '/import', source)
        self.assertEqual(cm.exception.status, 409)
        self.assertEqual(len(self.api.request(self.path)['documents']), 1)
        conflict = dict(settings=default_settings(), documents=[document(number=18, reference='PR-SMQ-018'),
                                                               document(number=17, reference='PR-SMQ-017')], history=[])
        with self.assertRaises(Error) as cm:
            self.api.request('/processes/2/quality/import', conflict)
        self.assertEqual(cm.exception.status, 409)
        self.assertEqual(self.api.request('/processes/2/quality')['documents'], [])

    def test_viewing_empty_register_does_not_block_empty_space_deletion(self):
        p = self.store.create_process(self.api.token, dict(title='Espace vierge', kind='Projet',
                    description='Description exemple', owner_id=2, parent_id=None))['id']
        self.api.request(f'/processes/{p}/document-register')
        self.api.request(f'/processes/{p}/delete', {})
        self.assertNotIn(p, [row['id'] for row in self.api.request('/cards')])
        p = self.store.create_process(self.api.token, dict(title='Registre conservé', kind='Projet',
                    description='Description exemple', owner_id=2, parent_id=None))['id']
        doc=self.api.request('/quality/documents', document())
        self.api.request(f'/processes/{p}/document-register',dict(document_ids=[doc['id']]))
        with self.assertRaises(Error) as cm:
            self.api.request(f'/processes/{p}/delete', {})
        self.assertEqual(cm.exception.status, 409)


if __name__ == '__main__':
    unittest.main()
