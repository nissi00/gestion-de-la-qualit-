"""Notifications d'activation d'étape dans la file mail existante, sans tâche fictive."""
from datetime import date
import json
from core import Error, stamp
from mailer import MailConfig, email
from task_mail import PENDING, FAILED
from document_workflow import DUE, LABELS


def payload(doc, wf, person, mode):
    subject = f"{'[TEST] ' if mode=='test' else ''}[Tech Process] {LABELS[wf['stage']]} — {doc['reference']}"
    due = wf[DUE[wf['stage']]]
    deadline = f"Échéance : {due}\n" if due else ''
    body = (f"Bonjour {person['name']},\n\nAction attendue : {LABELS[wf['stage']]}\n"
            f"Document : {doc['reference']} — {doc['title']}\nIndice : {doc['indice']}\n"
            f"{deadline}Fichier partagé : {doc['location']}\n\n"
            'Ouvrez Tech Process, puis « Mon activité » pour traiter cette étape. '
            'Après avoir enregistré et fermé le fichier, confirmez la fin de votre étape dans l’application.')
    if mode=='test': body=f"MODE TEST — destinataire prévu : {person['email']}\n\n"+body
    return subject,body


def enqueue(store,c,did,wf):
    if not wf['notify'] or wf['stage']=='approved': return
    service=store.reminder_service; config=service.config if service else MailConfig()
    if config.error or (service and service.closed):
        raise Error('Configuration mail indisponible. Corrigez-la ou désactivez la notification.',503)
    uid=store.workflow.actor(wf); person=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    doc=c.execute('SELECT * FROM quality_documents WHERE id=?',(did,)).fetchone()
    try: original=email(person['email'])
    except ValueError: raise Error('L’adresse mail de l’intervenant actif est invalide. Complétez son compte ou décochez la notification.')
    status='Simulé' if config.mode=='simulation' else PENDING
    inserted=c.execute('INSERT OR IGNORE INTO document_notifications(did,serial,mode,status,created) VALUES(?,?,?,?,?)',
                       (did,wf['serial'],config.mode,status,stamp()))
    if not inserted.rowcount or config.mode=='simulation': return
    subject,body=payload(doc,wf,person,config.mode)
    recipient=config.test_recipient if config.mode=='test' else original
    c.execute('''INSERT INTO mail_outbox(tid,uid,due,day,mode,sender,original_recipient,recipient,subject,body,
                 created,updated,dedup,status,kind,did,document_serial) VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
              (uid,wf[DUE[wf['stage']]],date.today().isoformat(),config.mode,config.sender,original,recipient,subject,body,
               stamp(),stamp(),f'document:{did}:{wf["serial"]}',PENDING,'document',did,wf['serial']))


def valid(service,c,row):
    store=service.store; config=service.config; wf=store.workflow.load(c,row['did'])
    doc=c.execute('SELECT * FROM quality_documents WHERE id=?',(row['did'],)).fetchone()
    if not doc or not wf or wf['stage']=='approved' or not wf['notify'] or wf['serial']!=row['document_serial'] or store.workflow.actor(wf)!=row['uid']:
        return False
    if not store.workflow.available(c,doc,wf): return False
    person=c.execute('SELECT * FROM users WHERE id=? AND active=1',(row['uid'],)).fetchone()
    return bool(person and row['mode']==config.mode and row['sender']==config.sender
                and row['original_recipient']==person['email'].strip()
                and row['recipient']==(config.test_recipient if config.mode=='test' else person['email'].strip()))


def refresh(service,c,row):
    doc=c.execute('SELECT * FROM quality_documents WHERE id=?',(row['did'],)).fetchone()
    wf=service.store.workflow.load(c,row['did']); person=c.execute('SELECT * FROM users WHERE id=?',(row['uid'],)).fetchone()
    subject,body=payload(doc,wf,person,row['mode'])
    c.execute('UPDATE mail_outbox SET due=?,subject=?,body=? WHERE id=?',(wf[DUE[wf['stage']]],subject,body,row['id']))
    return dict(row,subject=subject,body=body,due=wf[DUE[wf['stage']]])
