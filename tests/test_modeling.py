"""Droits par espace, versions de diagrammes et sauvegardes compatibles."""
import base64
import json
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
import zlib
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error
from modeling import EMPTY_DIAGRAM,validate_xml
from transport import Server,Client
from backup import backup

class ModelingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=tempfile.TemporaryDirectory();Store(cls.base.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.base.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.s=Store(self.tmp.name);self.m=self.s.modeling
        self.tokens={name:self.s.login(dict(username=name,password='Demo-2026!'))['token'] for name in ('admin','alice','bruno','claire')}
    def tearDown(self):self.tmp.cleanup()
    def doc(self,pid=1,token='admin',**changes):
        data=dict(name='Circuit de validation',xml=EMPTY_DIAGRAM);data.update(changes)
        return self.m.save(self.tokens[token],pid,data)['document']
    def error(self,fn,status):
        with self.assertRaises(Error) as cm:fn()
        self.assertEqual(cm.exception.status,status,str(cm.exception))
    def test_create_save_reopen_and_optimistic_conflict(self):
        doc=self.doc(token='bruno');self.assertEqual(doc['version'],1)
        xml=EMPTY_DIAGRAM.replace('Page 1','Préparation &amp; contrôle')
        changed=self.m.save(self.tokens['alice'],1,dict(name='Circuit corrigé',xml=xml,version=1),doc['id'])['document']
        self.assertEqual(changed['version'],2)
        self.assertEqual(self.m.document(self.tokens['bruno'],1,doc['id'])['document']['xml'],xml)
        self.error(lambda:self.m.save(self.tokens['admin'],1,dict(name='Écrasement',xml=EMPTY_DIAGRAM,version=1),doc['id']),409)
        with self.s.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM model_versions WHERE did=?',(doc['id'],)).fetchone()[0],2)
            self.assertEqual(c.execute('SELECT xml FROM model_versions WHERE did=? AND version=1',(doc['id'],)).fetchone()[0],EMPTY_DIAGRAM)
    def test_space_permissions_and_archived_read_only(self):
        doc=self.doc();self.assertFalse(self.m.listing(self.tokens['claire'],1)['can_edit'])
        self.assertFalse(self.m.document(self.tokens['claire'],1,doc['id'])['can_edit'])
        self.error(lambda:self.m.save(self.tokens['claire'],1,dict(name='Interdit',xml=EMPTY_DIAGRAM)),403)
        self.assertEqual({p['id'] for p in self.m.spaces(self.tokens['claire'])['spaces']},{1,2,3,4})
        self.error(lambda:self.m.document(self.tokens['admin'],2,doc['id']),404)
        self.s.archive_process(self.tokens['admin'],1,dict(archived=True))
        self.assertFalse(self.m.listing(self.tokens['bruno'],1)['can_edit'])
        self.assertFalse(self.m.document(self.tokens['admin'],1,doc['id'])['can_edit'])
        self.error(lambda:self.m.save(self.tokens['admin'],1,dict(name='Interdit',xml=EMPTY_DIAGRAM)),409)
    def test_bad_xml_entities_bombs_names_and_unknown_fields(self):
        for xml in ('<not-drawio/>','<mxfile/>','<mxfile><diagram>invalid</diagram></mxfile>',
                    '<!DOCTYPE x [<!ENTITY a "foo">]><mxGraphModel>&a;</mxGraphModel>'):
            with self.subTest(xml=xml):
                with self.assertRaises(Error):self.doc(xml=xml)
        bomb=zlib.compressobj(wbits=-15);encoded=base64.b64encode(bomb.compress(b'x'*18000000)+bomb.flush()).decode()
        self.error(lambda:self.doc(xml='<mxfile><diagram>'+encoded+'</diagram></mxfile>'),413)
        for value in ('','x'*161,'bad\nname'):
            self.error(lambda v=value:self.doc(name=v),400)
        self.error(lambda:self.doc(pid_override=4),400)
        with self.s.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM model_diagrams').fetchone()[0],0)
    def test_compressed_drawio_is_preserved_editable_and_backed_up(self):
        graph='<mxGraphModel><root><mxCell id="0"/></root></mxGraphModel>'
        compressor=zlib.compressobj(wbits=-15)
        encoded=base64.b64encode(compressor.compress(quote(graph,safe='').encode())+compressor.flush()).decode()
        xml='<mxfile><diagram id="a" name="Page 1">'+encoded+'</diagram></mxfile>'
        self.assertEqual(validate_xml(xml),xml);doc=self.doc(xml=xml)
        path=Path(self.tmp.name)/'backup.zip';backup(self.tmp.name,path)
        with zipfile.ZipFile(path) as z:z.extract('tech_process.sqlite3',Path(self.tmp.name)/'restore')
        restored=Store(Path(self.tmp.name)/'restore')
        token=restored.login(dict(username='admin',password='Demo-2026!'))['token']
        self.assertEqual(restored.modeling.document(token,1,doc['id'])['document']['xml'],xml)
    def test_http_routes_and_sessions(self):
        server=Server(('127.0.0.1',0),self.s);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            api=Client(f'http://127.0.0.1:{server.server_port}');api.login('bruno','Demo-2026!')
            self.assertIn('modeling',api.request('/health')['features'])
            created=api.request('/processes/1/diagrams',dict(name='Modèle HTTP',xml=EMPTY_DIAGRAM))['document']
            self.assertEqual(len(api.request('/processes/1/diagrams')['diagrams']),1)
            self.assertEqual(api.request(f'/processes/1/diagrams/{created["id"]}')['document']['xml'],EMPTY_DIAGRAM)
            api.logout();self.error(lambda:api.request('/modeling'),401)
        finally:server.shutdown();server.server_close()

if __name__=='__main__':unittest.main()
