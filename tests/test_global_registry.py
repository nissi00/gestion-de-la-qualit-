"""Registre commun, affectation exclusive et lecture des espaces par tous les comptes."""
import copy
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from core import Store, Error
from quality import default_settings
from registry_migration import migrate_registry, MARKER
from modeling import EMPTY_DIAGRAM


class GlobalRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=tempfile.TemporaryDirectory(); Store(cls.base.name,demo=True)

    @classmethod
    def tearDownClass(cls): cls.base.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.s=Store(self.tmp.name)
        for uid in range(1,5): self.s.sessions[str(uid)]=(uid,time.monotonic()+3600)

    def tearDown(self): self.tmp.cleanup()

    def error(self,status,fn):
        with self.assertRaises(Error) as cm: fn()
        self.assertEqual(cm.exception.status,status,str(cm.exception))

    def doc(self,**changes):
        return self.s.quality.save_document('4',None,dict(doc_type='PR',process_code='SMQ',title='Document commun',indice='A')|changes)['document']

    def test_global_edit_and_revision_are_available_to_all_authenticated_users(self):
        self.error(401,lambda:self.s.quality.snapshot('',None))
        doc=self.doc(); self.assertIsNone(doc['pid'])
        self.s.quality.assign_documents('2',1,dict(document_ids=[doc['id']]))
        current=self.s.quality.snapshot('4',None)['documents'][0]
        edited=self.s.quality.save_document('4',None,dict(version=current['version'],title='Nom corrigé'),doc['id'])['document']
        revision=self.s.quality.revise_document('4',None,doc['id'],dict(version=edited['version'],indice='B',
            effect_date='2026-11-13',status='En vigueur',nature='Mise à jour',reason='Révision',writer='Auteur',approver='Approbateur'))
        viewed=self.s.quality.document_register('4',1)
        self.assertEqual(viewed['documents'][0]['display_name'],'PR-SMQ-001_Nom_corrigé_B')
        self.assertFalse(viewed['can_edit']); self.assertEqual(revision['id'],doc['id'])
        settings=default_settings(); settings['catalogs']['people']=['Utilisateur']
        self.s.quality.save_settings('4',None,settings)
        self.assertEqual(self.s.quality.snapshot('3',None)['settings']['catalogs']['people'],['Utilisateur'])

    def test_assignment_is_exclusive_atomic_and_survives_archiving(self):
        first=self.doc(); second=self.doc(title='Second')
        self.s.quality.assign_documents('3',1,dict(document_ids=[first['id']]))
        self.s.archive_process('1',1,dict(archived=True))
        self.error(409,lambda:self.s.quality.assign_documents('4',4,dict(document_ids=[second['id'],first['id']])))
        docs={d['id']:d for d in self.s.quality.snapshot('4',None)['documents']}
        self.assertEqual(docs[first['id']]['pid'],1); self.assertIsNone(docs[second['id']]['pid'])
        self.error(409,lambda:self.s.quality.assign_documents('1',1,dict(document_ids=[second['id']])))
        self.assertEqual(len(self.s.quality.document_register('4',1)['documents']),1)
        self.s.quality.assign_documents('4',4,dict(document_ids=[second['id']]))
        self.assertEqual(self.s.quality.assign_documents('4',4,dict(document_ids=[second['id']]))['added'],[])

    def test_two_concurrent_spaces_cannot_claim_the_same_document(self):
        doc=self.doc(); gate=threading.Barrier(2); results=[]
        def assign(token,pid):
            gate.wait()
            try: self.s.quality.assign_documents(token,pid,dict(document_ids=[doc['id']])); results.append(200)
            except Error as error: results.append(error.status)
        threads=[threading.Thread(target=assign,args=('2',1)),threading.Thread(target=assign,args=('4',4))]
        for t in threads: t.start()
        for t in threads: t.join(timeout=10)
        self.assertEqual(sorted(results),[200,409])
        self.assertIn(self.s.quality.snapshot('4',None)['documents'][0]['pid'],(1,4))

    def test_visitors_read_spaces_files_and_diagrams_but_cannot_write(self):
        detail=self.s.detail('4',1); self.assertFalse(detail['can_write']); self.assertFalse(detail['manager'])
        self.assertTrue(self.s.download('4',detail['documents'][0]['id'])['content'])
        diagram=self.s.modeling.save('2',1,dict(name='Identification',xml=EMPTY_DIAGRAM))['document']
        self.assertFalse(self.s.modeling.document('4',1,diagram['id'])['can_edit'])
        self.assertEqual({p['id'] for p in self.s.modeling.spaces('4')['spaces']},{1,2,3,4})
        self.error(403,lambda:self.s.modeling.save('4',1,dict(name='Interdit',xml=EMPTY_DIAGRAM)))
        self.error(403,lambda:self.s.comment('4',1,dict(body='Interdit')))
        self.error(403,lambda:self.s.save_task('4',dict(version=1,status='En cours',progress=10),1))
        self.error(403,lambda:self.s.update_process('4',1,dict(title='Interdit')))
        doc=self.doc(); self.error(403,lambda:self.s.quality.assign_documents('4',1,dict(document_ids=[doc['id']])))
        self.error(403,lambda:self.s.quality.link_task('4',1,dict(version=1,document_ids=[])))
        self.error(403,lambda:self.s.admin('4'))

    def legacy_data(self):
        docs=[]
        for pid in (1,4):
            settings=default_settings(); settings['catalogs']['people']=['Personne '+str(pid)]
            self.s.quality.save_settings('1',pid,settings)
            doc=self.s.quality.save_document('1',pid,dict(doc_type='REG',process_code='STR',title='Ancien '+str(pid),indice='A'))['document']
            self.s.quality.revise_document('1',pid,doc['id'],dict(version=1,indice='B',effect_date='2026-11-12',status='En vigueur',nature='Ancienne révision',reason='Révision',writer='Auteur',approver='Approbateur'))
            layout=self.s.register.snapshot('1',pid)['layout']
            layout['sheets'][0]['columns'].append(dict(id='site',label='Site '+str(pid),type='text',native=False,options=[]))
            layout['sheets'].append(dict(id='libre',kind='table',name='Suivi',columns=[dict(id='nom',label='Nom',type='text',native=False,options=[])]))
            self.s.register.save_layout('1',pid,layout)
            self.s.register.save_row('1',pid,'libre',dict(layout_version=1,values={'nom':'Valeur '+str(pid)}))
            self.s.quality.save_document('1',pid,dict(version=2,layout_version=1,register_values={'site':'Paris '+str(pid)}),doc['id'])
            docs.append(doc)
        self.s.quality.link_task('1',1,dict(version=1,document_ids=[docs[0]['id']]))
        self.s.archive_process('1',4,dict(archived=True))
        with self.s.connect() as c:
            # Anciennes dates déclarées, présentes avant la migration du registre commun.
            c.execute("UPDATE quality_documents SET effect_date='2026-11-12'")
            c.execute("UPDATE quality_history SET effect_date='2026-11-12'")
            c.execute('DELETE FROM document_settings WHERE key=?',(MARKER,))
        # Reconstitue la contrainte NOT NULL réellement présente dans l'ancienne base.
        c=sqlite3.connect(self.s.db)
        try:
            sql=c.execute("SELECT sql FROM sqlite_master WHERE name='quality_documents'").fetchone()[0]
            sql=sql.replace('"quality_documents"','quality_documents').replace('CREATE TABLE quality_documents','CREATE TABLE old_shape')
            sql=sql.replace('pid INTEGER REFERENCES','pid INTEGER NOT NULL REFERENCES')
            c.execute(sql); c.execute('INSERT INTO old_shape SELECT * FROM quality_documents')
            c.execute('DROP TABLE quality_documents'); c.execute('ALTER TABLE old_shape RENAME TO quality_documents'); c.commit()
        finally: c.close()
        return docs

    def test_migration_preserves_legacy_documents_links_history_and_custom_sheets(self):
        docs=self.legacy_data()
        migrate_registry(self.s)
        snap=self.s.quality.snapshot('4',None); structure=self.s.register.snapshot('4',None)
        self.assertEqual({(d['id'],d['pid']) for d in snap['documents']},{(docs[0]['id'],1),(docs[1]['id'],4)})
        self.assertEqual(len(snap['history']),2); self.assertEqual(snap['documents'][0]['task_ids'],[1])
        self.assertEqual(set(snap['settings']['catalogs']['people']),{'Personne 1','Personne 4'})
        self.assertEqual({r['values']['nom'] for r in structure['rows']},{'Valeur 1','Valeur 4'})
        self.assertEqual(len({r['sheet_id'] for r in structure['rows']}),2)
        extras=structure['native_values']
        self.assertIn('Paris 1',extras[str(docs[0]['id'])].values()); self.assertIn('Paris 4',extras[str(docs[1]['id'])].values())
        self.assertEqual(len([s for s in structure['layout']['sheets'] if s['kind']=='master']),1)
        before=copy.deepcopy(structure); migrate_registry(self.s)
        self.assertEqual(self.s.register.snapshot('4',None),before)
        self.assertIsNone(self.doc()['pid'])
        with self.s.connect() as c: self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_failed_migration_rolls_back_schema_and_data(self):
        self.legacy_data()
        with self.s.connect() as c:
            before=[tuple(r) for r in c.execute('SELECT * FROM quality_documents ORDER BY id')]
        with patch('registry_migration._merge_layouts',side_effect=RuntimeError('Essai de retour arrière')):
            with self.assertRaises(RuntimeError): migrate_registry(self.s)
        with self.s.connect() as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM quality_documents ORDER BY id')],before)
            self.assertFalse(c.execute('SELECT 1 FROM document_settings WHERE key=?',(MARKER,)).fetchone())
            self.assertTrue(next(r for r in c.execute('PRAGMA table_info(quality_documents)') if r['name']=='pid')['notnull'])

    def test_migration_keeps_existing_review_dates_and_other_covers(self):
        self.legacy_data()
        with self.s.connect() as c:
            for pid,months,title in ((1,36,'Première couverture'),(4,12,'Deuxième couverture')):
                settings=json.loads(c.execute('SELECT data FROM quality_settings WHERE pid=?',(pid,)).fetchone()[0])
                settings['review_months']=months; settings['cover']['title']=title
                c.execute('UPDATE quality_settings SET data=? WHERE pid=?',(json.dumps(settings),pid))
        before={d['id']:d['review_date'] for pid in (1,4) for d in self.s.quality.snapshot('1',pid)['documents']}
        migrate_registry(self.s)
        snap=self.s.quality.snapshot('4',None)
        self.assertEqual({d['id']:d['review_date'] for d in snap['documents']},before)
        self.assertEqual(snap['settings']['cover']['title'],'Première couverture')
        rows=self.s.register.snapshot('4',None)['rows']
        self.assertIn('Deuxième couverture',[r['values'].get('valeur') for r in rows])
        settings=snap['settings']; settings['review_months']=24
        self.s.quality.save_settings('4',None,settings)
        self.assertEqual({d['review_date'] for d in self.s.quality.snapshot('4',None)['documents']},
                         {'2027-11-12','2028-11-12'})
