"""Registre qualité : métadonnées et révisions, sans dépôt de fichiers métier."""
from collections import Counter
from datetime import date, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout, QScrollArea,
    QTabWidget, QLineEdit, QTextEdit, QComboBox, QCheckBox, QSpinBox,
    QDialog, QDialogButtonBox, QMessageBox, QFileDialog, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QApplication, QTableWidget, QListWidget, QListWidgetItem, QMenu,
)

from core import Error
from quality import next_index
from document_naming import document_name, DOCUMENT_REQUIRED
from widgets import Form, label, button, table, panel


STATUSES = ['En vigueur', 'En rédaction', 'En approbation', 'En vérification', 'Obsolète']
DOCUMENT_COLUMNS = [
    ('reference', 'Référence'), ('display_name', 'Nom'), ('doc_type', 'Type'),
    ('process_code', 'Processus'), ('number', 'N°'), ('indice', 'Indice'),
    ('effect_date', "Date d’effet"), ('writer', 'Rédacteur'),
    ('verifier', 'Vérificateur'), ('approver', 'Approbateur'), ('status', 'Statut'),
    ('classification', 'Classification'), ('review_date', 'Prochaine revue'),
    ('review_alert', 'Alerte revue'), ('location', 'Emplacement GED / lien'),
]
HISTORY_COLUMNS = [
    ('reference', 'Référence'), ('title', 'Intitulé'), ('indice', 'Indice'),
    ('effect_date', "Date d’effet"), ('nature', 'Nature de la modification'),
    ('reason', 'Motif'), ('writer', 'Rédacteur'), ('verifier', 'Vérificateur'), ('approver', 'Approbateur'),
    ('actor_name', 'Saisi par'), ('created_at', 'Date de saisie'),
]


def day(value):
    if not value:
        return ''
    try:
        return date.fromisoformat(str(value)).strftime('%d/%m/%Y')
    except ValueError:
        return str(value)


def iso_date(value):
    """Saisie française ou ISO ; seul le contrat API utilise la forme ISO."""
    value = value.strip()
    if not value:
        return ''
    if '/' in value:
        return datetime.strptime(value, '%d/%m/%Y').date().isoformat()
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Date invalide')
    return parsed.isoformat()


def text_value(value):
    return '' if value is None else str(value)


def combo(values, value='', empty=True, editable=False):
    result = QComboBox()
    result.setEditable(editable)
    if empty:
        result.addItem('')
    for item in values:
        item = text_value(item)
        if result.findText(item) < 0:
            result.addItem(item)
    if value and result.findText(str(value)) < 0:
        result.addItem(str(value))
    result.setCurrentText(text_value(value))
    return result


def register_people(snapshot):
    if 'directory_people' in snapshot:
        return [person['name'] for person in snapshot['directory_people']]
    return snapshot['settings']['catalogs'].get('people', [])
def person_combo(snapshot, document, role):
    name = document.get(role) or ''
    people = snapshot.get('directory_people')
    if people is None:
        return combo(register_people(snapshot), name)

    field = QComboBox()
    field.addItem('', None)
    for person in people:
        field.addItem(person['name'], person['id'])

    saved_id = document.get(f'{role}_user_id')
    index = field.findData(saved_id) if saved_id is not None else -1
    if index < 0 and (name or saved_id is not None):
        # Conserver la valeur existante, même sans compte actif associé.
        field.addItem(name, saved_id)
        index = field.count() - 1

    field.setCurrentIndex(max(0, index))
    return field
def coded_combo(values, selected=''):
    result = QComboBox()
    result.addItem('Choisir…', '')
    for row in values:
        code = text_value(row.get('code'))
        result.addItem(f"{code} · {row.get('label', '')}", code)
    if selected and result.findData(selected) < 0:
        result.addItem(selected, selected)
    result.setCurrentIndex(max(0, result.findData(selected)))
    return result


class RegisterItem(QTableWidgetItem):
    """La présentation française est indépendante de la valeur de tri."""
    def __init__(self, text, sort_key):
        super().__init__(text)
        self.sort_key = sort_key

    def __lt__(self, other):
        if isinstance(other, RegisterItem):
            return self.sort_key < other.sort_key
        return super().__lt__(other)


def readonly_table(columns, name, sort_column=0, sort_order=Qt.AscendingOrder):
    result = table([caption for _, caption in columns], [])
    result.setObjectName(name)
    result.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    result.horizontalHeader().setStretchLastSection(False)
    result.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    result.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    for i, (key, _) in enumerate(columns):
        result.setColumnWidth(i, 290 if key in ('title', 'nature', 'location') else 155)
    result.horizontalHeader().setSortIndicator(sort_column, sort_order)
    result.setSortingEnabled(True)
    return result


def fill_table(widget, columns, rows):
    sorting = widget.isSortingEnabled()
    widget.setSortingEnabled(False)
    widget.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, (key, _) in enumerate(columns):
            value = row.get(key, '')
            sort_key = (bool(value), text_value(value).casefold())
            if key in ('effect_date', 'review_date'):
                sort_key = (bool(value), text_value(value))
                value = day(value)
            elif key == 'number':
                sort_key = (value is not None and value != '', int(value or 0))
            item = RegisterItem(text_value(value), sort_key)
            item.setToolTip(text_value(value))
            if j == 0:
                item.setData(Qt.UserRole, row.get('id'))
            widget.setItem(i, j, item)
        widget.setRowHeight(i, 38)
    number_column = next((i for i, (key, _) in enumerate(columns) if key == 'number'), None)
    if number_column is not None:
        widget.setColumnHidden(number_column, True)
    widget.setSortingEnabled(sorting)


def table_state(widget):
    row = widget.currentRow()
    item = widget.item(row, 0) if row >= 0 else None
    return dict(key=item.data(Qt.UserRole) if item else None,
                row=row, v=widget.verticalScrollBar().value(),
                h=widget.horizontalScrollBar().value(),
                sort_column=widget.horizontalHeader().sortIndicatorSection(),
                sort_order=widget.horizontalHeader().sortIndicatorOrder().value)


def restore_table(widget, state):
    column = state.get('sort_column')
    if isinstance(column, int) and 0 <= column < widget.columnCount():
        widget.sortItems(column, Qt.SortOrder(state.get('sort_order', Qt.AscendingOrder.value)))
    row = state.get('row', -1)
    if state.get('key') is not None:
        row = next((i for i in range(widget.rowCount())
                    if widget.item(i, 0).data(Qt.UserRole) == state['key']), -1)
    widget.clearSelection()
    if 0 <= row < widget.rowCount():
        widget.setCurrentCell(row, 0)
    else:
        widget.setCurrentCell(-1, -1)
    widget.verticalScrollBar().setValue(state.get('v', 0))
    widget.horizontalScrollBar().setValue(state.get('h', 0))


def scroll_page():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(12)
    scroll.setWidget(content)
    return scroll, layout


class QualityForm(Form):
    """Le formulaire partagé garde ses boutons ; seul le corps défile ici."""
    def __init__(self, title, subtitle, owner):
        super().__init__(title, subtitle, owner)
        self.owner = owner
        self.layout.removeItem(self.form)
        content = QWidget()
        content.setLayout(self.form)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(content)
        self.layout.insertWidget(self.layout.indexOf(self.error), self.scroll, 1)
        self.resize(720, 620)
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            self.setMaximumHeight(max(400, available.height() - 70))
        self.setMinimumWidth(530)

    def form_state(self):
        state = super().form_state()
        for widget in self.findChildren(QTableWidget):
            state.append((id(widget), tuple(tuple(
                widget.item(row, col).text() if widget.item(row, col) else ''
                for col in range(widget.columnCount())) for row in range(widget.rowCount()))))
        return state

    def report_error(self, error):
        if getattr(error, 'status', None) in (401, 428):
            self.owner.clear_private()
        elif getattr(error, 'status', None) == 403:
            self.owner.report_error(error)
            QDialog.reject(self)
            return
        super().report_error(error)

    def post(self, suffix, payload):
        try:
            result = self.owner.api.request(self.owner.endpoint + suffix, payload)
            self.saved_id = result.get('id')
            self.accept()
            return True
        except Error as error:
            self.report_error(error)
        except OSError as error:
            self.report_error(Error(f'Serveur indisponible : {error}', 503))
        return False


def task_choices(tasks, selected):
    result = QListWidget()
    result.setMinimumHeight(130)
    result.setMaximumHeight(220)
    selected = set(selected)
    for task in tasks:
        item = QListWidgetItem(task['title'] + (' · archivée' if task.get('archived') else ''))
        item.setData(Qt.UserRole, task['id'])
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if task['id'] in selected else Qt.Unchecked)
        if not task.get('can_link', False):
            item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            item.setToolTip('Seuls le responsable de la tâche, le coordinateur et l’administrateur peuvent changer ce lien.')
        result.addItem(item)
    if not tasks:
        result.setToolTip('Aucune tâche dans cet espace. Vous pouvez enregistrer sans association.')
    return result


def checked_ids(widget):
    return [widget.item(i).data(Qt.UserRole) for i in range(widget.count())
            if widget.item(i).checkState() == Qt.Checked]


class DocumentForm(QualityForm):
    def __init__(self, owner, document=None):
        self.document = document
        current = document or {}
        super().__init__('Modifier la fiche' if document else 'Nouveau document',
                         'Le numéro est attribué à l’enregistrement. Les fichiers restent sur le serveur commun.', owner)
        catalogs = owner.snapshot.get('settings', {}).get('catalogs', {})
        if document:
            self.form.addRow('Référence actuelle', label(current.get('reference', '')))
            self.form.addRow('N°', label(current.get('number', '')))
        self.doc_type = coded_combo(catalogs.get('types', []), current.get('doc_type', ''))
        self.process_code = coded_combo(catalogs.get('processes', []), current.get('process_code', ''))
        self.title = QLineEdit(current.get('title', ''))
        self.indice = QLineEdit(text_value(current.get('indice', '')))
        self.indice.setEnabled(not bool(document))
        self.automatic_effect_date = 'automatic_effect_date' in owner.snapshot.get('features', [])
        if not self.automatic_effect_date:
            self.effect_date = QLineEdit(day(current.get('effect_date', '')))
            self.effect_date.setPlaceholderText('jj/mm/aaaa')
        self.writer = person_combo(owner.snapshot, current, 'writer')
        self.verifier = person_combo(owner.snapshot, current, 'verifier')
        self.approver = person_combo(owner.snapshot, current, 'approver')
        self.status = combo(catalogs.get('statuses', STATUSES), current.get('status', ''))
        self.review_period = None
        if 'document_review_period' in owner.snapshot.get('features', []):
            global_period = owner.snapshot.get('settings', {}).get('review_months', 36)
            self.review_period = QSpinBox()
            self.review_period.setRange(0, 1200)
            self.review_period.setSuffix(' mois')
            self.review_period.setSpecialValueText(f'Générale ({global_period} mois)')
            self.review_period.setValue(int(current.get('review_months_override') or 0))
        self.classification = combo(catalogs.get('classifications', []), current.get('classification', ''))
        self.location = QLineEdit(current.get('location', ''))
        self.location.setPlaceholderText(r'\\serveur\partage\dossier\document.docx')
        for caption, field in [
            ('Type *', self.doc_type), ('Processus *', self.process_code),
            ('Nom *', self.title), ('Indice *', self.indice),
            ('Rédacteur *', self.writer),
            ('Vérificateur *', self.verifier), ('Approbateur *', self.approver), ('Statut *', self.status),
            ('Classification *', self.classification), ('Emplacement GED / lien *', self.location),
        ]:
            if field is not self.verifier or 'document_verifier' in owner.snapshot.get('features', []):
                self.form.addRow(caption, field)
        if self.review_period is not None:
            self.form.addRow('Périodicité de revue', self.review_period)
            self.form.addRow(label('Laissez « Générale » pour suivre le réglage commun ; définissez un nombre de mois pour cette fiche uniquement.', 'subtitle', True))
        if not self.automatic_effect_date:self.form.addRow("Date d’effet *",self.effect_date)
        self.task_links = None
        if 'registry_task_links' in owner.snapshot.get('features', []):
            browse = button('Choisir le fichier partagé…', self.browse_location)
            self.form.addRow('', browse)
            if document:
                tasks = [t for t in owner.snapshot.get('tasks', [])
                         if owner.pid is not None or t.get('pid') == current.get('pid')]
                self.task_links = task_choices(tasks, current.get('task_ids', []))
                self.form.addRow('Tâches associées (facultatif)', self.task_links)
                self.form.addRow(label('Décochez pour retirer un lien. Les tâches grisées sont en lecture seule.', 'subtitle', True))
        if document:
            self.form.addRow(label('L’indice se modifie par « Nouvelle révision ». La date d’effet est renseignée automatiquement.' if self.automatic_effect_date else 'L’indice se modifie par « Nouvelle révision ». La date d’effet peut être corrigée ici.', 'subtitle', True))
        self.buttons.button(QDialogButtonBox.Save).setEnabled(owner.can_edit)
        if hasattr(owner, 'structure'):
            owner.structure.form_fields(self, document)

    def browse_location(self):
        name, _ = QFileDialog.getOpenFileName(self, 'Fichier du serveur commun', self.location.text())
        if name:
            try:
                from shared_files import portable_path
                self.location.setText(portable_path(name))
            except Error as error:
                self.report_error(error)

    def save(self):
        if not self.owner.can_edit:
            self.error.setText('Ce registre est en lecture seule.')
            return
        payload = dict(
            doc_type=self.doc_type.currentData(), process_code=self.process_code.currentData(),
            title=self.title.text().strip(),
            writer=self.writer.currentText().strip(), approver=self.approver.currentText().strip(),
            status=self.status.currentText(), classification=self.classification.currentText(),
            location=self.location.text().strip(),
        )
        payload['indice'] = self.indice.text().strip()
        if self.review_period is not None:
            payload['review_months_override'] = self.review_period.value() or None
        if 'document_verifier' in self.owner.snapshot.get('features', []):
            payload['verifier'] = self.verifier.currentText().strip()
        if self.task_links is not None:
            payload['task_ids'] = checked_ids(self.task_links)
        if ('registry_task_links' in self.owner.snapshot.get('features', []) and payload['location']
                and payload['location'] != (self.document or {}).get('location', '')):
            try:
                from shared_files import portable_path
                payload['location'] = portable_path(payload['location'])
            except Error as error:
                self.report_error(error)
                return
        required = dict(DOCUMENT_REQUIRED)
        if not self.automatic_effect_date:
            required['effect_date'] = 'Date d’effet'
            payload['effect_date'] = self.effect_date.text().strip()
        missing = [caption for key, caption in required.items()
                   if (key != 'verifier' or 'document_verifier' in self.owner.snapshot.get('features', []))
                   and not str(payload.get(key, '') or '').strip()]
        if missing:
            self.error.setText('Champs obligatoires : ' + ', '.join(missing) + '.')
            return
        if not self.automatic_effect_date:
            try:
                payload['effect_date'] = iso_date(payload['effect_date'])
            except ValueError:
                self.error.setText('Saisissez une date d’effet valide (jj/mm/aaaa).')
                return
        if 'document_names' in self.owner.snapshot.get('features', []):
            payload['name'] = payload['title']
            payload['complete_document'] = True
        suffix = '/documents'
        if self.document:
            payload.pop('indice', None)
            payload['version'] = self.document['version']
            suffix += '/' + str(self.document['id'])
            changed = any(payload[k] != self.document[k] for k in ('doc_type', 'process_code'))
            if changed:
                answer = QMessageBox.question(self, 'Changer la référence',
                    'Le changement du type ou du processus modifiera la référence. '
                    'Un numéro sera attribué dans le nouveau couple type/processus et l’ancienne référence restera dans l’historique. Continuer ?',
                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
                if answer != QMessageBox.Yes:
                    return
                payload['confirm_reference_change'] = True
        else:
            payload['indice'] = self.indice.text().strip()
        try:
            if hasattr(self.owner, 'structure'):
                self.owner.structure.form_payload(self, payload)
        except Error as error:
            self.report_error(error)
            return
        if 'directory_people' in self.owner.snapshot:
            payload['writer_user_id'] = self.writer.currentData()
            payload['verifier_user_id'] = self.verifier.currentData()
            payload['approver_user_id'] = self.approver.currentData()
        self.post(suffix, payload)
class RevisionForm(QualityForm):
    def __init__(self, owner, document):
        self.document = document
        super().__init__('Nouvelle révision',
                         'Indiquez les modifications faites dans Word et les personnes intervenues.', owner)
        catalogs = owner.snapshot.get('settings', {}).get('catalogs', {})
        self.form.addRow('Référence', label(document['reference']))
        self.form.addRow('Intitulé', label(document.get('title', ''), wrap=True))
        self.form.addRow('Situation actuelle', label(
            f"Indice {document.get('indice', '')} · {day(document.get('effect_date'))} · {document.get('status', '')}", wrap=True))
        self.indice = QLineEdit(next_index(document.get('indice', '')))
        self.automatic_effect_date = 'automatic_effect_date' in owner.snapshot.get('features', [])
        if not self.automatic_effect_date:
            self.effect_date = QLineEdit(day(str(date.today())))
            self.effect_date.setPlaceholderText('jj/mm/aaaa')
        self.status = QComboBox()
        self.status.addItem('Choisir le nouveau statut…', '')
        for value in catalogs.get('statuses', STATUSES):
            self.status.addItem(value, value)
        self.nature = QTextEdit()
        self.nature.setMaximumHeight(100)
        self.reason = combo(catalogs.get('reasons', []))
        self.writer = person_combo(owner.snapshot, document, 'writer')
        self.verifier = person_combo(owner.snapshot, document, 'verifier')
        self.approver = person_combo(owner.snapshot, document, 'approver')
        for caption, field in [
            ('Nouvel indice *', self.indice),
            ('Nouveau statut *', self.status), ('Nature de la modification *', self.nature),
            ('Motif *', self.reason), ('Rédacteur *', self.writer), ('Vérificateur', self.verifier), ('Approbateur *', self.approver),
        ]:
            if field is not self.verifier or 'document_verifier' in owner.snapshot.get('features', []):
                self.form.addRow(caption, field)
        if not self.automatic_effect_date:self.form.addRow("Date d’effet *",self.effect_date)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(owner.can_edit)

    def save(self):
        if not self.owner.can_edit:
            self.error.setText('Ce registre est en lecture seule.')
            return
        payload = dict(indice=self.indice.text().strip(),
                       status=self.status.currentData(), nature=self.nature.toPlainText().strip(),
                       reason=self.reason.currentText().strip(), writer=self.writer.currentText().strip(),
                       approver=self.approver.currentText().strip(), version=self.document['version'])
        if 'document_verifier' in self.owner.snapshot.get('features', []):
            payload['verifier'] = self.verifier.currentText().strip()
        required = ['indice', 'status', 'nature', 'reason', 'writer', 'approver']
        if not self.automatic_effect_date:
            payload['effect_date'] = self.effect_date.text().strip();required.append('effect_date')
        if not all(payload[k] for k in required):
            self.error.setText('Renseignez l’indice, le nouveau statut, la nature, le motif, le rédacteur et l’approbateur.')
            return
        if payload['indice'] == text_value(self.document.get('indice')):
            self.error.setText('Le nouvel indice doit différer de l’indice actuel.')
            return
        if not self.automatic_effect_date:
            try:
                payload['effect_date'] = iso_date(payload['effect_date'])
            except ValueError:
                self.error.setText('Saisissez une date d’effet valide (jj/mm/aaaa).')
                return
        if 'directory_people' in self.owner.snapshot:
            payload['writer_user_id'] = self.writer.currentData()
            payload['verifier_user_id'] = self.verifier.currentData()
            payload['approver_user_id'] = self.approver.currentData()        
        self.post('/documents/' + str(self.document['id']) + '/revisions', payload)


class SettingsForm(QualityForm):
    def __init__(self, owner):
        super().__init__('Données d’entrée et page de garde',
                         'Les modifications sont appliquées à l’enregistrement. Les codes déjà utilisés sont protégés par le serveur.', owner)
        settings = owner.snapshot.get('settings', {})
        catalogs = settings.get('catalogs', {})
        self.review_months = QSpinBox()
        self.review_months.setRange(1, 1200)
        self.review_months.setSuffix(' mois')
        self.review_months.setValue(settings.get('review_months', 36))
        self.form.addRow('Périodicité des revues', self.review_months)
        self.catalog_tabs = QTabWidget()
        self.catalog_tabs.setUsesScrollButtons(True)
        self.catalog_tabs.setMinimumHeight(290)
        self.catalog_tables = {}
        definitions = [('processes', 'Processus', True), ('types', 'Types', True),
                       ('statuses', 'Statuts', False), ('classifications', 'Classifications', False),
                       ('reasons', 'Motifs', False), ('people', 'Personnes', False)]
        for key, title, coded in definitions:
            page = QWidget()
            layout = QVBoxLayout(page)
            if key == 'people' and 'directory_people' in owner.snapshot:
                rows = [
                    [person['name'], person.get('job_title') or '']
                    for person in owner.snapshot['directory_people']
                ]
                widget = table(['Nom', 'Fonction'], rows)
                widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
                layout.addWidget(widget)
                layout.addWidget(label(
                    'Les noms et les fonctions se modifient dans Administration → Comptes.',
                    'subtitle', True
                ))
                self.catalog_tabs.addTab(page, title)
                continue            
            values = catalogs.get(key, STATUSES if key == 'statuses' else [])
            rows = [[row.get('code', ''), row.get('label', '')] for row in values] if coded else [[row] for row in values]
            widget = table(['Code', 'Libellé'] if coded else ['Valeur'], rows)
            widget.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
            widget.setMinimumHeight(175)
            widget.setSelectionBehavior(QAbstractItemView.SelectRows)
            self.catalog_tables[key] = widget
            layout.addWidget(widget)
            actions = QHBoxLayout()
            actions.addWidget(button('Ajouter une ligne', lambda checked=False, w=widget: self.add_row(w)))
            actions.addWidget(button('Retirer la ligne', lambda checked=False, w=widget: self.remove_row(w)))
            actions.addStretch()
            layout.addLayout(actions)
            self.catalog_tabs.addTab(page, title)
        self.form.addRow(self.catalog_tabs)
        self.form.addRow(label('Page de garde', 'cardTitle'))
        cover = settings.get('cover', {})
        self.cover_fields = {}
        for key, title in [('title', 'Intitulé du registre'), ('reference', 'Référence'),
                           ('indice', 'Indice'), ('effect_date', "Date d’effet"),
                           ('classification', 'Classification'), ('writer', 'Rédacteur'),
                           ('verifier', 'Vérificateur'), ('approver', 'Approbateur')]:
            if key=='verifier' and 'document_verifier' not in owner.snapshot.get('features', []):continue
            field = QLineEdit(day(cover.get(key)) if key == 'effect_date' else text_value(cover.get(key)))
            if key == 'effect_date':
                field.setPlaceholderText('jj/mm/aaaa, facultatif')
            self.cover_fields[key] = field
            self.form.addRow(title, field)
        self.buttons.button(QDialogButtonBox.Save).setEnabled(owner.can_manage)

    @staticmethod
    def add_row(widget):
        row = widget.rowCount()
        widget.insertRow(row)
        for col in range(widget.columnCount()):
            widget.setItem(row, col, QTableWidgetItem(''))
        widget.setCurrentCell(row, 0)
        widget.editItem(widget.item(row, 0))

    @staticmethod
    def remove_row(widget):
        if widget.currentRow() >= 0:
            widget.removeRow(widget.currentRow())

    def save(self):
        if not self.owner.can_manage:
            self.error.setText('La modification des réglages est réservée à l’administrateur ou au coordinateur actif.')
            return
        catalogs = dict(self.owner.snapshot['settings']['catalogs'])
        for key, widget in self.catalog_tables.items():
            values = []
            seen = set()
            for row in range(widget.rowCount()):
                cells = [widget.item(row, col).text().strip() if widget.item(row, col) else ''
                         for col in range(widget.columnCount())]
                if not any(cells):
                    continue
                if not all(cells):
                    self.error.setText('Chaque ligne de processus ou de type doit contenir un code et un libellé.')
                    return
                if cells[0].casefold() in seen:
                    self.error.setText('Un catalogue contient une valeur ou un code en double.')
                    return
                seen.add(cells[0].casefold())
                values.append(dict(code=cells[0], label=cells[1]) if len(cells) == 2 else cells[0])
            catalogs[key] = values
        cover = {key: field.text().strip() for key, field in self.cover_fields.items()}
        try:
            cover['effect_date'] = iso_date(cover['effect_date'])
        except ValueError:
            self.error.setText('Saisissez une date d’effet valide pour la page de garde (jj/mm/aaaa), ou laissez ce champ vide.')
            return
        self.post('/settings', dict(review_months=self.review_months.value(), catalogs=catalogs, cover=cover))


class QualityPanel(QWidget):
    changed = Signal()
    def __init__(self, api, pid, parent=None):
        super().__init__(parent)
        self.api, self.pid = api, pid
        self.endpoint = '/quality' if pid is None else f'/processes/{pid}/quality'
        self.snapshot = {}
        self.can_edit = self.can_manage = False
        self._restore_serial = 0
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(8)
        actions = QHBoxLayout()
        self.permission_label = label('Chargement du registre…', 'subtitle', True)
        actions.addWidget(self.permission_label, 1)
        self.import_button = button('Importer le registre Excel', self.import_excel)
        self.settings_button = button('Modifier les réglages', self.open_settings)
        self.refresh_button = button('Actualiser', self.reload)
        actions.addWidget(self.import_button)
        actions.addWidget(self.settings_button)
        actions.addWidget(self.refresh_button)
        self.resume_button=button('Reprendre une opération',self.resume_operations)
        actions.addWidget(self.resume_button)
        self.layout.addLayout(actions)
        self.error = label('', 'error', True)
        self.error.hide()
        self.layout.addWidget(self.error)
        self.tabs = QTabWidget()
        from register_ui import RegisterTabBar
        self.tabs.setTabBar(RegisterTabBar(self.tabs))
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.ElideRight)
        self.layout.addWidget(self.tabs, 1)
        self._build_pages()
        from register_ui import StructureController
        self.structure = StructureController(self, actions)
        self.reload()

    def _build_pages(self):
        self.master_page = QWidget()
        layout = QVBoxLayout(self.master_page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Rechercher une référence, un intitulé, une personne…')
        self.process_filter = QComboBox()
        self.process_filter.addItem('Tous les processus', '')
        self.status_filter = QComboBox()
        self.status_filter.addItem('Tous les statuts', '')
        filters.addWidget(self.search, 1)
        filters.addWidget(self.process_filter)
        filters.addWidget(self.status_filter)
        layout.addLayout(filters)
        controls = QHBoxLayout()
        self.obsolete = QCheckBox('Inclure les obsolètes')
        self.obsolete.setChecked(True)
        controls.addWidget(self.obsolete)
        controls.addStretch()
        self.new_button = button('Nouveau document', self.open_new_document, True)
        self.edit_button = button('Modifier la fiche', self.open_edit_document)
        self.revision_button = button('Nouvelle révision', self.open_revision)
        self.workflow_button=button('Circuit documentaire',self.open_workflow)
        for widget in (self.new_button, self.edit_button, self.revision_button,self.workflow_button):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.documents_table = readonly_table(DOCUMENT_COLUMNS, 'quality_documents')
        self.documents_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.documents_table.customContextMenuRequested.connect(self.document_context_menu)
        layout.addWidget(self.documents_table, 1)
        self.master_count = label('', 'subtitle')
        layout.addWidget(self.master_count)
        self.tabs.addTab(self.master_page, 'Liste Maître')
        self.search.textChanged.connect(self.render_documents)
        self.process_filter.currentIndexChanged.connect(self.render_documents)
        self.status_filter.currentIndexChanged.connect(self.render_documents)
        self.obsolete.toggled.connect(self.render_documents)
        self.documents_table.itemSelectionChanged.connect(self.update_actions)

        self.revision_page, revision = scroll_page()
        revision.addWidget(label('Fiche de révision', 'cardTitle'))
        revision.addWidget(label('Choisissez le document puis déclarez sa nouvelle révision. Le document et l’historique seront enregistrés ensemble.', 'subtitle', True))
        self.revision_select = QComboBox()
        revision.addWidget(self.revision_select)
        self.revision_summary = label('', wrap=True)
        revision.addWidget(self.revision_summary)
        self.revision_start_button = button('Renseigner une nouvelle révision', self.open_revision_from_tab, True)
        revision.addWidget(self.revision_start_button, 0, Qt.AlignLeft)
        revision.addStretch()
        self.revision_select.currentIndexChanged.connect(self.render_revision_summary)
        self.tabs.addTab(self.revision_page, 'Fiche de révision')

        history_page = QWidget()
        history_layout = QVBoxLayout(history_page)
        history_filters = QHBoxLayout()
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText('Rechercher dans l’historique…')
        self.history_reference = QComboBox()
        self.history_reference.addItem('Toutes les références', '')
        history_filters.addWidget(self.history_search, 1)
        history_filters.addWidget(self.history_reference)
        history_layout.addLayout(history_filters)
        self.history_table = readonly_table(HISTORY_COLUMNS, 'quality_history', len(HISTORY_COLUMNS)-1, Qt.DescendingOrder)
        history_layout.addWidget(self.history_table, 1)
        self.history_count = label('', 'subtitle')
        history_layout.addWidget(self.history_count)
        self.history_search.textChanged.connect(self.render_history)
        self.history_reference.currentIndexChanged.connect(self.render_history)
        self.tabs.addTab(history_page, 'Historique des révisions')

        self.dashboard_page, self.dashboard_layout = scroll_page()
        self.tabs.addTab(self.dashboard_page, 'Tableau de bord')
        self.inputs_page, self.inputs_layout = scroll_page()
        self.tabs.addTab(self.inputs_page, 'Données d’entrée')
        self.cover_page, self.cover_layout = scroll_page()
        self.tabs.addTab(self.cover_page, 'Page de garde')
        self.help_page, help_layout = scroll_page()
        help_layout.addWidget(label('Mode d’emploi', 'cardTitle'))
        for title, text in [
            ('Référencer un document', 'La référence associe le type, le code processus et un numéro. Le numéro est attribué à la sauvegarde ; l’aperçu de la prochaine référence ne le réserve pas. Une révision conserve la référence. Changer le type ou le processus demande une confirmation.'),
            ('Déclarer une révision', 'Modifiez les fichiers Word ou PDF hors de l’application puis renseignez la fiche de révision : indice, date d’effet, statut, nature et motif. Les rédacteurs, vérificateurs et approbateurs sont des noms déclarés ; aucun circuit de vérification ou d’approbation par compte n’est ajouté.'),
            ('Rendre obsolète', 'Modifiez le statut de la fiche en « Obsolète ». La ligne et son historique restent consultables. Il n’y a pas de suppression ni de réutilisation des numéros.'),
            ('Suivre les revues', 'La prochaine revue est calculée à partir de la date d’effet. Elle suit la périodicité générale, 36 mois par défaut, sauf si une périodicité propre est définie dans la fiche. Une alerte est présentée dans les 90 jours avant l’échéance et en cas de retard. Une date d’effet absente laisse la revue non calculée.'),
            ('Emplacement et import', 'Renseignez le fichier du serveur commun dans « Emplacement GED / lien ». « Ouvrir » dans le planning ouvre cet original. Enregistrer dans Word modifie ce fichier partagé. Le registre se met à jour manuellement. L’import Excel reprend seulement les métadonnées du registre dans un registre vide, sans exécuter de macros. Le fichier Excel source n’est pas conservé sur le serveur.'),
        ]:
            help_layout.addWidget(label(title, 'eyebrow'))
            help_layout.addWidget(label(text, wrap=True))
        help_layout.addStretch()
        self.tabs.addTab(self.help_page, 'Mode d’emploi')

    def reload(self):
        state = self.get_state()
        try:
            snapshot = self.api.request(self.endpoint)
        except Error as error:
            self.report_error(error)
            return False
        except OSError as error:
            self.report_error(Error(f'Serveur indisponible : {error}', 503))
            return False
        self.snapshot = snapshot
        archived = bool(snapshot.get('process', {}).get('archived'))
        self.can_edit = bool(snapshot.get('can_edit')) and not archived
        self.can_manage = bool(snapshot.get('can_manage')) and self.can_edit
        self.permission_label.setText('Registre archivé · Consultation seule' if archived else
                                      'Registre qualité · Suivi des documents et des révisions' if self.can_edit else
                                      'Registre qualité · Consultation seule')
        self.error.clear()
        self.error.hide()
        self.import_button.setVisible(self.can_manage)
        self.settings_button.setVisible(self.can_manage)
        self.import_button.setEnabled(not snapshot.get('documents') and not snapshot.get('history') and self.can_manage)
        self.import_button.setToolTip('L’import est réservé à un registre vide.')
        self.tabs.setEnabled(True)
        try:
            self.structure.load()
        except Error as error:
            self.structure.clear()
            self.report_error(error)
            return False
        self._fill_choices()
        self.render_documents()
        self.render_history()
        self.render_dashboard()
        self.render_inputs()
        self.render_cover()
        self.render_revision_summary()
        self.restore_state(state)
        self.structure.finish_reload()
        self.update_actions()
        return True

    def _fill_choices(self):
        catalogs = self.snapshot.get('settings', {}).get('catalogs', {})
        for widget in (self.process_filter, self.status_filter, self.revision_select, self.history_reference):
            widget.blockSignals(True)
            widget.clear()
        self.process_filter.addItem('Tous les processus', '')
        for row in catalogs.get('processes', []):
            self.process_filter.addItem(f"{row.get('code', '')} · {row.get('label', '')}", row.get('code', ''))
        self.status_filter.addItem('Tous les statuts', '')
        statuses = catalogs.get('statuses', STATUSES)
        for status in dict.fromkeys(list(statuses) + [d.get('status', '') for d in self.snapshot.get('documents', [])]):
            if status:
                self.status_filter.addItem(status, status)
        self.revision_select.addItem('Choisir un document…', None)
        for document in self.snapshot.get('documents', []):
            self.revision_select.addItem(f"{document['reference']} · {document.get('title', '')}", document['id'])
        self.history_reference.addItem('Toutes les références', '')
        refs = sorted({h.get('reference', '') for h in self.snapshot.get('history', [])} - {''})
        for reference in refs:
            self.history_reference.addItem(reference, reference)
        for widget in (self.process_filter, self.status_filter, self.revision_select, self.history_reference):
            widget.blockSignals(False)

    def render_documents(self, *_args):
        previous = table_state(self.documents_table)
        query = self.search.text().strip().casefold()
        process_code = self.process_filter.currentData()
        status = self.status_filter.currentData()
        rows = [dict(row, display_name=document_name(row)) for row in self.snapshot.get('documents', [])
                if (not process_code or row.get('process_code') == process_code)
                and (not status or row.get('status') == status)
                and (self.obsolete.isChecked() or row.get('status') != 'Obsolète')
                and (not query or query in (document_name(row)+' '+' '.join(text_value(row.get(k)) for k, _ in DOCUMENT_COLUMNS)).casefold())]
        fill_table(self.documents_table, DOCUMENT_COLUMNS, rows)
        if hasattr(self, 'structure'):
            self.structure.decorate_master()
        restore_table(self.documents_table, previous)
        self.master_count.setText(f'{len(rows)} document(s) affiché(s) · {len(self.snapshot.get("documents", []))} au total')
        self.update_actions()

    def render_history(self, *_args):
        previous = table_state(self.history_table)
        query = self.history_search.text().strip().casefold()
        reference = self.history_reference.currentData()
        rows = []
        documents = {d['id']: d for d in self.snapshot.get('documents', [])}
        for original in self.snapshot.get('history', []):
            row = dict(original)
            if not row.get('title'):
                row['title'] = documents.get(row.get('document_id', row.get('did')), {}).get('title', '')
            if reference and row.get('reference') != reference:
                continue
            if query and query not in ' '.join(text_value(row.get(k)) for k, _ in HISTORY_COLUMNS).casefold():
                continue
            rows.append(row)
        fill_table(self.history_table, HISTORY_COLUMNS, rows)
        if hasattr(self, 'structure'):
            self.structure.decorate_history()
        restore_table(self.history_table, previous)
        self.history_count.setText(f'{len(rows)} révision(s) affichée(s)')

    def document_context_menu(self, position):
        index=self.documents_table.indexAt(position)
        if not index.isValid() or not self.snapshot or not self.tabs.isEnabled():return
        self.documents_table.setCurrentCell(index.row(),index.column())
        document=self.selected_document()
        if not document:return
        menu=QMenu(self.documents_table)
        action=menu.addAction('Copier le nom complet')
        action.triggered.connect(lambda _checked=False,did=document['id']:self.copy_document_name(did))
        menu.exec(self.documents_table.viewport().mapToGlobal(position))

    def copy_document_name(self, document_id=None):
        if not self.snapshot or not self.tabs.isEnabled():return
        document=(self.selected_document() if document_id is None else
                  next((d for d in self.snapshot.get('documents',[]) if d['id']==document_id),None))
        if document:QApplication.clipboard().setText(document_name(document))

    def selected_document(self):
        row = self.documents_table.currentRow()
        item = self.documents_table.item(row, 0) if row >= 0 else None
        selected = item.data(Qt.UserRole) if item else None
        return next((d for d in self.snapshot.get('documents', []) if d['id'] == selected), None)

    def select_document(self, document_id):
        for row in range(self.documents_table.rowCount()):
            if self.documents_table.item(row, 0).data(Qt.UserRole) == document_id:
                self.documents_table.setCurrentCell(row, 0)
                return

    def update_actions(self):
        selected = self.selected_document()
        self.new_button.setEnabled(self.can_edit)
        self.edit_button.setEnabled(bool(selected and self.can_edit))
        self.revision_button.setEnabled(bool(selected and self.can_edit))
        self.workflow_button.setEnabled(bool(selected and selected.get('workflow')))
        self.workflow_button.setVisible('document_workflow' in self.snapshot.get('features',[]))
        self.resume_button.setVisible('document_workflow' in self.snapshot.get('features',[]))
        if selected:
            index = self.revision_select.findData(selected['id'])
            if index >= 0:
                self.revision_select.setCurrentIndex(index)

    def render_revision_summary(self, *_args):
        did = self.revision_select.currentData()
        document = next((d for d in self.snapshot.get('documents', []) if d['id'] == did), None)
        self.revision_summary.setText(
            f"{document.get('title', '')}\nIndice : {document.get('indice', '')} · Date d’effet : {day(document.get('effect_date'))}\n"
            f"Statut : {document.get('status', '')}\nRédacteur : {document.get('writer', '')}\nApprobateur : {document.get('approver', '')}"
            if document else 'Sélectionnez un document pour consulter sa situation actuelle.')
        self.revision_start_button.setEnabled(bool(document and self.can_edit))

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                QualityPanel._clear_layout(item.layout())

    def render_dashboard(self):
        self._clear_layout(self.dashboard_layout)
        documents = self.snapshot.get('documents', [])
        statuses = Counter(d.get('status', '') for d in documents)
        total, active = len(documents), statuses['En vigueur']
        overdue = sum(d.get('review_alert') == 'En retard' for d in documents)
        metrics = [(str(total), 'Documents'), (str(active), 'En vigueur'),
                   (f'{active / total:.0%}' if total else '0 %', 'En vigueur / total'),
                   (str(statuses['En rédaction'] + statuses['En approbation']), 'En cours'),
                   (str(statuses['En vérification']), 'En vérification'),
                   (str(overdue), 'Revues en retard')]
        grid = QGridLayout()
        for i, (value, title) in enumerate(metrics):
            box = panel('metric')
            layout = QVBoxLayout(box)
            layout.addWidget(label(value, 'value'))
            layout.addWidget(label(title, 'subtitle'))
            grid.addWidget(box, i // 3, i % 3)
        self.dashboard_layout.addLayout(grid)
        catalogs = self.snapshot.get('settings', {}).get('catalogs', {})
        processes = catalogs.get('processes', [])
        types = [row['code'] for row in catalogs.get('types', [])]
        process_totals = Counter(d.get('process_code', '') for d in documents)
        process_status = Counter((d.get('process_code', ''), d.get('status', '')) for d in documents)
        process_type = Counter((d.get('process_code', ''), d.get('doc_type', '')) for d in documents)
        type_totals = Counter(d.get('doc_type', '') for d in documents)
        process_overdue = Counter(d.get('process_code', '') for d in documents if d.get('review_alert') == 'En retard')
        rows = []
        for process in processes:
            code = process['code']
            rows.append([code] + [process_type[code, typ] for typ in types]
                        + [process_totals[code]] + [process_status[code, status] for status in STATUSES]
                        + [process_overdue[code]])
        rows.append(['Total'] + [type_totals[typ] for typ in types] + [total]
                    + [statuses[status] for status in STATUSES] + [overdue])
        headers = ['Code'] + types + ['Total'] + STATUSES + ['Revues en retard']
        self.dashboard_layout.addWidget(label('Documents par processus', 'cardTitle'))
        self.dashboard_matrix = table(headers, rows)
        self.dashboard_matrix.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.dashboard_matrix.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        for column in range(len(headers)):
            self.dashboard_matrix.setColumnWidth(column, 85 if column <= len(types) + 1 else 155)
        for row, process in enumerate(processes):
            self.dashboard_matrix.item(row, 0).setToolTip(process.get('label', process['code']))
        for row in range(self.dashboard_matrix.rowCount()):
            self.dashboard_matrix.setRowHeight(row, 36)
        self.dashboard_matrix.setMinimumHeight(380)
        self.dashboard_layout.addWidget(self.dashboard_matrix)
        self.dashboard_layout.addWidget(label('Prochaine référence libre', 'cardTitle'))
        next_rows = [[r.get(key, '') for key in ('doc_type', 'process_code', 'number', 'reference')]
                     for r in self.snapshot.get('next_numbers', [])]
        widget = table(['Type', 'Processus', 'N°', 'Référence'], next_rows)
        widget.setMinimumHeight(180)
        self.dashboard_layout.addWidget(widget)
        self.dashboard_layout.addWidget(label('Les prochaines références sont des aperçus. Le numéro est réservé seulement à l’enregistrement.', 'subtitle', True))
        self.dashboard_layout.addStretch()

    def render_inputs(self):
        self._clear_layout(self.inputs_layout)
        settings = self.snapshot.get('settings', {})
        self.inputs_layout.addWidget(label(f"Revues : tous les {settings.get('review_months', 36)} mois · Alerte 90 jours avant échéance", 'cardTitle', True))
        self.inputs_layout.addWidget(label('Les catalogues et la page de garde se modifient avec « Modifier les réglages ».', 'subtitle', True))
        catalogs = settings.get('catalogs', {})
        for key, title in [('processes', 'Processus'), ('types', 'Types'), ('statuses', 'Statuts'),
                           ('classifications', 'Classifications'), ('reasons', 'Motifs'), ('people', 'Personnes')]:
            self.inputs_layout.addWidget(label(title, 'eyebrow'))
            if key == 'people' and 'directory_people' in self.snapshot:
                rows = [
                    [person['name'], person.get('job_title') or '']
                    for person in self.snapshot['directory_people']
                ]
                widget = table(['Nom', 'Fonction'], rows)
                widget.setMinimumHeight(160)
                self.inputs_layout.addWidget(widget)
                continue
            coded = key in ('processes', 'types')
            rows = [[r.get('code', ''), r.get('label', '')] for r in catalogs.get(key, [])] if coded else [[v] for v in catalogs.get(key, [])]
            widget = table(['Code', 'Libellé'] if coded else ['Valeur'], rows)
            widget.setMinimumHeight(160)
            self.inputs_layout.addWidget(widget)
        self.inputs_layout.addStretch()

    def render_cover(self):
        self._clear_layout(self.cover_layout)
        self.cover_layout.addWidget(label('Page de garde du registre', 'cardTitle'))
        cover = self.snapshot.get('settings', {}).get('cover', {})
        fields = QFormLayout()
        fields.setVerticalSpacing(18)
        for key, caption in [('title', 'Intitulé'), ('reference', 'Référence'), ('indice', 'Indice'),
                             ('effect_date', "Date d’effet"), ('classification', 'Classification'),
                             ('writer', 'Rédacteur'), ('verifier', 'Vérificateur'), ('approver', 'Approbateur')]:
            value = day(cover.get(key)) if key == 'effect_date' else text_value(cover.get(key))
            fields.addRow(caption, label(value or '—', wrap=True))
        self.cover_layout.addLayout(fields)
        self.cover_layout.addStretch()

    def get_state(self):
        return dict(tab=self.tabs.currentIndex(), search=self.search.text(),
                    process=self.process_filter.currentData(), status=self.status_filter.currentData(),
                    obsolete=self.obsolete.isChecked(), history_search=self.history_search.text(),
                    history_reference=self.history_reference.currentData(),
                    revision_id=self.revision_select.currentData(),
                    documents=table_state(self.documents_table), history=table_state(self.history_table),
                    scrolls=[page.verticalScrollBar().value() for page in (
                        self.revision_page, self.dashboard_page, self.inputs_page, self.cover_page, self.help_page)])

    def restore_state(self, state):
        if not state:
            return
        self._restore_serial += 1
        serial = self._restore_serial
        for widget, key in [(self.process_filter, 'process'), (self.status_filter, 'status'),
                            (self.history_reference, 'history_reference')]:
            index = widget.findData(state.get(key, ''))
            widget.setCurrentIndex(max(0, index))
        self.search.setText(state.get('search', ''))
        self.obsolete.setChecked(state.get('obsolete', True))
        self.history_search.setText(state.get('history_search', ''))
        self.render_documents()
        self.render_history()
        self.tabs.setCurrentIndex(min(max(state.get('tab', 0), 0), self.tabs.count() - 1))
        def restore():
            if serial != self._restore_serial or not self.snapshot:
                return
            restore_table(self.documents_table, state.get('documents', {}))
            restore_table(self.history_table, state.get('history', {}))
            self.revision_select.setCurrentIndex(max(0, self.revision_select.findData(state.get('revision_id'))))
            for page, value in zip((self.revision_page, self.dashboard_page, self.inputs_page,
                                    self.cover_page, self.help_page), state.get('scrolls', [])):
                page.verticalScrollBar().setValue(value)
        restore()
        QTimer.singleShot(0, self, restore)

    def clear_private(self):
        self._restore_serial += 1
        self.snapshot = {}
        self.can_edit = self.can_manage = False
        if hasattr(self, 'structure'):
            self.structure.clear()
        self.documents_table.setRowCount(0)
        self.history_table.setRowCount(0)
        self.master_count.clear()
        self.history_count.clear()
        self.revision_select.clear()
        self.revision_summary.clear()
        self.search.clear()
        self.history_search.clear()
        self.process_filter.clear()
        self.status_filter.clear()
        self.history_reference.clear()
        for layout in (self.dashboard_layout, self.inputs_layout, self.cover_layout):
            self._clear_layout(layout)
        self.tabs.setEnabled(False)
        self.import_button.hide()
        self.settings_button.hide()
        self.permission_label.setText('Accès au registre indisponible')
        self.update_actions()

    def report_error(self, error):
        self.error.setText(str(error))
        self.error.show()
        if error.status in (401, 403, 404, 428):
            self.clear_private()
        if error.status in (401, 428):
            host = self.parentWidget()
            while host is not None and not hasattr(host, 'form_auth_error'):
                host = host.parentWidget()
            if host is not None:
                QTimer.singleShot(0, lambda target=host, exc=error: target.form_auth_error(exc))

    def _exec_form(self, form):
        if form.exec() == QDialog.Accepted:
            saved_id = getattr(form, 'saved_id', None)
            loaded = self.reload()
            if saved_id and loaded:
                self.select_document(saved_id)
                serial = self._restore_serial
                QTimer.singleShot(0, self, lambda: self.select_document(saved_id)
                                  if serial == self._restore_serial else None)
            if loaded:self.changed.emit()
        form.deleteLater()

    def open_new_document(self):
        if self.can_edit:
            if 'document_workflow' in self.snapshot.get('features',[]):
                from document_workflow_ui import WorkflowForm
                self._exec_form(WorkflowForm(self.api,self,self.snapshot))
            else:self._exec_form(DocumentForm(self))

    def open_edit_document(self):
        document = self.selected_document()
        if self.can_edit and document:
            if document.get('workflow'):
                from document_workflow_ui import WorkflowForm
                self._exec_form(WorkflowForm(self.api,self,self.snapshot,document))
            else:self._exec_form(DocumentForm(self, document))

    def open_revision(self):
        document = self.selected_document()
        if self.can_edit and document:
            self.edit_revision(document)

    def open_revision_from_tab(self):
        did = self.revision_select.currentData()
        document = next((d for d in self.snapshot.get('documents', []) if d['id'] == did), None)
        if self.can_edit and document:
            self.edit_revision(document)

    def edit_revision(self,document):
        if document.get('workflow'):
            from document_workflow_ui import WorkflowForm
            self._exec_form(WorkflowForm(self.api,self,self.snapshot,document,revision=True))
        else:self._exec_form(RevisionForm(self,document))

    def open_workflow(self):
        document=self.selected_document()
        if document and document.get('workflow'):
            from document_workflow_ui import open_workflow
            if open_workflow(self.api,document['id'],self):self.reload();self.changed.emit()

    def resume_operations(self):
        from document_workflow_ui import resume_operations
        resume_operations(self.api,self);self.reload();self.changed.emit()

    def open_settings(self):
        if self.can_manage:
            self._exec_form(SettingsForm(self))

    def import_excel(self):
        if self.can_manage and self.structure.state:
            path, _ = QFileDialog.getOpenFileName(self, 'Importer un classeur Excel', '', 'Classeur Excel (*.xlsx *.xlsm)')
            if path:
                try:
                    from register_ui import ImportDialog
                    if ImportDialog(path, self.structure).exec() == QDialog.Accepted:
                        self.reload()
                        self.changed.emit()
                except Error as error:
                    self.report_error(error)
            return
        if not self.can_manage or self.snapshot.get('documents') or self.snapshot.get('history'):
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Importer un registre Excel', '', 'Registre Excel (*.xlsx *.xlsm)')
        if not path:
            return
        try:
            from quality_excel import read_register
            payload = read_register(path)
            answer = QMessageBox.question(self, 'Importer le registre Excel',
                f"Importer {len(payload.get('documents', []))} document(s) et {len(payload.get('history', []))} révision(s) ?\n\n"
                'Seules les métadonnées seront importées dans ce registre vide. Aucun fichier Word ou PDF ne sera importé, '
                'aucune macro ne sera exécutée et le fichier Excel source ne sera pas conservé sur le serveur.',
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer != QMessageBox.Yes:
                return
            self.api.request(self.endpoint + '/import', payload)
            self.reload()
        except Error as error:
            self.report_error(error)
        except (OSError, ValueError) as error:
            self.report_error(Error(f'Import impossible : {error}', 400))
