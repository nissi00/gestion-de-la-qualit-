"""Service métier central : seuls ces objets ouvrent le fichier SQLite."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from mailer import email as validate_email
from space_fields import SPACE_FIELDS, validate_space_fields


class Error(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + '$' + hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 250000).hex()


def text(data, key, limit=500, required=True):
    value = data.get(key, '')
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise Error(f'Le champ « {key} » est obligatoire (maximum {limit} caractères).')
    return value.strip()


def boolean(value):
    if type(value) is not bool:
        raise Error('Une valeur booléenne est attendue.')
    return value


def number(value):
    try:
        if isinstance(value, bool) or int(value) != float(value):
            raise ValueError
        return int(value)
    except (ValueError, TypeError, OverflowError):
        raise Error('Un nombre entier est attendu.')


class Store:
    def __init__(self, directory, demo=False):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.docs = self.root / 'documents'
        self.docs.mkdir(exist_ok=True)
        self.db = self.root / 'tech_process.sqlite3'
        self.sessions, self.failures = {}, {}
        self.lock = threading.Lock()
        self.reminder_service = None
        with self.connect() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript('''
              CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE,
                name TEXT NOT NULL,email TEXT NOT NULL,password TEXT NOT NULL,admin INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS processes(id INTEGER PRIMARY KEY,title TEXT NOT NULL,kind TEXT NOT NULL,
                description TEXT NOT NULL,owner_id INTEGER NOT NULL REFERENCES users(id),parent_id INTEGER REFERENCES processes(id));
              CREATE TABLE IF NOT EXISTS members(pid INTEGER REFERENCES processes(id),uid INTEGER REFERENCES users(id),PRIMARY KEY(pid,uid));
              CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),
                title TEXT NOT NULL,description TEXT NOT NULL,assignee INTEGER NOT NULL REFERENCES users(id),start TEXT NOT NULL,end TEXT NOT NULL,
                status TEXT NOT NULL,progress INTEGER NOT NULL CHECK(progress BETWEEN 0 AND 100),required_doc INTEGER NOT NULL DEFAULT 0,
                predecessor INTEGER REFERENCES tasks(id),reminder_days INTEGER NOT NULL DEFAULT 3,version INTEGER NOT NULL DEFAULT 1);
              CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY,tid INTEGER REFERENCES tasks(id),name TEXT NOT NULL,
                storage TEXT UNIQUE NOT NULL,size INTEGER NOT NULL,author INTEGER REFERENCES users(id),created TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY,tid INTEGER REFERENCES tasks(id),author INTEGER REFERENCES users(id),
                body TEXT NOT NULL,created TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY,tid INTEGER REFERENCES tasks(id),recipient TEXT NOT NULL,
                subject TEXT NOT NULL,body TEXT NOT NULL,created TEXT NOT NULL,dedup TEXT UNIQUE NOT NULL,status TEXT NOT NULL DEFAULT 'Simulé');
              CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES users(id),pid INTEGER REFERENCES processes(id),
                action TEXT NOT NULL,created TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS planning_baselines(
                pid INTEGER PRIMARY KEY REFERENCES processes(id) ON DELETE CASCADE,
                dates TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS branding(id INTEGER PRIMARY KEY CHECK(id=1),name TEXT NOT NULL,
                content TEXT NOT NULL,version INTEGER NOT NULL);
            ''')
            # Migrations additives : les comptes existants restent utilisables sans nouveau mot de passe.
            for table, columns in {
                'users': {'active': 'INTEGER NOT NULL DEFAULT 1', 'must_change_password': 'INTEGER NOT NULL DEFAULT 0',
                          'job_title': "TEXT NOT NULL DEFAULT ''"},
                'processes': {'archived': 'INTEGER NOT NULL DEFAULT 0', 'archive_root': 'INTEGER',
                              'project_type': "TEXT NOT NULL DEFAULT 'Interne'", 'case_number': "TEXT NOT NULL DEFAULT ''",
                              'project_start': "TEXT NOT NULL DEFAULT ''", 'process_family': "TEXT NOT NULL DEFAULT ''"},
                'tasks': {'archived': 'INTEGER NOT NULL DEFAULT 0', 'reminder_interval_days': 'INTEGER NOT NULL DEFAULT 1',
                          'equipment': "TEXT NOT NULL DEFAULT ''", 'actors': "TEXT NOT NULL DEFAULT ''",
                          'planning_marker': "TEXT NOT NULL DEFAULT ''"},
            }.items():
                existing = {row['name'] for row in c.execute(f'PRAGMA table_info({table})')}
                for name, definition in columns.items():
                    if name not in existing:
                        c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
        if demo:
            self.seed()
        from quality import QualityStore
        self.quality = QualityStore(self)
        from register_structure import RegisterStore
        self.register = RegisterStore(self)
        from modeling import ModelingStore
        self.modeling = ModelingStore(self)
        from registry_migration import migrate_registry
        migrate_registry(self)
        from document_workflow import DocumentWorkflow
        self.workflow = DocumentWorkflow(self)
        from project_tools import ProjectTools
        self.project_tools = ProjectTools(self, demo)

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            with c:
                yield c
        finally:
            c.close()

    def audit(self, c, uid, pid, action):
        c.execute('INSERT INTO audit(uid,pid,action,created) VALUES(?,?,?,?)', (uid, pid, action, stamp()))

    def bootstrap(self, username, name, password):
        if not username.strip() or not name.strip() or len(password) < 12:
            raise Error('Nom, identifiant et mot de passe de 12 caractères minimum requis.')
        with self.connect() as c:
            if c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                raise Error('Les comptes existent déjà.')
            c.execute('INSERT INTO users(username,name,email,password,admin) VALUES(?,?,?,?,1)', (username,name,'',digest(password)))

    def seed(self):
        with self.connect() as c:
            if c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                return
            for username, name, admin in [('admin','Administration',1),('alice','Alice Martin',0),('bruno','Bruno Petit',0),('claire','Claire Dubois',0)]:
                c.execute('INSERT INTO users(username,name,email,password,admin) VALUES(?,?,?,?,?)',
                          (username,name,username+'@example.invalid',digest('Demo-2026!'),admin))
            for uid, job_title in [(1,'Administration'),(2,'Technicien'),(3,'Qualité'),(4,'Direction')]:
                c.execute('UPDATE users SET job_title=? WHERE id=?',(job_title,uid))
            projects = [
                ('Préparation de l’audit','Projet','Préparer les preuves et coordonner les actions avant l’audit interne.',2,None),
                ('Management de la qualité','Processus qualité','Piloter l’amélioration continue et les revues de processus.',2,None),
                ('Évaluation des fournisseurs','Sous-processus','Organiser la campagne d’évaluation et réunir les justificatifs attendus.',3,2),
                ('Déploiement d’un outil interne','Projet','Recueillir les besoins et accompagner le déploiement auprès des équipes.',4,None)]
            for i, p in enumerate(projects,1):
                c.execute('INSERT INTO processes(title,kind,description,owner_id,parent_id) VALUES(?,?,?,?,?)',p)
                for uid in ([2,3] if i in (1,2,3) else [4]):
                    c.execute('INSERT INTO members VALUES(?,?)',(i,uid))
            tasks = [(1,'Cadrer le périmètre de l’audit',2,-12,-9,100,'Terminée',0,None),
                     (1,'Rassembler les procédures applicables',3,-8,-1,55,'En cours',1,1),
                     (1,'Vérifier les preuves de conformité',2,0,5,20,'En cours',1,2),
                     (1,'Réaliser la revue de préparation',2,6,8,0,'À faire',0,3),
                     (1,'Clôturer les actions de préparation',3,9,13,0,'À faire',1,4),
                     (2,'Préparer la revue de processus',2,-3,4,35,'En cours',1,None),
                     (2,'Mettre à jour les indicateurs',3,1,8,0,'À faire',1,None),
                     (3,'Collecter les attestations fournisseurs',3,-2,3,25,'En cours',1,None),
                     (3,'Valider la grille d’évaluation',2,4,7,0,'À faire',1,8),
                     (4,'Recueillir les besoins des équipes',4,-1,6,10,'En cours',0,None)]
            for pid,title,uid,start,end,progress,status,doc,pred in tasks:
                c.execute('''INSERT INTO tasks(pid,title,description,assignee,start,end,status,progress,required_doc,predecessor)
                             VALUES(?,?,?,?,?,?,?,?,?,?)''', (pid,title,'Donnée fictive : précisez les consignes et le résultat attendu.',uid,
                             str(date.today()+timedelta(days=start)),str(date.today()+timedelta(days=end)),status,progress,doc,pred))
            for tid, name in [(1,'Note de cadrage.txt'),(2,'Liste des procédures.txt')]:
                storage=secrets.token_hex(20)+'.txt'
                raw=(name+'\n\nTECH PROCESS — DOCUMENT FICTIF DE DÉMONSTRATION\n').encode()
                (self.docs/storage).write_bytes(raw)
                c.execute('INSERT INTO documents(tid,name,storage,size,author,created) VALUES(?,?,?,?,?,?)',(tid,name,storage,len(raw),2,stamp()))
            self.audit(c,1,None,'Création des données fictives de démonstration')

    def login(self, data, peer='local'):
        username,password = text(data,'username',80),text(data,'password',1024)
        key=(peer,username.casefold())
        moment=time.monotonic()
        # L'émission d'une session et la révocation après changement de mot de passe sont sérialisées.
        with self.lock:
            self.failures[key]=[t for t in self.failures.get(key,[]) if moment-t<300]
            if len(self.failures[key])>=8:
                raise Error('Trop de tentatives. Réessayez dans quelques minutes.',429)
            with self.connect() as c:
                u=c.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
            if not u or not u['active'] or not hmac.compare_digest(digest(password,u['password'].split('$')[0]),u['password']):
                self.failures.setdefault(key,[]).append(moment)
                raise Error('Identifiant ou mot de passe incorrect.',401)
            token=secrets.token_urlsafe(36)
            self.failures.pop(key,None)
            self.sessions={k:v for k,v in self.sessions.items() if v[1]>moment}
            self.sessions[token]=(u['id'],moment+43200)
        return {'token':token,'user':{k:u[k] for k in ('id','username','name','email','admin','active','must_change_password','job_title')}}

    def user(self,c,token,allow_password_change=False):
        with self.lock:
            session=self.sessions.get(token)
        if not session or session[1]<=time.monotonic():
            raise Error('Connectez-vous pour accéder aux détails.',401)
        u=c.execute('SELECT id,username,name,email,admin,active,must_change_password,job_title FROM users WHERE id=?',(session[0],)).fetchone()
        if not u or not u['active']:
            raise Error('Session invalide ou compte désactivé.',401)
        if u['must_change_password'] and not allow_password_change:
            raise Error('Modifiez votre mot de passe provisoire avant de continuer.',428)
        return dict(u)

    def revoke(self, c, uid, keep=None):
        # Commit et révocation sous le même verrou que login : aucun ancien mot de passe
        # ne peut créer une session après la révocation.
        with self.lock:
            c.commit()
            self.sessions={k:v for k,v in self.sessions.items() if v[0]!=uid or k==keep}

    def admin_user(self,c,token):
        u=self.user(c,token)
        if not u['admin']:
            raise Error('Réservé à l’administration.',403)
        return u

    def cancel_pending(self,c,tids=None,uid=None):
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_outbox'").fetchone():
            return
        where, args = ('uid=?', [uid]) if uid is not None else ('tid IN ('+','.join('?' for _ in tids)+')', list(tids))
        if not args:
            return
        c.execute('UPDATE mail_outbox SET status=?,error=?,updated=? WHERE status=? AND '+where,
                  ['Annulé','Élément archivé ou compte désactivé.',stamp(),'En attente',*args])

    def change_password(self,token,data):
        old=text(data,'old_password',1024)
        password=text(data,'password',1024) if 'password' in data else text(data,'new_password',1024)
        if len(password)<12 or password==old:
            raise Error('Choisissez un nouveau mot de passe de 12 caractères minimum.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token,allow_password_change=True)
            stored=c.execute('SELECT password FROM users WHERE id=?',(u['id'],)).fetchone()[0]
            if not hmac.compare_digest(digest(old,stored.split('$')[0]),stored):
                raise Error('Le mot de passe actuel est incorrect.',403)
            c.execute('UPDATE users SET password=?,must_change_password=0 WHERE id=?',(digest(password),u['id']))
            self.audit(c,u['id'],None,'Modification de son mot de passe')
            self.revoke(c,u['id'],keep=token)
            u['must_change_password']=0
            return {'ok':True,'user':u}

    def can_write(self,c,u,p):
        return bool(u['admin'] or p['owner_id']==u['id'] or c.execute(
            'SELECT 1 FROM members WHERE pid=? AND uid=?',(p['id'],u['id'])).fetchone())

    def access(self,c,u,pid,manage=False,write=False):
        p=c.execute('SELECT * FROM processes WHERE id=?',(pid,)).fetchone()
        if not p:
            raise Error('Espace introuvable.',404)
        manager=bool(u['admin'] or p['owner_id']==u['id'])
        if (manage and not manager) or (write and not self.can_write(c,u,p)):
            raise Error('Vous n’êtes pas autorisé à accéder à cet espace ou à effectuer cette action.',403)
        if (manage or write) and p['archived']:
            raise Error('Cet espace est archivé. Restaurez-le avant de le modifier.',409)
        return dict(p),manager

    def task_access(self,c,u,tid,edit=False):
        t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
        if not t:
            raise Error('Tâche introuvable.',404)
        p,manager=self.access(c,u,t['pid'],write=edit)
        if edit and (p['archived'] or t['archived']):
            raise Error('Cette tâche ou son espace est archivé. Restaurez-le avant de le modifier.',409)
        if edit and not manager and t['assignee']!=u['id']:
            raise Error('Vous pouvez modifier uniquement vos propres tâches.',403)
        return dict(t),manager

    def cards(self,archived=False,token=None):
        with self.connect() as c:
            user=self.user(c,token) if token or archived else None
            cards=[dict(r) for r in c.execute('''SELECT p.id,p.title,p.kind,p.description,p.parent_id,p.archived,p.process_family,u.name AS owner_name
                    FROM processes p JOIN users u ON u.id=p.owner_id WHERE (? OR p.archived=0) ORDER BY p.id''',(bool(archived),))]
            if user:
                owned={row[0] for row in c.execute('SELECT id FROM processes WHERE owner_id=?',(user['id'],))}
                for card in cards:card['can_manage']=bool(user['admin'] or card['id'] in owned)
            return cards

    def detail(self,token,pid,archived=False):
        with self.connect() as c:
            c.execute('BEGIN')
            u=self.user(c,token)
            p,manager=self.access(c,u,pid)
            members=[dict(r) for r in c.execute('SELECT u.id,u.name,u.email,u.active FROM members m JOIN users u ON u.id=m.uid WHERE m.pid=? ORDER BY u.name',(pid,))]
            task_filter='' if archived else ' AND t.archived=0'
            tasks=[dict(r) for r in c.execute('''SELECT t.*,u.name AS assignee_name,(SELECT COUNT(*) FROM documents d WHERE d.tid=t.id) AS doc_count
                    FROM tasks t JOIN users u ON u.id=t.assignee WHERE t.pid=?'''+task_filter+' ORDER BY t.start,t.id',(pid,))]
            docs=[dict(r) for r in c.execute('''SELECT d.id,d.tid,d.name,d.size,d.created,u.name AS author,t.title AS task_title FROM documents d
                    JOIN users u ON u.id=d.author JOIN tasks t ON t.id=d.tid WHERE t.pid=?'''+task_filter+' ORDER BY d.id DESC',(pid,))]
            registry_docs=[dict(r) for r in c.execute(
                'SELECT id,reference,title,indice,location FROM quality_documents WHERE pid=? ORDER BY reference,id',(pid,))]
            for doc in registry_docs:
                doc['task_ids']=self.quality._task_ids(c,doc['id'])
                doc['workflow']=self.workflow.load(c,doc['id'])
            project_documents = self.project_tools.task_document_snapshot(c, p)
            project_link_counts = {}
            for doc in project_documents.get('project_documents', []):
                for tid in doc['task_ids']:
                    project_link_counts[tid] = project_link_counts.get(tid, 0) + 1
            for task in tasks:
                linked=[doc for doc in registry_docs if task['id'] in doc['task_ids']]
                task['legacy_doc_count']=task['doc_count']
                task['doc_count']+=len(linked) + project_link_counts.get(task['id'], 0)
                task['available_doc_count']=self._available_documents(c,task['id'])
            comments=[dict(r) for r in c.execute('''SELECT co.*,u.name AS author_name FROM comments co JOIN users u ON u.id=co.author
                    JOIN tasks t ON t.id=co.tid WHERE t.pid=?'''+task_filter+' ORDER BY co.id DESC',(pid,))]
            audit=[dict(r) for r in c.execute('''SELECT a.action,a.created,COALESCE(u.name,'Système') AS author FROM audit a LEFT JOIN users u ON u.id=a.uid
                    WHERE a.pid=? ORDER BY a.id DESC LIMIT 100''',(pid,))]
            baseline = c.execute('SELECT dates FROM planning_baselines WHERE pid=?', (pid,)).fetchone()
            return dict(planning_baseline=json.loads(baseline['dates']) if baseline else {}, process=p,manager=bool(manager and not p['archived']),can_manage=bool(manager),can_write=self.can_write(c,u,p) and not p['archived'],members=members,tasks=tasks,documents=docs,registry_documents=registry_docs,comments=comments,audit=audit, **project_documents)

    def directory(self,token):
        with self.connect() as c:
            u=self.user(c,token)
            if not u['admin'] and not c.execute('SELECT 1 FROM processes WHERE owner_id=? AND archived=0',(u['id'],)).fetchone():
                raise Error('Réservé aux coordinateurs et à l’administration.',403)
            # L'annuaire d'affectation n'expose que les comptes utilisables ; /admin conserve tout l'historique.
            return [dict(r) for r in c.execute('SELECT id,username,name,email,admin,active,must_change_password,job_title FROM users WHERE active=1 ORDER BY name')]

    def create_user(self,token,data):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.admin_user(c,token)
            username,name,password=text(data,'username',80),text(data,'name',120),text(data,'password',1024)
            try:
                address=validate_email(text(data,'email',254))
            except ValueError:
                raise Error('Adresse mail invalide.')
            if len(password)<12:
                raise Error('Un mot de passe de 12 caractères minimum est requis.')
            admin=boolean(data.get('admin',False))
            job_title=text(data,'job_title',200,False)
            try:
                uid=c.execute('INSERT INTO users(username,name,email,password,admin,must_change_password,job_title) VALUES(?,?,?,?,?,1,?)',(username,name,address,digest(password),admin,job_title)).lastrowid
            except sqlite3.IntegrityError:
                raise Error('Cet identifiant existe déjà.')
            self.audit(c,u['id'],None,'Création du compte '+username)
            return {'id':uid}

    def save_user(self,token,uid,data):
        if set(data)-{'username','name','email','admin','active','job_title'}:
            raise Error('Champs de compte non autorisés.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.admin_user(c,token)
            old=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
            if not old:
                raise Error('Compte introuvable.',404)
            merged={**dict(old),**data}
            username,name=text(merged,'username',80),text(merged,'name',120)
            job_title=text(merged,'job_title',200,False)
            try:
                address=validate_email(text(merged,'email',254))
            except ValueError:
                raise Error('Adresse mail invalide.')
            admin=boolean(data['admin']) if 'admin' in data else bool(old['admin'])
            active=boolean(data['active']) if 'active' in data else bool(old['active'])
            if uid==u['id'] and not active:
                raise Error('Vous ne pouvez pas désactiver votre propre compte.',409)
            if old['admin'] and old['active'] and not (admin and active) and not c.execute(
                    'SELECT 1 FROM users WHERE id<>? AND admin=1 AND active=1',(uid,)).fetchone():
                raise Error('Conservez au moins un administrateur actif.',409)
            if not active and old['active']:
                if c.execute('SELECT 1 FROM processes WHERE owner_id=? AND archived=0',(uid,)).fetchone() or c.execute(
                        "SELECT 1 FROM tasks t JOIN processes p ON p.id=t.pid WHERE t.assignee=? AND t.archived=0 AND p.archived=0 AND t.status NOT IN ('Terminée','Annulée')",(uid,)).fetchone():
                    raise Error('Réaffectez les espaces et tâches actifs avant de désactiver ce compte.',409)
            try:
                c.execute('UPDATE users SET username=?,name=?,email=?,admin=?,active=?,job_title=? WHERE id=?',(username,name,address,admin,active,job_title,uid))
            except sqlite3.IntegrityError:
                raise Error('Cet identifiant existe déjà.')
            if not active:
                self.cancel_pending(c,uid=uid)
            self.audit(c,u['id'],None,'Modification du compte '+username+(' (désactivé)' if not active else ''))
            if any(merged[key]!=old[key] for key in ('username','admin','active')):
                self.revoke(c,uid)
            public=dict(c.execute('SELECT id,username,name,email,admin,active,must_change_password,job_title FROM users WHERE id=?',(uid,)).fetchone())
            return {'ok':True,'user':public}

    def update_email(self,token,uid,data):
        return self.save_user(token,uid,{'email':data.get('email')})

    def reset_password(self,token,uid,data):
        password=text(data,'password',1024)
        if len(password)<12:
            raise Error('Un mot de passe provisoire de 12 caractères minimum est requis.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.admin_user(c,token)
            account=c.execute('SELECT username FROM users WHERE id=?',(uid,)).fetchone()
            if not account:
                raise Error('Compte introuvable.',404)
            c.execute('UPDATE users SET password=?,must_change_password=1 WHERE id=?',(digest(password),uid))
            self.audit(c,u['id'],None,'Réinitialisation du mot de passe du compte '+account['username'])
            self.revoke(c,uid)
            return {'ok':True}

    def delete_user(self,token,uid):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.admin_user(c,token)
            account=c.execute('SELECT username FROM users WHERE id=?',(uid,)).fetchone()
            if not account:
                raise Error('Compte introuvable.',404)
            if uid==u['id']:
                raise Error('Vous ne pouvez pas supprimer votre propre compte.',409)
            references=[('processes','owner_id'),('members','uid'),('tasks','assignee'),('documents','author'),('comments','author'),('audit','uid'),
                        ('quality_documents','created_by'),('quality_history','actor_id'),('quality_task_links','created_by'),('register_changes','actor_id'),('model_diagrams','created_by'),('model_diagrams','updated_by'),('model_versions','actor_id')]
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_outbox'").fetchone():
                references.append(('mail_outbox','uid'))
            references.extend([('document_events','uid'),('document_operations','uid')])
            if any(uid in [json.loads(r['data'])[role+'_id'] for role in ('writer','verifier','approver')]
                   for r in c.execute('SELECT data FROM document_workflows')):
                raise Error('Ce compte intervient dans un circuit documentaire. Réaffectez ses documents avant de le supprimer.',409)
            if any(c.execute(f'SELECT 1 FROM {table} WHERE {column}=?',(uid,)).fetchone() for table,column in references):
                raise Error('Ce compte possède un historique. Désactivez-le après réaffectation plutôt que de le supprimer.',409)
            c.execute('DELETE FROM users WHERE id=?',(uid,))
            self.audit(c,u['id'],None,'Suppression du compte vierge '+account['username'])
            self.revoke(c,uid)
            return {'ok':True}

    def create_process(self,token,data):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            title,kind,desc=text(data,'title',160),text(data,'kind',40),text(data,'description',2000,required=False)
            if kind not in ('Projet','Processus qualité','Sous-processus'):
                raise Error('Type invalide.')
            extra=validate_space_fields(data,kind)
            owner=number(data.get('owner_id',u['id']))
            if not u['admin'] and owner!=u['id']:
                raise Error('Vous devenez coordinateur des espaces que vous créez. Seule l’administration peut désigner un autre coordinateur.',403)
            if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(owner,)).fetchone():
                raise Error('Coordinateur inconnu.')
            parent=data.get('parent_id') or None
            if parent:
                parent=number(parent)
                self.access(c,u,parent,True)
            if kind=='Sous-processus' and not parent:
                raise Error('Choisissez le processus parent.')
            pid=c.execute('''INSERT INTO processes(title,kind,description,owner_id,parent_id,
                project_type,case_number,project_start,process_family) VALUES(?,?,?,?,?,?,?,?,?)''',
                (title,kind,desc,owner,parent,extra['project_type'],extra['case_number'],extra['project_start'],extra['process_family'])).lastrowid
            c.execute('INSERT INTO members VALUES(?,?)',(pid,owner))
            self.audit(c,u['id'],pid,'Création de l’espace')
            return {'id':pid}

    def update_process(self,token,pid,data):
        if set(data)-({'title','kind','description','owner_id','parent_id'} | SPACE_FIELDS):
            raise Error('Champs d’espace non autorisés.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            old,_=self.access(c,u,pid,True)
            merged={**old,**data}
            title,kind,desc=text(merged,'title',160),text(merged,'kind',40),text(merged,'description',2000,required=False)
            if kind not in ('Projet','Processus qualité','Sous-processus'):
                raise Error('Type invalide.')
            # Une ancienne interface qui omet les nouveaux champs conserve leurs valeurs.
            if kind=='Projet' and old['kind']!='Projet' and 'project_type' not in data:
                merged['project_type']='Interne'
            extra=validate_space_fields(merged,kind)
            owner=number(merged['owner_id'])
            if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(owner,)).fetchone():
                raise Error('Choisissez un coordinateur actif.')
            parent=merged.get('parent_id') or None
            if parent:
                parent=number(parent)
                # Un parent inchangé ne retire pas le droit de modifier son propre espace.
                if parent!=old['parent_id']:
                    self.access(c,u,parent,True)
                seen={pid};cursor=parent
                while cursor:
                    if cursor in seen:
                        raise Error('Ce rattachement crée une boucle.')
                    seen.add(cursor)
                    row=c.execute('SELECT parent_id,archived FROM processes WHERE id=?',(cursor,)).fetchone()
                    if not row or row['archived']:
                        raise Error('Le parent doit être un espace actif.')
                    cursor=row['parent_id']
            if kind=='Sous-processus' and not parent:
                raise Error('Choisissez le processus parent.')
            c.execute('''UPDATE processes SET title=?,kind=?,description=?,owner_id=?,parent_id=?,
                project_type=?,case_number=?,project_start=?,process_family=? WHERE id=?''',
                (title,kind,desc,owner,parent,extra['project_type'],extra['case_number'],extra['project_start'],extra['process_family'],pid))
            c.execute('INSERT OR IGNORE INTO members(pid,uid) VALUES(?,?)',(pid,owner))
            self.audit(c,u['id'],pid,'Modification de l’espace : '+title)
            return {'ok':True,'id':pid}

    def get_branding(self,token):
        with self.connect() as c:
            self.user(c,token)
            row=c.execute('SELECT name,content,version FROM branding WHERE id=1').fetchone()
            return dict(row) if row else dict(name='',content='',version=0)

    def save_branding(self,token,data):
        from branding import decode_logo
        if set(data)-{'name','content','version'}:
            raise Error('Champs de logo non autorisés.')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.admin_user(c,token)
            old=c.execute('SELECT version FROM branding WHERE id=1').fetchone()
            version=old['version'] if old else 0
            if number(data.get('version'))!=version:
                raise Error('Le logo a été modifié par une autre personne. Actualisez avant de recommencer.',409)
            name=text(data,'name',120)
            content=data.get('content')
            decode_logo(content)
            c.execute('INSERT OR REPLACE INTO branding(id,name,content,version) VALUES(1,?,?,?)',(name,content,version+1))
            self.audit(c,u['id'],None,'Modification du logo des exports PDF : '+name)
            return dict(ok=True,name=name,content=content,version=version+1)

    def subtree(self,c,pid):
        return [r[0] for r in c.execute('''WITH RECURSIVE tree(id) AS (
            SELECT id FROM processes WHERE id=? UNION SELECT p.id FROM processes p JOIN tree ON p.parent_id=tree.id)
            SELECT id FROM tree''',(pid,))]

    def archive_process(self,token,pid,data):
        archived=boolean(data.get('archived'))
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            root,manager=self.access(c,u,pid)
            if not manager:
                raise Error('Réservé au coordinateur et à l’administration.',403)
            subtree=self.subtree(c,pid)
            if archived:
                ids=[child for child in subtree if not c.execute('SELECT archived FROM processes WHERE id=?',(child,)).fetchone()[0]]
            else:
                if root['archived'] and root['archive_root'] not in (None,pid):
                    raise Error('Restaurez d’abord l’espace à l’origine de cet archivage.',409)
                ids=[child for child in subtree if c.execute('SELECT 1 FROM processes WHERE id=? AND archived=1 AND archive_root=?',(child,pid)).fetchone()]
                if not ids and root['archived']:
                    ids=[pid]  # Compatibilité avec un ancien archivage sans provenance.
            if not ids:
                return {'ok':True,'archived':archived,'ids':[]}
            for child in ids:
                p,manage=self.access(c,u,child)
                if not manage:
                    raise Error('Un descendant possède un autre coordinateur. Demandez à l’administration de gérer cet archivage.',403)
                if not archived:
                    if p['parent_id'] and p['parent_id'] not in ids and c.execute(
                            'SELECT archived FROM processes WHERE id=?',(p['parent_id'],)).fetchone()[0]:
                        raise Error('Restaurez d’abord le processus parent.',409)
                    if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(p['owner_id'],)).fetchone():
                        raise Error('Réactivez le coordinateur avant de restaurer cet espace.',409)
                    for t in c.execute('SELECT t.*,u.active FROM tasks t JOIN users u ON u.id=t.assignee WHERE t.pid=? AND t.archived=0',(child,)):
                        if not t['active'] and t['status'] not in ('Terminée','Annulée'):
                            raise Error('Réactivez les responsables avant de restaurer cet espace.',409)
                        if t['predecessor'] and c.execute('SELECT archived FROM tasks WHERE id=?',(t['predecessor'],)).fetchone()[0]:
                            raise Error('Restaurez les tâches préalables avant cet espace.',409)
            placeholders=','.join('?' for _ in ids)
            c.execute(f'UPDATE processes SET archived=?,archive_root=? WHERE id IN ({placeholders})',[archived,pid if archived else None,*ids])
            if archived:
                tids=[r[0] for r in c.execute(f'SELECT id FROM tasks WHERE pid IN ({placeholders})',ids)]
                self.cancel_pending(c,tids=tids)
            self.audit(c,u['id'],pid,('Archivage' if archived else 'Restauration')+' de l’espace et de ses descendants : '+root['title'])
            return {'ok':True,'archived':archived,'ids':ids}

    def delete_process(self,token,pid):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            p,manager=self.access(c,u,pid)
            if not manager:
                raise Error('Réservé au coordinateur et à l’administration.',403)
            quality_activity=any(c.execute(f'SELECT 1 FROM {table} WHERE pid=?',(pid,)).fetchone()
                                 for table in ('quality_settings','quality_documents','quality_history','quality_references','register_layout','register_rows','register_changes'))
            if quality_activity or c.execute('SELECT 1 FROM model_diagrams WHERE pid=?',(pid,)).fetchone() or c.execute('SELECT 1 FROM processes WHERE parent_id=?',(pid,)).fetchone() or c.execute(
                    'SELECT 1 FROM tasks WHERE pid=?',(pid,)).fetchone() or c.execute(
                    "SELECT 1 FROM audit WHERE pid=? AND action<>'Création de l’espace'",(pid,)).fetchone():
                raise Error('Cet espace possède des enfants ou une activité. Archivez-le plutôt que de le supprimer.',409)
            # Conserver le journal de création, avec un libellé autonome et sans FK vers l'espace supprimé.
            c.execute("UPDATE audit SET pid=NULL,action=action || ' (espace supprimé : ' || ? || ')' WHERE pid=?",(p['title'],pid))
            c.execute('DELETE FROM members WHERE pid=?',(pid,))
            c.execute('DELETE FROM processes WHERE id=?',(pid,))
            self.audit(c,u['id'],None,'Suppression de l’espace vierge : '+p['title'])
            return {'ok':True}

    def members(self,token,pid,data):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            p,_=self.access(c,u,pid,True)
            if not isinstance(data.get('ids',[]),list):
                raise Error('Une liste de membres est attendue.')
            ids={number(i) for i in data.get('ids',[])}|{p['owner_id']}
            known={r[0] for r in c.execute('SELECT id FROM users WHERE active=1')}
            assigned={r[0] for r in c.execute("SELECT assignee FROM tasks WHERE pid=? AND archived=0 AND status NOT IN ('Terminée','Annulée')",(pid,))}
            if not ids<=known:
                raise Error('Membre inconnu.')
            if not assigned<=ids:
                raise Error('Réaffectez ou annulez les tâches avant de retirer leur responsable.')
            c.execute('DELETE FROM members WHERE pid=?',(pid,))
            c.executemany('INSERT INTO members VALUES(?,?)',[(pid,i) for i in ids])
            self.audit(c,u['id'],pid,'Mise à jour des membres autorisés')
            return {'ok':True}

    def freeze_planning(self, token, pid, data):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user = self.user(c, token)
            process, _ = self.access(c, user, pid, manage=True, write=True)
            if process['kind'] != 'Projet' or process['project_type'] != 'Client':
                raise Error('Le planning initial est réservé aux projets clients.')
            if c.execute('SELECT 1 FROM planning_baselines WHERE pid=?', (pid,)).fetchone():
                raise Error('Le planning initial est déjà enregistré.', 409)
            tasks = {str(row['id']): row['version'] for row in c.execute(
                "SELECT id,version FROM tasks WHERE pid=? AND archived=0 AND status<>'Annulée'", (pid,)
            )}
            proposed = data.get('dates')
            if not isinstance(proposed, dict) or not proposed or set(proposed) - set(tasks):
                raise Error('Sélectionnez les tâches qui figuraient au planning initial.')
            dates = {}
            for tid, fields in proposed.items():
                if not isinstance(fields, dict) or fields.get('version') != tasks[tid]:
                    raise Error('Une tâche a changé. Actualisez avant de figer le planning.', 409)
                try:
                    first, last = date.fromisoformat(fields['start']), date.fromisoformat(fields['end'])
                    if not 2000 <= first.year <= last.year <= 2100 or first > last:
                        raise ValueError()
                except (KeyError, ValueError, TypeError):
                    raise Error('Les dates du planning initial doivent être valides et dans l’ordre.') from None
                dates[tid] = (first.isoformat(), last.isoformat())
            c.execute('INSERT INTO planning_baselines(pid,dates) VALUES(?,?)', (pid,json.dumps(dates)))
            self.audit(c, user['id'], pid, 'Planning initial figé')
            return {'ok': True}

    def save_task(self,token,data,tid=None):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            old=None
            if tid:
                old,manager=self.task_access(c,u,tid,True)
                pid=old['pid']
                if number(data.get('version'))!=old['version']:
                    raise Error('Un collègue a modifié cette tâche. Actualisez avant de réessayer.',409)
                if not manager:
                    if set(data)-{'status','progress','version'}:
                        raise Error('Seuls le statut et l’avancement de votre tâche sont modifiables.',403)
                    data={**old,**data}
            else:
                pid=number(data.get('pid'))
                self.access(c,u,pid,True)
            alert_now=boolean(data['alert_now']) if 'alert_now' in data else False
            if old and alert_now:
                raise Error('« Alerter maintenant » est disponible uniquement à la création de la tâche.')
            title=text(data,'title',200)
            assignee=number(data.get('assignee'))
            if not c.execute('SELECT 1 FROM members m JOIN users u ON u.id=m.uid WHERE m.pid=? AND m.uid=? AND u.active=1',(pid,assignee)).fetchone():
                raise Error('Le responsable doit être membre de cet espace.')
            try:
                start,end=date.fromisoformat(data['start']),date.fromisoformat(data['end'])
            except (KeyError,ValueError,TypeError):
                raise Error('Dates invalides.')
            if start>end or not 2000<=start.year<=end.year<=2100 or (end-start).days>3660:
                raise Error('La fin doit suivre le début ; dates entre 2000 et 2100, durée maximale de 10 ans.')
            progress=number(data.get('progress',0))
            status=data.get('status','À faire')
            if not 0<=progress<=100 or status not in ('À faire','En cours','Bloquée','Terminée','Annulée'):
                raise Error('Statut ou avancement invalide.')
            if status=='Terminée':
                progress=100
            elif progress==100 and status!='Annulée':
                status='Terminée'
            reminder=number(data.get('reminder_days',3))
            if not 0<=reminder<=365:
                raise Error('Délai de rappel : entre 0 et 365 jours.')
            interval=number(data.get('reminder_interval_days',old['reminder_interval_days'] if old else 1))
            if not 1<=interval<=365:
                raise Error('Fréquence des relances : entre 1 et 365 jours.')
            pred=data.get('predecessor') or None
            if pred:
                pred=number(pred)
                seen={tid} if tid else set()
                cursor=pred
                while cursor:
                    if cursor in seen:
                        raise Error('Cette dépendance crée une boucle.')
                    seen.add(cursor)
                    row=c.execute('SELECT pid,end,predecessor,archived FROM tasks WHERE id=?',(cursor,)).fetchone()
                    if not row or row['pid']!=pid or row['archived']:
                        raise Error('La tâche préalable doit appartenir au même espace.')
                    if cursor==pred and start<=date.fromisoformat(row['end']):
                        raise Error('La tâche doit commencer après la fin de sa tâche préalable.')
                    cursor=row['predecessor']
            if tid:
                for row in c.execute('SELECT start,title FROM tasks WHERE predecessor=? AND archived=0',(tid,)):
                    if date.fromisoformat(row['start'])<=end:
                        raise Error('Décalez d’abord la tâche suivante : '+row['title'])
            required=bool(data.get('required_doc'))
            if old:
                for row in c.execute('SELECT data FROM document_workflows'):
                    wf=json.loads(row['data'])
                    if wf.get('task_id')!=tid or not wf.get('delivery'):continue
                    if assignee!=old['assignee']:
                        raise Error('Cette tâche porte un livrable documentaire. Passez le document en support avant de réaffecter la tâche.',409)
                    if status=='Terminée' and wf['stage']!='approved':
                        raise Error('Le livrable documentaire doit être approuvé avant de terminer cette tâche.',409)
            if required and status=='Terminée' and (not tid or not self._available_documents(c,tid)):
                raise Error('Associez le document attendu et renseignez son fichier partagé avant de terminer cette tâche.')
            supplied = ('equipment', 'actors', 'planning_marker')
            planning = {key: (old[key] if old else '') for key in supplied}
            process = c.execute('SELECT kind,project_type FROM processes WHERE id=?', (pid,)).fetchone()
            if process['kind'] == 'Projet' and process['project_type'] == 'Client':
                for key in supplied:
                    if key in data:
                        planning[key] = text(data, key, 200, required=False)
                if planning['planning_marker'] not in ('', 'LDP', 'PA'):
                    raise Error('Choisissez un repère de planning valide.')
            values=(title,str(data.get('description',''))[:5000],assignee,str(start),str(end),status,progress,required,pred,reminder,interval,*planning.values())
            if tid:
                cur=c.execute('''UPDATE tasks SET title=?,description=?,assignee=?,start=?,end=?,status=?,progress=?,required_doc=?,
                    predecessor=?,reminder_days=?,reminder_interval_days=?,equipment=?,actors=?,planning_marker=?,version=version+1 WHERE id=? AND version=?''',(*values,tid,old['version']))
                if not cur.rowcount:
                    raise Error('La tâche a changé ; actualisez.',409)
            else:
                tid=c.execute('''INSERT INTO tasks(title,description,assignee,start,end,status,progress,required_doc,predecessor,reminder_days,reminder_interval_days,equipment,actors,planning_marker,pid)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(*values,pid)).lastrowid
                if alert_now:
                    from task_mail import queue_creation
                    queue_creation(self,c,tid)
            self.audit(c,u['id'],pid,('Modification' if old else 'Création')+' de la tâche : '+title+(' · Alerte initiale demandée' if alert_now else ''))
            return {'id':tid}

    def archive_task(self,token,tid,data):
        archived=boolean(data.get('archived'))
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            t,manager=self.task_access(c,u,tid)
            if not manager:
                raise Error('Réservé au coordinateur et à l’administration.',403)
            p,_=self.access(c,u,t['pid'],write=True)
            if p['archived']:
                raise Error('Restaurez d’abord l’espace parent.',409)
            if archived and c.execute('SELECT 1 FROM tasks WHERE predecessor=? AND archived=0',(tid,)).fetchone():
                raise Error('Archivez ou détachez d’abord les tâches dépendantes.',409)
            if not archived:
                if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(t['assignee'],)).fetchone():
                    raise Error('Réactivez le responsable avant de restaurer la tâche.',409)
                if not c.execute('SELECT 1 FROM members WHERE pid=? AND uid=?',(t['pid'],t['assignee'])).fetchone():
                    raise Error('Ajoutez le responsable aux membres avant de restaurer la tâche.',409)
                if t['predecessor'] and c.execute('SELECT archived FROM tasks WHERE id=?',(t['predecessor'],)).fetchone()[0]:
                    raise Error('Restaurez d’abord la tâche préalable.',409)
            if bool(t['archived'])!=archived:
                c.execute('UPDATE tasks SET archived=?,version=version+1 WHERE id=?',(archived,tid))
                if archived:
                    self.cancel_pending(c,tids=[tid])
                self.audit(c,u['id'],t['pid'],('Archivage' if archived else 'Restauration')+' de la tâche : '+t['title'])
            return {'ok':True,'archived':archived}

    def delete_task(self,token,tid):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            t,manager=self.task_access(c,u,tid)
            if not manager:
                raise Error('Réservé au coordinateur et à l’administration.',403)
            p,_=self.access(c,u,t['pid'])
            if p['archived']:
                raise Error('Restaurez d’abord l’espace parent.',409)
            protected=t['version']!=1 or t['progress']!=0 or t['status']!='À faire'
            protected=protected or any(c.execute(f'SELECT 1 FROM {table} WHERE {column}=?',(tid,)).fetchone()
                                      for table,column in [('documents','tid'),('quality_task_links','tid'),('project_document_task_links','tid'),('comments','tid'),('tasks','predecessor')])
            has_outbox=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_outbox'").fetchone()
            if has_outbox and c.execute('SELECT 1 FROM mail_outbox WHERE tid=? AND attempts>0',(tid,)).fetchone():
                protected=True
            if protected:
                raise Error('Cette tâche possède un historique, une activité ou une dépendance. Archivez-la plutôt que de la supprimer.',409)
            if has_outbox:
                c.execute('DELETE FROM mail_outbox WHERE tid=?',(tid,))
            c.execute('DELETE FROM reminders WHERE tid=?',(tid,))
            c.execute('DELETE FROM tasks WHERE id=?',(tid,))
            self.audit(c,u['id'],t['pid'],'Suppression de la tâche vierge : '+t['title'])
            return {'ok':True}

    def _available_documents(self,c,tid):
        from shared_files import shared_path
        count=c.execute('SELECT COUNT(*) FROM documents WHERE tid=?',(tid,)).fetchone()[0]
        for row in c.execute('SELECT q.location FROM quality_documents q JOIN quality_task_links l ON l.did=q.id WHERE l.tid=?',(tid,)):
            try:
                shared_path(row['location'])
                count+=1
            except Error:
                pass
        return count + self.project_tools.available_task_documents(c, tid)

    def upload(self,token,tid,data):
        name=text(data,'name',180)
        if any(ch in name for ch in '/\\:\x00') or Path(name).suffix.lower() not in {'.pdf','.png','.jpg','.jpeg','.gif','.webp','.txt','.csv','.docx','.xlsx','.pptx','.odt','.ods'}:
            raise Error('Nom ou format de document non autorisé.')
        try:
            raw=base64.b64decode(data.get('content',''),validate=True)
        except (ValueError,TypeError):
            raise Error('Document invalide.')
        if not raw or len(raw)>10*1024*1024:
            raise Error('Le document doit contenir entre 1 octet et 10 Mo.')
        storage=secrets.token_hex(24)+Path(name).suffix.lower()
        path=self.docs/storage
        try:
            with self.connect() as c:
                c.execute('BEGIN IMMEDIATE')
                u=self.user(c,token)
                t,_=self.task_access(c,u,tid,True)
                if c.execute("SELECT 1 FROM document_settings WHERE key='links_only'").fetchone():
                    raise Error('Le dépôt de copies est désactivé. Mettez à jour le client puis associez un document du registre.',409)
                path.write_bytes(raw)
                did=c.execute('INSERT INTO documents(tid,name,storage,size,author,created) VALUES(?,?,?,?,?,?)',(tid,name,storage,len(raw),u['id'],stamp())).lastrowid
                self.audit(c,u['id'],t['pid'],'Ajout du document : '+name)
                return {'id':did}
        except Exception:
            path.unlink(missing_ok=True)
            raise

    def download(self,token,did):
        with self.connect() as c:
            u=self.user(c,token)
            d=c.execute('SELECT * FROM documents WHERE id=?',(did,)).fetchone()
            if not d:
                raise Error('Document introuvable.',404)
            self.task_access(c,u,d['tid'])
            path=(self.docs/d['storage']).resolve()
            if path.parent!=self.docs or not path.is_file():
                raise Error('Fichier indisponible.',404)
            return {'name':d['name'],'content':base64.b64encode(path.read_bytes()).decode()}

    def comment(self,token,tid,data):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.user(c,token)
            t,_=self.task_access(c,u,tid)
            p,_=self.access(c,u,t['pid'],write=True)
            if t['archived'] or p['archived']:
                raise Error('Restaurez la tâche et son espace avant de commenter.',409)
            c.execute('INSERT INTO comments(tid,author,body,created) VALUES(?,?,?,?)',(tid,u['id'],text(data,'body',2000),stamp()))
            self.audit(c,u['id'],t['pid'],'Ajout d’un commentaire')
            return {'ok':True}

    def dashboard(self,token):
        with self.connect() as c:
            u=self.user(c,token)
            tasks=[dict(r) for r in c.execute('''SELECT t.*,p.title AS process_title FROM tasks t JOIN processes p ON p.id=t.pid
              WHERE t.assignee=? AND t.archived=0 AND p.archived=0 AND (p.owner_id=? OR EXISTS(SELECT 1 FROM members m WHERE m.pid=t.pid AND m.uid=?))
              ORDER BY t.end,t.id''',(u['id'],u['id'],u['id']))]
            documents,merged=self.workflow.dashboard(c,u['id'])
            for task in tasks: task['document_actions']=merged.get(task['id'],[])
            return {'user':u,'tasks':tasks,'document_actions':documents}

    def reminders(self,token=None):
        if self.reminder_service:
            return self.reminder_service.generate(token)
        return self.simulate_reminders(token)

    def simulate_reminders(self,token=None,now=None):
        from task_mail import simulation_due
        count=0
        today=(now or datetime.now().astimezone()).date()
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if token is not None and not self.user(c,token)['admin']:
                raise Error('Réservé à l’administration.',403)
            for t in c.execute("SELECT t.*,u.email FROM tasks t JOIN users u ON u.id=t.assignee JOIN processes p ON p.id=t.pid WHERE t.status NOT IN ('Terminée','Annulée') AND t.archived=0 AND p.archived=0 AND u.active=1").fetchall():
                days=(date.fromisoformat(t['end'])-today).days
                if days>t['reminder_days'] or not simulation_due(c,t,str(today)):
                    continue
                label='Retard' if days<0 else 'Échéance aujourd’hui' if days==0 else 'Échéance proche'
                dedup=f"{t['id']}:{t['assignee']}:{t['end']}:{today}"
                subject=f"[SIMULATION] {label} — {t['title']}"
                body=f"Tâche : {t['title']}\nÉchéance : {t['end']}\nAucun mail envoyé."
                cur=c.execute('INSERT OR IGNORE INTO reminders(tid,recipient,subject,body,created,dedup) VALUES(?,?,?,?,?,?)',(t['id'],t['email'],subject,body,stamp(),dedup))
                count+=cur.rowcount
        return {'count':count,'mode':'simulation'}

    def admin(self,token):
        with self.connect() as c:
            if not self.user(c,token)['admin']:
                raise Error('Réservé à l’administration.',403)
            return {'users':[dict(r) for r in c.execute('SELECT id,username,name,email,admin,active,must_change_password,job_title FROM users ORDER BY id')],
                    'mail':self.reminder_service.summary() if self.reminder_service else {'mode':'simulation','ready':True,'sender':'','test_recipient':'','error':''},
                    'deliveries':self.reminder_service.deliveries() if self.reminder_service else [],
                    'reminders':[dict(r) for r in c.execute('SELECT * FROM reminders ORDER BY id DESC LIMIT 200')],
                    'audit':[dict(r) for r in c.execute("SELECT a.action,a.created,COALESCE(u.name,'Système') AS author FROM audit a LEFT JOIN users u ON u.id=a.uid ORDER BY a.id DESC LIMIT 200")]}
