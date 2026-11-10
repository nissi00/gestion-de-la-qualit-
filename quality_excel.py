"""Lecture locale du registre Excel : métadonnées uniquement, aucune macro exécutée.

Le fichier source n'est jamais envoyé ni sauvegardé par le service. Les formules
du classeur ne sont pas exécutées ; références et revues sont recalculées par
les règles métier de l'application.
"""
from __future__ import annotations

import math
import posixpath
import re
import unicodedata
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from core import Error


MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_EXPANDED_BYTES = 24 * 1024 * 1024
MAX_RECORDS = 5000
SHEET_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL_NS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise Error('Le fichier Excel contient une structure XML non autorisée.')


def _norm(value):
    value = unicodedata.normalize('NFKD', str(value or '')).casefold()
    return ''.join(c for c in value if c.isalnum() and not unicodedata.combining(c))


def _text(value):
    return '' if value is None else str(value).strip()


def _integer(value, description):
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
        if not math.isfinite(number) or not number.is_integer() or not 1 <= number <= 999999999:
            raise ValueError
        return int(number)
    except (ValueError, TypeError, OverflowError):
        raise Error(f'{description} : un entier positif est attendu.') from None


def _date(value, epoch_1904=False):
    if value in (None, ''):
        return ''
    if isinstance(value, bool):
        raise Error('Date Excel invalide.')
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or value < 0:
            raise Error('Date Excel invalide.')
        base = datetime(1904, 1, 1) if epoch_1904 else datetime(1899, 12, 30)
        # Excel considère à tort 1900 comme bissextile ; les jours 1 à 59
        # doivent être décalés par rapport à l'époque usuelle du format OOXML.
        if not epoch_1904 and 0 < value < 60:
            value += 1
        try:
            return (base + timedelta(days=value)).date().isoformat()
        except (ValueError, OverflowError):
            raise Error('Date Excel hors limites.') from None
    value = _text(value)
    for pattern in ('%Y-%m-%d', '%d/%m/%Y', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            pass
    raise Error(f'Date invalide dans le registre : {value[:40]}.')


class _Workbook:
    def __init__(self, archive):
        self.archive = archive
        self.strings = []
        self.sheets = {}
        root = self.xml('xl/workbook.xml')
        props = root.find(SHEET_NS + 'workbookPr')
        self.epoch_1904 = props is not None and props.get('date1904') in ('1', 'true')
        relationships = self.xml('xl/_rels/workbook.xml.rels')
        targets = {r.get('Id'): r for r in relationships}
        for sheet in root.findall(SHEET_NS + 'sheets/' + SHEET_NS + 'sheet'):
            rel = targets.get(sheet.get(REL_NS + 'id'))
            if rel is None or rel.get('TargetMode') == 'External':
                continue
            target = rel.get('Target', '')
            path = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/' + target)
            if not path.startswith('xl/'):
                raise Error('Chemin de feuille Excel invalide.')
            self.sheets[_norm(sheet.get('name'))] = path
        if 'xl/sharedStrings.xml' in archive.namelist():
            self.strings = [''.join(el.itertext()) for el in self.xml('xl/sharedStrings.xml')]
            if len(self.strings) > 100000 or any(len(s) > 16000 for s in self.strings):
                raise Error('Le registre contient trop de texte.')

    def xml(self, path):
        raw = self.archive.read(path)
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise Error('Le fichier Excel contient une structure XML non autorisée.')
        return ET.fromstring(raw, parser=ET.XMLParser(target=_NoDoctype()))

    def sheet(self, *names):
        path = next((self.sheets[_norm(n)] for n in names if _norm(n) in self.sheets), None)
        if path is None:
            return {}, {}
        root = self.xml(path)
        cells = {}
        for cell in root.iter(SHEET_NS + 'c'):
            address = cell.get('r', '')
            if not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]{0,5}', address):
                raise Error('Adresse de cellule Excel invalide.')
            kind = cell.get('t')
            value = cell.find(SHEET_NS + 'v')
            text = value.text if value is not None else None
            if kind == 'inlineStr':
                inline = cell.find(SHEET_NS + 'is')
                value = ''.join(inline.itertext()) if inline is not None else ''
            elif kind == 's':
                try:
                    index = int(text)
                    if index < 0:
                        raise IndexError
                    value = self.strings[index]
                except (ValueError, TypeError, IndexError):
                    raise Error('Texte de cellule Excel invalide.') from None
            elif kind == 'b':
                value = text == '1'
            elif kind == 'e':
                value = text or ''
            elif kind in ('str', 'd'):
                value = text or ''
            elif text is None:
                value = ''
            else:
                try:
                    value = float(text) if any(c in text for c in '.eE') else int(text)
                except ValueError:
                    value = text
            if value not in (None, ''):
                cells[address] = value
            if len(cells) > 150000:
                raise Error('Le registre contient trop de cellules.')
        # Un lien GED est une information textuelle. Il n'est jamais ouvert
        # ni suivi pendant l'import, même s'il pointe vers le réseau interne.
        links = {}
        rel_path = posixpath.dirname(path) + '/_rels/' + posixpath.basename(path) + '.rels'
        targets = {}
        if rel_path in self.archive.namelist():
            targets = {r.get('Id'): r.get('Target', '') for r in self.xml(rel_path)}
        for link in root.iter(SHEET_NS + 'hyperlink'):
            address = link.get('ref', '')
            target = targets.get(link.get(REL_NS + 'id')) or link.get('location')
            if target:
                links[address] = target
        return cells, links


def _rows(cells):
    rows = {}
    for address, value in cells.items():
        match = re.fullmatch(r'([A-Z]+)(\d+)', address)
        rows.setdefault(int(match[2]), {})[match[1]] = value
    return rows


def _header(rows, required):
    for number, row in sorted(rows.items()):
        if number > 30:
            break
        headers = {_norm(value): col for col, value in row.items()}
        if required <= headers.keys():
            return number, headers
    raise Error('Les en-têtes attendus sont introuvables dans la feuille Liste Maître.')


def _settings(book):
    from quality import default_settings
    settings = default_settings()
    cells, _ = book.sheet("Données d'entre", "Données d'entrée")
    rows = _rows(cells)
    if cells:
        # Disposition du classeur de référence : libellés B/D, codes C/E.
        mapping = {'processes': ('B', 'C'), 'types': ('D', 'E')}
        for key, (label_col, code_col) in mapping.items():
            values = [{'code': _text(row.get(code_col)), 'label': _text(row.get(label_col))}
                      for n, row in sorted(rows.items()) if n >= 3 and row.get(code_col)]
            if values:
                settings['catalogs'][key] = values
        for key, column in [('statuses', 'F'), ('classifications', 'G'), ('reasons', 'L'), ('people', 'N')]:
            values = [_text(row[column]) for n, row in sorted(rows.items()) if n >= 3 and row.get(column)]
            if values:
                settings['catalogs'][key] = list(dict.fromkeys(values))
        if cells.get('J3') not in (None, ''):
            settings['review_months'] = _integer(cells['J3'], 'Périodicité de revue')
    cells, _ = book.sheet('Page de garde')
    cover = settings['cover']
    for key, address in [('title', 'B5'), ('reference', 'H5'), ('indice', 'H6'), ('writer', 'B14'), ('approver', 'D14')]:
        if cells.get(address):
            cover[key] = _text(cells[address])
    if cells.get('B16'):
        cover['effect_date'] = _date(cells['B16'], book.epoch_1904)
    # Cases de classification du cartouche ; le texte de la colonne C est
    # lui-même un intitulé, et non la valeur sélectionnée.
    for check, label in [('E9', 'Public'), ('G9', 'Interne'), ('I9', 'Confidentiel')]:
        if cells.get(check) is True:
            cover['classification'] = label
            break
    return settings


def _documents(book):
    cells, links = book.sheet('Liste Maître', 'Liste Maitre')
    if not cells:
        raise Error('Le classeur ne contient pas de feuille Liste Maître.')
    rows = _rows(cells)
    header, columns = _header(rows, {'reference', 'type', 'processus', 'n'})
    if 'intituledudocument' not in columns and 'intitule' in columns:
        columns['intituledudocument'] = columns['intitule']
    fields = {'title': 'intituledudocument', 'doc_type': 'type', 'process_code': 'processus',
              'indice': 'indice', 'writer': 'redacteur', 'verifier': 'verificateur', 'approver': 'approbateur',
              'status': 'statut', 'classification': 'classification', 'location': 'emplacementgedlien'}
    documents = []
    for row_number, row in sorted(rows.items()):
        if row_number <= header:
            continue
        # Les lignes contenant uniquement des formules de contrôle/revue
        # ne sont pas des documents.
        if not any(row.get(columns.get(h, '')) not in (None, '') for h in ('type', 'processus', 'intituledudocument')):
            continue
        item = {key: _text(row.get(columns.get(h, ''))) for key, h in fields.items()}
        item['number'] = _integer(row.get(columns['n']), f'Liste Maître, ligne {row_number}, N°')
        item['reference'] = f"{item['doc_type']}-{item['process_code']}-{item['number']:03d}"
        saved_ref = _text(row.get(columns['reference']))
        if saved_ref and saved_ref != item['reference']:
            raise Error(f'Liste Maître, ligne {row_number} : référence incohérente avec le type, le processus et le numéro.')
        item['effect_date'] = _date(row.get(columns.get('datedeffet', '')), book.epoch_1904)
        link_column = columns.get('emplacementgedlien')
        if link_column:
            item['location'] = links.get(f'{link_column}{row_number}', item['location'])
        documents.append(item)
        if len(documents) > MAX_RECORDS:
            raise Error('Le registre est limité à 5 000 documents par import.')
    return documents


def _history(book):
    cells, _ = book.sheet('Historique des révisions', 'Historique des revisions')
    if not cells:
        return []
    rows = _rows(cells)
    header, columns = _header(rows, {'reference', 'indice', 'datedeffet'})
    if 'intituleauto' not in columns:
        for alias in ('intitule', 'intituledudocument'):
            if alias in columns:
                columns['intituleauto'] = columns[alias]
                break
    fields = {'reference': 'reference', 'title': 'intituleauto', 'indice': 'indice',
              'nature': 'naturedelamodification', 'reason': 'motif', 'writer': 'redacteur', 'verifier': 'verificateur', 'approver': 'approbateur'}
    result = []
    for row_number, row in sorted(rows.items()):
        if row_number <= header or not row.get(columns['reference']):
            continue
        item = {key: _text(row.get(columns.get(h, ''))) for key, h in fields.items()}
        item['effect_date'] = _date(row.get(columns['datedeffet']), book.epoch_1904)
        previous = re.search(r'ancienne\s+r[ée]f[ée]rence\s*:\s*([A-Z0-9&_.]+-[A-Z0-9&_.]+-[0-9]+)',
                             item['nature'], re.IGNORECASE)
        if previous:
            item['old_reference'] = previous.group(1)
        result.append(item)
        if len(result) > MAX_RECORDS:
            raise Error('Le registre est limité à 5 000 lignes historiques par import.')
    return result


def read_register(path):
    """Retourner les données métier du modèle fourni, sans altérer le fichier."""
    path = Path(path)
    try:
        if path.suffix.casefold() not in ('.xlsx', '.xlsm'):
            raise Error('Choisissez un classeur Excel .xlsx ou .xlsm.')
        if path.stat().st_size > MAX_FILE_BYTES:
            raise Error('Le classeur Excel est limité à 8 Mo.')
        with ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 512 or sum(i.file_size for i in infos) > MAX_EXPANDED_BYTES:
                raise Error('Le contenu décompressé du classeur est trop volumineux.')
            if len({i.filename for i in infos}) != len(infos):
                raise Error('Le classeur contient des entrées en double.')
            book = _Workbook(archive)
            return {'settings': _settings(book), 'documents': _documents(book), 'history': _history(book)}
    except Error:
        raise
    except (OSError, BadZipFile, KeyError, ET.ParseError, ValueError, OverflowError,
            RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise Error('Lecture du classeur impossible. Vérifiez le format et les feuilles du registre.') from exc
