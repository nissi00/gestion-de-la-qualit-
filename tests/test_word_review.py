"""Commentaires classiques/modernes, sauvegardes Office et altérations de contenu."""
import base64
import io
import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from xml.dom import minidom
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from core import Error
from document_generation import generate, digest
from word_review import content_digest, set_protection, W, R, REL, CT
from word_open import open_word


def rewrite(data, changes=None, additions=None):
    changes = changes or {}; additions = additions or {}
    result = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(result,'w',ZIP_DEFLATED) as target:
        for info in source.infolist():
            raw = source.read(info.filename)
            if info.filename in changes:
                raw = changes[info.filename](raw)
            target.writestr(info.filename,raw)
        for name, raw in additions.items():
            target.writestr(name,raw)
    return result.getvalue()


def written_document(data):
    def edit(raw):
        doc = minidom.parseString(raw); body = doc.getElementsByTagNameNS(W,'body')[0]
        paragraph = doc.createElementNS(W,'w:p')
        paragraph.appendChild(doc.createElementNS(W,'w:r'))
        run = paragraph.firstChild
        t = doc.createElementNS(W,'w:t'); t.appendChild(doc.createTextNode('Texte à vérifier'))
        run.appendChild(t)
        body.insertBefore(paragraph,body.getElementsByTagNameNS(W,'sectPr')[0])
        table=minidom.parseString(f'<w:tbl xmlns:w="{W}"><w:tr><w:tc><w:p><w:r><w:t>Valeur du tableau</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
        body.insertBefore(doc.importNode(table.documentElement,True),body.getElementsByTagNameNS(W,'sectPr')[0])
        return doc.toxml(encoding='utf-8')
    return rewrite(data,{'word/document.xml':edit})


def commented_document(data, modern=False):
    """Un commentaire ancré dans une phrase : Word coupe celle-ci en deux runs."""
    def edit(raw):
        doc = minidom.parseString(raw)
        original = next(t for t in doc.getElementsByTagNameNS(W,'t') if t.firstChild and t.firstChild.data=='Texte à vérifier')
        run = original.parentNode; paragraph = run.parentNode
        original.firstChild.data = 'Texte '
        original.setAttribute('xml:space','preserve')
        split = run.cloneNode(True); split.getElementsByTagNameNS(W,'t')[0].firstChild.data = 'à vérifier'
        for name in ('commentRangeStart','commentRangeEnd'):
            node = doc.createElementNS(W,'w:'+name); node.setAttributeNS(W,'w:id','0')
            paragraph.insertBefore(node,run) if name.endswith('Start') else paragraph.appendChild(node)
        paragraph.insertBefore(split,paragraph.lastChild)
        reference = doc.createElementNS(W,'w:r');props=doc.createElementNS(W,'w:rPr');style=doc.createElementNS(W,'w:rStyle');style.setAttributeNS(W,'w:val','CommentReference');props.appendChild(style);reference.appendChild(props)
        mark = doc.createElementNS(W,'w:commentReference')
        mark.setAttributeNS(W,'w:id','0'); reference.appendChild(mark); paragraph.appendChild(reference)
        paragraph.setAttributeNS(W,'w:rsidR','12345678')
        return doc.toxml(encoding='utf-8')
    def relations(raw):
        doc = minidom.parseString(raw)
        node = doc.createElementNS(REL,'Relationship')
        for key,val in dict(Id='rIdComment',Type=R+'/comments',Target='comments.xml').items():node.setAttribute(key,val)
        doc.documentElement.appendChild(node)
        if modern:
            node=doc.createElementNS(REL,'Relationship')
            for key,val in dict(Id='rIdThreads',Type='http://schemas.microsoft.com/office/2011/relationships/commentsExtended',Target='commentsExtended.xml').items():node.setAttribute(key,val)
            doc.documentElement.appendChild(node)
        return doc.toxml(encoding='utf-8')
    def types(raw):
        doc = minidom.parseString(raw)
        for name,mime in [('comments.xml','application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml')]+([('commentsExtended.xml','application/vnd.ms-word.commentsExtended+xml')] if modern else []):
            node=doc.createElementNS(CT,'Override');node.setAttribute('PartName','/word/'+name);node.setAttribute('ContentType',mime);doc.documentElement.appendChild(node)
        return doc.toxml(encoding='utf-8')
    additions={'word/comments.xml':f'<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Vérificateur"><w:p><w:r><w:t>Préciser ce passage.</w:t></w:r></w:p></w:comment></w:comments>'.encode()}
    if modern:additions['word/commentsExtended.xml']=b'<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"/>'
    return rewrite(data,{'word/document.xml':edit,'word/_rels/document.xml.rels':relations,'[Content_Types].xml':types},additions)


class WordReviewTests(unittest.TestCase):
    def setUp(self):
        self.data=written_document(generate(dict(doc_type='PO',format='docx',title='Test',reference='PO-RSE-001',
            indice='A',writer='Alice',verifier='Bruno',approver='Claire',stage='writing',word_comments=True)))

    def test_comments_and_split_runs_leave_content_unchanged(self):
        for modern in (False,True):
            changed=commented_document(self.data,modern)
            self.assertNotEqual(digest(self.data),digest(changed))
            self.assertEqual(content_digest(self.data),content_digest(changed))

    def test_first_comment_styles_and_new_content_control_ids_are_not_body_changes(self):
        def styles(raw):
            doc=minidom.parseString(raw)
            for ident,kind,caption in [('CommentText','paragraph','annotation text'),('CommentReference','character','annotation reference')]:
                style=doc.createElementNS(W,'w:style');style.setAttributeNS(W,'w:styleId',ident);style.setAttributeNS(W,'w:type',kind)
                name=doc.createElementNS(W,'w:name');name.setAttributeNS(W,'w:val',caption);style.appendChild(name)
                doc.documentElement.appendChild(style)
            return doc.toxml(encoding='utf-8')
        def control(raw):
            doc=minidom.parseString(raw);node=doc.createElementNS(W,'w:id');node.setAttributeNS(W,'w:val','123')
            doc.getElementsByTagNameNS(W,'sdtPr')[0].appendChild(node)
            return doc.toxml(encoding='utf-8')
        with ZipFile(io.BytesIO(self.data)) as source:
            part=next(n for n in source.namelist() if n.startswith('word/') and n.endswith('.xml') and b'<w:sdtPr' in source.read(n))
        changed=rewrite(commented_document(self.data),{'word/styles.xml':styles,part:control})
        self.assertEqual(content_digest(self.data),content_digest(changed))

    def test_style_changes_used_in_the_document_remain_protected(self):
        def styles(raw):
            doc=minidom.parseString(raw)
            style=next(n for n in doc.getElementsByTagNameNS(W,'style') if n.getAttributeNS(W,'styleId')=='Normal')
            props=doc.createElementNS(W,'w:rPr');props.appendChild(doc.createElementNS(W,'w:b'));style.appendChild(props)
            return doc.toxml(encoding='utf-8')
        self.assertNotEqual(content_digest(self.data),content_digest(rewrite(self.data,{'word/styles.xml':styles})))

    def test_office_resave_noise_and_xml_prefixes_are_not_content(self):
        def xml(raw):
            doc=minidom.parseString(raw)
            if doc.documentElement.localName=='document':
                doc.getElementsByTagNameNS(W,'p')[0].setAttributeNS(W,'w:rsidR','76543210')
            if doc.documentElement.localName=='coreProperties':
                nodes=doc.getElementsByTagNameNS('*','modified')
                if nodes and nodes[0].firstChild:nodes[0].firstChild.data='2026-11-23T10:00:00Z'
            return doc.toxml(encoding='utf-8')
        changed=rewrite(self.data,{'word/document.xml':xml,'docProps/core.xml':xml,'docProps/app.xml':lambda _:b'<stats>changed</stats>'})
        self.assertEqual(content_digest(self.data),content_digest(changed))
        # Namespace prefixes alone are immaterial (use a part without QName values).
        changed=rewrite(self.data,{'word/footer1.xml':lambda raw:raw.replace(b'w:',b'word:').replace(b'xmlns:w=',b'xmlns:word=')})
        self.assertEqual(content_digest(self.data),content_digest(changed))

    def test_text_table_header_image_and_link_changes_are_detected(self):
        with ZipFile(io.BytesIO(self.data)) as source:
            image=next(n for n in source.namelist() if n.startswith('word/media/'))
            header=next(n for n in source.namelist() if n.startswith('word/header') and n.endswith('.xml'))
        changes=[{'word/document.xml':lambda raw:raw.replace('Texte à vérifier'.encode(),'Texte différent'.encode())},
                 {'word/document.xml':lambda raw:raw.replace(b'Valeur du tableau',b'Autre valeur du tableau',1)},
                 {header:lambda raw:raw.replace(b'</w:hdr>',b'<w:p><w:r><w:t>Ajout</w:t></w:r></w:p></w:hdr>')},
                 {image:lambda raw:raw+b'changed'},
                 {'word/_rels/document.xml.rels':lambda raw:raw.replace(b'Target="',b'Target="changed-',1)}]
        for change in changes:
            with self.subTest(part=list(change)):
                self.assertNotEqual(content_digest(self.data),content_digest(rewrite(self.data,change)))

    def test_protection_follows_stage_and_preserves_comments(self):
        before=commented_document(self.data)
        for stage,edit in [('review','comments'),('approval','comments'),('approved','readOnly'),('writing',None)]:
            with ZipFile(io.BytesIO(before)) as source:raw=source.read('word/settings.xml')
            patched=set_protection(raw,stage);root=ET.fromstring(patched)
            protection=root.find('{'+W+'}documentProtection')
            if edit:
                self.assertEqual(protection.get('{'+W+'}edit'),edit)
                self.assertEqual(protection.get('{'+W+'}enforcement'),'1')
            else:self.assertIsNone(protection)
            changed=rewrite(before,{'word/settings.xml':lambda _:patched})
            self.assertEqual(content_digest(before),content_digest(changed))
            with ZipFile(io.BytesIO(changed)) as package:self.assertIn(b'Pr',package.read('word/comments.xml'))

    def test_controlled_open_passes_path_as_data_and_fails_closed(self):
        calls=[]
        def run(args,**kwargs):
            calls.append((args,json.loads(kwargs['input'])))
            return SimpleNamespace(returncode=0,stdout=b'{"ok":true}')
        path=r'\\serveur\partage\test $(commande).docx'
        for mode in ('edit','comments','read'):open_word(path,mode,runner=run)
        self.assertEqual([c[1]['mode'] for c in calls],['edit','comments','read'])
        self.assertTrue(all(c[1]['location']==path and path not in ' '.join(c[0]) for c in calls))
        for failed in (SimpleNamespace(returncode=1,stdout=b'{"ok":false}'),SimpleNamespace(returncode=0,stdout=b'garbage')):
            with self.assertRaisesRegex(Error,'mode prévu'):open_word(path,'comments',runner=lambda *a,**kw:failed)
        def timeout(*a,**kw):raise subprocess.TimeoutExpired('powershell',45)
        with self.assertRaises(Error):open_word(path,'comments',runner=timeout)

    @unittest.skipUnless(os.name=='nt','Analyse PowerShell réservée à Windows')
    def test_word_open_script_parses_on_windows(self):
        from word_open import SCRIPT
        script = "$text = [Console]::In.ReadToEnd(); $tokens = $null; $errors = $null; [void][System.Management.Automation.Language.Parser]::ParseInput($text, [ref]$tokens, [ref]$errors); if ($errors.Count) { $errors | Out-String | Write-Output; exit 1 }"
        command=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',command],input=SCRIPT.encode('utf-8'),capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace'))
