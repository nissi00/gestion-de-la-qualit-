"""Trames Office fournies : remplissage des seules zones de métadonnées.

Les fichiers restent sur le partage. Ce module ne fait aucun accès réseau.
Les contrôles de contenu Word permettent les mises à jour sans réécrire le corps.
"""
from __future__ import annotations
import hashlib
import io
import re
import sys
from datetime import date
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.dom import minidom

FORMATS = {'PO': ('docx',), 'MA': ('docx',), 'PR': ('docx',), 'IT': ('docx',),
           'FOR': ('docx', 'xlsx'), 'REG': ('docx', 'xlsx'), 'FTE': ('xlsx',)}
TEMPLATES = {'PO': 'politique', 'MA': 'manuel', 'PR': 'procedure', 'IT': 'instruction',
             'FOR': 'formulaire', 'REG': 'formulaire', 'FTE': 'formulaire'}
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def filename(meta):
    from document_naming import document_name
    value = document_name(meta)
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value).rstrip(' .')
    # Leave room for the shared folder path; retain the complete reference/index.
    if len(value) > 180:
        raise ValueError('Le nom construit est trop long pour un fichier (180 caractères maximum).')
    return value + '.' + meta['format']


def values(meta):
    result = dict(meta)
    for key in ('effect_date', 'written_date', 'verified_date', 'approved_date'):
        result[key] = date.fromisoformat(meta[key]).strftime('%d/%m/%Y') if meta.get(key) else ''
    result['process_label'] = 'PROCESSUS : ' + meta.get('process_label', meta.get('process_code', ''))
    return {k: str(v) if v is not None else '' for k, v in result.items()}


def text(node, ns=W):
    return ''.join(x.firstChild.data if x.firstChild else '' for x in node.getElementsByTagNameNS(ns, 't'))


def tag_paragraph(p, key):
    """Prépare la trame une fois, en conservant style et propriétés du paragraphe."""
    doc = p.ownerDocument
    runs = p.getElementsByTagNameNS(W, 'r')
    props = runs[0].getElementsByTagNameNS(W, 'rPr') if runs else []
    style = props[0].cloneNode(True) if props else None
    if style:
        for highlight in list(style.getElementsByTagNameNS(W,'highlight')):highlight.parentNode.removeChild(highlight)
    for child in list(p.childNodes):
        if not (child.nodeType == child.ELEMENT_NODE and child.localName == 'pPr'):
            p.removeChild(child)
    sdt = doc.createElementNS(W, 'w:sdt'); pr = doc.createElementNS(W, 'w:sdtPr')
    tag = doc.createElementNS(W, 'w:tag'); tag.setAttributeNS(W, 'w:val', 'tp:' + key)
    pr.appendChild(tag); sdt.appendChild(pr)
    content = doc.createElementNS(W, 'w:sdtContent'); run = doc.createElementNS(W, 'w:r')
    if style: run.appendChild(style)
    t = doc.createElementNS(W, 'w:t'); t.appendChild(doc.createTextNode('{{' + key + '}}'))
    run.appendChild(t); content.appendChild(run); sdt.appendChild(content); p.appendChild(sdt)


def prepare_word(data):
    """Convertit les zones des trames originales en contrôles de contenu identifiés."""
    source = ZipFile(io.BytesIO(data)); out = io.BytesIO()
    with ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for item in source.infolist():
            raw = source.read(item.filename)
            if re.fullmatch(r'word/(document|header\d+)\.xml', item.filename):
                doc = minidom.parseString(raw)
                # The original cartouches contain bindings to Office core properties.
                # Unwrap those controls so Word cannot restore the old sample values.
                for sdt in reversed(list(doc.getElementsByTagNameNS(W,'sdt'))):
                    tags=sdt.getElementsByTagNameNS(W,'tag')
                    if tags and tags[0].getAttributeNS(W,'val').startswith('tp:'):continue
                    contents=sdt.getElementsByTagNameNS(W,'sdtContent')
                    if contents:
                        for child in list(contents[0].childNodes):sdt.parentNode.insertBefore(child,sdt)
                    sdt.parentNode.removeChild(sdt)
                for table in list(doc.getElementsByTagNameNS(W, 'tbl')):
                    rows = [x for x in table.childNodes if x.nodeType == x.ELEMENT_NODE and x.localName == 'tr']
                    for row in rows:
                        cells = [x for x in row.childNodes if x.nodeType == x.ELEMENT_NODE and x.localName == 'tc']
                        if len(cells) == 3 and any('NOM Prénom' in text(c) for c in cells):
                            for cell, role in zip(cells, ('writer', 'verifier', 'approver')):
                                for p in list(cell.getElementsByTagNameNS(W, 'p')):
                                    key = {'NOM Prénom': role, 'Fonction': role + '_function',
                                           'JJ/MM/AAAA': {'writer':'written_date','verifier':'verified_date','approver':'approved_date'}[role]}.get(text(p).strip())
                                    if key: tag_paragraph(p, key)
                        if len(cells) == 5 and 'Création initiale' in text(row):
                            for cell, key in zip(cells, ('indice','effect_date','writer','approver','revision_description')):
                                ps = cell.getElementsByTagNameNS(W, 'p')
                                if ps: tag_paragraph(ps[0], 'history_'+key)
                names = iter(('writer', 'approver'))
                paragraphs=list(doc.getElementsByTagNameNS(W, 'p'))
                for index,p in enumerate(paragraphs):
                    if p.getElementsByTagNameNS(W, 'sdt'): continue
                    t = text(p).strip()
                    key = None
                    if t in ('Politique', 'Procédure XXX', 'XXXXX', 'XXX'): key = 'title'
                    elif re.fullmatch(r'(PO|PR|IT|REG)-XXX-(XXX|001)', t): key = 'reference'
                    elif t == 'A': key = 'indice'
                    elif t in ('JJ/MM/AAAA','17/08/2026'): key = 'effect_date'
                    elif t.startswith('PROCESSUS') and 'NOM PROCESSUS' in t: key = 'process_label'
                    elif t == 'NOM P.': key = next(names, 'approver')
                    elif t.startswith('Niveau de Classification'): key = 'classification_label'
                    elif t=='☐':
                        following=next((text(x).strip() for x in paragraphs[index+1:] if text(x).strip()),'')
                        if following in ('Public','Interne','Confidentiel'):key='classification_'+following
                    if key: tag_paragraph(p, key)
                raw = doc.toxml(encoding='utf-8')
            target.writestr(item, raw)
    return out.getvalue()


def _word(data, meta):
    vals = values(meta); vals['classification_label'] = 'Niveau de classification :' + (' DR' if meta.get('classification')=='DR' else '')
    for classification in ('Public','Interne','Confidentiel'):vals['classification_'+classification]='☒' if meta.get('classification')==classification else '☐'
    for key in ('indice','effect_date','writer','approver','revision_description'):vals['history_'+key]=vals.get(key,'')
    source = ZipFile(io.BytesIO(data)); out = io.BytesIO()
    with ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for item in source.infolist():
            raw = source.read(item.filename)
            if re.fullmatch(r'word/(document|header\d+)\.xml', item.filename):
                doc = minidom.parseString(raw)
                if meta.get('operation_kind')=='revise' and item.filename=='word/document.xml':
                    for row in list(doc.getElementsByTagNameNS(W,'tr')):
                        tags=row.getElementsByTagNameNS(W,'tag')
                        if not any(t.getAttributeNS(W,'val')=='tp:history_indice' for t in tags):continue
                        new=row.cloneNode(True)
                        for tag in tags:tag.setAttributeNS(W,'w:val','archive:'+tag.getAttributeNS(W,'val'))
                        row.parentNode.insertBefore(new,row.nextSibling)
                for sdt in doc.getElementsByTagNameNS(W, 'sdt'):
                    tags = sdt.getElementsByTagNameNS(W, 'tag')
                    key = tags[0].getAttributeNS(W, 'val').removeprefix('tp:') if tags else ''
                    if key not in vals: continue
                    nodes = sdt.getElementsByTagNameNS(W, 't')
                    if nodes:
                        for node in nodes:
                            for child in list(node.childNodes): node.removeChild(child)
                        nodes[0].appendChild(doc.createTextNode(vals[key]))
                raw = doc.toxml(encoding='utf-8')
            elif item.filename=='docProps/core.xml':
                doc=minidom.parseString(raw)
                for local,value in {'title':meta['title'],'subject':meta['reference'],'creator':meta['writer'],
                                    'keywords':meta['reference'],'contentStatus':meta.get('status','En rédaction')}.items():
                    nodes=doc.getElementsByTagNameNS('*',local)
                    if nodes:
                        for child in list(nodes[0].childNodes):nodes[0].removeChild(child)
                        nodes[0].appendChild(doc.createTextNode(value))
                raw=doc.toxml(encoding='utf-8')
            elif item.filename == 'word/settings.xml' and meta.get('word_comments'):
                from word_review import set_protection
                raw = set_protection(raw, meta['stage'])
            target.writestr(item, raw)
    return out.getvalue()


def _xlsx(data, meta, initial=False):
    from excel_review import ANNOTATION, set_protection

    vals = values(meta); source = ZipFile(io.BytesIO(data)); out = io.BytesIO()
    cover = {'B1':'process_label','B3':'title','I3':'reference','I4':'indice',
             'B12':'writer','E12':'verifier','H12':'approver',
             'B13':'writer_function','E13':'verifier_function','H13':'approver_function',
             'B14':'written_date','E14':'verified_date','H14':'approved_date',
             'B18':'indice','C18':'revision_description','E18':'writer','G18':'approver','I18':'effect_date'}
    history_row=17+meta.get('revision_sequence',1)
    if history_row!=18:
        cover={re.sub('18$',str(history_row),addr):key for addr,key in cover.items()}
    with ZipFile(out, 'w', ZIP_DEFLATED) as target:
        for item in source.infolist():
            if item.filename.startswith('xl/externalLinks/'): continue
            raw = source.read(item.filename)
            if ANNOTATION(item.filename):
                target.writestr(item, raw)
                continue
            if item.filename.endswith('.xml') or item.filename.endswith('.rels'):
                doc = minidom.parseString(raw)
                if item.filename in ('xl/_rels/workbook.xml.rels','[Content_Types].xml'):
                    for node in list(doc.documentElement.childNodes):
                        if node.nodeType == node.ELEMENT_NODE and ('externalLink' in node.getAttribute('Type') or 'externalLink' in node.getAttribute('PartName')):
                            doc.documentElement.removeChild(node)
                for node in list(doc.getElementsByTagNameNS(S, 'externalReferences')):
                    node.parentNode.removeChild(node)
                for node in doc.getElementsByTagNameNS(S, 'calcPr'):
                    node.setAttribute('fullCalcOnLoad','1');node.setAttribute('forceFullCalc','1');node.setAttribute('calcMode','auto')
                for node in list(doc.getElementsByTagNameNS(S, 'f')) + list(doc.getElementsByTagNameNS(S, 'definedName')) + list(doc.getElementsByTagNameNS(S, 'formula1')):
                    if node.firstChild: node.firstChild.data = node.firstChild.data.replace('[1]', '')
                if item.filename == 'xl/worksheets/sheet1.xml':
                    mapping = dict(cover)
                    for addr, classification in [('D7','Public'),('F7','Interne'),('H7','Confidentiel')]:
                        vals[addr] = str(int(meta.get('classification') == classification)); mapping[addr] = addr
                    for cell in doc.getElementsByTagNameNS(S, 'c'):
                        addr = cell.getAttribute('r')
                        if addr not in mapping: continue
                        for child in list(cell.childNodes): cell.removeChild(child)
                        if addr in ('D7','F7','H7'):
                            # Les cases de la trame affichent une valeur booléenne.
                            if cell.hasAttribute('t') and cell.getAttribute('t') != 'b':
                                cell.removeAttribute('t')
                            v = doc.createElementNS(S, 'v'); v.appendChild(doc.createTextNode(vals[addr])); cell.appendChild(v)
                        else:
                            cell.setAttribute('t', 'inlineStr'); inline = doc.createElementNS(S, 'is'); t = doc.createElementNS(S, 't')
                            t.appendChild(doc.createTextNode(vals.get(mapping[addr],''))); inline.appendChild(t); cell.appendChild(inline)
                if initial and item.filename == 'xl/worksheets/sheet3.xml':
                    for cell in doc.getElementsByTagNameNS(S, 'c'):
                        if cell.getAttribute('r') in {x+'12' for x in ('A','B','C','D','E','I','J','K','L','O')} | {'C13'}:
                            for child in list(cell.childNodes): cell.removeChild(child)
                            if cell.hasAttribute('t'): cell.removeAttribute('t')
                    for cell in doc.getElementsByTagNameNS(S, 'c'):
                        if cell.getElementsByTagNameNS(S,'f'):
                            for cached in list(cell.getElementsByTagNameNS(S,'v')):cell.removeChild(cached)
                if meta.get('excel_protection'):
                    set_protection(doc, item.filename, meta['stage'] != 'writing')
                for header in doc.getElementsByTagNameNS(S, 'oddHeader'):
                    if header.firstChild:
                        title = str(meta.get('title','')).replace('&','&&')
                        header.firstChild.data = '&L&G&C' + title + '\n' + meta['reference'] + ' — ' + meta['indice'] + '&RPage &P / &N'
                raw = doc.toxml(encoding='utf-8')
            target.writestr(item, raw)
    return out.getvalue()


def generate(meta, existing=None):
    fmt = meta['format']
    if fmt not in FORMATS.get(meta['doc_type'], ()):
        raise ValueError('Format incompatible avec ce type documentaire.')
    if existing is None:
        root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
        template = 'registre' if (meta['doc_type'], fmt) == ('REG', 'xlsx') else TEMPLATES[meta['doc_type']]
        existing = (root / 'document_templates' / (template + '.' + fmt)).read_bytes()
        initial = True
    else: initial = False
    return _word(existing, meta) if fmt == 'docx' else _xlsx(existing, meta, initial)
