"""Métadonnées documentaires : dates serveur, fonctions de compte et anciennes bases."""
import copy
import json
import shutil
import tempfile
import time
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from core import Store, Error
from quality import default_settings
from document_files import DocumentFiles
from test_document_workflow import API


class DocumentMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory()
        Store(cls.base.name, demo=True)

    @classmethod
    def tearDownClass(cls):
        cls.base.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(self.base.name, self.root/'db')
        self.store = Store(self.root/'db')
        self.store.sessions.update({str(uid):(uid,time.monotonic()+3600) for uid in range(1,5)})
        self.share = self.root/'share'
        self.share.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def data(self, **changes):
        result = dict(request_key=str(uuid.uuid4()), kind='create', doc_type='IT',
                      process_code='CON', title='Instruction de test', indice='A',
                      classification='Interne', folder=r'\\test\partage\documents', format='docx',
                      writer_id=2, verifier_id=3, approver_id=4,
                      writing_due='2026-11-25', review_due='2026-11-26', approval_due='2026-11-27',
                      writer_function='Valeur client ignorée', verifier_function='Valeur client ignorée',
                      approver_function='Valeur client ignorée', notify=False)
        result.update(changes)
        return result

    def execute(self, operation, uid=1):
        import ntpath
        return DocumentFiles(API(self.store,uid),self.root/'journal',
                             lambda path:self.share/ntpath.basename(path)).execute(operation)

    def create(self, **changes):
        return self.execute(self.store.workflow.prepare('1',self.data(**changes)))['id']

    def transition(self, did, uid, kind='advance'):
        snap = self.store.workflow.snapshot(str(uid),did)
        operation = self.store.workflow.prepare(str(uid),dict(
            request_key=str(uuid.uuid4()),kind=kind,document_id=did,
            version=snap['document']['version'],workflow_version=snap['workflow']['version'],
            comment='Correction demandée' if kind=='correct' else ''))
        return self.execute(operation,uid)

    def test_effect_date_changes_with_each_status_for_word_and_excel(self):
        class ApprovalDate(date):
            @classmethod
            def today(cls):return cls(2026,12,3)
        for kind,fmt in [('IT','docx'),('FTE','xlsx')]:
            with self.subTest(format=fmt):
                did = self.create(doc_type=kind,format=fmt,effect_date='date manuelle invalide')
                self.assertEqual(self.store.workflow.snapshot('1',did)['document']['effect_date'],date.today().isoformat())
                for uid, field in ((2, 'written_date'), (3, 'verified_date')):
                    self.transition(did,uid)
                    snap = self.store.workflow.snapshot('1',did)
                    self.assertEqual(snap['document']['effect_date'],snap['workflow'][field])
                with patch('document_workflow.date',ApprovalDate):
                    self.transition(did,4)
                snap = self.store.workflow.snapshot('1',did)
                self.assertEqual(snap['document']['effect_date'],'2026-12-03')
                self.assertEqual(snap['workflow']['approved_date'],'2026-12-03')
                import ntpath
                with ZipFile(self.share/ntpath.basename(snap['document']['location'])) as z:
                    xml = b''.join(z.read(n) for n in z.namelist() if n.endswith('.xml'))
                self.assertIn(b'03/12/2026',xml)

    def test_approval_date_is_fixed_in_prepared_operation_and_only_committed_after_file(self):
        did = self.create()
        self.transition(did,2);self.transition(did,3)
        snap = self.store.workflow.snapshot('4',did)
        class ApprovalDate(date):
            @classmethod
            def today(cls):return cls(2026,12,3)
        with patch('document_workflow.date',ApprovalDate):
            op = self.store.workflow.prepare('4',dict(request_key=str(uuid.uuid4()),kind='advance',
                 document_id=did,version=snap['document']['version'],workflow_version=snap['workflow']['version']))
        self.assertEqual(op['payload']['meta']['effect_date'],'2026-12-03')
        self.assertEqual(self.store.workflow.snapshot('1',did)['document']['effect_date'],snap['workflow']['verified_date'])
        self.execute(op,4);self.execute(op,4)
        snap = self.store.workflow.snapshot('1',did)
        self.assertEqual(snap['document']['effect_date'],'2026-12-03')
        self.assertEqual(len([e for e in snap['events'] if e['action']=='advance : Approuvé']),1)

    def test_functions_come_from_accounts_and_edit_keeps_snapshot_revision_refreshes(self):
        did = self.create()
        snap = self.store.workflow.snapshot('1',did)
        self.assertEqual(snap['workflow']['writer_function'],'Technicien')
        self.assertEqual(snap['workflow']['verifier_function'],'Qualité')
        self.store.save_user('1',2,{'job_title':'Responsable technique'})
        data = self.data(kind='edit',document_id=did,version=snap['document']['version'],
                         workflow_version=snap['workflow']['version'])
        self.execute(self.store.workflow.prepare('1',data))
        snap = self.store.workflow.snapshot('1',did)
        self.assertEqual(snap['workflow']['writer_function'],'Technicien')
        data = self.data(kind='revise',document_id=did,version=snap['document']['version'],
                         workflow_version=snap['workflow']['version'],indice='B',comment='Nouvelle révision')
        self.execute(self.store.workflow.prepare('1',data))
        snap = self.store.workflow.snapshot('1',did)
        self.assertEqual(snap['workflow']['writer_function'],'Responsable technique')
        self.assertEqual(snap['document']['effect_date'],date.today().isoformat())
        self.assertTrue(any('Technicien' in z.decode('utf-8','ignore') for z in
                            [ZipFile(self.share/'IT-CON-001_Instruction_de_test_A.docx').read('word/document.xml')]))

    def test_missing_account_function_gives_actionable_error_even_if_client_supplies_one(self):
        self.store.save_user('1',3,{'job_title':''})
        with self.assertRaisesRegex(Error,'Administration.*Comptes'):
            self.store.workflow.prepare('1',self.data(verifier_function='Saisie manuelle interdite'))
        self.assertEqual(list(self.share.iterdir()),[])
        self.assertEqual(self.store.workflow.pending('1'),[])

    def test_all_three_deadlines_stay_required_and_ordered(self):
        for field in ('writing_due','review_due','approval_due'):
            with self.subTest(field=field),self.assertRaises(Error):
                self.store.workflow.prepare('1',self.data(**{field:''}))
        with self.assertRaises(Error):
            self.store.workflow.prepare('1',self.data(writing_due='2026-11-28'))

    def test_legacy_date_is_automatic_and_imported_historical_date_stays_unchanged(self):
        q = self.store.quality
        doc = q.save_document('1',None,dict(doc_type='PR',process_code='SMQ',title='Ancien',
               indice='A',status='En rédaction',effect_date='2099-01-01'))['document']
        self.assertEqual(doc['effect_date'],'')
        doc = q.save_document('1',None,dict(version=doc['version'],status='En vigueur'),doc['id'])['document']
        self.assertEqual(doc['effect_date'],date.today().isoformat())
        doc = q.save_document('1',None,dict(version=doc['version'],effect_date='2099-01-01'),doc['id'])['document']
        self.assertEqual(doc['effect_date'],date.today().isoformat())
        revised = q.revise_document('1',None,doc['id'],dict(version=doc['version'],indice='B',
            status='En rédaction',nature='Correction',reason='Révision',writer='Auteur',approver='Approbateur'))['document']
        self.assertEqual(revised['effect_date'],'')
        self.assertEqual(q.snapshot('1',None)['history'][0]['old_snapshot']['effect_date'],doc['effect_date'])

    def test_old_status_import_is_normalized_and_keeps_historical_date(self):
        for spelling in ('A réviser','À réviser'):
            with self.subTest(status=spelling):
                settings = default_settings()
                settings['catalogs']['statuses'] = [spelling if s=='En vérification' else s for s in settings['catalogs']['statuses']]
                number = 41 if spelling=='A réviser' else 42
                with self.store.connect() as c:
                    user = self.store.user(c,'1')
                    self.store.quality._import_register(c,user,None,dict(settings=settings,history=[],documents=[
                        dict(doc_type='PR',process_code='SMQ',number=number,title='Import historique',
                             status=spelling,effect_date='2020-02-29')]),append=True)
        docs = self.store.quality.snapshot('1',None)['documents']
        self.assertEqual(len(docs),2)
        self.assertTrue(all(d['status']=='En vérification' and d['effect_date']=='2020-02-29' for d in docs))

    def test_old_status_migration_is_idempotent_and_keeps_assignments_dates_and_history(self):
        q = self.store.quality
        doc = q.save_document('1',1,dict(doc_type='PR',process_code='SMQ',title='Migration'))['document']
        settings = default_settings()
        settings['catalogs']['statuses'] = ['A réviser' if s=='En vérification' else s for s in settings['catalogs']['statuses']]
        with self.store.connect() as c:
            c.execute("UPDATE quality_documents SET status='À réviser',effect_date='2020-02-29' WHERE id=?",(doc['id'],))
            q._save_settings(c,None,settings)
        migrated = Store(self.root/'db');migrated.sessions = self.store.sessions
        snap = migrated.quality.snapshot('1',None)
        current = snap['documents'][0]
        self.assertEqual((current['pid'],current['status'],current['effect_date']),(1,'En vérification','2020-02-29'))
        self.assertEqual(current['version'],doc['version']+1)
        self.assertEqual(snap['history'],[])
        self.assertIn('En vérification',snap['settings']['catalogs']['statuses'])
        again = Store(self.root/'db');again.sessions = self.store.sessions
        self.assertEqual(again.quality.snapshot('1',None)['documents'][0],current)

    def test_account_function_can_be_managed_only_by_admin_and_survives_restart(self):
        uid = self.store.create_user('1',dict(username='nouveau',name='Nouveau',email='n@example.test',
                password='Provisoire-2026!',job_title='Ingénieur méthodes'))['id']
        self.assertEqual(next(u for u in self.store.admin('1')['users'] if u['id']==uid)['job_title'],'Ingénieur méthodes')
        with self.assertRaises(Error):
            self.store.save_user('2',uid,{'job_title':'Interdit'})
        with self.assertRaises(Error):
            self.store.save_user('1',uid,{'job_title':'X'*201})
        self.store.save_user('1',uid,{'job_title':'Responsable qualité'})
        reopened = Store(self.root/'db');reopened.sessions = self.store.sessions
        self.assertEqual(next(u for u in reopened.admin('1')['users'] if u['id']==uid)['job_title'],'Responsable qualité')

    def test_existing_accounts_get_empty_function_without_changing_credentials(self):
        with self.store.connect() as c:
            before = [tuple(r) for r in c.execute('SELECT id,username,password,admin,active FROM users ORDER BY id')]
            c.execute('ALTER TABLE users DROP COLUMN job_title')
        reopened = Store(self.root/'db')
        with reopened.connect() as c:
            self.assertEqual(before,[tuple(r) for r in c.execute('SELECT id,username,password,admin,active FROM users ORDER BY id')])
            self.assertEqual([r[0] for r in c.execute('SELECT job_title FROM users')],['']*4)
