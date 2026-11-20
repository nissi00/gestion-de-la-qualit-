"""File persistante des rappels ; aucun ancien rappel simulé ne devient un mail."""
from __future__ import annotations
import threading
import hmac
import secrets
from datetime import date, datetime
from core import Error, stamp
from mailer import MailConfig, GraphMailer, MailError, email, worker_lock
from task_mail import (PENDING, SENDING, ACCEPTED, FAILED, UNCERTAIN, CANCELED,
                       OUTLOOK_ACCEPTED, repeat_due, task_record, creation_payload)


class ReminderService:
    def __init__(self, store, config=None, mailer=None):
        self.store, self.config = store, config or MailConfig()
        self.lock = threading.Lock()
        self.closed = False
        self.agent_last_seen = ''
        if self.config.mode in ('test', 'live'):
            self.config.validate()
        self.guard = worker_lock(store.root)
        self.mailer = mailer or (GraphMailer(self.config) if self.config.mode in ('test', 'live') and self.config.provider == 'graph' else None)
        with store.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS mail_outbox(
              id INTEGER PRIMARY KEY, tid INTEGER REFERENCES tasks(id), uid INTEGER NOT NULL REFERENCES users(id),
              due TEXT NOT NULL, day TEXT NOT NULL, mode TEXT NOT NULL, sender TEXT NOT NULL,
              original_recipient TEXT NOT NULL, recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
              created TEXT NOT NULL, updated TEXT NOT NULL, dedup TEXT NOT NULL UNIQUE,
              status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
              error TEXT NOT NULL DEFAULT '');
              CREATE INDEX IF NOT EXISTS mail_outbox_pending ON mail_outbox(status,next_attempt);
              CREATE TABLE IF NOT EXISTS outlook_claims(outbox_id INTEGER PRIMARY KEY REFERENCES mail_outbox(id),
                token TEXT NOT NULL,claimed_at REAL NOT NULL,finished INTEGER NOT NULL DEFAULT 0,result TEXT NOT NULL DEFAULT '');''')
            if 'kind' not in {row['name'] for row in c.execute('PRAGMA table_info(mail_outbox)')}:
                c.execute("ALTER TABLE mail_outbox ADD COLUMN kind TEXT NOT NULL DEFAULT 'reminder'")
            c.commit()
            if next(row for row in c.execute('PRAGMA table_info(mail_outbox)') if row['name']=='tid')['notnull']:
                # Rebuild without renaming the old table: outlook_claims keeps its FK target.
                c.execute('PRAGMA foreign_keys=OFF')
                try:
                    c.execute('BEGIN IMMEDIATE')
                    schema=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='mail_outbox'").fetchone()[0]
                    import re
                    schema=re.sub(r'CREATE TABLE\s+(?:"mail_outbox"|mail_outbox)', 'CREATE TABLE mail_outbox_new',schema,flags=re.I)
                    schema=re.sub(r'\btid\s+INTEGER\s+NOT NULL', 'tid INTEGER',schema,flags=re.I)
                    c.execute(schema)
                    columns=','.join(r['name'] for r in c.execute('PRAGMA table_info(mail_outbox)'))
                    c.execute(f'INSERT INTO mail_outbox_new({columns}) SELECT {columns} FROM mail_outbox')
                    c.execute('DROP TABLE mail_outbox'); c.execute('ALTER TABLE mail_outbox_new RENAME TO mail_outbox')
                    c.commit()
                except Exception:
                    c.rollback(); raise
                finally: c.execute('PRAGMA foreign_keys=ON')
            for name,definition in {'did':'INTEGER REFERENCES quality_documents(id)','document_serial':'INTEGER'}.items():
                if name not in {r['name'] for r in c.execute('PRAGMA table_info(mail_outbox)')}:
                    c.execute(f'ALTER TABLE mail_outbox ADD COLUMN {name} {definition}')
            c.execute('CREATE INDEX IF NOT EXISTS mail_outbox_pending ON mail_outbox(status,next_attempt)')
            c.execute('CREATE INDEX IF NOT EXISTS mail_outbox_cadence ON mail_outbox(tid,uid,mode,sender,day)')
            if self.guard:
                # Le verrou interprocessus prouve qu’aucun autre worker n’utilise cette file.
                c.execute('UPDATE mail_outbox SET status=?,error=?,updated=? WHERE status=?',
                          (UNCERTAIN, 'Serveur interrompu pendant l’envoi. Vérifiez les éléments envoyés avant toute action.', stamp(), SENDING))

    def close(self):
        with self.lock:
            self.closed = True
            if self.guard:
                self.guard.close(); self.guard = None

    def summary(self):
        return dict(self.config.public(),agent_last_seen=self.agent_last_seen)

    def deliveries(self):
        with self.store.connect() as c:
            return [dict(r) for r in c.execute('SELECT * FROM mail_outbox ORDER BY id DESC LIMIT 200')]

    def generate(self, token=None, now=None):
        if token is not None:
            with self.store.connect() as c:
                if not self.store.user(c, token)['admin']:
                    raise Error('Réservé à l’administration.', 403)
        config = self.config
        if config.mode == 'simulation':
            return self.store.simulate_reminders(token,now)
        if config.mode not in ('test', 'live') or config.error:
            raise Error(config.error or 'Configuration mail inactive.', 503)
        now = now or datetime.now().astimezone()
        today = str(now.date())
        if now.hour < config.hour:
            return {'count': 0, 'mode': config.mode}
        count = 0
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            for t in c.execute('''SELECT t.*,u.email,u.name,p.title AS process_title FROM tasks t
              JOIN users u ON u.id=t.assignee JOIN processes p ON p.id=t.pid
              WHERE t.status NOT IN ('Terminée','Annulée') AND t.archived=0 AND p.archived=0 AND u.active=1 AND
              (u.admin=1 OR p.owner_id=u.id OR EXISTS(SELECT 1 FROM members m WHERE m.pid=t.pid AND m.uid=u.id))''').fetchall():
                days = (date.fromisoformat(t['end']) - now.date()).days
                if days > t['reminder_days'] or not repeat_due(c,t,today,config):
                    continue
                original = t['email'].strip()
                recipient = config.test_recipient if config.mode == 'test' else original
                label = 'Retard' if days < 0 else 'Échéance aujourd’hui' if days == 0 else 'Échéance proche'
                subject = f"{'[TEST] ' if config.mode == 'test' else ''}[Tech Process] {label} — {t['title']}"
                body = (f"Bonjour {t['name']},\n\nEspace : {t['process_title']}\nTâche : {t['title']}\n"
                        f"Échéance : {t['end']}\nÉtat : {t['status']} ({t['progress']} %)\n\n"
                        'Ouvrez Tech Process depuis Toolhub, puis cette tâche pour consulter ses détails et mettre à jour son avancement.\n'
                        'Ce rappel est automatique ; il cesse lorsque la tâche est terminée ou annulée.')
                if config.mode == 'test':
                    body = f'MODE TEST — destinataire prévu : {original}\nAucun envoi à ce responsable.\n\n' + body
                status, error = PENDING, ''
                try:
                    email(original); email(recipient)
                except ValueError:
                    status, error = FAILED, 'Adresse du responsable absente ou invalide. Corrigez son compte.'
                # Une transition simulation->live ne consomme pas la clé des simulations.
                dedup = f"{config.mode}:{t['id']}:{t['assignee']}:{t['end']}:{today}"
                cur = c.execute('''INSERT OR IGNORE INTO mail_outbox(tid,uid,due,day,mode,sender,original_recipient,
                    recipient,subject,body,created,updated,dedup,status,error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (t['id'],t['assignee'],t['end'],today,config.mode,config.sender,original,recipient,subject,body,
                     stamp(),stamp(),dedup,status,error))
                count += cur.rowcount
        return {'count': count, 'mode': config.mode}

    def valid(self, c, row, today):
        if row['kind']=='document':
            from document_mail import valid
            return valid(self,c,row)
        config = self.config
        t = c.execute('''SELECT t.*,u.email,u.admin,u.active,p.owner_id,p.archived AS process_archived FROM tasks t JOIN users u ON u.id=t.assignee
                         JOIN processes p ON p.id=t.pid WHERE t.id=?''', (row['tid'],)).fetchone()
        if (not t or not t['active'] or t['archived'] or t['process_archived'] or row['mode'] != config.mode or row['sender'] != config.sender
                or t['status'] in ('Terminée', 'Annulée') or t['assignee'] != row['uid']
                or t['email'].strip() != row['original_recipient']):
            return False
        if row['kind'] != 'creation' and (row['day'] != today or t['end'] != row['due']
                or (date.fromisoformat(t['end']) - date.fromisoformat(today)).days > t['reminder_days']
                or not repeat_due(c,t,today,config,row['id'])):
            return False
        if not (t['admin'] or t['owner_id'] == t['assignee'] or c.execute(
                'SELECT 1 FROM members WHERE pid=? AND uid=?', (t['pid'], t['assignee'])).fetchone()):
            return False
        return row['recipient'] == (config.test_recipient if config.mode == 'test' else t['email'].strip())

    def refresh_creation(self, c, row, today):
        if row['kind']=='document':
            from document_mail import refresh
            return refresh(self,c,row)
        if row['kind'] != 'creation':
            return row
        task = task_record(c,row['tid'])
        subject,body = creation_payload(task,row['mode'])
        c.execute('UPDATE mail_outbox SET due=?,day=?,subject=?,body=? WHERE id=?',
                  (task['end'],today,subject,body,row['id']))
        return dict(row,due=task['end'],day=today,subject=subject,body=body)

    def dispatch(self, now=None, stopping=None):
        if self.config.mode not in ('test', 'live') or self.config.provider != 'graph' or self.closed:
            return
        if not self.lock.acquire(blocking=False):
            return
        try:
            supplied_now = now
            now = now or datetime.now().astimezone()
            today, epoch = str(now.date()), now.timestamp()
            for _ in range(20):
                if self.closed or (stopping is not None and stopping.is_set()):
                    break
                if supplied_now is None:
                    now = datetime.now().astimezone()
                    today, epoch = str(now.date()), now.timestamp()
                with self.store.connect() as c:
                    c.execute('BEGIN IMMEDIATE')
                    # Annuler les anciens jours/modes et toute tâche devenue sans objet.
                    for row in c.execute('SELECT * FROM mail_outbox WHERE status=?', (PENDING,)).fetchall():
                        if not self.valid(c, row, today):
                            c.execute('UPDATE mail_outbox SET status=?,updated=?,error=? WHERE id=?',
                                      (CANCELED,stamp(),'Rappel devenu sans objet (tâche, date, responsable ou mode modifié).',row['id']))
                    row = c.execute('''SELECT * FROM mail_outbox WHERE status=? AND next_attempt<=?
                        AND (kind IN ('creation','document') OR ?) ORDER BY (kind IN ('creation','document')) DESC,id LIMIT 1''',
                                    (PENDING,epoch,now.hour>=self.config.hour)).fetchone()
                    if row is None:
                        break
                    row = self.refresh_creation(c,row,today)
                    c.execute('UPDATE mail_outbox SET status=?,attempts=attempts+1,updated=? WHERE id=?',
                              (SENDING,stamp(),row['id']))
                # Le claim est durable AVANT le POST. Aucun verrou SQLite pendant le réseau.
                status, error, next_attempt = ACCEPTED, '', 0
                try:
                    # Revalider après le claim au plus près de l’envoi.
                    with self.store.connect() as c:
                        valid = self.valid(c, row, today)
                    if not valid:
                        status, error = CANCELED, 'La tâche a changé avant l’envoi.'
                    else:
                        self.mailer.send(row['recipient'], row['subject'], row['body'])
                except MailError as exc:
                    error = str(exc)
                    if exc.kind == 'uncertain':
                        status = UNCERTAIN
                    elif exc.kind == 'retry' and row['attempts'] + 1 < 3:
                        status, next_attempt = PENDING, epoch + exc.delay
                    else:
                        status = FAILED
                except Exception:
                    # Un crash inattendu du client d’envoi ne prouve pas l’absence d’acceptation.
                    status, error = UNCERTAIN, 'Erreur pendant l’envoi. Vérifiez les éléments envoyés ; aucune répétition automatique.'
                with self.store.connect() as c:
                    c.execute('UPDATE mail_outbox SET status=?,error=?,next_attempt=?,updated=? WHERE id=?',
                              (status,error,next_attempt,stamp(),row['id']))
        finally:
            self.lock.release()

    def authorize_outlook(self, token, peer):
        if (peer not in ('127.0.0.1','::1') or self.config.provider != 'outlook'
                or self.config.mode not in ('test','live') or not self.config.secret
                or not hmac.compare_digest(token.encode(),self.config.secret.encode())):
            raise Error('Agent Outlook local non autorisé.',403)
        self.agent_last_seen = stamp()

    def claim_outlook(self, now=None):
        """Réserver durablement UNE entrée avant de la remettre à la session interactive."""
        if self.config.provider != 'outlook' or self.config.mode not in ('test','live') or self.closed:
            raise Error('Mode Outlook inactif.',409)
        now = now or datetime.now().astimezone()
        self.generate(now=now)
        with self.lock, self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            epoch, today = now.timestamp(), str(now.date())
            c.execute('''UPDATE mail_outbox SET status=?,error=?,updated=? WHERE status=? AND id IN
                         (SELECT outbox_id FROM outlook_claims WHERE finished=0 AND claimed_at<?)''',
                      (UNCERTAIN,'Agent interrompu : résultat incertain, aucune répétition automatique.',stamp(),SENDING,epoch-180))
            for row in c.execute('SELECT * FROM mail_outbox WHERE status=?',(PENDING,)).fetchall():
                if not self.valid(c,row,today):
                    c.execute('UPDATE mail_outbox SET status=?,error=?,updated=? WHERE id=?',
                              (CANCELED,'Rappel devenu sans objet avant remise à Outlook.',stamp(),row['id']))
            if c.execute('SELECT 1 FROM mail_outbox WHERE status=?',(SENDING,)).fetchone():
                return {'job':None}
            row=c.execute('''SELECT * FROM mail_outbox WHERE status=? AND (kind IN ('creation','document') OR ?)
                ORDER BY (kind IN ('creation','document')) DESC,id LIMIT 1''',(PENDING,now.hour>=self.config.hour)).fetchone()
            if row is None:
                return {'job':None}
            row=self.refresh_creation(c,row,today)
            claim=secrets.token_urlsafe(32)
            c.execute('INSERT INTO outlook_claims(outbox_id,token,claimed_at) VALUES(?,?,?)',(row['id'],claim,epoch))
            c.execute('UPDATE mail_outbox SET status=?,attempts=attempts+1,updated=? WHERE id=?',(SENDING,stamp(),row['id']))
            return {'job':dict(id=row['id'],claim=claim,recipient=row['recipient'],subject=row['subject'],body=row['body'],
                               sender=self.config.sender,mode=self.config.mode,expires=epoch+60)}

    def finish_outlook(self, data):
        from core import number
        ident=number(data.get('id'))
        claim=data.get('claim','')
        state=data.get('state')
        states={'accepted':(OUTLOOK_ACCEPTED,''),
                'failed':(FAILED,'Outlook indisponible, hors connexion, compte absent ou destinataire non résolu. Consultez le journal de l’agent.'),
                'uncertain':(UNCERTAIN,'Résultat Outlook incertain. Vérifiez les éléments envoyés ; aucune répétition automatique.')}
        if not isinstance(claim,str) or not isinstance(state,str) or state not in states:
            raise Error('Résultat Outlook invalide.')
        with self.lock,self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM outlook_claims WHERE outbox_id=?',(ident,)).fetchone()
            if not row or not hmac.compare_digest(row['token'].encode(),claim.encode()):
                raise Error('Réservation Outlook invalide.',403)
            if row['finished']:
                if row['result']!=state:
                    raise Error('Ce résultat Outlook est déjà enregistré.',409)
                return {'ok':True}
            status,error=states[state]
            c.execute('UPDATE mail_outbox SET status=?,error=?,updated=? WHERE id=?',(status,error,stamp(),ident))
            c.execute('UPDATE outlook_claims SET finished=1,result=? WHERE outbox_id=?',(state,ident))
            return {'ok':True}

    def tick(self, stopping=None):
        self.generate()
        self.dispatch(stopping=stopping)
