"""Circuit documentaire indépendant du planning ; transactions et opérations reprenables."""
from __future__ import annotations
import json
import ntpath
import re
import uuid
from datetime import date, datetime
from core import Error, stamp
from quality import FIELDS, _date, _string, _reference, _integer
from document_generation import FORMATS, filename
from shared_files import shared_folder
from word_review import SCHEME
from excel_review import LEGACY_SCHEME as EXCEL_LEGACY_SCHEME
from excel_review import SCHEME as EXCEL_SCHEME, SCHEMES as EXCEL_SCHEMES

ROLES = ('writer', 'verifier', 'approver')
STAGES = ('writing', 'review', 'approval', 'approved')
LABELS = dict(writing='Rédaction', review='Vérification', approval='Approbation', approved='Approuvé')
DATES = dict(writing='written_date', review='verified_date', approval='approved_date')
DUE = dict(writing='writing_due', review='review_due', approval='approval_due')
STATUS = dict(writing='En rédaction', review='En vérification', approval='En approbation', approved='En vigueur')


class DocumentWorkflow:
    def __init__(self, store):
        self.store = store
        with store.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS document_workflows(
                did INTEGER PRIMARY KEY REFERENCES quality_documents(id), data TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS document_operations(
                id TEXT PRIMARY KEY,uid INTEGER NOT NULL REFERENCES users(id),did INTEGER REFERENCES quality_documents(id),
                request_key TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'prepared',
                before_digest TEXT NOT NULL DEFAULT '',after_digest TEXT NOT NULL DEFAULT '',result TEXT NOT NULL DEFAULT '{}',
                created TEXT NOT NULL,updated TEXT NOT NULL,UNIQUE(uid,request_key));
                CREATE TABLE IF NOT EXISTS document_events(id INTEGER PRIMARY KEY,did INTEGER NOT NULL REFERENCES quality_documents(id),
                uid INTEGER REFERENCES users(id),action TEXT NOT NULL,comment TEXT NOT NULL,created TEXT NOT NULL,snapshot TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS document_operations_document ON document_operations(did,state);
                CREATE INDEX IF NOT EXISTS document_events_document ON document_events(did,id);
                CREATE TABLE IF NOT EXISTS document_notifications(id INTEGER PRIMARY KEY,did INTEGER REFERENCES quality_documents(id),
                serial INTEGER NOT NULL,mode TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL,UNIQUE(did,serial));''')
            c.execute('BEGIN IMMEDIATE')
            # NTE devient REG une seule fois, y compris dans les catalogues importés.
            if not c.execute("SELECT 1 FROM document_settings WHERE key='nte_to_reg_v1'").fetchone():
                for row in c.execute('SELECT * FROM quality_documents WHERE doc_type=? ORDER BY id', ('NTE',)).fetchall():
                    old = dict(row); n = store.quality._next(c, 'REG', old['process_code'])
                    ref = _reference('REG', old['process_code'], n)
                    store.quality._reserve(c, old['pid'], ref, old['id'])
                    c.execute('UPDATE quality_documents SET doc_type=?,reference=?,number=?,version=version+1 WHERE id=?', ('REG',ref,n,old['id']))
                    store.quality._history(c, old['pid'], old['id'], dict(old,reference=ref,old_reference=old['reference'],
                        nature='NTE devient REG',reason='Changement de référence'),None,'Migration documentaire',old)
                for row in c.execute('SELECT pid,data FROM quality_settings').fetchall():
                    settings = json.loads(row['data']); types = settings['catalogs']['types']
                    if any(t['code']=='NTE' for t in types):
                        settings['catalogs']['types'] = [t for t in types if t['code']!='NTE']
                        if not any(t['code']=='REG' for t in settings['catalogs']['types']):
                            settings['catalogs']['types'].append(dict(code='REG',label='Registre'))
                        c.execute('UPDATE quality_settings SET data=? WHERE pid IS ?', (json.dumps(settings,ensure_ascii=False),row['pid']))
                c.execute("INSERT INTO document_settings VALUES('nte_to_reg_v1','1')")

            self._backfill_effect_dates(c)

    @staticmethod
    def _effect_date(c, document, workflow):
        stage = workflow['stage']
        if stage == 'approved':
            return document['effect_date'] or workflow.get('approved_date', '')
        if stage == 'review':
            return workflow.get('written_date', '')
        if stage == 'approval':
            return workflow.get('verified_date', '')
        # Une révision ou une demande de corrections ouvre un nouveau cycle de rédaction.
        for event in c.execute(
            "SELECT created,snapshot FROM document_events WHERE did=? "
            "AND action IN ('create : Rédaction','edit : Rédaction','revise : Rédaction','correct : Rédaction') "
            "ORDER BY id", (document['id'],)
        ):
            if json.loads(event['snapshot']).get('cycle') == workflow['cycle']:
                return datetime.fromisoformat(event['created']).astimezone().date().isoformat()
        if workflow['cycle'] == 1:
            return datetime.fromisoformat(document['created_at']).astimezone().date().isoformat()
        return ''

    def _backfill_effect_dates(self, c):
        rows = c.execute(
            "SELECT d.*,w.data AS workflow_data FROM quality_documents d "
            "JOIN document_workflows w ON w.did=d.id WHERE NOT EXISTS ("
            "SELECT 1 FROM document_operations o WHERE o.did=d.id AND o.state IN ('prepared','intent','canceling'))"
        ).fetchall()
        for row in rows:
            workflow = json.loads(row['workflow_data'])
            status = STATUS[workflow['stage']]
            effect_date = row['effect_date'] or self._effect_date(c, row, workflow)
            if (row['status'], row['effect_date']) != (status, effect_date):
                c.execute(
                    'UPDATE quality_documents SET status=?,effect_date=?,version=version+1 WHERE id=?',
                    (status, effect_date, row['id'])
                )

    def options(self, token):
        with self.store.connect() as c:
            user = self.store.user(c, token)
            return dict(users=[dict(r) for r in c.execute('SELECT id,name,email,job_title FROM users WHERE active=1 ORDER BY name')],
                        formats=FORMATS,user_id=user['id'],word_comments=SCHEME,excel_comments=EXCEL_SCHEME,account_functions=True,
                        automatic_effect_date=True,stage_deadlines=True)

    @staticmethod
    def load(c, did):
        row = c.execute('SELECT * FROM document_workflows WHERE did=?', (did,)).fetchone()
        return dict(json.loads(row['data']),version=row['version']) if row else None

    @staticmethod
    def actor(wf):
        return wf[ROLES[STAGES.index(wf['stage'])] + '_id'] if wf['stage'] != 'approved' else None

    def available(self, c, doc, wf):
        if doc['pid'] is not None:
            p = c.execute('SELECT archived FROM processes WHERE id=?',(doc['pid'],)).fetchone()
            if not p or p['archived']: return False
        if wf.get('task_id'):
            task = c.execute('SELECT archived,status FROM tasks WHERE id=?',(wf['task_id'],)).fetchone()
            if not task or task['archived'] or task['status']=='Annulée': return False
        return True

    def snapshot(self, token, did):
        with self.store.connect() as c:
            user = self.store.user(c, token); doc = self.store.quality._document(c,None,did)
            wf = self.load(c,did)
            if not wf: raise Error('Cette fiche est antérieure au circuit documentaire.',409)
            events = [dict(r) for r in c.execute('SELECT e.id,e.action,e.comment,e.created,u.name AS actor FROM document_events e LEFT JOIN users u ON u.id=e.uid WHERE e.did=? ORDER BY e.id DESC',(did,))]
            return dict(document=doc,workflow=wf,events=events,word_comments=SCHEME,excel_comments=EXCEL_SCHEME,stage_deadlines=True,
                        can_act=self.actor(wf)==user['id'] and self.available(c,doc,wf))

    def pending(self, token):
        with self.store.connect() as c:
            u = self.store.user(c,token)
            return [self.operation(r) for r in c.execute("SELECT * FROM document_operations WHERE uid=? AND state IN ('prepared','intent','canceling') ORDER BY created",(u['id'],))]

    @staticmethod
    def operation(row):
        return dict(id=row['id'],state=row['state'],payload=json.loads(row['payload']),
                    before_digest=row['before_digest'],after_digest=row['after_digest'],result=json.loads(row['result']))

    def locked(self, c, did):
        if c.execute("SELECT 1 FROM document_operations WHERE did=? AND state IN ('prepared','intent','canceling')",(did,)).fetchone():
            raise Error('Une opération de fichier est en cours. Son auteur doit la reprendre ou l’annuler.',409)

    def validate_people(self, c, data, meta, previous=None):
        wf = {}
        for role in ROLES:
            uid = _integer(data.get(role+'_id'), role+'_id')
            person = c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
            if not person: raise Error('Choisissez trois intervenants parmi les comptes actifs.')
            if data.get('notify') is True:
                from mailer import email
                try:email(person['email'])
                except ValueError:raise Error('Un intervenant n’a pas d’adresse mail valide. Complétez son compte ou décochez la notification.')
            wf[role+'_id'] = uid; meta[role] = person['name']
            function = (previous or {}).get(role+'_function', '') if (previous or {}).get(role+'_id') == uid else person['job_title']
            if not function:
                raise Error('Complétez la fonction de « '+person['name']+' » dans Administration → Comptes.')
            wf[role+'_function'] = _string(function,role+'_function',True,200)
        if meta['process_code'] in ('CON','SIMU','FAB') and len({wf[r+'_id'] for r in ROLES}) != 3:
            raise Error('Conception, Simulation et Fabrication exigent trois personnes distinctes.')
        if any(key in data for key in DUE.values()):
            # Les anciens clients envoient les trois échéances dans le formulaire.
            for key in DUE.values():
                wf[key] = _date(data.get(key, ''), key, True)
            if not wf['writing_due'] <= wf['review_due'] <= wf['approval_due']:
                raise Error('Les échéances doivent suivre l’ordre rédaction, vérification, approbation.')
        else:
            for key in DUE.values():
                wf[key] = (previous or {}).get(key, '')
        if type(data.get('notify',False)) is not bool: raise Error('Option de notification invalide.')
        wf['notify'] = data.get('notify',False)
        return wf

    def prepare(self, token, data):
        key = _string(data.get('request_key',''),'request_key',True,100)
        kind = data.get('kind','create')
        if kind not in ('create','edit','revise','advance','correct','protect'): raise Error('Opération documentaire inconnue.')
        comments = data.get('word_comments')
        if comments not in (None, SCHEME): raise Error('Version du mode commentaires Word inconnue. Mettez le client à jour.',409)
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE'); u = self.store.user(c,token); q = self.store.quality
            previous = c.execute('SELECT * FROM document_operations WHERE uid=? AND request_key=?',(u['id'],key)).fetchone()
            if previous: return self.operation(previous)
            old = q._document(c,None,_integer(data.get('document_id'),'document_id')) if kind!='create' else None
            oldwf = self.load(c,old['id']) if old else None
            if oldwf and oldwf.get('content_scheme') == SCHEME and comments != SCHEME:
                raise Error('Ce circuit utilise les commentaires Word. Mettez le client Tech Process à jour.',409)
            if old:
                if not oldwf: raise Error('Cette fiche importée ne possède pas de fichier généré par le circuit.',409)
                self.locked(c,old['id']); q._version(data,old)
                if data.get('workflow_version') != oldwf['version']: raise Error('Le circuit a changé. Rechargez la fiche.',409)
                if not self.available(c,old,oldwf): raise Error('Le contexte documentaire est archivé ou annulé.',409)
            if kind in ('advance','correct','protect'):
                if self.actor(oldwf) != u['id']: raise Error('Cette action est réservée à l’intervenant de l’étape active.',403)
                meta = dict(old); wf = dict(oldwf); stage = wf['stage']
                if stage=='approved': raise Error('Le document est déjà approuvé.',409)
                if kind == 'protect':
                    supported = wf['format'] == 'xlsx' or (wf['format'] == 'docx' and comments == SCHEME)
                    if stage not in ('review','approval') or not supported:
                        raise Error('Le mode commentaires est réservé à la vérification et à l’approbation.')
                    comment = ''
                elif kind=='correct':
                    if stage=='writing': raise Error('La rédaction est déjà active.')
                    comment = _string(data.get('comment',''),'comment',True,2000)
                    wf.update(stage='writing',cycle=wf['cycle']+1)
                    for field in DATES.values(): wf[field]=''
                else:
                    comment = ''
                    next_stage = STAGES[STAGES.index(stage) + 1]
                    if next_stage in ('review', 'approval'):
                        field = DUE[next_stage]
                        deadline = data.get('next_due', wf.get(field, ''))
                        if not deadline:
                            raise Error(f'Renseignez l’échéance de {LABELS[next_stage].lower()} avant de transmettre.')
                        wf[field] = _date(deadline, field, True)
                    wf[DATES[stage]] = date.today().isoformat()
                    wf['stage'] = next_stage
                if kind != 'protect': wf['serial'] += 1
            else:
                meta = q._metadata(dict(data,status='En rédaction',effect_date='',location=(old or {}).get('location','')),q._get_settings(c,None),old)
                for field in ('title','indice','classification'):
                    if not meta[field]: raise Error('Tous les champs documentaires sont obligatoires.')
                if old and kind=='edit' and meta['indice'] != old['indice']: raise Error('Utilisez Nouvelle révision pour changer l’indice.')
                if old and kind=='revise' and meta['indice'].upper()==old['indice'].upper(): raise Error('Choisissez un nouvel indice.')
                wf = self.validate_people(c,data,meta,oldwf if kind=='edit' else None)
                fmt = data.get('format',(oldwf or {}).get('format','docx'))
                if fmt not in FORMATS.get(meta['doc_type'],()): raise Error('Ce type ne possède pas de trame pour ce format.')
                if old and (meta['doc_type'] != old['doc_type'] or fmt != oldwf['format']):
                    raise Error('Le type et le format du fichier existant sont conservés ; créez un nouveau document pour les changer.')
                task_id = (oldwf or {}).get('task_id') or data.get('task_id')
                delivery = data.get('delivery',(oldwf or {}).get('delivery',False))
                if type(delivery) is not bool: raise Error('Rôle du document invalide.')
                pid = old['pid'] if old else None
                if task_id:
                    task, _ = self.store.task_access(c,u,_integer(task_id,'task_id'),not bool(old))
                    if task['status'] in ('Terminée','Annulée'):
                        if not old: raise Error('Choisissez une tâche active.')
                        delivery = False; task_id = None
                    elif delivery and task['assignee'] != wf['writer_id']:
                        raise Error('Pour un livrable, le rédacteur est le responsable de la tâche existante.')
                    if task_id: pid = task['pid']
                wf.update(format=fmt,task_id=task_id,delivery=delivery,
                          stage='writing',cycle=(oldwf or {}).get('cycle',0)+1,serial=(oldwf or {}).get('serial',0)+1,
                          written_date='',verified_date='',approved_date='')
                if old and kind=='edit':
                    # Metadata corrections keep a completed step only when its substantive inputs did not change.
                    restart = any(meta[k] != old[k] for k in ('title','process_code','classification')) or any(wf[k]!=oldwf.get(k) for k in [r+'_id' for r in ROLES]+[r+'_function' for r in ROLES])
                    if not restart:
                        for k in ('stage','cycle','serial','written_date','verified_date','approved_date'): wf[k]=oldwf[k]
                        if wf['notify'] and not oldwf['notify'] and wf['stage']!='approved': wf['serial']+=1
                pair_changed = old and meta['process_code'] != old['process_code']
                n = q._next(c,meta['doc_type'],meta['process_code']) if not old or pair_changed else old['number']
                ref = _reference(meta['doc_type'],meta['process_code'],n)
                if not old or pair_changed: q._reserve(c,pid,ref)
                meta.update(pid=pid,reference=ref,number=n)
                comment = _string(data.get('comment',''),'comment',kind=='revise',2000)
                wf['revision_description']=comment if kind=='revise' else (oldwf or {}).get('revision_description','Création initiale')
                wf['revision_sequence']=(oldwf or {}).get('revision_sequence',1)+(1 if kind=='revise' else 0)
            meta['status'] = STATUS[wf['stage']]
            # La date est fixée dans le même payload que le fichier ; une reprise la conserve.
            if oldwf and oldwf['stage'] == wf['stage'] and oldwf['cycle'] == wf['cycle']:
                meta['effect_date'] = old['effect_date'] or self._effect_date(c, old, oldwf)
            else:
                meta['effect_date'] = date.today().isoformat()
                if wf['stage'] != 'writing':
                    meta['effect_date'] = self._effect_date(c, {'effect_date': ''}, wf)
            use_comments = comments == SCHEME and wf['format'] == 'docx'
            use_excel = wf['format'] == 'xlsx' and (
                wf['stage'] != 'writing' or (oldwf or {}).get('content_scheme') in EXCEL_SCHEMES
            )
            process = next((r['label'] for r in q._get_settings(c,None)['catalogs']['processes'] if r['code']==meta['process_code']),meta['process_code'])
            meta.update({k:v for k,v in wf.items() if k not in ('version',)})
            meta.update(process_label=process,revision_description=wf.get('revision_description','Création initiale'),operation_kind=kind)
            meta['word_comments'] = use_comments
            meta['excel_protection'] = use_excel
            folder = shared_folder(data.get('folder',ntpath.dirname(old['location']) if old else ''))
            try: destination = ntpath.join(folder,filename(meta))
            except ValueError as error: raise Error(str(error))
            if kind in ('advance','correct','protect'): destination = old['location']
            meta['location'] = destination
            payload = dict(kind=kind,meta=meta,workflow=wf,old=old,old_workflow=oldwf,
                           source=old['location'] if old else '',destination=destination,comment=comment,word_comments=use_comments,excel_comments=use_excel,
                           register_data={k:data[k] for k in ('layout_version','register_values') if k in data})
            if use_excel:
                payload['excel_scheme'] = EXCEL_SCHEME
            ident = str(uuid.uuid4()); now = stamp()
            c.execute('INSERT INTO document_operations(id,uid,did,request_key,payload,created,updated) VALUES(?,?,?,?,?,?,?)',
                      (ident,u['id'],old['id'] if old else None,key,json.dumps(payload,ensure_ascii=False),now,now))
            return self.operation(c.execute('SELECT * FROM document_operations WHERE id=?',(ident,)).fetchone())

    def update_operation(self, token, ident, action, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE'); u=self.store.user(c,token)
            row=c.execute('SELECT * FROM document_operations WHERE id=? AND uid=?',(ident,u['id'])).fetchone()
            if not row: raise Error('Opération introuvable pour ce compte.',404)
            op=self.operation(row); p=op['payload']; old=p['old']; wf=p['workflow']; meta=p['meta']
            if row['state']=='committed': return op
            if row['state']=='canceled':
                if action=='cancel': return op
                raise Error('Opération annulée.',409)
            if action=='cancel':
                state='canceled' if data.get('rollback_complete') is True else 'canceling'
                c.execute('UPDATE document_operations SET state=?,updated=? WHERE id=?',(state,stamp(),ident))
            elif action=='intent':
                if row['state']=='canceling': raise Error('L’annulation de cette opération doit être terminée.',409)
                before=data.get('before_digest',''); after=data.get('after_digest','')
                if not isinstance(before,str) or not isinstance(after,str) or not re.fullmatch('[0-9a-f]{64}',after) or (before and not re.fullmatch('[0-9a-f]{64}',before)):
                    raise Error('Empreintes de fichier invalides.')
                if bool(before) != bool(old): raise Error('Le fichier source est requis pour cette opération.')
                scheme = SCHEME if p.get('word_comments') else ''
                if p.get('excel_comments'):
                    scheme = p.get('excel_scheme', EXCEL_LEGACY_SCHEME)
                if scheme:
                    office = 'Word' if scheme == SCHEME else 'Excel'
                    content = data.get(office.lower() + '_content')
                    valid_digest = lambda value: isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value)
                    if not isinstance(content,dict) or content.get('scheme') != scheme or not valid_digest(content.get('after')) or (old and not valid_digest(content.get('before'))) or (not old and content.get('before') != ''):
                        raise Error(f'Empreinte du contenu {office} requise. Mettez le client Tech Process à jour.',409)
                    check = old and p['old_workflow']['stage'] in ('review','approval','approved') and wf['stage'] != 'writing'
                    if check:
                        previous = p['old_workflow']
                        known_schemes = EXCEL_SCHEMES if p.get('excel_comments') else (SCHEME,)
                        if previous.get('content_scheme') in known_schemes:
                            same = content['before'] == previous.get('content_digest')
                        else:
                            same = before == previous['file_digest']
                        if not same:
                            raise Error('Le contenu du document a changé depuis la dernière étape. Demandez des corrections pour revenir en rédaction. Les commentaires seuls sont autorisés.',409)
                    if row['state'] == 'intent' and p.get('content_after') != content['after']:
                        raise Error('Cette opération possède déjà une autre empreinte de contenu.',409)
                    p['content_after'] = content['after']
                    c.execute('UPDATE document_operations SET payload=? WHERE id=?',(json.dumps(p,ensure_ascii=False),ident))
                elif old and p['kind']=='advance' and p['old_workflow']['stage'] in ('review','approval') and before!=p['old_workflow']['file_digest']:
                    raise Error('Le fichier a changé depuis la dernière étape. Demandez des corrections pour reprendre sa vérification.',409)
                if row['state']=='intent' and (before!=row['before_digest'] or after!=row['after_digest']): raise Error('Cette opération possède déjà une autre empreinte.',409)
                c.execute("UPDATE document_operations SET state='intent',before_digest=?,after_digest=?,updated=? WHERE id=?",(before,after,stamp(),ident))
            elif action=='commit':
                if row['state']!='intent' or data.get('after_digest')!=row['after_digest']: raise Error('Le fichier doit être créé et confirmé avant l’enregistrement.',409)
                if old:
                    current=self.store.quality._document(c,None,old['id']); currentwf=self.load(c,old['id'])
                    if current['version']!=old['version'] or currentwf['version']!=p['old_workflow']['version']:
                        raise Error('La fiche a changé pendant l’opération ; reprenez cette opération avant de continuer.',409)
                    if not self.available(c,current,currentwf): raise Error('Le contexte documentaire est archivé ou annulé.',409)
                    if p['kind'] in ('advance','correct','protect') and self.actor(currentwf)!=u['id']: raise Error('L’intervenant actif a changé.',403)
                if wf.get('task_id'):
                    task,_=self.store.task_access(c,u,wf['task_id'],p['kind']=='create')
                    if task['archived'] or task['status']=='Annulée': raise Error('La tâche associée est archivée ou annulée.',409)
                    if wf['delivery'] and task['assignee']!=wf['writer_id']: raise Error('Le responsable de la tâche a changé.',409)
                for role in ROLES:
                    if not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(wf[role+'_id'],)).fetchone(): raise Error('Un intervenant a été désactivé. Corrigez la fiche.',409)
                q=self.store.quality; now=stamp(); did=old['id'] if old else None
                if old:
                    c.execute('UPDATE quality_documents SET reference=?,number=?,'+','.join(k+'=?' for k in FIELDS)+',version=version+1,updated_at=? WHERE id=?',
                              (meta['reference'],meta['number'],*(meta[k] for k in FIELDS),now,did))
                else:
                    did=c.execute('INSERT INTO quality_documents(pid,reference,number,'+','.join(FIELDS)+',created_by,created_at,updated_at) VALUES('+','.join('?' for _ in range(len(FIELDS)+6))+')',
                                  (meta['pid'],meta['reference'],meta['number'],*(meta[k] for k in FIELDS),u['id'],now,now)).lastrowid
                q._reserve(c,meta['pid'],meta['reference'],did)
                wf=dict(wf,file_digest=row['after_digest']); wf.pop('version',None)
                if p.get('word_comments') or p.get('excel_comments'):
                    scheme = SCHEME if p.get('word_comments') else p.get('excel_scheme', EXCEL_LEGACY_SCHEME)
                    wf.update(content_scheme=scheme,content_digest=p['content_after'])
                c.execute('INSERT INTO document_workflows(did,data) VALUES(?,?) ON CONFLICT(did) DO UPDATE SET data=excluded.data,version=version+1',(did,json.dumps(wf,ensure_ascii=False)))
                if wf.get('task_id'):
                    link=c.execute('INSERT OR IGNORE INTO quality_task_links(tid,did,created_by,created_at) VALUES(?,?,?,?)',(wf['task_id'],did,u['id'],now))
                    if link.rowcount:c.execute('UPDATE tasks SET version=version+1 WHERE id=?',(wf['task_id'],))
                if old and (p['kind']=='revise' or old['reference']!=meta['reference']):
                    q._history(c,meta['pid'],did,dict(meta,old_reference=old['reference'],nature=p['comment'] or 'Changement de référence',reason='Révision'),u['id'],u['name'],old)
                self.store.register.save_native(c,u,meta['pid'],did,p.get('register_data',{}))
                c.execute('INSERT INTO document_events(did,uid,action,comment,created,snapshot) VALUES(?,?,?,?,?,?)',
                          (did,u['id'],('Mode commentaires' if p['kind']=='protect' else p['kind'])+' : '+LABELS[wf['stage']],p['comment'],now,json.dumps(dict(meta,**wf),ensure_ascii=False)))
                self.store.audit(c,u['id'],meta['pid'],'Document '+meta['reference']+' — '+LABELS[wf['stage']])
                if wf['stage']=='approved' and wf.get('delivery') and wf.get('task_id'):
                    t=c.execute('SELECT * FROM tasks WHERE id=?',(wf['task_id'],)).fetchone()
                    # Do not close a broader task carrying several expected deliverables prematurely.
                    other=False
                    for r in c.execute('SELECT did,data FROM document_workflows WHERE did<>?',(did,)):
                        w=json.loads(r['data'])
                        if w.get('task_id')==t['id'] and w.get('delivery') and w['stage']!='approved': other=True
                    predecessor=c.execute('SELECT status FROM tasks WHERE id=?',(t['predecessor'],)).fetchone() if t['predecessor'] else None
                    if not other and (not predecessor or predecessor['status']=='Terminée') and t['status'] not in ('Terminée','Annulée'):
                        c.execute("UPDATE tasks SET status='Terminée',progress=100,version=version+1 WHERE id=?",(t['id'],))
                        self.store.audit(c,u['id'],meta['pid'],'Tâche terminée après approbation du livrable '+meta['reference'])
                if p['kind'] != 'protect': self.notify(c,did,wf)
                result=dict(ok=True,id=did,reference=meta['reference'])
                c.execute("UPDATE document_operations SET did=?,state='committed',result=?,updated=? WHERE id=?",(did,json.dumps(result),now,ident))
            else: raise Error('Action inconnue.')
            return self.operation(c.execute('SELECT * FROM document_operations WHERE id=?',(ident,)).fetchone())

    def notify(self,c,did,wf):
        from document_mail import enqueue
        enqueue(self.store,c,did,wf)

    def dashboard(self,c,uid):
        standalone=[]; merged={}
        for row in c.execute('SELECT q.*,w.data AS workflow_data,w.version AS workflow_version FROM document_workflows w JOIN quality_documents q ON q.id=w.did'):
            doc=dict(row); wf=json.loads(doc.pop('workflow_data')); wf['version']=doc.pop('workflow_version')
            if self.actor(wf)!=uid or not self.available(c,doc,wf): continue
            item=dict(id=doc['id'],reference=doc['reference'],title=doc['title'],location=doc['location'],
                      stage=wf['stage'],action=LABELS[wf['stage']],due=wf[DUE[wf['stage']]],workflow=wf)
            t=c.execute('SELECT * FROM tasks WHERE id=?',(wf.get('task_id'),)).fetchone()
            if wf.get('delivery') and t and t['assignee']==uid and not t['archived'] and t['status'] not in ('Terminée','Annulée'):
                merged.setdefault(t['id'],[]).append(item)
            else: standalone.append(item)
        return standalone,merged
