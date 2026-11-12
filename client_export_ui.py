"""Repères facultatifs du PDF client, indépendants des données du planning."""
from PySide6.QtWidgets import QLineEdit, QTextEdit, QDialogButtonBox
from widgets import Form
from core import Error
from client_planning_pdf import parse_options


class ClientExportForm(Form):
    def __init__(self, start, end, parent=None, previous=None):
        super().__init__('Planning PDF client',
            f'Période : {start:%d/%m/%Y} - {end:%d/%m/%Y}. Calendrier par mois et semaines.',parent)
        self.start,self.end=start,end
        previous=previous or {}
        self.delivery=QLineEdit(previous.get('delivery',''))
        self.delivery.setPlaceholderText('jj/mm/aaaa - facultatif')
        self.vacations=QTextEdit();self.vacations.setMaximumHeight(130)
        self.vacations.setPlaceholderText('Une période par ligne :\n21/12/2026 - 03/01/2027')
        self.vacations.setPlainText(previous.get('vacations',''))
        self.form.addRow('Date de livraison',self.delivery)
        self.form.addRow('Périodes de vacances',self.vacations)
        self.buttons.button(QDialogButtonBox.Save).setText('Continuer')
        self.resize(610,390)

    def save(self):
        try:
            self.options=parse_options(self.delivery.text(),self.vacations.toPlainText())
            if self.options.delivery and not self.start<=self.options.delivery<=self.end:
                raise Error('La date de livraison doit appartenir à la période exportée.')
        except Error as error:
            self.report_error(error);return
        self.values=dict(delivery=self.delivery.text(),vacations=self.vacations.toPlainText())
        self.accept()
