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
        form.title.setText('Contrôle dimensionnel');form.effect_date.setText('20/11/2026');form.folder.setText(r'\\test\partage\documents')
        for role,uid in [('writer',2),('verifier',3),('approver',4)]:
            person,function,deadline,_=form.role_fields[role];person.setCurrentIndex(person.findData(uid));function.setText('Fonction '+role);deadline.setText('25/11/2026')
    def client(self,api):return DocumentFiles(api,self.root/'journals',self.resolve)
    def test_same_form_creates_physical_file_and_editable_workflow_controls(self):
        snapshot=self.store.quality.snapshot('1',None);form=WorkflowForm(self.api,self.host,snapshot);self.fill(form)
        self.assertFalse(form.notify.isChecked());self.assertTrue(form.location.isReadOnly())
        with patch('document_workflow_ui.DocumentFiles',side_effect=self.client):form.save()
        self.assertEqual(form.result(),QDialog.Accepted,form.error.text());did=form.saved_id
        self.assertEqual(len(list(self.share.iterdir())),1)
        self.api.user={'id':2};self.api.token='2';dialog=WorkflowDialog(self.api,did,self.host)
        from PySide6.QtWidgets import QPushButton
        self.assertTrue(any(b.text()=='Rédaction terminée' for b in dialog.findChildren(QPushButton)))
        with patch('document_workflow_ui.DocumentFiles',side_effect=self.client),patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):dialog.transition('advance')
        self.assertTrue(dialog.changed,dialog.error.text());self.assertEqual(self.store.workflow.snapshot('3',did)['workflow']['stage'],'review')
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
