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

LEGACY_SCHEME = 'excel-comments-v1'
SCHEME = 'excel-comments-v2'
SCHEMES = (LEGACY_SCHEME, SCHEME)
S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
O = 'urn:schemas-microsoft-com:office:office'
X = 'urn:schemas-microsoft-com:office:excel'
DCT = 'http://purl.org/dc/terms/'
CP = 'http://schemas.openxmlformats.org/package/2006/metadata/core-properties'
XR = 'http://schemas.microsoft.com/office/spreadsheetml/2014/revision'
ABS_PATH = '{http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac}absPath'
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
HEADERS = {'oddHeader', 'evenHeader', 'firstHeader', 'oddFooter', 'evenFooter', 'firstFooter'}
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
        if key == XML_SPACE and element.tag == _tag('t'):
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


def _strip_unused_comment_fonts(styles, sheets):
    fonts = styles.find(_tag('fonts'))
    if fonts is None:
        return
    # Excel peut ajouter une police pour les notes de compatibilité. Les polices
    # utilisées par les styles et les guides de prononciation restent comparées.
    references = (element.get('fontId') for part in (styles, *sheets) for element in part.iter())
    last_used = max((int(value) for value in references if value is not None), default=0)
    if last_used + 1 < len(fonts):
        del fonts[last_used + 1:]
        fonts.set('count', str(len(fonts)))


def _normalize_workbook(root):
    for item in list(root):
        if item.tag == f'{{{XR}}}revisionPtr':
            root.remove(item)
        elif item.tag == f'{{{MC}}}AlternateContent':
            # absPath is the folder where Excel last saved this workbook.
            for branch in list(item):
                for child in list(branch):
                    if child.tag == ABS_PATH:
                        branch.remove(child)
                if not len(branch):
                    item.remove(branch)
            if not len(item):
                root.remove(item)


def _normalize_sheet(root):
    data = root.find(_tag('sheetData'))
    if data is not None:
        for row in list(data):
            if row.tag != _tag('row'):
                continue
            row.attrib.pop('spans', None)
            for cell in list(row):
                if cell.tag == _tag('c') and not len(cell) and set(cell.attrib) == {'r'}:
                    row.remove(cell)
            if not len(row) and set(row.attrib) == {'r'}:
                data.remove(row)
    header = root.find(_tag('headerFooter'))
    if header is not None:
        header_tags = {_tag(name) for name in HEADERS}
        for item in header:
            if item.tag in header_tags:
                item.attrib.pop(XML_SPACE, None)


def _json(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()


def content_digest(data, scheme=SCHEME):
    """Compare les cellules, formules, styles, structure et objets hors commentaires."""
    if scheme not in SCHEMES:
        raise ValueError('Version de contrôle Excel inconnue.')
    canonical = scheme == SCHEME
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
    relationship_parts = {}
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
        relationship_parts[owner] = part
    # Le numéro d'un dessin VML peut changer lorsqu'Excel insère le dessin
    # des notes. Le dessin, ses liens et sa feuille de rattachement restent contrôlés.
    aliases = {}
    if canonical:
        for part, root in vml.items():
            links = relationships.get(part, {})
            value = (_tree(root, links), sorted(links.values()))
            aliases[part] = 'vml:' + hashlib.sha256(_json(value)).hexdigest()
        relationships = {owner: {key: (kind, aliases.get(target, target) if not external else target, external)
                                 for key, (kind, target, external) in links.items()}
                         for owner, links in relationships.items()}
    chunks = []
    for owner, part in relationship_parts.items():
        links = relationships[owner]
        if links:
            key = aliases[owner] + '.rels' if owner in aliases else part
            chunks.append((key, sorted(links.values())))
    sheets = {part: ET.fromstring(raw) for part, raw in files.items() if WORKSHEET(part)} if canonical else {}
    for part, raw in sorted(files.items()):
        if part in ignored or part.endswith('.rels'):
            continue
        if not (part.endswith('.xml') or part.endswith('.vml')):
            chunks.append((part, hashlib.sha256(raw).hexdigest()))
            continue
        root = vml.get(part)
        if root is None:
            root = sheets[part] if part in sheets else ET.fromstring(raw)
        if part == '[Content_Types].xml':
            for item in list(root):
                content_type = item.get('ContentType', '').lower()
                extension = item.get('Extension', '')
                if (item.get('PartName', '').lstrip('/') in ignored or content_type in ANNOTATION_TYPES
                        or extension == 'vml' and not vml):
                    root.remove(item)
                elif item.get('PartName', '').lstrip('/') in aliases:
                    item.set('PartName', aliases[item.get('PartName').lstrip('/')])
            root[:] = sorted(root, key=lambda child: sorted(child.attrib.items()))
        elif part == 'docProps/core.xml':
            for item in list(root):
                if item.tag in {f'{{{DCT}}}modified', f'{{{CP}}}lastModifiedBy', f'{{{CP}}}revision'}:
                    root.remove(item)
        elif part == 'xl/workbook.xml':
            if canonical:
                _normalize_workbook(root)
            for item in list(root):
                if item.tag in {_tag(key) for key in ('fileVersion', 'bookViews', 'calcPr')}:
                    root.remove(item)
        elif part == 'xl/styles.xml' and canonical:
            _strip_unused_comment_fonts(root, sheets.values())
        elif WORKSHEET(part):
            for item in list(root):
                if (item.tag in {_tag('dimension'), _tag('sheetViews')}
                        or item.tag == _tag('legacyDrawing') and item.get(f'{{{R}}}id') in ignored_ids.get(part, ())):
                    root.remove(item)
            _cell_strings(root, shared)
            if canonical:
                _normalize_sheet(root)
        chunks.append((aliases.get(part, part), _tree(root, relationships.get(part, {}))))
    if canonical:
        chunks.sort(key=lambda item: item[0])
    return hashlib.sha256(_json(chunks)).hexdigest()
