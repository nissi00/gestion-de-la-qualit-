"""Protection d'un classeur de circuit et empreinte indépendante des commentaires."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
import posixpath
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from word_review import MC, R

SCHEME = 'excel-comments-v1'
S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
O = 'urn:schemas-microsoft-com:office:office'
X = 'urn:schemas-microsoft-com:office:excel'
DCT = 'http://purl.org/dc/terms/'
CP = 'http://schemas.openxmlformats.org/package/2006/metadata/core-properties'
# Empêche la déprotection accidentelle. Les droits du partage restent la protection d'accès.
PASSWORD = 'CBAF'

WORKSHEET = re.compile(r'xl/worksheets/[^/]+\.xml').fullmatch
ANNOTATION = re.compile(
    r'xl/(?:comments(?:/[^/]+|\d+)|threadedComments/[^/]+|persons/[^/]+)\.xml'
).fullmatch
ANNOTATION_TYPES = {
    'application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml',
    'application/vnd.ms-excel.threadedcomments+xml',
    'application/vnd.ms-excel.person+xml',
}
VOLATILE_PARTS = {'docProps/app.xml', 'xl/calcChain.xml', 'xl/sharedStrings.xml'}
IGNORED_ATTRIBUTES = {
    f'{{{MC}}}Ignorable',
    '{http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac}dyDescent',
    '{http://schemas.microsoft.com/office/spreadsheetml/2014/revision}uid',
}


def _tag(local):
    return f'{{{S}}}{local}'


def _change_protection(doc, name, password_attr, attributes, following, protected):
    root = doc.documentElement
    old = next((node for node in root.childNodes if node.nodeType == node.ELEMENT_NODE
                and node.namespaceURI == S and node.localName == name), None)
    if old is not None:
        if old.getAttribute(password_attr).upper() != PASSWORD:
            if protected:
                raise ValueError('Retirez la protection Excel existante avant de transmettre le classeur.')
            return
        root.removeChild(old)
    if protected:
        node = doc.createElementNS(S, f'{root.prefix}:{name}' if root.prefix else name)
        node.setAttribute(password_attr, PASSWORD)
        for key, value in attributes.items():
            node.setAttribute(key, value)
        next_node = next((child for child in root.childNodes
                          if child.nodeType == child.ELEMENT_NODE and child.localName in following), None)
        root.insertBefore(node, next_node)


def set_protection(doc, part, protected):
    """Le contenu et les objets restent verrouillés. Les fils de commentaires sont gérés par Excel."""
    if part == 'xl/workbook.xml':
        _change_protection(doc, 'workbookProtection', 'workbookPassword', {'lockStructure': '1'},
                           {'bookViews', 'sheets', 'functionGroups', 'externalReferences', 'definedNames',
                            'calcPr', 'oleSize', 'customWorkbookViews', 'pivotCaches', 'extLst'}, protected)
    elif WORKSHEET(part):
        _change_protection(doc, 'sheetProtection', 'password', {'sheet': '1', 'objects': '1', 'scenarios': '1'},
                           {'protectedRanges', 'scenarios', 'autoFilter', 'sortState', 'dataConsolidate',
                            'customSheetViews', 'mergeCells', 'phoneticPr', 'conditionalFormatting',
                            'dataValidations', 'hyperlinks', 'printOptions', 'pageMargins', 'pageSetup',
                            'headerFooter', 'rowBreaks', 'colBreaks', 'customProperties', 'cellWatches',
                            'ignoredErrors', 'smartTags', 'drawing', 'legacyDrawing', 'legacyDrawingHF',
                            'picture', 'oleObjects', 'controls', 'webPublishItems', 'tableParts', 'extLst'}, protected)
        if protected:
            if doc.getElementsByTagNameNS(S, 'protectedRanges'):
                raise ValueError('Retirez les plages modifiables de la feuille avant de transmettre le classeur.')
    elif part == 'xl/styles.xml' and protected:
        for node in doc.getElementsByTagNameNS(S, 'protection'):
            if node.getAttribute('locked') in ('0', 'false'):
                node.setAttribute('locked', '1')


def _vml_annotations(root):
    """Retire les formes Note et conserve les dessins/contrôles éventuellement associés."""
    removed = False
    for parent in root.iter():
        for child in list(parent):
            tag = child.tag.rsplit('}', 1)[-1]
            note = tag == 'shape' and any(
                data.get('ObjectType') == 'Note' for data in child.iter(f'{{{X}}}ClientData')
            )
            if note or (tag == 'shapetype' and child.get(f'{{{O}}}spt') == '202'):
                parent.remove(child)
                removed = True
    layout = {f'{{{O}}}shapelayout'}
    return removed and all(child.tag in layout for child in root)


def _tree(element, relation):
    attributes = []
    for key, value in element.attrib.items():
        if key in IGNORED_ATTRIBUTES:
            continue
        if key == '{http://www.w3.org/XML/1998/namespace}space' and element.tag == _tag('t'):
            continue
        if key.startswith(f'{{{R}}}') and value in relation:
            value = relation[value]
        attributes.append((key, value))
    value = element.text or ''
    if len(element) and not value.strip():
        value = ''
    return element.tag, sorted(attributes), value, [_tree(child, relation) for child in element]


def _cell_strings(root, shared):
    for cell in root.iter(_tag('c')):
        value = cell.find(_tag('v'))
        if cell.find(_tag('f')) is not None:
            # La valeur et le type du résultat sont des caches recalculés par Excel.
            if value is not None:
                cell.remove(value)
            cell.attrib.pop('t', None)
            continue
        if cell.get('t') == 's':
            if value is None or value.text is None or not value.text.isdecimal() or int(value.text) >= len(shared):
                raise ValueError('Référence de texte Excel invalide.')
            item = deepcopy(shared[int(value.text)])
            item.tag = _tag('is')
            cell.remove(value)
            cell.append(item)
            cell.set('t', 'inlineStr')
        elif cell.get('t') == 'n':
            del cell.attrib['t']
        if cell.get('t') == 'inlineStr':
            inline = cell.find(_tag('is'))
            if inline is not None and not any(child.text for child in inline.iter(_tag('t'))):
                cell.remove(inline)
                del cell.attrib['t']


def content_digest(data):
    """Compare les cellules, formules, styles, structure et objets hors commentaires."""
    with ZipFile(io.BytesIO(data)) as package:
        names = [name for name in package.namelist() if not name.endswith('/')]
        if len(set(names)) != len(names) or 'xl/workbook.xml' not in names:
            raise ValueError('Structure du fichier Excel invalide.')
        files = {name: package.read(name) for name in names}
    shared = list(ET.fromstring(files['xl/sharedStrings.xml'])) if 'xl/sharedStrings.xml' in files else []
    ignored = VOLATILE_PARTS | {name for name in files if ANNOTATION(name) or name.startswith('docProps/thumbnail.')}
    vml = {}
    for part in files:
        if part.endswith('.vml'):
            root = ET.fromstring(files[part])
            if _vml_annotations(root):
                ignored.add(part)
            else:
                vml[part] = root
    relationships = {}
    ignored_ids = {}
    chunks = []
    for part, raw in sorted(files.items()):
        if not part.endswith('.rels'):
            continue
        folder, name = posixpath.split(part)
        owner = '' if part == '_rels/.rels' else posixpath.join(posixpath.dirname(folder), name[:-5])
        base = posixpath.dirname(owner)
        accepted, discarded = {}, set()
        for relation in ET.fromstring(raw):
            target = relation.get('Target', '')
            external = relation.get('TargetMode', '') == 'External'
            resolved = target
            if not external:
                resolved = posixpath.normpath(target[1:] if target.startswith('/') else posixpath.join(base, target))
            key = relation.get('Id')
            if not (key and target and relation.get('Type')):
                raise ValueError('Relation Excel invalide.')
            if not external and resolved in ignored:
                discarded.add(key)
            else:
                accepted[key] = (relation.get('Type'), resolved, external)
        relationships[owner], ignored_ids[owner] = accepted, discarded
        if accepted:
            chunks.append((part, sorted(accepted.values())))
    for part, raw in sorted(files.items()):
        if part in ignored or part.endswith('.rels'):
            continue
        if not (part.endswith('.xml') or part.endswith('.vml')):
            chunks.append((part, hashlib.sha256(raw).hexdigest()))
            continue
        root = vml[part] if part in vml else ET.fromstring(raw)
        if part == '[Content_Types].xml':
            for item in list(root):
                content_type = item.get('ContentType', '').lower()
                extension = item.get('Extension', '')
                if (item.get('PartName', '').lstrip('/') in ignored or content_type in ANNOTATION_TYPES
                        or extension == 'vml' and not vml):
                    root.remove(item)
            root[:] = sorted(root, key=lambda child: sorted(child.attrib.items()))
        elif part == 'docProps/core.xml':
            for item in list(root):
                if item.tag in {f'{{{DCT}}}modified', f'{{{CP}}}lastModifiedBy', f'{{{CP}}}revision'}:
                    root.remove(item)
        elif part == 'xl/workbook.xml':
            for item in list(root):
                if item.tag in {_tag(key) for key in ('fileVersion', 'bookViews', 'calcPr')}:
                    root.remove(item)
        elif WORKSHEET(part):
            for item in list(root):
                if (item.tag in {_tag('dimension'), _tag('sheetViews')}
                        or item.tag == _tag('legacyDrawing') and item.get(f'{{{R}}}id') in ignored_ids.get(part, ())):
                    root.remove(item)
            _cell_strings(root, shared)
        chunks.append((part, _tree(root, relationships.get(part, {}))))
    return hashlib.sha256(json.dumps(chunks, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
