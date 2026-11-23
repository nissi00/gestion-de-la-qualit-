"""Protection Word et empreinte du contenu, indépendante des annotations.

Le SHA du fichier complet reste utilisé pour les écritures atomiques/reprises.
Cette empreinte distincte sert seulement à contrôler le contenu entre deux étapes.
Les éléments inconnus sont conservés dans la comparaison (refus par défaut).
"""
from __future__ import annotations

import hashlib
import io
import json
import posixpath
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCHEME = 'word-comments-v1'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
MC = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
W14 = 'http://schemas.microsoft.com/office/word/2010/wordml'
W15 = 'http://schemas.microsoft.com/office/word/2012/wordml'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
CP = 'http://schemas.openxmlformats.org/package/2006/metadata/core-properties'
DC = 'http://purl.org/dc/terms/'

# These relationships describe comments, their threads, and their authors only.
COMMENT_RELS = {
    R + '/comments',
    'http://schemas.microsoft.com/office/2011/relationships/commentsExtended',
    'http://schemas.microsoft.com/office/2011/relationships/people',
    'http://schemas.microsoft.com/office/2016/09/relationships/commentsIds',
    'http://schemas.microsoft.com/office/2018/08/relationships/commentsExtensible',
}
IGNORED_ELEMENTS = {
    '{'+W+'}'+name for name in ('commentRangeStart', 'commentRangeEnd',
        'commentReference', 'proofErr', 'lastRenderedPageBreak', 'rsid')
}
VOLATILE_SETTINGS = {W: {'view', 'zoom', 'proofState', 'rsids', 'documentProtection',
    'revisionView', 'doNotTrackMoves', 'doNotTrackFormatting'},
    W14: {'docId'}, W15: {'docId'}}


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def set_protection(raw, stage):
    """Conserve les autres réglages ; seul le circuit décide du mode d'édition."""
    from xml.dom import minidom
    doc = minidom.parseString(raw)
    for node in list(doc.getElementsByTagNameNS(W, 'documentProtection')):
        node.parentNode.removeChild(node)
    if stage != 'writing':
        protection = doc.createElementNS(W, 'w:documentProtection')
        protection.setAttributeNS(W, 'w:edit', 'readOnly' if stage == 'approved' else 'comments')
        protection.setAttributeNS(W, 'w:enforcement', '1')
        # documentProtection precedes these members in CT_Settings.
        later = {'autoFormatOverride', 'styleLockTheme', 'styleLockQFSet', 'defaultTabStop',
                 'autoHyphenation', 'consecutiveHyphenLimit', 'hyphenationZone', 'doNotHyphenateCaps',
                 'showEnvelope', 'summaryLength', 'clickAndTypeStyle', 'defaultTableStyle',
                 'evenAndOddHeaders', 'bookFoldRevPrinting', 'bookFoldPrinting', 'bookFoldPrintingSheets',
                 'drawingGridHorizontalSpacing', 'drawingGridVerticalSpacing', 'compat', 'rsids',
                 'mathPr', 'themeFontLang', 'clrSchemeMapping', 'shapeDefaults', 'decimalSymbol', 'listSeparator'}
        following = next((c for c in doc.documentElement.childNodes
                          if c.nodeType == c.ELEMENT_NODE and (c.localName in later or c.namespaceURI != W)), None)
        doc.documentElement.insertBefore(protection, following)
    return doc.toxml(encoding='utf-8')


def _parse(raw):
    # Prefix spelling has no meaning in XML. Resolve QName-valued mc attributes too.
    namespaces = {}
    for event, item in ET.iterparse(io.BytesIO(raw), events=('start-ns',)):
        namespaces[item[0]] = item[1]
    return ET.fromstring(raw), namespaces


def content_digest(data):
    """Ignore uniquement commentaires, statistiques Office et bruit de sauvegarde.

    Compare texte + propriétés + structure, relations et données binaires. Les
    fragments de texte séparés par l'ancrage d'un commentaire sont réunis quand
    leurs propriétés sont identiques. Aucun texte/image/tableau n'est supprimé.
    """
    with ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        if len(names) != len(set(names)) or 'word/document.xml' not in names:
            raise ValueError('Structure du fichier Word invalide.')
        files = {name: package.read(name) for name in names if not name.endswith('/')}
    ignored = {'docProps/app.xml'} | {n for n in files if n.startswith('docProps/thumbnail.')}
    relationships = {}
    for name, raw in files.items():
        if not name.endswith('.rels'):
            continue
        root = ET.fromstring(raw)
        base = posixpath.dirname(name).removesuffix('/_rels') if name != '_rels/.rels' else ''
        relations = {}
        for rel in root:
            target = rel.get('Target', '')
            internal = rel.get('TargetMode', 'Internal') != 'External'
            path = posixpath.normpath(posixpath.join(base, target)) if internal else target
            path = path.lstrip('/') if internal else path
            relations[rel.get('Id')] = (rel.get('Type'), path, internal)
            if rel.get('Type') in COMMENT_RELS and internal:
                ignored.add(path)
        relationships[name] = relations
    # Relationships owned by annotation parts belong to the annotation, too.
    for path in tuple(ignored):
        ignored.add(posixpath.join(posixpath.dirname(path), '_rels', posixpath.basename(path)+'.rels'))

    # First-use comments may add CommentText/CommentReference styles to styles.xml.
    # Ignore a comment style only when no document story/default depends on it.
    used_styles = set(); comment_styles = {'CommentText','CommentReference','CommentSubject'}
    style_roots = {name: ET.fromstring(raw) for name,raw in files.items()
                   if name in ('word/styles.xml','word/stylesWithEffects.xml')}
    all_styles = {s.get('{'+W+'}styleId'):s for root in style_roots.values()
                  for s in root.findall('{'+W+'}style')}
    for name,raw in files.items():
        if name.startswith('word/') and name.endswith('.xml') and name not in style_roots:
            root = ET.fromstring(raw)
            selected = comment_styles if name in ignored else used_styles
            def collect(item):
                if selected is used_styles and item.tag == '{'+W+'}r' and item.find('{'+W+'}commentReference') is not None and all(c.tag in ('{'+W+'}rPr','{'+W+'}commentReference') for c in item):
                    return
                if item.tag in {'{'+W+'}'+t for t in ('pStyle','rStyle','tblStyle','styleLink','numStyleLink')}:
                    selected.add(item.get('{'+W+'}val'))
                for child in item:collect(child)
            collect(root)
    for ident,style in all_styles.items():
        if style.get('{'+W+'}default') in ('1','true','on'):used_styles.add(ident)
        name = style.find('{'+W+'}name')
        if name is not None and name.get('{'+W+'}val','').casefold() in ('annotation text','annotation reference','annotation subject','comment text','comment reference','comment subject'):
            comment_styles.add(ident)
    pending = list(used_styles)
    while pending:
        style = all_styles.get(pending.pop())
        if style is None:continue
        for dep in ('basedOn','link'):
            node = style.find('{'+W+'}'+dep)
            ident = node.get('{'+W+'}val') if node is not None else None
            if ident and ident not in used_styles:used_styles.add(ident);pending.append(ident)

    def relationship(value):
        kind, target, internal = value
        if internal and target in files and not target.endswith(('.xml', '.rels')):
            target = ('binary', _hash(files[target]))
        return kind, target, internal

    def canonical(root, ns, rels, part):
        goback = {n.get('{'+W+'}id') for n in root.iter('{'+W+'}bookmarkStart')
                  if n.get('{'+W+'}name') == '_GoBack'}

        def node(item, parent=None):
            tag = item.tag
            if tag in IGNORED_ELEMENTS:
                return None
            if tag == '{'+W+'}id' and parent == '{'+W+'}sdtPr':return None
            if part in style_roots:
                if tag == '{'+W+'}latentStyles':return None
                if tag == '{'+W+'}style' and item.get('{'+W+'}styleId') in comment_styles-used_styles:return None
            if tag in ('{'+W+'}bookmarkStart', '{'+W+'}bookmarkEnd') and item.get('{'+W+'}id') in goback:
                return None
            if part == 'word/settings.xml' and any(tag in {'{'+space+'}'+n for n in locals_}
                                                   for space, locals_ in VOLATILE_SETTINGS.items()):
                return None
            if part == 'docProps/core.xml' and tag in ('{'+CP+'}lastModifiedBy', '{'+CP+'}revision',
                                                       '{'+CP+'}lastPrinted', '{'+DC+'}modified'):
                return None
            attrs = []
            for key, val in item.attrib.items():
                if key.startswith('{'+W+'}rsid') or key in ('{'+W14+'}paraId', '{'+W14+'}textId',
                    '{'+MC+'}Ignorable', '{http://www.w3.org/XML/1998/namespace}space'):
                    continue
                if key.startswith('{'+R+'}') and val in rels:
                    val = relationship(rels[val])
                elif tag == '{'+MC+'}Choice' and key == 'Requires':
                    val = sorted(ns.get(prefix, prefix) for prefix in val.split())
                attrs.append((key, val))
            children = []
            for child in item:
                result = node(child,tag)
                if result is None:
                    continue
                # Word splits a run when a comment starts/ends in its text.
                if children and result[0] == '{'+W+'}r' and children[-1][0] == result[0] and result[1] == children[-1][1]:
                    previous = children[-1]
                    def props(run):
                        return run[3][0] if run[3] and run[3][0][0] == '{'+W+'}rPr' else None
                    if props(previous) == props(result):
                        extra = result[3][1:] if props(result) else result[3]
                        previous[3].extend(extra)
                        continue
                children.append(result)
                if child.tail and child.tail.strip():
                    children.append(['#tail', [], child.tail, []])
            if tag in ('{'+W+'}rPr', '{'+W+'}pPr') and not attrs and not children:
                return None
            if tag == '{'+W+'}r' and not any(c[0] != '{'+W+'}rPr' for c in children):
                return None
            # Join consecutive text fragments (including the runs merged above).
            if tag == '{'+W+'}r':
                joined = []
                for child in children:
                    if joined and child[0] == '{'+W+'}t' and joined[-1][:2] == child[:2]:
                        joined[-1][2] += child[2]
                    else:
                        joined.append(child)
                children = joined
            value = item.text or ''
            if list(item) and not value.strip():
                value = ''
            return [tag, sorted(attrs), value, children]

        result = node(root)
        # Run merging happens at the parent level; collapse its text afterwards.
        def join_runs(value):
            if not value:
                return
            for child in value[3]:
                join_runs(child)
            if value[0] == '{'+W+'}r':
                joined = []
                for child in value[3]:
                    if joined and child[0] == '{'+W+'}t' and joined[-1][:2] == child[:2]:
                        joined[-1][2] += child[2]
                    else:
                        joined.append(child)
                value[3] = joined
        join_runs(result)
        return result

    parts = []
    for name, raw in sorted(files.items()):
        if name in ignored:
            continue
        if name.endswith('.rels'):
            value = sorted((relationship(rel) for rel in relationships[name].values()
                            if rel[0] not in COMMENT_RELS and rel[1] not in ignored), key=repr)
        elif name.endswith('.xml'):
            root, ns = _parse(raw)
            if name == '[Content_Types].xml':
                for child in list(root):
                    if child.get('PartName', '').lstrip('/') in ignored:
                        root.remove(child)
                root[:] = sorted(root, key=lambda n: sorted(n.attrib.items()))
            relname = posixpath.join(posixpath.dirname(name), '_rels', posixpath.basename(name)+'.rels')
            value = canonical(root, ns, relationships.get(relname, {}), name)
        else:
            value = _hash(raw)
        parts.append((name, value))
    return _hash(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
