"""Parcours du registre sur des données entièrement synthétiques."""
import copy
import os
import sys
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Error

try:
    from PySide6.QtCore import QTimer, Qt, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QDialog, QMessageBox, QDialogButtonBox
    from quality_ui import QualityPanel, DocumentForm, RevisionForm, SettingsForm
    from widgets import STYLE
    QT_AVAILABLE = True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6', 'shiboken6')):
        raise
    QT_AVAILABLE = False


def sample_document(identifier=1):
    return dict(id=identifier, pid=7, reference=f'PR-ESS-{identifier:03d}',
                doc_type='PR', process_code='ESS', number=identifier,
                title=f'Document fictif {identifier}', indice='A', effect_date='2026-01-01',
                writer='Rédacteur exemple', approver='Approbateur exemple', status='En rédaction',
                classification='Interne', location='GED/exemple', version=3,
                review_date='2029-01-01', review_alert='')


def sample_snapshot():
    return dict(process={'id': 7, 'title': 'Espace fictif', 'archived': False},
                can_edit=True, can_manage=True, documents=[sample_document()], history=[],
                settings=dict(review_months=36, catalogs={
                    'processes': [{'code': 'ESS', 'label': 'Essais fictifs'}, {'code': 'PIL', 'label': 'Pilotage fictif'}],
                    'types': [{'code': 'PR', 'label': 'Procédure'}, {'code': 'IT', 'label': 'Instruction'}],
                    'statuses': ['En vigueur', 'En rédaction', 'En approbation', 'A réviser', 'Obsolète'],
                    'classifications': ['Interne'], 'reasons': ['Révision', 'Revue périodique'],
                    'people': ['Rédacteur exemple', 'Approbateur exemple'],
                }, cover={'title': 'Registre fictif'}),
                next_numbers=[dict(doc_type='PR', process_code='ESS', number=2, reference='PR-ESS-002')])


class FakeAPI:
    def __init__(self):
        self.snapshot = sample_snapshot()
        self.calls = []
        self.error = None

    def request(self, path, data=None):
        self.calls.append((path, copy.deepcopy(data)))
        if self.error:
            raise self.error
        if data is None:
            return copy.deepcopy(self.snapshot)
        if path.endswith('/settings'):
            self.snapshot['settings'] = copy.deepcopy(data)
            return {'ok': True}
        if path.endswith('/import'):
            self.snapshot.update(copy.deepcopy(data))
            return {'ok': True, 'documents_imported': len(data['documents']), 'history_imported': len(data['history'])}
        if path.endswith('/revisions'):
            identifier = int(path.split('/')[-2])
            document = next(d for d in self.snapshot['documents'] if d['id'] == identifier)
            document.update({k: data[k] for k in ('indice', 'effect_date', 'status', 'writer', 'approver')})
            document['version'] += 1
            self.snapshot['history'].append(dict(data, id=11, document_id=identifier, reference=document['reference'],
                                                 actor_name='Compte exemple', created_at='2026-11-05T10:00:00Z'))
            return {'ok': True, 'id': identifier}
        if path.endswith('/documents'):
            identifier = max([d['id'] for d in self.snapshot['documents']] + [0]) + 1
            document = sample_document(identifier)
            document.update(data)
            self.snapshot['documents'].append(document)
            return {'ok': True, 'id': identifier}
        identifier = int(path.split('/')[-1])
        document = next(d for d in self.snapshot['documents'] if d['id'] == identifier)
        document.update({k: v for k, v in data.items() if k != 'confirm_reference_change'})
        document['version'] += 1
        return {'ok': True, 'id': identifier}


@unittest.skipUnless(QT_AVAILABLE, 'PySide6 nécessaire aux parcours du registre')
class QualityUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.api = FakeAPI()
        self.host = QWidget()
        self.host.auth_errors = []
        self.host.form_auth_error = self.host.auth_errors.append
        self.host.setStyleSheet(STYLE)
        self.panel = QualityPanel(self.api, 7, self.host)
        QVBoxLayout(self.host).addWidget(self.panel)
        self.host.resize(840, 470)
        self.host.show()
        self.events()

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            if isinstance(widget, QDialog):
                QDialog.reject(widget)
                widget.deleteLater()
        self.host.close()
        self.host.deleteLater()
        self.events()

    def events(self):
        self.app.processEvents()
        self.app.processEvents()

    def writes(self):
        return [(path, data) for path, data in self.api.calls if data is not None]

    def test_create_and_edit_use_explicit_forms_and_refresh_snapshot(self):
        self.panel.select_document(1)
        self.assertEqual(self.writes(), [])
        def create():
            form = self.app.activeModalWidget()
            self.assertIsInstance(form, DocumentForm)
            form.doc_type.setCurrentIndex(form.doc_type.findData('PR'))
            form.process_code.setCurrentIndex(form.process_code.findData('ESS'))
            form.title.setText('Nouvelle procédure fictive')
            form.indice.setText('A'); form.effect_date.setText('01/01/2026')
            form.writer.setCurrentText('Rédacteur exemple'); form.approver.setCurrentText('Approbateur exemple')
            form.classification.setCurrentText('Interne'); form.location.setText('GED/exemple')
            form.status.setCurrentText('En rédaction')
            form.buttons.button(QDialogButtonBox.Save).click()
        QTimer.singleShot(0, create)
        self.panel.new_button.click()
        self.events()
        self.assertEqual(self.panel.documents_table.rowCount(), 2)
        self.assertEqual(self.panel.selected_document()['id'], 2)
        payload = self.writes()[0][1]
        self.assertNotIn('number', payload)
        self.assertNotIn('reference', payload)
        def edit():
            form = self.app.activeModalWidget()
            self.assertFalse(form.indice.isEnabled())
            form.title.setText('Intitulé corrigé')
            form.buttons.button(QDialogButtonBox.Save).click()
        QTimer.singleShot(0, edit)
        self.panel.edit_button.click()
        self.events()
        path, payload = self.writes()[-1]
        self.assertEqual(path, '/processes/7/quality/documents/2')
        self.assertEqual(payload['version'], 3)
        self.assertNotIn('indice', payload)
        self.assertEqual(self.panel.selected_document()['title'], 'Intitulé corrigé')

    def test_reference_change_requires_confirmation_before_post(self):
        form = DocumentForm(self.panel, self.api.snapshot['documents'][0])
        form.process_code.setCurrentIndex(form.process_code.findData('PIL'))
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel):
            form.save()
        self.assertEqual(self.writes(), [])
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            form.save()
        self.assertTrue(self.writes()[-1][1]['confirm_reference_change'])
        self.assertEqual(form.result(), QDialog.Accepted)

    def test_french_dates_display_and_normalize_in_all_forms_and_iso_still_works(self):
        document = self.api.snapshot['documents'][0]
        form = DocumentForm(self.panel, document)
        self.assertEqual(form.effect_date.text(), '01/01/2026')
        form.effect_date.setText('29/02/2028')
        form.save()
        self.assertEqual(self.writes()[-1][1]['effect_date'], '2028-02-29')
        form = DocumentForm(self.panel, document)
        form.effect_date.setText('2028-03-15')
        form.save()
        self.assertEqual(self.writes()[-1][1]['effect_date'], '2028-03-15')
        revision = RevisionForm(self.panel, document)
        self.assertEqual(revision.effect_date.text(), date.today().strftime('%d/%m/%Y'))
        revision.effect_date.setText('15/04/2029')
        revision.status.setCurrentIndex(revision.status.findData('En vigueur'))
        revision.nature.setPlainText('Correction fictive')
        revision.reason.setCurrentText('Révision')
        revision.save()
        self.assertEqual(self.writes()[-1][1]['effect_date'], '2029-04-15')
        self.api.snapshot['settings']['cover']['effect_date'] = '2026-11-05'
        self.panel.reload()
        settings = SettingsForm(self.panel)
        self.assertEqual(settings.cover_fields['effect_date'].text(), '05/11/2026')
        settings.cover_fields['effect_date'].setText('30/06/2027')
        settings.save()
        self.assertEqual(self.writes()[-1][1]['cover']['effect_date'], '2027-06-30')

    def test_invalid_french_date_is_readable_and_document_date_is_required(self):
        form = DocumentForm(self.panel, self.api.snapshot['documents'][0])
        form.effect_date.setText('31/02/2026')
        form.save()
        self.assertEqual(self.writes(), [])
        self.assertIn('jj/mm/aaaa', form.error.text())
        form.effect_date.clear()
        form.save()
        self.assertEqual(self.writes(), [])
        self.assertIn('Date d’effet', form.error.text())

    def test_dashboard_matrix_includes_empty_processes_totals_and_server_review_alerts(self):
        from quality import default_settings
        self.api.snapshot['settings'] = default_settings()
        first, second, third = [sample_document(i) for i in range(1, 4)]
        first.update(status='En rédaction', review_date='2000-01-01', review_alert='OK')
        second.update(status='En vigueur', review_date='2099-01-01', review_alert='En retard')
        third.update(process_code='SMQ', doc_type='IT', status='Obsolète', review_alert='')
        self.api.snapshot['documents'] = [first, second, third]
        self.panel.reload()
        matrix = self.panel.dashboard_matrix
        columns = {matrix.horizontalHeaderItem(i).text(): i for i in range(matrix.columnCount())}
        values = {matrix.item(row, 0).text():
                  {header: int(matrix.item(row, column).text()) for header, column in columns.items() if column}
                  for row in range(matrix.rowCount())}
        self.assertEqual(values['ESS']['PR'], 2)
        self.assertEqual(values['ESS']['Total'], 2)
        self.assertEqual(values['ESS']['En rédaction'], 1)
        self.assertEqual(values['ESS']['En vigueur'], 1)
        self.assertEqual(values['ESS']['Revues en retard'], 1)
        self.assertEqual(values['SMQ']['IT'], 1)
        self.assertEqual(values['SMQ']['Obsolète'], 1)
        self.assertTrue(all(value == 0 for value in values['PIL'].values()))
        self.assertEqual(values['Total']['Total'], 3)
        self.assertEqual(values['Total']['PR'], 2)
        self.assertEqual(values['Total']['IT'], 1)
        self.assertEqual(values['Total']['Revues en retard'], 1)

    def test_revision_requires_explicit_status_and_preserves_declared_people(self):
        self.panel.select_document(1)
        self.panel.search.setText('fictif')
        self.panel.tabs.setCurrentIndex(1)
        def revise():
            form = self.app.activeModalWidget()
            self.assertIsInstance(form, RevisionForm)
            self.assertEqual(form.indice.text(), 'B')
            self.assertEqual(form.status.currentData(), '')
            self.assertEqual(form.writer.currentText(), 'Rédacteur exemple')
            form.nature.setPlainText('Clarification fictive')
            form.reason.setCurrentText('Révision')
            form.save()
            self.assertEqual(self.writes(), [])
            self.assertTrue(form.error.text())
            form.status.setCurrentIndex(form.status.findData('En approbation'))
            form.save()
        QTimer.singleShot(0, revise)
        self.panel.revision_start_button.click()
        self.events()
        self.assertEqual(self.writes()[-1][1]['status'], 'En approbation')
        self.assertEqual(self.writes()[-1][1]['version'], 3)
        self.assertEqual(self.panel.snapshot['documents'][0]['indice'], 'B')
        self.assertEqual(self.panel.history_table.rowCount(), 1)
        self.assertEqual(self.panel.search.text(), 'fictif')
        self.assertEqual(self.panel.tabs.currentIndex(), 1)

    def test_table_filters_selection_and_scroll_survive_refresh_and_restore(self):
        self.api.snapshot['documents'] = [sample_document(i) for i in range(1, 45)]
        self.api.snapshot['history'] = [dict(id=i, document_id=i, reference=f'PR-ESS-{i:03d}',
            indice='A', nature='Revue fictive', reason='Revue périodique', writer='Exemple', approver='Exemple')
            for i in range(1, 45)]
        self.panel.reload()
        self.events()
        self.panel.search.setText('fictif')
        self.panel.process_filter.setCurrentIndex(self.panel.process_filter.findData('ESS'))
        self.panel.select_document(19)
        self.panel.documents_table.verticalScrollBar().setValue(260)
        self.panel.documents_table.horizontalScrollBar().setValue(400)
        self.panel.history_search.setText('Revue')
        self.panel.history_table.setCurrentCell(12, 0)
        self.panel.history_table.horizontalScrollBar().setValue(200)
        state = self.panel.get_state()
        self.panel.reload()
        self.events()
        self.assertEqual(self.panel.get_state(), state)
        replacement = QualityPanel(self.api, 7, self.host)
        replacement.resize(840, 470)
        replacement.show()
        replacement.restore_state(state)
        self.events()
        self.assertEqual(replacement.search.text(), 'fictif')
        self.assertEqual(replacement.selected_document()['id'], 19)
        self.assertEqual(replacement.documents_table.horizontalScrollBar().value(), 400)
        replacement.deleteLater()

    def test_sort_numbers_and_french_dates_then_edit_the_selected_identifier(self):
        documents = [sample_document(identifier) for identifier in (10, 2, 100)]
        for document, effect_date in zip(documents, ('2025-02-01', '2026-01-31', '2024-12-20')):
            document['effect_date'] = effect_date
        self.api.snapshot['documents'] = documents
        self.api.snapshot['history'] = [dict(id=i, document_id=d['id'], reference=d['reference'],
            effect_date=d['effect_date'], indice='A', nature='Revue fictive') for i, d in enumerate(documents, 1)]
        self.panel.reload()
        self.events()
        self.panel.select_document(10)
        def click_ascending(widget, column):
            widget.scrollToItem(widget.item(0, column))
            header = widget.horizontalHeader()
            header.setSortIndicator(column, Qt.DescendingOrder)
            self.events()
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=QPoint(
                header.sectionViewportPosition(column) + 20, header.height() // 2))
            self.events()
            self.assertEqual(header.sortIndicatorOrder(), Qt.AscendingOrder)
        master = self.panel.documents_table
        click_ascending(master, 4)
        self.assertEqual([master.item(row, 4).text() for row in range(3)], ['2', '10', '100'])
        self.assertEqual(self.panel.selected_document()['id'], 10)
        click_ascending(master, 6)
        self.assertEqual([master.item(row, 6).text() for row in range(3)], ['20/12/2024', '01/02/2025', '31/01/2026'])
        self.assertEqual(self.panel.selected_document()['id'], 10)
        self.panel.documents_table.horizontalScrollBar().setValue(450)
        self.panel.search.setText('fictif')
        state = self.panel.get_state()
        self.panel.reload()
        self.events()
        self.assertEqual(self.panel.get_state(), state)
        def edit():
            form = self.app.activeModalWidget()
            try:
                self.assertEqual(form.document['id'], 10)
                form.title.setText('Document fictif dix corrigé')
                form.save()
            finally:
                if form.result() != QDialog.Accepted:
                    QDialog.reject(form)
        QTimer.singleShot(0, edit)
        self.panel.edit_button.click()
        self.events()
        self.assertEqual(self.writes()[-1][0], '/processes/7/quality/documents/10')
        self.assertEqual(next(d for d in self.panel.snapshot['documents'] if d['id'] == 10)['number'], 10)
        self.panel.tabs.setCurrentIndex(2)
        self.events()
        history = self.panel.history_table
        click_ascending(history, 3)
        self.assertEqual([history.item(row, 3).text() for row in range(3)], ['20/12/2024', '01/02/2025', '31/01/2026'])

    def test_permission_and_network_failures_are_readable_without_writes(self):
        self.api.snapshot.update(can_edit=False, can_manage=False)
        self.panel.reload()
        self.panel.select_document(1)
        self.assertFalse(self.panel.new_button.isEnabled())
        self.assertFalse(self.panel.edit_button.isEnabled())
        self.assertFalse(self.panel.revision_button.isEnabled())
        self.assertFalse(self.panel.settings_button.isVisible())
        self.api.error = Error('Connexion au serveur indisponible.', 503)
        self.panel.reload()
        self.assertIn('indisponible', self.panel.error.text())
        self.assertEqual(self.writes(), [])
        self.api.error = Error('Vous ne faites plus partie de cet espace.', 403)
        self.panel.reload()
        self.assertEqual(self.panel.documents_table.rowCount(), 0)
        self.assertFalse(self.panel.tabs.isEnabled())

    def test_import_previews_counts_and_posts_only_after_confirmation(self):
        self.api.snapshot['documents'] = []
        self.panel.reload()
        payload = dict(settings=self.api.snapshot['settings'], documents=[sample_document()], history=[])
        reader = unittest.mock.Mock(return_value=payload)
        with patch.dict(sys.modules, {'quality_excel': SimpleNamespace(read_register=reader)}), \
             patch('quality_ui.QFileDialog.getOpenFileName', return_value=('/fictif/registre.xlsm', '')), \
             patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel) as question:
            self.panel.import_button.click()
            self.assertIn('1 document(s)', question.call_args.args[2])
            self.assertIn('Aucun fichier Word ou PDF', question.call_args.args[2])
            self.assertEqual(self.writes(), [])
        with patch.dict(sys.modules, {'quality_excel': SimpleNamespace(read_register=reader)}), \
             patch('quality_ui.QFileDialog.getOpenFileName', return_value=('/fictif/registre.xlsm', '')), \
             patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            self.panel.import_button.click()
        self.events()
        self.assertEqual(self.writes()[-1], ('/processes/7/quality/import', payload))
        self.assertEqual(self.panel.documents_table.rowCount(), 1)
        self.assertFalse(self.panel.import_button.isEnabled())

    def test_conflicting_edit_stays_open_with_server_message(self):
        form = DocumentForm(self.panel, self.api.snapshot['documents'][0])
        form.show()
        self.api.error = Error('Cette fiche a été modifiée. Rechargez-la avant de réessayer.', 409)
        form.save()
        self.events()
        self.assertTrue(form.isVisible())
        self.assertIn('Rechargez-la', form.error.text())
        self.assertEqual(self.panel.snapshot['documents'][0]['version'], 3)

    def test_expired_session_in_form_clears_private_content_and_reaches_host(self):
        form = DocumentForm(self.panel, self.api.snapshot['documents'][0])
        form.show()
        self.events()
        form.title.setText('Modification fictive')
        self.api.error = Error('Session expirée.', 401)
        form.save()
        self.events()
        self.assertEqual(form.result(), QDialog.Rejected)
        self.assertFalse(form.isVisible())
        self.assertEqual(self.host.auth_errors[0].status, 401)
        self.assertEqual(self.panel.snapshot, {})
        self.assertEqual(self.panel.documents_table.rowCount(), 0)
        self.assertFalse(self.panel.tabs.isEnabled())

    def test_refresh_password_requirement_clears_private_content(self):
        self.api.error = Error('Remplacez le mot de passe provisoire.', 428)
        self.panel.reload()
        self.events()
        self.assertEqual(self.host.auth_errors[0].status, 428)
        self.assertEqual(self.panel.snapshot, {})
        self.assertEqual(self.panel.history_table.rowCount(), 0)

    def test_settings_scroll_keep_save_accessible_and_catalog_edits_are_unsaved(self):
        form = SettingsForm(self.panel)
        form.show()
        self.events()
        self.assertGreater(form.scroll.verticalScrollBar().maximum(), 0)
        self.assertLessEqual(form.buttons.geometry().bottom(), form.height())
        self.assertGreaterEqual(form.buttons.geometry().top(), form.scroll.geometry().bottom())
        form.catalog_tables['people'].item(0, 0).setText('Autre personne fictive')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel):
            form.reject()
        self.assertTrue(form.isVisible())
        self.assertEqual(self.writes(), [])
        form.save()
        payload = self.writes()[-1][1]
        self.assertEqual(payload['catalogs']['people'][0], 'Autre personne fictive')
        self.assertEqual(payload['review_months'], 36)
        self.assertEqual(form.result(), QDialog.Accepted)

    def test_archived_space_is_read_only_even_with_management_flag(self):
        self.api.snapshot['process']['archived'] = True
        self.api.snapshot['can_edit'] = False
        self.api.snapshot['can_manage'] = True
        self.panel.reload()
        self.assertFalse(self.panel.can_edit)
        self.assertFalse(self.panel.can_manage)
        self.assertFalse(self.panel.new_button.isEnabled())
        self.assertFalse(self.panel.settings_button.isVisible())


@unittest.skipUnless(QT_AVAILABLE, 'PySide6 nécessaire au parcours client/serveur du registre')
class QualityServerUITests(unittest.TestCase):
    """Le vrai client HTTP et MainWindow utilisent une base métier temporaire."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from core import Store, digest
        from transport import Server, Client
        from ui import MainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)
        with self.store.connect() as connection:
            connection.execute('INSERT INTO users(id,username,name,email,password,admin) VALUES(?,?,?,?,?,?)',
                (1, 'compte-fictif', 'Compte fictif', '', digest('Test-fictif-2026!'), 1))
            connection.execute('INSERT INTO processes(id,title,kind,description,owner_id) VALUES(?,?,?,?,?)',
                (1, 'Espace qualité fictif', 'Processus qualité', 'Description fictive', 1))
            connection.execute('INSERT INTO members(pid,uid) VALUES(1,1)')
        self.server = Server(('127.0.0.1', 0), self.store)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = Client(f'http://127.0.0.1:{self.server.server_port}')
        self.api.login('compte-fictif', 'Test-fictif-2026!')
        self.window = MainWindow(self.api)
        self.window.show()
        self.window.quality_registry()
        self.events()

    def tearDown(self):
        self.window.close()
        self.server.shutdown()
        self.server.server_close()
        self.events()
        self.tmp.cleanup()

    def events(self):
        self.app.processEvents()
        self.app.processEvents()

    def submit_modal(self, action, fill):
        errors = []
        def submit():
            form = self.app.activeModalWidget()
            try:
                self.assertIsNotNone(form)
                fill(form)
                self.assertEqual(form.result(), QDialog.Accepted, form.error.text())
            except BaseException as error:
                errors.append(error)
            finally:
                if form is not None and form.result() != QDialog.Accepted:
                    QDialog.reject(form)
        QTimer.singleShot(0, submit)
        action()
        self.events()
        if errors:
            raise errors[0]

    def test_real_mainwindow_creates_edits_revises_restores_and_handles_expired_session(self):
        # Keep exercising the legacy form against a compatible server. The generated-file flow has dedicated tests.
        self.window.quality_panel.snapshot['features'].remove('document_workflow')
        window = self.window
        registry = window.quality_panel
        window.nav_quality.setChecked(True)
        def create(form):
            self.assertIsInstance(form, DocumentForm)
            form.doc_type.setCurrentIndex(form.doc_type.findData('PR'))
            form.process_code.setCurrentIndex(form.process_code.findData('SMQ'))
            form.title.setText('Procédure fictive initiale')
            form.indice.setText('A')
            form.effect_date.setText('31/10/2026')
            form.status.setCurrentText('En rédaction')
            form.writer.setEditText('Rédacteur fictif')
            form.verifier.setEditText('Vérificateur fictif')
            form.approver.setEditText('Approbateur fictif')
            form.classification.setCurrentText('Interne')
            form.location.setText(r'\\serveur\qualite\procedure.docx')
            form.save()
        self.submit_modal(registry.new_button.click, create)
        document = registry.selected_document()
        self.assertEqual(document['reference'], 'PR-SMQ-001')
        self.assertEqual(document['effect_date'], '2026-10-31')
        def edit(form):
            self.assertEqual(form.effect_date.text(), '31/10/2026')
            form.title.setText('Procédure fictive corrigée')
            form.effect_date.setText('05/11/2026')
            form.save()
        self.submit_modal(registry.edit_button.click, edit)
        self.assertEqual(registry.selected_document()['version'], 2)
        def revise(form):
            self.assertIsInstance(form, RevisionForm)
            self.assertEqual(form.status.currentData(), '')
            form.effect_date.setText('06/11/2026')
            form.status.setCurrentIndex(form.status.findData('En approbation'))
            form.nature.setPlainText('Clarification fictive')
            form.reason.setCurrentText('Révision')
            form.save()
        self.submit_modal(registry.revision_button.click, revise)
        snapshot = self.api.request('/quality')
        self.assertEqual(snapshot['documents'][0]['indice'], 'B')
        self.assertEqual(snapshot['documents'][0]['effect_date'], '2026-11-06')
        self.assertEqual(snapshot['documents'][0]['status'], 'En approbation')
        self.assertEqual(snapshot['documents'][0]['version'], 3)
        self.assertEqual(snapshot['history'][0]['title'], 'Procédure fictive corrigée')
        self.assertEqual(registry.history_table.rowCount(), 1)
        for width, height in [(1120, 700), (1280, 800)]:
            window.resize(width, height)
            self.events()
            self.assertGreater(registry.documents_table.viewport().width(), 400)
            self.assertGreater(registry.documents_table.horizontalScrollBar().maximum(), 0)
        registry.search.setText('corrigée')
        registry.tabs.setCurrentIndex(2)
        before = registry.get_state()
        window.quality_registry()
        self.events()
        self.assertEqual(window.quality_panel.get_state(), before)
        window.dashboard()
        window.go_back()
        self.events()
        registry = window.quality_panel
        self.assertEqual(registry.get_state(), before)
        def expire(form):
            self.store.sessions.clear()
            form.title.setText('Changement refusé après expiration')
            form.save()
            self.assertEqual(form.result(), QDialog.Rejected)
            self.assertEqual(registry.snapshot, {})
        # Le formulaire est rejeté sur 401 ; le gestionnaire MainWindow traite ensuite la fermeture.
        errors = []
        def expire_modal():
            form = self.app.activeModalWidget()
            try:
                expire(form)
            except BaseException as error:
                errors.append(error)
                QDialog.reject(form)
        QTimer.singleShot(0, expire_modal)
        registry.open_edit_document()
        self.events()
        if errors:
            raise errors[0]
        self.assertIsNone(self.api.user)
        self.assertIsNone(window.detail)
        self.assertEqual(window._view, ('home',))
        self.assertFalse(window.back_button.isEnabled())


if __name__ == '__main__':
    unittest.main()
