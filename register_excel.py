"""Lecture structurelle OOXML locale, sans macro, calcul ni accès réseau.

Les feuilles deviennent des tableaux indépendants. Les listes explicites,
plages simples et noms définis de validation sont résolus depuis le classeur.
Les formules de données ne sont jamais exécutées : seule leur valeur en cache
est reprise. Les constructions non résolues sont signalées avant import.
"""
from __future__ import annotations

import json
import math
import posixpath
import re
import zlib
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from xml.etree import ElementTree as ET

from core import Error
from quality_excel import _Workbook, _norm, _date, MAX_FILE_BYTES, MAX_EXPANDED_BYTES, SHEET_NS, REL_NS
from register_structure import identifier, MAX_SHEETS, MAX_COLUMNS, MAX_ROWS, MAX_CELLS

RANGE = re.compile(r'\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})(?::\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6}))?\Z')


def column_number(name):
    value = 0
    for char in name:
        value = value * 26 + ord(char) - 64
    return value


def column_name(number):
    result = ''
    while number:
        number, digit = divmod(number - 1, 26)
        result = chr(65 + digit) + result
    return result


def rectangle(value):
    match = RANGE.fullmatch(value)
    if not match:
        raise ValueError('Plage non rectangulaire')
    a, b, c, d = match.groups()
    return column_number(a), int(b), column_number(c or a), int(d or b)


def _unique(label, used, fallback):
    label = str(label).strip()[:180] or fallback
    candidate, i = label, 2
    while candidate.casefold() in used:
        candidate = f'{label} ({i})'; i += 1
    used.add(candidate.casefold())
    return candidate


def _date_styles(book):
    if 'xl/styles.xml' not in book.archive.namelist():
        return set()
    root = book.xml('xl/styles.xml')
    custom = {int(el.get('numFmtId')): el.get('formatCode', '') for el in root.findall(SHEET_NS+'numFmts/'+SHEET_NS+'numFmt')}
    result = set()
    for index, xf in enumerate(root.findall(SHEET_NS+'cellXfs/'+SHEET_NS+'xf')):
        fmt = int(xf.get('numFmtId', '0'))
        code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', '', custom.get(fmt, '')).lower()
        if fmt in set(range(14, 18)) | set(range(27, 37)) | set(range(50, 59)) or ('y' in code and ('d' in code or 'm' in code)):
            result.add(index)
    return result


def read_workbook(path, *, header_rows=None, existing_names=(), transform=None):
    path = Path(path)
    if path.suffix.lower() not in ('.xlsx', '.xlsm'):
        raise Error('Choisissez un classeur .xlsx ou .xlsm. Le format .xls doit être converti dans Excel.')
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise Error('Le classeur est limité à 8 Mo.')
        with ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 2048 or sum(i.file_size for i in infos) > MAX_EXPANDED_BYTES or len({i.filename for i in infos}) != len(infos):
                raise Error('Archive Excel trop volumineuse ou entrées en double.')
            book = _Workbook(archive)
            result = _read(book, header_rows or {}, existing_names)
            return transform(book, result) if transform else result
    except Error:
        raise
    except (OSError, KeyError, ValueError, TypeError, IndexError, OverflowError, ET.ParseError,
            BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as error:
        raise Error('Lecture Excel impossible : classeur invalide, chiffré ou format non pris en charge.') from error


def _read(book, header_rows, existing_names):
    root = book.xml('xl/workbook.xml')
    relationships = {r.get('Id'): r for r in book.xml('xl/_rels/workbook.xml.rels')}
    raw_sheets = []
    for index, sheet in enumerate(root.findall(SHEET_NS+'sheets/'+SHEET_NS+'sheet')):
        rel = relationships.get(sheet.get(REL_NS+'id'))
        if rel is None or rel.get('TargetMode') == 'External' or not rel.get('Type', '').endswith('/worksheet'):
            continue
        target = rel.get('Target', '')
        path = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
        if not path.startswith('xl/'):
            raise Error('Chemin de feuille invalide.')
        sid = identifier(); name = sheet.get('name', f'Feuille {index+1}')
        book.sheets[_norm(sid)] = path
        cells, _ = book.sheet(sid)
        raw_sheets.append(dict(id=sid, source_name=name, index=index, path=path, cells=cells, xml=book.xml(path)))
    if not raw_sheets or len(raw_sheets) > MAX_SHEETS - 7:
        raise Error(f'Le classeur doit contenir entre 1 et {MAX_SHEETS-7} feuilles de calcul.')
    date_styles = _date_styles(book)
    names = {(n.get('localSheetId', ''), n.get('name', '').casefold()): n.text or ''
             for n in root.findall(SHEET_NS+'definedNames/'+SHEET_NS+'definedName')}
    used_names = {n.casefold() for n in existing_names}
    sheets, rows, warnings = [], [], []
    address_map, sheet_map = {}, {s['source_name'].casefold(): s for s in raw_sheets}
    formula_count = 0
    for raw in raw_sheets:
        cells = raw['cells']
        by_row = {}
        for address, value in cells.items():
            match = re.fullmatch(r'([A-Z]+)(\d+)', address)
            col, row = column_number(match[1]), int(match[2])
            by_row.setdefault(row, {})[col] = value
        dates = set()
        for cell in raw['xml'].iter(SHEET_NS+'c'):
            address = cell.get('r')
            if cell.find(SHEET_NS+'f') is not None:
                formula_count += 1
            if int(cell.get('s', '0')) in date_styles and type(cells.get(address)) in (int, float):
                cells[address] = _date(cells[address], book.epoch_1904); dates.add(address)
                match = re.fullmatch(r'([A-Z]+)(\d+)', address)
                by_row[int(match[2])][column_number(match[1])] = cells[address]
        max_col = max((max(r) for r in by_row.values()), default=1)
        if max_col > MAX_COLUMNS:
            raise Error(f'« {raw["source_name"]} » dépasse {MAX_COLUMNS} colonnes utilisées.')
        candidates = [(n, values) for n, values in sorted(by_row.items()) if n <= 50]
        header = header_rows.get(raw['source_name'])
        if header is None:
            peak = max((len(v) for _, v in candidates), default=1)
            header = next((n for n, values in candidates if len(values) >= max(1, peak * .6)
                           and sum(type(v) is str for v in values.values()) >= len(values) * .6), 1)
        if type(header) is not int or not 0 <= header <= 1000000:
            raise Error('Numéro de ligne d’en-tête invalide.')
        raw['header_row'] = header
        labels = set(); columns = []
        for col in range(1, max_col+1):
            value = by_row.get(header, {}).get(col, '')
            caption = _unique(value, labels, 'Colonne '+column_name(col))
            samples = [values[col] for n, values in by_row.items() if n != header and col in values]
            addresses = [column_name(col)+str(n) for n, values in by_row.items() if n != header and col in values]
            kind = 'date' if samples and all(a in dates for a in addresses) else (
                'boolean' if samples and all(type(v) is bool for v in samples) else
                'number' if samples and all(type(v) in (int, float) and math.isfinite(v) for v in samples) else 'text')
            columns.append(dict(id=identifier('c'), label=caption, type=kind, options=[], native=False))
        name = _unique(raw['source_name'], used_names, 'Feuille')
        sheet = dict(id=raw['id'], kind='table', name=name, columns=columns,
                     source_name=raw['source_name'], header_row=header)
        raw['columns'] = columns
        raw['original_types'] = {col['id']: col['type'] for col in columns}
        sheets.append(sheet)
        if name != raw['source_name']:
            warnings.append(f'Feuille « {raw["source_name"]} » importée sous « {name} » : nom déjà utilisé.')
        if by_row and min(by_row) < header:
            warnings.append(f'« {name} » : les lignes précédant l’en-tête sont conservées dans le tableau.')
        for number, values in sorted(by_row.items()):
            if number == header:
                continue
            row = dict(id=identifier('r'), sheet_id=raw['id'], source_row=number,
                       values={columns[col-1]['id']: value for col, value in values.items()})
            rows.append(row)
            for col in range(1, max_col+1):
                address_map[(raw['id'], column_name(col)+str(number))] = (row['id'], columns[col-1]['id'])
        if not by_row:
            warnings.append(f'« {name} » est vide : une colonne modifiable a été créée.')
    if len(rows) > MAX_ROWS or sum(len(r['values']) for r in rows) > MAX_CELLS:
        raise Error(f'Le classeur dépasse {MAX_ROWS} lignes ou {MAX_CELLS} cellules.')
    validation_weight = 0
    for raw in raw_sheets:
        for validation in (el for el in raw['xml'].iter() if el.tag.rsplit('}', 1)[-1] == 'dataValidation'):
            if validation.get('type') != 'list':
                if validation.get('type'):
                    warnings.append(f'« {raw["source_name"]} » : validation {validation.get("type")} non reproduite.')
                continue
            formula_node = next((el for el in validation if el.tag.rsplit('}', 1)[-1] == 'formula1'), None)
            formula = ''.join(formula_node.itertext()) if formula_node is not None else ''
            rule = _list_rule(formula, raw, names, sheet_map, address_map)
            if rule is None:
                warnings.append(f'« {raw["source_name"]} » : liste non résolue ({formula[:100]}), saisie libre conservée.')
                continue
            reference = validation.get('sqref') or next((''.join(el.itertext()) for el in validation if el.tag.rsplit('}', 1)[-1] == 'sqref'), '')
            for area in reference.split():
                try:
                    c1, r1, c2, r2 = rectangle(area)
                except ValueError:
                    warnings.append(f'« {raw["source_name"]} » : plage de validation non prise en charge.'); continue
                if c1 > c2 or r1 > r2 or c2 > MAX_COLUMNS:
                    continue
                for col in range(c1, min(c2, len(raw['columns']))+1):
                    target = raw['columns'][col-1]
                    # La première règle sert aux nouvelles lignes. Les exceptions
                    # de chaque cellule existante restent rattachées à son identifiant.
                    if target['type'] != 'choice':
                        target.update(type='choice', options=rule['options'])
                        if 'source' in rule:
                            target['source'] = rule['source']
                    for (sid, address), (rid, cid) in address_map.items():
                        if sid == raw['id'] and cid == target['id']:
                            number = int(re.search(r'\d+', address)[0])
                            if r1 <= number <= r2:
                                validation_weight += len(rule.get('options', [])) + len(rule.get('source', {}).get('rows', []))
                                if validation_weight > 300000:
                                    raise Error('Les listes de validation du classeur sont trop volumineuses.')
                                target.setdefault('rules', {})[rid] = dict(rule)
    # Une validation appliquée à C15 ne contraint pas les autres cellules de C.
    # La règle de colonne sert aux nouvelles lignes ; les exceptions sont conservées.
    for raw in raw_sheets:
        for col in raw['columns']:
            if col['type'] == 'choice':
                rules = col.setdefault('rules', {})
                for (sid, _), (rid, cid) in address_map.items():
                    if sid == raw['id'] and cid == col['id'] and rid not in rules:
                        rules[rid] = dict(type=raw['original_types'][cid], options=[], source=None)
    if formula_count:
        warnings.append(f'{formula_count} cellule(s) avec formule : valeurs en cache uniquement ; aucun recalcul ni macro.')
    warnings.append('Mise en forme Excel, graphiques, cellules fusionnées et macros non reproduits. Les fichiers externes ne sont pas consultés.')
    result = dict(sheets=sheets, rows=rows, warnings=list(dict.fromkeys(warnings)))
    if len(json.dumps(result, ensure_ascii=False).encode()) > 12 * 1024 * 1024:
        raise Error('Le contenu structuré dépasse 12 Mo.')
    return result


def _list_rule(formula, raw, names, sheet_map, address_map):
    formula = formula.strip().removeprefix('=').strip()
    if formula.startswith('"') and formula.endswith('"'):
        return dict(options=list(dict.fromkeys(formula[1:-1].replace('""', '"').split(','))))
    for _ in range(8):
        named = names.get((str(raw['index']), formula.casefold()), names.get(('', formula.casefold())))
        if named is None:
            break
        formula = named.strip().removeprefix('=')
    if '!' in formula:
        name, area = formula.rsplit('!', 1)
        name = name.strip("'").replace("''", "'")
        source = sheet_map.get(name.casefold())
    else:
        source, area = raw, formula
    if source is None or '[' in formula or '(' in formula:
        return None
    try:
        c1, r1, c2, r2 = rectangle(area)
    except ValueError:
        return None
    if c1 != c2 or r2 < r1 or c1 > len(source['columns']):
        return None
    found = [(address, target) for (sid, address), target in address_map.items()
             if sid == source['id'] and re.match(r'[A-Z]+', address)[0] == column_name(c1)
             and r1 <= int(re.search(r'\d+', address)[0]) <= r2]
    values = [str(source['cells'].get(address, '')) for address, _ in found if source['cells'].get(address, '') != '']
    # Une plage ciblant la cellule d’en-tête garde aussi sa valeur comme choix
    # fixe ; celle-ci ne correspond pas à une ligne de données modifiable.
    header_address = column_name(c1)+str(source['header_row'])
    if r1 <= source['header_row'] <= r2 and header_address in source['cells']:
        return dict(options=list(dict.fromkeys([str(source['cells'][header_address])] + values)))
    return dict(options=list(dict.fromkeys(values)), source=dict(sheet=source['id'],
                column=source['columns'][c1-1]['id'], rows=[target[0] for _, target in found]))
