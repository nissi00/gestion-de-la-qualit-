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


class Error(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + '$' + hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 250000).hex()


def text(data, key, limit=500):
    value = data.get(key, '')
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Error(f'Le champ « {key} » est obligatoire (maximum {limit} caractères).')
    return value.strip()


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
            ''')
        if demo:
            self.seed()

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
        with self.lock:
            self.failures[key]=[t for t in self.failures.get(key,[]) if moment-t<300]
            if len(self.failures[key])>=8:
                raise Error('Trop de tentatives. Réessayez dans quelques minutes.',429)
        with self.connect() as c:
            u=c.execute('SELECT * FROM users WHERE username=?',(username,)).fetchone()
        if not u or not hmac.compare_digest(digest(password,u['password'].split('$')[0]),u['password']):
            with self.lock:
                self.failures.setdefault(key,[]).append(moment)
            raise Error('Identifiant ou mot de passe incorrect.',401)
        token=secrets.token_urlsafe(36)
        with self.lock:
            self.failures.pop(key,None)
            self.sessions={k:v for k,v in self.sessions.items() if v[1]>moment}
            self.sessions[token]=(u['id'],moment+43200)
        return {'token':token,'user':{k:u[k] for k in ('id','username','name','email','admin')}}

    def user(self,c,token):
        with self.lock:
            session=self.sessions.get(token)
        if not session or session[1]<=time.monotonic():
            raise Error('Connectez-vous pour accéder aux détails.',401)
        u=c.execute('SELECT id,username,name,email,admin FROM users WHERE id=?',(session[0],)).fetchone()
        if not u:
            raise Error('Session invalide.',401)
        return dict(u)

    def access(self,c,u,pid,manage=False):
        p=c.execute('SELECT * FROM processes WHERE id=?',(pid,)).fetchone()
        if not p:
            raise Error('Espace introuvable.',404)
        manager=bool(u['admin'] or p['owner_id']==u['id'])
        member=c.execute('SELECT 1 FROM members WHERE pid=? AND uid=?',(pid,u['id'])).fetchone()
        if not manager and (manage or not member):
            raise Error('Vous n’êtes pas autorisé à accéder à cet espace ou à effectuer cette action.',403)
        return dict(p),manager

    def task_access(self,c,u,tid,edit=False):
        t=c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
        if not t:
            raise Error('Tâche introuvable.',404)
        _,manager=self.access(c,u,t['pid'])
        if edit and not manager and t['assignee']!=u['id']:
            raise Error('Vous pouvez modifier uniquement vos propres tâches.',403)
        return dict(t),manager

    def cards(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute('''SELECT p.id,p.title,p.kind,p.description,p.parent_id,u.name AS owner_name
                    FROM processes p JOIN users u ON u.id=p.owner_id ORDER BY p.id''')]

    def detail(self,token,pid):
        with self.connect() as c:
            u=self.user(c,token)
            p,manager=self.access(c,u,pid)
            members=[dict(r) for r in c.execute('SELECT u.id,u.name,u.email FROM members m JOIN users u ON u.id=m.uid WHERE m.pid=? ORDER BY u.name',(pid,))]
            tasks=[dict(r) for r in c.execute('''SELECT t.*,u.name AS assignee_name,(SELECT COUNT(*) FROM documents d WHERE d.tid=t.id) AS doc_count
                    FROM tasks t JOIN users u ON u.id=t.assignee WHERE t.pid=? ORDER BY t.start,t.id''',(pid,))]
            docs=[dict(r) for r in c.execute('''SELECT d.id,d.tid,d.name,d.size,d.created,u.name AS author,t.title AS task_title FROM documents d
                    JOIN users u ON u.id=d.author JOIN tasks t ON t.id=d.tid WHERE t.pid=? ORDER BY d.id DESC''',(pid,))]
            comments=[dict(r) for r in c.execute('''SELECT co.*,u.name AS author_name FROM comments co JOIN users u ON u.id=co.author
                    JOIN tasks t ON t.id=co.tid WHERE t.pid=? ORDER BY co.id DESC''',(pid,))]
            audit=[dict(r) for r in c.execute('''SELECT a.action,a.created,COALESCE(u.name,'Système') AS author FROM audit a LEFT JOIN users u ON u.id=a.uid
                    WHERE a.pid=? ORDER BY a.id DESC LIMIT 100''',(pid,))]
            return dict(process=p,manager=manager,members=members,tasks=tasks,documents=docs,comments=comments,audit=audit)

    def directory(self,token):
        with self.connect() as c:
            u=self.user(c,token)
            if not u['admin'] and not c.execute('SELECT 1 FROM processes WHERE owner_id=?',(u['id'],)).fetchone():
                raise Error('Réservé aux coordinateurs et à l’administration.',403)
            return [dict(r) for r in c.execute('SELECT id,username,name,email,admin FROM users ORDER BY name')]

    def create_user(self,token,data):
        with self.connect() as c:
            u=self.user(c,token)
            if not u['admin']:
                raise Error('Réservé à l’administration.',403)
            username,name,email,password=text(data,'username',80),text(data,'name',120),text(data,'email',254),text(data,'password',1024)
            if len(password)<12 or '@' not in email or any(ch.isspace() for ch in email):
                raise Error('Adresse mail valide et mot de passe de 12 caractères minimum requis.')
            try:
                uid=c.execute('INSERT INTO users(username,name,email,password,admin) VALUES(?,?,?,?,?)',(username,name,email,digest(password),bool(data.get('admin')))).lastrowid
            except sqlite3.IntegrityError:
                raise Error('Cet identifiant existe déjà.')
            self.audit(c,u['id'],None,'Création du compte '+username)
            return {'id':uid}

    def update_email(self,token,uid,data):
        with self.connect() as c:
            u=self.user(c,token)
            if not u['admin']:
                raise Error('Réservé à l’administration.',403)
            try:
                address=validate_email(text(data,'email',254))
            except ValueError:
                raise Error('Adresse mail invalide.')
            account=c.execute('SELECT username FROM users WHERE id=?',(uid,)).fetchone()
            if not account:
                raise Error('Compte introuvable.',404)
            c.execute('UPDATE users SET email=? WHERE id=?',(address,uid))
            self.audit(c,u['id'],None,'Modification de l’adresse mail du compte '+account['username'])
            return {'ok':True}

    def create_process(self,token,data):
        with self.connect() as c:
            u=self.user(c,token)
            if not u['admin']:
                raise Error('La création d’un espace est réservée à l’administration.',403)
            title,kind,desc=text(data,'title',160),text(data,'kind',40),text(data,'description',2000)
            if kind not in ('Projet','Processus qualité','Sous-processus'):
                raise Error('Type invalide.')
            owner=number(data.get('owner_id'))
            if not c.execute('SELECT 1 FROM users WHERE id=?',(owner,)).fetchone():
                raise Error('Coordinateur inconnu.')
            parent=data.get('parent_id') or None
            if parent:
                parent=number(parent)
                self.access(c,u,parent)
            if kind=='Sous-processus' and not parent:
                raise Error('Choisissez le processus parent.')
            pid=c.execute('INSERT INTO processes(title,kind,description,owner_id,parent_id) VALUES(?,?,?,?,?)',(title,kind,desc,owner,parent)).lastrowid
            c.execute('INSERT INTO members VALUES(?,?)',(pid,owner))
            self.audit(c,u['id'],pid,'Création de l’espace')
            return {'id':pid}

    def members(self,token,pid,data):
        with self.connect() as c:
            u=self.user(c,token)
            p,_=self.access(c,u,pid,True)
            ids={number(i) for i in data.get('ids',[])}|{p['owner_id']}
            known={r[0] for r in c.execute('SELECT id FROM users')}
            assigned={r[0] for r in c.execute("SELECT assignee FROM tasks WHERE pid=? AND status!='Annulée'",(pid,))}
            if not ids<=known:
                raise Error('Membre inconnu.')
            if not assigned<=ids:
                raise Error('Réaffectez ou annulez les tâches avant de retirer leur responsable.')
            c.execute('DELETE FROM members WHERE pid=?',(pid,))
            c.executemany('INSERT INTO members VALUES(?,?)',[(pid,i) for i in ids])
            self.audit(c,u['id'],pid,'Mise à jour des membres autorisés')
            return {'ok':True}

    def save_task(self,token,data,tid=None):
        with self.connect() as c:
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
            title=text(data,'title',200)
            assignee=number(data.get('assignee'))
            if not c.execute('SELECT 1 FROM members WHERE pid=? AND uid=?',(pid,assignee)).fetchone():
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
            pred=data.get('predecessor') or None
            if pred:
                pred=number(pred)
                seen={tid} if tid else set()
                cursor=pred
                while cursor:
                    if cursor in seen:
                        raise Error('Cette dépendance crée une boucle.')
                    seen.add(cursor)
                    row=c.execute('SELECT pid,end,predecessor FROM tasks WHERE id=?',(cursor,)).fetchone()
                    if not row or row['pid']!=pid:
                        raise Error('La tâche préalable doit appartenir au même espace.')
                    if cursor==pred and start<=date.fromisoformat(row['end']):
                        raise Error('La tâche doit commencer après la fin de sa tâche préalable.')
                    cursor=row['predecessor']
            if tid:
                for row in c.execute('SELECT start,title FROM tasks WHERE predecessor=?',(tid,)):
                    if date.fromisoformat(row['start'])<=end:
                        raise Error('Décalez d’abord la tâche suivante : '+row['title'])
            required=bool(data.get('required_doc'))
            if required and status=='Terminée' and (not tid or not c.execute('SELECT 1 FROM documents WHERE tid=?',(tid,)).fetchone()):
                raise Error('Ajoutez le document attendu avant de terminer cette tâche.')
            values=(title,str(data.get('description',''))[:5000],assignee,str(start),str(end),status,progress,required,pred,reminder)
            if tid:
                cur=c.execute('''UPDATE tasks SET title=?,description=?,assignee=?,start=?,end=?,status=?,progress=?,required_doc=?,
                    predecessor=?,reminder_days=?,version=version+1 WHERE id=? AND version=?''',(*values,tid,old['version']))
                if not cur.rowcount:
                    raise Error('La tâche a changé ; actualisez.',409)
            else:
                tid=c.execute('''INSERT INTO tasks(title,description,assignee,start,end,status,progress,required_doc,predecessor,reminder_days,pid)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)''',(*values,pid)).lastrowid
            self.audit(c,u['id'],pid,('Modification' if old else 'Création')+' de la tâche : '+title)
            return {'id':tid}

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
                u=self.user(c,token)
                t,_=self.task_access(c,u,tid,True)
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
            u=self.user(c,token)
            t,_=self.task_access(c,u,tid)
            c.execute('INSERT INTO comments(tid,author,body,created) VALUES(?,?,?,?)',(tid,u['id'],text(data,'body',2000),stamp()))
            self.audit(c,u['id'],t['pid'],'Ajout d’un commentaire')
            return {'ok':True}

    def dashboard(self,token):
        with self.connect() as c:
            u=self.user(c,token)
            tasks=[dict(r) for r in c.execute('''SELECT t.*,p.title AS process_title FROM tasks t JOIN processes p ON p.id=t.pid
              WHERE t.assignee=? AND (p.owner_id=? OR EXISTS(SELECT 1 FROM members m WHERE m.pid=t.pid AND m.uid=?))
              ORDER BY t.end,t.id''',(u['id'],u['id'],u['id']))]
            return {'user':u,'tasks':tasks}

    def reminders(self,token=None):
        if self.reminder_service:
            return self.reminder_service.generate(token)
        return self.simulate_reminders(token)

    def simulate_reminders(self,token=None):
        count=0
        today=date.today()
        with self.connect() as c:
            if token is not None and not self.user(c,token)['admin']:
                raise Error('Réservé à l’administration.',403)
            for t in c.execute("SELECT t.*,u.email FROM tasks t JOIN users u ON u.id=t.assignee WHERE t.status NOT IN ('Terminée','Annulée')").fetchall():
                days=(date.fromisoformat(t['end'])-today).days
                if days>t['reminder_days']:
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
            return {'users':[dict(r) for r in c.execute('SELECT id,username,name,email,admin FROM users ORDER BY id')],
                    'mail':self.reminder_service.summary() if self.reminder_service else {'mode':'simulation','ready':True,'sender':'','test_recipient':'','error':''},
                    'deliveries':self.reminder_service.deliveries() if self.reminder_service else [],
                    'reminders':[dict(r) for r in c.execute('SELECT * FROM reminders ORDER BY id DESC LIMIT 200')],
                    'audit':[dict(r) for r in c.execute("SELECT a.action,a.created,COALESCE(u.name,'Système') AS author FROM audit a LEFT JOIN users u ON u.id=a.uid ORDER BY a.id DESC LIMIT 200")]}
