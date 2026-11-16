"""Les deux réglages du formulaire, permissions et compatibilité client/serveur."""
import os
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from core import Store
from transport import Client,Server

try:
    from PySide6.QtCore import QCoreApplication,QEvent
    from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox
    from widgets import TaskForm
    from ui import MainWindow
    QT=True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6','shiboken6')): raise
    QT=False


@unittest.skipUnless(QT,'Qt nécessaire aux réglages du formulaire')
class TaskMailUITests(unittest.TestCase):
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
        self.window=MainWindow(self.api,True); self.window.show(); self.window.open_process(1); self.events()

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            if isinstance(widget,QDialog): QDialog.reject(widget); widget.deleteLater()
        self.window.close(); self.window.deleteLater(); self.events()
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def events(self):
        self.app.processEvents(); QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete); self.app.processEvents()

    def test_defaults_real_creation_and_edit_do_not_replay_initial_alert(self):
        w=self.window; form=TaskForm(self.api,w.detail,parent=w); form.show(); self.events()
        self.assertFalse(form.alert_now.isChecked()); self.assertEqual(form.frequency.value(),1)
        self.assertEqual(form.reminder.value(),3); self.assertTrue(form.alert_now.isVisible())
        form.title.setText('Tâche avec notification'); form.desc.setPlainText('Consignes')
        form.alert_now.setChecked(True); form.frequency.setValue(3)
        form.resize(620,510); self.events()
        self.assertGreater(form.scroll.verticalScrollBar().maximum(),0)
        save=form.buttons.button(QDialogButtonBox.Save)
        self.assertLessEqual(save.mapTo(form,save.rect().bottomRight()).y(),form.height())
        root=os.environ.get('TP_TASK_ALERT_CAPTURE_DIR')
        if root:
            from pathlib import Path
            Path(root).mkdir(parents=True,exist_ok=True)
            form.scroll.verticalScrollBar().setValue(form.scroll.verticalScrollBar().maximum()); self.events()
            self.assertTrue(form.grab().save(str(Path(root)/'nouvelle-tache.png')))
        form.save(); self.assertEqual(form.result(),QDialog.Accepted,form.error.text())
        detail=self.api.request('/processes/1'); task=next(t for t in detail['tasks'] if t['id']==form.saved_id)
        self.assertEqual(task['reminder_interval_days'],3)
        with self.store.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM reminders WHERE tid=? AND dedup LIKE 'creation:%'",(task['id'],)).fetchone()[0],1)
        edit=TaskForm(self.api,detail,task,w); edit.show(); self.events()
        self.assertFalse(edit.alert_now.isVisible()); self.assertEqual(edit.frequency.value(),3)
        edit.title.setText('Tâche corrigée'); edit.frequency.setValue(5); edit.save()
        self.assertEqual(edit.result(),QDialog.Accepted,edit.error.text())
        with self.store.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM reminders WHERE tid=? AND dedup LIKE 'creation:%'",(task['id'],)).fetchone()[0],1)
            self.assertEqual(c.execute('SELECT reminder_interval_days FROM tasks WHERE id=?',(task['id'],)).fetchone()[0],5)

    def test_only_coordinator_or_admin_can_change_frequency_and_archives_stay_readonly(self):
        w=self.window; self.api.login('bruno','Demo-2026!'); w.session(); w.open_process(1)
        task=next(t for t in w.detail['tasks'] if t['id']==2)
        form=TaskForm(self.api,w.detail,task,w); self.assertFalse(form.frequency.isEnabled())
        form.deleteLater()
        admin=self.store.login(dict(username='admin',password='Demo-2026!'))['token']
        self.store.archive_process(admin,1,dict(archived=True)); w.open_process(1)
        form=TaskForm(self.api,w.detail,w.detail['tasks'][0],w); form.show(); self.events()
        self.assertFalse(form.frequency.isEnabled()); self.assertFalse(form.buttons.button(QDialogButtonBox.Save).isVisible())

    def test_old_server_form_does_not_send_unsupported_fields(self):
        w=self.window; w.server_features.discard('task_mail_options')
        form=TaskForm(self.api,w.detail,parent=w); form.show(); self.events()
        self.assertFalse(form.alert_now.isVisible()); self.assertFalse(form.frequency.isVisible())
        form.title.setText('Ancien serveur'); form.desc.setPlainText('Consignes')
        with patch.object(self.api,'request',wraps=self.api.request) as request:
            form.save()
        self.assertEqual(form.result(),QDialog.Accepted,form.error.text())
        payload=request.call_args.args[1]
        self.assertNotIn('alert_now',payload); self.assertNotIn('reminder_interval_days',payload)
