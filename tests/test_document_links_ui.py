"""Association des deux écrans et ouverture de l'original, sur un vrai service temporaire."""
import os
import sys
import threading
import unittest
from pathlib import Path, PureWindowsPath
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_document_links import LinkFixture, SHARED
from core import Error
from transport import Client, Server
try:
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication,QDialog,QListWidget,QPushButton
    from quality_ui import DocumentForm, RevisionForm, checked_ids
    from ui import MainWindow
    QT_AVAILABLE=True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6','shiboken6')):raise
    QT_AVAILABLE=False

@unittest.skipUnless(QT_AVAILABLE,'PySide6 nécessaire')
class LinkUITests(LinkFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass();cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        super().setUp()
        self.server=Server(('127.0.0.1',0),self.store)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.api=Client(f'http://127.0.0.1:{self.server.server_port}');self.api.login('admin','Demo-2026!')
        self.window=MainWindow(self.api,True);self.window.show();self.window.open_process(1);self.app.processEvents()
    def tearDown(self):
        self.window.close();self.app.processEvents();self.server.shutdown();self.server.server_close()
        super().tearDown()
    def modal(self,action,fill):
        failures=[]
        def run():
            form=self.app.activeModalWidget()
            try:fill(form)
            except Exception as exc:failures.append(exc)
            finally:
                if form and form.result()!=QDialog.Accepted:QDialog.reject(form)
        QTimer.singleShot(0,run);action();self.app.processEvents()
        if failures:raise failures[0]
    def test_associate_in_gantt_then_modify_register_updates_same_chart_without_losing_filter(self):
        doc=self.doc();w=self.window;w.open_process(1);w.select_task(2)
        before=w.gantt.get_state()
        def associate(form):
            choices=form.findChild(QListWidget);self.assertEqual(choices.count(),1)
            choices.item(0).setCheckState(Qt.Checked);form.save()
        self.modal(w.associate_documents,associate)
        self.assertEqual(w.gantt.get_state(),before)
        w.quality_registry();registry=w.quality_panel;registry.select_document(doc['id'])
        verifier = registry.snapshot['directory_people'][0]
        def edit(form):
            self.assertIsInstance(form,DocumentForm)
            form.indice.setText('A');self.assertFalse(hasattr(form,'effect_date'))
            form.writer.setCurrentText('Rédacteur');form.approver.setCurrentText('Approbateur')
            form.classification.setCurrentText('Interne')
            self.assertEqual(checked_ids(form.task_links),[2])
            for i in range(form.task_links.count()):
                if form.task_links.item(i).data(Qt.UserRole)==3:form.task_links.item(i).setCheckState(Qt.Checked)
            form.verifier.setCurrentIndex(form.verifier.findData(verifier['id']))
            self.assertEqual(form.verifier.currentData(), verifier['id'])
            form.save()
        self.modal(registry.edit_button.click,edit)
        self.assertIs(w.quality_panel,registry)
        self.assertEqual(registry.selected_document()['verifier'], verifier['name'])
        self.assertEqual(registry.selected_document()['verifier_user_id'], verifier['id'])
        w.go_back();self.app.processEvents()
        self.assertEqual(w.gantt.get_state(),before)
        self.assertEqual(next(d for d in w.detail['registry_documents'] if d['id']==doc['id'])['task_ids'],[2,3])
        w.select_task(3)
        self.assertIn(doc['reference'],w.doc_list.item(0).text())
        self.assertTrue(w.unlink_button.isEnabled())
        with patch.object(w,'confirm',return_value=True):w.unlink_document()
        self.assertEqual(w.document_register_panel.snapshot['documents'][0]['task_ids'],[2])
        self.assertEqual(w.document_register_panel.snapshot['documents'][0]['location'],SHARED)
        self.assertFalse(any(b.text()=='Enregistrer une copie…' for b in w.findChildren(QPushButton)))

    def test_open_uses_shared_original_without_downloading_and_missing_file_is_clear(self):
        doc=self.doc();self.link(2,[doc['id']]);w=self.window;w.open_process(1);w.select_task(2)
        # Premier document de la liste : fiche du registre, avant les anciennes copies de démo.
        self.assertEqual(w.selected_doc(),('quality',doc['id']))
        before=list(Path(w.temp.name).rglob('*'))
        with patch('pathlib.Path.is_file',return_value=True),patch.object(QDesktopServices,'openUrl',return_value=True) as opened:
            with patch.object(w.api,'request',wraps=w.api.request) as calls:w.open_document()
        self.assertEqual(list(Path(w.temp.name).rglob('*')),before)
        self.assertEqual(opened.call_count,1)
        # QUrl normalise la casse du nom de serveur : comparer selon les règles Windows.
        self.assertEqual(PureWindowsPath(opened.call_args.args[0].toLocalFile()),PureWindowsPath(SHARED))
        self.assertFalse(any(call.args[0].startswith('/documents/') for call in calls.call_args_list))
        with patch('pathlib.Path.is_file',return_value=False):
            with self.assertRaisesRegex(Error,'introuvable ou inaccessible'):w.open_document()

    def test_old_server_form_omits_new_fields(self):
        doc=self.doc();self.window.quality_registry();registry=self.window.quality_panel;registry.reload()
        registry.snapshot['features']=[]
        form=DocumentForm(registry,doc)
        self.assertIsNone(form.task_links)
        self.assertLess(form.form.indexOf(form.verifier),0)
        revision=RevisionForm(registry,doc)
        self.assertLess(revision.form.indexOf(revision.verifier),0)
        form.deleteLater();revision.deleteLater()

if __name__=='__main__':unittest.main()
