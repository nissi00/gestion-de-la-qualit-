"""Modélisation par espace et éditeur de conception intégré."""
from __future__ import annotations
import base64
import html
import json
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

from PySide6.QtCore import Qt,QUrl,QTimer,QByteArray,QSaveFile,QIODevice,QMarginsF,QSizeF
from PySide6.QtGui import QImage,QPageLayout,QPageSize
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLineEdit,QDialog,
    QFileDialog,QMessageBox,QPushButton,QTableWidgetItem,QHeaderView,QApplication,QTextBrowser)
from core import Error
from modeling import EMPTY_DIAGRAM,validate_xml
from widgets import Form,label,button,table


def atomic_write(path,raw):
    file=QSaveFile(str(path))
    if not file.open(QIODevice.WriteOnly):raise Error('Impossible d’écrire le fichier : '+file.errorString())
    if file.write(raw)!=len(raw) or not file.commit():raise Error('Enregistrement du fichier interrompu.')


def filename(name):
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).strip(' .') or 'diagramme'
    if value.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:value='_'+value
    return value[:140]


def export_bytes(data,kind):
    if type(data) is not str or len(data)>64*1024*1024:raise Error('Export trop volumineux.',413)
    prefix,sep,value=data.partition(',')
    if not sep:raise Error('Format de réponse d’export invalide.')
    try:raw=base64.b64decode(value,validate=True) if ';base64' in prefix else unquote(value).encode('utf-8')
    except (ValueError,UnicodeError):raise Error('Export invalide.')
    if kind=='png':
        if not prefix.startswith('data:image/png') or not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise Error('Image PNG invalide.')
        image=QImage.fromData(raw,'PNG')
        if image.isNull() or image.width()*image.height()>64000000:raise Error('Image PNG vide ou trop grande.')
    elif kind=='svg':
        if not prefix.startswith('data:image/svg+xml'):raise Error('Image SVG invalide.')
        if re.search(br'<!\s*(?:DOCTYPE|ENTITY)',raw,re.I):raise Error('DTD et entités non acceptées dans le SVG.')
        try:root=ET.fromstring(raw)
        except ET.ParseError:raise Error('Image SVG invalide.')
        if root.tag.split('}')[-1]!='svg':raise Error('Image SVG invalide.')
        # Les ressources doivent être autonomes ; les liens de navigation externes sont retirés.
        modified=False
        for node in root.iter():
            tag=node.tag.split('}')[-1]
            if tag in ('script','iframe','object','embed'):raise Error('Contenu actif non autorisé dans le SVG.')
            for key,val in list(node.attrib.items()):
                local=key.split('}')[-1]
                if local.lower().startswith('on'):raise Error('Contenu actif non autorisé dans le SVG.')
                if local in ('href','src') and not val.startswith(('data:','#')):
                    if tag=='a':del node.attrib[key];modified=True
                    else:raise Error('Une ressource du diagramme n’a pas pu être intégrée à l’export. Utilisez des images locales incorporées.')
                if re.search(r'url\(\s*[\"\x27]?(?:https?:|//|file:|techprocess-model:)',val,re.I):
                    raise Error('Une ressource externe subsiste dans l’export SVG.')
            if tag=='style' and re.search(r'@import|https?://|file:|techprocess-model:',node.text or '',re.I):
                raise Error('Une police ou une ressource externe subsiste dans l’export SVG.')
        if modified:
            # HTML à l'intérieur de foreignObject : conserver des balises HTML sans préfixe,
            # sinon le parseur HTML de Chromium perd la mise en forme au moment du PDF.
            xhtml='{http://www.w3.org/1999/xhtml}'
            for node in root.iter():
                if node.tag.startswith(xhtml):
                    node.tag=node.tag[len(xhtml):]
                    node.set('xmlns','http://www.w3.org/1999/xhtml')
            ET.register_namespace('', 'http://www.w3.org/2000/svg')
            ET.register_namespace('xlink','http://www.w3.org/1999/xlink')
            raw=ET.tostring(root,encoding='utf-8',xml_declaration=False)
    return raw


class DiagramEditor(QDialog):
    def __init__(self,api,pid,document,can_edit,parent=None):
        super().__init__(parent)
        self.api,self.pid,self.document,self.can_edit=api,pid,document,can_edit
        self.loaded=False;self.dirty=False;self.saved=False;self.pending=None;self.invalid_session=False
        self.setWindowTitle('Identification — '+document['name']+' — Tech Process');self.resize(1350,900)
        screen=QApplication.primaryScreen()
        if screen:
            available=screen.availableGeometry();self.resize(min(1350,available.width()-30),min(900,available.height()-40))
        self.setMinimumSize(780,500)
        layout=QVBoxLayout(self);bar=QHBoxLayout();bar.addWidget(label('IDENTIFICATION','eyebrow'))
        self.name=QLineEdit(document['name']);self.name.setMaxLength(160);self.name.setReadOnly(not can_edit);bar.addWidget(self.name,1)
        self.save_button=button('Enregistrer',lambda:self.request('save'),True);self.save_button.setEnabled(False);bar.addWidget(self.save_button)
        self.export_buttons=[]
        for kind in ('drawio','png','svg','pdf'):
            control=button('Exporter .'+kind,lambda checked=False,k=kind:self.choose_export(k));control.setEnabled(False)
            bar.addWidget(control);self.export_buttons.append(control)
        bar.addWidget(button('Fermer',self.reject));layout.addLayout(bar)
        self.notice=label('Chargement de l’éditeur local…','subtitle',True);layout.addWidget(self.notice)
        from modeling_web import EditorView
        self.view=EditorView(self);self.view.protocol.connect(self.receive);self.view.failure.connect(self.fail)
        self.view.policy.blocked.connect(lambda target:self.notice.setText('Ressource externe bloquée. Les images et polices doivent être locales ou incorporées.'))
        layout.addWidget(self.view,1)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(30000)
        self.timer.timeout.connect(lambda:self.fail('L’éditeur n’a pas répondu. Votre fichier enregistré est conservé.'))
        self.timer.start()

    def fail(self,message):
        self.pending=None;self.timer.stop();self.notice.setText(message);self.enable_actions()

    def enable_actions(self):
        self.save_button.setEnabled(self.loaded and self.can_edit and not self.pending and not self.invalid_session)
        for control in self.export_buttons:control.setEnabled(self.loaded and not self.pending)

    def receive(self,data):
        event=data.get('event')
        if event=='init':
            self.view.send(dict(action='load',xml=self.document['xml'],title=self.document['name'],autosave=1,
                                saveAndExit='0',exportProtocol=True))
        elif event=='load':
            self.loaded=True;self.dirty=False;self.timer.stop();self.enable_actions()
            self.notice.setText('Enregistrement sur le serveur interne · Exports PNG/SVG/PDF : page active · .drawio : toutes les pages'+(' · Lecture seule' if not self.can_edit else ''))
            if not self.can_edit:
                # L’édition locale éventuelle d’une copie ne donne aucun droit d’écriture sur le serveur.
                self.view.send(dict(action='status',message='Espace archivé — lecture seule'))
                self.view.page().runJavaScript("const u=document.getElementById('editor').contentWindow.techProcessUi;if(u){u.editor.graph.setEnabled(false);u.updateActionStates();}")
        elif event=='autosave':
            if self.loaded:self.dirty=True
        elif event=='save':
            if self.can_edit and data.get('xml'):self.commit(data['xml'])
        elif event=='export':
            if not self.pending:
                self.notice.setText('Utilisez les boutons Exporter de Tech Process pour un export local.');return
            if data.get('message',{}).get('request')!=self.pending['id']:return
            job=self.pending;self.pending=None;self.timer.stop()
            try:
                if job['kind'] in ('save','drawio'):
                    xml=validate_xml(data.get('xml'))
                    if job['kind']=='save':self.commit(xml)
                    else:atomic_write(job['path'],xml.encode('utf-8'));self.notice.setText('Fichier .drawio enregistré : '+str(job['path']))
                elif job['kind']=='pdf':self.print_pdf(export_bytes(data.get('data'),'svg'),job['path'])
                else:
                    atomic_write(job['path'],export_bytes(data.get('data'),job['kind']))
                    self.notice.setText('Export enregistré : '+str(job['path']))
            except (Error,OSError,ValueError) as error:self.fail(str(error))
            self.enable_actions()
        elif event=='error':self.fail('Erreur de l’éditeur : '+str(data.get('message','export impossible'))[:300])

    def commit(self,xml):
        try:
            result=self.api.request(f'/processes/{self.pid}/diagrams/{self.document["id"]}',
                  dict(name=self.name.text(),xml=xml,version=self.document['version']))
            self.document=result['document'];self.saved=True;self.dirty=False
            self.setWindowTitle('Identification — '+self.document['name']+' — Tech Process')
            self.view.send(dict(action='status',modified=False,message='Enregistré sur le serveur interne'))
            self.notice.setText('Enregistré · Version '+str(self.document['version']))
        except Error as error:
            self.invalid_session=error.status in (401,403,428)
            self.notice.setText(str(error)+' Vous pouvez conserver votre travail avec « Exporter .drawio ».')
        except OSError as error:self.notice.setText('Serveur inaccessible. Exportez votre travail en .drawio : '+str(error))
        self.enable_actions()

    def request(self,kind,path=None):
        if not self.loaded or self.pending:return
        if kind=='save' and (not self.can_edit or self.invalid_session):return
        self.pending=dict(id=uuid.uuid4().hex,kind=kind,path=path);self.timer.start();self.enable_actions()
        self.view.send(dict(action='export',format='xml' if kind in ('save','drawio') else 'svg' if kind=='pdf' else kind,
                            request=self.pending['id'],embedImages=True,embedFonts=False,border=10,scale=1,background='#ffffff'))

    def choose_export(self,kind):
        path,_=QFileDialog.getSaveFileName(self,'Exporter le diagramme',filename(self.name.text())+'.'+kind,
                                         kind.upper()+' (*.'+kind+')')
        if path:
            if not path.lower().endswith('.'+kind):path+='.'+kind
            self.request(kind,Path(path))

    def print_pdf(self,svg,path):
        from modeling_web import ClosedPage,ORIGIN
        root=ET.fromstring(svg)
        def number(value):return float(re.match(r'[0-9.+eE-]+',value or '0')[0])
        width,height=number(root.get('width')),number(root.get('height'))
        if not 1<=width<=18000 or not 1<=height<=18000:raise Error('Dimensions PDF hors limite (18 000 pixels par côté).')
        self.pending=dict(id='pdf-print',kind='pdf',path=path);self.enable_actions();self.timer.start()
        self.pdf_page=ClosedPage(self.view.profile,self,allow_inline=True)
        layout=QPageLayout(QPageSize(QSizeF((width+2)*25.4/96,(height+2)*25.4/96),QPageSize.Millimeter,'Diagramme'),
                           QPageLayout.Portrait,QMarginsF(0,0,0,0))
        document='<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; font-src data:"><style>html,body{margin:0;padding:0}svg{display:block}</style></head><body>'+svg.decode('utf-8').replace('<?xml version=\'1.0\' encoding=\'utf-8\'?>','')+'</body></html>'
        def ready(ok):
            if not ok:self.fail('Préparation du PDF impossible.');return
            self.pdf_page.printToPdf(done,layout)
        def done(data):
            try:
                raw=bytes(data)
                if not raw.startswith(b'%PDF-'):raise Error('Génération locale du PDF impossible.')
                atomic_write(path,raw);self.notice.setText('PDF enregistré : '+str(path))
            except (Error,OSError) as error:self.notice.setText(str(error))
            self.pdf_page.deleteLater();self.pdf_page=None;self.pending=None;self.timer.stop();self.enable_actions()
        self.pdf_page.loadFinished.connect(ready)
        self.pdf_page.setHtml(document,QUrl(ORIGIN+'/print.html'))

    def reject(self):
        if self.pending:
            self.notice.setText('Attendez la fin de l’opération en cours.');return
        if self.dirty or self.name.text()!=self.document['name']:
            choice=QMessageBox.question(self,'Modifications non enregistrées','Fermer sans enregistrer les dernières modifications ?',
                                       QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)
            if choice!=QMessageBox.Discard:return
        self.timer.stop();self.view.shutdown();super().reject()
    def closeEvent(self,event):
        self.reject()
        if self.isVisible():event.ignore()
        else:event.accept()


class ModelingPanel(QWidget):
    def __init__(self,api,pid=None,parent=None):
        super().__init__(parent);self.api=api;self.pid=pid;self.snapshot=None
        layout=QVBoxLayout(self);bar=QHBoxLayout()
        self.spaces=QComboBox();self.spaces.setMinimumWidth(240)
        self.spaces.addItem('Choisir un projet ou un processus…',None)
        if pid is None:
            for p in api.request('/modeling')['spaces']:
                self.spaces.addItem(p['title']+(' · archivé' if p['archived'] else ''),p['id'])
            bar.addWidget(self.spaces,1)
        else:self.spaces.hide()
        self.new_button=button('Nouveau diagramme',self.create,True);bar.addWidget(self.new_button)
        self.open_button=button('Ouvrir / Modifier',self.open);bar.addWidget(self.open_button)
        bar.addWidget(button('Actualiser',self.reload));bar.addWidget(button('Licences',self.licenses));layout.addLayout(bar)
        self.notice=label('Les diagrammes sont enregistrés sur le serveur interne.','subtitle',True);layout.addWidget(self.notice)
        self.list=table(['Nom','Version','Dernière modification','Modifié par'],[])
        self.list.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        self.list.itemDoubleClicked.connect(lambda _:self.open());layout.addWidget(self.list,1)
        self.spaces.currentIndexChanged.connect(self.select_space);self.reload()
    def select_space(self):self.pid=self.spaces.currentData();self.reload()
    def licenses(self):
        dialog=QDialog(self);dialog.setWindowTitle('Composants libres — Identification');dialog.resize(850,650)
        layout=QVBoxLayout(dialog);browser=QTextBrowser();browser.setOpenExternalLinks(False)
        root=Path(__file__).resolve().parent
        sources=[root/'THIRD_PARTY_NOTICES.md']+sorted((root/'third_party').glob('*.txt'))+sorted((root/'vendor/drawio/licenses').glob('*.txt'))
        text=[]
        for source in sources:
            if source.is_file():text.append(source.name+'\n'+'='*60+'\n'+source.read_text(encoding='utf-8',errors='replace'))
        browser.setPlainText('\n\n'.join(text));layout.addWidget(browser)
        layout.addWidget(button('Crédits Chromium (locaux)',lambda:self.chromium_credits(dialog)))
        layout.addWidget(button('Fermer',dialog.accept));dialog.exec()
    def chromium_credits(self,parent):
        from modeling_web import ClosedPage,NetworkPolicy
        from PySide6.QtWebEngineCore import QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView
        class CreditsPolicy(NetworkPolicy):
            @staticmethod
            def allows(url):return url.scheme()=='chrome' and url.host() in ('credits','resources','theme') or url.scheme()=='data'
        class CreditsPage(ClosedPage):
            def acceptNavigationRequest(self,url,kind,is_main_frame):return CreditsPolicy.allows(url)
        dialog=QDialog(parent);dialog.setWindowTitle('Mentions Chromium / Qt WebEngine');dialog.resize(900,650)
        layout=QVBoxLayout(dialog);view=QWebEngineView(dialog);profile=QWebEngineProfile(view)
        policy=CreditsPolicy(profile);profile.setUrlRequestInterceptor(policy)
        page=CreditsPage(profile,view);view.setPage(page);layout.addWidget(view)
        layout.addWidget(button('Fermer',dialog.accept));view.setUrl(QUrl('chrome://credits'));dialog.exec()
        page.destroyed.connect(profile.deleteLater);page.deleteLater();dialog.deleteLater()
    def reload(self):
        self.new_button.setEnabled(False);self.open_button.setEnabled(False);self.list.setRowCount(0)
        if self.pid is None:return
        try:
            self.snapshot=self.api.request(f'/processes/{self.pid}/diagrams')
            docs=self.snapshot['diagrams'];self.list.setRowCount(len(docs))
            for row,doc in enumerate(docs):
                for col,key in enumerate(('name','version','updated_at','updated_by_name')):
                    item=QTableWidgetItem(str(doc[key]));item.setData(Qt.UserRole,doc['id']);self.list.setItem(row,col,item)
            self.new_button.setEnabled(self.snapshot['can_edit']);self.open_button.setEnabled(bool(docs))
            if docs:self.list.setCurrentCell(0,0)
            self.notice.setText(self.snapshot['process']['title']+(' · Lecture seule' if not self.snapshot['can_edit'] else ' · Modification ouverte aux membres de cet espace'))
        except (Error,OSError) as error:self.notice.setText(str(error));self.snapshot=None
    def create(self):
        if not self.snapshot or not self.snapshot['can_edit']:return
        form=Form('Nouveau diagramme',parent=self);field=QLineEdit();form.form.addRow('Nom',field)
        templates=QComboBox();templates.addItem('Diagramme vierge',None)
        root=Path(__file__).resolve().parent/'vendor/drawio/editor/templates'
        for path in sorted(root.rglob('*.xml')):
            if path.name!='index.xml':templates.addItem(path.relative_to(root).with_suffix('').as_posix().replace('_',' '),path)
        form.form.addRow('Modèle local',templates)
        def save():
            try:
                path=templates.currentData();xml=validate_xml(path.read_text(encoding='utf-8')) if path else EMPTY_DIAGRAM
                result=self.api.request(f'/processes/{self.pid}/diagrams',dict(name=field.text(),xml=xml));form.saved=result['document'];form.accept()
            except (Error,OSError) as error:form.error.setText(str(error))
        form.save=save
        if form.exec()==QDialog.Accepted:self.edit(form.saved,self.snapshot['can_edit'])
    def open(self):
        item=self.list.item(self.list.currentRow(),0)
        if item is None:return
        try:
            result=self.api.request(f'/processes/{self.pid}/diagrams/{item.data(Qt.UserRole)}')
            self.edit(result['document'],result['can_edit'])
        except (Error,OSError) as error:self.notice.setText(str(error))
    def edit(self,document,can_edit):
        if not (Path(__file__).resolve().parent/'vendor/drawio/editor/index.html').is_file():
            self.notice.setText('Éditeur local absent : reconstruire le paquet complet ou lancer scripts/prepare_drawio.py sur le poste de développement.');return
        dialog=DiagramEditor(self.api,self.pid,document,can_edit,self);dialog.exec();invalid=dialog.invalid_session
        dialog.deleteLater();self.reload()
        if invalid:
            host=self.parentWidget()
            while host is not None and not hasattr(host,'form_auth_error'):host=host.parentWidget()
            if host:QTimer.singleShot(0,lambda:host.form_auth_error(Error('Session expirée. Reconnectez-vous.',401)))
