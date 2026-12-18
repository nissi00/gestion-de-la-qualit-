"""Fichiers et circuit réels, partages isolés, transport et messagerie sans envoi réel."""
import io
import json
import ntpath
import shutil
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from datetime import date
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET
from unittest.mock import patch
from core import Store, Error
from document_generation import generate, digest, FORMATS, W, S, filename
from document_files import DocumentFiles,FileConflict
from mailer import MailConfig
from reminder_service import ReminderService
from task_mail import PENDING, CANCELED


class API:
    address='http://127.0.0.1:8765'
    def __init__(self, store, uid=1): self.store=store;self.user={'id':uid};self.token=str(uid);self.drop_commit=False
    def request(self,path,data=None):
        if path=='/quality/workflow/prepare':return self.store.workflow.prepare(self.token,data)
        if path=='/quality/workflow/options':return self.store.workflow.options(self.token)
        if path=='/quality/structure':return self.store.register.snapshot(self.token,None)
        if path=='/quality/workflow/pending':return self.store.workflow.pending(self.token)
        if path.endswith('/workflow'):return self.store.workflow.snapshot(self.token,int(path.split('/')[3]))
        ident,action=path.split('/')[-2:]
        result=self.store.workflow.update_operation(self.token,ident,action,data)
        if action=='commit' and self.drop_commit:
            self.drop_commit=False;raise Error('Réponse perdue',503)
        return result


class Recorder:
    def __init__(self):self.calls=[]
    def send(self,*args):self.calls.append(args)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=tempfile.TemporaryDirectory();Store(cls.base.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.base.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);shutil.copytree(self.base.name,self.root/'db')
        self.store=Store(self.root/'db');self.share=self.root/'share';self.share.mkdir();self.journal=self.root/'journals'
        self.store.sessions.update({str(i):(i,time.monotonic()+3600) for i in range(1,5)});self.services=[]
        with self.store.connect() as c:c.execute("UPDATE tasks SET status='Terminée',progress=100")
    def tearDown(self):
        for service in self.services:service.close()
        self.tmp.cleanup()
    def resolve(self, path):return self.share/ntpath.basename(path)
    def files(self,uid=1):return DocumentFiles(API(self.store,uid),self.journal,self.resolve)
    def data(self,**changes):
        return dict(request_key=str(uuid.uuid4()),kind='create',doc_type='IT',process_code='CON',title='Vérifier les balances',indice='A',
                    effect_date='2026-11-20',classification='Interne',folder=r'\\test\partage\documents',format='docx',
                    writer_id=2,verifier_id=3,approver_id=4,writer_function='Technicien',verifier_function='Qualité',approver_function='Direction',
                    writing_due='2026-11-23',review_due='2026-11-24',approval_due='2026-11-25',notify=False)|changes
    def create(self,**changes):
        op=self.store.workflow.prepare('1',self.data(**changes));result=self.files().execute(op)
        return result['id']
    def transition(self,did,uid,kind='advance',comment=''):
        snapshot=self.store.workflow.snapshot(str(uid),did);d=snapshot['document'];wf=snapshot['workflow']
        op=self.store.workflow.prepare(str(uid),dict(kind=kind,request_key=str(uuid.uuid4()),document_id=did,version=d['version'],workflow_version=wf['version'],comment=comment))
        return self.files(uid).execute(op)
    def comments_transition(self,did,uid,kind='advance',comment=''):
        from word_review import SCHEME
        snap=self.store.workflow.snapshot(str(uid),did)
        op=self.store.workflow.prepare(str(uid),dict(kind=kind,word_comments=SCHEME,request_key=str(uuid.uuid4()),
            document_id=did,version=snap['document']['version'],workflow_version=snap['workflow']['version'],comment=comment))
        return self.files(uid).execute(op)
    def service(self,mode='live',provider='graph'):
        guid='12345678-1234-1234-1234-123456789abc'
        config=MailConfig(mode=mode,provider=provider,tenant=guid,client=guid,sender='sender@example.test',test_recipient='test@example.test',secret='x'*43,hour=23)
        service=ReminderService(self.store,config,Recorder());self.services.append(service);self.store.reminder_service=service;return service
    def test_create_then_successive_roles_dates_and_no_planning_task(self):
        with self.store.connect() as c:before=c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        did=self.create();d=self.store.workflow.snapshot('2',did)
        self.assertTrue(d['can_act']);self.assertEqual(d['workflow']['written_date'],'');self.assertIsNone(d['document']['pid'])
        self.assertTrue(self.resolve(d['document']['location']).is_file());self.assertEqual(len(self.store.dashboard('2')['document_actions']),1)
        with self.assertRaises(Error):self.transition(did,3)
        for uid,stage,field in [(2,'review','written_date'),(3,'approval','verified_date'),(4,'approved','approved_date')]:
            self.transition(did,uid);current=self.store.workflow.snapshot('1',did)
            self.assertEqual(current['workflow']['stage'],stage);self.assertTrue(current['workflow'][field])
        self.assertEqual(current['document']['status'],'En vigueur');self.assertFalse(current['can_act'])
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0],before)
        self.assertEqual(len(current['events']),4)

    def test_effect_date_is_stage_entry_and_existing_review_can_be_backfilled(self):
        from document_workflow import DocumentWorkflow
        with patch('document_workflow.date', wraps=date) as clock:
            clock.today.return_value = date(2026, 12, 1)
            did = self.create()
            snapshot = self.store.workflow.snapshot('1', did)
            self.assertEqual(snapshot['document']['effect_date'], '2026-12-01')
            clock.today.return_value = date(2026, 12, 2)
            self.transition(did, 2)
            snapshot = self.store.workflow.snapshot('1', did)
            self.assertEqual(snapshot['document']['status'], 'En vérification')
            self.assertEqual(snapshot['document']['effect_date'], '2026-12-02')
            self.assertEqual(self.store.quality.snapshot('1', None)['documents'][0]['review_date'], '')
            with self.store.connect() as connection:
                connection.execute("UPDATE quality_documents SET status='En rédaction',effect_date='' WHERE id=?", (did,))
            DocumentWorkflow(self.store)
            self.assertEqual(self.store.workflow.snapshot('1', did)['document']['effect_date'], '2026-12-02')
            clock.today.return_value = date(2026, 12, 3)
            self.transition(did, 3)
            self.assertEqual(self.store.workflow.snapshot('1', did)['document']['effect_date'], '2026-12-03')
            clock.today.return_value = date(2026, 12, 4)
            self.transition(did, 4, 'correct', 'Préciser le contenu.')
            self.assertEqual(self.store.workflow.snapshot('1', did)['document']['effect_date'], '2026-12-04')
            for person in (2, 3, 4):
                self.transition(did, person)
            approved = self.store.workflow.snapshot('1', did)['document']
            self.assertEqual(approved['effect_date'], '2026-12-04')
            self.assertEqual(self.store.quality.snapshot('1', None)['documents'][0]['review_date'], '2029-12-04')

    def test_excel_review_accepts_annotations_and_rejects_modified_cells(self):
        from document_files import ContentChanged
        from excel_review import LEGACY_SCHEME, SCHEME, content_digest
        from word_review import REL
        did = self.create(doc_type='REG', format='xlsx')
        path = self.resolve(self.store.workflow.snapshot('1', did)['document']['location'])
        self.transition(did, 2)
        original = path.read_bytes()
        archive = ZipFile(io.BytesIO(original))
        self.assertEqual(ET.fromstring(archive.read('xl/workbook.xml')).find(f'{{{S}}}workbookProtection').get('lockStructure'), '1')
        for part in ('xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml'):
            self.assertEqual(ET.fromstring(archive.read(part)).find(f'{{{S}}}sheetProtection').get('sheet'), '1')
        self.assertEqual(self.store.workflow.snapshot('1', did)['workflow']['content_scheme'], SCHEME)
        rel_path = 'xl/worksheets/_rels/sheet1.xml.rels'
        thread_path = 'xl/threadedComments/threadedComment1.xml'
        root = ET.fromstring(archive.read(rel_path)) if rel_path in archive.namelist() else ET.Element(f'{{{REL}}}Relationships')
        ET.SubElement(root, f'{{{REL}}}Relationship', Id='rId999', Target='../threadedComments/threadedComment1.xml',
                      Type='http://schemas.microsoft.com/office/2017/10/relationships/threadedComment')

        def rewrite(parts, removed=()):
            output = io.BytesIO()
            with ZipFile(output, 'w', ZIP_DEFLATED) as result:
                for name in archive.namelist():
                    if name not in parts and name not in removed:
                        result.writestr(name, archive.read(name))
                for name, value in parts.items():
                    result.writestr(name, value)
            return output.getvalue()

        comments = '<threadedComments xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"><threadedComment ref="B3"><text>À préciser</text></threadedComment></threadedComments>'
        # Excel insère le dessin des notes en première position et renumérote
        # le dessin qui portait déjà le logo dans l’en-tête de la seconde feuille.
        logo = 'xl/drawings/vmlDrawing1.vml'
        logo_links = 'xl/drawings/_rels/vmlDrawing1.vml.rels'
        sheet_links = 'xl/worksheets/_rels/sheet2.xml.rels'
        styles = ET.fromstring(archive.read('xl/styles.xml'))
        fonts = styles.find(f'{{{S}}}fonts')
        font = ET.SubElement(fonts, f'{{{S}}}font')
        ET.SubElement(font, f'{{{S}}}name', val='Tahoma')
        fonts.set('count', str(len(fonts)))
        parts = {
            rel_path: ET.tostring(root), thread_path: comments,
            logo: '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">'
                  '<v:shape><x:ClientData ObjectType="Note"/></v:shape></xml>',
            'xl/drawings/vmlDrawing2.vml': archive.read(logo),
            'xl/drawings/_rels/vmlDrawing2.vml.rels': archive.read(logo_links),
            sheet_links: archive.read(sheet_links).replace(b'vmlDrawing1.vml', b'vmlDrawing2.vml'),
            'xl/styles.xml': ET.tostring(styles),
        }
        removed = (logo_links,)
        annotated = rewrite(parts, removed)
        self.assertNotEqual(content_digest(original, LEGACY_SCHEME), content_digest(annotated, LEGACY_SCHEME))
        self.assertEqual(content_digest(original), content_digest(annotated))
        changed_logo = archive.read(logo).replace(b'width:', b'height:', 1)
        self.assertNotEqual(content_digest(original), content_digest(rewrite(
            dict(parts, **{'xl/drawings/vmlDrawing2.vml': changed_logo}), removed
        )))
        sheet = 'xl/worksheets/sheet1.xml'
        edited = archive.read(sheet).replace('Vérifier les balances'.encode(), b'MODIFICATION')
        self.assertNotEqual(edited, archive.read(sheet))
        path.write_bytes(rewrite(dict(parts, **{sheet: edited}), removed))
        with self.assertRaises(ContentChanged):
            self.transition(did, 3)
        path.write_bytes(annotated)
        self.transition(did, 3)
        self.assertEqual(ZipFile(path).read(thread_path).decode(), comments)
        self.transition(did, 4, 'correct', 'Préciser la cellule.')
        with ZipFile(path) as draft:
            self.assertIsNone(ET.fromstring(draft.read(sheet)).find(f'{{{S}}}sheetProtection'))
            self.assertEqual(draft.read(thread_path).decode(), comments)

    def test_prepared_legacy_excel_operation_can_resume_and_upgrade(self):
        from excel_review import LEGACY_SCHEME, SCHEME
        did = self.create(doc_type='REG', format='xlsx')
        snap = self.store.workflow.snapshot('2', did)
        op = self.store.workflow.prepare('2', dict(kind='advance', request_key=str(uuid.uuid4()),
            document_id=did, version=snap['document']['version'], workflow_version=snap['workflow']['version']))
        op['payload'].pop('excel_scheme')
        with self.store.connect() as connection:
            connection.execute('UPDATE document_operations SET payload=? WHERE id=?', (
                json.dumps(op['payload']), op['id']
            ))
        self.files(2).execute(op)
        self.assertEqual(self.store.workflow.snapshot('1', did)['workflow']['content_scheme'], LEGACY_SCHEME)

        self.transition(did, 3)
        self.assertEqual(self.store.workflow.snapshot('1', did)['workflow']['content_scheme'], SCHEME)
        self.transition(did, 4)
        self.assertEqual(self.store.workflow.snapshot('1', did)['workflow']['stage'], 'approved')

    def test_word_comments_can_be_saved_in_review_and_approval_then_corrected(self):
        from word_review import SCHEME,W
        from test_word_review import written_document,commented_document
        did=self.create(word_comments=SCHEME)
        snap=self.store.workflow.snapshot('2',did);path=self.resolve(snap['document']['location'])
        path.write_bytes(written_document(path.read_bytes()))
        self.comments_transition(did,2)
        path.write_bytes(commented_document(path.read_bytes(),modern=True))
        comments=ZipFile(path).read('word/comments.xml')
        self.comments_transition(did,3)
        snap=self.store.workflow.snapshot('4',did)
        self.assertEqual(snap['workflow']['stage'],'approval');self.assertTrue(snap['workflow']['verified_date'])
        self.assertEqual(ZipFile(path).read('word/comments.xml'),comments)
        # The approver requests a correction; comments remain available to the writer.
        self.comments_transition(did,4,'correct','Voir les commentaires dans Word.')
        snap=self.store.workflow.snapshot('2',did);self.assertEqual(snap['workflow']['stage'],'writing')
        self.assertEqual(snap['workflow']['verified_date'],'')
        settings=ET.fromstring(ZipFile(path).read('word/settings.xml'))
        self.assertIsNone(settings.find('{'+W+'}documentProtection'))
        path.write_bytes(self.edited_word(path.read_bytes()))
        for uid in (2,3,4):self.comments_transition(did,uid)
        self.assertEqual(self.store.workflow.snapshot('1',did)['workflow']['stage'],'approved')
        self.assertEqual(ZipFile(path).read('word/comments.xml'),comments)
        self.assertIn(b'MODIFICATION A CONSERVER',ZipFile(path).read('word/document.xml'))
        self.assertEqual(ET.fromstring(ZipFile(path).read('word/settings.xml')).find('{'+W+'}documentProtection').get('{'+W+'}edit'),'readOnly')

    def test_word_body_change_refuses_validation_without_leaving_a_lock(self):
        from word_review import SCHEME
        from document_files import ContentChanged
        did=self.create(word_comments=SCHEME);self.comments_transition(did,2)
        snap=self.store.workflow.snapshot('3',did);path=self.resolve(snap['document']['location'])
        changed=self.edited_word(path.read_bytes());path.write_bytes(changed)
        with self.assertRaises(ContentChanged):self.comments_transition(did,3)
        self.assertEqual(path.read_bytes(),changed)
        self.assertEqual(self.store.workflow.pending('3'),[])
        self.assertEqual(self.store.workflow.snapshot('3',did)['workflow']['stage'],'review')
        self.comments_transition(did,3,'correct','Corriger ce contenu.')
        self.assertEqual(self.store.workflow.snapshot('2',did)['workflow']['stage'],'writing')

    def test_legacy_word_mode_is_enabled_without_resetting_dates_or_sending_mail(self):
        from word_review import SCHEME
        service=self.service()
        did=self.create(notify=True);self.transition(did,2)
        before=self.store.workflow.snapshot('3',did)
        with self.store.connect() as c:mail_count=c.execute('SELECT COUNT(*) FROM mail_outbox').fetchone()[0]
        service.close()  # Opening a document must not depend on the mail service.
        self.comments_transition(did,3,'protect')
        after=self.store.workflow.snapshot('3',did)
        for key in ('stage','cycle','serial','written_date','verified_date','approved_date'):
            self.assertEqual(before['workflow'][key],after['workflow'][key])
        self.assertEqual(after['workflow']['content_scheme'],SCHEME)
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM mail_outbox').fetchone()[0],mail_count)
        with self.assertRaisesRegex(Error,'client.*jour'):self.transition(did,3)

    def test_server_checks_content_proof_and_rejects_old_or_changed_proofs(self):
        from word_review import SCHEME,content_digest
        did=self.create(word_comments=SCHEME);self.comments_transition(did,2)
        snap=self.store.workflow.snapshot('3',did);path=self.resolve(snap['document']['location'])
        op=self.store.workflow.prepare('3',dict(kind='advance',word_comments=SCHEME,request_key=str(uuid.uuid4()),
            document_id=did,version=snap['document']['version'],workflow_version=snap['workflow']['version']))
        before=path.read_bytes();after=generate(op['payload']['meta'],before)
        proof=dict(before_digest=digest(before),after_digest=digest(after))
        with self.assertRaisesRegex(Error,'Empreinte du contenu Word'):
            self.store.workflow.update_operation('3',op['id'],'intent',proof)
        proof['word_content']=dict(scheme=SCHEME,before='0'*64,after=content_digest(after))
        with self.assertRaisesRegex(Error,'contenu.*changé'):
            self.store.workflow.update_operation('3',op['id'],'intent',proof)
        proof['word_content']['before']=content_digest(before)
        self.store.workflow.update_operation('3',op['id'],'intent',proof)
        proof['word_content']['after']='1'*64
        with self.assertRaisesRegex(Error,'autre empreinte'):
            self.store.workflow.update_operation('3',op['id'],'intent',proof)
    def test_process_roles_distinct_dates_and_formats_enforced(self):
        for changes in [dict(writer_id=3),dict(verifier_id=4),dict(writing_due='2026-11-26'),dict(approval_due=''),dict(doc_type='FTE',format='docx'),dict(writer_id=True)]:
            with self.assertRaises(Error,msg=str(changes)):self.store.workflow.prepare('1',self.data(**changes))
        self.create(process_code='SMQ',writer_id=2,verifier_id=2,approver_id=2)
    def test_file_collision_does_not_create_registry_record_or_overwrite(self):
        op=self.store.workflow.prepare('1',self.data());target=self.resolve(op['payload']['destination']);target.write_bytes(b'Original')
        with self.assertRaisesRegex(Error,'déjà'):self.files().execute(op)
        self.assertEqual(target.read_bytes(),b'Original')
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_documents').fetchone()[0],0)
        self.files().cancel(op);self.assertEqual(target.read_bytes(),b'Original')
    def test_resume_after_lost_commit_response_is_idempotent_and_cancel_keeps_committed_file(self):
        op=self.store.workflow.prepare('1',self.data());api=API(self.store);client=DocumentFiles(api,self.journal,self.resolve);api.drop_commit=True
        with self.assertRaisesRegex(Error,'perdue'):client.execute(op)
        result=client.execute(op);self.assertTrue(result['ok']);client.cancel(op)
        self.assertTrue(self.resolve(op['payload']['destination']).is_file())
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_documents').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM document_events').fetchone()[0],1)

    @staticmethod
    def edited_word(data):
        source=ZipFile(io.BytesIO(data));out=io.BytesIO()
        with ZipFile(out,'w',ZIP_DEFLATED) as target:
            for item in source.infolist():
                raw=source.read(item.filename)
                if item.filename=='word/document.xml':raw=raw.replace(b'</w:body>',b'<w:p><w:r><w:t>MODIFICATION A CONSERVER</w:t></w:r></w:p></w:body>')
                target.writestr(item,raw)
        return out.getvalue()

    def pending_review_conflict(self):
        # Same scenario as PO-RSE: one writer/verifier and a different approver.
        did=self.create(doc_type='PO',process_code='RSE',writer_id=2,verifier_id=2,approver_id=4)
        self.transition(did,2);snapshot=self.store.workflow.snapshot('2',did);doc=snapshot['document'];wf=snapshot['workflow']
        op=self.store.workflow.prepare('2',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,version=doc['version'],workflow_version=wf['version']))
        client=self.files(2);path=self.resolve(doc['location']);atomic=client._atomic
        def locked(destination,data):
            if destination==path:raise PermissionError('Word encore ouvert')
            return atomic(destination,data)
        with patch.object(client,'_atomic',side_effect=locked),self.assertRaises(Error):client.execute(op)
        changed=self.edited_word(path.read_bytes());path.write_bytes(changed)
        return did,op,client,path,changed

    def test_changed_file_resume_can_cancel_without_overwriting_and_then_finish_same_person_review(self):
        did,op,client,path,changed=self.pending_review_conflict()
        with self.assertRaises(FileConflict):client.execute(op)
        before=self.store.workflow.snapshot('2',did)
        result=client.cancel(op);self.assertEqual(result['state'],'canceled');self.assertTrue(result['preserved_current'])
        self.assertEqual(path.read_bytes(),changed);self.assertEqual(self.store.workflow.pending('2'),[])
        journal=client.root/op['id'];self.assertEqual((journal/'current.office').read_bytes(),changed)
        self.assertTrue((journal/'before.office').is_file());self.assertTrue((journal/'after.office').is_file())
        self.assertEqual(json.loads((journal/'cancellation.json').read_text(encoding='utf-8'))['observed_digest'],digest(changed))
        after=self.store.workflow.snapshot('2',did)
        self.assertEqual(after['workflow'],before['workflow']);self.assertEqual(after['events'],before['events'])
        self.transition(did,2,'correct','Reprendre le document modifié')
        self.transition(did,2);self.transition(did,2);self.transition(did,4)
        final=self.store.workflow.snapshot('1',did);self.assertEqual(final['workflow']['stage'],'approved')
        self.assertTrue(b'MODIFICATION A CONSERVER' in ZipFile(path).read('word/document.xml'))

    def test_cancel_response_loss_is_idempotent_and_preserves_recovery_copies(self):
        did,op,client,path,changed=self.pending_review_conflict();request=client.api.request;dropped=False
        def drop(path,data=None):
            nonlocal dropped
            result=request(path,data)
            if path.endswith('/cancel') and data.get('rollback_complete') and not dropped:
                dropped=True;raise Error('Reponse perdue',503)
            return result
        with patch.object(client.api,'request',side_effect=drop),self.assertRaises(Error):client.cancel(op)
        self.assertEqual(path.read_bytes(),changed);self.assertEqual(client.cancel(op)['state'],'canceled')
        self.assertEqual(path.read_bytes(),changed);self.assertTrue((client.root/op['id']/'current.office').exists())
        self.assertEqual(self.store.workflow.pending('2'),[])

    def test_committed_operation_retry_does_not_overwrite_later_word_changes(self):
        op=self.store.workflow.prepare('1',self.data());api=API(self.store);client=DocumentFiles(api,self.journal,self.resolve);api.drop_commit=True
        with self.assertRaises(Error):client.execute(op)
        path=self.resolve(op['payload']['destination']);changed=self.edited_word(path.read_bytes());path.write_bytes(changed)
        result=client.execute(op);self.assertTrue(result['ok']);self.assertEqual(path.read_bytes(),changed)
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM document_events').fetchone()[0],1)

    def test_canceled_uncommitted_creation_keeps_modified_file_without_creating_a_record(self):
        op=self.store.workflow.prepare('1',self.data());api=API(self.store);client=DocumentFiles(api,self.journal,self.resolve);request=api.request
        def fail(endpoint,data=None):
            if endpoint.endswith('/commit'):raise Error('Serveur indisponible',503)
            return request(endpoint,data)
        with patch.object(api,'request',side_effect=fail),self.assertRaises(Error):client.execute(op)
        path=self.resolve(op['payload']['destination']);changed=self.edited_word(path.read_bytes());path.write_bytes(changed)
        result=client.cancel(op);self.assertTrue(result['preserved_current']);self.assertTrue(result['new_document'])
        self.assertEqual(path.read_bytes(),changed);self.assertEqual(self.store.workflow.pending('1'),[])
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_documents').fetchone()[0],0)

    def test_case_only_filename_change_cancellation_restores_instead_of_deleting_existing_file(self):
        did=self.create(title='DocumentCas');snapshot=self.store.workflow.snapshot('1',did);doc=snapshot['document'];wf=snapshot['workflow']
        original=self.resolve(doc['location']);lower=original.with_name(original.name.lower());original.rename(lower);before=lower.read_bytes()
        # Model the case-insensitive mapping used by Windows paths on every CI OS.
        resolve=lambda value:self.share/ntpath.basename(value).lower()
        api=API(self.store);client=DocumentFiles(api,self.journal,resolve);request=api.request
        data=self.data(kind='edit',document_id=did,version=doc['version'],workflow_version=wf['version'],title='DOCUMENTCAS')
        op=self.store.workflow.prepare('1',data)
        def fail(endpoint,data=None):
            if endpoint.endswith('/commit'):raise Error('Serveur indisponible',503)
            return request(endpoint,data)
        with patch.object(api,'request',side_effect=fail),self.assertRaises(Error):client.execute(op)
        self.assertNotEqual(lower.read_bytes(),before);client.cancel(op)
        self.assertTrue(lower.is_file());self.assertEqual(lower.read_bytes(),before)

    def test_missing_shared_file_cancellation_keeps_recovery_copies_without_recreating_it(self):
        did,op,client,path,changed=self.pending_review_conflict();path.unlink()
        result=client.cancel(op);self.assertTrue(result['file_missing']);self.assertFalse(path.exists())
        self.assertTrue((client.root/op['id']/'before.office').exists());self.assertEqual(self.store.workflow.pending('2'),[])
    def test_cancel_restores_uncommitted_metadata_patch(self):
        did=self.create();snapshot=self.store.workflow.snapshot('2',did);d=snapshot['document'];wf=snapshot['workflow'];path=self.resolve(d['location']);original=path.read_bytes()
        op=self.store.workflow.prepare('2',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,version=d['version'],workflow_version=wf['version']))
        api=API(self.store,2);real=api.request
        def fail(path,data=None):
            if path.endswith('/commit'):raise Error('Panne avant validation',503)
            return real(path,data)
        with patch.object(api,'request',side_effect=fail),self.assertRaises(Error):DocumentFiles(api,self.journal,self.resolve).execute(op)
        self.assertNotEqual(path.read_bytes(),original)
        self.files(2).cancel(op);self.assertEqual(path.read_bytes(),original);self.assertEqual(self.store.workflow.snapshot('2',did)['workflow']['stage'],'writing')
    def test_corrections_clear_dates_and_changed_file_cannot_be_approved(self):
        did=self.create();self.transition(did,2);doc=self.store.workflow.snapshot('3',did)['document'];path=self.resolve(doc['location'])
        content=ZipFile(io.BytesIO(path.read_bytes()));out=io.BytesIO()
        with ZipFile(out,'w',ZIP_DEFLATED) as z:
            for item in content.infolist():
                raw=content.read(item.filename)
                if item.filename=='word/document.xml':raw=raw.replace(b'</w:body>',b'<w:p><w:r><w:t>CORPS MODIFIE</w:t></w:r></w:p></w:body>')
                z.writestr(item,raw)
        path.write_bytes(out.getvalue())
        snap=self.store.workflow.snapshot('3',did);op=self.store.workflow.prepare('3',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,version=snap['document']['version'],workflow_version=snap['workflow']['version']))
        with self.assertRaisesRegex(Error,'changé'):self.files(3).execute(op)
        self.files(3).cancel(op)
        self.transition(did,3,'correct','Préciser la tolérance');wf=self.store.workflow.snapshot('2',did)['workflow']
        self.assertEqual(wf['stage'],'writing');self.assertEqual(wf['written_date'],'');self.assertEqual(wf['cycle'],2)
        self.transition(did,2);self.transition(did,3);self.transition(did,4)
    def test_deliverable_reuses_task_and_support_never_closes_it(self):
        for delivery in (True,False):
            with self.store.connect() as c:c.execute("UPDATE tasks SET status='À faire',progress=0,assignee=2,predecessor=NULL WHERE id=4")
            did=self.create(task_id=4,delivery=delivery)
            dashboard=self.store.dashboard('2');self.assertEqual(len(dashboard['document_actions']),0 if delivery else 1)
            task=next(t for t in dashboard['tasks'] if t['id']==4);self.assertEqual(len(task['document_actions']),1 if delivery else 0)
            doc=self.store.workflow.snapshot('1',did)['document'];self.assertEqual(doc['pid'],1)
            with self.assertRaises(Error):self.store.quality.assign_documents('1',2,{'document_ids':[did]})
            for uid in (2,3,4):self.transition(did,uid)
            with self.store.connect() as c:self.assertEqual(c.execute('SELECT status FROM tasks WHERE id=4').fetchone()[0],'Terminée' if delivery else 'À faire')
    def test_mail_stage_only_immediate_and_cancel_stale_before_dispatch(self):
        service=self.service();did=self.create(notify=True)
        service.dispatch();self.assertEqual(len(service.mailer.calls),1);self.assertEqual(service.mailer.calls[0][0],'alice@example.invalid')
        self.transition(did,2);self.transition(did,3,'correct','Compléter le document')
        service.dispatch();self.assertEqual(len(service.mailer.calls),2);self.assertEqual(service.mailer.calls[-1][0],'alice@example.invalid')
        with self.store.connect() as c:self.assertEqual(c.execute("SELECT status FROM mail_outbox WHERE kind='document' AND uid=3").fetchone()[0],CANCELED)
    def test_simulation_never_becomes_mail_and_outlook_claim_uses_existing_protocol(self):
        simulated=self.service(mode='simulation');did=self.create(notify=True);simulated.close()
        service=self.service(provider='outlook');self.assertIsNone(service.claim_outlook()['job'])
        self.transition(did,2);job=service.claim_outlook()['job'];self.assertEqual(job['recipient'],'bruno@example.invalid')
        self.assertEqual(job['mode'],'live');self.assertIn('Vérification',job['subject']);service.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertIsNone(service.claim_outlook()['job'])
    def test_legacy_documents_stay_without_workflow_and_nte_migration_preserves_old_reference_and_assignment(self):
        q=self.store.quality;doc=q.save_document('1',None,dict(doc_type='REG',process_code='SMQ',title='Ancien registre',indice='A'))['document']
        with self.store.connect() as c:
            c.execute("DELETE FROM document_settings WHERE key='nte_to_reg_v1'")
            c.execute("UPDATE quality_documents SET doc_type='NTE',reference='NTE-SMQ-001' WHERE id=?",(doc['id'],))
            q._reserve(c,None,'NTE-SMQ-001',doc['id'])
        migrated=Store(self.root/'db');migrated.sessions=self.store.sessions
        snap=migrated.quality.snapshot('1',None);new=snap['documents'][0]
        self.assertEqual(new['doc_type'],'REG');self.assertEqual(new['reference'],'REG-SMQ-002');self.assertIsNone(new['pid']);self.assertIsNone(new['workflow'])
        self.assertEqual(snap['history'][0]['old_reference'],'NTE-SMQ-001')
        with migrated.connect() as c:self.assertEqual(c.execute("SELECT document_id FROM quality_references WHERE reference='NTE-SMQ-001'").fetchone()[0],doc['id'])
    def test_all_seven_types_native_templates_and_excel_has_no_external_link_or_sample_inputs(self):
        op=self.store.workflow.prepare('1',self.data());base=op['payload']['meta']
        for kind,formats in FORMATS.items():
            for fmt in formats:
                meta=dict(base,doc_type=kind,reference=kind+'-CON-001',format=fmt);data=generate(meta);z=ZipFile(io.BytesIO(data))
                self.assertEqual(z.testzip(),None);self.assertTrue(filename(meta).endswith('.'+fmt))
                if fmt=='docx':
                    xml=b''.join(z.read(n) for n in z.namelist() if n.startswith('word/') and n.endswith('.xml'))
                    self.assertNotIn(b'{{',xml);self.assertIn(meta['reference'].encode(),xml);self.assertTrue(any(n.startswith('word/media/') for n in z.namelist()))
                    self.assertNotIn(b'PR-XXX-XXX',xml);self.assertNotIn(b'IT-XXX-XXX',xml);self.assertNotIn(b'REG-XXX-XXX',xml)
                else:
                    self.assertFalse(any('externalLink' in n for n in z.namelist()))
                    workbook = ET.fromstring(z.read('xl/workbook.xml'))
                    sheets = workbook.findall('{'+S+'}sheets/{'+S+'}sheet')
                    if kind == 'REG':
                        self.assertEqual([sheet.get('name') for sheet in sheets], ['Page de Garde', 'Feuil1'])
                    else:
                        self.assertEqual(len(sheets), 3)
                        raw = z.read('xl/worksheets/sheet3.xml')
                        self.assertNotIn(b'[1]', raw)
                        cells = {c.get('r'): c for c in ET.fromstring(raw).iter('{'+S+'}c')}
                        self.assertEqual(len(cells['A12']), 0)
                        self.assertIsNotNone(cells['F12'].find('{'+S+'}f'))
                    cover=ET.fromstring(z.read('xl/worksheets/sheet1.xml'));fields={c.get('r'):''.join(c.itertext()) for c in cover.iter('{'+S+'}c')}
                    classification = {c.get('r'): c for c in cover.iter('{'+S+'}c')
                                      if c.get('r') in ('D7', 'F7', 'H7')}
                    for address, category in (('D7', 'Public'), ('F7', 'Interne'), ('H7', 'Confidentiel')):
                        cell = classification[address]
                        self.assertEqual(cell.get('t'), 'b')
                        self.assertEqual(cell.findtext('{'+S+'}v'), str(int(meta['classification'] == category)))
                    self.assertEqual(fields['B3'],meta['title']);self.assertEqual(fields['I3'],meta['reference']);self.assertEqual(fields['B12'],meta['writer'])
    def test_metadata_changes_and_revision_preserve_written_body_and_old_file(self):
        did=self.create();snapshot=self.store.workflow.snapshot('1',did);old=snapshot['document'];wf=snapshot['workflow'];path=self.resolve(old['location'])
        z=ZipFile(io.BytesIO(path.read_bytes()));out=io.BytesIO()
        with ZipFile(out,'w',ZIP_DEFLATED) as target:
            for item in z.infolist():target.writestr(item,z.read(item.filename).replace(b'</w:body>',b'<w:p><w:r><w:t>CONTENU REDIGE</w:t></w:r></w:p></w:body>') if item.filename=='word/document.xml' else z.read(item.filename))
        path.write_bytes(out.getvalue());original=path.read_bytes()
        data=self.data(kind='revise',document_id=did,version=old['version'],workflow_version=wf['version'],indice='B',comment='Nouvelle tolérance')
        op=self.store.workflow.prepare('1',data);self.files().execute(op)
        current=self.store.workflow.snapshot('1',did);newpath=self.resolve(current['document']['location'])
        self.assertNotEqual(newpath,path);self.assertEqual(path.read_bytes(),original);self.assertTrue(b'CONTENU REDIGE' in ZipFile(newpath).read('word/document.xml'))
        self.assertEqual(current['workflow']['stage'],'writing');self.assertEqual(current['document']['indice'],'B')
        xml=ET.fromstring(ZipFile(newpath).read('word/document.xml'));tags=list(xml.iter('{'+W+'}tag'))
        self.assertTrue(any(tag.get('{'+W+'}val')=='archive:tp:history_indice' for tag in tags))

    def test_global_document_can_be_assigned_later_and_continue_its_circuit(self):
        did=self.create();self.store.quality.assign_documents('1',1,dict(document_ids=[did]))
        self.transition(did,2);self.transition(did,3);self.transition(did,4)
        self.assertEqual(self.store.workflow.snapshot('1',did)['document']['pid'],1)

    def test_global_metadata_edit_by_nonmember_keeps_body_and_restarts_changed_inputs(self):
        did=self.create()
        self.store.quality.assign_documents('1',1,dict(document_ids=[did]));self.transition(did,2)
        snapshot=self.store.workflow.snapshot('4',did);old=snapshot['document'];wf=snapshot['workflow']
        data=self.data(kind='edit',document_id=did,version=old['version'],workflow_version=wf['version'],title='Nouvelle consigne documentaire')
        op=self.store.workflow.prepare('4',data);self.files(4).execute(op)
        self.assertEqual(self.store.workflow.snapshot('1',did)['workflow']['stage'],'writing')

    def test_outbox_migration_keeps_existing_rows_and_outlook_claims(self):
        service=self.service(provider='outlook')
        with self.store.connect() as c:
            c.execute("UPDATE tasks SET status='À faire',progress=0,predecessor=NULL WHERE id=4")
            from task_mail import queue_creation
            queue_creation(self.store,c,4)
        job=service.claim_outlook()['job'];service.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'));service.close()
        with self.store.connect() as c:
            c.execute('PRAGMA foreign_keys=OFF')
            schema=c.execute("SELECT sql FROM sqlite_master WHERE name='mail_outbox'").fetchone()[0]
            schema=schema.replace('CREATE TABLE mail_outbox','CREATE TABLE old_outbox').replace('tid INTEGER REFERENCES','tid INTEGER NOT NULL REFERENCES')
            c.execute(schema);cols=','.join(r['name'] for r in c.execute('PRAGMA table_info(mail_outbox)'))
            c.execute(f'INSERT INTO old_outbox({cols}) SELECT {cols} FROM mail_outbox');c.execute('DROP TABLE mail_outbox');c.execute('ALTER TABLE old_outbox RENAME TO mail_outbox');c.commit()
        service=self.service(provider='outlook')
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM mail_outbox WHERE id=?',(job['id'],)).fetchone()[0],1)
            self.assertEqual(c.execute('SELECT token FROM outlook_claims WHERE outbox_id=?',(job['id'],)).fetchone()[0],job['claim'])
            self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(next(r for r in c.execute('PRAGMA table_info(mail_outbox)') if r['name']=='tid')['notnull'],0)
        self.create(notify=True);self.assertIsNotNone(service.claim_outlook()['job'])

    def test_transport_exposes_real_creation_and_step_endpoints(self):
        import threading
        from transport import Server,Client
        server=Server(('127.0.0.1',0),self.store);worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            api=Client(f'http://127.0.0.1:{server.server_port}');api.token='1';api.user={'id':1}
            self.assertIn('document_workflow',api.request('/health')['features']);self.assertEqual(len(api.request('/quality/workflow/options')['users']),4)
            op=api.request('/quality/workflow/prepare',self.data());did=DocumentFiles(api,self.journal,self.resolve).execute(op)['id']
            api.token='2';api.user={'id':2};snap=api.request(f'/quality/documents/{did}/workflow');self.assertTrue(snap['can_act'])
            op=api.request('/quality/workflow/prepare',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,version=snap['document']['version'],workflow_version=snap['workflow']['version']))
            DocumentFiles(api,self.journal,self.resolve).execute(op);self.assertEqual(api.request(f'/quality/documents/{did}/workflow')['workflow']['stage'],'review')
            self.assertEqual(api.request('/quality/workflow/pending'),[])
        finally:server.shutdown();server.server_close();worker.join(timeout=5)
