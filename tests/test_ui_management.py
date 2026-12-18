"""Navigation et formulaires sensibles, sur un service et des données temporaires."""
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    from PySide6.QtCore import QTimer,Qt
    from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox,QLineEdit,QMessageBox
    from widgets import PasswordField,PasswordChange,Login,Form
    from ui import MainWindow
    QT_AVAILABLE=True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6','shiboken6')):raise
    QT_AVAILABLE=False
from core import Store,Error
from transport import Server,Client


@unittest.skipUnless(QT_AVAILABLE,'PySide6 nécessaire pour les parcours de navigation')
class ManagementUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        from pdf_check import ensure_pdf_fonts
        ensure_pdf_fonts()
        cls.template=tempfile.TemporaryDirectory();Store(cls.template.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.template.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();shutil.copytree(self.template.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name);self.server=Server(('127.0.0.1',0),self.store)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.api=Client(f'http://127.0.0.1:{self.server.server_port}');self.api.login('admin','Demo-2026!')
        self.window=MainWindow(self.api,True);self.window.show();self.events()
    def events(self):self.app.processEvents();self.app.processEvents()
    def tearDown(self):
        self.window.close();self.server.shutdown();self.server.server_close();self.events();self.tmp.cleanup()

    def test_eye_does_not_edit_or_save_password(self):
        field=PasswordField();field.setText('Secret-test-2026')
        self.assertEqual(field.echoMode(),QLineEdit.Password)
        field.eye.click();self.assertEqual(field.echoMode(),QLineEdit.Normal)
        field.eye.click();self.assertEqual(field.echoMode(),QLineEdit.Password)
        self.assertEqual(field.text(),'Secret-test-2026')
        field.deleteLater()

    def test_home_back_restores_filters_and_private_history_clears_on_logout(self):
        self.window.search.setText('audit');self.window.type_filter.setCurrentText('Projet')
        self.window.open_process(1);self.events();self.window.go_back();self.events()
        self.assertEqual(self.window._view,('home',))
        self.assertEqual(self.window.search.text(),'audit');self.assertEqual(self.window.type_filter.currentText(),'Projet')
        self.window.open_process(1);self.window.logout();self.events()
        self.assertEqual(self.window._history,[]);self.assertFalse(self.window.back_button.isEnabled())
        self.assertIsNone(self.window.detail)

    def test_calendar_state_survives_refresh_and_back(self):
        w=self.window;w.open_process(1);self.events()
        w.gantt.set_range(date(2026,1,1),date(2027,12,31),mode='Semaine')
        w.gantt.view.horizontalScrollBar().setValue(150);w.select_task(2)
        w._tabs.setCurrentIndex(1);before=w.gantt.get_state()
        w.open_process(1);self.events()
        self.assertEqual(w.gantt.get_state(),before);self.assertEqual(w._tabs.currentIndex(),1)
        w.dashboard();self.events();w.go_back();self.events()
        self.assertEqual(w._view,('process',1));self.assertEqual(w.gantt.get_state(),before)

    def test_archive_task_removed_from_active_chart_and_restorable_read_only(self):
        w=self.window;w.open_process(4);w.select_task(10)
        with patch.object(w,'confirm',return_value=True):w.archive_selected_task()
        self.events();self.assertNotIn(10,[t['id'] for t in w.gantt.tasks])
        w.include_archives.setChecked(True);self.events()
        self.assertIn(10,[t['id'] for t in w.gantt.tasks]);w.select_task(10)
        self.assertFalse(w.upload_button.isEnabled());self.assertIn('Restaurer',w.archive_task_button.text())
        with patch.object(w,'confirm',return_value=True):w.archive_selected_task()
        self.events();self.assertFalse(next(t for t in w.detail['tasks'] if t['id']==10)['archived'])

    def test_no_accidental_abandon_of_unsaved_form(self):
        dialog=Form('Essai',parent=self.window);field=QLineEdit();dialog.form.addRow('Nom',field);dialog.show();self.events()
        field.setText('Modification')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Cancel):dialog.reject()
        self.assertTrue(dialog.isVisible())
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Cancel):dialog.close()
        self.assertTrue(dialog.isVisible())
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Discard):dialog.reject()
        self.assertFalse(dialog.isVisible());dialog.deleteLater()

    def test_first_login_cannot_access_app_before_personal_password(self):
        self.store.create_user(self.api.token,dict(username='nouveau',name='Nouveau',email='nouveau@example.test',password='Provisoire-2026'))
        client=Client(self.api.address);login=Login(client,False,self.window)
        login.username.setText('nouveau');login.password.setText('Provisoire-2026')
        completed=[]
        def change():
            dialog=self.app.activeModalWidget()
            if not isinstance(dialog,PasswordChange):
                completed.append(False);return
            dialog.old.setText('Provisoire-2026');dialog.password.setText('Personnel-2026!');dialog.confirmation.setText('Personnel-2026!');dialog.save();completed.append(True)
        QTimer.singleShot(0,change);login.save()
        self.assertEqual(completed,[True]);self.assertEqual(login.result(),QDialog.Accepted)
        self.assertFalse(client.user['must_change_password']);self.assertTrue(client.request('/dashboard'))
        login.deleteLater();client.logout()

    def test_account_function_is_editable_in_admin_and_displayed_in_table(self):
        self.window.administration();self.events()
        headers=[self.window.accounts_table.horizontalHeaderItem(i).text() for i in range(self.window.accounts_table.columnCount())]
        column=headers.index('Fonction')
        self.assertEqual(self.window.accounts_table.item(1,column).text(),'Technicien')
        self.window.accounts_table.selectRow(1)
        errors=[]
        def submit():
            dialog=self.app.activeModalWidget()
            try:
                fields=[w for w in dialog.findChildren(QLineEdit) if dialog.form.labelForField(w) and dialog.form.labelForField(w).text()=='Fonction']
                self.assertEqual(len(fields),1)
                fields[0].setText('Responsable méthodes')
                dialog.buttons.button(QDialogButtonBox.Save).click()
                self.assertEqual(dialog.result(),QDialog.Accepted)
            except Exception as error:
                errors.append(error);QDialog.reject(dialog)
        QTimer.singleShot(0,submit);self.window.edit_account();self.events()
        if errors:raise errors[0]
        self.assertEqual(self.window.accounts_table.item(1,column).text(),'Responsable méthodes')

    def test_admin_exposes_account_and_space_management(self):
        self.window.administration();self.events()
        self.assertEqual(self.window._view,('admin',))
        self.assertEqual(self.window.accounts_table.rowCount(),4)
        captions=[self.window._tabs.tabText(i) for i in range(self.window._tabs.count())]
        self.assertIn('Espaces',captions);self.assertIn('Comptes',captions)
        self.assertEqual(self.window.selected_account()['username'],'admin')

    def test_pdf_uses_applied_range_and_keeps_calendar_navigation(self):
        from PySide6.QtCore import QDate
        from pdf_check import pdf_contents
        w=self.window;w.open_process(1);self.events()
        w.gantt.set_range(date(2026,1,1),date(2027,12,31),mode='Mois')
        # Les dates simplement saisies, sans « Appliquer », ne changent pas le PDF.
        w.gantt.start_edit.setDate(QDate(2025,1,1))
        w.gantt.view.horizontalScrollBar().setValue(100)
        before=w.gantt.get_state();output=Path(self.tmp.name)/'planning.pdf'
        with patch('ui.QFileDialog.getSaveFileName',return_value=(str(output),'Document PDF (*.pdf)')), \
                patch.object(QMessageBox,'information'), \
                patch('client_export_ui.ClientExportForm.exec',new=lambda dialog:(dialog.save(),dialog.result())[1]):
            w.export_planning_pdf()
        self.assertEqual(w.gantt.get_state(),before)
        _,text=pdf_contents(output);self.assertIn('01/01/2026',text);self.assertIn('31/12/2027',text)
        self.assertNotIn('01/01/2025',text)

    def test_existing_client_project_exports_weekly_with_reference_and_public_fields(self):
        from pdf_check import pdf_contents
        pid = self.api.request('/processes', dict(title='Planning d’étude', kind='Projet',
            project_type='Client', case_number='AFF-42', project_start='2026-12-01'))['id']
        task = dict(pid=pid, title='Essais', assignee=1, start='2026-12-07', end='2026-12-10', status='En cours',
                    progress=50, equipment='Canne de mesure', actors='TS / CEA', planning_marker='LDP')
        tid = self.api.request('/tasks', task)['id']
        saved = self.api.request(f'/processes/{pid}')['tasks'][0]
        self.api.request(f'/processes/{pid}/planning-baseline', {'dates': {str(tid): dict(
            version=saved['version'], start='2026-12-01', end='2026-12-08')}})
        self.api.request(f'/tasks/{tid}', dict(task, version=saved['version'], end='2026-12-22'))
        self.window.open_process(pid)
        self.window.gantt.set_range(date(2026,12,1), date(2026,12,31), mode='Jour')
        self.assertEqual(self.window.gantt.mode_box.currentText(), 'Semaine')
        output = Path(self.tmp.name)/'client.pdf'

        def fill(dialog):
            dialog.client_fields['author'].setText('Camille Martin')
            dialog.client_fields['revision'].setText('B')
            dialog.client_fields['remark'].setText('Fabrication validée')
            dialog.save()
            return dialog.result()

        with patch('ui.QFileDialog.getSaveFileName', return_value=(str(output),'PDF')), \
                patch.object(QMessageBox,'information'), patch('client_export_ui.ClientExportForm.exec', new=fill):
            self.window.export_planning_pdf()
        _, text = pdf_contents(output)
        for value in ('AFF-42', 'S50', 'Équipements concernés', 'Canne de mesure', 'TS / CEA',
                      'Camille Martin', 'Indice : B', 'Fabrication validée', 'Planning initial validé'):
            self.assertIn(value, text)
        self.assertEqual(self.api.request(f'/processes/{pid}')['planning_baseline'][str(tid)], ['2026-12-01','2026-12-08'])

    def test_shared_logo_is_saved_from_admin_and_loaded_for_export(self):
        from PySide6.QtGui import QImage,QColor
        from branding_ui import normalize_logo
        w=self.window;w.administration();self.events()
        self.assertIn('Logo des PDF',[w._tabs.tabText(i) for i in range(w._tabs.count())])
        image=QImage(400,100,QImage.Format_RGBA8888);image.fill(QColor('#006a7b'))
        path=Path(self.tmp.name)/'logo.png';self.assertTrue(image.save(str(path)))
        w.branding_panel.pending=normalize_logo(path);w.branding_panel.save()
        self.assertEqual(self.api.request('/branding')['version'],1)
        self.assertFalse(w.branding_panel.save_button.isEnabled())
        w.resize(1120,700);w._tabs.setCurrentIndex(2);self.events()
        # Le logo conserve sa hauteur et les commandes défilent au lieu de se superposer.
        self.assertGreaterEqual(w.branding_panel.name.y(),w.branding_panel.preview.y()+w.branding_panel.preview.height())
        self.assertGreaterEqual(w.branding_panel.save_button.y(),w.branding_panel.name.y()+w.branding_panel.name.height())

    def test_old_server_remains_usable_until_central_upgrade(self):
        original=self.api.request
        def old_server(path,data=None):
            if '?' in path:raise Error('Ancien serveur : route inconnue.',404)
            response=original(path,data)
            if path=='/health':response.pop('features',None)
            return response
        self.window.demo=False
        with patch.object(self.api,'request',side_effect=old_server):
            self.window.home();self.window.administration();self.events()
            self.assertNotIn('archives',self.window.server_features)
            self.assertEqual(self.window.accounts_table.rowCount(),4)
            self.window.open_process(1);self.events()
            self.assertIsNone(self.window.archive_task_button)

    def test_empty_space_can_be_edited_and_deleted_from_ui(self):
        w=self.window;w.administration()
        def fill_new():
            dialog=self.app.activeModalWidget();dialog.findChildren(QLineEdit)[0].setText('Espace de contrôle')
            dialog.save()
        QTimer.singleShot(0,fill_new);w.new_process();self.events()
        pid=w.pid;self.assertEqual(w.detail['process']['title'],'Espace de contrôle')
        def fill_edit():
            dialog=self.app.activeModalWidget();dialog.findChildren(QLineEdit)[0].setText('Nom corrigé');dialog.save()
        QTimer.singleShot(0,fill_edit);w.edit_process();self.events()
        self.assertEqual(w.detail['process']['title'],'Nom corrigé')
        # Une modification constitue une activité : suppression refusée, archivage proposé.
        with patch.object(w,'confirm',return_value=True),self.assertRaises(Error):w.delete_process()
        with patch.object(w,'confirm',return_value=True):w.archive_process(True)
        self.assertTrue(w.detail['process']['archived']);self.assertFalse(w.detail['manager'])
        self.assertTrue(w.detail['can_manage']);self.assertEqual(w.pid,pid)

    def test_revoked_session_in_task_form_clears_private_navigation(self):
        from widgets import TaskForm
        bruno=Client(self.api.address);bruno.login('bruno','Demo-2026!')
        w=self.window;w.api=bruno;w.session();w.open_process(1)
        form=TaskForm(bruno,w.detail,next(t for t in w.detail['tasks'] if t['id']==2),w)
        self.store.reset_password(self.api.token,3,{'password':'Provisoire-bruno-2026'})
        form.save();self.events()
        self.assertIsNone(bruno.user);self.assertEqual(w._view,('home',));self.assertIsNone(w.detail)
        w.select_task(2);self.assertFalse(w.back_button.isEnabled())
        form.deleteLater()

    def test_cancel_required_password_offline_still_clears_session(self):
        original=self.api.request
        def offline_logout(path,data=None):
            if path=='/logout':raise Error('Réseau indisponible',503)
            return original(path,data)
        with patch('ui.PasswordChange.exec',return_value=QDialog.Rejected),patch.object(self.api,'request',side_effect=offline_logout):
            self.assertFalse(self.window.change_password(required=True))
        self.assertIsNone(self.api.user);self.assertEqual(self.window._history,[])

    def test_small_window_calendar_has_scroll_instead_of_overlap(self):
        w=self.window;w.open_process(1)
        for width,height in [(1120,700),(1280,800)]:
            w.resize(width,height);self.events()
            self.assertGreaterEqual(w.gantt.summary.mapTo(w,w.gantt.summary.rect().topLeft()).y(),
                                    w.gantt.view.mapTo(w,w.gantt.view.rect().bottomLeft()).y())
            self.assertGreater(w.gantt.view.viewport().height(),w.gantt.view.HEADER+40)
            self.assertGreater(w.planning_scroll.verticalScrollBar().maximum(),0)


if __name__=='__main__':unittest.main()
