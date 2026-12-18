"""Structure de registre par espace, feuilles libres et journal des cellules.

Les identifiants restent stables quand un libellé change. Les fiches documentaires
historiques gardent leur modèle et leurs associations aux tâches.
"""
from __future__ import annotations

import copy
import json
import math
import re
import uuid
from datetime import date

from core import Error, stamp

MAX_SHEETS, MAX_COLUMNS, MAX_ROWS, MAX_CELLS = 64, 100, 5000, 150000
TYPES = ('text', 'number', 'date', 'boolean', 'choice')
ID = re.compile(r'[A-Za-z0-9_-]{1,80}\Z')
MASTER = [('reference', 'Référence'), ('title', 'Nom'), ('doc_type', 'Type'),
          ('process_code', 'Processus'), ('number', 'N°'), ('indice', 'Indice'),
          ('effect_date', 'Date d’effet'), ('writer', 'Rédacteur'),
          ('verifier', 'Vérificateur'), ('approver', 'Approbateur'), ('status', 'Statut'),
          ('classification', 'Classification'), ('review_date', 'Prochaine revue'),
          ('review_alert', 'Alerte revue'), ('location', 'Emplacement GED / lien')]
HISTORY = [('reference', 'Référence'), ('title', 'Intitulé'), ('indice', 'Indice'),
           ('effect_date', 'Date d’effet'), ('nature', 'Nature de la modification'),
           ('reason', 'Motif'), ('writer', 'Rédacteur'), ('verifier', 'Vérificateur'),
           ('approver', 'Approbateur'), ('actor_name', 'Saisi par'), ('created_at', 'Date de saisie')]
NATIVE = [('master', 'Liste Maître', MASTER), ('revision', 'Fiche de révision', []),
          ('history', 'Historique des révisions', HISTORY), ('dashboard', 'Tableau de bord', []),
          ('inputs', 'Données d’entrée', []), ('cover', 'Page de garde', []), ('help', 'Mode d’emploi', [])]


def identifier(prefix='s'):
    return prefix + uuid.uuid4().hex


def default_layout():
    return {'version': 0, 'sheets': [dict(id='native-' + kind, kind=kind, name=name,
            columns=[dict(id=key, label=label, type='text', options=[], native=True)
                     for key, label in columns]) for kind, name, columns in NATIVE]}


def _text(value, label, maximum=200, empty=False):
    if type(value) is not str or len(value) > maximum or '\x00' in value or (not empty and not value.strip()):
        raise Error(f'{label} : texte attendu ({maximum} caractères maximum).')
    return value.strip()


def _id(value):
    if type(value) is not str or not ID.fullmatch(value):
        raise Error('Identifiant de structure invalide.')
    return value


def cell_value(value, column, old=None):
    if value is None or value == '':
        return ''
    kind = column.get('type', 'text')
    if kind == 'number':
        try:
            if type(value) is bool:
                raise ValueError
            number = float(value.replace(',', '.')) if type(value) is str else float(value)
            if not math.isfinite(number):
                raise ValueError
            return int(number) if number.is_integer() else number
        except (ValueError, TypeError, OverflowError):
            raise Error('Cette colonne attend un nombre fini.') from None
    if kind == 'boolean':
        if type(value) is bool:
            return value
        if str(value).casefold() in ('true', 'vrai', 'oui', '1'):
            return True
        if str(value).casefold() in ('false', 'faux', 'non', '0'):
            return False
        raise Error('Cette colonne attend Oui ou Non.')
    if kind == 'date':
        try:
            return date.fromisoformat(value).isoformat()
        except (TypeError, ValueError):
            raise Error('Cette colonne attend une date AAAA-MM-JJ.') from None
    if type(value) not in (str, int, float, bool):
        raise Error('Valeur de cellule invalide.')
    if type(value) is float and not math.isfinite(value):
        raise Error('Valeur de cellule non finie.')
    value = str(value)
    if len(value) > 16000 or '\x00' in value:
        raise Error('Une cellule est limitée à 16000 caractères.')
    if kind == 'choice' and value not in column.get('options', []) and not (old is not None and value == str(old)):
        raise Error('Choisissez une valeur de la liste prédéfinie.')
    return value


class RegisterStore:
    def __init__(self, store):
        self.store = store
        with store.connect() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS register_layout(
                    pid INTEGER PRIMARY KEY REFERENCES processes(id),version INTEGER NOT NULL,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS register_rows(
                    id TEXT PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),sheet_id TEXT NOT NULL,
                    version INTEGER NOT NULL,values_json TEXT NOT NULL,created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS register_rows_space ON register_rows(pid,sheet_id);
                CREATE TABLE IF NOT EXISTS register_native_values(
                    did INTEGER PRIMARY KEY REFERENCES quality_documents(id),values_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS register_changes(
                    id INTEGER PRIMARY KEY,pid INTEGER NOT NULL REFERENCES processes(id),
                    actor_id INTEGER REFERENCES users(id),actor_name TEXT NOT NULL,created_at TEXT NOT NULL,
                    action TEXT NOT NULL,sheet_id TEXT NOT NULL,row_id TEXT NOT NULL,
                    column_id TEXT NOT NULL,old_json TEXT NOT NULL,new_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS register_changes_space ON register_changes(pid,id);
            ''')

    def _access(self, c, token, pid, write=False, manage=False):
        return self.store.quality._access(c, token, pid, write, manage)

    def _layout(self, c, pid):
        row = c.execute('SELECT * FROM register_layout WHERE pid IS ?', (pid,)).fetchone()
        return dict(version=row['version'], sheets=json.loads(row['data'])) if row else default_layout()

    @staticmethod
    def _write_layout(c, pid, version, sheets):
        data = json.dumps(sheets, ensure_ascii=False)
        if not c.execute('UPDATE register_layout SET version=?,data=? WHERE pid IS ?', (version,data,pid)).rowcount:
            c.execute('INSERT INTO register_layout(pid,version,data) VALUES(?,?,?)', (pid,version,data))

    @staticmethod
    def _version(data, current, key='version'):
        if type(data.get(key)) is not int or data[key] != current:
            raise Error('Le registre a changé. Actualisez avant de recommencer.', 409)

    def _log(self, c, user, pid, action, sid='', rid='', cid='', old=None, new=None):
        c.execute('''INSERT INTO register_changes(pid,actor_id,actor_name,created_at,action,sheet_id,
                     row_id,column_id,old_json,new_json) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                  (pid, user['id'], user['name'], stamp(), action, sid, rid, cid,
                   json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False)))

    def _rows(self, c, pid):
        return [dict(id=r['id'], sheet_id=r['sheet_id'], version=r['version'],
                     values=json.loads(r['values_json'])) for r in c.execute(
                         'SELECT * FROM register_rows WHERE pid IS ? ORDER BY rowid', (pid,))]

    def snapshot(self, token, pid):
        with self.store.connect() as c:
            c.execute('BEGIN')
            user, p, manager = self._access(c, token, pid)
            layout = self._layout(c, pid)
            rows = self._rows(c, pid)
            layout['sheets'] = self._resolved(layout['sheets'], rows)
            native = {str(r['did']): json.loads(r['values_json']) for r in c.execute(
                'SELECT v.* FROM register_native_values v JOIN quality_documents d ON d.id=v.did WHERE (? IS NULL OR d.pid=?)', (pid,pid))}
            abbreviated = json.dumps('Contenu volumineux conservé dans le journal de la base.', ensure_ascii=False)
            changes = [dict(r) for r in c.execute('''SELECT id,pid,actor_id,actor_name,created_at,action,sheet_id,row_id,column_id,
                CASE WHEN length(old_json)<=16000 THEN old_json ELSE ? END AS old_json,
                CASE WHEN length(new_json)<=16000 THEN new_json ELSE ? END AS new_json
                FROM register_changes WHERE (? IS NULL OR pid=?) ORDER BY id DESC LIMIT 500''', (abbreviated, abbreviated, pid,pid))]
            for change in changes:
                for key in ('old', 'new'):
                    raw = change.pop(key + '_json')
                    change[key] = json.loads(raw)
            return dict(layout=layout, rows=rows, native_values=native, changes=changes,
                        can_edit=not p['archived'] and (pid is None or self.store.can_write(c,user,p)), can_manage=manager and not bool(p['archived']))

    @staticmethod
    def _resolved(sheets, rows):
        sheets = copy.deepcopy(sheets)
        index = {(r['sheet_id'], r['id']): r for r in rows}
        for sheet in sheets:
            for col in sheet['columns']:
                rules = [col] + list(col.get('rules', {}).values())
                for rule in rules:
                    source = rule.get('source')
                    if source:
                        values = [index.get((source['sheet'], rid), {}).get('values', {}).get(source['column'], '')
                                  for rid in source['rows']]
                        rule['options'] = list(dict.fromkeys(str(v) for v in values if v != '' and v is not None))
        return sheets

    def _validate(self, raw, old):
        if type(raw) is not list or not 1 <= len(raw) <= MAX_SHEETS:
            raise Error(f'Le registre accepte de 1 à {MAX_SHEETS} feuilles.')
        result, ids, names = [], set(), set()
        previous = {s['id']: s for s in old}
        for item in raw:
            if type(item) is not dict:
                raise Error('Feuille invalide.')
            sid, name = _id(item.get('id')), _text(item.get('name'), 'Nom de feuille')
            if sid in ids or name.casefold() in names:
                raise Error('Les noms et identifiants des feuilles doivent être uniques.')
            ids.add(sid); names.add(name.casefold())
            existing = previous.get(sid)
            kind = existing['kind'] if existing else 'table'
            if item.get('kind') != kind:
                raise Error('Le type interne d’une feuille ne peut pas être modifié.')
            raw_cols = item.get('columns')
            if type(raw_cols) is not list or len(raw_cols) > MAX_COLUMNS or (kind == 'table' and not raw_cols):
                raise Error(f'Une feuille libre doit contenir entre 1 et {MAX_COLUMNS} colonnes.')
            columns, seen, labels = [], set(), set()
            old_cols = {col['id']: col for col in existing['columns']} if existing else {}
            for col in raw_cols:
                if type(col) is not dict:
                    raise Error('Colonne invalide.')
                cid, caption = _id(col.get('id')), _text(col.get('label'), 'Nom de colonne')
                if cid in seen or caption.casefold() in labels:
                    raise Error('Les noms et identifiants des colonnes doivent être uniques dans une feuille.')
                seen.add(cid); labels.add(caption.casefold())
                native = bool(old_cols.get(cid, {}).get('native'))
                if col.get('native', False) != native:
                    raise Error('Une colonne libre ne peut pas devenir une colonne documentaire.')
                if col.get('type') not in TYPES:
                    raise Error('Type de colonne invalide.')
                if native and col['type'] != old_cols[cid]['type']:
                    raise Error('Le type d’une colonne documentaire intégrée est conservé.')
                clean = dict(id=cid, label=caption, type=col['type'], native=native,
                             options=self._options(col.get('options', [])))
                for key in ('source', 'rules'):
                    if key in col:
                        clean[key] = copy.deepcopy(col[key])
                self._rules(clean)
                columns.append(clean)
            if old_cols.keys() - seen:
                raise Error('Le retrait d’une colonne existante est désactivé pour préserver ses données.')
            if kind in ('master', 'history') and [c['id'] for c in columns if c['native']] != [c['id'] for c in existing['columns'] if c['native']]:
                raise Error('L’ordre des colonnes documentaires intégrées est conservé.')
            if kind not in ('master', 'history', 'table') and seen - old_cols.keys():
                raise Error('Ajoutez une feuille libre pour de nouvelles colonnes hors Liste Maître.')
            result.append(dict(id=sid, name=name, kind=kind, columns=columns))
        if previous.keys() - ids:
            raise Error('Le retrait d’une feuille existante est désactivé pour préserver ses données.')
        all_columns = {s['id']: {col['id'] for col in s['columns']} for s in result}
        for sheet in result:
            for col in sheet['columns']:
                for rule in [col] + list(col.get('rules', {}).values()):
                    source = rule.get('source')
                    if source and source['column'] not in all_columns.get(source['sheet'], set()):
                        raise Error('La source de la liste prédéfinie est introuvable.')
        return result

    @staticmethod
    def _options(values):
        if type(values) is not list or len(values) > MAX_ROWS:
            raise Error('Liste de choix trop volumineuse.')
        for value in values:
            _text(value, 'Option', 16000, True)
        return list(dict.fromkeys(values))

    def _rules(self, col):
        rules = col.get('rules', {})
        if type(rules) is not dict or len(rules) > MAX_ROWS:
            raise Error('Règles de cellules invalides.')
        for rid, rule in rules.items():
            _id(rid)
            if type(rule) is not dict:
                raise Error('Règle de cellule invalide.')
            rule['options'] = self._options(rule.get('options', []))
            if rule.get('type', 'choice') not in TYPES:
                raise Error('Type de validation de cellule invalide.')
        for rule in [col] + list(rules.values()):
            source = rule.get('source')
            if source is not None:
                if type(source) is not dict or set(source) != {'sheet', 'column', 'rows'}:
                    raise Error('Source de liste invalide.')
                _id(source['sheet']); _id(source['column'])
                if type(source['rows']) is not list or len(source['rows']) > MAX_ROWS:
                    raise Error('Plage de liste invalide.')
                for rid in source['rows']:
                    _id(rid)

    def save_layout(self, token, pid, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user, _, _ = self._access(c, token, pid, write=True, manage=True)
            old = self._layout(c, pid)
            self._version(data, old['version'])
            sheets = self._validate(data.get('sheets'), old['sheets'])
            resolved = self._resolved(sheets, self._rows(c, pid))
            lookup = {s['id']: {col['id']: col for col in s['columns']} for s in resolved}
            for row in self._rows(c, pid):
                for cid, value in row['values'].items():
                    cell_value(value, lookup[row['sheet_id']][cid], value)
            for row in c.execute('SELECT v.* FROM register_native_values v JOIN quality_documents d ON d.id=v.did WHERE (? IS NULL OR d.pid=?)', (pid,pid)):
                for cid, value in json.loads(row['values_json']).items():
                    cell_value(value, lookup['native-master'][cid], value)
            self._write_layout(c, pid, old['version'] + 1, sheets)
            self._log(c, user, pid, 'Structure modifiée', old=old['sheets'], new=sheets)
            self.store.audit(c, user['id'], pid, 'Structure du registre qualité modifiée')
            return dict(ok=True, version=old['version'] + 1)

    def delete_sheet(self, token, pid, sid, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user, _, _ = self._access(c, token, pid, write=True, manage=True)
            layout = self._layout(c, pid)
            self._version(data, layout['version'])
            sheet = next((item for item in layout['sheets'] if item['id'] == sid), None)
            if sheet is None:
                raise Error('Feuille introuvable.', 404)
            if sheet['kind'] != 'table':
                raise Error('Les onglets intégrés ne peuvent pas être supprimés.', 403)
            remaining = [item for item in layout['sheets'] if item['id'] != sid]
            for item in remaining:
                for column in item['columns']:
                    rules = [column, *column.get('rules', {}).values()]
                    if any((rule.get('source') or {}).get('sheet') == sid for rule in rules):
                        raise Error(
                            f'La colonne « {column["label"]} » de « {item["name"]} » utilise cette feuille. '
                            'Retirez cette liaison avant de supprimer la feuille.', 409
                        )
            c.execute('DELETE FROM register_rows WHERE pid IS ? AND sheet_id=?', (pid, sid))
            c.execute('DELETE FROM register_changes WHERE pid IS ? AND sheet_id=?', (pid, sid))
            for change in c.execute(
                "SELECT id,old_json,new_json FROM register_changes WHERE pid IS ? "
                "AND action IN ('Structure modifiée','Classeur importé','Import comparatif')", (pid,)
            ).fetchall():
                original = [json.loads(change[key]) for key in ('old_json', 'new_json')]
                updated = []
                for value in original:
                    if isinstance(value, list):
                        value = [item for item in value if item.get('id') != sid]
                    elif isinstance(value, dict):
                        value = {**value, **{
                            key: [item for item in value[key] if item.get('sheet_id', item.get('id')) != sid]
                            for key in ('layout', 'sheets', 'rows') if key in value
                        }}
                    updated.append(value)
                if updated != original:
                    c.execute('UPDATE register_changes SET old_json=?,new_json=? WHERE id=?',
                              (*[json.dumps(value, ensure_ascii=False) for value in updated], change['id']))
            version = layout['version'] + 1
            self._write_layout(c, pid, version, remaining)
            self._log(c, user, pid, 'Feuille supprimée', sid=sid, old=sheet['name'])
            self.store.audit(c, user['id'], pid, f'Feuille supprimée : {sheet["name"]}')
            return dict(ok=True, version=version)

    def import_workbook(self, token, pid, data):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user, _, _ = self._access(c, token, pid, write=True, manage=True)
            old = self._layout(c, pid)
            self._version(data, old['version'])
            incoming = data.get('sheets')
            if type(incoming) is not list or not incoming or any(type(s) is not dict or s.get('kind') != 'table' for s in incoming):
                raise Error('L’import doit contenir des feuilles libres.')
            if {_id(s.get('id')) for s in incoming} & {s['id'] for s in old['sheets']}:
                raise Error('Les feuilles importées doivent avoir de nouveaux identifiants.')
            sheets = self._validate(old['sheets'] + incoming, old['sheets'])
            rows = data.get('rows')
            if type(rows) is not list or len(rows) + len(self._rows(c, pid)) > MAX_ROWS:
                raise Error(f'Le registre est limité à {MAX_ROWS} lignes libres.')
            lookup = {s['id']: {col['id']: col for col in s['columns']} for s in incoming}
            used, cells = set(), 0
            for row in rows:
                if type(row) is not dict or row.get('sheet_id') not in lookup or type(row.get('values')) is not dict:
                    raise Error('Ligne importée invalide.')
                rid = _id(row.get('id'))
                if rid in used or c.execute('SELECT 1 FROM register_rows WHERE id=?', (rid,)).fetchone():
                    raise Error('Identifiant de ligne dupliqué.')
                used.add(rid)
                values = row['values']; cells += len(values)
                if cells > MAX_CELLS or set(values) - lookup[row['sheet_id']].keys():
                    raise Error('Trop de cellules ou colonnes inconnues.')
                # Les valeurs déjà présentes dans Excel sont conservées même si elles
                # dérogent à une liste : celle-ci contrôle les nouvelles saisies.
                values = {cid: cell_value(v, lookup[row['sheet_id']][cid], v) for cid, v in values.items()}
                c.execute('INSERT INTO register_rows VALUES(?,?,?,?,?,?)',
                          (rid, pid, row['sheet_id'], 1, json.dumps(values, ensure_ascii=False), stamp()))
            self._write_layout(c, pid, old['version'] + 1, sheets)
            self._log(c, user, pid, 'Classeur importé', new=dict(sheets=incoming, rows=rows))
            self.store.audit(c, user['id'], pid, f'Import du registre : {len(incoming)} feuilles, {len(rows)} lignes libres')
            return dict(ok=True, version=old['version'] + 1, sheets_imported=len(incoming), rows_imported=len(rows))

    def save_row(self, token, pid, sid, data, rid=None):
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            user, _, _ = self._access(c, token, pid, write=True)
            layout = self._layout(c, pid)
            self._version(data, layout['version'], 'layout_version')
            rows = self._rows(c, pid)
            sheets = self._resolved(layout['sheets'], rows)
            sheet = next((s for s in sheets if s['id'] == sid and s['kind'] in ('table', 'history')), None)
            if sheet is None:
                raise Error('Feuille libre introuvable.', 404)
            old = next((r for r in rows if r['id'] == rid and r['sheet_id'] == sid), None) if rid else None
            if sheet['kind'] == 'history':
                match = re.fullmatch(r'history-([1-9][0-9]*)', rid or '')
                if not match or not c.execute('SELECT 1 FROM quality_history WHERE id=? AND (? IS NULL OR pid=?)', (int(match[1]), pid,pid)).fetchone():
                    raise Error('Ligne historique introuvable.', 404)
                if old is None:
                    self._version(data, 0)
                    if c.execute('SELECT 1 FROM register_rows WHERE id=?', (rid,)).fetchone():
                        raise Error('Identifiant de ligne déjà utilisé.', 409)
            elif rid and old is None:
                raise Error('Ligne introuvable.', 404)
            if old:
                self._version(data, old['version'])
            elif len(rows) >= MAX_ROWS:
                raise Error(f'Le registre est limité à {MAX_ROWS} lignes libres.')
            columns = {col['id']: col for col in sheet['columns']}
            raw = data.get('values')
            if type(raw) is not dict or set(raw) - columns.keys():
                raise Error('Valeurs de ligne invalides.')
            if sheet['kind'] == 'history' and any(columns[cid].get('native') for cid in raw):
                raise Error('L’historique documentaire intégré reste en lecture seule.')
            values = dict(old['values']) if old else {}
            for cid, value in raw.items():
                col = dict(columns[cid])
                if rid in col.get('rules', {}):
                    rule = col['rules'][rid]; col.update(rule); col['type'] = rule.get('type', 'choice')
                values[cid] = cell_value(value, col, values.get(cid))
            rid = rid or identifier('r')
            if sum(len(row['values']) for row in rows if row['id'] != rid) + len(values) > MAX_CELLS:
                raise Error(f'Le registre est limité à {MAX_CELLS} cellules libres.')
            version = old['version'] + 1 if old else 1
            c.execute('INSERT INTO register_rows VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,values_json=excluded.values_json',
                      (rid, pid, sid, version, json.dumps(values, ensure_ascii=False), stamp()))
            if old:
                for cid in raw:
                    if values[cid] != old['values'].get(cid, ''):
                        self._log(c, user, pid, 'Cellule modifiée', sid, rid, cid, old['values'].get(cid, ''), values[cid])
            else:
                self._log(c, user, pid, 'Ligne ajoutée', sid, rid, new=values)
            return dict(ok=True, id=rid, version=version)

    def save_native(self, c, user, pid, did, data):
        """Appelé dans la transaction documentaire : fiche et champs libres atomiques."""
        if 'register_values' not in data:
            return
        layout = self._layout(c, pid)
        self._version(data, layout['version'], 'layout_version')
        master = next(s for s in self._resolved(layout['sheets'], self._rows(c, pid)) if s['id'] == 'native-master')
        columns = {col['id']: col for col in master['columns'] if not col['native']}
        raw = data['register_values']
        if type(raw) is not dict or set(raw) - columns.keys():
            raise Error('Champs supplémentaires invalides.')
        row = c.execute('SELECT values_json FROM register_native_values WHERE did=?', (did,)).fetchone()
        old = json.loads(row[0]) if row else {}
        values = dict(old)
        for cid, value in raw.items():
            values[cid] = cell_value(value, columns[cid], old.get(cid))
            if values[cid] != old.get(cid, ''):
                self._log(c, user, pid, 'Cellule modifiée', 'native-master', str(did), cid, old.get(cid, ''), values[cid])
        c.execute('INSERT INTO register_native_values VALUES(?,?) ON CONFLICT(did) DO UPDATE SET values_json=excluded.values_json',
                  (did, json.dumps(values, ensure_ascii=False)))
