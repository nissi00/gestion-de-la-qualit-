"""Formulaire dynamique de création et de modification des espaces."""
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QLineEdit, QTextEdit
from widgets import Form, label
from space_fields import PROCESS_FAMILIES, PROJECT_TYPES, SPACE_KINDS, space_kind_label


class SpaceForm(Form):
    def __init__(self, api, process=None, supports_details=True, parent=None, parent_process=None):
        super().__init__('Modifier l’espace' if process else 'Créer un espace',
            'La description apparaît sur une carte visible par tous : utilisez un texte non confidentiel.', parent)
        self.api, self.process, self.supports_details = api, process, supports_details
        self.setMinimumWidth(620)
        self.title = QLineEdit(process['title'] if process else '')
        self.kind = QComboBox()
        for kind in SPACE_KINDS:self.kind.addItem(space_kind_label(kind),kind)
        self.desc = QTextEdit(); self.desc.setMaximumHeight(85)
        if process:
            self.kind.setCurrentIndex(max(0,self.kind.findData(process['kind']))); self.desc.setPlainText(process['description'])
        self.nature = QComboBox(); self.nature.addItems(PROJECT_TYPES)
        self.nature.setCurrentText((process or {}).get('project_type') or 'Interne')
        self.case_number = QLineEdit((process or {}).get('case_number', '')); self.case_number.setMaxLength(100)
        self.project_start = QDateEdit(); self.project_start.setCalendarPopup(True)
        self.project_start.setDateRange(QDate(1, 1, 1), QDate(9999, 12, 31)); self.project_start.setDisplayFormat('dd/MM/yyyy')
        self.project_start.setDate(QDate.fromString(process['project_start'], 'yyyy-MM-dd')
            if process and process.get('project_start') else QDate.currentDate())
        self.family = QComboBox(); self.family.addItem('Non renseignée', '')
        for family in PROCESS_FAMILIES: self.family.addItem(family, family)
        self.family.setCurrentIndex(max(0, self.family.findData((process or {}).get('process_family', ''))))
        self.owner = QComboBox()
        current_user=getattr(api,'user',None)
        personal_creation=bool(not process and current_user and not current_user['admin'])
        users=[current_user] if personal_creation else api.request('/users')
        for user in users:
            if user.get('active', 1): self.owner.addItem(user['name'], user['id'])
        if process: self.owner.setCurrentIndex(self.owner.findData(process['owner_id']))
        elif current_user:self.owner.setCurrentIndex(self.owner.findData(current_user['id']))
        self.owner.setEnabled(not personal_creation)
        self.parent_space = QComboBox(); self.parent_space.addItem('Aucun — espace autonome', None)
        for card in api.request('/cards'):
            if current_user and not current_user['admin'] and not card.get('can_manage',True) and card['id']!=(process or {}).get('parent_id'):continue
            if not process or card['id'] != process['id']: self.parent_space.addItem(card['title'], card['id'])
        if process: self.parent_space.setCurrentIndex(max(0, self.parent_space.findData(process['parent_id'])))
        elif parent_process:
            self.kind.setCurrentIndex(self.kind.findData('Sous-processus'))
            self.parent_space.setCurrentIndex(max(0,self.parent_space.findData(parent_process['id'])))
        for name, widget in [('Nom', self.title), ('Type', self.kind), ('Nature du projet', self.nature),
                ('Numéro d’affaire *', self.case_number), ('Début du projet *', self.project_start),
                ('Famille du processus', self.family), ('Description publique (facultative)', self.desc),
                ('Coordinateur', self.owner), ('Rattachement', self.parent_space)]:
            self.form.addRow(name, widget)
        if not supports_details:
            self.form.addRow(label('Mettez à jour le serveur pour activer les projets clients et les familles de processus.', 'note', True))
        self.kind.currentTextChanged.connect(self.update_fields)
        self.nature.currentTextChanged.connect(self.update_fields)
        self.update_fields()

    def update_fields(self, *_):
        project = self.kind.currentText() == 'Projet'
        client = project and self.nature.currentText() == 'Client'
        for widget, visible in [(self.nature, project), (self.case_number, client),
                (self.project_start, client), (self.family, not project)]:
            self.form.setRowVisible(widget, bool(self.supports_details and visible))
            widget.setEnabled(bool(self.supports_details and visible))

    def save(self):
        from core import Error
        try:
            data = dict(title=self.title.text(), kind=self.kind.currentData(), description=self.desc.toPlainText(),
                owner_id=self.owner.currentData(), parent_id=self.parent_space.currentData())
            if self.supports_details:
                data.update(project_type=self.nature.currentText(), case_number=self.case_number.text(),
                    project_start=self.project_start.date().toString('yyyy-MM-dd'), process_family=self.family.currentData())
            path = f'/processes/{self.process["id"]}' if self.process else '/processes'
            self.saved_id = self.api.request(path, data)['id']
            self.accept()
        except Error as exc:
            self.report_error(exc)
