"""Registre documentaire : métadonnées déclarées, sans fichiers ni circuit de validation.

Les compteurs et les références sont communs à tous les espaces de la base.
Une consultation ne persiste jamais les valeurs par défaut.
"""
from __future__ import annotations

import calendar
import json
import re
import sqlite3
from datetime import date

from core import Error, stamp
from document_naming import document_name, DOCUMENT_REQUIRED
from document_statuses import migrate_statuses, normalize_status, normalize_statuses


STATUSES = ('En vigueur', 'En rédaction', 'En approbation', 'En vérification', 'Obsolète')
CODE = re.compile(r'[A-Z0-9][A-Z0-9&_.]{0,31}\Z')
MAX_ROWS = 5000
MAX_NUMBER = 999999999
FIELDS = ('doc_type', 'process_code', 'title', 'indice', 'effect_date', 'writer',
          'verifier', 'approver', 'status', 'classification', 'location', 'review_months_override')
LIMITS = {'title': 500, 'indice': 40, 'writer': 200, 'verifier': 200, 'approver': 200,
          'status': 80, 'classification': 80, 'location': 2000,
          'nature': 500, 'reason': 500, 'actor_name': 200, 'reference': 100}


def default_settings():
    """Retourne des catalogues génériques indépendants, sans données nominatives."""
    processes = [
        ('PIL', 'Pilotage'), ('STR', 'Stratégie'), ('AMC', 'Amélioration continue'),
        ('RSE', 'RSE'), ('SMQ', 'SMQ'),
        ('CHIF', 'Chiffrage'), ('CON', 'Conception'), ('SIMU', 'Simulation'),
        ('ETAG', 'Étalonnage Générateur'), ('FORM', 'Formation Externe'), ('VPC', 'Vente de produits catalogue'),
        ('FAB', 'Fabrication'), ('LIV', 'Livraison'), ('ESS', 'Essai'),
        ('MNTG', 'Montage'), ('ADM', 'Administratif / Finance'), ('QUA', 'Qualité'),
        ('ACH', 'Achat'), ('RH', 'RH'), ('CPT', 'Comptabilité'),
        ('COMM', 'Communication'), ('R&D', 'R&D'),
        ('SI', 'Systèmes d’information')]
    types = [('PO', 'Politique'), ('MA', 'Manuel'), ('PR', 'Procédure'),
             ('IT', 'Instruction de Travail'), ('FOR', 'Formulaire / Trame'), ('REG', 'Registre'),
             ('FTE', 'Fiche technique')]
    return {'review_months': 36, 'catalogs': {
        'processes': [dict(code=c, label=l) for c, l in processes],
        'types': [dict(code=c, label=l) for c, l in types],
        'statuses': list(STATUSES),
        'classifications': ['Public', 'Interne', 'DR', 'Confidentiel'],
        'reasons': ['Création', 'Révision', 'Revue périodique', 'Suite NC ou réclamation',
                    'Suite audit', 'Évolution réglementaire ou normative',
                    "Changement d'organisation", 'Changement de référence',
                    'Mise en obsolescence'],
        'people': []},
        'cover': {key: '' for key in ('title', 'reference', 'indice', 'effect_date',
                                     'classification', 'writer', 'verifier', 'approver')}}


def effective_date(status, old=None):
    """Date serveur à la mise en vigueur ; les dates historiques restent conservées."""
    if old and (status != 'En vigueur' or old['status'] == 'En vigueur'):
        return old['effect_date']
    return date.today().isoformat() if status == 'En vigueur' else ''


def next_index(value):
    """Suggestion VBA : A…Z (Z → AA) ou entier ; les autres indices restent manuels."""
    if not isinstance(value, str) or len(value) > 40:
        return ''
    value = value.strip().upper()
    if re.fullmatch(r'[0-9]+', value):
        return str(int(value) + 1)
    if re.fullmatch(r'[A-Z]', value):
        return 'AA' if value == 'Z' else chr(ord(value) + 1)
    return ''


def _object(value, label='données'):
    if type(value) is not dict:
        raise Error('Un objet est attendu pour les ' + label + '.')
    return value


def _string(value, key, required=False, limit=None):
    limit = limit or LIMITS.get(key, 500)
    if type(value) is not str or len(value) > limit or '\x00' in value:
        raise Error(f'Le champ « {key} » doit être un texte de {limit} caractères maximum.')
    value = value.strip()
    if required and not value:
        raise Error(f'Le champ « {key} » est obligatoire.')
    return value


def _integer(value, label, minimum=1, maximum=MAX_NUMBER):
    if type(value) is not int or not minimum <= value <= maximum:
        raise Error(f'Le champ « {label} » doit être un entier entre {minimum} et {maximum}.')
    return value


def _date(value, key='effect_date', required=False):
    value = _string(value, key, required, 10)
    if value:
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            raise Error(f'Le champ « {key} » doit être une date ISO valide (AAAA-MM-JJ).')
    return value


def _code(value, key):
    value = _string(value, key, True, 32)
    if not CODE.fullmatch(value):
        raise Error(f'Code « {key} » invalide (majuscules, chiffres, &, _ et . autorisés).')
    return value


def _reference(doc_type, process_code, number):
    return f'{doc_type}-{process_code}-{number:03d}'


def _parse_reference(value):
    value = _string(value, 'reference', True)
    parts = value.split('-')
    if len(parts) != 3 or not re.fullmatch(r'[0-9]{3,9}', parts[2]):
        raise Error('Une référence de la forme TYPE-PROCESSUS-001 est attendue.')
    kind, process = _code(parts[0], 'doc_type'), _code(parts[1], 'process_code')
    return value, kind, process, _integer(int(parts[2]), 'number')


def _settings(data):
    data = _object(data, 'paramètres')
    months = _integer(data.get('review_months'), 'review_months', 1, 1200)
    raw = _object(data.get('catalogs'), 'catalogues')
    catalogs = {}
    for key in ('processes', 'types'):
        rows = raw.get(key)
        if type(rows) is not list or not 1 <= len(rows) <= 200:
            raise Error(f'Le catalogue « {key} » doit contenir entre 1 et 200 codes.')
        items, seen = [], set()
        for row in rows:
            row = _object(row, key)
            code = _code(row.get('code'), key)
            if code in seen:
                raise Error(f'Code dupliqué dans « {key} » : {code}.')
            seen.add(code)
            items.append({'code': code, 'label': _string(row.get('label'), 'label', True, 200)})
        catalogs[key] = items
    for key in ('statuses', 'classifications', 'reasons', 'people'):
        rows = raw.get(key)
        if type(rows) is not list or len(rows) > 500 or (key != 'people' and not rows):
            raise Error(f'Catalogue « {key} » invalide (500 valeurs maximum).')
        limit = 500 if key == 'reasons' else 80 if key == 'classifications' else 200
        values = [_string(row, key, True, limit) for row in rows]
        if len(values) != len(set(values)):
            raise Error(f'Valeur dupliquée dans « {key} ».')
        catalogs[key] = normalize_statuses(values) if key == 'statuses' else values
    # Le cycle documentaire est celui du registre Excel : cinq états déclaratifs.
    if set(catalogs['statuses']) != set(STATUSES):
        raise Error('Le registre utilise les cinq statuts documentaires prédéfinis.')
    cover_raw = _object(data.get('cover'), 'informations de couverture')
    cover = {k: (_date(cover_raw.get(k, '')) if k == 'effect_date'
                 else _string(cover_raw.get(k, ''), k))
             for k in ('title', 'reference', 'indice', 'effect_date', 'classification', 'writer', 'verifier', 'approver')}
    if cover['classification'] and cover['classification'] not in catalogs['classifications']:
        raise Error('Classement de couverture absent du catalogue.')
    return {'review_months': months, 'catalogs': catalogs, 'cover': cover}


class QualityStore:
    def __init__(self, store):
        self.store = store
        with store.connect() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS quality_settings(
                    pid INTEGER PRIMARY KEY REFERENCES processes(id),data TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS quality_documents(
                    id INTEGER PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),
                    reference TEXT NOT NULL UNIQUE,doc_type TEXT NOT NULL,process_code TEXT NOT NULL,
                    number INTEGER NOT NULL,title TEXT NOT NULL,indice TEXT NOT NULL,effect_date TEXT NOT NULL,
                    writer TEXT NOT NULL,approver TEXT NOT NULL,status TEXT NOT NULL,classification TEXT NOT NULL,
                    location TEXT NOT NULL,version INTEGER NOT NULL DEFAULT 1,
                    created_by INTEGER NOT NULL REFERENCES users(id),created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS quality_counters(
                    doc_type TEXT NOT NULL,process_code TEXT NOT NULL,last_number INTEGER NOT NULL,
                    PRIMARY KEY(doc_type,process_code));
                CREATE TABLE IF NOT EXISTS quality_references(
                    reference TEXT PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),
                    document_id INTEGER REFERENCES quality_documents(id),doc_type TEXT NOT NULL,
                    process_code TEXT NOT NULL,number INTEGER NOT NULL,
                    UNIQUE(doc_type,process_code,number));
                CREATE TABLE IF NOT EXISTS quality_history(
                    id INTEGER PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),
                    document_id INTEGER REFERENCES quality_documents(id),reference TEXT NOT NULL,
                    old_reference TEXT NOT NULL DEFAULT '',indice TEXT NOT NULL,effect_date TEXT NOT NULL,
                    nature TEXT NOT NULL,reason TEXT NOT NULL,writer TEXT NOT NULL,approver TEXT NOT NULL,
                    actor_id INTEGER REFERENCES users(id),actor_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,old_snapshot TEXT NOT NULL DEFAULT '{}',
                    title TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS quality_task_links(
                    tid INTEGER NOT NULL REFERENCES tasks(id),
                    did INTEGER NOT NULL REFERENCES quality_documents(id),
                    created_by INTEGER REFERENCES users(id),created_at TEXT NOT NULL,
                    PRIMARY KEY(tid,did));
                CREATE INDEX IF NOT EXISTS quality_task_links_did ON quality_task_links(did);
                CREATE TABLE IF NOT EXISTS document_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS legacy_cleanup_pending(storage TEXT PRIMARY KEY);
                CREATE INDEX IF NOT EXISTS quality_documents_pid ON quality_documents(pid);
                CREATE INDEX IF NOT EXISTS quality_history_pid ON quality_history(pid);
                CREATE INDEX IF NOT EXISTS quality_references_pid ON quality_references(pid);
            ''')
            c.execute('BEGIN IMMEDIATE')
            if 'title' not in {row['name'] for row in c.execute('PRAGMA table_info(quality_history)')}:
                c.execute("ALTER TABLE quality_history ADD COLUMN title TEXT NOT NULL DEFAULT ''")

            for table in ('quality_documents', 'quality_history'):
                if 'verifier' not in {row['name'] for row in c.execute(f'PRAGMA table_info({table})')}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN verifier TEXT NOT NULL DEFAULT ''")
            if 'review_months_override' not in {row['name'] for row in c.execute('PRAGMA table_info(quality_documents)')}:
                c.execute('ALTER TABLE quality_documents ADD COLUMN review_months_override INTEGER')
            document_columns = {
                row['name'] for row in c.execute('PRAGMA table_info(quality_documents)')
            }
            for column in ('writer_user_id', 'verifier_user_id', 'approver_user_id'):
                if column not in document_columns:
                    c.execute(
                        f'ALTER TABLE quality_documents '
                        f'ADD COLUMN {column} INTEGER REFERENCES users(id)'
                    )
            migrate_statuses(c, stamp())

    def _access(self, c, token, pid, write=False, manage=False):
        u = self.store.user(c, token)
        if pid is None:
            return u, dict(id=None, title='Registre qualité', archived=0), True
        _integer(pid, 'pid')
        p, manager = self.store.access(c, u, pid, manage, write=write)
        if write and p['archived']:
            raise Error('Cet espace est archivé. Restaurez-le avant de le modifier.', 409)
        return u, p, manager

    def _get_settings(self, c, pid):
        row = c.execute('SELECT data FROM quality_settings WHERE pid IS ?', (pid,)).fetchone()
        if row:
            return json.loads(row['data'])
        if pid is None:
            from registry_migration import merge_settings
            return merge_settings(json.loads(r['data']) for r in c.execute('SELECT data FROM quality_settings ORDER BY pid'))
        return default_settings()

    def _document(self, c, pid, did):
        _integer(did, 'id')
        row = c.execute('SELECT * FROM quality_documents WHERE id=? AND (? IS NULL OR pid=?)', (did, pid, pid)).fetchone()
        if not row:
            raise Error('Fiche documentaire introuvable dans cet espace.', 404)
        return dict(row)

    @staticmethod
    def _ids(values):
        if type(values) is not list or len(values) > MAX_ROWS:
            raise Error('Une liste de 5000 associations maximum est attendue.')
        result = {_integer(value, 'association') for value in values}
        if len(result) != len(values):
            raise Error('Une association ne peut pas être répétée.')
        return result

    @staticmethod
    def _task_ids(c, did):
        return [r[0] for r in c.execute('SELECT tid FROM quality_task_links WHERE did=? ORDER BY tid', (did,))]

    def _replace_tasks(self, c, user, pid, did, values):
        if pid is None:
            pid = self._document(c, None, did)['pid']
        desired, existing = self._ids(values), set(self._task_ids(c, did))
        # Ne contrôle que les changements : les liens de tâches archivées restent consultables.
        for tid in desired ^ existing:
            task, _ = self.store.task_access(c, user, tid, edit=True)
            if task['pid'] != pid:
                raise Error('Le document et la tâche doivent appartenir au même espace.', 403)
        for tid in existing - desired:
            c.execute('DELETE FROM quality_task_links WHERE tid=? AND did=?', (tid, did))
        for tid in desired - existing:
            c.execute('INSERT INTO quality_task_links(tid,did,created_by,created_at) VALUES(?,?,?,?)',
                      (tid, did, user['id'], stamp()))
        for tid in desired ^ existing:
            c.execute('UPDATE tasks SET version=version+1 WHERE id=?', (tid,))
            self.store.audit(c, user['id'], pid,
                             f'Association documentaire modifiée : tâche #{tid}, fiche #{did}')

    def link_task(self, token, tid, data):
        """Remplacement atomique des liens d'une tâche, sans transfert de fichier."""
        data = _object(data)
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user = self.store.user(c, token)
            task, _ = self.store.task_access(c, user, _integer(tid, 'tid'), edit=True)
            self._version(data, task)
            desired = self._ids(data.get('document_ids'))
            existing = {r[0] for r in c.execute('SELECT did FROM quality_task_links WHERE tid=?', (tid,))}
            # Valide la totalité avant toute écriture ; aucun lien entre espaces.
            for did in desired:
                self._document(c, task['pid'], did)
            if 'project_document_ids' in data:
                process, _ = self.store.access(c, user, task['pid'])
                self.store.project_tools.replace_task_links(
                    c, user, task, process, self._ids(data['project_document_ids']))
            for did in desired ^ existing:
                self.store.workflow.locked(c,did)
                current = set(self._task_ids(c, did))
                current.add(tid) if did in desired else current.discard(tid)
                self._replace_tasks(c, user, task['pid'], did, sorted(current))
                wf=self.store.workflow.load(c,did)
                if did not in desired and wf and wf.get('task_id')==tid:
                    wf.update(task_id=None,delivery=False);wf.pop('version',None)
                    c.execute('UPDATE document_workflows SET data=?,version=version+1 WHERE did=?',(json.dumps(wf,ensure_ascii=False),did))
                c.execute('UPDATE quality_documents SET version=version+1,updated_at=? WHERE id=?', (stamp(), did))
            return {'ok': True, 'document_ids': sorted(desired),
                    'version': c.execute('SELECT version FROM tasks WHERE id=?', (tid,)).fetchone()[0]}

    def location(self, token, pid, did):
        with self.store.connect() as c:
            self._access(c, token, pid)
            doc = self._document(c, pid, did)
            if not doc['location']:
                raise Error('Aucun fichier renseigné. Complétez « Emplacement GED / lien » dans le registre qualité.')
            from shared_files import shared_path
            return {'id': did, 'reference': doc['reference'], 'location': shared_path(doc['location'])}

    def document_register(self, token, pid):
        with self.store.connect() as c:
            user, space, _ = self._access(c, token, pid)
            can_edit = not space['archived'] and self.store.can_write(c,user,space)
        snapshot = self.snapshot(token, None)
        snapshot['documents'] = [d for d in snapshot['documents'] if d['pid'] == pid]
        snapshot['process'], snapshot['can_edit'] = space, can_edit
        snapshot['structure'] = self.store.register.snapshot(token, None)
        return snapshot

    def assign_documents(self, token, pid, data):
        _integer(pid, 'pid')
        data = _object(data)
        desired = self._ids(data.get('document_ids'))
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user, _, _ = self._access(c, token, pid, write=True)
            documents = [self._document(c, None, did) for did in sorted(desired)]
            for doc in documents:
                self.store.workflow.locked(c,doc['id'])
                if doc['pid'] is not None and doc['pid'] != pid:
                    raise Error('Ce document est déjà affecté à un autre espace et ne peut pas être réutilisé.', 409)
            added = []
            for doc in documents:
                if doc['pid'] is None:
                    c.execute('UPDATE quality_documents SET pid=?,version=version+1,updated_at=? WHERE id=?',
                              (pid, stamp(), doc['id']))
                    self.store.audit(c,user['id'],pid,'Ajout au registre documentaire : '+doc['reference'])
                    added.append(doc['id'])
            return dict(ok=True, added=added)

    def _metadata(self, data, settings, old=None):
        data = _object(data)
        values = {key: data.get(key, old[key] if old else
                                 ('En rédaction' if key == 'status' else
                                  None if key == 'review_months_override' else ''))
                  for key in FIELDS}
        values['doc_type'] = _code(values['doc_type'], 'doc_type')
        values['process_code'] = _code(values['process_code'], 'process_code')
        for key in FIELDS:
            if key in ('doc_type', 'process_code'):
                continue
            if key == 'review_months_override':
                values[key] = (None if values[key] in ('', None)
                               else _integer(values[key], key, 1, 1200))
            else:
                values[key] = _date(values[key]) if key == 'effect_date' else _string(values[key], key, key == 'title')
        values['status'] = normalize_status(values['status'])
        cat = settings['catalogs']
        if values['doc_type'] not in {r['code'] for r in cat['types']}:
            raise Error('Type documentaire absent du catalogue.')
        if values['process_code'] not in {r['code'] for r in cat['processes']}:
            raise Error('Code processus absent du catalogue.')
        if values['status'] and values['status'] not in cat['statuses']:
            raise Error('Statut documentaire absent du catalogue.')
        if values['classification'] and values['classification'] not in cat['classifications']:
            raise Error('Classement absent du catalogue.')
        if values['location'] and (old is None or values['location'] != old['location']):
            # Les anciens imports gardent leur texte ; une nouvelle saisie UNC est contrôlée.
            if values['location'].startswith(('\\\\', '//')):
                from shared_files import shared_path
                values['location'] = shared_path(values['location'])
        return values

    @staticmethod
    def _version(data, old):
        version = _integer(data.get('version'), 'version')
        if version != old['version']:
            raise Error('Cette fiche a été modifiée. Rechargez-la avant de réessayer.', 409)

    @staticmethod
    def _render(doc, settings):
        result = dict(doc)
        result['name'] = doc.get('title', '')
        result['display_name'] = document_name(doc)
        result['review_date'], result['review_alert'] = '', ''
        if doc['status'] == 'En vigueur' and doc['effect_date']:
            original = date.fromisoformat(doc['effect_date'])
            months = doc.get('review_months_override')
            offset = original.year * 12 + original.month - 1 + (months if months is not None else settings['review_months'])
            year, month = divmod(offset, 12)
            month += 1
            if year > 9999:
                raise Error('La date de prochaine revue dépasse la plage des dates autorisées.')
            review = date(year, month, min(original.day, calendar.monthrange(year, month)[1]))
            days = (review - date.today()).days
            result['review_date'] = review.isoformat()
            result['review_alert'] = 'En retard' if days < 0 else '< 3 mois' if days <= 90 else 'OK'
        return result

    def _next(self, c, kind, process):
        row = c.execute('SELECT last_number FROM quality_counters WHERE doc_type=? AND process_code=?',
                        (kind, process)).fetchone()
        return (row[0] if row else 0) + 1

    def _reserve(self, c, pid, reference, did=None):
        reference, kind, process, n = _parse_reference(reference)
        row = c.execute('SELECT * FROM quality_references WHERE reference=?', (reference,)).fetchone()
        if row:
            same_document=did is not None and row['document_id']==did
            if (pid is not None and row['pid'] != pid and not same_document) or (row['document_id'] is not None and did is not None and row['document_id'] != did):
                raise Error('Cette référence est déjà réservée dans l’entreprise.', 409)
            if did is not None and row['document_id'] is None:
                c.execute('UPDATE quality_references SET document_id=? WHERE reference=?', (did, reference))
            if same_document and pid is not None and row['pid'] is None:
                c.execute('UPDATE quality_references SET pid=? WHERE reference=?',(pid,reference))
        else:
            try:
                c.execute('INSERT INTO quality_references(reference,pid,document_id,doc_type,process_code,number) VALUES(?,?,?,?,?,?)',
                          (reference, pid, did, kind, process, n))
            except sqlite3.IntegrityError:
                raise Error('Cette référence ou ce numéro est déjà réservé dans l’entreprise.', 409)
        c.execute('''INSERT INTO quality_counters(doc_type,process_code,last_number) VALUES(?,?,?)
                     ON CONFLICT(doc_type,process_code) DO UPDATE SET last_number=MAX(last_number,excluded.last_number)''',
                  (kind, process, n))

    def _history(self, c, pid, did, data, actor_id, actor_name, old=None):
        cursor = c.execute('''INSERT INTO quality_history(pid,document_id,reference,old_reference,indice,effect_date,
                      nature,reason,writer,verifier,approver,actor_id,actor_name,created_at,old_snapshot,title)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                  (pid, did, data['reference'], data.get('old_reference', ''), data['indice'], data['effect_date'],
                   data['nature'], data['reason'], data['writer'], data.get('verifier', ''), data['approver'], actor_id, actor_name,
                   data.get('created_at') or stamp(), json.dumps(old or {}, ensure_ascii=False),
                   data.get('title', old.get('title', '') if old else '')))
        return cursor.lastrowid

    def snapshot(self, token, pid):
        """Lecture seule. stats : total, by_status, overdue, due_soon, in_force, obsolete.

        overdue/due_soon comptent exclusivement les alertes « En retard »/« < 3 mois ».
        next_numbers contient toutes les combinaisons des catalogues type/processus.
        L'historique est du plus récent au plus ancien, old_snapshot est un objet JSON.
        Son titre est celui de la fiche actuelle, ou le titre source si elle est orpheline.
        """
        with self.store.connect() as c:
            # Une même vue SQLite pour les fiches, compteurs et paramètres.
            c.execute('BEGIN')
            u, p, manager = self._access(c, token, pid)
            settings = self._get_settings(c, pid)
            docs = [self._render(dict(row), settings) for row in c.execute(
                'SELECT * FROM quality_documents WHERE (? IS NULL OR pid=?) ORDER BY reference,id', (pid, pid))]
            names_by_id = dict(c.execute('SELECT id, name FROM users'))

            for doc in docs:
                doc['task_ids'] = self._task_ids(c, doc['id'])
                doc['workflow'] = self.store.workflow.load(c, doc['id'])

                if not doc['workflow']:
                    for role in ('writer', 'verifier', 'approver'):
                        user_id = doc.get(f'{role}_user_id')
                        if user_id in names_by_id:
                            doc[role] = names_by_id[user_id]
            tasks = [dict(row) for row in c.execute(
                'SELECT id,pid,title,assignee,archived,version FROM tasks WHERE (? IS NULL OR pid=?) ORDER BY start,id', (pid, pid))]
            for task in tasks:
                space, task_manager = self.store.access(c, u, task['pid'])
                task['can_link'] = not space['archived'] and not task['archived'] and self.store.can_write(c,u,space) and (task_manager or task['assignee'] == u['id'])
            titles = {doc['id']: doc['title'] for doc in docs}
            history = []
            for row in c.execute('SELECT * FROM quality_history WHERE (? IS NULL OR pid=?) ORDER BY id DESC', (pid, pid)):
                item = dict(row)
                item['old_snapshot'] = json.loads(item['old_snapshot'])
                item['title'] = titles.get(item['document_id']) or item['title']
                history.append(item)
            by_status = {key: 0 for key in settings['catalogs']['statuses']}
            for doc in docs:
                by_status[doc['status']] = by_status.get(doc['status'], 0) + 1
            numbers = []
            for kind in settings['catalogs']['types']:
                for process in settings['catalogs']['processes']:
                    n = self._next(c, kind['code'], process['code'])
                    numbers.append(dict(doc_type=kind['code'], process_code=process['code'], number=n,
                                        reference=_reference(kind['code'], process['code'], n)))
            directory_people = [
                dict(row)
                for row in c.execute(
                    "SELECT id, name, job_title FROM users "
                    "WHERE active = 1 ORDER BY name"
                )
            ]                    
            return {'process': p, 'can_edit': not bool(p['archived']) and (pid is None or self.store.can_write(c,u,p)), 'can_manage': bool(manager),'directory_people': directory_people,
                    'documents': docs, 'tasks': tasks, 'features': ['registry_task_links','document_verifier','register_structure','register_sheet_deletion','register_mapping','document_names','document_workflow','automatic_effect_date','document_review_period'], 'history': history, 'settings': settings, 'next_numbers': numbers,
                    'stats': {'total': len(docs), 'by_status': by_status,
                              'overdue': sum(d['review_alert'] == 'En retard' for d in docs),
                              'due_soon': sum(d['review_alert'] == '< 3 mois' for d in docs),
                              'in_force': by_status.get('En vigueur', 0), 'obsolete': by_status.get('Obsolète', 0)}}
    @staticmethod
    def _document_people(c, data, old):
        previous = old or {}
        links = []

        for role in ('writer', 'verifier', 'approver'):
            key = role + '_user_id'
            old_id = previous.get(key)
            old_name = previous.get(role, '')

            if key not in data:
                # Un ancien client peut transmettre uniquement le nom.
                uid = old_id if data.get(role, old_name) == old_name else None
            else:
                uid = data[key]

            if uid is not None:
                if type(uid) is not int:
                    raise Error('Identifiant de compte incorrect.')
                account = c.execute(
                    'SELECT name, active FROM users WHERE id=?', (uid,)
                ).fetchone()
                if account is None or (not account['active'] and uid != old_id):
                    raise Error('Le compte sélectionné est introuvable ou inactif.')
                data[role] = account['name']

            links.append(uid)

        return tuple(links)
    def save_document(self, token, pid, data, did=None):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u, _, _ = self._access(c, token, pid, write=True)
            data = _object(data)
            if 'name' in data:
                data = dict(data, title=data['name'])
            old = self._document(c, pid, did) if did is not None else None
            if old and self.store.workflow.load(c,did):
                raise Error('Utilisez la fiche du circuit documentaire pour mettre à jour aussi le fichier partagé.',409)
            if old:
                self._version(data, old)

            people_links = self._document_people(c, data, old)

            if data.get('complete_document') is True:
                missing = [caption for key, caption in DOCUMENT_REQUIRED.items()
                           if not str(data.get(key, (old or {}).get(key, '')) or '').strip()]
                if missing:
                    raise Error('Champs obligatoires : ' + ', '.join(missing) + '.')
            settings = self._get_settings(c, pid)
            status = normalize_status(data.get('status', old['status'] if old else 'En rédaction'))
            data = dict(data, effect_date=effective_date(status, old))
            values = self._metadata(data, settings, old)
            if old and values['indice'] != old['indice']:
                raise Error('Utilisez la déclaration de révision pour changer l’indice.')
            for key in ('number', 'reference'):
                if key in data and (not old or type(data[key]) is not type(old[key]) or data[key] != old[key]):
                    raise Error('Le numéro et la référence sont attribués automatiquement.')
            changed_pair = bool(old and (values['doc_type'], values['process_code']) != (old['doc_type'], old['process_code']))
            if 'confirm_reference_change' in data and type(data['confirm_reference_change']) is not bool:
                raise Error('La confirmation de changement de référence doit être booléenne.')
            if changed_pair and data.get('confirm_reference_change') is not True:
                raise Error('Confirmez le changement de type/processus et l’attribution d’une nouvelle référence.', 409)
            n = self._next(c, values['doc_type'], values['process_code']) if not old or changed_pair else old['number']
            _integer(n, 'number')
            reference = _reference(values['doc_type'], values['process_code'], n) if not old or changed_pair else old['reference']
            now = stamp()
            # Valide aussi le calcul de prochaine revue avant toute écriture.
            self._render(values, settings)
            if old:
                c.execute('''UPDATE quality_documents SET reference=?,number=?,doc_type=?,process_code=?,title=?,indice=?,
                             effect_date=?,writer=?,verifier=?,approver=?,status=?,classification=?,location=?,review_months_override=?,version=version+1,updated_at=?
                             WHERE id=?''', (reference, n, *(values[k] for k in FIELDS), now, did))
            else:
                try:
                    did = c.execute('''INSERT INTO quality_documents(pid,reference,number,doc_type,process_code,title,indice,
                                      effect_date,writer,verifier,approver,status,classification,location,review_months_override,created_by,created_at,updated_at)
                                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                                    (pid, reference, n, *(values[k] for k in FIELDS), u['id'], now, now)).lastrowid
                except sqlite3.IntegrityError:
                    raise Error('Cette référence est déjà utilisée dans l’entreprise.', 409)
            c.execute(
                'UPDATE quality_documents '
                'SET writer_user_id=?, verifier_user_id=?, approver_user_id=? '
                'WHERE id=?',
                (*people_links, did)
            )
            self._reserve(c, pid, reference, did)

            if 'task_ids' in data:
                self._replace_tasks(c, u, pid, did, data['task_ids'])
            if changed_pair:
                self._history(c, pid, did, dict(reference=reference, old_reference=old['reference'],
                              indice=values['indice'], effect_date=values['effect_date'], nature='Changement de référence',
                              reason='Changement de référence' if 'Changement de référence' in settings['catalogs']['reasons'] else '',
                              writer=values['writer'], verifier=values['verifier'], approver=values['approver']),
                              u['id'], u['name'], old)
            self.store.audit(c, u['id'], pid, ('Modification de la fiche documentaire ' if old else 'Création de la fiche documentaire ') + reference)
            self.store.register.save_native(c, u, pid, did, data)
            if old:
                for key in FIELDS:
                    if old[key] != values[key]:
                        self.store.register._log(c, u, pid, 'Cellule documentaire modifiée', 'native-master', str(did), key, old[key], values[key])
            doc = self._render(self._document(c, pid, did), settings)
            doc['task_ids'] = self._task_ids(c, did)
            return {'ok': True, 'id': did, 'reference': reference, 'version': doc['version'], 'document': doc}

    def revise_document(self, token, pid, did, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u, _, _ = self._access(c, token, pid, write=True)
            data = _object(data)
            old = self._document(c, pid, did)
            if self.store.workflow.load(c,did):
                raise Error('Utilisez Nouvelle révision du circuit documentaire pour créer le fichier au nouvel indice.',409)
            self._version(data, old)
            settings = self._get_settings(c, pid)
            people_links = self._document_people(c, data, old)
            required = ('indice', 'status', 'nature', 'reason', 'writer', 'approver')
           
            revision = {key: _string(data.get(key), key, True) for key in required}
            revision['status'] = normalize_status(revision['status'])
            revision['effect_date'] = effective_date(revision['status'])
            revision['verifier'] = _string(data.get('verifier', old['verifier']), 'verifier')
            revision['indice'] = _string(revision['indice'].upper(), 'indice', True)
            if revision['indice'] == old['indice'].upper():
                raise Error('Le nouvel indice doit être différent de l’indice actuel.')
            if revision['reason'] not in settings['catalogs']['reasons']:
                raise Error('Motif absent du catalogue.')
            if revision['status'] not in settings['catalogs']['statuses']:
                raise Error('Statut documentaire absent du catalogue.')
            for key in ('reference', 'number', 'doc_type', 'process_code', 'title', 'classification', 'location'):
                if key in data and (type(data[key]) is not type(old[key]) or data[key] != old[key]):
                    raise Error('Une révision conserve la référence, le titre, le classement et le lien de la fiche.')
            merged = self._metadata({**old, **{k: revision[k] for k in ('indice', 'effect_date', 'status', 'writer', 'verifier', 'approver')}}, settings)
            self._render(merged, settings)
            c.execute('''UPDATE quality_documents SET indice=?,effect_date=?,status=?,writer=?,verifier=?,approver=?,
                         version=version+1,updated_at=? WHERE id=?''',
                      (*(revision[k] for k in ('indice', 'effect_date', 'status', 'writer', 'verifier', 'approver')), stamp(), did))
            c.execute(
                'UPDATE quality_documents '
                'SET writer_user_id=?, verifier_user_id=?, approver_user_id=? '
                'WHERE id=?',
                (*people_links, did)
            )
            self._history(c, pid, did, {**revision, 'reference': old['reference']}, u['id'], u['name'], old)
            self.store.audit(c, u['id'], pid, 'Déclaration de révision documentaire ' + old['reference'] + ' — indice ' + revision['indice'])
            doc = self._render(self._document(c, pid, did), settings)
            doc['task_ids'] = self._task_ids(c, did)
            return {'ok': True, 'id': did, 'reference': old['reference'], 'version': doc['version'], 'document': doc}

    def _save_settings(self, c, pid, settings):
        values = json.dumps(settings, ensure_ascii=False), stamp()
        if not c.execute('UPDATE quality_settings SET data=?,updated_at=? WHERE pid IS ?', (*values,pid)).rowcount:
            c.execute('INSERT INTO quality_settings(pid,data,updated_at) VALUES(?,?,?)', (pid,*values))

    def save_settings(self, token, pid, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u, _, _ = self._access(c, token, pid, write=True, manage=True)
            settings = _settings(data)
            catalogs = settings['catalogs']
            for key, column in (('types', 'doc_type'), ('processes', 'process_code')):
                allowed = {row['code'] for row in catalogs[key]}
                used = {row[0] for row in c.execute(f'SELECT DISTINCT {column} FROM quality_references WHERE (? IS NULL OR pid=?)', (pid,pid))}
                if not used <= allowed:
                    raise Error('Impossible de supprimer un code déjà utilisé dans le registre.', 409)
            classes = {r[0] for r in c.execute("SELECT DISTINCT classification FROM quality_documents WHERE (? IS NULL OR pid=?) AND classification<>''", (pid,pid))}
            if not classes <= set(catalogs['classifications']):
                raise Error('Impossible de supprimer un classement déjà utilisé dans le registre.', 409)
            reasons = {r[0] for r in c.execute("SELECT DISTINCT reason FROM quality_history WHERE (? IS NULL OR pid=?) AND reason<>''", (pid,pid))}
            if not reasons <= set(catalogs['reasons']):
                raise Error('Impossible de supprimer un motif déjà utilisé dans l’historique.', 409)
            for row in c.execute('SELECT * FROM quality_documents WHERE (? IS NULL OR pid=?)', (pid,pid)):
                self._render(dict(row), settings)
            self._save_settings(c, pid, settings)
            self.store.audit(c, u['id'], pid, 'Mise à jour des paramètres du registre documentaire')
            return {'ok': True, 'settings': settings}

    def import_register(self, token, pid, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            u, _, _ = self._access(c, token, pid, write=True, manage=True)
            return self._import_register(c, u, pid, data)

    def _import_register(self, c, u, pid, data, append=False):
        """Partage la transaction de l’import adaptatif ; aucune écriture partielle."""
        data = _object(data)
        if not append:
            for table in ('quality_documents', 'quality_history', 'quality_references'):
                if c.execute(f'SELECT 1 FROM {table} WHERE (? IS NULL OR pid=?) LIMIT 1', (pid,pid)).fetchone():
                    raise Error('L’import exige un registre documentaire vide et ne remplace aucune donnée.', 409)
        settings = _settings(data.get('settings'))
        if append and (c.execute('SELECT 1 FROM quality_settings WHERE pid IS ?', (pid,)).fetchone() or
                       c.execute('SELECT 1 FROM quality_documents WHERE (? IS NULL OR pid=?)', (pid,pid)).fetchone()):
            current = self._get_settings(c, pid)
            for key in ('types', 'processes'):
                codes = {r['code'] for r in current['catalogs'][key]}
                current['catalogs'][key] += [r for r in settings['catalogs'][key] if r['code'] not in codes]
            for key in ('statuses', 'classifications', 'reasons', 'people'):
                current['catalogs'][key] = list(dict.fromkeys(current['catalogs'][key] + settings['catalogs'][key]))
            for key, value in settings['cover'].items():
                if not current['cover'].get(key): current['cover'][key] = value
            settings = _settings(current)
        docs_raw, history_raw = data.get('documents'), data.get('history')
        if type(docs_raw) is not list or type(history_raw) is not list or len(docs_raw) > MAX_ROWS or len(history_raw) > MAX_ROWS:
            raise Error('L’import est limité à 5000 fiches et 5000 lignes historiques.')
        docs, history, seen, numbers = [], [], set(), set()
        types = {r['code'] for r in settings['catalogs']['types']}
        processes = {r['code'] for r in settings['catalogs']['processes']}
        for raw in docs_raw:
            raw = _object(raw, 'fiches importées')
            values = self._metadata(raw, settings)
            n = _integer(raw.get('number'), 'number')
            ref = raw.get('reference', _reference(values['doc_type'], values['process_code'], n))
            ref, kind, process, parsed = _parse_reference(ref)
            if (kind, process, parsed) != (values['doc_type'], values['process_code'], n):
                raise Error('La référence importée ne correspond pas au type, au processus et au numéro.')
            if ref in seen or (kind, process, n) in numbers:
                raise Error('Référence ou numéro dupliqué dans les fiches importées.', 409)
            seen.add(ref)
            numbers.add((kind, process, n))
            self._render(values, settings)
            docs.append({**values, 'number': n, 'reference': ref})
        for raw in history_raw:
            raw = _object(raw, 'lignes historiques')
            row = {key: _string(raw.get(key, ''), key) for key in ('title', 'indice', 'nature', 'reason', 'writer', 'verifier', 'approver', 'actor_name')}
            row['effect_date'] = _date(raw.get('effect_date', ''))
            row['reference'] = _parse_reference(raw.get('reference'))[0]
            row['old_reference'] = _string(raw.get('old_reference', ''), 'reference')
            for ref in (row['reference'], row['old_reference']):
                if ref:
                    _, kind, process, _ = _parse_reference(ref)
                    if kind not in types or process not in processes:
                        raise Error('Un code de l’historique est absent des catalogues importés.')
            if row['reason'] and row['reason'] not in settings['catalogs']['reasons']:
                raise Error('Un motif de l’historique est absent du catalogue importé.')
            history.append(row)
        # Les écritures suivantes restent dans la même transaction : tout conflit annule l’import.
        self._save_settings(c, pid, settings)
        links = {r['reference']: r['id'] for r in c.execute('SELECT id,reference FROM quality_documents WHERE (? IS NULL OR pid=?)', (pid,pid))}
        now = stamp()
        imported, kept = 0, 0
        for doc in docs:
            if append and doc['reference'] in links:
                kept += 1
                continue
            try:
                did = c.execute('''INSERT INTO quality_documents(pid,reference,number,doc_type,process_code,title,indice,
                                  effect_date,writer,verifier,approver,status,classification,location,review_months_override,created_by,created_at,updated_at)
                                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                                (pid, doc['reference'], doc['number'], *(doc[k] for k in FIELDS), u['id'], now, now)).lastrowid
            except sqlite3.IntegrityError:
                raise Error('Une référence importée est déjà utilisée dans l’entreprise.', 409)
            self._reserve(c, pid, doc['reference'], did)
            links[doc['reference']] = did
            imported += 1
        history_fields = ('reference', 'old_reference', 'title', 'indice', 'effect_date', 'nature', 'reason', 'writer', 'verifier', 'approver')
        previous = {}
        if append:
            for row in c.execute('SELECT * FROM quality_history WHERE (? IS NULL OR pid=?) ORDER BY id', (pid,pid)):
                previous.setdefault(tuple(row[k] for k in history_fields), []).append(row['id'])
        history_links, history_added, occurrences = [], 0, {}
        for row in history:
            fingerprint = tuple(row.get(k, '') for k in history_fields)
            index=occurrences.get(fingerprint,0); occurrences[fingerprint]=index+1
            if append and index<len(previous.get(fingerprint,[])):
                history_links.append(previous[fingerprint][index])
                continue
            # Date de saisie de l'import, distincte de la date d'effet source.
            row['created_at'] = now
            did = links.get(row['reference']) or links.get(row['old_reference'])
            self._reserve(c, pid, row['reference'], did)
            if row['old_reference']:
                self._reserve(c, pid, row['old_reference'], did)
                if did:
                    links[row['old_reference']] = did
            hid = self._history(c, pid, did, row, u['id'], 'Import Excel · ' + u['name'])
            history_links.append(hid); history_added += 1
        self.store.audit(c, u['id'], pid, f'Import du registre documentaire : {imported} fiches, {history_added} lignes historiques, {kept} fiches existantes conservées')
        result = {'ok': True, 'documents_imported': imported, 'history_imported': history_added}
        if append:
            result.update(documents_kept=kept, document_ids=links, history_ids=history_links,
                          history_kept=len(history)-history_added)
        return result
