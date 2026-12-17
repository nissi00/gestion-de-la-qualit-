"""Circuit du client compilé : comptes et fichiers fictifs, aucun mail réel."""
import ntpath
import uuid
from pathlib import Path
from PySide6.QtWidgets import QDialog
from document_files import DocumentFiles,FileConflict
from document_generation import FORMATS,generate,digest
from document_workflow_ui import WorkflowForm,WorkflowDialog
from transport import Client
from word_review import SCHEME,content_digest


def step_payload(snapshot, kind='advance', comment=''):
    document, workflow = snapshot['document'], snapshot['workflow']
    payload = dict(kind=kind, word_comments=SCHEME, request_key=str(uuid.uuid4()),
                   document_id=document['id'], version=document['version'],
                   workflow_version=workflow['version'], comment=comment)
    if kind == 'advance' and workflow['stage'] in ('writing', 'review'):
        payload['next_due'] = {'writing': '2026-11-25', 'review': '2026-11-27'}[workflow['stage']]
    return payload


def check(api,window,root):
    window.quality_registry();panel=window.quality_panel
    form=WorkflowForm(api,panel,panel.snapshot)
    form.doc_type.setCurrentIndex(form.doc_type.findData('IT'));form.process_code.setCurrentIndex(form.process_code.findData('CON'))
    form.title.setText('Instruction fictive de contrôle');form.indice.setText('A')
    form.folder.setText(r'\\partage-test\documents\controles')
    for role,uid in [('writer',2),('verifier',3),('approver',4)]:
        person = form.role_fields[role][0]
        person.setCurrentIndex(person.findData(uid))
    assert not form.notify.isChecked() and form.location.isReadOnly()
    assert not hasattr(form,'effect_date')
    assert all(function.isReadOnly() and function.text() for _,function,_,_ in form.role_fields.values())
    form.notify.setChecked(True)
    op=api.request('/quality/workflow/prepare',form.payload());folder=Path(root)/'document-files';folder.mkdir()
    assert all(not op['payload']['workflow'][key] for key in ('writing_due', 'review_due', 'approval_due'))
    resolve=lambda path:folder/ntpath.basename(path)
    client=DocumentFiles(api,Path(root)/'document-journal',resolve)
    did=client.execute(op)['id'];assert resolve(op['payload']['destination']).is_file()
    for kind,formats in FORMATS.items():
        for fmt in formats:
            meta=dict(op['payload']['meta'],doc_type=kind,format=fmt,reference=kind+'-CON-999')
            content=generate(meta);assert len(content)>1000
            (folder/(kind+'.'+fmt)).write_bytes(content)
    for username in ('alice','bruno','claire'):
        actor=Client(api.address);actor.login(username,'Demo-2026!')
        dialog=WorkflowDialog(actor,did,window);assert dialog.data['can_act'];dialog.close();dialog.deleteLater()
        snap=actor.request(f'/quality/documents/{did}/workflow')
        assert any(item['id']==did for item in actor.request('/dashboard')['document_actions'])
        operation=actor.request('/quality/workflow/prepare',step_payload(snap))
        DocumentFiles(actor,Path(root)/'document-journal',resolve).execute(operation)
        actor.logout()
    current=api.request(f'/quality/documents/{did}/workflow')
    assert current['workflow']['stage']=='approved' and current['workflow']['approved_date']
    assert current['document']['effect_date']==current['workflow']['approved_date']
    assert current['workflow']['review_due'] == '2026-11-25'
    assert current['workflow']['approval_due'] == '2026-11-27'
    assert len(current['events'])==4
    QDialog.reject(form);form.deleteLater()
    return True


def check_recovery(api,window,root):
    """Fichier modifié après intent : préserver les octets et libérer le circuit."""
    import io
    from types import SimpleNamespace
    from zipfile import ZipFile,ZIP_DEFLATED
    snapshot=api.request('/quality');form=WorkflowForm(api,window,snapshot)
    form.doc_type.setCurrentIndex(form.doc_type.findData('PO'));form.process_code.setCurrentIndex(form.process_code.findData('RSE'))
    form.title.setText('Reprise fictive');form.folder.setText(r'\\partage-test\documents\controles')
    for role,uid in [('writer',1),('verifier',1),('approver',4)]:
        person = form.role_fields[role][0]
        person.setCurrentIndex(person.findData(uid))
    folder=Path(root)/'recovery-files';folder.mkdir();resolve=lambda path:folder/ntpath.basename(path)
    client=DocumentFiles(api,Path(root)/'recovery-journal',resolve)
    operation=api.request('/quality/workflow/prepare',form.payload());did=client.execute(operation)['id']
    def prepare():
        current=api.request(f'/quality/documents/{did}/workflow')
        return api.request('/quality/workflow/prepare',step_payload(current))
    client.execute(prepare());operation=prepare();path=resolve(operation['payload']['destination']);changed=None
    def racing_request(endpoint,data=None):
        nonlocal changed
        result=api.request(endpoint,data)
        if endpoint.endswith('/intent') and changed is None:
            archive=ZipFile(io.BytesIO(path.read_bytes()));output=io.BytesIO()
            with ZipFile(output,'w',ZIP_DEFLATED) as target:
                for item in archive.infolist():
                    raw=archive.read(item.filename)
                    if item.filename=='word/document.xml':raw=raw.replace(b'</w:body>',b'<w:p><w:r><w:t>CONTENU A CONSERVER</w:t></w:r></w:p></w:body>')
                    target.writestr(item,raw)
            changed=output.getvalue();path.write_bytes(changed)
        return result
    racing=SimpleNamespace(address=api.address,user=api.user,request=racing_request)
    client=DocumentFiles(racing,Path(root)/'recovery-journal',resolve)
    try:client.execute(operation)
    except FileConflict:pass
    else:raise AssertionError('Le changement de fichier doit bloquer le remplacement.')
    result=client.cancel(operation)
    assert result['state']=='canceled' and result['preserved_current']
    assert path.read_bytes()==changed and (client.root/operation['id']/'current.office').read_bytes()==changed
    assert not api.request('/quality/workflow/pending')
    state=api.request(f'/quality/documents/{did}/workflow');assert state['workflow']['stage']=='review' and not state['workflow']['verified_date']
    QDialog.reject(form);form.deleteLater()
    return True


def check_comments(api,window,root):
    """Client compilé : annotation Word sauvegardée, correction puis approbation."""
    import io
    from xml.dom import minidom
    from zipfile import ZipFile,ZIP_DEFLATED
    from word_review import W,R,REL,CT
    from word_open import open_word
    from types import SimpleNamespace
    form=WorkflowForm(api,window,api.request('/quality'))
    form.doc_type.setCurrentIndex(form.doc_type.findData('PO'));form.process_code.setCurrentIndex(form.process_code.findData('RSE'))
    form.title.setText('Commentaires fictifs');form.folder.setText(r'\\partage-test\documents\controles')
    for role in ('writer','verifier','approver'):
        person = form.role_fields[role][0]
        person.setCurrentIndex(person.findData(api.user['id']))
    folder=Path(root)/'comment-files';folder.mkdir();resolve=lambda path:folder/ntpath.basename(path)
    files=DocumentFiles(api,Path(root)/'comment-journal',resolve)
    operation=api.request('/quality/workflow/prepare',form.payload());did=files.execute(operation)['id']
    path=resolve(operation['payload']['destination'])
    def transition(kind='advance'):
        current=api.request(f'/quality/documents/{did}/workflow')
        comment = 'Voir commentaire Word' if kind == 'correct' else ''
        op=api.request('/quality/workflow/prepare',step_payload(current, kind, comment))
        files.execute(op)
    transition();before=path.read_bytes();source=ZipFile(io.BytesIO(before));output=io.BytesIO()
    with ZipFile(output,'w',ZIP_DEFLATED) as target:
        for item in source.infolist():
            raw=source.read(item.filename)
            if item.filename=='word/document.xml':
                doc=minidom.parseString(raw);paragraph=doc.getElementsByTagNameNS(W,'p')[0]
                start=doc.createElementNS(W,'w:commentRangeStart');start.setAttributeNS(W,'w:id','0');paragraph.insertBefore(start,paragraph.firstChild)
                end=doc.createElementNS(W,'w:commentRangeEnd');end.setAttributeNS(W,'w:id','0');paragraph.appendChild(end)
                run=doc.createElementNS(W,'w:r');ref=doc.createElementNS(W,'w:commentReference');ref.setAttributeNS(W,'w:id','0');run.appendChild(ref);paragraph.appendChild(run)
                raw=doc.toxml(encoding='utf-8')
            elif item.filename=='word/_rels/document.xml.rels':
                doc=minidom.parseString(raw);rel=doc.createElementNS(REL,'Relationship')
                for key,val in dict(Id='rIdComment',Type=R+'/comments',Target='comments.xml').items():rel.setAttribute(key,val)
                doc.documentElement.appendChild(rel);raw=doc.toxml(encoding='utf-8')
            elif item.filename=='[Content_Types].xml':
                doc=minidom.parseString(raw);node=doc.createElementNS(CT,'Override');node.setAttribute('PartName','/word/comments.xml');node.setAttribute('ContentType','application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml');doc.documentElement.appendChild(node);raw=doc.toxml(encoding='utf-8')
            target.writestr(item,raw)
        target.writestr('word/comments.xml',f'<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Test"><w:p><w:r><w:t>Préciser ce passage</w:t></w:r></w:p></w:comment></w:comments>')
    annotated=output.getvalue();assert digest(before)!=digest(annotated) and content_digest(before)==content_digest(annotated)
    path.write_bytes(annotated);transition();transition('correct')
    for _ in range(3):transition()
    current=api.request(f'/quality/documents/{did}/workflow');assert current['workflow']['stage']=='approved'
    assert b'Pr' in ZipFile(path).read('word/comments.xml')
    # Confirm that the controlled-opening module is present in the executable.
    open_word(str(path),'read',runner=lambda *a,**kw:SimpleNamespace(returncode=0,stdout=b'{"ok":true}'))
    QDialog.reject(form);form.deleteLater()
    return True
