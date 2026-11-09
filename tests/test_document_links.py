"""Liens partagés, associations et retrait des anciennes copies : parcours métier réels."""
import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store, Error
from transport import Server, Client
from document_maintenance import cleanup_legacy, server_lock
from shared_files import shared_path, portable_path

SHARED = r'\\SERVEUR-PC\Nouveau commun\Qualite\procedure.docx'

class LinkFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template=tempfile.TemporaryDirectory()
        Store(cls.template.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.template.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        shutil.copytree(self.template.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name)
        self.admin=self.store.login(dict(username='admin',password='Demo-2026!'))['token']
        self.bruno=self.store.login(dict(username='bruno',password='Demo-2026!'))['token']
        self.claire=self.store.login(dict(username='claire',password='Demo-2026!'))['token']
        self.q=self.store.quality
    def tearDown(self):self.tmp.cleanup()
    def doc(self,pid=1,**changes):
        payload=dict(title='Document de test',doc_type='PR',process_code='SMQ',location=SHARED,indice='A',writer='Rédacteur',verifier='Vérificateur',approver='Approbateur')
        payload.update(changes)
        return self.q.save_document(self.admin,pid,payload)['document']
    def task(self,tid):
        with self.store.connect() as c:return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())
    def link(self,tid,ids,token=None):return self.q.link_task(token or self.admin,tid,dict(document_ids=ids,version=self.task(tid)['version']))
    def assert_error(self,fn,code=400):
        with self.assertRaises(Error) as cm:fn()
        self.assertEqual(cm.exception.status,code,str(cm.exception))

class DocumentLinkTests(LinkFixture):
    def test_many_to_many_views_unlink_and_optional_associations(self):
        a,b=self.doc(), self.q.save_document(self.admin,1,dict(title='Autre document',doc_type='PR',process_code='SMQ'))['document']
        self.link(1,[a['id'],b['id']]);self.link(2,[a['id']])
        snapshot=self.q.snapshot(self.admin,1)
        self.assertEqual(snapshot['documents'][0]['task_ids'],[1,2])
        self.assertEqual(snapshot['documents'][1]['task_ids'],[1])
        detail=self.store.detail(self.admin,1)
        self.assertEqual(next(t for t in detail['tasks'] if t['id']==1)['doc_count'],3) # 1 legacy + 2 links
        doc=next(d for d in snapshot['documents'] if d['id']==a['id'])
        self.q.save_document(self.admin,1,dict(version=doc['version'],task_ids=[2]),a['id'])
        self.assertEqual(self.q.snapshot(self.admin,1)['documents'][0]['task_ids'],[2])
        self.link(2,[])
        self.assertEqual(self.q.snapshot(self.admin,1)['documents'][0]['task_ids'],[])
        self.assertEqual(self.q.location(self.admin,1,a['id'])['location'],SHARED)
        self.assertEqual(len(self.q.snapshot(self.admin,1)['documents']),2)

    def test_cross_space_rights_archives_and_atomic_metadata_rollback(self):
        doc=self.doc();foreign=self.doc(2)
        self.assert_error(lambda:self.link(1,[foreign['id']]),404)
        self.assert_error(lambda:self.link(1,[doc['id']],self.claire),403)
        # Bruno belongs to space 1; task 1 belongs to Alice, task 2 to Bruno.
        self.assert_error(lambda:self.link(1,[doc['id']],self.bruno),403)
        self.link(2,[doc['id']],self.bruno)
        fresh=self.q.snapshot(self.bruno,1)['documents'][0]
        self.assert_error(lambda:self.q.save_document(self.bruno,1,dict(version=fresh['version'],title='Interdit',task_ids=[1,2]),doc['id']),403)
        self.assertEqual(self.q.snapshot(self.admin,1)['documents'][0]['title'],'Document de test')
        with self.store.connect() as c:c.execute('UPDATE tasks SET predecessor=NULL WHERE predecessor=2')
        self.store.archive_task(self.admin,2,{'archived':True})
        fresh=self.q.snapshot(self.admin,1)['documents'][0]
        self.q.save_document(self.admin,1,dict(version=fresh['version'],task_ids=[2],title='Lien conservé'),doc['id'])
        fresh=self.q.snapshot(self.admin,1)['documents'][0]
        self.assert_error(lambda:self.q.save_document(self.admin,1,dict(version=fresh['version'],task_ids=[]),doc['id']),409)

    def test_optimistic_versions_in_both_directions_and_duplicate_ids(self):
        doc=self.doc();oldtask=self.task(2)
        self.link(2,[doc['id']])
        self.assert_error(lambda:self.q.save_document(self.admin,1,dict(version=doc['version'],task_ids=[]),doc['id']),409)
        self.assert_error(lambda:self.q.link_task(self.admin,2,dict(version=oldtask['version'],document_ids=[])),409)
        fresh=self.q.snapshot(self.admin,1)['documents'][0]
        self.q.save_document(self.admin,1,dict(version=fresh['version'],task_ids=[1,2]),doc['id'])
        self.assert_error(lambda:self.q.link_task(self.admin,1,dict(version=1,document_ids=[])),409)
        self.assert_error(lambda:self.link(1,[doc['id'],doc['id']]))
        self.assert_error(lambda:self.link(1,[True]))

    def test_required_document_uses_shared_location_without_server_network_access(self):
        doc=self.doc();self.link(2,[doc['id']])
        task=self.task(2);task.update(status='Terminée',progress=100,required_doc=True)
        with patch('pathlib.Path.is_file',side_effect=AssertionError('Le serveur ne doit pas ouvrir un partage')):
            self.store.save_task(self.admin,task,2)
            self.assertEqual(self.q.location(self.admin,1,doc['id'])['location'],SHARED)
        blank=self.q.save_document(self.admin,1,dict(title='Sans fichier',doc_type='PR',process_code='SMQ'))['document']
        self.link(3,[blank['id']]);task=self.task(3);task.update(status='Terminée',progress=100,required_doc=True)
        self.assert_error(lambda:self.store.save_task(self.admin,task,3))
        self.assert_error(lambda:self.q.location(self.admin,1,blank['id']))

    def test_verifier_saved_preserved_for_old_client_and_revision_history(self):
        doc=self.doc()
        edited=self.q.save_document(self.admin,1,dict(version=doc['version'],title='Corrigé'),doc['id'])['document']
        self.assertEqual(edited['verifier'],'Vérificateur')
        self.q.revise_document(self.admin,1,doc['id'],dict(version=edited['version'],indice='B',effect_date='2026-11-09',
             status='En vigueur',nature='Correction',reason='Révision',writer='Rédacteur',approver='Approbateur'))
        snapshot=self.q.snapshot(self.admin,1)
        self.assertEqual(snapshot['documents'][0]['verifier'],'Vérificateur')
        self.assertEqual(snapshot['history'][0]['verifier'],'Vérificateur')
        self.assertEqual(snapshot['history'][0]['old_snapshot']['verifier'],'Vérificateur')

    def test_paths_are_portable_and_no_code_or_local_paths_are_opened(self):
        self.assertEqual(shared_path(SHARED),SHARED)
        self.assertEqual(shared_path('//serveur/partage/document.pdf'),r'\\serveur\partage\document.pdf')
        for value in ('C:\\fichier.docx','M:\\fichier.docx','https://example.test/x.docx',r'\\srv\share\..\a.docx',
                      r'\\?\C:\x.docx',r'\\srv\share\app.exe',r'\\srv\share\raccourci.lnk',r'\\srv\share\doc.docx:stream'):
            self.assert_error(lambda v=value:shared_path(v))
        if os.name!='nt':self.assert_error(lambda:portable_path(r'M:\Qualite\document.docx'))

class MappedDriveTests(unittest.TestCase):
    def test_windows_drive_is_resolved_on_client_without_copying_file(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        def resolve(drive, buffer, size):
            self.assertEqual(drive,'M:')
            buffer.value=r'\\SERVEUR-PC\Nouveau commun'
            return 0
        resolver=Mock(side_effect=resolve)
        with patch('os.name','nt'),patch('ctypes.WinDLL',return_value=SimpleNamespace(WNetGetConnectionW=resolver),create=True):
            self.assertEqual(portable_path(r'M:\Qualite\procedure.docx'),SHARED)
        resolver.return_value=2250;resolver.side_effect=None
        with patch('os.name','nt'),patch('ctypes.WinDLL',return_value=SimpleNamespace(WNetGetConnectionW=resolver),create=True):
            with self.assertRaisesRegex(Error,'partage réseau accessible'):portable_path(r'C:\local.docx')


class CleanupTests(LinkFixture):
    def test_cleanup_backs_up_old_copies_preserves_register_and_shared_files(self):
        doc=self.doc();self.link(2,[doc['id']])
        outside=Path(self.tmp.name).parent/(Path(self.tmp.name).name+'-original.docx');outside.write_bytes(b'original')
        untracked=self.store.docs/'non-reference.txt';untracked.write_bytes(b'a conserver')
        try:
            files={p.name:p.read_bytes() for p in self.store.docs.iterdir() if p!=untracked}
            result=cleanup_legacy(self.tmp.name)
            self.assertTrue(result['ok']);self.assertEqual(result['removed_records'],2)
            with zipfile.ZipFile(result['backup']) as z:
                self.assertIsNone(z.testzip())
                for name,raw in files.items():self.assertEqual(z.read('documents/'+name),raw)
            self.assertEqual(outside.read_bytes(),b'original');self.assertTrue(untracked.exists())
            self.assertEqual(len(self.q.snapshot(self.admin,1)['documents']),1)
            self.assertEqual(self.q.snapshot(self.admin,1)['documents'][0]['task_ids'],[2])
            self.assertEqual(self.store.detail(self.admin,1)['documents'],[])
            self.assert_error(lambda:self.store.upload(self.admin,2,dict(name='a.txt',content=base64.b64encode(b'a').decode())),409)
            again=cleanup_legacy(self.tmp.name)
            self.assertTrue(again['ok']);self.assertEqual(again['removed_records'],0)
            self.assertEqual(again['backup'],result['backup'])
        finally:outside.unlink(missing_ok=True)

    def test_no_deletion_if_backup_fails_or_server_is_running(self):
        with patch('document_maintenance.backup',side_effect=OSError('disque plein')):
            with self.assertRaises(OSError):cleanup_legacy(self.tmp.name)
        self.assertEqual(len(list(self.store.docs.iterdir())),2)
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM documents').fetchone()[0],2)
        with server_lock(self.tmp.name):self.assert_error(lambda:cleanup_legacy(self.tmp.name),409)

    def test_interrupted_physical_cleanup_resumes_without_new_backup(self):
        unlink=Path.unlink
        def locked(path,*args,**kwargs):
            if path.parent==self.store.docs:raise PermissionError('fichier ouvert')
            return unlink(path,*args,**kwargs)
        with patch('pathlib.Path.unlink',locked):result=cleanup_legacy(self.tmp.name)
        self.assertFalse(result['ok']);self.assertEqual(result['pending_files'],2)
        again=cleanup_legacy(self.tmp.name)
        self.assertTrue(again['ok']);self.assertEqual(again['backup'],result['backup'])
        self.assertEqual(list(self.store.docs.iterdir()),[])

    def test_never_deletes_an_external_symlink(self):
        if os.name=='nt':self.skipTest('Création de symlink Windows dépend des privilèges du runner')
        with self.store.connect() as c:storage=c.execute('SELECT storage FROM documents LIMIT 1').fetchone()[0]
        file=self.store.docs/storage;file.unlink();file.symlink_to(Path(__file__).resolve())
        self.assert_error(lambda:cleanup_legacy(self.tmp.name))
        self.assertTrue(Path(__file__).is_file())

class LinkAPITests(LinkFixture):
    def test_http_link_edit_location_auth_and_stale_update(self):
        server=Server(('127.0.0.1',0),self.store);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            api=Client(f'http://127.0.0.1:{server.server_port}');api.login('admin','Demo-2026!')
            doc=self.doc()
            self.assertIn('registry_task_links',api.request('/health')['features'])
            api.request('/tasks/2/quality-documents',dict(version=self.task(2)['version'],document_ids=[doc['id']]))
            self.assertEqual(api.request('/processes/1/quality')['documents'][0]['task_ids'],[2])
            self.assertEqual(api.request(f"/processes/1/quality/documents/{doc['id']}/location")['location'],SHARED)
            api.logout()
            self.assert_error(lambda:api.request(f"/processes/1/quality/documents/{doc['id']}/location"),401)
        finally:server.shutdown();server.server_close()

if __name__=='__main__':unittest.main()
