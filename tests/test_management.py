"""Gestion des comptes, archivage et garde-fous métier/API, sans service mail réel."""
import base64
import json
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Store, Error, digest
from transport import Server, Client
from reminder_service import ReminderService, PENDING, CANCELED, ACCEPTED
from mailer import MailConfig


class ManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory()
        Store(cls.template.name, demo=True)

    @classmethod
    def tearDownClass(cls):
        cls.template.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        shutil.copytree(self.template.name, self.tmp.name, dirs_exist_ok=True)
        self.s = Store(self.tmp.name)
        self.admin = self.s.login({'username': 'admin', 'password': 'Demo-2026!'})['token']
        self.service = None

    def tearDown(self):
        if self.service:
            self.service.close()
        self.tmp.cleanup()

    def error(self, code, fn):
        with self.assertRaises(Error) as cm:
            fn()
        self.assertEqual(cm.exception.status, code, str(cm.exception))

    def account(self, **changes):
        data = dict(username='nouveau', name='Nouveau', email='nouveau@example.invalid', password='Provisoire-2026!', admin=False)
        data.update(changes)
        return self.s.create_user(self.admin, data)['id']

    def login(self, name='alice', password='Demo-2026!'):
        return self.s.login(dict(username=name, password=password))['token']

    def task(self, **changes):
        today = date.today()
        data = dict(pid=1, title='Nouvelle tâche', description='', assignee=3, start=str(today), end=str(today),
                    status='À faire', progress=0, required_doc=False, predecessor=None, reminder_days=3)
        data.update(changes)
        return self.s.save_task(self.admin, data)['id']

    def process(self, **changes):
        data = dict(title='Nouvel espace', kind='Projet', description='Description', owner_id=2, parent_id=None)
        data.update(changes)
        return self.s.create_process(self.admin, data)['id']

    def mail_service(self):
        class FakeMailer:
            sent = []
            def send(self, *args):
                self.sent.append(args)
        cfg = MailConfig(mode='live', tenant='00000000-0000-0000-0000-000000000001',
                         client='00000000-0000-0000-0000-000000000002', sender='sender@example.invalid', secret='test', hour=0)
        self.service = ReminderService(self.s, cfg, FakeMailer())
        return self.service

    def test_additive_migration_preserves_existing_password_and_account(self):
        with tempfile.TemporaryDirectory() as folder:
            db = sqlite3.connect(Path(folder) / 'tech_process.sqlite3')
            hashed = digest('Ancien-compte-2026!')
            db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE COLLATE NOCASE,name TEXT NOT NULL,email TEXT NOT NULL,password TEXT NOT NULL,admin INTEGER NOT NULL DEFAULT 0)')
            db.execute('INSERT INTO users VALUES(1,?,?,?,?,1)', ('ancien','Ancien','ancien@example.invalid',hashed))
            db.commit(); db.close()
            migrated = Store(folder)
            user = migrated.login(dict(username='ancien',password='Ancien-compte-2026!'))['user']
            self.assertEqual((user['active'],user['must_change_password']), (1,0))
            with migrated.connect() as c:
                self.assertEqual(c.execute('SELECT password FROM users').fetchone()[0], hashed)
                self.assertIn('archived', {r['name'] for r in c.execute('PRAGMA table_info(tasks)')})

    def test_provisional_password_restricts_api_until_changed(self):
        uid = self.account()
        login = self.s.login(dict(username='nouveau',password='Provisoire-2026!'))
        token = login['token']
        self.assertEqual(login['user']['must_change_password'], 1)
        self.error(428, lambda: self.s.detail(token,1))
        self.error(428, lambda: self.s.admin(token))
        self.error(403, lambda: self.s.change_password(token,dict(old_password='mauvais',password='Personnel-2026!')))
        changed = self.s.change_password(token,dict(old_password='Provisoire-2026!',password='Personnel-2026!'))
        self.assertEqual(changed['user']['id'], uid)
        self.assertFalse(changed['user']['must_change_password'])
        self.s.dashboard(token)
        self.error(401, lambda: self.login('nouveau','Provisoire-2026!'))
        self.login('nouveau','Personnel-2026!')

    def test_change_revokes_other_sessions_and_reset_forces_change(self):
        a,b = self.login(),self.login()
        self.s.change_password(a,dict(old_password='Demo-2026!',password='Nouveau-personnel-2026!'))
        self.s.detail(a,1)
        self.error(401, lambda:self.s.detail(b,1))
        self.s.reset_password(self.admin,2,{'password':'Temporaire-reset-2026!'})
        self.error(401, lambda:self.s.detail(a,1))
        token = self.login('alice','Temporaire-reset-2026!')
        self.error(428, lambda:self.s.dashboard(token))
        self.error(400, lambda:self.s.reset_password(self.admin,2,{'password':'court'}))
        self.error(403, lambda:self.s.reset_password(self.login('bruno'),2,{'password':'Temporaire-reset-2026!'}))

    def test_account_edit_uniqueness_roles_and_self_protection(self):
        self.error(409, lambda:self.s.save_user(self.admin,1,{'active':False}))
        self.error(409, lambda:self.s.save_user(self.admin,1,{'admin':False}))
        self.error(409, lambda:self.s.delete_user(self.admin,1))
        self.error(400, lambda:self.s.save_user(self.admin,2,{'username':'BRUNO'}))
        self.error(400, lambda:self.s.save_user(self.admin,2,{'active':'false'}))
        self.error(403, lambda:self.s.save_user(self.login(),3,{'name':'Interdit'}))
        token = self.login()
        edited = self.s.save_user(self.admin,2,{'name':'Alice renommée','email':'alice2@example.invalid'})
        self.assertEqual(edited['user']['name'], 'Alice renommée')
        self.s.detail(token,1)
        self.s.save_user(self.admin,2,{'username':'alice2','admin':True})
        self.error(401, lambda:self.s.detail(token,1))
        self.s.save_user(self.admin,1,{'admin':False})
        self.error(403, lambda:self.s.admin(self.login('admin')))
        self.error(409, lambda:self.s.save_user(self.login('alice2'),2,{'admin':False}))

    def test_concurrent_demotions_keep_one_active_administrator(self):
        uid = self.account(admin=True)
        second = self.login('nouveau','Provisoire-2026!')
        self.s.change_password(second,dict(old_password='Provisoire-2026!',password='Personnel-admin-2026!'))
        barrier = threading.Barrier(2)
        results = []
        def demote(token, target):
            barrier.wait(timeout=3)
            try:
                self.s.save_user(token,target,{'admin':False})
                results.append('ok')
            except Error as exc:
                results.append(exc.status)
        threads=[threading.Thread(target=demote,args=(self.admin,1)),threading.Thread(target=demote,args=(second,uid))]
        for t in threads:t.start()
        for t in threads:t.join(timeout=5)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertCountEqual(results,['ok',409])
        with self.s.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM users WHERE active=1 AND admin=1').fetchone()[0],1)

    def test_deactivation_requires_reassignment_then_preserves_history(self):
        token = self.login('claire')
        self.error(409, lambda:self.s.save_user(self.admin,4,{'active':False}))
        self.s.archive_process(self.admin,4,{'archived':True})
        self.s.save_user(self.admin,4,{'active':False})
        self.error(401, lambda:self.s.dashboard(token))
        self.error(401, lambda:self.login('claire'))
        self.assertNotIn(4,{r['id'] for r in self.s.directory(self.admin)})
        self.assertFalse(next(r for r in self.s.admin(self.admin)['users'] if r['id']==4)['active'])
        self.error(409, lambda:self.s.archive_process(self.admin,4,{'archived':False}))
        self.error(409, lambda:self.s.delete_user(self.admin,4))
        self.s.save_user(self.admin,4,{'active':True})
        self.s.archive_process(self.admin,4,{'archived':False})

    def test_delete_only_reference_free_account(self):
        uid = self.account()
        self.s.delete_user(self.admin,uid)
        self.assertNotIn(uid,{r['id'] for r in self.s.admin(self.admin)['users']})
        self.error(404, lambda:self.s.delete_user(self.admin,uid))
        self.error(409, lambda:self.s.delete_user(self.admin,2))

    def test_process_update_ownership_parent_cycles_and_permissions(self):
        alice = self.login()
        pid = self.process()
        self.error(403, lambda:self.s.update_process(self.login('bruno'),pid,{'title':'Non'}))
        self.s.update_process(alice,pid,{'title':'Nouveau titre','owner_id':3})
        detail = self.s.detail(self.admin,pid)
        self.assertEqual(detail['process']['owner_id'],3)
        self.assertIn(3,{r['id'] for r in detail['members']})
        self.error(400, lambda:self.s.update_process(self.admin,2,{'parent_id':3}))
        self.error(400, lambda:self.s.update_process(self.admin,pid,{'kind':'Sous-processus','parent_id':None}))
        self.error(403, lambda:self.s.update_process(self.login('bruno'),pid,{'parent_id':4}))
        self.s.archive_process(self.admin,4,{'archived':True})
        self.error(409, lambda:self.s.update_process(self.admin,pid,{'parent_id':4}))

    def test_archive_subtree_preserves_prior_independent_archive(self):
        grandchild = self.process(parent_id=3)
        self.s.archive_process(self.admin,3,{'archived':True})
        self.s.archive_process(self.admin,2,{'archived':True})
        self.error(401, lambda:self.s.cards(True))
        self.assertNotIn(2,{r['id'] for r in self.s.cards()})
        self.assertTrue(next(r for r in self.s.cards(True,self.admin) if r['id']==2)['archived'])
        archived = self.s.detail(self.admin,2,True)
        self.assertFalse(archived['manager']); self.assertTrue(archived['can_manage'])
        self.error(409, lambda:self.s.archive_process(self.admin,3,{'archived':False}))
        self.s.archive_process(self.admin,2,{'archived':False})
        self.assertFalse(self.s.detail(self.admin,2)['process']['archived'])
        self.assertTrue(self.s.detail(self.admin,3)['process']['archived'])
        self.assertTrue(self.s.detail(self.admin,grandchild)['process']['archived'])
        self.s.archive_process(self.admin,3,{'archived':False})
        self.assertFalse(self.s.detail(self.admin,grandchild)['process']['archived'])

    def test_cascade_requires_management_of_affected_descendants(self):
        self.error(403, lambda:self.s.archive_process(self.login(),2,{'archived':True}))
        self.assertFalse(self.s.detail(self.admin,2)['process']['archived'])
        self.s.archive_process(self.admin,3,{'archived':True})
        self.s.archive_process(self.login(),2,{'archived':True})

    def test_task_archive_hides_planning_dashboard_documents_and_blocks_edits(self):
        tid = self.task()
        self.s.upload(self.admin,tid,dict(name='preuve.txt',content=base64.b64encode(b'preuve').decode()))
        self.s.comment(self.admin,tid,{'body':'Historique'})
        self.error(403, lambda:self.s.archive_task(self.login('bruno'),tid,{'archived':True}))
        self.s.archive_task(self.admin,tid,{'archived':True})
        detail = self.s.detail(self.admin,1)
        self.assertNotIn(tid,{t['id'] for t in detail['tasks']})
        self.assertNotIn(tid,{d['tid'] for d in detail['documents']})
        self.assertNotIn(tid,{t['id'] for t in self.s.dashboard(self.login('bruno'))['tasks']})
        historical = self.s.detail(self.admin,1,True)
        self.assertTrue(next(t for t in historical['tasks'] if t['id']==tid)['archived'])
        self.assertIn(tid,{d['tid'] for d in historical['documents']})
        self.error(409, lambda:self.s.comment(self.admin,tid,{'body':'Non'}))
        self.error(409, lambda:self.s.save_task(self.admin,dict(version=2),tid))
        self.s.archive_task(self.admin,tid,{'archived':False})
        self.assertIn(tid,{t['id'] for t in self.s.detail(self.admin,1)['tasks']})

    def test_dependencies_and_parent_must_be_active_for_restore(self):
        first = self.task()
        second = self.task(start=str(date.today()+timedelta(days=1)),end=str(date.today()+timedelta(days=1)),predecessor=first)
        self.error(409, lambda:self.s.archive_task(self.admin,first,{'archived':True}))
        self.s.archive_task(self.admin,second,{'archived':True})
        self.s.archive_task(self.admin,first,{'archived':True})
        self.error(409, lambda:self.s.archive_task(self.admin,second,{'archived':False}))
        self.s.archive_process(self.admin,1,{'archived':True})
        self.error(409, lambda:self.s.archive_task(self.admin,first,{'archived':False}))
        self.s.archive_process(self.admin,1,{'archived':False})
        self.s.archive_task(self.admin,first,{'archived':False})
        self.s.archive_task(self.admin,second,{'archived':False})

    def test_hard_deletion_only_virgin_tasks_and_processes_preserves_audit(self):
        tid = self.task()
        self.s.simulate_reminders(self.admin)
        self.s.delete_task(self.admin,tid)
        self.assertNotIn(tid,{t['id'] for t in self.s.detail(self.admin,1,True)['tasks']})
        tid = self.task()
        self.s.comment(self.admin,tid,{'body':'Activité'})
        self.error(409, lambda:self.s.delete_task(self.admin,tid))
        tid2 = self.task()
        self.s.save_task(self.login('bruno'),{'version':1,'status':'En cours','progress':0},tid2)
        self.error(409, lambda:self.s.delete_task(self.admin,tid2))
        pid = self.process()
        self.s.delete_process(self.admin,pid)
        with self.s.connect() as c:
            self.assertTrue(c.execute("SELECT 1 FROM audit WHERE pid IS NULL AND action LIKE '%espace supprimé%'").fetchone())
        self.error(409, lambda:self.s.delete_process(self.admin,1))
        changed = self.process()
        self.s.update_process(self.admin,changed,{'title':'Modifié'})
        self.error(409, lambda:self.s.delete_process(self.admin,changed))

    def test_archive_cancels_pending_and_worker_excludes_archive_and_inactive(self):
        tid = self.task()
        worker = self.mail_service()
        now = datetime.now().astimezone().replace(hour=12)
        worker.generate(now=now)
        self.assertEqual(next(r for r in worker.deliveries() if r['tid']==tid)['status'],PENDING)
        self.s.archive_task(self.admin,tid,{'archived':True})
        self.assertEqual(next(r for r in worker.deliveries() if r['tid']==tid)['status'],CANCELED)
        # Vérifie la défense du worker même si un compte change hors API entre génération/envoi.
        with self.s.connect() as c:
            c.execute('UPDATE users SET active=0 WHERE id=3')
        worker.dispatch(now=now)
        self.assertTrue(all(r['status']!=ACCEPTED for r in worker.deliveries() if r['uid']==3))
        before = len(worker.deliveries())
        worker.generate(now=now)
        self.assertEqual(len(worker.deliveries()),before)
        self.s.simulate_reminders(self.admin)
        with self.s.connect() as c:
            self.assertFalse(c.execute('SELECT 1 FROM reminders WHERE tid=?',(tid,)).fetchone())

    def test_api_management_routes_and_provisional_session(self):
        server = Server(('127.0.0.1',0),self.s)
        thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            client = Client(f'http://127.0.0.1:{server.server_port}')
            client.login('admin','Demo-2026!')
            uid = client.request('/users',dict(username='route',name='Route',email='route@example.invalid',password='Route-temp-2026!'))['id']
            client.request(f'/users/{uid}',{'name':'Route modifiée'})
            client.request(f'/users/{uid}/reset-password',{'password':'Route-reset-2026!'})
            provisional = Client(client.address)
            provisional.login('route','Route-reset-2026!')
            self.error(428, lambda:provisional.request('/dashboard'))
            provisional.request('/change-password',dict(old_password='Route-reset-2026!',password='Route-perso-2026!'))
            provisional.request('/dashboard')
            # Compte sans participation métier, mais changement de mot de passe audité : désactivation requise.
            self.error(409,lambda:client.request(f'/users/{uid}/delete',{}))
            client.request(f'/users/{uid}',{'active':False})
            pid = client.request('/processes',dict(title='API',kind='Projet',description='API',owner_id=2))['id']
            client.request(f'/processes/{pid}',{'title':'API modifiée'})
            client.request(f'/processes/{pid}/archive',{'archived':True})
            self.assertTrue(next(p for p in client.request('/cards?archived=1') if p['id']==pid)['archived'])
            self.assertFalse(client.request(f'/processes/{pid}?archived=1')['manager'])
            client.request(f'/processes/{pid}/archive',{'archived':False})
            self.error(409,lambda:client.request(f'/processes/{pid}/delete',{}))
            tid = self.task()
            client.request(f'/tasks/{tid}/archive',{'archived':True})
            client.request(f'/tasks/{tid}/archive',{'archived':False})
            self.error(409,lambda:client.request(f'/tasks/{tid}/delete',{}))
            virgin = self.task()
            client.request(f'/tasks/{virgin}/delete',{})
            self.error(400,lambda:client.request('/cards?archived=false'))
        finally:
            server.shutdown(); server.server_close()


if __name__=='__main__':
    unittest.main()
