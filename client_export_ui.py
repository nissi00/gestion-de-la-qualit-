"""Repères facultatifs du PDF client, indépendants des données du planning."""
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QDateEdit, QDialogButtonBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem, QCheckBox, QHeaderView

from dataclasses import replace

from client_planning_pdf import parse_options
from core import Error
from widgets import Form, button


class ClientExportForm(Form):
    def __init__(self, start, end, parent=None, previous=None, client=False):
        super().__init__('Planning PDF client' if client else 'Export du planning PDF',
                         f'Période : {start:%d/%m/%Y} - {end:%d/%m/%Y}. Calendrier par mois et semaines.', parent)
        self.start, self.end = start, end
        previous = previous or {}
        self.client_fields = {}
        if client:
            for key, title, size in [('author', 'Rédacteur du planning', 100),
                                     ('revision', 'Indice', 20), ('remark', 'Remarque', 300)]:
                field = QLineEdit(previous.get(key, ''))
                field.setMaxLength(size)
                self.form.addRow(title, field)
                self.client_fields[key] = field
        self.delivery = QLineEdit(previous.get('delivery', ''))
        self.delivery.setPlaceholderText('jj/mm/aaaa - facultatif')
        self.form.addRow('Date de livraison', self.delivery)

        default = min(max(QDate.currentDate(), QDate(start.year, start.month, start.day)),
                      QDate(end.year, end.month, end.day))
        self.vacation_start = QDateEdit(default)
        self.vacation_end = QDateEdit(default)
        for field in (self.vacation_start, self.vacation_end):
            field.setCalendarPopup(True)
            field.setDisplayFormat('dd/MM/yyyy')
        self.form.addRow('Début des vacances', self.vacation_start)
        self.form.addRow('Fin des vacances', self.vacation_end)

        self.vacations = QListWidget()
        self.vacations.setMaximumHeight(130)
        self.form.addRow('Périodes de vacances', self.vacations)
        actions = QHBoxLayout()
        actions.addWidget(button('Ajouter une période', self.add_period))
        self.remove_period_button = button('Retirer la période', self.remove_period)
        self.remove_period_button.setEnabled(False)
        actions.addWidget(self.remove_period_button)
        self.form.addRow(actions)
        self.vacations.currentRowChanged.connect(lambda row: self.remove_period_button.setEnabled(row >= 0))
        for first, last in parse_options(vacations=previous.get('vacations', '')).vacations:
            self.append_period(QDate(first.year, first.month, first.day), QDate(last.year, last.month, last.day))

        self.buttons.button(QDialogButtonBox.Save).setText('Continuer')
        self.resize(610, 460)

    def append_period(self, first, last):
        item = QListWidgetItem(f"{first.toString('dd/MM/yyyy')} – {last.toString('dd/MM/yyyy')}")
        item.setData(Qt.UserRole, f"{first.toString('yyyy-MM-dd')} - {last.toString('yyyy-MM-dd')}")
        self.vacations.addItem(item)

    def add_period(self):
        first, last = self.vacation_start.date(), self.vacation_end.date()
        if last < first:
            self.error.setText('La fin des vacances doit suivre leur début.')
            return
        if self.vacations.count() >= 100:
            self.error.setText('Cent périodes de vacances maximum par export.')
            return
        self.append_period(first, last)
        self.vacations.setCurrentRow(self.vacations.count() - 1)
        self.error.clear()

    def remove_period(self):
        row = self.vacations.currentRow()
        if row >= 0:
            self.vacations.takeItem(row)
            self.error.clear()

    def save(self):
        vacations = '\n'.join(self.vacations.item(row).data(Qt.UserRole) for row in range(self.vacations.count()))
        try:
            self.options = parse_options(self.delivery.text(), vacations)
            if self.options.delivery and not self.start <= self.options.delivery <= self.end:
                raise Error('La date de livraison doit appartenir à la période exportée.')
        except Error as error:
            self.report_error(error)
            return
        details = {key: field.text().strip() for key, field in self.client_fields.items()}
        self.options = replace(self.options, **details)
        self.values = dict(delivery=self.delivery.text(), vacations=vacations, **details)
        self.accept()

class PlanningBaselineForm(Form):
    def __init__(self, api, process, tasks, parent=None):
        super().__init__('Figer le planning initial',
                         'Sélectionnez les tâches et saisissez les dates du planning initial validé.', parent)
        self.api = api
        self.pid = process['id']
        self.entries = []
        dates = QTableWidget(len(tasks), 4, self)
        dates.setHorizontalHeaderLabels(['Inclure', 'Tâche', 'Début initial', 'Fin initiale'])
        dates.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for row, task in enumerate(tasks):
            include = QCheckBox()
            include.setChecked(True)
            dates.setCellWidget(row, 0, include)
            name = QTableWidgetItem(task['title'])
            name.setFlags(name.flags() & ~Qt.ItemIsEditable)
            dates.setItem(row, 1, name)
            fields = []
            for column, key in [(2, 'start'), (3, 'end')]:
                field = QDateEdit(QDate.fromString(task[key], 'yyyy-MM-dd'))
                field.setDateRange(QDate(2000, 1, 1), QDate(2100, 12, 31))
                field.setCalendarPopup(True)
                field.setDisplayFormat('dd/MM/yyyy')
                dates.setCellWidget(row, column, field)
                fields.append(field)
            self.entries.append((task, include, *fields))
        self.form.addRow(dates)
        self.buttons.button(QDialogButtonBox.Save).setText('Figer le planning initial')
        self.resize(800, 580)

    def save(self):
        dates = {str(task['id']): dict(version=task['version'], start=first.date().toString('yyyy-MM-dd'),
                                     end=last.date().toString('yyyy-MM-dd'))
                 for task, include, first, last in self.entries if include.isChecked()}
        try:
            self.api.request(f'/processes/{self.pid}/planning-baseline', {'dates': dates})
        except Error as error:
            self.report_error(error)
            return
        self.accept()
