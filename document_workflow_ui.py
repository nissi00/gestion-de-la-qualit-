"""Un formulaire documentaire réutilisé depuis le registre et le planning."""
import uuid
from pathlib import Path
from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLineEdit, QComboBox, QCheckBox,
                               QFileDialog, QMessageBox, QVBoxLayout, QHBoxLayout, QInputDialog, QSpinBox, QDateEdit)
from core import Error
from widgets import Form, label, button, table
from quality_ui import QualityForm, coded_combo, combo, day, iso_date
from document_workflow import DUE, ROLES, LABELS
from document_generation import FORMATS, digest
from document_files import DocumentFiles,FileConflict,ContentChanged
from shared_files import portable_folder
from word_review import SCHEME
from excel_review import SCHEMES as EXCEL_SCHEMES


def open_file(location, parent=None):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(location)):
        raise Error('Impossible d’ouvrir le fichier partagé. Vérifiez l’accès au dossier et Word/Excel.')


def open_document(api, did, parent=None):
    """Recharge le circuit avant toute ouverture ; aucun mode éditable de secours."""
    current = api.request(f'/quality/documents/{did}/workflow')
    wf = current['workflow']; changed = False
    word = wf['format'] == 'docx' and current.get('word_comments') == SCHEME
    excel = wf['format'] == 'xlsx' and current.get('excel_comments') in EXCEL_SCHEMES
    if not (word or excel):
        open_file(current['document']['location'],parent)
        return False
    active = current['can_act']
    if excel and active and wf['stage'] == 'writing':
        open_file(current['document']['location'],parent)
        return False
    expected = SCHEME if word else current['excel_comments']
    if active and wf['stage'] in ('review','approval') and wf.get('content_scheme') != expected:
        doc = current['document']
        operation = api.request('/quality/workflow/prepare',dict(kind='protect',word_comments=SCHEME,
            request_key=str(uuid.uuid4()),document_id=did,version=doc['version'],workflow_version=wf['version']))
        DocumentFiles(api).execute(operation)
        current = api.request(f'/quality/documents/{did}/workflow'); wf = current['workflow']
        active = current['can_act']; changed = True
    mode = ('edit' if wf['stage']=='writing' else 'comments') if active else 'read'
    if word:
        from word_open import open_word
        open_word(current['document']['location'],mode)
    elif mode == 'edit':
        open_file(current['document']['location'], parent)
    else:
        from excel_open import open_excel
        open_excel(current['document']['location'],mode)
    return changed


class WorkflowForm(QualityForm):
    def __init__(self, api, parent, snapshot, document=None, task=None, revision=False):
        self.api=api; self.snapshot=snapshot; self.document=document; self.task=task; self.revision=revision
        self.request_key=str(uuid.uuid4()); self.op=None; self.saved_id=None
        title='Nouvelle révision' if revision else 'Modifier le document' if document else 'Nouveau document'
        super().__init__(title,'Le fichier est créé dans le dossier partagé. Le circuit documentaire reste hors du Gantt.',parent)
        current=document or {}; wf=current.get('workflow') or {}; catalogs=snapshot['settings']['catalogs']
        if not task and wf.get('task_id'):
            task=next((t for t in snapshot.get('tasks',[]) if t['id']==wf['task_id']),None)
            self.task=task
        options=api.request('/quality/workflow/options'); people=options['users']
        self.comments_scheme=options.get('word_comments')
        self.account_functions=options.get('account_functions',False)
        self.automatic_effect_date=options.get('automatic_effect_date',False)
        self.stage_deadlines = options.get('stage_deadlines', False)
        self.people={person['id']:person for person in people}
        if current:self.form.addRow('Référence',label(current['reference']))
        self.doc_type=coded_combo([t for t in catalogs['types'] if t['code'] in FORMATS],current.get('doc_type',''))
        self.process_code=coded_combo(catalogs['processes'],current.get('process_code',''))
        self.title=QLineEdit(current.get('title','')); self.indice=QLineEdit(current.get('indice','A'))
        if revision:
            from quality import next_index
            self.indice.setText(next_index(current['indice']))
        self.indice.setEnabled(not document or revision); self.doc_type.setEnabled(not bool(document))
        self.format=QComboBox(); self.doc_type.currentIndexChanged.connect(self.update_formats)
        self.update_formats(); self.format.setCurrentIndex(max(0,self.format.findData(wf.get('format','docx')))); self.format.setEnabled(not bool(document))
        if not self.automatic_effect_date:
            self.effect_date=QLineEdit(day(current.get('effect_date',''))); self.effect_date.setPlaceholderText('jj/mm/aaaa')
        self.classification=combo(catalogs['classifications'],current.get('classification','Interne'))
        for caption,widget in [('Type *',self.doc_type),('Processus *',self.process_code),('Nom *',self.title),('Indice *',self.indice),
                               ('Format *',self.format),('Classification *',self.classification)]: self.form.addRow(caption,widget)
        if not self.automatic_effect_date:self.form.addRow("Date d’effet *",self.effect_date)
        self.review_period = None
        if 'document_review_period' in snapshot.get('features', []):
            general_months = snapshot['settings'].get('review_months', 36)
            self.review_period = QSpinBox()
            self.review_period.setRange(0, 1200)
            self.review_period.setSuffix(' mois')
            self.review_period.setSpecialValueText(f'Générale ({general_months} mois)')
            self.review_period.setValue(current.get('review_months_override') or 0)
            self.form.addRow('Périodicité de revue', self.review_period)

        self.role_fields={}
        captions={'writer':'Rédacteur','verifier':'Vérificateur','approver':'Approbateur'}
        for role,due in zip(ROLES,('writing_due','review_due','approval_due')):
            person=QComboBox(); person.addItem('Choisir…',None)
            for user in people: person.addItem(user['name']+' — '+user['email'],user['id'])
            selected=wf.get(role+'_id',task.get('assignee') if task and role=='writer' else options['user_id'] if role=='writer' else None)
            person.setCurrentIndex(max(0,person.findData(selected)))
            function = QLineEdit(wf.get(role + '_function', ''))
            self.form.addRow(captions[role] + ' *', person)
            self.form.addRow('Fonction *', function)
            deadline = None
            if not self.stage_deadlines:
                deadline = QLineEdit(day(wf.get(due, '')))
                deadline.setPlaceholderText('jj/mm/aaaa')
                self.form.addRow('Échéance ' + captions[role].lower() + ' *', deadline)
            self.role_fields[role] = (person, function, deadline, due)
            if self.account_functions:
                function.setReadOnly(True);function.setPlaceholderText('À renseigner dans Administration → Comptes')
                person.currentIndexChanged.connect(lambda _index,role=role:self.update_function(role))
                self.update_function(role)
        if wf:
            self.form.addRow('Dates réalisées',label('Rédaction : '+(day(wf.get('written_date')) or '—')+' · Vérification : '+(day(wf.get('verified_date')) or '—')+' · Approbation : '+(day(wf.get('approved_date')) or '—'),'subtitle',True))
        self.delivery=QComboBox(); self.delivery.addItem('Livrable attendu — terminer la tâche après approbation',True); self.delivery.addItem('Document support — conserver la tâche indépendante',False)
        self.delivery.setCurrentIndex(0 if wf.get('delivery',True) else 1)
        if task:
            self.form.addRow('Tâche',label(task['title'],'subtitle',True)); self.form.addRow('Rôle du document',self.delivery)
            self.delivery.currentIndexChanged.connect(self.update_writer); self.update_writer()
        self.folder=QLineEdit('')
        if current:
            import ntpath
            self.folder.setText(ntpath.dirname(current['location']))
        self.folder.setPlaceholderText(r'\\serveur\partage\dossier')
        self.form.addRow('Dossier partagé *',self.folder); self.form.addRow('',button('Choisir le dossier partagé…',self.browse))
        self.location=QLineEdit(current.get('location','')); self.location.setReadOnly(True); self.location.setPlaceholderText('Renseigné automatiquement après la création du fichier')
        self.form.addRow('Emplacement GED / lien',self.location)
        self.notify=QCheckBox('Envoyer un message aux destinataires'); self.notify.setChecked(wf.get('notify',False)); self.form.addRow(self.notify)
        self.form.addRow(label('Seul l’intervenant de l’étape active est averti. Les dates réalisées sont renseignées lors de la validation dans l’application.','subtitle',True))
        self.comment=QLineEdit()
        if revision:self.form.addRow('Description de la révision *',self.comment)
        self.extra_state=None
        if hasattr(parent,'structure'): parent.structure.form_fields(self,document)
        else:
            from register_ui import editor
            self.extra_state=api.request('/quality/structure');self.register_fields=[]
            extras=self.extra_state['native_values'].get(str(current.get('id')), {})
            master=next(s for s in self.extra_state['layout']['sheets'] if s['id']=='native-master')
            for col in master['columns']:
                if not col.get('native'):
                    widget=editor(col,extras.get(col['id'],''));self.form.addRow(col['label']+' *',widget);self.register_fields.append((col,widget))
        self.buttons.button(QDialogButtonBox.Save).setText('Créer le fichier et enregistrer' if not document else 'Enregistrer le document')

    def report_error(self,error):
        Form.report_error(self,error)

    def update_formats(self):
        self.format.clear()
        for fmt in FORMATS.get(self.doc_type.currentData(),()): self.format.addItem('Word (.docx)' if fmt=='docx' else 'Excel (.xlsx)',fmt)

    def update_function(self, role):
        person,function,_,_=self.role_fields[role];uid=person.currentData()
        previous=(self.document or {}).get('workflow') or {}
        if self.document and not self.revision and previous.get(role+'_id')==uid:
            value=previous.get(role+'_function','')
        else:
            value=self.people.get(uid,{}).get('job_title','')
        function.setText(value)

    def update_writer(self):
        person=self.role_fields['writer'][0]; delivery=self.delivery.currentData()
        if delivery:person.setCurrentIndex(max(0,person.findData(self.task['assignee'])))
        person.setEnabled(not delivery)

    def browse(self):
        path=QFileDialog.getExistingDirectory(self,'Dossier du serveur commun',self.folder.text())
        if path:
            try:self.folder.setText(portable_folder(path))
            except Error as error:self.report_error(error)

    def payload(self):
        result=dict(request_key=self.request_key,kind='revise' if self.revision else 'edit' if self.document else 'create',
                    doc_type=self.doc_type.currentData(),process_code=self.process_code.currentData(),title=self.title.text().strip(),
                    indice=self.indice.text().strip(),format=self.format.currentData(),
                    classification=self.classification.currentText(),folder=portable_folder(self.folder.text()),notify=self.notify.isChecked(),comment=self.comment.text())
        if self.review_period is not None:
            result['review_months_override'] = self.review_period.value() or None        
        if not self.automatic_effect_date:result['effect_date']=iso_date(self.effect_date.text())
        for role,(person,function,deadline,due) in self.role_fields.items():
            result[role + '_id'] = person.currentData()
            result[role + '_function'] = function.text().strip()
            if deadline is not None:
                result[due] = iso_date(deadline.text())
        if self.comments_scheme == SCHEME: result['word_comments']=SCHEME
        if self.document:result.update(document_id=self.document['id'],version=self.document['version'],workflow_version=self.document['workflow']['version'])
        if self.task:result.update(task_id=self.task['id'],delivery=self.delivery.currentData())
        if hasattr(self.owner,'structure'): self.owner.structure.form_payload(self,result)
        elif self.extra_state and self.register_fields:
            from register_ui import input_value
            result['layout_version']=self.extra_state['layout']['version']
            result['register_values']={col['id']:input_value(widget,col) for col,widget in self.register_fields}
            missing=[col['label'] for col,_ in self.register_fields if result['register_values'][col['id']] in ('',None)]
            if missing:raise Error('Champs obligatoires : '+', '.join(missing)+'.')
        return result

    def save(self):
        try:
            if self.op is None:
                self.op=self.api.request('/quality/workflow/prepare',self.payload())
                self.scroll.widget().setEnabled(False)
            result=DocumentFiles(self.api).execute(self.op)
            self.saved_id=result['id']; self.location.setText(self.op['payload']['destination']); self.accept()
        except (Error,ValueError) as error:
            self.report_error(error if isinstance(error,Error) else Error('Saisissez des dates valides au format jj/mm/aaaa.'))
            if isinstance(error,ContentChanged):
                self.op=None;self.request_key=str(uuid.uuid4());self.scroll.widget().setEnabled(True)
            if self.op:self.buttons.button(QDialogButtonBox.Save).setText('Reprendre l’enregistrement')

    def reject(self):
        if self.op:
            answer=QMessageBox.question(self,'Opération en cours','Conserver cette opération pour la reprendre plus tard ?\nChoisir Non annule l’opération et rétablit le fichier si son contenu n’a pas changé.',QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Yes)
            if answer==QMessageBox.Cancel:return
            if answer==QMessageBox.No:
                try:DocumentFiles(self.api).cancel(self.op)
                except Error as error:self.report_error(error);return
            QDialog.reject(self)
        else:super().reject()


class NextDeadlineForm(Form):
    def __init__(self, stage, saved_date, parent):
        super().__init__('Transmettre pour ' + LABELS[stage].lower(),
                         'Enregistrez et fermez le fichier avant de transmettre le document.', parent)
        self.deadline = QDateEdit()
        self.deadline.setCalendarPopup(True)
        self.deadline.setDisplayFormat('dd/MM/yyyy')
        previous = QDate.fromString(saved_date, 'yyyy-MM-dd')
        self.deadline.setDate(previous if previous.isValid() else QDate.currentDate())
        self.form.addRow('Échéance de ' + LABELS[stage].lower() + ' *', self.deadline)
        self.buttons.button(QDialogButtonBox.Save).setText('Transmettre')

    def save(self):
        self.accept()


class WorkflowDialog(QDialog):
    def __init__(self,api,did,parent):
        super().__init__(parent); self.api=api; self.did=did; self.changed=False
        self.setWindowTitle('Circuit documentaire'); self.resize(780,560); self.layout=QVBoxLayout(self)
        self.refresh()

    def refresh(self):
        data=self.api.request(f'/quality/documents/{self.did}/workflow')
        while self.layout.count():
            item=self.layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        self.data=data; doc=self.data['document']; wf=self.data['workflow']
        self.layout.addWidget(label(doc['reference']+' — '+doc['title'],'cardTitle',True)); self.layout.addWidget(label('Étape : '+LABELS[wf['stage']],'subtitle'))
        people = []
        for role, field in zip(ROLES, DUE.values()):
            due = wf.get(field, '')
            details = doc[role] + ' · ' + wf[role + '_function']
            if due:
                details += ' · échéance ' + day(due)
            people.append(details)
        self.layout.addWidget(label('\n'.join(people), 'subtitle', True))
        self.layout.addWidget(label('Rédigé : '+(day(wf['written_date']) or '—')+' · Vérifié : '+(day(wf['verified_date']) or '—')+' · Approuvé : '+(day(wf['approved_date']) or '—'),'subtitle',True))
        office = ''
        if wf['format'] == 'docx' and self.data.get('word_comments') == SCHEME:
            office = 'Word'
        if wf['format'] == 'xlsx' and self.data.get('excel_comments') in EXCEL_SCHEMES:
            office = 'Excel'
        caption = 'Ouvrir le fichier'
        caption_mode = 'lecture seule'
        if office:
            if self.data['can_act']:
                caption_mode = 'rédaction' if wf['stage'] == 'writing' else 'commentaires'
            caption = f'Ouvrir {office} — {caption_mode}'
        self.layout.addWidget(button(caption,self.open))
        if caption_mode == 'commentaires':
            self.layout.addWidget(label(
                f'Ajoutez vos commentaires dans {office} (Révision → Nouveau commentaire), puis enregistrez '
                f'et fermez {office}. Le contenu est protégé. Pour le modifier, demandez des corrections.',
                'subtitle',True))
        if self.data['can_act']:
            captions=dict(writing='Rédaction terminée',review='Valider la vérification',approval='Approuver')
            self.layout.addWidget(button(captions[wf['stage']],lambda:self.transition('advance'),True))
            if wf['stage']!='writing':self.layout.addWidget(button('Demander des corrections',lambda:self.transition('correct')))
        self.layout.addWidget(label('Enregistrez et fermez Word/Excel avant de confirmer une étape.','subtitle',True))
        self.layout.addWidget(table(['Date','Intervenant','Action','Commentaire'],[(e['created'],e['actor'] or 'Système',e['action'],e['comment']) for e in self.data['events']]),1)
        self.error=label('','error',True);self.layout.addWidget(self.error)
        self.layout.addWidget(button('Fermer',self.accept))

    def open(self):
        before=self.data['document']['version'];failure=None
        try:
            if open_document(self.api,self.did,self):self.changed=True
        except Error as error:failure=error
        try:
            self.refresh();self.changed |= self.data['document']['version']!=before
        except Error as error:
            if failure is None:failure=error
        if failure:self.error.setText(str(failure))

    def transition(self,kind):
        doc, wf = self.data['document'], self.data['workflow']
        next_stage = {'writing': 'review', 'review': 'approval'}.get(wf['stage'])
        comment, next_due = '', None
        if kind=='correct':
            comment,ok=QInputDialog.getMultiLineText(self,'Corrections demandées','Précisez les corrections à apporter :')
            if not ok:return
        elif next_stage and self.data.get('stage_deadlines'):
            form = NextDeadlineForm(next_stage, wf.get(DUE[next_stage], ''), self)
            try:
                if form.exec() != QDialog.Accepted:
                    return
                next_due = form.deadline.date().toString('yyyy-MM-dd')
            finally:
                form.deleteLater()
        else:
            if QMessageBox.question(self,'Confirmer l’étape','Le fichier est-il enregistré et fermé ? Confirmer la fin de cette étape ?',QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return
        try:
            data=dict(kind=kind,request_key=str(uuid.uuid4()),document_id=self.did,version=doc['version'],workflow_version=wf['version'],comment=comment)
            if next_due is not None:
                data['next_due'] = next_due
            if self.data.get('word_comments')==SCHEME:data['word_comments']=SCHEME
            op=self.api.request('/quality/workflow/prepare',data)
            DocumentFiles(self.api).execute(op); self.changed=True; self.refresh()
        except Error as error:
            Form.report_error(self,error)
            if error.status not in (401,428):self.error.setText(str(error)+('' if isinstance(error,ContentChanged) else ' Reprenez une opération interrompue depuis le registre qualité si nécessaire.'))


def resume_operations(api,parent):
    pending=api.request('/quality/workflow/pending')
    if not pending:
        QMessageBox.information(parent,'Opérations documentaires','Aucune opération à reprendre.'); return
    for op in pending:
        name=op['payload']['meta']['reference']+' — '+op['payload']['meta']['title']
        answer=QMessageBox.question(parent,'Opération documentaire',name+'\nReprendre l’enregistrement ?\nNon : annuler cette opération.',QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Yes)
        if answer==QMessageBox.Cancel:break
        try:
            client=DocumentFiles(api)
            if answer==QMessageBox.Yes:
                result=client.execute(op)
                if result.get('cancellation'):show_cancellation(parent,result['cancellation'])
            else:show_cancellation(parent,client.cancel(op))
        except FileConflict as error:
            answer=QMessageBox.question(parent,'Fichier partagé modifié',str(error)+
                '\n\nConserver le fichier actuel et annuler uniquement la tentative en attente ?'
                '\nLes étapes déjà enregistrées resteront dans le circuit.',QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)
            if answer==QMessageBox.Yes:
                try:show_cancellation(parent,client.cancel(op))
                except Error as failure:QMessageBox.warning(parent,'Annulation documentaire',str(failure))
            break
        except Error as error:QMessageBox.warning(parent,'Reprise documentaire',str(error)); break


def show_cancellation(parent,result):
    if result['state']=='committed':
        QMessageBox.information(parent,'Opération documentaire','Cette opération était déjà enregistrée. Actualisez le circuit documentaire.')
    elif result.get('preserved_current'):
        if result.get('file_missing'):
            message='Tentative annulée. Le fichier partagé est introuvable ; les copies de reprise ont été conservées sur ce poste.'
        else:
            message='Tentative annulée. Le fichier actuel et ses modifications sont conservés. Les copies de reprise restent disponibles sur ce poste.'
        if result.get('new_document'):
            message+='\n\nLa fiche de cette création n’a pas été enregistrée. Le fichier conservé reste dans le dossier partagé.'
        else:
            message+='\n\nRouvrez le circuit documentaire. Si le fichier a changé depuis la rédaction ou la vérification, demandez des corrections avant de poursuivre les validations.'
        QMessageBox.information(parent,'Circuit débloqué',message)


def open_workflow(api,did,parent):
    dialog=WorkflowDialog(api,did,parent);dialog.exec();return dialog.changed
