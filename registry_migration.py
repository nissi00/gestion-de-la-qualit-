"""Migration atomique du registre commun, sans changer l'affectation des fiches.

pid=NULL désigne les réglages/feuilles communs et les documents non affectés.
Un pid documentaire positif reste l'unique espace utilisateur de la fiche.
Les anciennes structures et les anciens réglages restent conservés en base.
"""
import copy
import json
import re
import sqlite3

from quality import default_settings
from register_structure import default_layout

MARKER = 'global_registry_v1'
TABLES = ('quality_settings', 'quality_documents', 'quality_references',
          'quality_history', 'register_layout', 'register_rows', 'register_changes')


def merge_settings(values):
    values = list(values)
    if not values:
        return default_settings()
    result = copy.deepcopy(values[0])
    result['cover'] = copy.deepcopy(next((v['cover'] for v in values if any(v['cover'].values())),result['cover']))
    for settings in values[1:]:
        for key in ('types', 'processes'):
            codes = {row['code'] for row in result['catalogs'][key]}
            result['catalogs'][key].extend(copy.deepcopy(row) for row in settings['catalogs'][key]
                                            if row['code'] not in codes)
        for key in ('statuses', 'classifications', 'reasons', 'people'):
            result['catalogs'][key] = list(dict.fromkeys(result['catalogs'][key] + settings['catalogs'][key]))
    return result


def _nullable_scope(c, table):
    column = next(row for row in c.execute(f'PRAGMA table_info({table})') if row['name'] == 'pid')
    if not column['notnull'] and not column['pk']:
        return
    sql = c.execute('SELECT sql FROM sqlite_master WHERE type=\'table\' AND name=?', (table,)).fetchone()[0]
    indexes = [r[0] for r in c.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name=? AND type IN ('index','trigger') AND sql IS NOT NULL", (table,))]
    temporary = '__global_' + table
    sql = re.sub(r'\ACREATE TABLE\s+(?:IF NOT EXISTS\s+)?(?:"[^"]+"|`[^`]+`|\[[^\]]+\]|\w+)',
                 'CREATE TABLE ' + temporary, sql, count=1, flags=re.I)
    sql = re.sub(r'pid INTEGER PRIMARY KEY REFERENCES', 'pid INTEGER UNIQUE REFERENCES', sql, flags=re.I)
    sql = re.sub(r'pid INTEGER NOT NULL REFERENCES', 'pid INTEGER REFERENCES', sql, flags=re.I)
    c.execute(sql)
    names = ','.join('"' + row['name'] + '"' for row in c.execute(f'PRAGMA table_info({table})'))
    c.execute(f'INSERT INTO {temporary}({names}) SELECT {names} FROM {table}')
    c.execute(f'DROP TABLE {table}')
    c.execute(f'ALTER TABLE {temporary} RENAME TO {table}')
    for sql in indexes:
        c.execute(sql)


def _new_id(pid, value, used):
    candidate = f'p{pid}_{value}'[:74]
    suffix = 1
    while candidate in used:
        candidate = f'p{pid}_{value}'[:70] + '_' + str(suffix)
        suffix += 1
    return candidate


def _merge_layouts(c):
    layouts = [(r['pid'], json.loads(r['data'])) for r in c.execute(
        'SELECT * FROM register_layout WHERE pid IS NOT NULL ORDER BY pid')]
    if not layouts:
        return
    merged = []
    sheet_ids, names, maps, column_maps = set(), set(), {}, {}
    for pid, sheets in layouts:
        maps[pid], column_maps[pid] = {}, {}
        for sheet in sheets:
            sid = sheet['id']
            native = sheet['kind'] != 'table'
            target = next((s for s in merged if native and s['kind'] == sheet['kind']), None)
            if target:
                maps[pid][sid] = target['id']
            else:
                target = copy.deepcopy(sheet)
                target['id'] = _new_id(pid, sid, sheet_ids) if sid in sheet_ids else sid
                name = target['name']
                if name.casefold() in names:
                    name = name[:170] + f' · espace {pid}'
                    while name.casefold() in names:
                        name += '·'
                target['name'] = name
                target['columns'] = []
                names.add(name.casefold()); sheet_ids.add(target['id'])
                maps[pid][sid] = target['id']; merged.append(target)
            mapping = column_maps[pid][sid] = {}
            for column in sheet['columns']:
                cid = column['id']
                existing = next((col for col in target['columns'] if col['id'] == cid), None)
                if existing and (column.get('native') or existing == column):
                    mapping[cid] = cid
                    continue
                col = copy.deepcopy(column)
                if existing:
                    col['id'] = _new_id(pid, cid, {v['id'] for v in target['columns']})
                labels = {v['label'].casefold() for v in target['columns']}
                if col['label'].casefold() in labels:
                    col['label'] = col['label'][:170] + f' · espace {pid}'
                mapping[cid] = col['id']
                # Les sources sont réécrites après résolution de toutes les feuilles.
                col['_origin'] = (pid, sid)
                target['columns'].append(col)
    # Complète les pages natives absentes de certains anciens modèles.
    for sheet in default_layout()['sheets']:
        if not any(s['kind'] == sheet['kind'] for s in merged):
            merged.append(sheet)
    for sheet in merged:
        for column in sheet['columns']:
            origin = column.pop('_origin', None)
            if origin:
                pid, sid = origin
                for rule in [column] + list(column.get('rules', {}).values()):
                    source = rule.get('source')
                    if source:
                        old_sid = source['sheet']
                        source['sheet'] = maps[pid].get(old_sid, old_sid)
                        source['column'] = column_maps[pid].get(old_sid, {}).get(source['column'], source['column'])
    for row in c.execute('SELECT * FROM register_rows WHERE pid IS NOT NULL').fetchall():
        pid, sid = row['pid'], row['sheet_id']
        values = {column_maps.get(pid, {}).get(sid, {}).get(k, k): v
                  for k, v in json.loads(row['values_json']).items()}
        c.execute('UPDATE register_rows SET pid=NULL,sheet_id=?,values_json=? WHERE id=?',
                  (maps.get(pid, {}).get(sid, sid), json.dumps(values, ensure_ascii=False), row['id']))
    for row in c.execute('SELECT v.*,d.pid FROM register_native_values v JOIN quality_documents d ON d.id=v.did').fetchall():
        mapping = column_maps.get(row['pid'], {}).get('native-master', {})
        values = {mapping.get(k, k): v for k, v in json.loads(row['values_json']).items()}
        c.execute('UPDATE register_native_values SET values_json=? WHERE did=?',
                  (json.dumps(values, ensure_ascii=False), row['did']))
    for row in c.execute('SELECT id,pid,sheet_id,column_id FROM register_changes WHERE pid IS NOT NULL').fetchall():
        pid,sid=row['pid'],row['sheet_id']
        c.execute('UPDATE register_changes SET sheet_id=?,column_id=? WHERE id=?',
                  (maps.get(pid,{}).get(sid,sid),column_maps.get(pid,{}).get(sid,{}).get(row['column_id'],row['column_id']),row['id']))
    c.execute('INSERT INTO register_layout(pid,version,data) VALUES(NULL,1,?)',
              (json.dumps(merged, ensure_ascii=False),))


def _preserve_covers(c, sources, settings):
    """Les autres anciennes couvertures restent consultables comme feuilles libres."""
    row = c.execute('SELECT * FROM register_layout WHERE pid IS NULL').fetchone()
    sheets = json.loads(row['data']) if row else default_layout()['sheets']
    changed = False
    from core import stamp
    for pid, original in sources:
        cover = original['cover']
        if not any(cover.values()) or cover == settings['cover']:
            continue
        sid = _new_id(pid,'ancienne-couverture',{s['id'] for s in sheets})
        columns = [dict(id=k,label=caption,type='text',native=False,options=[])
                   for k,caption in (('champ','Champ'),('valeur','Valeur'))]
        sheets.append(dict(id=sid,kind='table',name=f'Page de garde · espace {pid}',columns=columns))
        for key,value in cover.items():
            c.execute('INSERT INTO register_rows VALUES(?,?,?,?,?,?)',
                      (f'{sid}_{key}',None,sid,1,json.dumps(dict(champ=key,valeur=value),ensure_ascii=False),stamp()))
        changed = True
    if changed:
        if row:
            c.execute('UPDATE register_layout SET data=? WHERE pid IS NULL',(json.dumps(sheets,ensure_ascii=False),))
        else:
            c.execute('INSERT INTO register_layout(pid,version,data) VALUES(NULL,1,?)',(json.dumps(sheets,ensure_ascii=False),))


def migrate_registry(store):
    # PRAGMA foreign_keys ne peut pas être modifié au milieu d'une transaction.
    c = sqlite3.connect(store.db, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        c.execute('PRAGMA foreign_keys=OFF')
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM document_settings WHERE key=?', (MARKER,)).fetchone():
            c.rollback()
            return
        for table in TABLES:
            _nullable_scope(c, table)
        for table in ('quality_settings', 'register_layout'):
            c.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS {table}_global ON {table}((1)) WHERE pid IS NULL')
        sources = [(r['pid'],json.loads(r['data'])) for r in c.execute('SELECT pid,data FROM quality_settings WHERE pid IS NOT NULL ORDER BY pid')]
        if sources:
            from core import stamp
            settings = merge_settings(v for _,v in sources)
            c.execute('INSERT INTO quality_settings(pid,data,updated_at) VALUES(NULL,?,?)',
                      (json.dumps(settings, ensure_ascii=False), stamp()))
            for pid,original in sources:
                if original['review_months'] != settings['review_months']:
                    c.execute('UPDATE quality_documents SET review_months_override=? WHERE pid=?',
                              (original['review_months'],pid))
        _merge_layouts(c)
        if sources:
            _preserve_covers(c,sources,settings)
        if c.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError('La migration du registre a échoué au contrôle des relations de la base.')
        c.execute('INSERT INTO document_settings(key,value) VALUES(?,?)', (MARKER, '1'))
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
