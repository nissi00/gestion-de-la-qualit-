import base64
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import date,timedelta
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error
from transport import Server,Client
from backup import backup


class BusinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template=tempfile.TemporaryDirectory();cls.source=Store(cls.template.name,demo=True)

    @classmethod
    def tearDownClass(cls):cls.template.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();shutil.copytree(self.template.name,self.tmp.name,dirs_exist_ok=True);self.s=Store(self.tmp.name)
        for name in ('admin','alice','bruno','claire'):
            setattr(self,name,self.s.login(dict(username=name,password='Demo-2026!'))['token'])

    def tearDown(self):self.tmp.cleanup()

    def error(self,code,fn):
        with self.assertRaises(Error) as cm:fn()
        self.assertEqual(cm.exception.status,code)

    def new(self,**changes):
        start=date.today()+timedelta(days=20)
        data=dict(pid=1,title='Test',description='Consigne',assignee=3,start=str(start),end=str(start+timedelta(days=2)),status='À faire',progress=0,required_doc=False,predecessor=None,reminder_days=3)
        data.update(changes);return self.s.save_task(self.alice,data)['id']

    def task(self,tid):
        with self.s.connect() as c:return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())

    def test_public_cards_only(self):
        cards=self.s.cards();self.assertEqual(len(cards),4)
        self.assertEqual(set(cards[0]),{'id','title','kind','description','parent_id','owner_name','archived','process_family'})
        self.error(401,lambda:self.s.detail('',1))

    def test_permissions_and_independent_children(self):
        self.s.detail(self.alice,1);self.assertFalse(self.s.detail(self.alice,4)['can_write']);self.assertFalse(self.s.detail(self.claire,1)['can_write'])
        self.s.detail(self.claire,4);self.s.detail(self.admin,4)
        self.s.members(self.admin,3,{'ids':[2,3,4]});self.s.detail(self.claire,3);self.assertFalse(self.s.detail(self.claire,2)['can_write'])

    def test_password_hash_and_login_throttle(self):
        for _ in range(8):self.error(401,lambda:self.s.login(dict(username='unknown',password='bad'),'test'))
        self.error(429,lambda:self.s.login(dict(username='unknown',password='bad'),'test'))
        with self.s.connect() as c:self.assertNotIn('Demo-2026!',c.execute('SELECT password FROM users LIMIT 1').fetchone()[0])

    def test_collaborator_changes_only_own_progress(self):
        tid=self.new();self.s.save_task(self.bruno,dict(version=1,status='En cours',progress=45),tid)
        self.assertEqual(self.task(tid)['progress'],45)
        self.error(403,lambda:self.s.save_task(self.bruno,dict(version=2,title='Interdit'),tid))
        self.error(403,lambda:self.s.save_task(self.bruno,dict(version=1,status='En cours',progress=45),3))
        self.error(403,lambda:self.s.save_task(self.bruno,{'pid':1}))

    def test_stale_version_rejected(self):
        tid=self.new();self.s.save_task(self.bruno,dict(version=1,status='En cours',progress=15),tid)
        self.error(409,lambda:self.s.save_task(self.bruno,dict(version=1,status='En cours',progress=80),tid))
        self.assertEqual(self.task(tid)['progress'],15)

    def test_dates_dependencies_and_cycle(self):
        self.error(400,lambda:self.new(start='2026-12-10',end='2026-12-01'))
        first=self.new();second=self.new(start=str(date.today()+timedelta(days=23)),end=str(date.today()+timedelta(days=25)),predecessor=first)
        data=self.task(first);data['predecessor']=second;self.error(400,lambda:self.s.save_task(self.alice,data,first))
        self.error(400,lambda:self.new(predecessor=10));self.error(400,lambda:self.new(predecessor=first))

    def test_document_permissions_and_required_proof(self):
        tid=self.new(required_doc=True)
        self.error(400,lambda:self.s.save_task(self.bruno,dict(version=1,status='Terminée',progress=100),tid))
        data=dict(name='preuve.txt',content=base64.b64encode(b'preuve').decode())
        self.error(403,lambda:self.s.upload(self.claire,tid,data))
        did=self.s.upload(self.bruno,tid,data)['id'];self.assertEqual(base64.b64decode(self.s.download(self.claire,did)['content']),b'preuve')
        self.assertEqual(base64.b64decode(self.s.download(self.alice,did)['content']),b'preuve')
        self.s.save_task(self.bruno,dict(version=1,status='Terminée',progress=100),tid)
        self.assertEqual(self.task(tid)['status'],'Terminée')
        self.error(400,lambda:self.s.upload(self.bruno,tid,{**data,'name':'../bad.txt'}))
        self.error(400,lambda:self.s.upload(self.bruno,tid,{**data,'name':'bad.exe'}))

    def test_membership_and_assignment(self):
        self.error(400,lambda:self.new(assignee=4));self.error(400,lambda:self.s.members(self.alice,1,{'ids':[2]}))
        self.error(403,lambda:self.s.members(self.bruno,1,{'ids':[2,3]}))

    def test_comments_and_dashboard(self):
        self.s.comment(self.bruno,1,{'body':'Vérifié'});self.assertEqual(self.s.detail(self.alice,1)['comments'][0]['body'],'Vérifié')
        self.error(403,lambda:self.s.comment(self.claire,1,{'body':'Interdit'}))
        tasks=self.s.dashboard(self.bruno)['tasks'];self.assertTrue(tasks);self.assertTrue(all(t['assignee']==3 for t in tasks))

    def test_admin_account_and_space(self):
        payload=dict(username='test',name='Test',email='test@example.invalid',password='Mot-de-passe-2026')
        self.error(403,lambda:self.s.create_user(self.alice,payload));uid=self.s.create_user(self.admin,payload)['id'];self.error(400,lambda:self.s.create_user(self.admin,payload))
        pid=self.s.create_process(self.admin,dict(title='Test',kind='Projet',description='Public',owner_id=uid))['id']
        token=self.s.login(dict(username='test',password=payload['password']))['token']
        self.error(428,lambda:self.s.detail(token,pid))
        self.s.change_password(token,dict(old_password=payload['password'],password='Mot-de-passe-personnel-2026'))
        self.assertTrue(self.s.detail(token,pid)['manager'])
        self.error(400,lambda:self.s.create_process(self.alice,{}));self.error(403,lambda:self.s.admin(self.alice))

    def test_new_user_creates_own_space_with_shared_read_but_no_other_write_rights(self):
        password='Provisoire-test-2026'
        uid=self.s.create_user(self.admin,dict(username='nouveau',name='Nouveau',email='nouveau@example.invalid',password=password))['id']
        token=self.s.login(dict(username='nouveau',password=password))['token']
        payload=dict(title='Mon projet',kind='Projet',description='Description publique')
        self.error(428,lambda:self.s.create_process(token,payload))
        self.s.change_password(token,dict(old_password=password,password='Personnel-test-2026'))
        self.error(403,lambda:self.s.directory(token))
        self.error(401,lambda:self.s.create_process('',payload))
        self.error(403,lambda:self.s.create_process(token,dict(payload,owner_id=2)))
        pid=self.s.create_process(token,payload)['id']
        detail=self.s.detail(token,pid)
        self.assertEqual(detail['process']['owner_id'],uid);self.assertTrue(detail['manager'])
        self.assertEqual([m['id'] for m in detail['members']],[uid])
        self.assertFalse(self.s.detail(token,1)['can_write']);self.error(403,lambda:self.s.admin(token))
        self.assertFalse(self.s.detail(self.alice,pid)['can_write'])
        self.assertFalse(self.s.login(dict(username='nouveau',password='Personnel-test-2026'))['user']['admin'])
        cards=self.s.cards(token=token)
        self.assertTrue(next(c for c in cards if c['id']==pid)['can_manage'])
        self.assertFalse(next(c for c in cards if c['id']==1)['can_manage'])
        self.assertTrue(all('can_manage' not in c for c in self.s.cards()))

    def test_subspace_creation_requires_parent_management_without_team_inheritance(self):
        payload=dict(title='Sous-espace',kind='Sous-processus',description='Description publique')
        # Bruno est collaborateur du parent 1 et coordinateur du sous-espace 3.
        self.error(403,lambda:self.s.create_process(self.bruno,dict(payload,parent_id=1)))
        self.error(403,lambda:self.s.create_process(self.claire,dict(payload,parent_id=1)))
        self.error(400,lambda:self.s.create_process(self.bruno,payload))
        pid=self.s.create_process(self.bruno,dict(payload,parent_id=3))['id']
        detail=self.s.detail(self.bruno,pid)
        self.assertEqual(detail['process']['owner_id'],3)
        self.assertEqual([m['id'] for m in detail['members']],[3])
        self.assertFalse(self.s.detail(self.alice,pid)['can_write'])
        self.s.archive_process(self.admin,3,dict(archived=True))
        self.error(409,lambda:self.s.create_process(self.bruno,dict(payload,parent_id=3)))

    def test_reminder_dedup_and_closed_tasks(self):
        self.assertGreater(self.s.reminders(self.admin)['count'],0);self.assertEqual(self.s.reminders(self.admin)['count'],0)
        rows=self.s.admin(self.admin)['reminders'];self.assertNotIn(1,{r['tid'] for r in rows});self.assertTrue(all(r['status']=='Simulé' for r in rows))
        self.error(403,lambda:self.s.reminders(self.bruno))

    def test_restart_persistence_without_session(self):
        tid=self.new();other=Store(self.tmp.name);self.error(401,lambda:other.detail(self.alice,1))
        with other.connect() as c:self.assertEqual(c.execute('SELECT title FROM tasks WHERE id=?',(tid,)).fetchone()[0],'Test')

    def test_backup_and_restore(self):
        output=Path(self.tmp.name)/'backup.zip';backup(self.tmp.name,output);folder=Path(self.tmp.name)/'restored'
        with zipfile.ZipFile(output) as z:z.extractall(folder)
        other=Store(folder);token=other.login(dict(username='alice',password='Demo-2026!'))['token']
        for doc in other.detail(token,1)['documents']:self.assertTrue(other.download(token,doc['id'])['content'])
        self.error(400,lambda:self.new(progress=100.5))


class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.store=Store(cls.tmp.name,demo=True);cls.server=Server(('127.0.0.1',0),cls.store)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start();cls.address=f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.tmp.cleanup()

    def test_logout_and_fresh_client(self):
        c=Client(self.address);self.assertTrue(c.request('/health')['ok']);self.assertEqual(len(c.request('/cards')),4)
        with self.assertRaises(Error):c.request('/processes/1')
        c.login('alice','Demo-2026!');token=c.token;c.request('/processes/1');self.assertEqual(c.token,token);c.logout();self.assertNotIn(token,self.store.sessions)
        fresh=Client(self.address);self.assertFalse(fresh.token)
        with self.assertRaises(Error):fresh.request('/processes/1')

    def test_transport_validation(self):
        with self.assertRaises(Error):Client('http://192.168.1.10:8765')
        with self.assertRaises(HTTPError) as cm:urlopen(Request(self.address+'/login',data=b'not json'))
        self.assertEqual(cm.exception.code,400)


if __name__=='__main__':unittest.main(verbosity=2)
