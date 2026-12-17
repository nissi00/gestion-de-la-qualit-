"""Parcours commun registre/planning, avec vrais fichiers dans un partage isolé."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from core import Store
from document_files import DocumentFiles
from test_document_workflow import API
try:
    from PySide6.QtWidgets import QApplication,QWidget,QDialog,QMessageBox
    from document_workflow_ui import WorkflowForm,WorkflowDialog
    QT_AVAILABLE=True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6','shiboken6')):raise
    QT_AVAILABLE=False


@unittest.skipUnless(QT_AVAILABLE,'PySide6 requis pour les tests d’interface')
class WorkflowUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=Store(self.root/'db',demo=True)
        self.store.sessions.update({str(i):(i,time.monotonic()+3600) for i in range(1,5)})
        self.api=API(self.store);self.host=QWidget();self.share=self.root/'share';self.share.mkdir()
        import ntpath
        self.resolve=lambda path:self.share/ntpath.basename(path)
    def tearDown(self):self.host.close();self.host.deleteLater();self.app.processEvents();self.tmp.cleanup()
    def fill(self,form):
        form.doc_type.setCurrentIndex(form.doc_type.findData('IT'));form.process_code.setCurrentIndex(form.process_code.findData('CON'))
        form.title.setText('Contrôle dimensionnel');form.folder.setText(r'\\test\partage\documents')
        for role,uid in [('writer',2),('verifier',3),('approver',4)]:
            person = form.role_fields[role][0]
            person.setCurrentIndex(person.findData(uid))
    def client(self,api):return DocumentFiles(api,self.root/'journals',self.resolve)
    def create_record(self,legacy=False):
        form=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None));self.fill(form)
        data=form.payload()
        if legacy:data.pop('word_comments',None)
        op=self.api.request('/quality/workflow/prepare',data)
        did=self.client(self.api).execute(op)['id'];form.deleteLater()
        return did

    def test_word_open_mode_follows_role_and_stage(self):
        from document_workflow_ui import open_document
        did=self.create_record()
        with patch('word_open.open_word') as opened:
            open_document(self.api,did,self.host)
            self.assertEqual(opened.call_args.args[1],'read')
            self.api.user={'id':2};self.api.token='2'
            open_document(self.api,did,self.host)
            self.assertEqual(opened.call_args.args[1],'edit')
            dialog=WorkflowDialog(self.api,did,self.host)
            with (patch('document_workflow_ui.DocumentFiles', side_effect=self.client),
                  patch('document_workflow_ui.NextDeadlineForm.exec', new=lambda form: (form.save(), form.result())[1])):
                dialog.transition('advance')
            self.assertEqual(dialog.data['workflow']['stage'],'review')
            self.api.user={'id':3};self.api.token='3'
            open_document(self.api,did,self.host)
            self.assertEqual(opened.call_args.args[1],'comments')
            self.api.user={'id':4};self.api.token='4'
            open_document(self.api,did,self.host)
            self.assertEqual(opened.call_args.args[1],'read')
            dialog.close();dialog.deleteLater()

    def test_existing_word_can_activate_comments_on_open_without_advancing(self):
        from document_workflow_ui import open_document
        from word_review import SCHEME
        import uuid
        did=self.create_record(legacy=True)
        snap=self.store.workflow.snapshot('2',did)
        op=self.store.workflow.prepare('2',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,
            version=snap['document']['version'],workflow_version=snap['workflow']['version'],next_due='2026-11-25'))
        self.client(API(self.store,2)).execute(op)
        self.api.user={'id':3};self.api.token='3'
        with patch('document_workflow_ui.DocumentFiles',side_effect=self.client),patch('word_open.open_word') as opened:
            self.assertTrue(open_document(self.api,did,self.host))
            self.assertEqual(opened.call_args.args[1],'comments')
        current=self.store.workflow.snapshot('3',did)
        self.assertEqual(current['workflow']['stage'],'review')
        self.assertEqual(current['workflow']['content_scheme'],SCHEME)

    def test_old_server_keeps_existing_opening_without_claiming_comment_support(self):
        from document_workflow_ui import open_document
        from unittest.mock import MagicMock
        api=MagicMock();api.request.return_value=dict(document={'location':'test.docx'},workflow={'format':'docx','stage':'review'})
        with patch('document_workflow_ui.open_file') as legacy,patch('word_open.open_word') as controlled:
            self.assertFalse(open_document(api,12,self.host))
            legacy.assert_called_once_with('test.docx',self.host);controlled.assert_not_called()
    def test_same_form_creates_physical_file_and_editable_workflow_controls(self):
        snapshot=self.store.quality.snapshot('1',None);form=WorkflowForm(self.api,self.host,snapshot);self.fill(form)
        self.assertFalse(form.notify.isChecked());self.assertTrue(form.location.isReadOnly())
        with patch('document_workflow_ui.DocumentFiles',side_effect=self.client):form.save()
        self.assertEqual(form.result(),QDialog.Accepted,form.error.text());did=form.saved_id
        self.assertEqual(len(list(self.share.iterdir())),1)
        self.api.user={'id':2};self.api.token='2';dialog=WorkflowDialog(self.api,did,self.host)
        from PySide6.QtWidgets import QPushButton
        self.assertTrue(any(b.text()=='Rédaction terminée' for b in dialog.findChildren(QPushButton)))
        from PySide6.QtCore import QDate

        def transmit(form):
            self.assertTrue(form.deadline.calendarPopup())
            form.deadline.setDate(QDate(2026, 11, 25))
            form.save()
            return form.result()

        with (patch('document_workflow_ui.DocumentFiles', side_effect=self.client),
              patch('document_workflow_ui.NextDeadlineForm.exec', new=transmit)):
            dialog.transition('advance')
        self.assertTrue(dialog.changed,dialog.error.text())
        workflow = self.store.workflow.snapshot('3', did)['workflow']
        self.assertEqual(workflow['stage'], 'review')
        self.assertEqual(workflow['review_due'], '2026-11-25')
        self.assertEqual(workflow['approval_due'], '')
        dialog.close();form.deleteLater()
    def test_task_context_prefills_writer_and_deliverable_switch_does_not_create_task(self):
        with self.store.connect() as c:
            task=dict(c.execute('SELECT * FROM tasks WHERE id=2').fetchone());count=c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        form=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None),task=task);self.fill(form)
        form.update_writer();self.assertEqual(form.role_fields['writer'][0].currentData(),task['assignee']);self.assertFalse(form.role_fields['writer'][0].isEnabled())
        form.delivery.setCurrentIndex(1);self.assertTrue(form.role_fields['writer'][0].isEnabled())
        person=form.role_fields['verifier'][0];person.setCurrentIndex(person.findData(2))
        with patch('document_workflow_ui.DocumentFiles',side_effect=self.client):form.save()
        self.assertEqual(form.result(),QDialog.Accepted,form.error.text())
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0],count)
        doc=self.store.workflow.snapshot('1',form.saved_id);self.assertEqual(doc['document']['pid'],task['pid']);self.assertFalse(doc['workflow']['delivery'])
        form.deleteLater()
    def test_account_function_follows_selection_and_date_effect_has_no_input(self):
        form=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None));self.fill(form)
        self.assertFalse(hasattr(form,'effect_date'))
        self.assertNotIn('effect_date',form.payload())
        for field in ('writing_due', 'review_due', 'approval_due'):
            self.assertNotIn(field, form.payload())
        self.assertEqual(form.role_fields['writer'][1].text(),'Technicien')
        for person,function,deadline,_ in form.role_fields.values():
            self.assertTrue(function.isReadOnly())
        person,function,_,_=form.role_fields['verifier']
        person.setCurrentIndex(person.findData(4));self.assertEqual(function.text(),'Direction')
        person.setCurrentIndex(0);self.assertEqual(function.text(),'')
        QDialog.reject(form);form.deleteLater()

    def test_existing_function_is_preserved_and_revision_uses_current_account(self):
        did=self.create_record()
        doc=self.store.quality.snapshot('1',None)['documents'][0]
        self.store.save_user('1',2,{'job_title':'Responsable technique'})
        form=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None),document=doc)
        self.assertEqual(form.role_fields['writer'][1].text(),'Technicien')
        revision=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None),document=doc,revision=True)
        self.assertEqual(revision.role_fields['writer'][1].text(),'Responsable technique')
        for dialog in (form,revision):QDialog.reject(dialog);dialog.deleteLater()

    def test_missing_fields_do_not_write_a_file(self):
        form=WorkflowForm(self.api,self.host,self.store.quality.snapshot('1',None));form.save()
        self.assertNotEqual(form.result(),QDialog.Accepted);self.assertTrue(form.error.text());self.assertEqual(list(self.share.iterdir()),[])
        QDialog.reject(form);form.deleteLater()

    def test_conflict_dialog_can_preserve_file_and_release_operation(self):
        from document_workflow_ui import resume_operations
        from document_files import FileConflict
        from unittest.mock import MagicMock
        pending=dict(id='test',payload={'meta':{'reference':'PO-RSE-002','title':'teste000'}})
        api=MagicMock();api.request.return_value=[pending]
        client=MagicMock();client.execute.side_effect=FileConflict('Fichier partagé modifié')
        client.cancel.return_value={'state':'canceled','preserved_current':True}
        with patch('document_workflow_ui.DocumentFiles',return_value=client),patch.object(QMessageBox,'question',side_effect=[QMessageBox.Yes,QMessageBox.Yes]),patch.object(QMessageBox,'information') as info:
            resume_operations(api,self.host)
        client.cancel.assert_called_once_with(pending)
        self.assertIn('conserv',info.call_args.args[2]);self.assertIn('corrections',info.call_args.args[2])

    def test_conflict_dialog_keeps_pending_when_cancellation_is_declined(self):
        from document_workflow_ui import resume_operations
        from document_files import FileConflict
        from unittest.mock import MagicMock
        pending=dict(id='test',payload={'meta':{'reference':'PO-RSE-002','title':'teste000'}})
        api=MagicMock();api.request.return_value=[pending]
        client=MagicMock();client.execute.side_effect=FileConflict('Fichier partagé modifié')
        with patch('document_workflow_ui.DocumentFiles',return_value=client),patch.object(QMessageBox,'question',side_effect=[QMessageBox.Yes,QMessageBox.Cancel]):resume_operations(api,self.host)
        client.cancel.assert_not_called()
