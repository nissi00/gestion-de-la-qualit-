from datetime import date,timedelta
from PySide6.QtCore import Qt,QRectF,QPointF,Signal,QDate,QTimer
from PySide6.QtGui import QColor,QPainter,QPainterPath,QPen,QFont
from PySide6.QtWidgets import (QWidget,QLabel,QPushButton,QFrame,QTableWidget,QTableWidgetItem,QHeaderView,
    QAbstractItemView,QDialog,QVBoxLayout,QFormLayout,QDialogButtonBox,QLineEdit,QTextEdit,QComboBox,QCheckBox,QSpinBox,QDateEdit,QToolButton,QMessageBox,QListWidget,QScrollArea)
from core import Error

STYLE='''
* {font-family:'Segoe UI','DejaVu Sans';font-size:13px;}
QMainWindow,QDialog {background:#f4f7fa;color:#203a4d;}
QWidget {color:#203a4d;}
QLabel {background:transparent;}
QLabel#title {font-size:27px;font-weight:700;color:#153b52;}
QLabel#subtitle {color:#718293;}
QLabel#eyebrow {font-size:10px;font-weight:700;color:#006a7b;}
QLabel#cardTitle {font-size:18px;font-weight:700;color:#183d52;}
QLabel#homeCardTitle {font-size:15px;font-weight:700;color:#183d52;}
QLabel#homeCardFamily {font-size:11px;color:#006a7b;}
QLabel#homeSectionTitle {font-size:18px;font-weight:700;color:#004d79;}
QLabel#value {font-size:29px;font-weight:700;color:#004d79;}
QLabel#error {color:#b73d4b;}
QLabel#note {background:#fff3e4;color:#995e1e;padding:10px;border-radius:6px;}
QLabel#chip {background:#e8f3f4;color:#006a7b;padding:4px 8px;border-radius:5px;font-size:10px;font-weight:700;}
QFrame#side {background:#12384f;border:none;}
QFrame#side QLabel {color:#d8e7ee;}
QFrame#card,QFrame#metric,QFrame#panel {background:white;border:1px solid #e0e8ee;border-radius:11px;}
QFrame#homeSpaceCard {background:#f8fafc;border:1px solid #dce6ed;border-radius:8px;}
QFrame#homeSpaceCard:hover {border-color:#6fa6b6;background:#f0f7f9;}
QFrame#card:hover {border-color:#9bbfcb;}
QFrame#top {background:white;border-bottom:1px solid #e2eaf0;}
QPushButton {background:white;border:1px solid #dbe5eb;border-radius:7px;padding:9px 14px;color:#24485f;font-weight:600;}
QPushButton:hover {background:#edf5f7;border-color:#a9c7d0;}
QPushButton:disabled {color:#9cabb5;background:#edf1f4;border-color:#e3e9ed;}
QPushButton#primary {background:#006a7b;color:white;border-color:#006a7b;}
QPushButton#primary:hover {background:#005568;}
QPushButton#nav {background:transparent;color:#c1d4de;border:none;padding:12px 14px;text-align:left;font-weight:500;}
QPushButton#nav:checked {background:#24536b;color:white;border-left:3px solid #c76d13;}
QPushButton#nav:hover {background:#1d4b63;color:white;}
QPushButton#cardOpen {background:#eef7f8;color:#006a7b;border:none;text-align:left;}
QLineEdit,QTextEdit,QComboBox,QSpinBox,QDateEdit {background:white;border:1px solid #d6e2e9;border-radius:6px;padding:7px;selection-background-color:#006a7b;}
QLineEdit:focus,QTextEdit:focus,QComboBox:focus {border-color:#006a7b;}
QLineEdit:disabled,QTextEdit:disabled,QComboBox:disabled,QSpinBox:disabled,QDateEdit:disabled {background:#edf2f5;color:#718293;}
QComboBox QAbstractItemView {background:white;selection-background-color:#e3f1f3;selection-color:#006a7b;}
QTabWidget::pane {background:white;border:1px solid #e0e8ee;border-radius:8px;}
QTabBar::tab {padding:12px 18px;color:#6b8190;border-bottom:3px solid transparent;}
QTabBar::tab:selected {color:#006a7b;border-bottom:3px solid #006a7b;font-weight:700;}
QTableWidget {background:white;border:none;gridline-color:#edf1f4;selection-background-color:#e4f2f4;selection-color:#124858;alternate-background-color:#f8fafb;}
QHeaderView::section {background:#f3f7f9;color:#627a8d;border:none;border-bottom:1px solid #e1e9ef;padding:12px 8px;font-weight:600;}
QListWidget {background:white;border:1px solid #e0e8ee;border-radius:6px;padding:5px;outline:none;}
QListWidget::item {padding:10px 6px;border-bottom:1px solid #edf1f4;}
QListWidget::item:selected {background:#e5f2f4;color:#005568;border-radius:4px;}
QScrollArea {border:none;background:transparent;}
QScrollBar:vertical {background:#f0f4f7;width:9px;margin:0;}
QScrollBar::handle:vertical {background:#c4d3dd;min-height:25px;border-radius:4px;}
QScrollBar:horizontal {background:#f0f4f7;height:10px;margin:0;}
QScrollBar::handle:horizontal {background:#c4d3dd;min-width:25px;border-radius:4px;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QSplitter::handle {background:#f0f4f7;width:5px;}
QStatusBar {background:#edf3f6;color:#667f90;font-size:11px;}
QToolTip {background:#163d51;color:white;border:none;padding:8px;}
'''


def label(text,name=None,wrap=False):
    w=QLabel(str(text));w.setTextFormat(Qt.PlainText);w.setWordWrap(wrap)
    if name:w.setObjectName(name)
    return w


def button(text,callback=None,primary=False):
    w=QPushButton(text);w.setCursor(Qt.PointingHandCursor)
    if primary:w.setObjectName('primary')
    if callback:w.clicked.connect(callback)
    return w


class Card(QFrame):
    activated=Signal()
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:self.activated.emit()
        super().mousePressEvent(e)


def panel(name='panel'):
    w=Card() if name=='card' else QFrame();w.setObjectName(name)
    return w


def table(headers,rows):
    w=QTableWidget(len(rows),len(headers));w.setHorizontalHeaderLabels(headers)
    w.setShowGrid(False);w.setAlternatingRowColors(True);w.verticalHeader().hide()
    w.setSelectionBehavior(QAbstractItemView.SelectRows);w.setSelectionMode(QAbstractItemView.SingleSelection)
    w.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    for i,row in enumerate(rows):
        for j,v in enumerate(row):
            item=QTableWidgetItem(str(v));item.setToolTip(str(v));w.setItem(i,j,item)
        w.setRowHeight(i,50)
    return w


class PasswordField(QLineEdit):
    """Affichage à la demande, uniquement du mot de passe en cours de saisie."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setEchoMode(QLineEdit.Password);self.setTextMargins(0,0,34,0)
        self.eye=QToolButton(self);self.eye.setText('👁');self.eye.setCheckable(True);self.eye.setCursor(Qt.PointingHandCursor)
        self.eye.setStyleSheet('QToolButton {border:none;background:transparent;padding:0;font-size:17px;}')
        self.eye.setToolTip('Afficher le mot de passe');self.eye.setAccessibleName('Afficher le mot de passe')
        self.eye.toggled.connect(self.reveal)

    def reveal(self,visible):
        self.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        self.eye.setToolTip('Masquer le mot de passe' if visible else 'Afficher le mot de passe')
        self.eye.setAccessibleName(self.eye.toolTip())

    def resizeEvent(self,event):
        super().resizeEvent(event);self.eye.setGeometry(self.width()-34,2,30,max(22,self.height()-4))


class Form(QDialog):
    def __init__(self,title,subtitle='',parent=None):
        super().__init__(parent);self.setWindowTitle(title+' — Tech Process');self.setMinimumWidth(530)
        self.layout=QVBoxLayout(self);self.layout.setSpacing(14)
        self.layout.addWidget(label(title,'title'))
        if subtitle:self.layout.addWidget(label(subtitle,'subtitle',True))
        self.form=QFormLayout();self.form.setVerticalSpacing(10);self.layout.addLayout(self.form)
        self.error=label('','error',True);self.layout.addWidget(self.error)
        self.buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText('Enregistrer');self.buttons.button(QDialogButtonBox.Save).setObjectName('primary')
        self.buttons.button(QDialogButtonBox.Cancel).setText('Annuler')
        self.buttons.accepted.connect(lambda:self.save());self.buttons.rejected.connect(self.reject);self.layout.addWidget(self.buttons)
        self._baseline=None

    def form_state(self):
        values=[]
        for w in self.findChildren(QWidget):
            if isinstance(w,QLineEdit):values.append((id(w),w.text()))
            elif isinstance(w,QTextEdit):values.append((id(w),w.toPlainText()))
            elif isinstance(w,QComboBox):values.append((id(w),w.currentIndex()))
            elif isinstance(w,QCheckBox):values.append((id(w),w.isChecked()))
            elif isinstance(w,QSpinBox):values.append((id(w),w.value()))
            elif isinstance(w,QDateEdit):values.append((id(w),w.date().toString('yyyy-MM-dd')))
            elif isinstance(w,QListWidget):values.append((id(w),tuple(w.item(i).checkState() for i in range(w.count()))))
        return values

    def showEvent(self,event):
        super().showEvent(event)
        if self._baseline is None:self._baseline=self.form_state()

    def reject(self):
        if self._baseline is not None and self.form_state()!=self._baseline:
            choice=QMessageBox.question(self,'Modifications non enregistrées','Abandonner les modifications de ce formulaire ?',
                                       QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)
            if choice!=QMessageBox.Discard:return
        super().reject()

    def report_error(self,error):
        self.error.setText(str(error))
        if error.status not in (401,428):return
        host=self.parentWidget()
        while host is not None and not hasattr(host,'form_auth_error'):host=host.parentWidget()
        if host is not None:
            QDialog.reject(self)
            QTimer.singleShot(0,lambda target=host,exc=error:target.form_auth_error(exc))

    def save(self):
        pass


class Login(Form):
    def __init__(self,api,demo,parent=None):
        super().__init__('Accéder à mon espace','Connectez-vous avec votre compte personnel. Les droits sont vérifiés pour chaque espace.',parent)
        self.api=api
        self.username=QLineEdit();self.username.setPlaceholderText('Votre identifiant')
        self.password=PasswordField()
        self.form.addRow('Identifiant',self.username);self.form.addRow('Mot de passe',self.password)
        self.form.addRow(label('La session reste active jusqu’à la fermeture complète de l’application ou à la déconnexion.','subtitle',True))
        if demo:
            self.form.addRow(label('DÉMONSTRATION\nIdentifiants : admin, alice, bruno ou claire\nMot de passe commun : Demo-2026!','note',True))
        self.buttons.button(QDialogButtonBox.Save).setText('Se connecter')
        self.password.returnPressed.connect(self.save)

    def save(self):
        try:
            self.api.login(self.username.text(),self.password.text());self.password.clear()
            if self.api.user.get('must_change_password'):
                if PasswordChange(self.api,required=True,parent=self).exec()!=QDialog.Accepted:
                    self.api.logout();self.error.setText('Le mot de passe provisoire doit être remplacé pour continuer.');return
            self.accept()
        except Error as e:self.error.setText(str(e))

    def reject(self):
        # Quitter la connexion n’abandonne aucune donnée métier.
        QDialog.reject(self)


class PasswordChange(Form):
    def __init__(self,api,required=False,parent=None):
        super().__init__('Changer mon mot de passe','Remplacez votre mot de passe provisoire pour accéder à vos espaces.' if required else 'Choisissez un mot de passe personnel de 12 caractères minimum.',parent)
        self.api=api
        self.old,self.password,self.confirmation=PasswordField(),PasswordField(),PasswordField()
        self.password.setPlaceholderText('12 caractères minimum')
        for title,w in [('Mot de passe actuel',self.old),('Nouveau mot de passe',self.password),('Confirmation',self.confirmation)]:self.form.addRow(title,w)

    def save(self):
        if self.password.text()!=self.confirmation.text():self.error.setText('Les mots de passe diffèrent.');return
        try:
            result=self.api.request('/change-password',{'old_password':self.old.text(),'password':self.password.text()})
            self.api.user=result.get('user',dict(self.api.user,must_change_password=0))
            for w in (self.old,self.password,self.confirmation):w.clear()
            self.accept()
        except Error as e:self.report_error(e)


class TaskForm(Form):
    def __init__(self,api,detail,task=None,parent=None):
        super().__init__('Modifier la tâche' if task else 'Nouvelle tâche','Dépendance fin → début. Les dates suivantes ne sont pas recalculées automatiquement.',parent)
        self.api,self.detail,self.task=api,detail,task
        self.title=QLineEdit(task['title'] if task else '')
        self.desc=QTextEdit();self.desc.setMaximumHeight(85);self.desc.setPlainText(task['description'] if task else '')
        self.assignee=QComboBox()
        for u in detail['members']:
            if u.get('active',1) or task and task['assignee']==u['id']:
                self.assignee.addItem(u['name']+(' · compte désactivé' if not u.get('active',1) else ''),u['id'])
        if task:self.assignee.setCurrentIndex(self.assignee.findData(task['assignee']))
        self.start,self.end=QDateEdit(),QDateEdit()
        for w,key in [(self.start,'start'),(self.end,'end')]:
            w.setDateRange(QDate(2000,1,1),QDate(2100,12,31));w.setCalendarPopup(True);w.setDisplayFormat('dd/MM/yyyy')
            w.setDate(QDate.fromString(task[key],'yyyy-MM-dd') if task else QDate.currentDate())
        self.status=QComboBox();self.status.addItems(['À faire','En cours','Bloquée','Terminée','Annulée'])
        self.status.setCurrentText(task['status'] if task else 'À faire')
        self.progress=QSpinBox();self.progress.setRange(0,100);self.progress.setSuffix(' %');self.progress.setValue(task['progress'] if task else 0)
        self.doc=QCheckBox('Document obligatoire pour terminer la tâche');self.doc.setChecked(bool(task and task['required_doc']))
        self.pred=QComboBox();self.pred.addItem('Aucune',None)
        for t in detail['tasks']:
            if not t.get('archived') and (not task or task['id']!=t['id']):self.pred.addItem(t['title'],t['id'])
        if task and task['predecessor']:self.pred.setCurrentIndex(self.pred.findData(task['predecessor']))
        self.reminder=QSpinBox();self.reminder.setRange(0,365);self.reminder.setSuffix(' jour(s) avant');self.reminder.setValue(task['reminder_days'] if task else 3)
        self.mail_options='task_mail_options' in getattr(parent,'server_features',())
        self.alert_now=QCheckBox('Alerter maintenant',self);self.alert_now.setChecked(False)
        self.alert_now.setVisible(self.mail_options and not bool(task))
        self.alert_now.setToolTip('Envoyer un seul mail au responsable dès la création, sans attendre la période ou l’heure des rappels.')
        self.frequency=QSpinBox(self);self.frequency.setRange(1,365);self.frequency.setSuffix(' jour(s)');self.frequency.setVisible(self.mail_options)
        self.frequency.setValue(task.get('reminder_interval_days',1) if task else 1)
        self.frequency.setToolTip('Intervalle entre deux relances, pendant la période définie par « Rappel avant échéance ».')
        for title,w in [('Intitulé',self.title),('Consignes',self.desc),('Responsable',self.assignee),('Début',self.start),('Fin',self.end),('Statut',self.status),('Avancement',self.progress),('Document',self.doc),('Tâche préalable',self.pred),('Rappel avant échéance',self.reminder)]:
            self.form.addRow(title,w)
        if self.mail_options:
            if not task:self.form.addRow('',self.alert_now)
            self.form.addRow('Fréquence des relances',self.frequency)
        process = detail['process']
        self.client_fields = {}
        if (process.get('kind') == 'Projet' and process.get('project_type') == 'Client'
                and 'client_planning_details' in getattr(parent, 'server_features', ())):
            for key, title in [('equipment', 'Équipements concernés'), ('actors', 'Acteurs')]:
                field = QLineEdit((task or {}).get(key, ''))
                field.setMaxLength(200)
                field.setEnabled(detail['manager'] and not bool(task and task.get('archived')))
                self.form.addRow(title, field)
                self.client_fields[key] = field
            self.marker = QComboBox()
            for title, value in [('Aucun', ''), ('LDP · Levée de préalable', 'LDP'), ('PA · Point d’arrêt', 'PA')]:
                self.marker.addItem(title, value)
            self.marker.setCurrentIndex(self.marker.findData((task or {}).get('planning_marker', '')))
            self.marker.setEnabled(detail['manager'] and not bool(task and task.get('archived')))
            self.form.addRow('Repère du planning', self.marker)
        if not detail['manager']:
            for w in [self.title,self.desc,self.assignee,self.start,self.end,self.doc,self.pred,self.reminder,self.alert_now,self.frequency]:w.setEnabled(False)
        if task and not detail['manager'] and (task['assignee']!=(api.user or {}).get('id') or not detail.get('can_write',True)):
            self.status.setEnabled(False);self.progress.setEnabled(False);self.buttons.button(QDialogButtonBox.Save).hide()
            self.error.setText('Lecture seule : tâche affectée à un autre collaborateur.')
        if detail['process'].get('archived') or task and task.get('archived'):
            for w in [self.title,self.desc,self.assignee,self.start,self.end,self.doc,self.pred,self.reminder,self.status,self.progress,self.alert_now,self.frequency]:w.setEnabled(False)
            self.buttons.button(QDialogButtonBox.Save).hide();self.error.setText('Archive en lecture seule. Restaurez cet élément pour le modifier.')
        if self.mail_options:
            self.error.setWordWrap(True)
            self.layout.removeItem(self.form)
            content=QWidget();content.setLayout(self.form)
            self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setWidget(content)
            self.layout.insertWidget(self.layout.indexOf(self.error),self.scroll,1)
            self.resize(620,650)
            screen=self.screen()
            if screen:self.setMaximumHeight(max(400,screen.availableGeometry().height()-70))

    def save(self):
        try:
            data={'status':self.status.currentText(),'progress':self.progress.value()}
            if self.detail['manager']:
                data.update(title=self.title.text(),description=self.desc.toPlainText(),assignee=self.assignee.currentData(),
                    start=self.start.date().toString('yyyy-MM-dd'),end=self.end.date().toString('yyyy-MM-dd'),required_doc=self.doc.isChecked(),
                    predecessor=self.pred.currentData(),reminder_days=self.reminder.value())
                if self.client_fields:
                    data.update({key: field.text() for key, field in self.client_fields.items()})
                    data['planning_marker'] = self.marker.currentData()
                if self.mail_options:
                    data['reminder_interval_days']=self.frequency.value()
                    if not self.task:data['alert_now']=self.alert_now.isChecked()
            if self.task:
                data['version']=self.task['version'];path=f"/tasks/{self.task['id']}"
            else:
                data['pid']=self.detail['process']['id'];path='/tasks'
            self.saved_id=self.api.request(path,data)['id'];self.accept()
        except Error as e:self.report_error(e)


class Gantt(QWidget):
    selected=Signal(int)
    edit=Signal(int)
    LEFT,HEADER,ROW=280,72,68
    def __init__(self,tasks):
        super().__init__();self.tasks=tasks;self.active=None
        today=date.today();self.start=min([date.fromisoformat(t['start']) for t in tasks]+[today])-timedelta(days=2)
        self.end=max([date.fromisoformat(t['end']) for t in tasks]+[today+timedelta(days=14)])+timedelta(days=3)
        self.days=(self.end-self.start).days+1;self.DAY=18 if self.days<100 else 12 if self.days<400 else 5
        self.setMinimumSize(self.LEFT+self.days*self.DAY+20,self.HEADER+max(4,len(tasks))*self.ROW)
        self.setMouseTracking(True)

    def x(self,value):
        return self.LEFT+((date.fromisoformat(value) if isinstance(value,str) else value)-self.start).days*self.DAY

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.fillRect(self.rect(),QColor('white'))
        p.fillRect(0,0,self.width(),self.HEADER,QColor('#f4f7fa'));p.setPen(QColor('#677c8d'));p.setFont(QFont('Segoe UI',9,QFont.DemiBold))
        p.drawText(QRectF(20,0,self.LEFT-30,self.HEADER),Qt.AlignVCenter,'TÂCHE / RESPONSABLE')
        months=['JANV.','FÉVR.','MARS','AVR.','MAI','JUIN','JUIL.','AOÛT','SEPT.','OCT.','NOV.','DÉC.']
        for i in range(self.days):
            d=self.start+timedelta(days=i);x=self.LEFT+i*self.DAY
            if d.weekday()>=5:p.fillRect(x,self.HEADER,self.DAY,self.height()-self.HEADER,QColor('#f5f8fa'))
            p.setPen(QColor('#e9eff3'));p.drawLine(x,38,x,self.height());p.setPen(QColor('#617688'))
            if self.DAY>=16 or self.DAY>=12 and d.weekday()==0:
                p.setFont(QFont('Segoe UI',8));p.drawText(QRectF(x,38,self.DAY,28),Qt.AlignCenter,str(d.day))
            if i==0 or (d.weekday()==0 if self.DAY>=12 else d.day==1):
                p.setFont(QFont('Segoe UI',8,QFont.DemiBold));p.drawText(QRectF(x+4,8,135,24),Qt.AlignVCenter,f'{d.day:02d} {months[d.month-1]}')
        positions={}
        for index,t in enumerate(self.tasks):
            y=self.HEADER+index*self.ROW
            if self.active==t['id']:
                p.fillRect(0,y,self.width(),self.ROW,QColor(0,106,123,14));p.fillRect(0,y,4,self.ROW,QColor('#006a7b'))
            p.setPen(QColor('#edf1f4'));p.drawLine(0,y+self.ROW,self.width(),y+self.ROW)
            p.setFont(QFont('Segoe UI',9,QFont.DemiBold));p.setPen(QColor('#263d50'))
            title=p.fontMetrics().elidedText(t['title'],Qt.ElideRight,self.LEFT-60)
            p.drawText(QRectF(20,y+11,self.LEFT-60,23),Qt.AlignVCenter,title)
            p.setFont(QFont('Segoe UI',8));p.setPen(QColor('#718293'))
            p.drawText(QRectF(20,y+34,self.LEFT-62,22),Qt.AlignVCenter,t['assignee_name'])
            if t['doc_count'] or t['required_doc']:
                p.setPen(QPen(QColor('#006a7b' if t['doc_count'] else '#c76d13'),1.4));p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(self.LEFT-35,y+17,13,17),2,2)
                p.drawLine(self.LEFT-32,y+23,self.LEFT-25,y+23);p.drawLine(self.LEFT-32,y+27,self.LEFT-25,y+27)
                p.drawText(QRectF(self.LEFT-40,y+36,25,18),Qt.AlignCenter,str(t['doc_count']) if t['doc_count'] else '!')
            positions[t['id']]=(self.x(t['start'])+3,y+22,max(8,self.x(t['end'])-self.x(t['start'])+self.DAY-6))
        p.setPen(QPen(QColor('#9cabb7'),1.3));p.setBrush(Qt.NoBrush)
        for t in self.tasks:
            if t['predecessor'] not in positions:continue
            ax,ay,aw=positions[t['predecessor']];bx,by,_=positions[t['id']]
            path=QPainterPath(QPointF(ax+aw,ay+12));path.lineTo(ax+aw+9,ay+12);path.lineTo(ax+aw+9,by+12);path.lineTo(bx-2,by+12);p.drawPath(path)
            p.drawLine(QPointF(bx-6,by+8),QPointF(bx-2,by+12));p.drawLine(QPointF(bx-6,by+16),QPointF(bx-2,by+12))
        for t in self.tasks:
            x,y,w=positions[t['id']]
            color=QColor('#94a3b8' if t['status']=='Annulée' else '#20948b' if t['status']=='Terminée' else '#c76d13' if t['status']=='Bloquée' else '#ce5860' if t['end']<str(date.today()) else '#006a7b' if t['status']=='En cours' else '#426d95')
            pale=QColor(color);pale.setAlpha(65);p.setPen(Qt.NoPen);p.setBrush(pale);p.drawRoundedRect(QRectF(x,y,w,26),5,5)
            p.setBrush(color);p.drawRoundedRect(QRectF(x,y,max(6,w*t['progress']/100),26),5,5)
            if w>38:
                p.setPen(QColor('white' if t['progress']>55 else '#244557'));p.setFont(QFont('Segoe UI',8,QFont.DemiBold))
                p.drawText(QRectF(x+5,y,w-10,26),Qt.AlignCenter,f"{t['progress']} %")
        today_x=self.x(date.today())+self.DAY/2;p.setPen(QPen(QColor('#c76d13'),1.6,Qt.DashLine))
        p.drawLine(QPointF(today_x,self.HEADER),QPointF(today_x,self.height()))
        p.setPen(QColor('#dbe5eb'));p.drawLine(self.LEFT,0,self.LEFT,self.height())
        if not self.tasks:
            p.setPen(QColor('#718293'));p.drawText(QRectF(self.LEFT+20,self.HEADER+30,500,60),'Aucune tâche. Le coordinateur peut créer le premier élément du planning.')

    def at(self,point):
        index=int((point.y()-self.HEADER)//self.ROW)
        return self.tasks[index] if point.y()>=self.HEADER and 0<=index<len(self.tasks) else None

    def mousePressEvent(self,e):
        t=self.at(e.position())
        if t:self.active=t['id'];self.update();self.selected.emit(t['id'])

    def mouseDoubleClickEvent(self,e):
        t=self.at(e.position())
        if t:self.edit.emit(t['id'])

    def mouseMoveEvent(self,e):
        t=self.at(e.position());self.setCursor(Qt.PointingHandCursor if t else Qt.ArrowCursor)
        if t:self.setToolTip(f"{t['title']}\n{t['start']} → {t['end']}\n{t['status']} · {t['progress']} %\n{t['doc_count']} document(s)\nDouble-cliquez pour la fiche.")
