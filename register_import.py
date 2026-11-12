"""Import comparatif : modèle documentaire conservé, compléments ajoutés.

Le plan est produit dans l’archive déjà ouverte par le lecteur borné OOXML.
Les libellés techniques restent stables malgré les renommages d’affichage.
"""
from __future__ import annotations

import copy
import json
import re

from core import Error, stamp
from quality import _parse_reference
from quality_excel import _norm, _text, _integer, _date, _settings
from register_excel import read_workbook, column_name
from register_structure import identifier, default_layout, MASTER, HISTORY, MAX_ROWS, MAX_CELLS, cell_value


SHEET_ALIASES = { _norm(sheet['name']): sheet['id'] for sheet in default_layout()['sheets'] }
SHEET_ALIASES[_norm("Données d'entre")] = 'native-inputs'
FIELD_ALIASES = {sid: {_norm(label): field for field, label in columns}
                 for sid, columns in (('native-master', MASTER), ('native-history', HISTORY))}
FIELD_ALIASES['native-master'].update(intituledudocument='title', intitule='title', nomdudocument='title')
FIELD_ALIASES['native-history'].update(intituleauto='title', intituledudocument='title')
CANONICAL_SOURCES = {'native-inputs': set('BCDEFGIJLN'), 'native-cover': set('ABCDEFGHI'),
                     'native-revision': set('ABCD'), 'native-dashboard': set('ABCDEFGHIJKLMNOPQR'),
                     'native-help': set('AB')}


def read_import_plan(path, layout, header_rows=None):
    return read_workbook(path, header_rows=header_rows, transform=lambda book, parsed: _plan(book, parsed, layout))


def _field_bindings(sheet, target):
    aliases = dict(FIELD_ALIASES[sheet['target_id']])
    for col in target['columns']:
        if col.get('native'): aliases.setdefault(_norm(col['label']), col['id'])
    bindings, seen = {}, set()
    for col in sheet['columns']:
        field = aliases.get(_norm(col['label']))
        if field:
            if field in seen: raise Error(f'« {sheet["source_name"]} » : plusieurs colonnes désignent le même champ {field}.')
            bindings[col['id']] = field; seen.add(field)
    return bindings


def _extras_column(column):
    result = copy.deepcopy(column); result.pop('rules', None)
    choices = list(column.get('options', []))
    for rule in column.get('rules', {}).values(): choices += rule.get('options', [])
    result['options'] = list(dict.fromkeys(choices)); result['native'] = False
    return result


def _plan(book, parsed, layout):
    sheets = copy.deepcopy(layout['sheets']); targets = {s['id']: s for s in sheets}
    native_sheets, extras, free, mapped = {}, [], [], set()
    master_values, history_values, docs, history = [], [], [], []
    for source in parsed['sheets']:
        sid = SHEET_ALIASES.get(_norm(source['source_name']))
        if sid and sid in mapped: raise Error('Deux feuilles du classeur correspondent à la même rubrique du modèle.')
        source['target_id'] = sid
        rows = [r for r in parsed['rows'] if r['sheet_id'] == source['id']]
        source['preview_rows'] = rows[:20]
        source['preview_count'] = len(rows)
        bindings = _field_bindings(source, targets[sid]) if sid in FIELD_ALIASES else {}
        fields = set(bindings.values())
        usable = (sid == 'native-master' and 'title' in fields and ('reference' in fields or {'doc_type','process_code','number'} <= fields)) or (
                  sid == 'native-history' and {'reference','indice'} <= fields)
        # Les catalogues du modèle initial gardent leur disposition explicite.
        # Une feuille portant le même nom mais d’une autre structure reste visible.
        if sid == 'native-inputs':
            cells, _ = book.sheet("Données d'entrée", "Données d'entre")
            usable = (_norm(cells.get('B2')) == 'processus' and _norm(cells.get('D2')) in ('typedocument','typededocument')
                      and _norm(cells.get('F2')) == 'statut' and _norm(cells.get('G2')) == 'classification')
        elif sid and sid not in FIELD_ALIASES:
            usable = True
        if not sid or not usable:
            name = source['source_name'] if not sid else source['source_name']+' — compléments'
            free.append((source, rows, name)); source['mapping'] = 'Feuille libre : '+name
            if sid: parsed['warnings'].append(f'« {source["source_name"]} » ne contient pas les champs du modèle : données conservées dans un tableau complémentaire.')
            continue
        mapped.add(sid); native_sheets[sid] = source
        source['mapping'] = 'Rubrique existante : '+targets[sid]['name']
        if sid in FIELD_ALIASES:
            _, hyperlinks = book.sheet(source['source_name'])
            location_column = next((column_name(i) for i,col in enumerate(source['columns'],1) if bindings.get(col['id'])=='location'), None)
            added = []
            for col in source['columns']:
                if col['id'] in bindings or (sid == 'native-master' and _norm(col['label']) in ('controle', 'clecompteur', 'clenauto')): continue
                candidates = [c for c in targets[sid]['columns'] if not c.get('native') and _norm(c['label']) == _norm(col['label'])]
                existing = candidates[0] if candidates else None
                if existing is None:
                    existing = _extras_column(col); targets[sid]['columns'].append(existing); extras.append((sid, existing['label']))
                elif existing.get('type')=='choice':
                    existing['options']=list(dict.fromkeys(existing.get('options',[])+_extras_column(col).get('options',[])))
                added.append((col['id'], existing['id']))
            for row in rows:
                if row.get('source_row',0)<=source['header_row']: continue
                values = {field: row['values'].get(cid, '') for cid, field in bindings.items()}
                if sid == 'native-master':
                    if not any(values.get(k) not in (None, '') for k in ('title','doc_type','process_code','reference')): continue
                    ref = _text(values.get('reference'))
                    parsed_ref = _parse_reference(ref) if ref else None
                    kind = _text(values.get('doc_type')) if 'doc_type' in fields else (parsed_ref[1] if parsed_ref else '')
                    process = _text(values.get('process_code')) if 'process_code' in fields else (parsed_ref[2] if parsed_ref else '')
                    number = _integer(values.get('number'), f'Liste Maître, ligne {row.get("source_row", "")}, N°') if 'number' in fields else (parsed_ref[3] if parsed_ref else None)
                    if number is None: raise Error('Une référence complète ou un numéro est nécessaire pour mapper la Liste Maître.')
                    expected = f'{kind}-{process}-{number:03d}'
                    if ref and ref != expected: raise Error('Référence incohérente avec le type, le processus et le numéro.')
                    document = {key: _text(values.get(key)) for key in ('title','indice','writer','verifier','approver','status','classification','location')}
                    document.update(reference=expected, doc_type=kind, process_code=process, number=number,
                                    effect_date=_date(values.get('effect_date'), book.epoch_1904))
                    if location_column:
                        document['location']=hyperlinks.get(location_column+str(row.get('source_row','')),document['location'])
                    docs.append(document); identity = expected
                    destination = master_values
                else:
                    if not values.get('reference'): continue
                    entry = {key: _text(values.get(key)) for key in ('reference','title','indice','nature','reason','writer','verifier','approver')}
                    entry['effect_date'] = _date(values.get('effect_date'), book.epoch_1904)
                    previous = re.search(r'ancienne\s+r[ée]f[ée]rence\s*:\s*([A-Z0-9&_.]+-[A-Z0-9&_.]+-[0-9]+)', entry['nature'], re.I)
                    if previous: entry['old_reference'] = previous[1]
                    identity = len(history); history.append(entry); destination = history_values
                custom = {cid: row['values'].get(original, '') for original, cid in added}
                if custom: destination.append(dict(identity=identity, values=custom))
        else:
            # Les colonnes sortant de la structure cartouche/catalogues restent
            # consultables dans un complément, sans dupliquer toute la feuille.
            extra_cols = [col for i, col in enumerate(source['columns'], 1) if column_name(i) not in CANONICAL_SOURCES[sid]]
            if extra_cols:
                subset = dict(source, columns=extra_cols)
                subrows = [dict(r, values={col['id']:r['values'][col['id']] for col in extra_cols if col['id'] in r['values']}) for r in rows]
                subrows = [r for r in subrows if r['values']]
                if subrows: free.append((subset, subrows, source['source_name']+' — compléments'))
    # Une seule lecture de l’archive ; ne confie aux réglages historiques que
    # les feuilles reconnues, jamais un homonyme de structure étrangère.
    filtered = copy.copy(book)
    allowed = {_norm(s['source_name']) for sid, s in native_sheets.items() if sid in ('native-inputs','native-cover')}
    filtered.sheets = {name:path for name,path in book.sheets.items() if name in allowed}
    native = dict(settings=_settings(filtered), documents=docs, history=history) if mapped else None
    final_rows, id_map, col_map = [], {}, {}
    additions = 0
    for source, rows, name in free:
        candidates = [s for s in sheets if s['kind'] == 'table' and _norm(s['name']) == _norm(name)]
        if len(candidates) > 1: raise Error('Plusieurs feuilles libres portent un nom équivalent : renommez-les avant l’import.')
        target = candidates[0] if candidates else dict(id=identifier(), name=name, kind='table', columns=[])
        if not candidates:
            # Un nom personnalisé peut déjà être utilisé par une rubrique.
            used = {s['name'].casefold() for s in sheets}; title, suffix = name, 2
            while target['name'].casefold() in used:
                target['name'] = f'{title} ({suffix})'; suffix += 1
            sheets.append(target); additions += 1
        id_map[source['id']] = target['id']
        for col in source['columns']:
            matching = [c for c in target['columns'] if _norm(c['label']) == _norm(col['label'])]
            if len(matching) > 1: raise Error('Plusieurs colonnes libres portent un nom équivalent.')
            dest = matching[0] if matching else copy.deepcopy(col)
            if not matching:
                target['columns'].append(dest); extras.append((target['id'], dest['label']))
            elif dest.get('type')=='choice':
                dest['options']=list(dict.fromkeys(dest.get('options',[])+col.get('options',[])))
                dest.setdefault('_import_lists',[]).append(copy.deepcopy(col))
            col_map[(source['id'], col['id'])] = dest['id']
        for row in rows:
            final_rows.append(dict(id=row['id'], sheet_id=target['id'], values={col_map[(source['id'], cid)]:value for cid,value in row['values'].items()}))
        if not source.get('mapping', '').startswith('Rubrique'):
            source['mapping'] = 'Tableau libre : '+target['name']
    # Rebrancher les listes sur les nouveaux identifiants de feuilles/colonnes.
    for target in sheets:
        for col in target['columns']:
            for incoming in col.pop('_import_lists',[]):
                src=incoming.get('source')
                if src and src['sheet'] in id_map and (src['sheet'],src['column']) in col_map:
                    new_source=dict(sheet=id_map[src['sheet']],column=col_map[(src['sheet'],src['column'])],rows=src['rows'])
                    old_source=col.get('source')
                    if old_source and (old_source['sheet'],old_source['column'])==(new_source['sheet'],new_source['column']):
                        old_source['rows']=list(dict.fromkeys(old_source['rows']+new_source['rows']))
                if incoming.get('rules'):col.setdefault('rules',{}).update(incoming['rules'])
            for rule in [col] + list(col.get('rules', {}).values()):
                src = rule.get('source')
                if src and src['sheet'] in id_map and (src['sheet'],src['column']) in col_map:
                    rule['source'] = dict(sheet=id_map[src['sheet']], column=col_map[(src['sheet'],src['column'])], rows=src['rows'])
                elif src and src['sheet'] not in {s['id'] for s in layout['sheets']}:
                    rule.pop('source', None)
    payload = dict(sheets=sheets, rows=final_rows, native=native, master_values=master_values,
                   history_values=history_values)
    if len(json.dumps(payload,ensure_ascii=False).encode())>12*1024*1024:
        raise Error('Le contenu comparé dépasse 12 Mo.')
    return dict(sheets=sheets, rows=final_rows, native=native, master_values=master_values,
                history_values=history_values, preview=parsed['sheets'], warnings=parsed['warnings'],
                mapped_sheets=len(mapped), added_sheets=additions, added_columns=len(extras),
                focus=('native-master' if 'native-master' in native_sheets else next(iter(native_sheets), final_rows[0]['sheet_id'] if final_rows else sheets[0]['id'])))


def apply_import(register, token, pid, data):
    """Une transaction pour les fiches, colonnes, cellules et compteurs."""
    with register.store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        user, _, _ = register._access(c, token, pid, write=True, manage=True)
        old = register._layout(c, pid); register._version(data, old['version'])
        sheets = register._validate(data.get('sheets'), old['sheets'])
        rows = data.get('rows')
        if type(rows) is not list or len(rows) > MAX_ROWS: raise Error('Lignes importées invalides ou trop nombreuses.')
        native = data.get('native')
        result = register.store.quality._import_register(c, user, pid, native, append=True) if native is not None else {}
        lookup = {s['id']: {col['id']:col for col in s['columns']} for s in sheets}
        kinds = {s['id']:s['kind'] for s in sheets}
        existing = register._rows(c, pid); fingerprints = {(r['sheet_id'], json.dumps(r['values'], sort_keys=True, ensure_ascii=False)):r['id'] for r in existing}
        appended, reused, ids = [], 0, {}
        for row in rows:
            if type(row) is not dict or kinds.get(row.get('sheet_id')) != 'table' or type(row.get('values')) is not dict:
                raise Error('Ligne de feuille libre invalide.')
            from register_structure import _id
            _id(row.get('id'))
            sid = row['sheet_id']
            if set(row['values']) - lookup[sid].keys(): raise Error('Colonne importée introuvable.')
            values = {cid:cell_value(value, lookup[sid][cid], value) for cid,value in row['values'].items()}
            fingerprint = sid, json.dumps(values, sort_keys=True, ensure_ascii=False)
            if fingerprint in fingerprints:
                ids[row['id']] = fingerprints[fingerprint]; reused += 1; continue
            if c.execute('SELECT 1 FROM register_rows WHERE id=?', (row['id'],)).fetchone(): raise Error('Identifiant de ligne déjà utilisé.', 409)
            c.execute('INSERT INTO register_rows VALUES(?,?,?,?,?,?)', (row['id'], pid, sid, 1, json.dumps(values, ensure_ascii=False), stamp()))
            fingerprints[fingerprint] = row['id']; ids[row['id']] = row['id']; appended.append(row)
        for sheet in sheets:
            for col in sheet['columns']:
                if 'rules' in col: col['rules'] = {ids.get(rid,rid):rule for rid,rule in col['rules'].items()}
                for rule in [col] + list(col.get('rules',{}).values()):
                    if rule.get('source'): rule['source']['rows'] = list(dict.fromkeys(ids.get(rid,rid) for rid in rule['source']['rows']))
        _import_extra_values(register, c, user, pid, lookup, data, result)
        all_rows = register._rows(c,pid)
        if len(all_rows) > MAX_ROWS or sum(len(r['values']) for r in all_rows) > MAX_CELLS:
            raise Error('Limite de lignes ou cellules du registre dépassée.')
        for row in all_rows:
            for cid,value in row['values'].items(): cell_value(value,lookup[row['sheet_id']][cid],value)
        for row in c.execute('SELECT v.* FROM register_native_values v JOIN quality_documents d ON d.id=v.did WHERE d.pid=?',(pid,)):
            for cid,value in json.loads(row['values_json']).items(): cell_value(value,lookup['native-master'][cid],value)
        # Une nouvelle colonne doit aussi rester compatible avec les valeurs
        # présentes avant l’import. Les anciennes définitions ne sont pas retirées.
        c.execute('INSERT INTO register_layout VALUES(?,?,?) ON CONFLICT(pid) DO UPDATE SET version=excluded.version,data=excluded.data',
                  (pid,old['version']+1,json.dumps(sheets,ensure_ascii=False)))
        register._log(c,user,pid,'Import comparatif',new=dict(layout=sheets,rows=rows,native=native))
        register.store.audit(c,user['id'],pid,'Import comparatif du registre : mappage du modèle et ajout des compléments')
        result.pop('document_ids',None); result.pop('history_ids',None)
        return dict(result,ok=True,version=old['version']+1,rows_imported=len(appended),rows_kept=reused)


def _import_extra_values(register, c, user, pid, lookup, data, result):
    from register_structure import MAX_ROWS
    for group, sid in (('master_values','native-master'),('history_values','native-history')):
        records = data.get(group,[])
        if type(records) is not list or len(records)>MAX_ROWS: raise Error('Compléments documentaires invalides.')
        for record in records:
            if type(record) is not dict or type(record.get('values')) is not dict: raise Error('Valeurs supplémentaires invalides.')
            identity = record.get('identity')
            if group == 'master_values':
                if type(identity) is not str: raise Error('Référence du complément invalide.')
                entity = result.get('document_ids',{}).get(identity)
                if entity is None: raise Error('Fiche du complément introuvable.')
                current = c.execute('SELECT values_json FROM register_native_values WHERE did=?',(entity,)).fetchone()
            else:
                ids = result.get('history_ids',[])
                if type(identity) is not int or not 0<=identity<len(ids): raise Error('Révision du complément introuvable.')
                entity=ids[identity]; rid='history-'+str(entity)
                occupied=c.execute('SELECT pid,sheet_id FROM register_rows WHERE id=?',(rid,)).fetchone()
                if occupied and (occupied['pid']!=pid or occupied['sheet_id']!=sid): raise Error('Identifiant historique déjà utilisé.',409)
                current=c.execute('SELECT values_json FROM register_rows WHERE id=? AND pid=?',(rid,pid)).fetchone()
            old=json.loads(current['values_json']) if current else {}; merged=dict(old)
            for cid,value in record['values'].items():
                col=lookup[sid].get(cid)
                if col is None or col.get('native'): raise Error('Une valeur libre ne peut pas remplacer un champ documentaire intégré.')
                if cid not in old or old[cid]=='': merged[cid]=cell_value(value,col,value)
            if group == 'master_values':
                c.execute('INSERT INTO register_native_values VALUES(?,?) ON CONFLICT(did) DO UPDATE SET values_json=excluded.values_json',(entity,json.dumps(merged,ensure_ascii=False)))
                if merged!=old: c.execute('UPDATE quality_documents SET version=version+1 WHERE id=?',(entity,))
            else:
                c.execute('INSERT INTO register_rows VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET version=version+1,values_json=excluded.values_json',
                          (rid,pid,sid,1,json.dumps(merged,ensure_ascii=False),stamp()))
