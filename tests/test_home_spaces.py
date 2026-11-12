"""Accueil réel : disposition, filtres, droits, archives et compatibilité des espaces."""
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error
from transport import Client,Server
try:
    from PySide6.QtCore import Qt,QEvent,QCoreApplication,QTimer
    from PySide6.QtWidgets import QApplication,QCheckBox,QLabel,QPushButton,QDialog
    from ui import MainWindow
    from space_ui import SpaceForm
    QT=True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6','shiboken6')):raise
    QT=False


@unittest.skipUnless(QT,'Qt nécessaire pour vérifier les parcours et dimensions réels')
class HomeSpacesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        from pdf_check import ensure_pdf_fonts
        ensure_pdf_fonts()
        cls.base=tempfile.TemporaryDirectory();Store(cls.base.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.base.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name);self.server=Server(('127.0.0.1',0),self.store)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.api=Client(f'http://127.0.0.1:{self.server.server_port}');self.api.login('admin','Demo-2026!')
        self.store.update_process(self.api.token,2,{'process_family':'Management'})
        self.store.update_process(self.api.token,3,{'process_family':'Réalisation'})
        self.window=MainWindow(self.api,True);self.window.show();self.events()
    def tearDown(self):
        self.window.close();self.events();self.server.shutdown();self.server.server_close();self.tmp.cleanup()
    def events(self):
        self.app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);self.app.processEvents()
    def capture(self,name):
        root=os.environ.get('TP_HOME_CAPTURE_DIR')
        if root:
            Path(root).mkdir(parents=True,exist_ok=True);self.assertTrue(self.window.grab().save(str(Path(root)/(name+'.png'))))
    def create(self,kind='Projet',**extra):
        data=dict(title='Espace exemple',kind=kind,owner_id=2,description='Description publique complète de cet espace.',parent_id=None)
        data.update(extra);return self.api.request('/processes',data)['id']

    def test_four_columns_multiple_rows_and_no_horizontal_overflow_at_minimum_width(self):
        for i in range(5):self.create(title=('Projet de vérification très détaillé '+str(i)+' — '+'X'*120)[:160])
        for i in range(4):self.create('Processus qualité',title='Processus '+str(i),process_family='Support')
        w=self.window;w.home()
        for width,height,name in ((1120,700,'accueil-1120'),(1536,960,'accueil-1536')):
            w.resize(width,height);self.events()
            self.assertEqual(set(w.home_grids),{'Projet','Processus'})
            for group,grid in w.home_grids.items():
                self.assertEqual(grid.columnCount(),4);self.assertGreaterEqual(grid.rowCount(),2)
                for index in range(grid.count()):
                    item=grid.itemAt(index);self.assertEqual(grid.getItemPosition(index)[:2],(index//4,index%4))
                    card=item.widget();self.assertGreater(card.width(),120)
                    self.assertLessEqual(card.geometry().right(),card.parentWidget().width())
                    self.assertLessEqual(card.open_button.geometry().bottom(),card.height())
                    self.assertEqual(card.title_label.accessibleName(),card.title_label.full_text)
            self.assertEqual(w.home_scroll.horizontalScrollBar().maximum(),0)
            self.capture(name)
        self.assertTrue(w.home_scroll.verticalScrollBar().maximum()>0)

    def test_family_and_type_filter_hide_subprocesses_and_restore_on_back(self):
        w=self.window
        self.assertEqual([w.type_filter.itemText(i) for i in range(w.type_filter.count())],['Tous les types','Projet','Processus'])
        self.assertFalse(any(c.text()=='Inclure les archives' for c in w.findChildren(QCheckBox)))
        w.family_filter.setCurrentText('Réalisation');self.events()
        self.assertEqual(w.type_filter.currentText(),'Processus');self.assertEqual(set(w.card_widgets),set())
        self.assertNotIn(3,w.card_widgets)
        w.open_process(2);self.events()
        self.assertEqual(w.pid,2)
        w.open_process(3);self.events();self.assertEqual(w.pid,3)
        w.home();self.events()
        w.type_filter.setCurrentText('Projet');self.assertFalse(w.family_filter.isEnabled())
        self.assertEqual(w.family_filter.currentData(),'');self.assertEqual(set(w.card_widgets),{1,4})
        w.type_filter.setCurrentText('Tous les types');self.assertTrue(w.family_filter.isEnabled())
        w.family_filter.setCurrentText('Management');w.search.setText('qualité');self.events();self.capture('filtre-management')
        self.assertEqual(set(w.card_widgets),{2});w.open_process(2);self.events();w.go_back();self.events()
        self.assertEqual(w.type_filter.currentText(),'Processus');self.assertEqual(w.family_filter.currentData(),'Management')
        self.assertEqual(w.search.text(),'qualité');self.assertEqual(set(w.card_widgets),{2})
        w.type_filter.setCurrentText('Tous les types');self.assertEqual(w.family_filter.currentData(),'')
        w.search.setText('introuvable');self.assertFalse(w.card_widgets)

    def test_subspaces_have_their_own_tab_responsive_cards_and_direct_navigation(self):
        children=[self.create('Sous-processus',title='Sous-espace '+str(i),parent_id=1) for i in range(12)]
        grandchild=self.create('Sous-processus',title='Niveau inférieur',parent_id=children[0])
        w=self.window;w.home();w.open_process(1);self.events()
        self.assertTrue(w._tabs.tabText(1).startswith('Équipe ('))
        self.assertTrue(w._tabs.tabText(2).startswith('Sous-espaces ('))
        w._tabs.setCurrentIndex(2)
        for width,height in ((1536,960),(1120,700)):
            w.resize(width,height);self.events()
            panel=w.subspace_cards
            self.assertEqual({card.property('space_id') for card in panel.cards},set(children))
            self.assertNotIn(grandchild,{card.property('space_id') for card in panel.cards})
            self.assertLessEqual(panel.columns,5)
            if width==1536:self.assertEqual(panel.columns,5)
            else:self.assertLess(panel.columns,5)
            for card in panel.cards:
                self.assertLessEqual(card.geometry().right(),panel.width())
                self.assertGreaterEqual(card.width(),panel.MIN_CARD_WIDTH)
            self.assertEqual(w.subspace_scroll.horizontalScrollBar().maximum(),0)
            self.capture('sous-espaces-'+str(width))
        w.subspace_cards.cards[0].open_button.click();self.events()
        self.assertEqual(w.pid,children[0])
        self.assertEqual([card.property('space_id') for card in w.subspace_cards.cards],[grandchild])
        w.go_back();self.events()
        self.assertEqual(w.pid,1);self.assertEqual(w._tabs.currentIndex(),2)

    def test_archive_filter_admin_open_read_only_restore_and_back(self):
        self.store.archive_process(self.api.token,4,{'archived':True})
        w=self.window;w.home();self.assertNotIn(4,w.card_widgets)
        w.administration();self.events();w._tabs.setCurrentIndex(1)
        self.assertEqual(w.admin_space_filter.currentData(),'active');self.assertEqual(w.admin_space_table.rowCount(),3)
        w.admin_space_filter.setCurrentText('Archivés');self.events()
        self.assertEqual(w.admin_space_table.rowCount(),1);self.assertEqual(w.admin_space_table.item(0,0).data(Qt.UserRole),4)
        self.capture('administration-archives')
        w.admin_space_table.cellDoubleClicked.emit(0,0);self.events()
        self.assertEqual(w.pid,4);self.assertTrue(w.detail['process']['archived']);self.assertFalse(w.detail['manager'])
        w.go_back();self.events();self.assertEqual(w.admin_space_filter.currentData(),'archived')
        w.admin_space_filter.setCurrentText('Tous');self.assertEqual(w.admin_space_table.rowCount(),4)
        row=next(i for i in range(4) if w.admin_space_table.item(i,0).data(Qt.UserRole)==4)
        w.admin_space_table.cellDoubleClicked.emit(row,0)
        with patch.object(w,'confirm',return_value=True):w.archive_process(False)
        w.home();self.assertIn(4,w.card_widgets)

    def test_public_family_preserves_protected_project_attributes_and_access(self):
        pid=self.create(project_type='Client',case_number='AFF-CONFIDENTIEL',project_start='2026-11-10')
        visitor=Client(self.api.address);cards=visitor.request('/cards')
        self.assertEqual(next(c for c in cards if c['id']==2)['process_family'],'Management')
        self.assertEqual(next(c for c in cards if c['id']==3)['process_family'],'Réalisation')
        for card in cards:
            self.assertFalse({'case_number','project_start','project_type','tasks','members'} & card.keys())
        with self.assertRaises(Error) as cm:visitor.request(f'/processes/{pid}')
        self.assertEqual(cm.exception.status,401)
        self.window.logout();self.assertEqual(len(self.window.card_widgets),4)

    def test_display_rename_retains_three_types_and_saved_legacy_kind(self):
        process=self.api.request('/processes/2')['process'];form=SpaceForm(self.api,process,parent=self.window)
        self.assertEqual([form.kind.itemText(i) for i in range(form.kind.count())],['Projet','Processus','Sous-processus'])
        self.assertEqual(form.kind.currentText(),'Processus');self.assertEqual(form.kind.currentData(),'Processus qualité')
        form.title.setText('Processus renommé');form.save()
        saved=self.api.request('/processes/2')['process']
        self.assertEqual(saved['kind'],'Processus qualité');self.assertEqual(saved['process_family'],'Management')
        self.window.administration()
        self.assertIn('Processus',[self.window.admin_space_table.item(i,1).text() for i in range(4)])
        form.deleteLater()

    def test_first_space_creation_by_non_admin_and_child_from_subspaces_tab(self):
        uid=self.store.create_user(self.api.token,dict(username='nouveau',name='Nouveau',email='nouveau@example.invalid',password='Provisoire-2026'))['id']
        w=self.window;w.logout();self.api.login('nouveau','Provisoire-2026')
        self.api.user=self.store.change_password(self.api.token,dict(old_password='Provisoire-2026',password='Personnel-2026!'))['user']
        w.session();w.home();self.events()
        create=next(b for b in w.findChildren(QPushButton) if b.text()=='+ Créer un espace')
        errors=[]
        def fill(parent_id=None):
            form=self.app.activeModalWidget()
            try:
                self.assertIsInstance(form,SpaceForm)
                self.assertEqual(form.owner.currentData(),uid);self.assertFalse(form.owner.isEnabled())
                if parent_id is None:
                    self.assertEqual(form.parent_space.count(),1)
                else:
                    self.assertEqual(form.parent_space.currentData(),parent_id)
                    self.assertEqual(form.kind.currentData(),'Sous-processus')
                form.title.setText('Mon espace' if parent_id is None else 'Mon sous-espace')
                form.desc.setPlainText('Description publique');form.save()
                self.assertEqual(form.result(),QDialog.Accepted,form.error.text())
            except Exception as error:errors.append(error)
            finally:
                if form and form.result()!=QDialog.Accepted:QDialog.reject(form)
        QTimer.singleShot(0,fill);create.click();self.events()
        if errors:raise errors[0]
        pid=w.pid;self.assertEqual(w.detail['process']['owner_id'],uid)
        self.assertFalse(w.nav_admin.isVisible());w._tabs.setCurrentIndex(2)
        child=next(b for b in w.findChildren(QPushButton) if b.text()=='+ Créer un sous-espace')
        QTimer.singleShot(0,lambda:fill(pid));child.click();self.events()
        if errors:raise errors[0]
        self.assertEqual(w.detail['process']['parent_id'],pid)
        self.assertEqual(w.detail['process']['owner_id'],uid)
        self.assertEqual([m['id'] for m in w.detail['members']],[uid])

    def test_non_admin_creation_stays_unavailable_with_previous_server(self):
        self.window.logout();self.api.login('bruno','Demo-2026!');self.window.session()
        original=self.api.request
        def old_server(path,data=None):
            response=original(path,data)
            if path=='/health':response['features']=[f for f in response['features'] if f!='space_creation']
            return response
        self.window.demo=False
        with patch.object(self.api,'request',side_effect=old_server):
            self.window.home();self.events()
            self.assertFalse(any(b.text()=='+ Créer un espace' for b in self.window.findChildren(QPushButton)))
            with self.assertRaises(Error) as cm:self.window.new_process()
            self.assertEqual(cm.exception.status,409)

    def test_previous_server_keeps_home_usable_with_family_filter_disabled(self):
        original=self.api.request
        def old_server(path,data=None):
            response=original(path,data)
            if path=='/health':response['features']=[f for f in response['features'] if f!='home_families']
            if path.startswith('/cards'):
                for card in response:card.pop('process_family',None)
            return response
        self.window.demo=False
        with patch.object(self.api,'request',side_effect=old_server):
            self.window.home();self.events()
            self.assertFalse(self.window.family_filter.isEnabled());self.assertEqual(len(self.window.card_widgets),3)
            self.window.type_filter.setCurrentText('Processus');self.assertEqual(set(self.window.card_widgets),{2})

if __name__=='__main__':unittest.main()
