import base64
import tempfile
from datetime import date,datetime,timedelta
from pathlib import Path
from PySide6.QtCore import Qt,QUrl,QTimer
from PySide6.QtGui import QColor,QDesktopServices
from PySide6.QtWidgets import (QWidget,QMainWindow,QVBoxLayout,QHBoxLayout,QGridLayout,QScrollArea,QSplitter,QTabWidget,
    QListWidget,QListWidgetItem,QLineEdit,QTextEdit,QComboBox,QCheckBox,QDialog,QMessageBox,QFileDialog,QSizePolicy,QDialogButtonBox,QHeaderView,QTableWidget,QTableWidgetItem)
from core import Error
from version import APP_VERSION
from widgets import STYLE,label,button,panel,table,Login,TaskForm,Form,PasswordField,PasswordChange
from calendar_view import CalendarPlanner,month_bounds
from space_fields import space_caption,space_kind_label,PROCESS_FAMILIES
from space_cards import SpaceCard
from subspace_cards import SubspaceCards
from project_tools import FEATURES, is_client_project, project_document_path
import modeling_web # Enregistre le schéma privé avant QApplication.


def day(value):return date.fromisoformat(value).strftime('%d/%m/%Y')
def moment(value):return datetime.fromisoformat(value).astimezone().strftime('%d/%m %H:%M')
def late(t):return t['end']<str(date.today()) and t['status'] not in ('Terminée','Annulée')


class MainWindow(QMainWindow):
    def __init__(self,api,demo=False):
        super().__init__();self.api,self.demo=api,demo;self.cards=[];self.detail=None;self.pid=None;self.tid=None;self.mail_mode='simulation'
        self._view=None;self._history=[];self._states={};self._restoring=False;self._generation=0;self._tabs=None;self._process_archives={};self._closed=False
        self.server_features={'account_management','archives','quality_registry','space_details','client_planning_details','branding','registry_task_links','document_verifier','modeling','home_families','space_creation','global_quality_registry','shared_space_read','task_mail_options','account_functions','automatic_effect_date',*FEATURES} if demo else set()
        self.quality_panel=None
        self.document_register_panel=None
        self.modeling_panel=None
        self.admin_space_filter=None
        self.client_export_options={}
        self.temp=tempfile.TemporaryDirectory(prefix='tech-process-')
        self.setWindowTitle('Tech Process — Démo Pilotage des affaires' if demo else 'Tech Process — Tech Systèmes');self.setMinimumSize(1120,700);self.resize(1536,960);self.setStyleSheet(STYLE)
        body=QWidget();base=QHBoxLayout(body);base.setContentsMargins(0,0,0,0);base.setSpacing(0);self.setCentralWidget(body)
        side=panel('side');side.setFixedWidth(230);s=QVBoxLayout(side);s.setContentsMargins(18,28,18,22);s.setSpacing(8)
        brand=label('TS   Tech Process');brand.setStyleSheet('font-size:18px;font-weight:700;color:white;');s.addWidget(brand)
        s.addWidget(label('TECH SYSTÈMES'));s.addSpacing(38);s.addWidget(label('ESPACE DE TRAVAIL'))
        self.nav_home=button('Accueil des espaces',self.action(self.home));self.nav_dash=button('Mon tableau de bord',self.action(self.dashboard))
        self.nav_admin=button('Administration',self.action(self.administration))
        self.nav_modeling=button('Modélisation',self.action(self.modeling))
        self.nav_quality=button('Registre qualité',self.action(self.quality_registry))
        for b in (self.nav_home,self.nav_dash,self.nav_admin,self.nav_modeling,self.nav_quality):b.setObjectName('nav');b.setCheckable(True);s.addWidget(b)
        s.addStretch();s.addWidget(label('PROJETS & QUALITÉ'));s.addWidget(label('Un planning partagé.\nDes responsabilités claires.\nLes documents au bon endroit.',wrap=True));s.addSpacing(22)
        self.user_label=label('Session non connectée',wrap=True);s.addWidget(self.user_label)
        self.logout_button=button('Se déconnecter',self.action(self.logout));s.addWidget(self.logout_button)
        self.password_button=button('Mon mot de passe',self.action(self.change_password));s.addWidget(self.password_button)
        s.addSpacing(8);s.addWidget(label('DÉMO · BASE 0.2.92' if demo else 'VERSION PILOTE · ' + APP_VERSION));base.addWidget(side)
        right=QWidget();r=QVBoxLayout(right);r.setContentsMargins(0,0,0,0);r.setSpacing(0)
        top=panel('top');tr=QHBoxLayout(top);tr.setContentsMargins(28,16,28,16)
        self.back_button=button('← Retour',self.action(self.go_back));self.back_button.setEnabled(False);tr.addWidget(self.back_button)
        tr.addWidget(label('Pilotage des projets et des processus','subtitle'));tr.addStretch()
        tr.addWidget(label('● Démonstration locale' if demo else '● Serveur interne','eyebrow'))
        self.login_button=button('Se connecter',self.action(self.login));tr.addWidget(self.login_button);r.addWidget(top)
        self.mail_banner=label('','note',True);r.addWidget(self.mail_banner)
        self.mail_banner.hide()
        self.content=QVBoxLayout();self.content.setContentsMargins(28,22,28,22);r.addLayout(self.content,1);base.addWidget(right,1)
        self.statusBar().showMessage('Prêt · Les détails sont réservés aux personnes autorisées.')
        self.session();self.home()

    def action(self,fn,*args):
        def run(*_unused):
            try:fn(*args)
            except Error as e:
                QMessageBox.warning(self,'Tech Process',str(e))
                if e.status==401:
                    self.api.token,self.api.user='',None;self.reset_navigation();self.session();self.home()
                elif e.status==428:self.change_password(required=True)
            except OSError as e:QMessageBox.warning(self,'Fichier indisponible',str(e))
        return run

    def session(self):
        u=self.api.user
        self.user_label.setText(u['name']+('\nAdministrateur' if u['admin'] else '\nSession active') if u else 'Session non connectée')
        self.login_button.setText(u['name'] if u else 'Se connecter');self.login_button.setEnabled(not bool(u))
        self.logout_button.setVisible(bool(u));self.nav_admin.setVisible(bool(u and u['admin']))
        self.password_button.setVisible(bool(u and 'account_management' in self.server_features))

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
        self.server_features=set(health.get('features',[]));self.password_button.setVisible(bool(self.api.user and 'account_management' in self.server_features))
        self.update_mail_banner(health.get('mail_mode','simulation'),health.get('mail_provider','graph'))

    def authenticated(self):
        if self.api.token:
            if self.api.user.get('must_change_password'):return self.change_password(required=True)
            return True
        accepted=Login(self.api,self.demo,self).exec()==QDialog.Accepted;self.session();return accepted

    def login(self):
        if self.authenticated():self.home()

    def logout(self):
        try:self.api.logout()
        except Error:pass
        self.detail,self.pid,self.tid=None,None,None;self.reset_navigation();self.session();self.home()

    def change_password(self,required=False):
        if not self.api.token:return self.authenticated()
        result=PasswordChange(self.api,required,self).exec()==QDialog.Accepted
        if required and not result:
            self.logout()
        else:self.session()
        return result

    def form_auth_error(self,error):
        if self._closed:return
        if error.status==401:
            self.api.token,self.api.user='',None;self.reset_navigation();self.session();self.home()
            self.statusBar().showMessage('Session fermée. Reconnectez-vous pour continuer.')
        elif error.status==428:self.change_password(required=True)

    def reset_navigation(self):
        self.client_export_options.clear()
        self._view=None;self._history.clear();self._states.clear();self._process_archives.clear();self._tabs=None
        self.detail,self.pid,self.tid=None,None,None
        self.back_button.setEnabled(False)

    def remember_view(self):
        if self._view is None:return
        state={}
        if self._view[0]=='home':
            state=dict(search=self.search.text(),kind=self.type_filter.currentText(),family=self.family_filter.currentData(),scroll=self.home_scroll.verticalScrollBar().value())
        elif self._view[0]=='process':
            state=dict(calendar=self.gantt.get_state(),tid=self.tid,all_docs=self.all_docs.isChecked(),archives=self.include_archives.isChecked(),splitter=self.process_splitter.sizes(),planning_scroll=self.planning_scroll.verticalScrollBar().value())
            if self.document_register_panel is not None:state['register']=self.document_register_panel.get_state()
        elif self._view[0]=='quality' and self.quality_panel is not None:
            state['quality']=self.quality_panel.get_state()
        elif self._view[0]=='admin' and self.admin_space_filter is not None:
            state={'space_filter':self.admin_space_filter.currentData()}
        elif self._view[0]=='modeling' and self.modeling_panel is not None:
            state={'pid':self.modeling_panel.pid}
        if self._tabs is not None:
            state['tab']=self._tabs.currentIndex();state['tables']=[]
            for widget in self._tabs.findChildren(QTableWidget):
                row=widget.currentRow();item=widget.item(row,0) if row>=0 else None
                state['tables'].append(dict(row=row,key=item.data(Qt.UserRole) if item else None,v=widget.verticalScrollBar().value(),h=widget.horizontalScrollBar().value()))
        self._states[self._view]=state

    def enter_view(self,key):
        self.remember_view()
        if self._view is not None and self._view!=key and not self._restoring:
            self._history.append(self._view);self._history=self._history[-50:]
        self._view=key;self._generation+=1
        self.back_button.setEnabled(bool(self._history))
        return self._states.get(key,{})

    def restore_tab(self,tabs,state):
        self._tabs=tabs;tabs.setCurrentIndex(min(state.get('tab',0),max(0,tabs.count()-1)))
        generation=self._generation
        def restore():
            if generation!=self._generation:return
            for widget,saved in zip(tabs.findChildren(QTableWidget),state.get('tables',[])):
                row=saved.get('row',-1)
                if saved.get('key') is not None:
                    row=next((i for i in range(widget.rowCount()) if widget.item(i,0).data(Qt.UserRole)==saved['key']),-1)
                if 0<=row<widget.rowCount():widget.setCurrentCell(row,0)
                widget.verticalScrollBar().setValue(saved.get('v',0));widget.horizontalScrollBar().setValue(saved.get('h',0))
        QTimer.singleShot(0,restore)

    def go_back(self):
        self.remember_view()
        while self._history:
            target=self._history.pop();self._restoring=True
            try:
                {'home':self.home,'dashboard':self.dashboard,'admin':self.administration,'modeling':self.modeling,'quality':self.quality_registry}.get(target[0],lambda:self.open_process(target[1]))()
                return
            except Error as exc:
                if exc.status not in (403,404):raise
            finally:self._restoring=False;self.back_button.setEnabled(bool(self._history))
        self._restoring=True
        try:self.home()
        finally:self._restoring=False

    def page(self,nav='home'):
        self._tabs=None
        self.quality_panel=None
        self.document_register_panel=None
        self.modeling_panel=None
        self.admin_space_filter=None
        while self.content.count():
            item=self.content.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
        for b,key in [(self.nav_home,'home'),(self.nav_dash,'dash'),(self.nav_admin,'admin'),(self.nav_modeling,'modeling'),(self.nav_quality,'quality')]:b.setChecked(nav==key)
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0);layout.setSpacing(18);self.content.addWidget(page)
        return layout

    def heading(self,layout,eyebrow,title,subtitle,controls=()):
        row=QHBoxLayout()
        texts=QVBoxLayout()
        texts.setSpacing(5)
        texts.addWidget(label(eyebrow.upper(),'eyebrow'))
        texts.addWidget(label(title,'title',True))
        if subtitle:
            texts.addWidget(label(subtitle,'subtitle',True))
        row.addLayout(texts,1)
        for w in controls:
            row.addWidget(w)
        layout.addLayout(row)

    def metrics(self,layout,values):
        counters=[]
        row=QHBoxLayout();row.setSpacing(14)
        for value,caption,note in values:
            box=panel('metric');v=QVBoxLayout(box);v.setContentsMargins(17,12,17,12);v.setSpacing(2)
            h=QHBoxLayout();counter=label(value,'value');counters.append(counter);h.addWidget(counter);h.addStretch();h.addWidget(label(caption,'subtitle'));v.addLayout(h);v.addWidget(label(note,'subtitle'));row.addWidget(box,1)
        layout.addLayout(row)
        return counters

    def modeling(self):
        if not self.authenticated():return
        state=self.enter_view(('modeling',));layout=self.page('modeling')
        self.heading(layout,'MODÉLISATION','Identification des diagrammes','Choisissez un espace pour consulter ou créer ses diagrammes selon vos droits.')
        if 'modeling' not in self.server_features:
            layout.addWidget(label('Mettez à jour le serveur central pour activer l’identification des diagrammes.','note',True));return
        from modeling_ui import ModelingPanel
        self.modeling_panel=ModelingPanel(self.api,parent=self.centralWidget());layout.addWidget(self.modeling_panel,1)
        pid=state.get('pid');index=self.modeling_panel.spaces.findData(pid)
        if index>0:self.modeling_panel.spaces.setCurrentIndex(index)

    def quality_registry(self):
        if not self.authenticated():return
        self.refresh_mail_status()
        state=self.enter_view(('quality',));layout=self.page('quality')
        self.heading(layout,'QUALITÉ','Registre qualité','Registre commun à l’entreprise · Consultation et modification ouvertes aux utilisateurs connectés.')
        if 'global_quality_registry' not in self.server_features:
            layout.addWidget(label('Mettez à jour le serveur central pour accéder au registre qualité commun.','note',True));return
        from quality_ui import QualityPanel
        self.quality_panel=QualityPanel(self.api,None,self)
        if state.get('quality'):self.quality_panel.restore_state(state['quality'])
        layout.addWidget(self.quality_panel,1)

    def home(self):
        self.refresh_mail_status()
        cards=self.api.request('/cards');state=self.enter_view(('home',));self.cards=cards
        layout=self.page();controls=[button('Actualiser',self.action(self.home))]
        if self.api.user and (self.api.user['admin'] or 'space_creation' in self.server_features):controls.append(button('+ Créer un espace',self.action(self.new_process),True))
        self.heading(layout,'Vue d’ensemble','Vos espaces de travail','Découvrez les projets et processus de l’entreprise. Connectez-vous pour consulter leurs détails.',controls)
        home_cards=[c for c in self.cards if c['kind']!='Sous-processus']
        self.metrics(layout,[(len(home_cards),'espaces','Le catalogue de l’entreprise'),(sum(c['kind']=='Projet' for c in home_cards),'projets','Des objectifs et des échéances'),(sum(c['kind']!='Projet' for c in home_cards),'processus','Qualité et amélioration continue')])
        filters=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText('Rechercher un espace ou un coordinateur…')
        self.type_filter=QComboBox();self.type_filter.addItems(['Tous les types','Projet','Processus'])
        self.type_filter.setAccessibleName('Type d’espace');self.type_filter.setMinimumWidth(155)
        self.family_filter=QComboBox();self.family_filter.addItem('Toutes les familles','')
        self.family_filter.setAccessibleName('Famille de processus');self.family_filter.setMinimumWidth(185)
        for family in PROCESS_FAMILIES:self.family_filter.addItem(family,family)
        self.search.setText(state.get('search',''))
        kind=state.get('kind','Tous les types')
        if kind in ('Processus qualité','Sous-processus'):kind='Processus'
        self.type_filter.setCurrentText(kind)
        if kind=='Processus':self.family_filter.setCurrentIndex(max(0,self.family_filter.findData(state.get('family',''))))
        self.family_filter.setEnabled(kind!='Projet' and 'home_families' in self.server_features)
        self.family_filter.setToolTip('Filtrer les processus par famille. Les sous-processus s’ouvrent depuis leur parent.' if 'home_families' in self.server_features else 'Mettez à jour le serveur pour activer le filtre des familles de processus.')
        filters.addWidget(self.search,1);filters.addWidget(self.type_filter);filters.addWidget(self.family_filter);layout.addLayout(filters)
        scroll=QScrollArea();scroll.setWidgetResizable(True);container=QWidget()
        self.home_sections_layout=QVBoxLayout(container);self.home_sections_layout.setContentsMargins(0,0,8,0)
        self.home_sections_layout.setSpacing(18);self.home_sections_layout.setAlignment(Qt.AlignTop)
        scroll.setWidget(container);layout.addWidget(scroll,1);self.home_scroll=scroll
        self.search.textChanged.connect(self.render_cards)
        self.type_filter.currentTextChanged.connect(self.home_type_changed)
        self.family_filter.currentIndexChanged.connect(self.home_family_changed);self.render_cards()
        generation=self._generation
        QTimer.singleShot(0,lambda:scroll.verticalScrollBar().setValue(state.get('scroll',0)) if generation==self._generation else None)
        layout.addWidget(label('ACCÈS PROTÉGÉ · Une carte visible ne donne pas accès au planning ni aux documents.','subtitle'))

    def home_type_changed(self,*_):
        kind=self.type_filter.currentText()
        if kind!='Processus':
            self.family_filter.blockSignals(True);self.family_filter.setCurrentIndex(0);self.family_filter.blockSignals(False)
        self.family_filter.setEnabled(kind!='Projet' and 'home_families' in self.server_features)
        self.render_cards()

    def home_family_changed(self,*_):
        if self.family_filter.currentData() and self.type_filter.currentText()=='Tous les types':
            self.type_filter.blockSignals(True);self.type_filter.setCurrentText('Processus');self.type_filter.blockSignals(False)
        self.render_cards()

    def render_cards(self,*_):
        while self.home_sections_layout.count():
            item=self.home_sections_layout.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
        self.card_buttons={};self.card_widgets={};self.home_sections={};self.home_grids={}
        query=self.search.text().strip().casefold();kind=self.type_filter.currentText();family=self.family_filter.currentData() or ''
        cards=[c for c in self.cards if c['kind']!='Sous-processus' and not c.get('archived') and
            (kind=='Tous les types' or (c['kind']=='Projet')==(kind=='Projet')) and
            (not family or c.get('process_family')==family) and
            query in (c['title']+' '+c['owner_name']+' '+c['description']).casefold()]
        if not cards:
            self.home_sections_layout.addWidget(label('Aucun espace ne correspond à votre recherche.','subtitle'));return
        for group,title in [('Projet','Projets'),('Processus','Processus')]:
            if kind!='Tous les types' and kind!=group:continue
            members=[c for c in cards if (c['kind']=='Projet')==(group=='Projet')]
            if not members and (query or family):continue
            section=panel();self.home_sections[group]=section
            content=QVBoxLayout(section);content.setContentsMargins(14,14,14,14);content.setSpacing(12)
            heading=QHBoxLayout();heading.addWidget(label(title,'homeSectionTitle'));heading.addStretch()
            heading.addWidget(label(str(len(members))+' espace'+('s' if len(members)!=1 else ''),'subtitle'));content.addLayout(heading)
            grid=QGridLayout();grid.setContentsMargins(0,0,0,0);grid.setSpacing(12);self.home_grids[group]=grid
            for column in range(4):grid.setColumnStretch(column,1)
            for index,card in enumerate(members):
                box=SpaceCard(card,self.action(self.open_process,card['id']),section)
                self.card_widgets[card['id']]=box;self.card_buttons[card['id']]=box.open_button
                grid.addWidget(box,index//4,index%4)
            if not members:grid.addWidget(label('Aucun espace dans cette section.','subtitle'),0,0,1,4)
            content.addLayout(grid);self.home_sections_layout.addWidget(section)

    def open_process(self,pid,focus_tid=None):
        if not self.authenticated():return
        archive=self.include_archives.isChecked() if self._view==('process',pid) else self._states.get(('process',pid),{}).get('archives',self._process_archives.get(pid,False))
        archive=archive or any(c['id']==pid and c.get('archived') for c in self.cards)
        archive=bool(archive and 'archives' in self.server_features)
        detail=self.api.request(f'/processes/{pid}'+('?archived=1' if archive else ''));state=self.enter_view(('process',pid));self.pid,self.detail=pid,detail
        self.tid=focus_tid if focus_tid is not None else state.get('tid',self.tid)
        tasks=detail['tasks'];p=detail['process']
        if self.tid not in {t['id'] for t in tasks}:self.tid=tasks[0]['id'] if tasks else None
        layout=self.page()
        controls=[
            button('← Accueil',self.action(self.home)),
            button('Actualiser',self.action(self.open_process,pid))
        ]
        if detail.get('can_manage',detail['manager']) and 'archives' in self.server_features:
            if not p.get('archived'):
                controls.append(button('Modifier l’espace',self.action(self.edit_process)))
            controls.append(button('Restaurer l’espace' if p.get('archived') else 'Archiver l’espace',self.action(self.archive_process,not bool(p.get('archived')))))
            controls.append(button('Supprimer l’espace',self.action(self.delete_process)))
        self.heading(layout,space_kind_label(p['kind']),p['title'],'',controls)
        self.process_metrics=self.metrics(layout,[(f"{sum(t['status']=='Terminée' for t in tasks)}/{len(tasks)}",'tâches terminées','Suivi de la réalisation'),
                             (sum(late(t) for t in tasks),'en retard','Échéance dépassée, hors annulation'),
                             (sum(t['required_doc'] and not t.get('available_doc_count',t['doc_count']) and t['status']!='Annulée' for t in tasks),'documents attendus','Tâches sans justificatif requis')])
        tabs=QTabWidget();planning_page=QWidget();planning_page_layout=QVBoxLayout(planning_page);planning_page_layout.setContentsMargins(0,0,0,0)
        planning=QWidget();pl=QVBoxLayout(planning);pl.setContentsMargins(12,12,12,12)
        actions=QHBoxLayout()
        self.include_archives=QCheckBox('Inclure les tâches archivées')
        self.include_archives.setChecked(bool(archive))
        self.include_archives.setEnabled('archives' in self.server_features)
        actions.addWidget(self.include_archives)
        actions.setContentsMargins(12,12,12,0);planning_page_layout.addLayout(actions)
        if p.get('archived'):pl.addWidget(label('ESPACE ARCHIVÉ · Consultation de l’historique et des documents en lecture seule.','note',True))
        client_project = p['kind'] == 'Projet' and p.get('project_type') == 'Client'
        self.gantt=CalendarPlanner(tasks, weekly_only=client_project)

        planning_header=QHBoxLayout()
        planning_header.addWidget(label('PLANNING GANTT','eyebrow'))
        planning_header.addWidget(self.gantt.filters_bar)

        self.export_pdf_button=button('Exporter en PDF',self.action(self.export_planning_pdf))
        planning_header.addWidget(self.export_pdf_button)
        if (client_project and detail['manager'] and not detail.get('planning_baseline')
                and any(not task.get('archived') and task['status'] != 'Annulée' for task in tasks)
                and 'client_planning_details' in self.server_features):
            planning_header.addWidget(button('Figer le planning initial', self.action(self.freeze_planning)))
        planning_header.addStretch(1)
        planning_header.setContentsMargins(0,0,0,0)
        actions.addLayout(planning_header,1)
        if detail['manager']:
            actions.addWidget(button('+ Nouvelle tâche',self.action(self.edit_task,None),True))
        legend=QHBoxLayout()
        legend.addStretch()
        for title,color in [
            ('● En cours','#006a7b'),
            ('● À faire','#426d95'),
            ('● Terminée','#20948b'),
            ('● Retard','#ce5860'),
            ('! Document attendu','#c76d13')
        ]:
            w=label(title)
            w.setStyleSheet(f'color:{color};font-size:11px;')
            legend.addWidget(w)

        pl.addLayout(legend)
        splitter=QSplitter(Qt.Horizontal)
        splitter.addWidget(self.gantt)
        self.process_splitter=splitter
        docs_panel=QWidget();docs_panel.setMinimumWidth(270);dl=QVBoxLayout(docs_panel);dl.setContentsMargins(12,3,3,3);dl.setSpacing(8)
        self.task_title=label('','cardTitle',True);dl.addWidget(self.task_title)
        self.task_meta=label('','subtitle',True);dl.addWidget(self.task_meta)
        self.task_desc=label('','subtitle',True);self.task_desc.setMaximumHeight(36);dl.addWidget(self.task_desc)
        self.edit_button=button('Ouvrir la fiche de la tâche',self.action(self.edit_selected));dl.addWidget(self.edit_button)
        self.all_docs=QCheckBox('Tous les documents de cet espace');self.all_docs.toggled.connect(self.fill_documents);dl.addWidget(self.all_docs)
        self.doc_list=QListWidget();self.doc_list.setFixedHeight(115);self.doc_list.itemSelectionChanged.connect(self.update_document_actions);self.doc_list.itemDoubleClicked.connect(self.action(self.open_document));dl.addWidget(self.doc_list)
        doc_actions=QHBoxLayout();self.upload_button=button('Associer un document',self.action(self.associate_documents));self.doc_open=button('Ouvrir',self.action(self.open_document));self.unlink_button=button('Retirer le lien',self.action(self.unlink_document));doc_actions.addWidget(self.upload_button);doc_actions.addWidget(self.doc_open);dl.addLayout(doc_actions);dl.addWidget(self.unlink_button)
        self.create_document_button=button('Créer un document',self.action(self.create_task_document));dl.addWidget(self.create_document_button)
        self.document_workflow_button=button('Circuit documentaire',self.action(self.open_selected_workflow));dl.addWidget(self.document_workflow_button)
        self.create_document_button.setVisible('document_workflow' in self.server_features)
        self.document_workflow_button.setVisible('document_workflow' in self.server_features)
        self.comment_button=button('Commentaires',self.action(self.show_comments));dl.addWidget(self.comment_button);dl.addStretch()
        if detail.get('can_manage',detail['manager']) and 'archives' in self.server_features:
            self.archive_task_button=button('Archiver la tâche',self.action(self.archive_selected_task));dl.addWidget(self.archive_task_button)
            self.delete_task_button=button('Supprimer la tâche',self.action(self.delete_selected_task));dl.addWidget(self.delete_task_button)
        else:self.archive_task_button,self.delete_task_button=None,None
        doc_scroll=QScrollArea();doc_scroll.setWidgetResizable(True);doc_scroll.setMinimumWidth(290);doc_scroll.setMaximumWidth(380);doc_scroll.setWidget(docs_panel);splitter.addWidget(doc_scroll);splitter.setSizes([840,310])
        splitter.setMinimumHeight(430)
        pl.addWidget(splitter,1)
        pl.addWidget(self.gantt.summary)
        planning.setMinimumHeight(560)
        self.planning_scroll=QScrollArea();self.planning_scroll.setWidgetResizable(True);self.planning_scroll.setWidget(planning)
        planning_page_layout.addWidget(self.planning_scroll,1)
        tabs.addTab(planning_page,'Planning et documents')
        team=QWidget();tl=QVBoxLayout(team);tl.setContentsMargins(18,18,18,18);tr=QHBoxLayout()
        caption=space_caption(p) if 'space_details' in self.server_features else ''
        tr.addWidget(label((caption+'\n' if caption else '')+'Consultation ouverte aux utilisateurs connectés. Les droits d’écriture sont propres à cet espace.','subtitle',True),1)
        if detail['manager']:tr.addWidget(button('Gérer les membres',self.action(self.manage_members),True))
        tl.addLayout(tr);tl.addWidget(table(['Nom','Adresse mail','Rôle dans cet espace'],[(m['name'],m['email'],'Coordinateur' if m['id']==p['owner_id'] else 'Collaborateur') for m in detail['members']]),1)
        tabs.addTab(team,f"Équipe ({len(detail['members'])})")
        subspaces=QWidget(); sub_layout=QVBoxLayout(subspaces);sub_layout.setContentsMargins(18,18,18,18)
        if p['parent_id']:sub_layout.addWidget(button('Ouvrir l’espace parent',self.action(self.open_process,p['parent_id'])),0,Qt.AlignLeft)
        if detail['manager'] and (self.api.user['admin'] or 'space_creation' in self.server_features):
            sub_layout.addWidget(button('+ Créer un sous-espace',self.action(self.new_process,p),True),0,Qt.AlignLeft)
        children=[c for c in self.cards if c['parent_id']==pid]
        self.subspace_scroll=QScrollArea();self.subspace_scroll.setWidgetResizable(True)
        self.subspace_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.subspace_cards=SubspaceCards(children,lambda child_id:self.action(self.open_process,child_id)())
        self.subspace_scroll.setWidget(self.subspace_cards);sub_layout.addWidget(self.subspace_scroll,1)
        if not children:sub_layout.insertWidget(0,label('Aucun sous-espace dans cet espace.','subtitle'))
        tabs.addTab(subspaces,f'Sous-espaces ({len(children)})')
        tabs.addTab(table(['Date','Auteur','Action'],[(moment(a['created']),a['author'],a['action']) for a in detail['audit']]),'Historique')
        if 'global_quality_registry' in self.server_features:
            from document_register_ui import DocumentRegisterPanel
            self.document_register_panel=DocumentRegisterPanel(self.api,pid,self)
            self.document_register_panel.changed.connect(self.action(self.refresh_document_links))
            if state.get('register'):self.document_register_panel.restore_state(state['register'])
            register_page = self.document_register_panel
            if 'client_project_documents' in self.server_features and is_client_project(p):
                from project_documents_ui import ProjectDocumentsPanel
                register_page = QTabWidget()
                project_documents = ProjectDocumentsPanel(self.api, pid, p, self.demo, register_page)
                register_page.addTab(project_documents, 'Dossiers du projet')
                register_page.addTab(self.document_register_panel, 'Liens au registre qualité')
            tabs.addTab(register_page, 'Registre documentaire')
        else:
            quality_notice=QWidget();quality_layout=QVBoxLayout(quality_notice)
            quality_layout.addWidget(label('Mettez à jour le serveur central pour activer le registre documentaire de cet espace.','note',True))
            quality_layout.addStretch();tabs.addTab(quality_notice,'Registre documentaire')
        if 'modeling' in self.server_features:
            from modeling_ui import ModelingPanel
            tabs.addTab(ModelingPanel(self.api,pid,self),'Identification')
        if 'project_financials' in self.server_features:
            from costing_ui import FinancialsPanel
            tabs.addTab(FinancialsPanel(self.api, pid, detail['manager'], p['archived'], tabs),
                        'Portefeuille et coûts')
        layout.addWidget(tabs,1);self.restore_tab(tabs,state)
        if state.get('calendar'):self.gantt.restore_state(state['calendar'])
        focused=next((t for t in tasks if t['id']==focus_tid),None)
        if focused and not any(t['id']==focus_tid for t in self.gantt.visible_tasks):
            first=month_bounds(date.fromisoformat(focused['start']))[0];last=month_bounds(date.fromisoformat(focused['end']))[1]
            self.gantt.set_range(first,last,center=date.fromisoformat(focused['start']))
        self.all_docs.setChecked(state.get('all_docs',False))
        if state.get('splitter'):splitter.setSizes(state['splitter'])
        generation=self._generation
        QTimer.singleShot(0,lambda:self.planning_scroll.verticalScrollBar().setValue(state.get('planning_scroll',0)) if generation==self._generation else None)
        self.gantt.selected.connect(self.select_task);self.gantt.edit.connect(lambda tid:self.action(self.edit_task,tid)())
        self.gantt.range_changed.connect(self.calendar_range_changed);self.calendar_range_changed()
        self.include_archives.toggled.connect(self.action(self.open_process,pid))
        self.statusBar().showMessage(('Démonstration locale · ' if self.demo else 'Connecté · Données enregistrées sur le service central · ')+self.mail_caption)

    def calendar_range_changed(self):
        visible=self.gantt.visible_tasks
        if self.tid not in {t['id'] for t in visible}:self.tid=visible[0]['id'] if visible else None
        self.select_task(self.tid)

    def select_task(self,tid):
        if self.detail is None:return
        self.tid=tid;self.gantt.active=tid;self.gantt.update();t=next((t for t in self.detail['tasks'] if t['id']==tid),None)
        self.edit_button.setEnabled(bool(t));self.comment_button.setEnabled(bool(t))
        editable=bool(t and not t.get('archived') and self.detail.get('can_write',not self.detail['process'].get('archived')))
        self.upload_button.setEnabled(bool('registry_task_links' in self.server_features and editable and self.api.user and (self.detail['manager'] or t['assignee']==self.api.user['id'])))
        self.create_document_button.setEnabled(bool(self.upload_button.isEnabled() and t['status'] not in ('Terminée','Annulée')))
        if self.archive_task_button:
            self.archive_task_button.setEnabled(bool(t and not self.detail['process'].get('archived')))
            self.archive_task_button.setText('Restaurer la tâche' if t and t.get('archived') else 'Archiver la tâche')
            self.delete_task_button.setEnabled(bool(t and not self.detail['process'].get('archived')))
        if t:
            self.task_title.setText(t['title']);self.task_meta.setText(f"{t['assignee_name']}\n{day(t['start'])} → {day(t['end'])}\n{t['status']} · {t['progress']} %"+('\nARCHIVÉE' if t.get('archived') else ''))
            self.task_desc.setText(t['description']);self.task_desc.setToolTip(t['description'])
            count=sum(c['tid']==tid for c in self.detail['comments']);self.comment_button.setText(f'Commentaires ({count})')
        else:
            self.task_title.setText('Documents de l’espace');self.task_meta.setText('Créez ou sélectionnez une tâche.');self.task_desc.clear();self.comment_button.setText('Commentaires')
        self.fill_documents()

    def refresh_document_links(self):
        if not self.pid or self._view!=('process',self.pid):return
        state=self.gantt.get_state()
        self.detail=self.api.request(f'/processes/{self.pid}'+('?archived=1' if self.include_archives.isChecked() else ''))
        self.gantt.tasks=list(self.detail['tasks']);self.gantt.view.tasks=list(self.detail['tasks'])
        self.gantt.set_range(self.gantt.start,self.gantt.end,self.gantt.view.mode)
        self.gantt.restore_state(state)
        self.select_task(self.tid)
        if self.process_metrics:
            tasks=self.detail['tasks']
            self.process_metrics[0].setText(f"{sum(t['status']=='Terminée' for t in tasks)}/{len(tasks)}")
            self.process_metrics[1].setText(str(sum(late(t) for t in tasks)))
            self.process_metrics[2].setText(str(sum(t['required_doc'] and not t.get('available_doc_count',t['doc_count']) and t['status']!='Annulée' for t in tasks)))

    def fill_documents(self,*_args):
        self.doc_list.clear()
        linked=[d for d in self.detail.get('registry_documents',[]) if self.all_docs.isChecked() or self.tid in d['task_ids']]
        for doc in linked:
            item=QListWidgetItem(doc['reference']+' · '+doc['title']+'\nIndice '+(doc['indice'] or '—')+(' · Fichier partagé' if doc['location'] else ' · Fichier à renseigner'))
            item.setData(Qt.UserRole,('quality',doc['id']))
            item.setToolTip(doc['location'] or 'Renseignez le fichier dans Registre qualité → Modifier la fiche.')
            self.doc_list.addItem(item)
        for doc in self.detail.get('project_documents', []):
            if self.all_docs.isChecked() or self.tid in doc['task_ids']:
                revision = ' · Indice ' + doc['revision'] if doc['revision'] else ''
                item = QListWidgetItem(self._document_title(doc) + '\nDossiers du projet' + revision)
                item.setData(Qt.UserRole, ('project', doc['id']))
                item.setToolTip(doc['relative_path'])
                self.doc_list.addItem(item)
        legacy=[d for d in self.detail['documents'] if self.all_docs.isChecked() or d['tid']==self.tid]
        for doc in legacy:
            item=QListWidgetItem(doc['name']+'\nAncienne copie déposée')
            item.setData(Qt.UserRole,('legacy',doc['id']));item.setToolTip(doc['task_title']);self.doc_list.addItem(item)
        if self.doc_list.count():self.doc_list.setCurrentRow(0)
        else:
            task=next((t for t in self.detail['tasks'] if t['id']==self.tid),None)
            item=QListWidgetItem('Document requis. Associez le fichier attendu.' if task and task['required_doc'] else 'Aucun document associé.')
            item.setFlags(Qt.NoItemFlags);self.doc_list.addItem(item)
        self.update_document_actions()

    def update_document_actions(self):
        selected=self.selected_doc()
        self.doc_open.setEnabled(bool(selected))
        doc=next((d for d in self.detail.get('registry_documents',[]) if selected==('quality',d['id'])),None)
        project_doc=next((d for d in self.detail.get('project_documents',[]) if selected==('project',d['id'])),None)
        linked=doc or project_doc
        self.unlink_button.setEnabled(bool(linked and self.tid in linked['task_ids'] and self.upload_button.isEnabled()))
        self.document_workflow_button.setEnabled(bool(doc and doc.get('workflow')))

    def create_task_document(self):
        if not self.tid:return
        from document_workflow_ui import WorkflowForm
        task=next(t for t in self.detail['tasks'] if t['id']==self.tid)
        snapshot=self.api.request('/quality')
        dialog=WorkflowForm(self.api,self,snapshot,task=task)
        if dialog.exec()==QDialog.Accepted:self.open_process(self.pid,focus_tid=self.tid)

    def open_selected_workflow(self):
        selected=self.selected_doc()
        if selected and selected[0]=='quality':
            from document_workflow_ui import open_workflow
            if open_workflow(self.api,selected[1],self):self.open_process(self.pid,focus_tid=self.tid)

    def edit_selected(self):
        if self.tid:self.edit_task(self.tid)

    def edit_task(self,tid):
        task=next((t for t in self.detail['tasks'] if t['id']==tid),None) if tid else None
        form=TaskForm(self.api,self.detail,task,self)
        if form.exec()==QDialog.Accepted:self.tid=form.saved_id;self.open_process(self.pid)

    def confirm(self,title,body):
        return QMessageBox.question(self,title,body,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes

    def archive_selected_task(self):
        task=next((t for t in self.detail['tasks'] if t['id']==self.tid),None)
        if not task:return
        archive=not bool(task.get('archived'))
        if not self.confirm('Archiver la tâche' if archive else 'Restaurer la tâche',
                            ('Retirer du planning actif et arrêter les rappels de ' if archive else 'Remettre au planning actif ')+f'« {task["title"]} » ?'):return
        self.api.request(f'/tasks/{task["id"]}/archive',{'archived':archive})
        self.open_process(self.pid)

    def delete_selected_task(self):
        task=next((t for t in self.detail['tasks'] if t['id']==self.tid),None)
        if not task or not self.confirm('Supprimer la tâche',f'Supprimer définitivement « {task["title"]} » ? Les tâches ayant une activité à conserver doivent être archivées.'):return
        self.api.request(f'/tasks/{task["id"]}/delete',{})
        self.tid=None;self.open_process(self.pid)

    def archive_process(self,archive):
        p=self.detail['process']
        if not self.confirm('Archiver l’espace' if archive else 'Restaurer l’espace',
                            'Archiver cet espace et ses sous-espaces, avec arrêt des rappels ?' if archive else 'Restaurer cet espace et les sous-espaces archivés avec lui ?'):return
        self.api.request(f'/processes/{p["id"]}/archive',{'archived':archive})
        self._process_archives[p['id']]=True
        self.include_archives.blockSignals(True);self.include_archives.setChecked(True);self.include_archives.blockSignals(False)
        self.open_process(p['id'])

    def delete_process(self):
        p=self.detail['process']
        if not self.confirm('Supprimer l’espace',f'Supprimer définitivement « {p["title"]} » ? Un espace contenant des tâches, sous-espaces ou une activité doit être archivé.'):return
        self.api.request(f'/processes/{p["id"]}/delete',{})
        self.home();self._states.pop(('process',p['id']),None)
        self._history=[key for key in self._history if key!=('process',p['id'])];self.back_button.setEnabled(bool(self._history))

    def selected_doc(self):
        item=self.doc_list.currentItem();value=item.data(Qt.UserRole) if item else None
        return tuple(value) if value else None

    @staticmethod
    def _document_title(doc):
        return ' · '.join(part for part in (doc['reference'], doc['title']) if part)

    def associate_documents(self):
        if not self.tid:return
        use_project_docs = ('project_document_task_links' in self.server_features
                            and is_client_project(self.detail['process']))
        if use_project_docs:
            snapshot = self.api.request(f'/processes/{self.pid}')
            task = next((t for t in snapshot['tasks'] if t['id'] == self.tid), None)
            can_link = (task and snapshot['can_write'] and
                        (snapshot['manager'] or task['assignee'] == self.api.user['id']))
            quality_docs = snapshot['registry_documents']
        else:
            snapshot = self.api.request(f'/processes/{self.pid}/quality')
            task = next((t for t in snapshot['tasks'] if t['id'] == self.tid), None)
            can_link = task and task['can_link']
            quality_docs = snapshot['documents']
        if not can_link:
            raise Error('Cette tâche est en lecture seule.', 403)

        dialog = Form('Associer des documents', 'Cochez les documents à lier à cette tâche.', self)

        def add_choices(layout, documents, project=False):
            choices = QListWidget()
            choices.setMinimumHeight(230)
            search = QLineEdit()
            search.setPlaceholderText('Rechercher un document…')
            for doc in documents:
                location = doc['relative_path'] if project else doc['location']
                title = self._document_title(doc)
                if project:
                    title += '\n' + location
                item = QListWidgetItem(title)
                item.setData(Qt.UserRole, doc['id'])
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if self.tid in doc['task_ids'] else Qt.Unchecked)
                item.setToolTip(location or 'Aucun fichier renseigné dans le registre.')
                choices.addItem(item)

            def filter_docs(value):
                for i in range(choices.count()):
                    item = choices.item(i)
                    item.setHidden(value.casefold() not in item.text().casefold())

            search.textChanged.connect(filter_docs)
            layout.addWidget(search)
            layout.addWidget(choices)
            if not documents:
                source = 'Dossiers du projet' if project else 'Registre documentaire'
                layout.addWidget(label(f'Ajoutez d’abord un document dans « {source} ».', 'subtitle', True))
            return choices

        project_choices = None
        if use_project_docs:
            tabs = QTabWidget()
            project_tab, quality_tab = QWidget(), QWidget()
            project_choices = add_choices(QVBoxLayout(project_tab), snapshot['project_documents'], project=True)
            quality_choices = add_choices(QVBoxLayout(quality_tab), quality_docs)
            tabs.addTab(project_tab, 'Dossiers du projet')
            tabs.addTab(quality_tab, 'Registre qualité')
            dialog.form.addRow(tabs)
        else:
            quality_page = QWidget()
            quality_layout = QVBoxLayout(quality_page)
            quality_layout.setContentsMargins(0, 0, 0, 0)
            quality_choices = add_choices(quality_layout, quality_docs)
            dialog.form.addRow(quality_page)

        def save():
            try:
                from quality_ui import checked_ids
                payload = dict(document_ids=checked_ids(quality_choices), version=task['version'])
                if project_choices is not None:
                    payload['project_document_ids'] = checked_ids(project_choices)
                self.api.request(f'/tasks/{self.tid}/quality-documents', payload)
                dialog.accept()
            except Error as error:dialog.report_error(error)
        dialog.save=save
        if dialog.exec()==QDialog.Accepted:self.open_process(self.pid)

    def unlink_document(self):
        selected=self.selected_doc()
        if not self.tid or not selected or selected[0] not in ('quality','project') or not self.unlink_button.isEnabled():return
        if not self.confirm('Retirer le lien','Retirer ce document de cette tâche ? Le fichier et sa fiche sont conservés.'):return
        # Utilise la version affichée : une modification concurrente exige une actualisation.
        task=next(t for t in self.detail['tasks'] if t['id']==self.tid)
        ids = [d['id'] for d in self.detail.get('registry_documents', [])
               if self.tid in d['task_ids'] and selected != ('quality', d['id'])]
        payload = dict(document_ids=ids, version=task['version'])
        if selected[0] == 'project':
            payload['project_document_ids'] = [d['id'] for d in self.detail['project_documents']
                                               if self.tid in d['task_ids'] and d['id'] != selected[1]]
        self.api.request(f'/tasks/{self.tid}/quality-documents', payload)
        self.open_process(self.pid)

    def open_document(self):
        selected=self.selected_doc()
        if not selected:return
        kind,did=selected
        if kind=='quality':
            document=next((d for d in self.detail.get('registry_documents',[]) if d['id']==did),None)
            if document and document.get('workflow'):
                from document_workflow_ui import open_document
                open_document(self.api,did,self)
                return
            data=self.api.request(f'/processes/{self.pid}/quality/documents/{did}/location')
            from shared_files import shared_path
            path=Path(shared_path(data['location']))
            if not path.is_file():
                raise Error('Fichier introuvable ou inaccessible. Vérifiez les droits du partage ou corrigez « Emplacement GED / lien » dans le registre qualité.')
        elif kind == 'project':
            doc = next(d for d in self.detail['project_documents'] if d['id'] == did)
            try:
                path = project_document_path(self.detail['project_folder_root'], doc['relative_path'],
                                             demo_folder=self.detail['project_demo_folder'])
                if not path.is_file():
                    raise Error(f'Le fichier du projet est introuvable ou inaccessible.\n{path}')
            except RuntimeError as error:
                raise Error('Le chemin du fichier du projet ne peut pas être ouvert.') from error
        else:
            # Lecture transitoire des anciennes copies, jusqu’au nettoyage administrateur.
            data=self.api.request(f'/documents/{did}');folder=Path(self.temp.name)/str(did);folder.mkdir(exist_ok=True)
            path=folder/data['name'];path.write_bytes(base64.b64decode(data['content']))
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):raise Error('Aucun logiciel associé à ce type de fichier sur ce poste.')

    def show_comments(self):
        if not self.tid:return
        d=Form('Commentaires de la tâche',parent=self);d.setMinimumSize(530,450)
        listing=QListWidget();comments=[c for c in self.detail['comments'] if c['tid']==self.tid]
        for c in comments:listing.addItem(f"{c['author_name']} · {moment(c['created'])}\n{c['body']}")
        if not comments:listing.addItem('Aucun commentaire pour cette tâche.')
        d.form.addRow(listing);entry=QTextEdit();entry.setPlaceholderText('Votre commentaire…');entry.setMaximumHeight(90);d.form.addRow(entry)
        d.buttons.button(QDialogButtonBox.Save).setText('Publier')
        task=next(t for t in self.detail['tasks'] if t['id']==self.tid)
        if task.get('archived') or not self.detail.get('can_write',not self.detail['process'].get('archived')):
            entry.setEnabled(False);d.buttons.button(QDialogButtonBox.Save).hide()
        def publish():self.api.request(f'/tasks/{self.tid}/comments',{'body':entry.toPlainText()});d.accept()
        self.save_form(d,publish)
        if d.exec()==QDialog.Accepted:self.open_process(self.pid)

    def save_form(self,form,fn):
        def save():
            try:fn();form.accept()
            except Error as e:form.report_error(e)
        form.save=save

    def new_process(self,parent_process=None):
        if not self.authenticated():return
        if not self.api.user['admin'] and 'space_creation' not in self.server_features:
            raise Error('Mettez à jour le serveur pour permettre la création d’espaces par les utilisateurs.',409)
        self.process_form(parent_process=parent_process)

    def edit_process(self):
        self.process_form(self.detail['process'])

    def process_form(self,process=None,parent_process=None):
        from space_ui import SpaceForm
        d=SpaceForm(self.api,process,'space_details' in self.server_features,self,parent_process=parent_process)
        if d.exec()==QDialog.Accepted:self.cards=self.api.request('/cards');self.tid=None;self.open_process(d.saved_id)

    def freeze_planning(self):
        from client_export_ui import PlanningBaselineForm
        tasks = [task for task in self.detail['tasks'] if not task.get('archived') and task['status'] != 'Annulée']
        dialog = PlanningBaselineForm(self.api, self.detail['process'], tasks, self)
        if dialog.exec() == QDialog.Accepted:
            self.open_process(self.pid)

    def export_planning_pdf(self):
        from client_planning_pdf import snapshot,export_pdf,page_plan
        from client_export_ui import ClientExportForm
        if not self.authenticated():return
        detail = self.api.request(f'/processes/{self.pid}')
        process = detail['process']
        client = process['kind'] == 'Projet' and process.get('project_type') == 'Client'
        dialog=ClientExportForm(self.gantt.start,self.gantt.end,self,self.client_export_options.get(self.pid),client=client)
        if dialog.exec()!=QDialog.Accepted:return
        self.client_export_options[self.pid]=dialog.values
        # Capturer la plage réellement appliquée et toutes les lignes filtrées,
        # indépendamment des barres de défilement et des dates saisies sans appliquer.
        data=snapshot(process,self.gantt.tasks,self.gantt.start,self.gantt.end,
                      self.gantt.mode_box.currentText(),today=self.gantt.view.today,options=dialog.options,
                      client=client,baseline=detail.get('planning_baseline'))
        periods,groups,_=page_plan(data)
        pages=len(periods)*len(groups)
        if pages>20 and QMessageBox.question(self,'Export du planning',
                f'Ce planning occupe {pages} pages. Continuer l’export ?',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        # Vérifie aussi la session et les droits actuels avant de sortir des données.
        self.api.request(f'/processes/{self.pid}')
        branding=self.api.request('/branding') if 'branding' in self.server_features else None
        name=''.join(ch if ch.isalnum() or ch in ' -_' else '_' for ch in data.process['title'])[:90]
        path,_=QFileDialog.getSaveFileName(self,'Exporter le planning en PDF',
                    f'Planning-{name}-{data.start:%Y%m%d}-{data.end:%Y%m%d}.pdf','Document PDF (*.pdf)')
        if not path:return
        if not path.lower().endswith('.pdf'):
            path+='.pdf'
            if Path(path).exists() and QMessageBox.question(self,'Remplacer le PDF',
                    'Ce fichier PDF existe déjà. Le remplacer ?',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        total=export_pdf(path,data,branding)
        self.statusBar().showMessage(f'Planning PDF enregistré : {path} · {total} page(s)')
        QMessageBox.information(self,'Export du planning',f'Le planning a été enregistré en PDF ({total} page(s)).\n\n{path}')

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
        data=self.api.request('/dashboard');state=self.enter_view(('dashboard',));tasks=data['tasks'];active=[t for t in tasks if t['status'] not in ('Terminée','Annulée')];layout=self.page('dash')
        self.heading(layout,'Mon activité','Bonjour, '+data['user']['name'].split()[0],'Les tâches qui vous sont affectées, dans vos espaces autorisés.',[button('Actualiser',self.action(self.dashboard))])
        self.metrics(layout,[(len(active),'tâches actives','Tous vos espaces confondus'),(sum(late(t) for t in active),'en retard','À traiter en priorité'),(sum(str(date.today())<=t['end']<=str(date.today()+timedelta(days=7)) for t in active),'à 7 jours','Vos prochaines échéances')])
        tabs=QTabWidget()
        for caption, group, show_start in (
            ('À réaliser', active, True),
            ('Terminées / annulées', [t for t in tasks if t not in active], False),
        ):
            headers = ['Tâche', 'Espace', 'Échéance', 'Statut', 'Avancement', 'Action documentaire']
            if show_start:
                headers.insert(2, 'Date de début')
            rows = []
            for task in group:
                actions = ' · '.join(d['action'] + ' : ' + d['reference'] for d in task.get('document_actions', []))
                row = [task['title'], task['process_title'], day(task['end']),
                       task['status'] + (' · retard' if late(task) else ''), f"{task['progress']} %", actions]
                if show_start:
                    row.insert(2, day(task['start']))
                rows.append(row)
            widget = table(headers, rows)
            status_column = headers.index('Statut')
            if show_start:
                alignments = [
                    Qt.AlignCenter if header in ('Date de début', 'Échéance', 'Avancement')
                    else Qt.AlignLeft | Qt.AlignVCenter
                    for header in headers
                ]
                widget.setStyleSheet(
                    'QTableWidget::item { border-right: 1px solid #e1e9ef; }'
                    'QHeaderView::section { border-right: 1px solid #d6e2e9; }'
                )
                for column, alignment in enumerate(alignments):
                    widget.horizontalHeaderItem(column).setTextAlignment(alignment)
                    if headers[column] in ('Date de début', 'Échéance', 'Avancement'):
                        widget.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
            for row, task in enumerate(group):
                widget.item(row, 0).setData(Qt.UserRole, (task['pid'], task['id']))
                if late(task):
                    widget.item(row, status_column).setForeground(QColor('#bf4556'))
                if show_start:
                    for column, alignment in enumerate(alignments):
                        widget.item(row, column).setTextAlignment(alignment)
            widget.cellDoubleClicked.connect(
                lambda row, col, table_widget=widget: self.action(self.open_dashboard_task, table_widget, row)()
            )
            tabs.addTab(widget, f'{caption} ({len(group)})')
        if 'document_actions' in data:
            documents=data['document_actions'];page=QWidget();doc_layout=QVBoxLayout(page)
            doc_layout.addWidget(label('Vos étapes actives. Les étapes portées par une tâche du planning sont indiquées sur cette tâche.','subtitle',True))
            listing=table(['Référence','Nom','Action attendue','Échéance'],
                          [(d['reference'],d['title'],d['action'],day(d['due']) if d['due'] else '—') for d in documents])
            for i,d in enumerate(documents):listing.item(i,0).setData(Qt.UserRole,d['id'])
            def selected_document():
                row=listing.currentRow()
                return documents[row] if row>=0 else None
            def process_document():
                selected=selected_document()
                if selected:
                    from document_workflow_ui import open_workflow
                    if open_workflow(self.api,selected['id'],self):self.dashboard()
            def open_document_file():
                selected=selected_document()
                if selected:
                    from document_workflow_ui import open_document
                    open_document(self.api,selected['id'],self)
            listing.cellDoubleClicked.connect(lambda *_:self.action(process_document)());doc_layout.addWidget(listing,1)
            actions=QHBoxLayout();actions.addWidget(button('Ouvrir le fichier',self.action(open_document_file)));actions.addWidget(button('Traiter / historique',self.action(process_document)));doc_layout.addLayout(actions)
            tabs.addTab(page,f'Mes documents à traiter ({len(documents)})')
        self.restore_tab(tabs,state);layout.addWidget(tabs,1);layout.addWidget(label('Double-cliquez sur une ligne pour ouvrir sa tâche dans le planning.','subtitle'))

    def open_dashboard_task(self,widget,row):
        pid,tid=widget.item(row,0).data(Qt.UserRole);self.open_process(pid,focus_tid=tid)

    def administration(self):
        if not self.authenticated():return
        self.refresh_mail_status();data=self.api.request('/admin');state=self.enter_view(('admin',));layout=self.page('admin')
        mail=data.get('mail',{});deliveries=data.get('deliveries',[]);simulations=data.get('reminders',[])
        self.update_mail_banner(mail.get('mode',self.mail_mode),mail.get('provider','graph'))
        create_account=button('+ Créer un compte',self.action(self.new_user),True);create_account.setEnabled('account_management' in self.server_features)
        self.heading(layout,'Administration','Comptes et suivi de l’application','L’administrateur peut accéder à tous les espaces. Les actions sont journalisées.',[button('Actualiser',self.action(self.administration)),create_account])
        if 'account_management' not in self.server_features:
            layout.addWidget(label('Le serveur central doit être mis à jour pour activer la nouvelle gestion des comptes et des archives.','note',True))
        self.admin_spaces=self.api.request('/cards?archived=1' if 'archives' in self.server_features else '/cards')
        self.metrics(layout,[(len(data['users']),'comptes','Utilisateurs de cette installation'),(len(self.admin_spaces),'espaces','Projets et processus'),(len(deliveries),'livraisons affichées','200 dernières au maximum')])
        tabs=QTabWidget();accounts=QWidget();al=QVBoxLayout(accounts);al.setContentsMargins(16,16,16,16);ar=QHBoxLayout()
        ar.addWidget(label('Sélectionnez un compte. Les mots de passe provisoires doivent être changés à la connexion.','subtitle',True),1);al.addLayout(ar)
        self.account_users={u['id']:u for u in data['users']}
        self.accounts_table=table(['Nom','Identifiant','Adresse mail','Fonction','Rôle','État'],[(u['name'],u['username'],u['email'],u.get('job_title',''),'Administrateur' if u['admin'] else 'Utilisateur',
                'Désactivé' if not u.get('active',1) else 'Mot de passe provisoire' if u.get('must_change_password') else 'Actif') for u in data['users']])
        for i,u in enumerate(data['users']):self.accounts_table.item(i,0).setData(Qt.UserRole,u['id'])
        if data['users']:self.accounts_table.selectRow(0)
        al.addWidget(self.accounts_table,1)
        account_actions=QHBoxLayout()
        for caption,fn in [('Modifier le compte',self.edit_account),('Réinitialiser le mot de passe',self.reset_account_password),('Activer / Désactiver',self.toggle_account),('Supprimer le compte',self.delete_account)]:
            b=button(caption,self.action(fn));b.setEnabled(bool(data['users'] and 'account_management' in self.server_features));account_actions.addWidget(b)
        if 'account_management' not in self.server_features:
            account_actions.addWidget(button('Modifier une adresse mail',self.action(self.edit_user_email,data['users'])))
        al.addLayout(account_actions);tabs.addTab(accounts,'Comptes')
        spaces=QWidget();sl=QVBoxLayout(spaces);sl.setContentsMargins(16,16,16,16)
        space_controls=QHBoxLayout();space_controls.addWidget(label('Ouvrez un espace pour modifier ses informations ou gérer son archivage.','subtitle',True),1)
        self.admin_space_filter=QComboBox()
        for title,value in [('Actifs','active'),('Archivés','archived'),('Tous','all')]:self.admin_space_filter.addItem(title,value)
        self.admin_space_filter.setAccessibleName('État des espaces')
        self.admin_space_filter.setCurrentIndex(max(0,self.admin_space_filter.findData(state.get('space_filter','active'))))
        self.admin_space_filter.setEnabled('archives' in self.server_features);space_controls.addWidget(self.admin_space_filter);sl.addLayout(space_controls)
        self.admin_space_table=table(['Nom','Type','Coordinateur','État'],[])
        self.admin_space_filter.currentIndexChanged.connect(self.render_admin_spaces);self.render_admin_spaces()
        def open_space(row,col=0):
            item=self.admin_space_table.item(row,0)
            if item is None:return
            pid=item.data(Qt.UserRole)
            self._process_archives[pid]=True;self.open_process(pid)
        self.admin_space_table.cellDoubleClicked.connect(lambda row,col:self.action(open_space,row,col)());sl.addWidget(self.admin_space_table,1)
        sr=QHBoxLayout();sr.addStretch();sr.addWidget(button('+ Créer un espace',self.action(self.new_process),True));sl.addLayout(sr)
        tabs.addTab(spaces,'Espaces')
        if 'branding' in self.server_features:
            from branding_ui import BrandingPanel
            self.branding_panel=BrandingPanel(self.api,self);tabs.addTab(self.branding_panel,'Logo des PDF')
        else:
            logo_notice=QWidget();logo_layout=QVBoxLayout(logo_notice)
            logo_layout.addWidget(label('Mettez à jour le serveur pour configurer le logo commun des exports PDF.','note',True))
            logo_layout.addStretch();tabs.addTab(logo_notice,'Logo des PDF')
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
        tabs.addTab(table(['Date','Auteur','Action'],[(moment(a['created']),a['author'],a['action']) for a in data['audit']]),'Journal des actions');self.restore_tab(tabs,state);layout.addWidget(tabs,1)
        layout.addWidget(label('La configuration Microsoft 365 ou Outlook et l’activation des envois se font sur la machine serveur avec l’outil en ligne de commande.','subtitle',True))

    def render_admin_spaces(self,*_):
        state=self.admin_space_filter.currentData()
        spaces=[p for p in self.admin_spaces if state=='all' or bool(p.get('archived'))==(state=='archived')]
        self.admin_space_table.setRowCount(len(spaces))
        for row,space in enumerate(spaces):
            values=(space['title'],space_kind_label(space['kind']),space['owner_name'],'Archivé' if space.get('archived') else 'Actif')
            for col,value in enumerate(values):
                item=QTableWidgetItem(str(value));item.setToolTip(str(value));item.setData(Qt.UserRole,space['id'])
                self.admin_space_table.setItem(row,col,item)
            self.admin_space_table.setRowHeight(row,50)
        if spaces:self.admin_space_table.setCurrentCell(0,0)

    def selected_account(self):
        row=self.accounts_table.currentRow()
        if row<0:raise Error('Sélectionnez un compte dans la liste.')
        return self.account_users[self.accounts_table.item(row,0).data(Qt.UserRole)]

    def edit_account(self):
        user=self.selected_account();d=Form('Modifier le compte','L’identifiant doit être unique. Les changements de droits ou d’identifiant ferment les sessions de ce compte.',self)
        name,username,email=QLineEdit(user['name']),QLineEdit(user['username']),QLineEdit(user['email'])
        job_title=QLineEdit(user.get('job_title',''));job_title.setMaxLength(200)
        job_title.setEnabled('account_functions' in self.server_features)
        admin=QCheckBox('Administrateur — accès à tous les espaces');admin.setChecked(bool(user['admin']))
        for caption,w in [('Nom complet',name),('Identifiant',username),('Adresse mail',email),('Fonction',job_title),('Rôle',admin)]:d.form.addRow(caption,w)
        d.relogin=False
        def save():
            payload=dict(name=name.text(),username=username.text(),email=email.text(),admin=admin.isChecked())
            if 'account_functions' in self.server_features:payload['job_title']=job_title.text()
            result=self.api.request(f'/users/{user["id"]}',payload)
            if self.api.user['id']==user['id']:
                d.relogin=username.text().strip()!=user['username'] or bool(admin.isChecked())!=bool(user['admin'])
                if not d.relogin:self.api.user=result.get('user',dict(self.api.user,**payload))
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:
            if d.relogin:self.logout();self.statusBar().showMessage('Compte modifié. Reconnectez-vous avec votre identifiant actuel.')
            else:self.session();self.administration()

    def reset_account_password(self):
        user=self.selected_account();d=Form('Réinitialiser le mot de passe','Le nouveau mot de passe est provisoire : la personne devra le remplacer à sa prochaine connexion. Les sessions existantes seront fermées.',self)
        password,confirmation=PasswordField(),PasswordField();password.setPlaceholderText('12 caractères minimum')
        d.form.addRow('Compte',label(user['name']+' · '+user['username']));d.form.addRow('Mot de passe provisoire',password);d.form.addRow('Confirmation',confirmation)
        def save():
            if password.text()!=confirmation.text():raise Error('Les mots de passe diffèrent.')
            self.api.request(f'/users/{user["id"]}/reset-password',{'password':password.text()});password.clear();confirmation.clear()
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:
            if self.api.user['id']==user['id']:self.logout()
            else:self.administration()

    def toggle_account(self):
        user=self.selected_account();active=not bool(user.get('active',1))
        if not self.confirm('Activer le compte' if active else 'Désactiver le compte',
                            ('Autoriser de nouveau la connexion de ' if active else 'Fermer les sessions et désactiver la connexion de ')+user['name']+' ?'):return
        self.api.request(f'/users/{user["id"]}',{'active':active});self.administration()

    def delete_account(self):
        user=self.selected_account()
        if not self.confirm('Supprimer le compte',f'Supprimer définitivement le compte « {user["username"]} » ? Un compte lié à des projets ou à un historique doit être désactivé.'):return
        self.api.request(f'/users/{user["id"]}/delete',{});self.administration()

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
        d=Form('Créer un compte','Définissez un mot de passe provisoire. La personne devra le remplacer à sa première connexion.',self)
        name,username,email,password=QLineEdit(),QLineEdit(),QLineEdit(),PasswordField();password.setPlaceholderText('12 caractères minimum')
        job_title=QLineEdit();job_title.setMaxLength(200);job_title.setEnabled('account_functions' in self.server_features)
        admin=QCheckBox('Administrateur — accès à tous les espaces')
        for title,w in [('Nom complet',name),('Identifiant',username),('Adresse mail',email),('Fonction',job_title),('Mot de passe',password),('Rôle',admin)]:d.form.addRow(title,w)
        def save():
            payload=dict(name=name.text(),username=username.text(),email=email.text(),password=password.text(),admin=admin.isChecked())
            if 'account_functions' in self.server_features:payload['job_title']=job_title.text()
            self.api.request('/users',payload);password.clear()
        self.save_form(d,save)
        if d.exec()==QDialog.Accepted:self.administration()

    def simulate(self):
        r=self.api.request('/reminders',{});self.administration()
        mode='simulation' if self.demo else r.get('mode',self.mail_mode)
        suffix='rappel(s) simulé(s). Aucun mail envoyé.' if mode=='simulation' else 'rappel(s) ajouté(s) à la file. Le service traitera les envois.'
        self.statusBar().showMessage(f"Vérification terminée : {r['count']} nouveau(x) {suffix}")

    def closeEvent(self,event):
        self._closed=True;self._generation+=1
        try:self.api.logout()
        except Error:pass
        try:self.temp.cleanup()
        except OSError:pass
        event.accept()

