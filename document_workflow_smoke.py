"""Circuit du client compilé : comptes et fichiers fictifs, aucun mail réel."""
import ntpath
import uuid
from pathlib import Path
from PySide6.QtWidgets import QDialog
from document_files import DocumentFiles
from document_generation import FORMATS,generate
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
