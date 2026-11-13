"""Parcours réel : registre général, sélection exclusive et lecture des espaces."""
import os
import shutil
import tempfile
import threading
import unittest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from core import Store, Error
from transport import Server, Client

try:
    from PySide6.QtCore import Qt,QEvent,QCoreApplication
    from PySide6.QtWidgets import QApplication,QPushButton,QTabWidget,QDialog,QDialogButtonBox
    from ui import MainWindow
    from document_register_ui import DocumentSelection
    from widgets import TaskForm
    QT=True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6','shiboken6')): raise
    QT=False


@unittest.skipUnless(QT,'Qt nécessaire au parcours du registre commun')
class GlobalRegistryUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.base=tempfile.TemporaryDirectory(); Store(cls.base.name,demo=True)

    @classmethod
    def tearDownClass(cls): cls.base.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name); self.server=Server(('127.0.0.1',0),self.store)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.api=Client(f'http://127.0.0.1:{self.server.server_port}'); self.api.login('admin','Demo-2026!')
        self.window=MainWindow(self.api,True); self.window.show(); self.events()

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            if isinstance(widget,QDialog): QDialog.reject(widget); widget.deleteLater()
        self.window.close(); self.window.deleteLater(); self.events()
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def events(self):
        self.app.processEvents(); QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete); self.app.processEvents()

    def doc(self,title):
        return self.api.request('/quality/documents',dict(doc_type='REG',process_code='STR',title=title,indice='A',effect_date='2026-11-13'))['document']

    def capture(self,name):
        root=os.environ.get('TP_GLOBAL_CAPTURE_DIR')
        if root:
            from pathlib import Path
            Path(root).mkdir(parents=True,exist_ok=True)
            self.assertTrue(self.window.grab().save(str(Path(root)/(name+'.png'))))

    def test_menu_tabs_and_button_positions_keep_space_tabs_fixed(self):
        w=self.window; side=w.nav_modeling.parentWidget().layout()
        self.assertEqual(side.indexOf(w.nav_quality),side.indexOf(w.nav_modeling)+1)
        w.quality_registry(); self.events(); self.assertIsNone(w.quality_panel.pid)
        self.assertEqual(w.quality_panel.tabs.count(),7); self.assertTrue(w.quality_panel.can_manage)
        w.open_process(1); self.events()
        names=[w._tabs.tabText(i) for i in range(w._tabs.count())]
        self.assertIn('Registre documentaire',names); self.assertIn('Identification',names)
        self.assertNotIn('Registre qualité',names); self.assertNotIn('Conception',names)
        self.assertFalse(w._tabs.isMovable()); self.assertEqual(w.document_register_panel.findChildren(QTabWidget),[])
        w._tabs.setCurrentIndex(0)
        for width in (1536,1120):
            w.resize(width,960 if width==1536 else 700); self.events()
            buttons={b.text():b for b in w.findChildren(QPushButton) if b.isVisible()}
            task=buttons['+ Nouvelle tâche']; modify=buttons['Modifier l’espace']
            self.assertLess(modify.mapTo(w,modify.rect().topLeft()).y(),task.mapTo(w,task.rect().topLeft()).y())
            self.assertLessEqual(w.width(),width)
            self.capture('espace-'+str(width))

    def test_selection_uses_master_columns_and_refuses_already_assigned_documents(self):
        first,other,available=[self.doc(name) for name in ('Dans cet espace','Dans un autre','Disponible')]
        layout=self.api.request('/quality/structure')['layout']
        layout['sheets'][0]['columns'].append(dict(id='site',label='Site',type='text',native=False,options=[]))
        self.api.request('/quality/structure',layout)
        self.api.request('/quality/documents/'+str(available['id']),dict(version=1,layout_version=1,register_values={'site':'Paris'}))
        self.api.request('/processes/1/document-register',dict(document_ids=[first['id']]))
        self.api.request('/processes/4/document-register',dict(document_ids=[other['id']]))
        w=self.window; w.open_process(1); self.events(); panel=w.document_register_panel
        self.assertEqual(panel.documents_table.rowCount(),1)
        selection=DocumentSelection(self.api,1,panel); selection.show(); self.events()
        rows={selection.documents_table.item(row,0).data(Qt.UserRole):row for row in range(3)}
        for doc in (first,other): self.assertFalse(selection.documents_table.item(rows[doc['id']],0).flags() & Qt.ItemIsEnabled)
        available_row=rows[available['id']]
        self.assertEqual(selection.documents_table.item(available_row,selection.documents_table.columnCount()-1).text(),'Paris')
        selection.documents_table.item(available_row,0).setCheckState(Qt.Checked)
        selection.save(); self.assertEqual(selection.result(),QDialog.Accepted)
        panel.reload(); self.events(); self.assertEqual(panel.documents_table.rowCount(),2)
        local_headers=[panel.documents_table.horizontalHeaderItem(i).text() for i in range(panel.documents_table.columnCount())]
        local_row=next(i for i in range(panel.documents_table.rowCount()) if panel.documents_table.item(i,0).data(Qt.UserRole)==available['id'])
        local_values=[panel.documents_table.item(local_row,i).text() for i in range(panel.documents_table.columnCount())]
        w.quality_registry(); self.events(); master=w.quality_panel.documents_table
        self.assertEqual([master.horizontalHeaderItem(i).text() for i in range(master.columnCount())],local_headers)
        global_row=next(i for i in range(master.rowCount()) if master.item(i,0).data(Qt.UserRole)==available['id'])
        self.assertEqual([master.item(global_row,i).text() for i in range(master.columnCount())],local_values)
        self.assertEqual(len(self.api.request('/quality')['documents']),3)

    def test_nonmember_views_are_readonly_but_global_registry_is_editable(self):
        doc=self.doc('Document partagé en lecture'); self.api.request('/processes/1/document-register',dict(document_ids=[doc['id']]))
        w=self.window; self.api.login('claire','Demo-2026!'); w.session(); w.home(); w.open_process(1); self.events()
        self.assertFalse(w.detail['can_write']); self.assertFalse(w.document_register_panel.add_button.isEnabled())
        self.assertFalse(w.upload_button.isEnabled())
        task=w.detail['tasks'][0]; form=TaskForm(self.api,w.detail,task,w); form.show(); self.events()
        self.assertFalse(form.status.isEnabled()); self.assertFalse(form.buttons.button(QDialogButtonBox.Save).isVisible())
        form.reject(); form.deleteLater()
        w.quality_registry(); self.events(); self.assertTrue(w.quality_panel.can_edit); self.assertTrue(w.quality_panel.can_manage)
        w.quality_panel.search.setText('partagé'); before=w.quality_panel.get_state()
        w.open_process(1); w.go_back(); self.events(); self.assertEqual(w.quality_panel.get_state(),before)
        self.capture('registre-general')

    def test_new_client_explains_when_server_upgrade_is_required(self):
        w=self.window; w.demo=False; original=self.api.request
        def old(path,data=None):
            result=original(path,data)
            if path=='/health': result['features']=[f for f in result['features'] if f not in ('global_quality_registry','shared_space_read')]
            return result
        from unittest.mock import patch
        with patch.object(self.api,'request',side_effect=old):
            w.home(); w.quality_registry(); self.assertIsNone(w.quality_panel)
            w.open_process(1); self.assertIsNone(w.document_register_panel)
