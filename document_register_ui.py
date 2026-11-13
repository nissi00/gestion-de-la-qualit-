"""Documents affectés exclusivement à un espace, issus de la Liste Maître commune."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
                              QDialog, QDialogButtonBox, QMenu, QApplication)

from core import Error
from document_naming import document_name
from quality_ui import readonly_table, RegisterItem, table_state, restore_table
from register_ui import master_text
from widgets import Form, button, label


def master_columns(structure):
    sheet = next(s for s in structure['layout']['sheets'] if s['id'] == 'native-master')
    return [dict(c, label='Nom') if c['id']=='title' and c['label'] in ('Intitulé','Intitulé du document')
            else dict(c) for c in sheet['columns']]


def fill_master(widget, documents, structure, selection_pid=None):
    columns = master_columns(structure)
    selectable = selection_pid is not None
    captions = (['Sélection'] if selectable else []) + [c['label'] for c in columns]
    sorting = widget.isSortingEnabled(); widget.setSortingEnabled(False)
    widget.setColumnCount(len(captions)); widget.setHorizontalHeaderLabels(captions)
    widget.setRowCount(len(documents))
    for row, doc in enumerate(documents):
        extras = structure['native_values'].get(str(doc['id']), {})
        offset = 1 if selectable else 0
        if selectable:
            choice = RegisterItem('',(False,'')); choice.setData(Qt.UserRole,doc['id'])
            assigned = doc['pid'] is not None
            choice.setFlags(Qt.ItemIsSelectable | (Qt.ItemIsEnabled|Qt.ItemIsUserCheckable if not assigned else Qt.NoItemFlags))
            choice.setCheckState(Qt.Checked if doc['pid']==selection_pid else Qt.Unchecked)
            choice.setToolTip('Déjà présent dans cet espace.' if doc['pid']==selection_pid else
                              'Déjà affecté à un autre espace.' if assigned else 'Disponible pour cet espace.')
            widget.setItem(row,0,choice)
        for index, column in enumerate(columns):
            value = master_text(doc,column,extras)
            raw = doc.get(column['id'],'') if column.get('native') else extras.get(column['id'],'')
            key = (bool(raw), raw if isinstance(raw,(int,float)) else str(raw).casefold())
            item = RegisterItem(value,key); item.setToolTip(value)
            item.setData(Qt.UserRole,doc['id']); item.setFlags(Qt.ItemIsSelectable|Qt.ItemIsEnabled)
            widget.setItem(row,index+offset,item)
        widget.setRowHeight(row,38)
    for index,column in enumerate(columns):
        widget.setColumnWidth(index+int(selectable),290 if column['id'] in ('title','location') else 155)
    if selectable: widget.setColumnWidth(0,90)
    widget.setSortingEnabled(sorting)


class DocumentSelection(Form):
    def __init__(self, api, pid, parent=None):
        super().__init__('Ajouter des documents','Sélectionnez les documents disponibles dans la Liste Maître.',parent)
        self.api,self.pid = api,pid
        self.setMinimumSize(1050,620)
        snapshot = api.request('/quality'); self.documents = snapshot['documents']
        self.structure = api.request('/quality/structure')
        self.search = QLineEdit(); self.search.setPlaceholderText('Rechercher dans la Liste Maître…')
        self.form.addRow(self.search)
        self.documents_table = readonly_table([], 'document_selection',1)
        self.documents_table.setMinimumHeight(360)
        fill_master(self.documents_table,self.documents,self.structure,pid)
        self.form.addRow(self.documents_table)
        self.form.addRow(label('Les documents déjà affectés sont indisponibles pour un autre espace.','subtitle',True))
        self.buttons.button(QDialogButtonBox.Save).setText('Ajouter')
        self.search.textChanged.connect(self.filter_rows)

    def filter_rows(self, query):
        for row in range(self.documents_table.rowCount()):
            text = ' '.join(self.documents_table.item(row,col).text() for col in range(1,self.documents_table.columnCount()))
            self.documents_table.setRowHidden(row,query.casefold() not in text.casefold())

    def save(self):
        ids = [self.documents_table.item(row,0).data(Qt.UserRole)
               for row in range(self.documents_table.rowCount())
               if self.documents_table.item(row,0).checkState()==Qt.Checked
               and self.documents_table.item(row,0).flags() & Qt.ItemIsEnabled]
        try:
            self.api.request(f'/processes/{self.pid}/document-register',dict(document_ids=ids))
            self.accept()
        except Error as error:
            self.report_error(error)


class DocumentRegisterPanel(QWidget):
    changed = Signal()
    def __init__(self, api, pid, parent=None):
        super().__init__(parent)
        self.api,self.pid = api,pid; self.snapshot = {}
        layout = QVBoxLayout(self); layout.setContentsMargins(12,12,12,12)
        actions = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText('Rechercher un document de cet espace…')
        actions.addWidget(self.search,1)
        self.add_button = button('Ajouter des documents',self.add_documents,True)
        actions.addWidget(self.add_button); actions.addWidget(button('Actualiser',self.reload))
        layout.addLayout(actions)
        self.notice = label('','subtitle',True); layout.addWidget(self.notice)
        self.error = label('','error',True); self.error.hide(); layout.addWidget(self.error)
        self.documents_table = readonly_table([], 'space_document_register')
        self.documents_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.documents_table.customContextMenuRequested.connect(self.document_context_menu)
        layout.addWidget(self.documents_table,1)
        self.search.textChanged.connect(self.render)
        self.reload()

    def reload(self):
        try:
            self.snapshot = self.api.request(f'/processes/{self.pid}/document-register')
            self.add_button.setEnabled(self.snapshot['can_edit'])
            self.notice.setText('Documents issus de la Liste Maître · Affectation exclusive à cet espace'+
                                (' · Lecture seule' if not self.snapshot['can_edit'] else ''))
            self.error.hide(); self.render()
            return True
        except Error as error:
            self.report_error(error)
            return False

    def render(self, *_):
        if not self.snapshot: return
        previous = table_state(self.documents_table)
        query = self.search.text().casefold()
        rows = [d for d in self.snapshot['documents'] if query in
                (' '.join(str(v) for v in d.values())+' '+document_name(d)+' '+
                 str(self.snapshot['structure']['native_values'].get(str(d['id']),{}))).casefold()]
        fill_master(self.documents_table,rows,self.snapshot['structure'])
        restore_table(self.documents_table,previous)

    def add_documents(self):
        if not self.snapshot.get('can_edit'): return
        try:
            dialog = DocumentSelection(self.api,self.pid,self)
            if dialog.exec()==QDialog.Accepted:
                self.reload(); self.changed.emit()
        except Error as error:
            self.report_error(error)

    def document_context_menu(self, point):
        index = self.documents_table.indexAt(point)
        if not index.isValid(): return
        did = self.documents_table.item(index.row(),index.column()).data(Qt.UserRole)
        doc = next((d for d in self.snapshot.get('documents',[]) if d['id']==did),None)
        if doc:
            menu = QMenu(self)
            action = menu.addAction('Copier le nom complet')
            action.triggered.connect(lambda: QApplication.clipboard().setText(document_name(doc)))
            menu.exec(self.documents_table.viewport().mapToGlobal(point))

    def get_state(self):
        return dict(search=self.search.text(),table=table_state(self.documents_table))

    def restore_state(self,state):
        self.search.setText(state.get('search',''))
        restore_table(self.documents_table,state.get('table',{}))

    def report_error(self,error):
        self.error.setText(str(error)); self.error.show()
        if error.status in (401,428):
            self.snapshot={}; self.documents_table.setRowCount(0); self.add_button.setEnabled(False)
            parent=self.parentWidget()
            while parent:
                if hasattr(parent,'form_auth_error'):
                    parent.form_auth_error(error); break
                parent=parent.parentWidget()
