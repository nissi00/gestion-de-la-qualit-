"""Alerte à la création et cadence des relances d'une tâche."""
from datetime import date, datetime

from core import Error, stamp
from mailer import MailConfig, email

PENDING = 'En attente'
SENDING = 'Envoi en cours'
ACCEPTED = 'Accepté par Microsoft'
FAILED = 'Échec'
UNCERTAIN = 'Incertain'
CANCELED = 'Annulé'
OUTLOOK_ACCEPTED = 'Remis à Outlook'


def task_record(c, tid):
    row = c.execute('''SELECT t.*,u.name AS assignee_name,u.email,u.admin AS assignee_admin,
        u.active AS assignee_active,p.owner_id,p.archived AS process_archived,p.title AS process_title
        FROM tasks t JOIN users u ON u.id=t.assignee JOIN processes p ON p.id=t.pid WHERE t.id=?''', (tid,)).fetchone()
    return dict(row) if row else None


def creation_payload(task, mode):
    subject = f"{'[TEST] ' if mode=='test' else ''}[Tech Process] Nouvelle tâche — {task['title']}"
    body = (f"Bonjour {task['assignee_name']},\n\nUne nouvelle tâche vous a été affectée.\n\n"
            f"Espace : {task['process_title']}\nTâche : {task['title']}\n"
            f"Consignes : {task['description']}\nDébut : {task['start']}\nÉchéance : {task['end']}\n\n"
            'Ouvrez Tech Process depuis Toolhub pour consulter cette tâche et mettre à jour son avancement.')
    if mode == 'test':
        body = f"MODE TEST — destinataire prévu : {task['email'].strip()}\nAucun envoi à ce responsable.\n\n" + body
    return subject, body


def queue_creation(store, c, tid, now=None):
    """Partage la transaction de création ; aucune opération réseau ici."""
    service = store.reminder_service
    config = service.config if service else MailConfig()
    if config.mode not in ('simulation', 'test', 'live') or config.error or (service and service.closed):
        raise Error('La configuration mail est indisponible. Corrigez-la ou décochez « Alerter maintenant ».',503)
    task = task_record(c,tid)
    if not task or task['status'] in ('Terminée','Annulée') or task['archived'] or task['process_archived']:
        raise Error('Une alerte à la création nécessite une tâche active.')
    try:
        original = email(task['email'])
    except ValueError:
        raise Error('L’adresse mail du responsable est absente ou invalide. Complétez son compte ou décochez « Alerter maintenant ».')
    now = now or datetime.now().astimezone()
    today = now.date().isoformat()
    subject, body = creation_payload(task, config.mode)
    if config.mode == 'simulation':
        c.execute('INSERT OR IGNORE INTO reminders(tid,recipient,subject,body,created,dedup) VALUES(?,?,?,?,?,?)',
                  (tid,original,'[SIMULATION] '+subject,body+'\nAucun mail envoyé.',stamp(),
                   f"creation:{tid}:{task['assignee']}:{task['end']}:{today}"))
    else:
        recipient = config.test_recipient if config.mode == 'test' else original
        c.execute('''INSERT OR IGNORE INTO mail_outbox(tid,uid,due,day,mode,sender,original_recipient,
            recipient,subject,body,created,updated,dedup,status,error,kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (tid,task['assignee'],task['end'],today,config.mode,config.sender,original,recipient,
             subject,body,stamp(),stamp(),f'creation:{config.mode}:{tid}',PENDING,'','creation'))


def repeat_due(c, task, today, config, exclude_id=-1):
    """Jours calendaires locaux depuis le dernier envoi/tentative, par tâche/responsable."""
    identity = (task['id'],task['assignee'],config.mode,config.sender,task['email'].strip(),exclude_id)
    where = 'tid=? AND uid=? AND mode=? AND sender=? AND original_recipient=? AND id<>?'
    if c.execute('SELECT 1 FROM mail_outbox WHERE '+where+" AND kind='creation' AND status=? LIMIT 1",
                 (*identity,PENDING)).fetchone():
        return False
    last = c.execute('SELECT MAX(day) FROM mail_outbox WHERE '+where+
                     ' AND (status IN (?,?,?,?) OR (status=? AND attempts>0))',
                     (*identity,SENDING,ACCEPTED,OUTLOOK_ACCEPTED,UNCERTAIN,FAILED)).fetchone()[0]
    return last is None or (date.fromisoformat(today)-date.fromisoformat(last)).days >= task['reminder_interval_days']


def simulation_due(c, task, today):
    last = c.execute('''SELECT MAX(substr(dedup,-10)) FROM reminders
        WHERE tid=? AND (dedup LIKE ? OR dedup LIKE ?)''',
        (task['id'],f"{task['id']}:{task['assignee']}:%",f"creation:{task['id']}:{task['assignee']}:%")).fetchone()[0]
    return last is None or (date.fromisoformat(today)-date.fromisoformat(last)).days >= task['reminder_interval_days']
