import base64
import tempfile
from datetime import date,datetime,timedelta
from pathlib import Path
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QColor,QDesktopServices
from PySide6.QtWidgets import (QWidget,QMainWindow,QVBoxLayout,QHBoxLayout,QGridLayout,QScrollArea,QSplitter,QTabWidget,
    QListWidget,QListWidgetItem,QLineEdit,QTextEdit,QComboBox,QCheckBox,QDialog,QMessageBox,QFileDialog,QSizePolicy,QDialogButtonBox)
from core import Error
from version import APP_VERSION
from widgets import STYLE,label,button,panel,table,Login,TaskForm,Form,Gantt


def day(value):return date.fromisoformat(value).strftime('%d/%m/%Y')
def moment(value):return datetime.fromisoformat(value).astimezone().strftime('%d/%m %H:%M')
def late(t):return t['end']<str(date.today()) and t['status'] not in ('Terminée','Annulée')


class MainWindow(QMainWindow):
    def __init__(self,api,demo=False):
        super().__init__();self.api,self.demo=api,demo;self.cards=[];self.detail=None;self.pid=None;self.tid=None;self.mail_mode='simulation'
        self.temp=tempfile.TemporaryDirectory(prefix='tech-process-')
        self.setWindowTitle('Tech Process — Tech Systèmes');self.setMinimumSize(1120,700);self.resize(1536,960);self.setStyleSheet(STYLE)
        body=QWidget();base=QHBoxLayout(body);base.setContentsMargins(0,0,0,0);base.setSpacing(0);self.setCentralWidget(body)
        side=panel('side');side.setFixedWidth(230);s=QVBoxLayout(side);s.setContentsMargins(18,28,18,22);s.setSpacing(8)
        brand=label('TS   Tech Process');brand.setStyleSheet('font-size:18px;font-weight:700;color:white;');s.addWidget(brand)
        s.addWidget(label('TECH SYSTÈMES'));s.addSpacing(38);s.addWidget(label('ESPACE DE TRAVAIL'))
        self.nav_home=button('Accueil des espaces',self.action(self.home));self.nav_dash=button('Mon tableau de bord',self.action(self.dashboard))
        self.nav_admin=button('Administration',self.action(self.administration))
        for b in (self.nav_home,self.nav_dash,self.nav_admin):b.setObjectName('nav');b.setCheckable(True);s.addWidget(b)
        s.addStretch();s.addWidget(label('PROJETS & QUALITÉ'));s.addWidget(label('Un planning partagé.\nDes responsabilités claires.\nLes documents au bon endroit.',wrap=True));s.addSpacing(22)
        self.user_label=label('Session non connectée',wrap=True);s.addWidget(self.user_label)
        self.logout_button=button('Se déconnecter',self.action(self.logout));s.addWidget(self.logout_button)
        s.addSpacing(8);s.addWidget(label('VERSION PILOTE · ' + APP_VERSION));base.addWidget(side)
        right=QWidget();r=QVBoxLayout(right);r.setContentsMargins(0,0,0,0);r.setSpacing(0)
        top=panel('top');tr=QHBoxLayout(top);tr.setContentsMargins(28,16,28,16)
        tr.addWidget(label('Pilotage des projets et des processus','subtitle'));tr.addStretch()
        tr.addWidget(label('● Démonstration locale' if demo else '● Serveur interne','eyebrow'))
        self.login_button=button('Se connecter',self.action(self.login));tr.addWidget(self.login_button);r.addWidget(top)
        self.mail_banner=label('','note',True);r.addWidget(self.mail_banner)
        self.content=QVBoxLayout();self.content.setContentsMargins(28,22,28,22);r.addLayout(self.content,1);base.addWidget(right,1)
        self.statusBar().showMessage('Prêt · Les détails sont réservés aux personnes autorisées.')
        self.session();self.home()

    def action(self,fn,*args):
        def run(*_unused):
            try:fn(*args)
            except Error as e:
                QMessageBox.warning(self,'Tech Process',str(e))
                if e.status==401:self.session();self.home()
            except OSError as e:QMessageBox.warning(self,'Fichier indisponible',str(e))
        return run

    def session(self):
        u=self.api.user
        self.user_label.setText(u['name']+('\nAdministrateur' if u['admin'] else '\nSession active') if u else 'Session non connectée')
        self.login_button.setText(u['name'] if u else 'Se connecter');self.login_button.setEnabled(not bool(u))
        self.logout_button.setVisible(bool(u));self.nav_admin.setVisible(bool(u and u['admin']))

    def update_mail_banner(self,mode,provider='graph'):
        self.mail_provider=provider
        self.mail_mode='simulation' if self.demo else mode if mode in ('simulation','test','live','error') else 'error'
        self.mail_caption={
            'simulation':'Rappels en simulation · Aucun mail envoyé.',
            'test':'Rappels en mode test · Envois vers le destinataire de test uniquement.',
            'live':'Rappels actifs · Envois aux personnes affectées aux tâches.',
            'error':'Rappels mail indisponibles · Un administrateur doit vérifier la configuration.'
        }[self.mail_mode]
        if provider=='outlook' and self.mail_mode in ('test','live'):
            self.mail_caption+=' Via Outlook classique · Session Windows de l’agent requise.'
        self.mail_banner.setText('DONNÉES FICTIVES · Modifications conservées sur ce PC · Aucun mail envoyé.' if self.demo else self.mail_caption)
        self.statusBar().showMessage(('Démonstration locale · ' if self.demo else '')+self.mail_caption)

    def refresh_mail_status(self):
        if self.demo:self.update_mail_banner('simulation');return
        try:health=self.api.request('/health')
        except Error:self.update_mail_banner('error');return
        self.update_mail_banner(health.get('mail_mode','simulation'),health.get('mail_provider','graph'))

    def authenticated(self):
        if self.api.token:return True
        accepted=Login(self.api,self.demo,self).exec()==QDialog.Accepted;self.session();return accepted

    def login(self):
        if self.authenticated():self.home()

    def logout(self):
        try:self.api.logout()
        except Error:pass
        self.detail,self.pid,self.tid=None,None,None;self.session();self.home()

    def page(self,nav='home'):
        while self.content.count():
            item=self.content.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
        for b,key in [(self.nav_home,'home'),(self.nav_dash,'dash'),(self.nav_admin,'admin')]:b.setChecked(nav==key)
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0);layout.setSpacing(18);self.content.addWidget(page)
        return layout

    def heading(self,layout,eyebrow,title,subtitle,controls=()):
        row=QHBoxLayout();texts=QVBoxLayout();texts.setSpacing(5)
        texts.addWidget(label(eyebrow.upper(),'eyebrow'));texts.addWidget(label(title,'title'));texts.addWidget(label(subtitle,'subtitle',True));row.addLayout(texts,1)
        for w in controls:row.addWidget(w)
        layout.addLayout(row)

    def metrics(self,layout,values):
        row=QHBoxLayout();row.setSpacing(14)
        for value,caption,note in values:
            box=panel('metric');v=QVBoxLayout(box);v.setContentsMargins(17,12,17,12);v.setSpacing(2)
            h=QHBoxLayout();h.addWidget(label(value,'value'));h.addStretch();h.addWidget(label(caption,'subtitle'));v.addLayout(h);v.addWidget(label(note,'subtitle'));row.addWidget(box,1)
        layout.addLayout(row)

    def home(self):
        self.refresh_mail_status()
        self.cards=self.api.request('/cards');layout=self.page();controls=[button('Actualiser',self.action(self.home))]
        if self.api.user and self.api.user['admin']:controls.append(button('+ Créer un espace',self.action(self.new_process),True))
        self.heading(layout,'Vue d’ensemble','Vos espaces de travail','Découvrez les projets et processus de l’entreprise. Les détails sont protégés par vos droits d’accès.',controls)
        self.metrics(layout,[(len(self.cards),'espaces','Le catalogue de l’entreprise'),(sum(c['kind']=='Projet' for c in self.cards),'projets','Des objectifs et des échéances'),(sum(c['kind']!='Projet' for c in self.cards),'processus','Qualité et amélioration continue')])
        filters=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Rechercher un espace ou un coordinateur…')
        self.type_filter=QComboBox();self.type_filter.addItems(['Tous les types','Projet','Processus qualité','Sous-processus']);self.type_filter.setMinimumWidth(185)
        filters.addWidget(self.search,1);filters.addWidget(self.type_filter);layout.addLayout(filters)
        scroll=QScrollArea();scroll.setWidgetResizable(True);container=QWidget();self.grid=QGridLayout(container);self.grid.setContentsMargins(0,0,8,0);self.grid.setSpacing(18);self.grid.setAlignment(Qt.AlignTop)
        scroll.setWidget(container);layout.addWidget(scroll,1)
        self.search.textChanged.connect(self.render_cards);self.type_filter.currentTextChanged.connect(self.render_cards);self.render_cards()
        layout.addWidget(label('ACCÈS PROTÉGÉ · Une carte visible ne donne pas accès au planning ni aux documents.','subtitle'))

    def render_cards(self):
        while self.grid.count():
            item=self.grid.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
        self.card_buttons={};self.card_widgets={};query=self.search.text().strip().casefold();kind=self.type_filter.currentText()
        cards=[c for c in self.cards if (kind=='Tous les types' or c['kind']==kind) and query in (c['title']+' '+c['owner_name']+' '+c['description']).casefold()]
        for index,c in enumerate(cards):
            box=panel('card');box.setMinimumHeight(240);box.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);box.setCursor(Qt.PointingHandCursor)
            box.activated.connect(self.action(self.open_process,c['id']));self.card_widgets[c['id']]=box
            v=QVBoxLayout(box);v.setContentsMargins(21,18,21,18);v.setSpacing(12)
            h=QHBoxLayout();chip=label(c['kind'].upper(),'chip')
            if c['kind']=='Projet':chip.setStyleSheet('background:#fff1df;color:#a85d11;padding:4px 8px;border-radius:5px;font-size:10px;font-weight:700;')
            h.addWidget(chip);h.addStretch();h.addWidget(label('ACCÈS PROTÉGÉ','subtitle'));v.addLayout(h)
            v.addWidget(label(c['title'],'cardTitle',True));desc=label(c['description'],'subtitle',True);desc.setMaximumHeight(53);v.addWidget(desc);v.addStretch()
            v.addWidget(label('Coordinateur · '+c['owner_name'],'subtitle'));b=button('Ouvrir l’espace     →',self.action(self.open_process,c['id']));b.setObjectName('cardOpen');v.addWidget(b);self.card_buttons[c['id']]=b
            self.grid.addWidget(box,index//2,index%2)
        if not cards:self.grid.addWidget(label('Aucun espace ne correspond à votre recherche.','subtitle'),0,0)
        self.grid.setColumnStretch(0,1);self.grid.setColumnStretch(1,1)

    def open_process(self,pid):
        if not self.authenticated():return
        detail=self.api.request(f'/processes/{pid}');self.pid,self.detail=pid,detail
        tasks=detail['tasks'];p=detail['process']
        if self.tid not in {t['id'] for t in tasks}:self.tid=tasks[0]['id'] if tasks else None
        layout=self.page();controls=[button('← Accueil',self.action(self.home)),button('Actualiser',self.action(self.open_process,pid))]
        if detail['manager']:controls.append(button('+ Nouvelle tâche',self.action(self.edit_task,None),True))
        self.heading(layout,p['kind'],p['title'],p['description'],controls)
        self.metrics(layout,[(f"{sum(t['status']=='Terminée' for t in tasks)}/{len(tasks)}",'tâches terminées','Suivi de la réalisation'),
                             (sum(late(t) for t in tasks),'en retard','Échéance dépassée, hors annulation'),
                             (sum(t['required_doc'] and not t['doc_count'] and t['status']!='Annulée' for t in tasks),'documents attendus','Tâches sans justificatif requis')])
        tabs=QTabWidget();planning=QWidget();pl=QVBoxLayout(planning);pl.setContentsMargins(12,12,12,12)
        legend=QHBoxLayout();legend.addWidget(label('PLANNING GANTT','eyebrow'));legend.addStretch()
        for title,color in [('● En cours','#006a7b'),('● À faire','#426d95'),('● Terminée','#20948b'),('● Retard','#ce5860'),('! Document attendu','#c76d13')]:
            w=label(title);w.setStyleSheet(f'color:{color};font-size:11px;');legend.addWidget(w)
        pl.addLayout(legend);splitter=QSplitter(Qt.Horizontal)
        chart=QScrollArea();self.gantt=Gantt(tasks);chart.setWidget(self.gantt);splitter.addWidget(chart)
        docs_panel=QWidget();docs_panel.setMinimumWidth(270);dl=QVBoxLayout(docs_panel);dl.setContentsMargins(12,3,3,3);dl.setSpacing(8)
        self.task_title=label('','cardTitle',True);dl.addWidget(self.task_title)
        self.task_meta=label('','subtitle',True);dl.addWidget(self.task_meta)
        self.task_desc=label('','subtitle',True);self.task_desc.setMaximumHeight(36);dl.addWidget(self.task_desc)
        self.edit_button=button('Ouvrir la fiche de la tâche',self.action(self.edit_selected));dl.addWidget(self.edit_button)
        self.all_docs=QCheckBox('Tous les documents de cet espace');self.all_docs.toggled.connect(self.fill_documents);dl.addWidget(self.all_docs)
        self.doc_list=QListWidget();self.doc_list.setFixedHeight(115);self.doc_list.itemDoubleClicked.connect(self.action(self.open_document));dl.addWidget(self.doc_list)
        doc_actions=QHBoxLayout();self.upload_button=button('+ Ajouter',self.action(self.upload_document));self.doc_open=button('Ouvrir',self.action(self.open_document));doc_actions.addWidget(self.upload_button);doc_actions.addWidget(self.doc_open);dl.addLayout(doc_actions)
        self.doc_save=button('Enregistrer une copie…',self.action(self.save_document));dl.addWidget(self.doc_save)
        self.comment_button=button('Commentaires',self.action(self.show_comments));dl.addWidget(self.comment_button);dl.addStretch()
        doc_scroll=QScrollArea();doc_scroll.setWidgetResizable(True);doc_scroll.setMinimumWidth(290);doc_scroll.setMaximumWidth(380);doc_scroll.setWidget(docs_panel);splitter.addWidget(doc_scroll);splitter.setSizes([840,310])
        pl.addWidget(splitter,1);pl.addWidget(label('Cliquez sur une tâche pour ses documents. Double-cliquez pour sa fiche. Trait orange : aujourd’hui.','subtitle'))
        tabs.addTab(planning,'Planning et documents')
        team=QWidget();tl=QVBoxLayout(team);tl.setContentsMargins(18,18,18,18);tr=QHBoxLayout()
        tr.addWidget(label('Les droits sont propres à cet espace, y compris pour ses sous-processus.','subtitle',True),1)
        if detail['manager']:tr.addWidget(button('Gérer les membres',self.action(self.manage_members),True))
        tl.addLayout(tr);tl.addWidget(table(['Nom','Adresse mail','Rôle dans cet espace'],[(m['name'],m['email'],'Coordinateur' if m['id']==p['owner_id'] else 'Collaborateur') for m in detail['members']]),1)
        if p['parent_id']:tl.addWidget(button('Ouvrir l’espace parent',self.action(self.open_process,p['parent_id'])))
        for child in [c for c in self.cards if c['parent_id']==pid]:tl.addWidget(button('Sous-espace · '+child['title']+' →',self.action(self.open_process,child['id'])))
        tabs.addTab(team,f"Équipe et sous-espaces ({len(detail['members'])})")
        tabs.addTab(table(['Date','Auteur','Action'],[(moment(a['created']),a['author'],a['action']) for a in detail['audit']]),'Historique')
        layout.addWidget(tabs,1);self.gantt.selected.connect(self.select_task);self.gantt.edit.connect(lambda tid:self.action(self.edit_task,tid)());self.select_task(self.tid)
        self.statusBar().showMessage(('Démonstration locale · ' if self.demo else 'Connecté · Données enregistrées sur le service central · ')+self.mail_caption)

    def select_task(self,tid):
        self.tid=tid;self.gantt.active=tid;self.gantt.update();t=next((t for t in self.detail['tasks'] if t['id']==tid),None)
        self.edit_button.setEnabled(bool(t));self.comment_button.setEnabled(bool(t))
        self.upload_button.setEnabled(bool(t and (self.detail['manager'] or t['assignee']==self.api.user['id'])))
        if t:
            self.task_title.setText(t['title']);self.task_meta.setText(f"{t['assignee_name']}\n{day(t['start'])} → {day(t['end'])}\n{t['status']} · {t['progress']} %")
            self.task_desc.setText(t['description']);self.task_desc.setToolTip(t['description'])
            count=sum(c['tid']==tid for c in self.detail['comments']);self.comment_button.setText(f'Commentaires ({count})')
        else:
            self.task_title.setText('Documents de l’espace');self.task_meta.setText('Créez ou sélectionnez une tâche.');self.task_desc.clear();self.comment_button.setText('Commentaires')
        self.fill_documents()

    def fill_documents(self,*_args):
        self.doc_list.clear();docs=[d for d in self.detail['documents'] if self.all_docs.isChecked() or d['tid']==self.tid]
        for d in docs:
            size=f"{d['size']/1024:.0f} Ko" if d['size']>=1024 else f"{d['size']} octets"
            item=QListWidgetItem(d['name']+'\n'+size+' · '+d['author']);item.setData(Qt.UserRole,d['id']);item.setToolTip(d['task_title']);self.doc_list.addItem(item)
        if docs:self.doc_list.setCurrentRow(0)
        else:
            t=next((t for t in self.detail['tasks'] if t['id']==self.tid),None)
            item=QListWidgetItem('Document requis : à ajouter.' if t and t['required_doc'] else 'Aucun document associé.');item.setFlags(Qt.NoItemFlags);self.doc_list.addItem(item)
        self.doc_open.setEnabled(bool(docs));self.doc_save.setEnabled(bool(docs))

    def edit_selected(self):
        if self.tid:self.edit_task(self.tid)

    def edit_task(self,tid):
        task=next((t for t in self.detail['tasks'] if t['id']==tid),None) if tid else None
        form=TaskForm(self.api,self.detail,task,self)
        if form.exec()==QDialog.Accepted:self.tid=form.saved_id;self.open_process(self.pid)

    def selected_doc(self):
        item=self.doc_list.currentItem();return item.data(Qt.UserRole) if item else None

    def upload_document(self):
        if not self.tid:return
        file,_=QFileDialog.getOpenFileName(self,'Ajouter un document (10 Mo maximum)','','Documents (*.pdf *.png *.jpg *.jpeg *.gif *.webp *.txt *.csv *.docx *.xlsx *.pptx *.odt *.ods)')
        if not file:return
        path=Path(file)
        if path.stat().st_size>10*1024*1024:raise Error('Le document dépasse 10 Mo.')
        self.api.request(f'/tasks/{self.tid}/documents',{'name':path.name,'content':base64.b64encode(path.read_bytes()).decode()});self.open_process(self.pid)

    def open_document(self):
        did=self.selected_doc()
        if not did:return
        d=self.api.request(f'/documents/{did}');folder=Path(self.temp.name)/str(did);folder.mkdir(exist_ok=True);path=folder/d['name'];path.write_bytes(base64.b64decode(d['content']))
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):raise Error('Aucun lecteur associé. Utilisez « Enregistrer une copie ».')

    def save_document(self):
        did=self.selected_doc()
        if not did:return
        d=self.api.request(f'/documents/{did}');file,_=QFileDialog.getSaveFileName(self,'Enregistrer une copie',d['name'])
        if file:Path(file).write_bytes(base64.b64decode(d['content']));self.statusBar().showMessage('Copie enregistrée : '+file)

    def show_comments(self):
        if not self.tid:return
        d=QDialog(self);d.setWindowTitle('Commentaires de la tâche');d.setMinimumSize(530,450);v=QVBoxLayout(d);v.addWidget(label('Commentaires','title'))
        listing=QListWidget();comments=[c for c in self.detail['comments'] if c['tid']==self.tid]
        for c in comments:listing.addItem(f"{c['author_name']} · {moment(c['created'])}\n{c['body']}")
        if not comments:listing.addItem('Aucun commentaire pour cette tâche.')
        v.addWidget(listing,1);entry=QTextEdit();entry.setPlaceholderText('Votre commentaire…');entry.setMaximumHeight(90);v.addWidget(entry)
        row=QHBoxLayout();row.addStretch();row.addWidget(button('Fermer',d.reject))
        def publish():self.api.request(f'/tasks/{self.tid}/comments',{'body':entry.toPlainText()});d.accept()
        row.addWidget(button('Publier',self.action(publish),True));v.addLayout(row)
        if d.exec()==QDialog.Accepted:self.open_process(self.pid)

    def save_form(self,form,fn):
        def save():
            try:fn();form.accept()
            except Error as e:form.error.setText(str(e))
        form.save=save

    def new_process(self):
        d=Form('Créer un espace','La description apparaît sur une carte visible par tous : utilisez un texte non confidentiel.',self)
        title=QLineEdit();kind=QComboBox();kind.addItems(['Projet','Processus qualité','Sous-processus']);desc=QTextEdit();desc.setMaximumHeight(100)
        owner=QComboBox()
        for u in self.api.request('/users'):owner.addItem(u['name'],u['id'])
        parent=QComboBox();parent.addItem('Aucun — espace autonome',None)
        for c in self.cards:parent.addItem(c['title'],c['id'])
        for name,w in [('Nom',title),('Type',kind),('Description publique',desc),('Coordinateur',owner),('Rattachement',parent)]:d.form.addRow(name,w)
        def save():d.saved_id=self.api.request('/processes',dict(title=title.text(),kind=kind.currentText(),description=desc.toPlainText(),owner_id=owner.currentData(),parent_id=parent.currentData()))['id']
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:self.cards=self.api.request('/cards');self.tid=None;self.open_process(d.saved_id)

    def manage_members(self):
        d=Form('Gérer les membres','Les membres consultent cet espace et mettent à jour leurs propres tâches. Le coordinateur organise le planning.',self)
        people=QListWidget();people.setMinimumHeight(250);current={m['id'] for m in self.detail['members']};owner=self.detail['process']['owner_id']
        for u in self.api.request('/users'):
            item=QListWidgetItem(u['name']+(' · coordinateur' if u['id']==owner else ''));item.setData(Qt.UserRole,u['id']);item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Checked if u['id'] in current else Qt.Unchecked)
            if u['id']==owner:item.setFlags(item.flags()&~Qt.ItemIsEnabled)
            people.addItem(item)
        d.form.addRow(people)
        def save():self.api.request(f'/processes/{self.pid}/members',{'ids':[people.item(i).data(Qt.UserRole) for i in range(people.count()) if people.item(i).checkState()==Qt.Checked]})
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:self.open_process(self.pid)

    def dashboard(self):
        if not self.authenticated():return
        data=self.api.request('/dashboard');tasks=data['tasks'];active=[t for t in tasks if t['status'] not in ('Terminée','Annulée')];layout=self.page('dash')
        self.heading(layout,'Mon activité','Bonjour, '+data['user']['name'].split()[0],'Les tâches qui vous sont affectées, dans vos espaces autorisés.',[button('Actualiser',self.action(self.dashboard))])
        self.metrics(layout,[(len(active),'tâches actives','Tous vos espaces confondus'),(sum(late(t) for t in active),'en retard','À traiter en priorité'),(sum(str(date.today())<=t['end']<=str(date.today()+timedelta(days=7)) for t in active),'à 7 jours','Vos prochaines échéances')])
        tabs=QTabWidget()
        for caption,group in [('À réaliser',active),('Terminées / annulées',[t for t in tasks if t not in active])]:
            w=table(['Tâche','Espace','Échéance','Statut','Avancement'],[(t['title'],t['process_title'],day(t['end']),t['status']+(' · retard' if late(t) else ''),f"{t['progress']} %") for t in group])
            for i,t in enumerate(group):
                w.item(i,0).setData(Qt.UserRole,(t['pid'],t['id']))
                if late(t):w.item(i,3).setForeground(QColor('#bf4556'))
            w.cellDoubleClicked.connect(lambda row,col,widget=w:self.action(self.open_dashboard_task,widget,row)());tabs.addTab(w,f'{caption} ({len(group)})')
        layout.addWidget(tabs,1);layout.addWidget(label('Double-cliquez sur une ligne pour ouvrir sa tâche dans le planning.','subtitle'))

    def open_dashboard_task(self,widget,row):
        pid,self.tid=widget.item(row,0).data(Qt.UserRole);self.open_process(pid)

    def administration(self):
        if not self.authenticated():return
        self.refresh_mail_status();data=self.api.request('/admin');layout=self.page('admin')
        mail=data.get('mail',{});deliveries=data.get('deliveries',[]);simulations=data.get('reminders',[])
        self.update_mail_banner(mail.get('mode',self.mail_mode),mail.get('provider','graph'))
        self.heading(layout,'Administration','Comptes et suivi de l’application','L’administrateur peut accéder à tous les espaces. Les actions sont journalisées.',[button('Actualiser',self.action(self.administration)),button('+ Créer un compte',self.action(self.new_user),True)])
        self.metrics(layout,[(len(data['users']),'comptes','Utilisateurs de cette installation'),(len(self.cards),'espaces','Projets et processus'),(len(deliveries),'livraisons affichées','200 dernières au maximum')])
        tabs=QTabWidget();accounts=QWidget();al=QVBoxLayout(accounts);al.setContentsMargins(16,16,16,16);ar=QHBoxLayout()
        ar.addWidget(label('Renseignez les adresses professionnelles pour les rappels de tâches.','subtitle',True),1)
        ar.addWidget(button('Modifier une adresse mail',self.action(self.edit_user_email,data['users'])));al.addLayout(ar)
        al.addWidget(table(['Nom','Identifiant','Adresse mail','Rôle global'],[(u['name'],u['username'],u['email'],'Administrateur' if u['admin'] else 'Utilisateur') for u in data['users']]),1);tabs.addTab(accounts,'Comptes')
        reminder=QWidget();rl=QVBoxLayout(reminder);rl.setContentsMargins(16,16,16,16);row=QHBoxLayout()
        schedule='\nVérification chaque minute : avant l’échéance, le jour même, puis une relance par jour de retard.'
        if mail.get('hour') is not None:
            hour=f"{mail['hour']:02d}:00" if isinstance(mail['hour'],int) else str(mail['hour'])
            schedule+='\nEnvois à partir de '+hour+' (heure locale du serveur).'
        row.addWidget(label(self.mail_caption+schedule,'subtitle',True),1)
        row.addWidget(button('Vérifier les rappels maintenant',self.action(self.simulate),True));rl.addLayout(row)
        if not self.demo:
            rl.addWidget(label('Expéditeur : '+(mail.get('sender') or 'Non configuré')+'\nDestinataire de test : '+(mail.get('test_recipient') or 'Non configuré'),'subtitle',True))
            if mail.get('provider')=='outlook':
                seen=moment(mail['agent_last_seen']) if mail.get('agent_last_seen') else 'Aucune connexion depuis le démarrage du serveur'
                rl.addWidget(label('Agent Outlook · Dernier contact : '+seen,'subtitle',True))
            if mail.get('error'):rl.addWidget(label('Configuration mail : '+str(mail['error']),'error',True))
            elif self.mail_mode in ('test','live') and not mail.get('ready',False):
                rl.addWidget(label('Configuration mail non prête. Vérifiez la configuration sur le serveur.','error',True))
        dt=table(['Date','Destinataire','Objet','État','Tentatives','Dernière erreur'],[(moment(d['created']),d['recipient'],d['subject'],d['status'],d.get('attempts',0),d.get('error') or '') for d in deliveries])
        for i,d in enumerate(deliveries):dt.item(i,2).setToolTip(d.get('body',''))
        rl.addWidget(dt,1)
        delivery_note='En simulation, la vérification crée uniquement des entrées dans l’historique des simulations. Aucun mail envoyé.' if self.mail_mode=='simulation' else 'La vérification ajoute les rappels à la file. « Remis à Outlook » ou « Accepté par Microsoft » confirme la prise en charge, pas la réception dans la boîte mail.'
        rl.addWidget(label(delivery_note,'subtitle',True))
        tabs.addTab(reminder,'Rappels et livraisons')
        history=QWidget();hl=QVBoxLayout(history);hl.setContentsMargins(16,16,16,16)
        hl.addWidget(label('Historique des simulations · Ces entrées ne correspondent pas à des mails envoyés.','subtitle',True))
        rt=table(['Date','Destinataire','Objet','État'],[(moment(r['created']),r['recipient'],r['subject'],r['status']) for r in simulations])
        for i,r in enumerate(simulations):rt.item(i,2).setToolTip(r['body'])
        hl.addWidget(rt,1);tabs.addTab(history,'Simulations historiques')
        tabs.addTab(table(['Date','Auteur','Action'],[(moment(a['created']),a['author'],a['action']) for a in data['audit']]),'Journal des actions');layout.addWidget(tabs,1)
        layout.addWidget(label('La configuration Microsoft 365 ou Outlook et l’activation des envois se font sur la machine serveur avec l’outil en ligne de commande.','subtitle',True))

    def edit_user_email(self,users):
        if not self.api.user or not self.api.user['admin']:raise Error('Accès réservé aux administrateurs.',403)
        if not users:raise Error('Aucun compte à modifier.')
        d=Form('Modifier une adresse mail','Adresse professionnelle utilisée pour les rappels de tâches.',self)
        account=QComboBox();email=QLineEdit();email.setPlaceholderText('prenom.nom@entreprise.fr')
        for user in users:account.addItem(user['name']+' · '+user['username'],user['id'])
        by_id={user['id']:user for user in users}
        def select(*_args):email.setText(by_id[account.currentData()]['email'])
        account.currentIndexChanged.connect(select);select()
        d.form.addRow('Compte',account);d.form.addRow('Adresse mail',email)
        def save():self.api.request(f'/users/{account.currentData()}/email',{'email':email.text().strip()})
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:self.administration()

    def new_user(self):
        d=Form('Créer un compte','Compte personnel propre à cette version ; connexion Microsoft 365 non activée.',self)
        name,username,email,password=QLineEdit(),QLineEdit(),QLineEdit(),QLineEdit();password.setEchoMode(QLineEdit.Password);password.setPlaceholderText('12 caractères minimum')
        admin=QCheckBox('Administrateur — accès à tous les espaces')
        for title,w in [('Nom complet',name),('Identifiant',username),('Adresse mail',email),('Mot de passe',password),('Rôle',admin)]:d.form.addRow(title,w)
        def save():self.api.request('/users',dict(name=name.text(),username=username.text(),email=email.text(),password=password.text(),admin=admin.isChecked()));password.clear()
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:self.administration()

    def simulate(self):
        r=self.api.request('/reminders',{});self.administration()
        mode='simulation' if self.demo else r.get('mode',self.mail_mode)
        suffix='rappel(s) simulé(s). Aucun mail envoyé.' if mode=='simulation' else 'rappel(s) ajouté(s) à la file. Le service traitera les envois.'
        self.statusBar().showMessage(f"Vérification terminée : {r['count']} nouveau(x) {suffix}")

    def closeEvent(self,event):
        try:self.api.logout()
        except Error:pass
        try:self.temp.cleanup()
        except OSError:pass
        event.accept()

