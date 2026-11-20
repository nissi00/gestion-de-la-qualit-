"""Circuit du client compilé : comptes et fichiers fictifs, aucun mail réel."""
import ntpath
import uuid
from pathlib import Path
from PySide6.QtWidgets import QDialog
from document_files import DocumentFiles,FileConflict
from document_generation import FORMATS,generate,digest
from document_workflow_ui import WorkflowForm,WorkflowDialog
from transport import Client


def check(api,window,root):
    window.quality_registry();panel=window.quality_panel
    form=WorkflowForm(api,panel,panel.snapshot)
    form.doc_type.setCurrentIndex(form.doc_type.findData('IT'));form.process_code.setCurrentIndex(form.process_code.findData('CON'))
    form.title.setText('Instruction fictive de contrôle');form.effect_date.setText('20/11/2026');form.indice.setText('A')
    form.folder.setText(r'\\partage-test\documents\controles')
    for role,uid in [('writer',2),('verifier',3),('approver',4)]:
        person,function,deadline,_=form.role_fields[role];person.setCurrentIndex(person.findData(uid));function.setText('Fonction '+role);deadline.setText('25/11/2026')
    assert not form.notify.isChecked() and form.location.isReadOnly()
    form.notify.setChecked(True)
    op=api.request('/quality/workflow/prepare',form.payload());folder=Path(root)/'document-files';folder.mkdir()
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
        snap=actor.request(f'/quality/documents/{did}/workflow');d=snap['document'];wf=snap['workflow']
        assert any(item['id']==did for item in actor.request('/dashboard')['document_actions'])
        operation=actor.request('/quality/workflow/prepare',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,version=d['version'],workflow_version=wf['version']))
        DocumentFiles(actor,Path(root)/'document-journal',resolve).execute(operation)
        actor.logout()
    current=api.request(f'/quality/documents/{did}/workflow')
    assert current['workflow']['stage']=='approved' and current['workflow']['approved_date']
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
    form.title.setText('Reprise fictive');form.effect_date.setText('20/11/2026');form.folder.setText(r'\\partage-test\documents\controles')
    for role,uid in [('writer',1),('verifier',1),('approver',4)]:
        person,function,deadline,_=form.role_fields[role];person.setCurrentIndex(person.findData(uid));function.setText('Fonction '+role);deadline.setText('25/11/2026')
    folder=Path(root)/'recovery-files';folder.mkdir();resolve=lambda path:folder/ntpath.basename(path)
    client=DocumentFiles(api,Path(root)/'recovery-journal',resolve)
    operation=api.request('/quality/workflow/prepare',form.payload());did=client.execute(operation)['id']
    def prepare():
        current=api.request(f'/quality/documents/{did}/workflow')
        return api.request('/quality/workflow/prepare',dict(kind='advance',request_key=str(uuid.uuid4()),document_id=did,
            version=current['document']['version'],workflow_version=current['workflow']['version']))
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
