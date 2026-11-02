"""Parcours natif Qt : clic carte, connexion, session, formulaire et captures."""
import os
import sys
import tempfile
import threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt,QTimer,QCoreApplication,QEvent,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog
from core import Store,Error
from transport import Server,Client
from ui import MainWindow
from widgets import Login,TaskForm

app=QApplication([])
output=Path(os.environ.get('TP_CAPTURE_DIR','captures-test'));output.mkdir(parents=True,exist_ok=True)


def events():
    app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);app.processEvents()


def login_modal():
    d=app.activeModalWidget();assert isinstance(d,Login)
    d.username.setText('alice');d.password.setText('Demo-2026!');d.save()


with tempfile.TemporaryDirectory() as tmp:
    store=Store(tmp,demo=True);server=Server(('127.0.0.1',0),store);threading.Thread(target=server.serve_forever,daemon=True).start()
    address=f'http://127.0.0.1:{server.server_port}';api=Client(address);window=MainWindow(api,True);window.show();events()
    assert not api.token and len(window.card_buttons)==4
    window.grab().save(str(output/'01-accueil.png'))
    QTimer.singleShot(0,login_modal)
    QTest.mouseClick(window.card_widgets[1],Qt.LeftButton,pos=QPoint(12,12));events()
    assert api.user['username']=='alice' and window.pid==1
    token=api.token;window.select_task(2);events();window.grab().save(str(output/'02-planning.png'))
    form=TaskForm(api,window.detail,window.detail['tasks'][1],window);form.show();events();form.grab().save(str(output/'04-fiche-tache.png'));form.reject()
    window.home();window.open_process(2);assert api.token==token
    try:window.open_process(4);raise AssertionError('Accès interdit accepté')
    except Error as exc:assert exc.status==403
    window.dashboard();events();window.grab().save(str(output/'03-tableau-de-bord.png'))
    window.open_process(1)
    new=TaskForm(api,window.detail,parent=window);new.title.setText('Tâche de vérification GUI');new.save()
    assert new.result()==QDialog.Accepted,new.error.text()
    window.open_process(1);assert any(t['id']==new.saved_id for t in window.detail['tasks'])
    window.close();events();assert token not in store.sessions
    fresh=Client(address);second=MainWindow(fresh,True);second.show();events();assert not fresh.token
    fresh.login('admin','Demo-2026!');second.session();second.administration();events();second.grab().save(str(output/'05-administration.png'))
    second.simulate();second.open_process(1);second.resize(1280,800);events();second.grab().save(str(output/'06-petit-ecran.png'))
    second.close();server.shutdown();server.server_close()
print('GUI OK : clic sur carte, connexion, droits, retour accueil, création de tâche, fermeture et rendus.')
