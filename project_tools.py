"""Portefeuille par espace et fichiers partagés propres aux projets clients."""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from core import Error, number, stamp, text
from folder_generator.core import validate_component
from shared_files import EXTENSIONS, shared_folder

FEATURES = ('project_financials', 'client_project_documents', 'project_document_task_links')


def is_client_project(process):
    return process['kind'] == 'Projet' and process.get('project_type') == 'Client'


def demo_project_path(base, value):
    """Confine les écritures documentaires aux dossiers de cette démo."""
    path = Path(value)
    try:
        if path.is_absolute():
            path = path.resolve(strict=True)
            if path.is_dir() and path.is_relative_to(Path(base).absolute()):
                return path
    except (OSError, RuntimeError):
        pass
    raise Error(f'Choisissez un dossier de démonstration dans : {base}')


def project_document_path(root, relative='', *, demo_folder=''):
    if not root:
        raise Error('Le dossier racine du projet n’est pas renseigné.')
    root = demo_project_path(demo_folder, root) if demo_folder else Path(root).resolve()
    target = root.joinpath(*relative.split('/')).resolve()
    if not target.is_relative_to(root):
        raise Error('Le chemin sort du dossier racine du projet.')
    return target


class ProjectTools:
    def __init__(self, store, demo=False):
        self.store = store
        self.demo = demo
        self.demo_root = store.root / 'dossiers-projets'
        if demo:
            self.demo_root.mkdir(exist_ok=True)
        with store.connect() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS project_folders(
                    pid INTEGER PRIMARY KEY REFERENCES processes(id) ON DELETE CASCADE,
                    root TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project_financials(
                    pid INTEGER PRIMARY KEY REFERENCES processes(id) ON DELETE CASCADE,
                    data TEXT NOT NULL, version INTEGER NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cost_designations(
                    id INTEGER PRIMARY KEY, label TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS project_documents(
                    id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
                    title TEXT NOT NULL, doc_type TEXT NOT NULL, reference TEXT NOT NULL,
                    revision TEXT NOT NULL, notes TEXT NOT NULL, relative_path TEXT NOT NULL COLLATE NOCASE,
                    original_name TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
                    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL, created_at TEXT NOT NULL,
                    UNIQUE(pid, relative_path), UNIQUE(pid, sha256));
                CREATE TABLE IF NOT EXISTS project_document_task_links(
                    tid INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    did INTEGER NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
                    PRIMARY KEY(tid, did));
                CREATE INDEX IF NOT EXISTS project_document_task_links_did ON project_document_task_links(did);
            """)

    @staticmethod
    def _folder_root(c, pid):
        row = c.execute('SELECT root FROM project_folders WHERE pid=?', (pid,)).fetchone()
        return row['root'] if row else ''

    def task_document_snapshot(self, c, process):
        if not is_client_project(process):
            return {}
        pid = process['id']
        documents = {}
        for row in c.execute('''SELECT id,title,reference,revision,relative_path FROM project_documents
                              WHERE pid=? ORDER BY title COLLATE NOCASE,id''', (pid,)):
            documents[row['id']] = dict(row, task_ids=[])
        for row in c.execute('''SELECT l.did,l.tid FROM project_document_task_links l
                              JOIN project_documents d ON d.id=l.did WHERE d.pid=? ORDER BY l.tid''', (pid,)):
            documents[row['did']]['task_ids'].append(row['tid'])
        return {'project_documents': list(documents.values()), 'project_folder_root': self._folder_root(c, pid),
                'project_demo_folder': str(self.demo_root) if self.demo else ''}

    def replace_task_links(self, c, user, task, process, desired):
        if not is_client_project(process):
            raise Error('Les documents de projet peuvent être associés uniquement dans un projet client.', 403)
        tid, pid = task['id'], task['pid']
        allowed = {r[0] for r in c.execute('SELECT id FROM project_documents WHERE pid=?', (pid,))}
        if not desired <= allowed:
            raise Error('Un document sélectionné ne fait pas partie de ce projet.', 404)
        existing = {r[0] for r in c.execute('SELECT did FROM project_document_task_links WHERE tid=?', (tid,))}
        if desired == existing:
            return
        c.executemany('DELETE FROM project_document_task_links WHERE tid=? AND did=?',
                      ((tid, did) for did in existing - desired))
        c.executemany('INSERT INTO project_document_task_links(tid,did) VALUES(?,?)',
                      ((tid, did) for did in desired - existing))
        c.execute('UPDATE tasks SET version=version+1 WHERE id=?', (tid,))
        self.store.audit(c, user['id'], pid, f'Liens aux documents du projet modifiés : tâche #{tid}')

    @staticmethod
    def available_task_documents(c, tid):
        return c.execute('''SELECT COUNT(*) FROM project_document_task_links l
                            JOIN project_documents d ON d.id=l.did
                            JOIN tasks t ON t.id=l.tid AND t.pid=d.pid
                            JOIN processes p ON p.id=d.pid
                            JOIN project_folders f ON f.pid=d.pid
                            WHERE l.tid=? AND p.kind='Projet' AND p.project_type='Client' AND length(f.root)>0''',
                         (tid,)).fetchone()[0]

    def set_project_folder(self,token,pid,data):
        """Remember one shared root for the files generated for a project."""
        if set(data)!={'path'} or not isinstance(data.get('path'),str):
            raise Error('Chemin du dossier projet invalide.')
        root=data['path'].strip().rstrip('\\/')
        if not root or len(root)>1800 or any(ord(ch)<32 for ch in root):
            raise Error('Le chemin du dossier projet est invalide.')
        if self.demo:
            root = str(demo_project_path(self.demo_root, root))
            if Path(root) == self.demo_root:
                raise Error('Associez un sous-dossier réservé à ce projet.')
        else:
            root=shared_folder(root)
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u=self.store.user(c,token)
            process,_=self.store.access(c,u,pid,manage=True,write=True)
            if not is_client_project(process):raise Error('Le dossier documentaire est réservé aux projets clients.')
            previous=self._folder_root(c, pid)
            if previous and previous.casefold()!=root.casefold() and c.execute('SELECT 1 FROM project_documents WHERE pid=? LIMIT 1',(pid,)).fetchone():
                raise Error('Ce projet contient déjà des documents. Leur dossier racine ne peut pas être déplacé depuis cette action.',409)
            taken = [row['root'] for row in c.execute('SELECT root FROM project_folders WHERE pid<>?', (pid,))]
            if any(path.casefold() == root.casefold() for path in taken):
                raise Error('Ce dossier est déjà associé à un autre projet.',409)
            c.execute('INSERT INTO project_folders(pid,root) VALUES(?,?) '
                      'ON CONFLICT(pid) DO UPDATE SET root=excluded.root', (pid, root))
            self.store.audit(c,u['id'],pid,'Association du dossier racine des documents projet')
            return {'ok':True,'path':root}

    def project_documents(self,token,pid,data=None):
        """List project files or add metadata for a file copied by the desktop client."""
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE' if data is not None else 'BEGIN')
            u=self.store.user(c,token)
            process,manager=self.store.access(c,u,pid,write=data is not None)
            if not is_client_project(process):raise Error('Le registre documentaire par dossiers est réservé aux projets clients.')
            if data is None:
                rows=[dict(r) for r in c.execute('''SELECT d.*,u.name AS author_name FROM project_documents d
                    LEFT JOIN users u ON u.id=d.created_by WHERE d.pid=? ORDER BY d.created_at DESC,d.id DESC''',(pid,))]
                return {'folder_root':self._folder_root(c, pid),'can_edit':bool(self.store.can_write(c,u,process) and not process['archived']),
                        'manager':bool(manager and not process['archived']),'documents':rows,
                        'demo_folder': str(self.demo_root) if self.demo else ''}
            allowed={'folder_root','title','doc_type','reference','revision','notes','relative_path','original_name','sha256','size'}
            if set(data)!=allowed:raise Error('Les informations du document sont incomplètes ou contiennent des champs inconnus.')
            root = self._folder_root(c, pid)
            if not root or root != data['folder_root']:
                raise Error('Le dossier associé a changé. Actualisez le registre avant d’ajouter le fichier.',409)
            title=text(data,'title',240);doc_type=text(data,'doc_type',100);reference=text(data,'reference',120,False)
            revision=text(data,'revision',40,False);notes=text(data,'notes',2000,False)
            original=data.get('original_name');relative=data.get('relative_path');sha=data.get('sha256')
            if not isinstance(original,str) or not original or len(original)>240 or any(ch in original for ch in '/\\:\x00'):
                raise Error('Nom de fichier invalide.')
            if Path(original).suffix.lower() not in EXTENSIONS:
                raise Error('Ce format de document n’est pas accepté. Les courriels .msg et .eml ne sont pas importés.')
            if not isinstance(relative,str) or len(relative)>1500:
                raise Error('Chemin relatif du document invalide.')
            relative=relative.replace('\\','/')
            parts=relative.split('/')
            try:
                for part in parts:
                    validate_component(part, 'Chemin du document')
            except ValueError as exc:
                raise Error(str(exc)) from exc
            if parts[-1] != original:
                raise Error('Le nom doit correspondre au fichier copié.')
            if not re.fullmatch(r'[0-9a-f]{64}',str(sha or '')):
                raise Error('Empreinte du fichier invalide.')
            size=number(data.get('size'))
            if not 1<=size<=2*1024*1024*1024:raise Error('La taille doit être comprise entre 1 octet et 2 Go.')
            same_path=c.execute('SELECT title,revision,sha256 FROM project_documents WHERE pid=? AND relative_path=?',(pid,relative)).fetchone()
            if same_path:raise Error('Un document existe déjà dans ce chemin. Choisissez un autre indice ou annulez.',409)
            same_hash=c.execute('SELECT title,relative_path FROM project_documents WHERE pid=? AND sha256=? LIMIT 1',(pid,sha)).fetchone()
            if same_hash:raise Error('Le même fichier est déjà enregistré dans ce projet : '+same_hash['title']+'.',409)
            did=c.execute('''INSERT INTO project_documents(pid,title,doc_type,reference,revision,notes,relative_path,original_name,sha256,size,created_by,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',(pid,title,doc_type,reference,revision,notes,relative,original,sha,size,u['id'],stamp())).lastrowid
            self.store.audit(c,u['id'],pid,'Ajout d’un document au registre du projet : '+title)
            row=c.execute('''SELECT d.*,u.name AS author_name FROM project_documents d LEFT JOIN users u ON u.id=d.created_by WHERE d.id=?''',(did,)).fetchone()
            return {'ok':True,'document':dict(row)}

    def cost_designations(self,token,pid=None,label_value=None):
        """Shared designation choices reused across project cost tables."""
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE' if label_value is not None else 'BEGIN')
            u=self.store.user(c,token)
            if label_value is not None:
                if pid is None:raise Error('Espace requis pour ajouter une désignation.')
                self.store.access(c,u,pid,manage=True,write=True)
                if not isinstance(label_value,str) or not label_value.strip() or len(label_value)>200:
                    raise Error('Saisissez une désignation de 1 à 200 caractères.')
                clean=label_value.strip()
                c.execute('INSERT OR IGNORE INTO cost_designations(label,created_by,created) VALUES(?,?,?)',(clean,u['id'],stamp()))
                self.store.audit(c,u['id'],pid,'Ajout à la liste des désignations du portefeuille : '+clean)
            return {'designations':[r['label'] for r in c.execute('SELECT label FROM cost_designations ORDER BY label COLLATE NOCASE')]}

    def project_financials(self,token,pid,data=None):
        """Store the editable cost tree separately from accounting systems."""
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE' if data is not None else 'BEGIN')
            u=self.store.user(c,token)
            process,manager=self.store.access(c,u,pid,write=data is not None)
            row=c.execute('SELECT data,version FROM project_financials WHERE pid=?',(pid,)).fetchone()
            if data is None:
                result=json.loads(row['data']) if row else {'portfolio': '', 'columns': [
                    {'id':'item','label':'Article / désignation','type':'text'},
                    {'id':'planned','label':'Coût prévu (€)','type':'money'},
                    {'id':'ordered','label':'Commandé (€)','type':'money'},
                    {'id':'actual','label':'Coût réel (€)','type':'money'},
                    {'id':'transport','label':'Transport réel (€)','type':'money'}], 'rows': []}
                result['version']=row['version'] if row else 0
                return result
            if not manager:
                raise Error('Seuls le coordinateur et l’administration peuvent modifier le portefeuille.',403)
            if not isinstance(data,dict) or not isinstance(data.get('columns'),list) or not isinstance(data.get('rows'),list):
                raise Error('Le tableau de coûts est incomplet.')
            if len(data['columns'])>40 or len(data['rows'])>3000:
                raise Error('Le tableau est limité à 40 colonnes et 3 000 lignes.')
            columns=[];seen=set()
            for col in data['columns']:
                if not isinstance(col,dict): raise Error('Une colonne est invalide.')
                cid=str(col.get('id',''))
                name=col.get('label','')
                kind=col.get('type','text')
                if not cid or len(cid)>40 or cid in seen or not isinstance(name,str) or not name.strip() or len(name)>80 or kind not in ('text','money'):
                    raise Error('Vérifiez les identifiants, noms et types de colonnes.')
                seen.add(cid);columns.append({'id':cid,'label':name.strip(),'type':kind})
            if not columns or columns[0]['id']!='item':
                raise Error('La première colonne doit rester la désignation.')
            rows=[];row_ids=set()
            for item in data['rows']:
                if not isinstance(item,dict):raise Error('Une ligne est invalide.')
                rid=str(item.get('id',''));parent=item.get('parent') or None;name=item.get('label','');values=item.get('values',{})
                if not rid or len(rid)>40 or rid in row_ids or not isinstance(name,str) or len(name)>300 or not isinstance(values,dict):
                    raise Error('Vérifiez les identifiants et désignations des lignes.')
                row_ids.add(rid)
                clean={str(k):str(v)[:200] for k,v in values.items() if str(k) in seen}
                rows.append({'id':rid,'parent':str(parent) if parent else None,'label':name,'values':clean})
            by_id={r['id']:r for r in rows}
            for item in rows:
                if item['parent'] and item['parent'] not in by_id:raise Error('Une ligne enfant pointe vers une ligne absente.')
                chain=set();cur=item
                while cur and cur['parent']:
                    if cur['id'] in chain:raise Error('La hiérarchie contient une boucle.')
                    chain.add(cur['id']);cur=by_id.get(cur['parent'])
                    if len(chain)>12:raise Error('La hiérarchie est limitée à 12 niveaux.')
            try:
                portfolio=Decimal(str(data.get('portfolio','') or '0').replace(',','.'))
                if not portfolio.is_finite() or not 0 <= portfolio <= Decimal('999999999999'):
                    raise InvalidOperation
                for item in rows:
                    for column in columns:
                        if column['type']=='money':
                            value=Decimal((item['values'].get(column['id'],'') or '0').replace(' ','').replace('\u202f','').replace('\xa0','').replace('€','').replace(',','.'))
                            if not value.is_finite() or abs(value) > Decimal('999999999999'):
                                raise InvalidOperation
            except (InvalidOperation,ValueError):
                raise Error('Un montant du portefeuille ou du tableau est invalide.')
            portfolio=f'{portfolio:.2f}' if portfolio else ''
            clean_data=json.dumps({'portfolio':portfolio,'columns':columns,'rows':rows},ensure_ascii=False,separators=(',',':'))
            version=row['version'] if row else 0
            if number(data.get('version',0))!=version:
                raise Error('Le portefeuille a été modifié. Actualisez avant de réessayer.',409)
            if row:
                c.execute('UPDATE project_financials SET data=?,version=version+1,updated=? WHERE pid=?', (clean_data,stamp(),pid))
                new_version=version+1
            else:
                c.execute('INSERT INTO project_financials(pid,data,version,updated) VALUES(?,?,1,?)',(pid,clean_data,stamp()))
                new_version=1
            self.store.audit(c,u['id'],pid,'Mise à jour du portefeuille et du tableau de coûts')
            return {'ok':True,'version':new_version}
