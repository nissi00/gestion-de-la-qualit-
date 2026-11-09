"""Diagrammes internes : identité, droits et versions gérés par le service Tech Process."""
from __future__ import annotations
import base64
import binascii
import re
import xml.etree.ElementTree as ET
import zlib
from urllib.parse import unquote
from core import Error, stamp

MAX_XML = 4 * 1024 * 1024
MAX_EXPANDED = 16 * 1024 * 1024
EMPTY_DIAGRAM = '<mxfile host="TechProcess"><diagram id="page-1" name="Page 1"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/></root></mxGraphModel></diagram></mxfile>'


def validate_xml(value):
    if type(value) is not str or not value.strip() or len(value.encode('utf-8')) > MAX_XML:
        raise Error('Le diagramme doit contenir entre 1 octet et 4 Mo de XML.',413)
    def parse(text):
        if re.search(r'<!\s*(?:DOCTYPE|ENTITY)',text,re.I):
            raise Error('Les déclarations DTD et les entités XML ne sont pas acceptées.')
        try:root=ET.fromstring(text)
        except (ET.ParseError,ValueError):raise Error('Fichier drawio XML invalide.')
        count=0;stack=[(root,0)]
        while stack:
            node,depth=stack.pop();count+=1
            if depth>80 or count>100000:raise Error('Diagramme trop complexe.',413)
            stack.extend((child,depth+1) for child in node)
        return root
    root=parse(value);expanded=0
    if root.tag=='mxGraphModel':return value.strip()
    if root.tag!='mxfile':raise Error('Un fichier .drawio (mxfile ou mxGraphModel) est attendu.')
    pages=root.findall('diagram')
    if not pages or len(pages)>100:raise Error('Le diagramme doit contenir entre 1 et 100 pages.')
    for page in pages:
        graph=page.find('mxGraphModel')
        if graph is None:
            try:
                data=base64.b64decode((page.text or '').strip(),validate=True)
                stream=zlib.decompressobj(-15)
                raw=stream.decompress(data,MAX_EXPANDED-expanded+1)
                if len(raw)>MAX_EXPANDED-expanded or not stream.eof or stream.unused_data:raise ValueError()
                text=unquote(raw.decode('utf-8'),errors='strict');expanded+=len(text.encode('utf-8'))
                if expanded>MAX_EXPANDED:raise ValueError()
                graph=parse(text)
            except (ValueError,UnicodeError,zlib.error,binascii.Error):
                raise Error('Page drawio compressée invalide ou trop volumineuse.',413)
        if graph.tag!='mxGraphModel':raise Error('Page drawio sans modèle graphique valide.')
    return value.strip()


def name(value):
    if type(value) is not str or not value.strip() or len(value)>160 or any(ord(ch)<32 for ch in value):
        raise Error('Le nom du diagramme est obligatoire (160 caractères maximum).')
    return value.strip()


class ModelingStore:
    def __init__(self,store):
        self.store=store
        with store.connect() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS model_diagrams(
                  id INTEGER PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),name TEXT NOT NULL,
                  xml TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,
                  created_by INTEGER NOT NULL REFERENCES users(id),updated_by INTEGER NOT NULL REFERENCES users(id),
                  created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS model_diagrams_pid ON model_diagrams(pid);
                CREATE TABLE IF NOT EXISTS model_versions(
                  id INTEGER PRIMARY KEY,did INTEGER NOT NULL REFERENCES model_diagrams(id),version INTEGER NOT NULL,
                  name TEXT NOT NULL,xml TEXT NOT NULL,actor_id INTEGER NOT NULL REFERENCES users(id),created_at TEXT NOT NULL,
                  UNIQUE(did,version));
            ''')

    def spaces(self,token):
        with self.store.connect() as c:
            user=self.store.user(c,token)
            rows=c.execute('''SELECT p.id,p.title,p.kind,p.archived FROM processes p WHERE ? OR p.owner_id=? OR
                             EXISTS(SELECT 1 FROM members m WHERE m.pid=p.id AND m.uid=?) ORDER BY p.archived,p.title''',
                           (user['admin'],user['id'],user['id']))
            return {'spaces':[dict(row) for row in rows]}

    def listing(self,token,pid):
        with self.store.connect() as c:
            c.execute('BEGIN')
            user=self.store.user(c,token);process,manager=self.store.access(c,user,pid)
            rows=c.execute('''SELECT d.id,d.pid,d.name,d.version,d.created_at,d.updated_at,u.name AS updated_by_name,
                             length(CAST(d.xml AS BLOB)) AS size FROM model_diagrams d JOIN users u ON u.id=d.updated_by
                             WHERE d.pid=? ORDER BY d.updated_at DESC,d.id DESC''',(pid,))
            return {'process':process,'can_edit':not bool(process['archived']),'diagrams':[dict(row) for row in rows]}

    def document(self,token,pid,did):
        with self.store.connect() as c:
            user=self.store.user(c,token);process,_=self.store.access(c,user,pid)
            doc=c.execute('SELECT * FROM model_diagrams WHERE pid=? AND id=?',(pid,did)).fetchone()
            if not doc:raise Error('Diagramme introuvable dans cet espace.',404)
            return {'document':dict(doc),'can_edit':not bool(process['archived'])}

    def save(self,token,pid,data,did=None):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user=self.store.user(c,token);process,_=self.store.access(c,user,pid)
            if process['archived']:raise Error('Cet espace est archivé. Les diagrammes sont en lecture seule.',409)
            if type(data) is not dict or set(data)-{'name','xml','version'}:raise Error('Champs de diagramme invalides.')
            old=None
            if did is not None:
                old=c.execute('SELECT * FROM model_diagrams WHERE pid=? AND id=?',(pid,did)).fetchone()
                if not old:raise Error('Diagramme introuvable dans cet espace.',404)
                if type(data.get('version')) is not int or data['version']!=old['version']:
                    raise Error('Ce diagramme a été modifié par une autre personne. Rechargez-le ; exportez votre travail en .drawio pour le conserver.',409)
            title=name(data.get('name'));xml=validate_xml(data.get('xml'));now=stamp()
            if old:
                if old['name']==title and old['xml']==xml:return {'ok':True,'document':dict(old)}
                version=old['version']+1
                c.execute('UPDATE model_diagrams SET name=?,xml=?,version=?,updated_by=?,updated_at=? WHERE id=?',
                          (title,xml,version,user['id'],now,did))
            else:
                version=1
                did=c.execute('INSERT INTO model_diagrams(pid,name,xml,created_by,updated_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
                              (pid,title,xml,user['id'],user['id'],now,now)).lastrowid
            c.execute('INSERT INTO model_versions(did,version,name,xml,actor_id,created_at) VALUES(?,?,?,?,?,?)',
                      (did,version,title,xml,user['id'],now))
            self.store.audit(c,user['id'],pid,f'{"Modification" if old else "Création"} du diagramme : {title} (version {version})')
            return {'ok':True,'document':dict(c.execute('SELECT * FROM model_diagrams WHERE id=?',(did,)).fetchone())}
