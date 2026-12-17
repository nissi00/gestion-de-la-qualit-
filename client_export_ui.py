"""Repères facultatifs du PDF client, indépendants des données du planning."""
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QDateEdit, QDialogButtonBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem

from client_planning_pdf import parse_options
from core import Error
from widgets import Form, button


class ClientExportForm(Form):
    def __init__(self, start, end, parent=None, previous=None):
        super().__init__('Planning PDF client',
                         f'Période : {start:%d/%m/%Y} - {end:%d/%m/%Y}. Calendrier par mois et semaines.', parent)
        self.start, self.end = start, end
        previous = previous or {}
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
        self.values = dict(delivery=self.delivery.text(), vacations=vacations)
        self.accept()
