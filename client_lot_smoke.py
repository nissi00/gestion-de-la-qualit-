"""Contrôle du lot client dans l'exécutable, uniquement sur des données fictives."""
import json
import os
import tempfile
import threading
from datetime import datetime,timedelta
from pathlib import Path


def run_check(destination):
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    import modeling_web
    from PySide6.QtCore import QEvent,QCoreApplication
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication,QDialog
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtTest import QTest
    from shiboken6 import delete
    from core import Store,Error
    from transport import Server,Client
    from ui import MainWindow
    from quality_ui import DocumentForm
    from space_ui import SpaceForm
    from widgets import TaskForm
    from client_planning_pdf import snapshot,export_pdf,parse_options
    from version import APP_VERSION
    result=dict(ok=False,version=APP_VERSION)
    app=QApplication.instance() or QApplication([])
    try:
        if os.name=='nt':
            for filename in ('segoeui.ttf','segoeuib.ttf'):
                font=Path(os.environ.get('WINDIR',r'C:\Windows'))/'Fonts'/filename
                if QFontDatabase.addApplicationFont(str(font))<0:raise RuntimeError('Police Windows introuvable.')
        with tempfile.TemporaryDirectory(prefix='tp-client-check-') as directory:
            root=Path(directory);store=Store(root/'data',demo=True)
            server=Server(('127.0.0.1',0),store);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            window=None
            try:
                api=Client(f'http://127.0.0.1:{server.server_port}');api.login('admin','Demo-2026!')
                for i in range(7):
                    api.request('/processes',dict(title='Sous-espace '+str(i),kind='Sous-processus',description='Donnée fictive',owner_id=2,parent_id=1))
                window=MainWindow(api,True);window.show();window.quality_registry();app.processEvents()
                panel=window.quality_panel
                form=DocumentForm(panel)
                form.doc_type.setCurrentIndex(form.doc_type.findData('REG'))
                form.process_code.setCurrentIndex(form.process_code.findData('STR'))
                form.title.setText('loi de france');form.indice.setText('A')
                directory = panel.snapshot['directory_people']
                assert len(directory) >= 3, 'Trois comptes de démonstration sont nécessaires.'
                for field, person in zip((form.writer, form.verifier, form.approver), directory):
                    field.setCurrentIndex(field.findData(person['id']))
                    assert field.currentData() == person['id']
                form.status.setCurrentText('En rédaction');form.classification.setCurrentText('Interne')
                form.location.setText(r'\\serveur\qualite\document-fictif.docx');form.save()
                assert form.result()==QDialog.Accepted,form.error.text()
                panel.reload();assert panel.documents_table.item(0,1).text()=='REG-STR-001_loi_de_france_A'
                result['document_name']=True
                empty=DocumentForm(panel);empty.title.setText('Incomplet');empty.save()
                assert 'obligatoire' in empty.error.text();assert len(panel.snapshot['documents'])==1
                QDialog.reject(empty);empty.deleteLater();form.deleteLater()
                result['required_fields']=True
                document_id=panel.snapshot['documents'][0]['id']
                api.request('/processes/1/document-register',dict(document_ids=[document_id]))
                window.open_process(1);app.processEvents()
                assert window.document_register_panel.documents_table.rowCount()==1
                names=[window._tabs.tabText(i) for i in range(window._tabs.count())]
                assert 'Registre documentaire' in names and 'Identification' in names and 'Registre qualité' not in names
                result['global_registry']=True
                task_form=TaskForm(api,window.detail,parent=window)
                assert not task_form.alert_now.isChecked() and task_form.frequency.value()==1
                task_form.title.setText('Tâche fictive avec alerte');task_form.desc.setPlainText('Consignes fictives')
                task_form.alert_now.setChecked(True);task_form.frequency.setValue(3);task_form.save()
                assert task_form.result()==QDialog.Accepted,task_form.error.text()
                with store.connect() as database:
                    assert database.execute('SELECT reminder_interval_days FROM tasks WHERE id=?',(task_form.saved_id,)).fetchone()[0]==3
                    assert database.execute("SELECT COUNT(*) FROM reminders WHERE tid=? AND dedup LIKE 'creation:%'",(task_form.saved_id,)).fetchone()[0]==1
                task_form.deleteLater();result['task_mail_options']=True
                # File Outlook fictive : contrôle du protocole, aucun appel à Outlook ni envoi réel.
                from mailer import MailConfig
                from reminder_service import ReminderService
                probe=Store(root/'mail-probe',demo=True)
                with probe.connect() as database:database.execute("UPDATE tasks SET status='Terminée'")
                service=ReminderService(probe,MailConfig(provider='outlook',mode='test',hour=8,
                    sender='sender@example.test',test_recipient='test@example.test',secret='x'*43))
                probe.reminder_service=service
                try:
                    token=probe.login(dict(username='admin',password='Demo-2026!'))['token']
                    now=datetime.now().astimezone()
                    probe.save_task(token,dict(pid=1,title='Alerte fictive',description='Contrôle fictif',assignee=3,
                        start=now.date().isoformat(),end=(now.date()+timedelta(days=10)).isoformat(),
                        status='À faire',progress=0,reminder_days=10,reminder_interval_days=3,alert_now=True))
                    job=service.claim_outlook(now=now.replace(hour=7))['job']
                    assert job and job['recipient']=='test@example.test' and 'Nouvelle tâche' in job['subject']
                    service.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
                    assert service.generate(now=now.replace(hour=9))['count']==0
                    assert service.generate(now=(now+timedelta(days=2)).replace(hour=9))['count']==0
                    assert service.generate(now=(now+timedelta(days=3)).replace(hour=9))['count']==1
                    result['task_mail_cadence']=True
                finally:service.close()
                window._tabs.setCurrentIndex(2)
                for width in (1536,1120):
                    window.resize(width,960 if width==1536 else 700)
                    for _ in range(4):app.processEvents()
                    assert len(window.subspace_cards.cards)==7
                    columns=window.subspace_cards.columns
                    assert columns==5 if width==1536 else 1<=columns<5
                    assert all(card.geometry().right()<=window.subspace_cards.width() for card in window.subspace_cards.cards)
                first=window.subspace_cards.cards[0].property('space_id')
                window.subspace_cards.cards[0].open_button.click();app.processEvents()
                assert window.pid==first
                window.go_back();app.processEvents();assert window.pid==1 and window._tabs.currentIndex()==2
                result['subspace_cards']=True
                tasks=[dict(id=1,title='Opération client',start='2026-12-01',end='2027-01-20',status='En cours',progress=30,assignee_name='INTERNE_CONFIDENTIEL')]
                data=snapshot(dict(title='Projet fictif',kind='Projet'),tasks,'2026-12-01','2027-01-31',options=parse_options('20/01/2027','21/12/2026 - 03/01/2027'))
                pdf=root/'planning.pdf';assert export_pdf(pdf,data)==1
                doc=QPdfDocument();doc.load(str(pdf))
                for _ in range(100):
                    if doc.status()!=QPdfDocument.Status.Loading:break
                    QTest.qWait(20)
                assert doc.status()==QPdfDocument.Status.Ready
                text=doc.getAllText(0).text();assert 'Opération client' in text and 'INTERNE_CONFIDENTIEL' not in text
                assert 'S53' in text and 'S01' in text
                doc.close();delete(doc)
                result['client_pdf']=True
                window.quality_registry();app.processEvents();panel=window.quality_panel
                panel.copy_document_name(panel.snapshot['documents'][0]['id'])
                assert app.clipboard().text()=='REG-STR-001_loi_de_france_A'
                result['copy_name']=True
                uid=api.request('/users',dict(username='nouveau',name='Nouveau',email='nouveau@example.invalid',password='Provisoire-2026'))['id']
                user=Client(api.address);user.login('nouveau','Provisoire-2026')
                user.user=store.change_password(user.token,dict(old_password='Provisoire-2026',password='Personnel-2026!'))['user']
                own=SpaceForm(user,parent=window)
                assert not own.owner.isEnabled() and own.owner.currentData()==uid
                assert own.parent_space.count()==1
                own.title.setText('Projet personnel fictif');own.desc.setPlainText('Donnée fictive');own.save()
                assert own.result()==QDialog.Accepted,own.error.text()
                parent=user.request('/processes/'+str(own.saved_id))['process']
                assert parent['owner_id']==uid
                assert user.request('/processes/1')['can_write'] is False
                assert user.request('/quality')['can_edit'] is True
                result['shared_read']=True
                try:user.request('/processes/'+str(parent['id'])+'/document-register',dict(document_ids=[document_id]))
                except Error as error:assert error.status==409
                else:raise AssertionError('Un document a été réutilisé dans deux espaces.')
                result['exclusive_assignment']=True
                child=SpaceForm(user,parent=window,parent_process=parent)
                assert child.kind.currentData()=='Sous-processus' and child.parent_space.currentData()==parent['id']
                child.title.setText('Sous-espace personnel fictif');child.desc.setPlainText('Donnée fictive');child.save()
                assert child.result()==QDialog.Accepted,child.error.text()
                try:user.request('/admin')
                except Error as error:assert error.status==403
                else:raise AssertionError('Accès administrateur attribué à tort.')
                own.deleteLater();child.deleteLater()
                result['user_creation']=True
                from document_workflow_smoke import check,check_recovery,check_comments
                result['document_workflow']=check(api,window,root)
                result['document_recovery']=check_recovery(api,window,root)
                result['word_comments']=check_comments(api,window,root)
                result['ok']=True
            finally:
                if window is not None:window.close();window.deleteLater()
                QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete);app.processEvents()
                server.shutdown();server.server_close();thread.join(timeout=5)
    except Exception as error:
        import traceback
        result['ok']=False;result['error']=str(error);result['traceback']=traceback.format_exc()
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')
    return result
