"""Parcours du lot pilotage sur service, SQLite et widgets de démonstration."""

import os
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import Error, Store
from folder_generator.core import Shortcut, _create_shortcut, load_model
from transport import Client, Server

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QFileInfo, QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QImage
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QListWidget, QMessageBox, QTabWidget
    from costing_ui import FinancialsPanel
    from document_register_ui import DocumentRegisterPanel
    from project_documents_ui import MODEL_PATH, FileDropArea, ProjectDocumentDialog, ProjectDocumentsPanel
    from ui import MainWindow
    from widgets import Form
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6', 'shiboken6')):
        raise
    QApplication = None


@unittest.skipUnless(QApplication is not None, 'PySide6 requis')
class PilotageDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        store = Store(self.root / 'demo', demo=True)
        server = Server(('127.0.0.1', 0), store)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.api = Client(f'http://127.0.0.1:{server.server_port}')
        self.api.login('admin', 'Demo-2026!')
        self.pid = self.api.request('/processes', {
            'kind': 'Projet', 'project_type': 'Client', 'case_number': 'DEMO-001',
            'title': 'Affaire démo', 'project_start': date.today().isoformat(),
        })['id']
        self.window = MainWindow(self.api, demo=True)
        self.addCleanup(self.close_window)

    def close_window(self):
        self.window.close()
        self.app.processEvents()

    def tab(self, name):
        tabs = self.window._tabs
        return next(tabs.widget(i) for i in range(tabs.count()) if tabs.tabText(i) == name)

    def test_windows_shortcut_is_staged_locally_before_copy(self):
        project = self.root / 'projet'
        project.mkdir()
        shortcut = Shortcut(project / 'administratif.lnk', project / 'administratif')
        shortcut.target.mkdir()
        staged = []

        def link_locally(filename):
            path = Path(filename)
            self.assertFalse(path.is_relative_to(project))
            path.write_bytes(b'Raccourci de test')
            staged.append(path)
            return True

        with patch('folder_generator.core.os', SimpleNamespace(name='nt')), patch('PySide6.QtCore.QFile') as file:
            file.return_value.link.side_effect = link_locally
            _create_shortcut(shortcut)
            self.assertEqual(shortcut.path.read_bytes(), b'Raccourci de test')
            self.assertFalse(staged[0].exists())
            file.assert_called_once_with(str(shortcut.target))
            with self.assertRaises(FileExistsError):
                _create_shortcut(shortcut)
        self.assertEqual(shortcut.path.read_bytes(), b'Raccourci de test')

    def test_create_and_copy_from_explorer(self):
        self.window.open_process(self.pid)
        tabs = self.tab('Registre documentaire')
        self.assertIsInstance(tabs, QTabWidget)
        self.assertIsInstance(tabs.widget(1), DocumentRegisterPanel)
        panel = tabs.widget(0)
        self.assertIsInstance(panel, ProjectDocumentsPanel)
        destination = Path(panel.demo_folder)
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(self.root)), \
                patch.object(QMessageBox, 'warning') as warning:
            panel.create_structure()
            warning.assert_called_once()
            self.assertFalse(panel.root)
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(destination)), \
                patch.object(QMessageBox, 'information'), patch.object(QMessageBox, 'warning') as warning:
            panel.create_structure()
            warning.assert_not_called()
        root = Path(panel.root)
        self.assertEqual(root.parent, destination)
        self.assertEqual(root.name, 'DEMO-001_Affaire_démo')
        model = load_model(MODEL_PATH)
        self.assertEqual(1 + sum(p.is_dir() and not p.is_symlink() for p in root.rglob('*')), model.total_count)
        self.assertEqual(len(model.folders), 8)
        self.assertEqual(model.subfolder_count, 58)
        self.assertTrue((root / '01_OFFRE' / '05_Qualification_logiciels').is_dir())
        self.assertTrue((root / '04_ACHATS' / 'Nom_du_fournisseur').is_dir())
        self.assertTrue((root / '06_QUALITE' / '04_LOFC').is_dir())
        self.assertTrue((root / '06_QUALITE' / '04_Contrôles_&_PV').is_dir())
        self.assertTrue((root / '07_DIFFUSION' / '01_Transmission_des_documents' / 'Livrables').is_dir())
        self.assertTrue(all(not any(char.isspace() for char in p.name) for p in root.rglob('*')))
        self.assertEqual(len(model.shortcuts), 1)
        shortcut = root / '02_COMMANDE_CLIENT' / '05_Administratif_&_contrats_(raccourci).lnk'
        self.assertEqual(Path(QFileInfo(str(shortcut)).symLinkTarget()).resolve(),
                         (root / '00_GESTION_PROJET' / '04_Administratif_&_contrats').resolve())

        root_item = panel.tree.topLevelItem(1)
        studies = next(root_item.child(index) for index in range(root_item.childCount())
                       if root_item.child(index).text(0) == '05_ETUDES')
        cao = next(studies.child(index) for index in range(studies.childCount())
                   if studies.child(index).text(0) == '02_CAO')
        target = next(cao.child(index) for index in range(cao.childCount())
                      if cao.child(index).text(0) == 'CAO_BE')
        panel.tree.setCurrentItem(target)
        folder = '05_ETUDES/02_CAO/CAO_BE'
        source = self.root / 'consigne.txt'
        source.write_bytes(b'Essai de classement.')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])

        def enter_fields(dialog):
            self.assertEqual(dialog.folder.currentData(), folder)
            self.assertEqual(dialog.title.text(), 'consigne')
            dialog.reference.setText('DEMO-DOC')
            return QDialog.Accepted

        def drop_file():
            event = QDropEvent(QPointF(5, 5), Qt.CopyAction | Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
            panel.drop_area.dropEvent(event)
            self.assertTrue(event.isAccepted())
            self.assertEqual(event.dropAction(), Qt.CopyAction)

        with patch.object(ProjectDocumentDialog, 'exec', enter_fields), \
                patch.object(QMessageBox, 'information'), patch.object(QMessageBox, 'warning') as warning:
            drop_file()
            drop_file()
            warning.assert_not_called()
        copied = root / folder / source.name
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(len(panel.documents), 1)
        self.assertEqual(panel.documents[0]['reference'], 'DEMO-DOC')
        self.assertEqual(panel.documents[0]['relative_path'], f'{folder}/consigne.txt')
        self.assertEqual(panel.table.rowCount(), 1)
        panel.tree.setCurrentItem(panel.tree.topLevelItem(1))
        self.assertEqual(panel.table.rowCount(), 0)

        project_doc = panel.documents[0]
        today = date.today().isoformat()
        task = dict(pid=self.pid, title='Vérifier le plan', assignee=self.api.user['id'],
                    start=today, end=today, required_doc=True)
        tid = self.api.request('/tasks', task)['id']
        self.window.open_process(self.pid, focus_tid=tid)

        def link_project_file(dialog):
            sources = dialog.findChild(QTabWidget)
            self.assertEqual([sources.tabText(i) for i in range(sources.count())],
                             ['Dossiers du projet', 'Registre qualité'])
            choices = sources.widget(0).findChild(QListWidget)
            self.assertEqual(choices.count(), 1)
            self.assertIn(project_doc['relative_path'], choices.item(0).text())
            choices.item(0).setCheckState(Qt.Checked)
            dialog.save()
            return dialog.result()

        before = sorted(path.relative_to(root) for path in root.rglob('*'))
        with patch.object(Form, 'exec', link_project_file):
            self.window.associate_documents()
        self.assertEqual(self.window.selected_doc(), ('project', project_doc['id']))
        self.assertEqual(self.window.detail['registry_documents'], [])
        task_data = self.window.detail['tasks'][0]
        self.assertEqual(task_data['available_doc_count'], 1)
        self.assertEqual(task_data['doc_count'], 1)
        with patch.object(QDesktopServices, 'openUrl', return_value=True) as opened:
            self.window.open_document()
        self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), copied)

        route = f'/tasks/{tid}/quality-documents'
        with self.assertRaises(Error) as stale:
            self.api.request(route, dict(version=task_data['version'] - 1, document_ids=[], project_document_ids=[]))
        self.assertEqual(stale.exception.status, 409)
        other = self.api.request('/processes', {
            'kind': 'Projet', 'project_type': 'Client', 'case_number': 'DEMO-002',
            'title': 'Autre affaire', 'project_start': today,
        })['id']
        other_tid = self.api.request('/tasks', {**task, 'pid': other})['id']
        with self.assertRaises(Error) as outside:
            self.api.request(f'/tasks/{other_tid}/quality-documents',
                             dict(version=1, document_ids=[], project_document_ids=[project_doc['id']]))
        self.assertEqual(outside.exception.status, 404)

        self.api.request(f'/tasks/{tid}', {**task, 'status': 'Terminée', 'version': task_data['version']})
        self.window.open_process(self.pid, focus_tid=tid)
        quality_doc = self.api.request('/quality/documents', {
            'title': 'Consigne interne', 'doc_type': 'PR', 'process_code': 'SMQ', 'indice': 'A',
            'writer': 'Rédacteur', 'verifier': 'Vérificateur', 'approver': 'Approbateur',
        })['document']
        self.api.request(f'/processes/{self.pid}/document-register', dict(document_ids=[quality_doc['id']]))
        self.api.request(route, dict(version=self.window.detail['tasks'][0]['version'], document_ids=[quality_doc['id']]))
        self.window.open_process(self.pid, focus_tid=tid)
        self.assertEqual(self.window.doc_list.count(), 2)
        self.window.doc_list.setCurrentRow(1)
        self.assertEqual(self.window.selected_doc(), ('project', project_doc['id']))
        with patch.object(self.window, 'confirm', return_value=True):
            self.window.unlink_document()
        self.assertEqual(self.window.doc_list.count(), 1)
        self.assertEqual(self.window.selected_doc(), ('quality', quality_doc['id']))
        remaining = self.api.request(f'/processes/{self.pid}/project-documents')['documents']
        self.assertEqual([d['id'] for d in remaining], [project_doc['id']])
        self.assertEqual(copied.read_bytes(), source.read_bytes())
        self.assertEqual(sorted(path.relative_to(root) for path in root.rglob('*')), before)

    def test_image_without_attachment_shows_clear_message(self):
        area = FileDropArea()
        mime = QMimeData()
        mime.setImageData(QImage(1, 1, QImage.Format_RGB32))
        enter = QDragEnterEvent(QPoint(2, 2), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        area.dragEnterEvent(enter)
        self.assertTrue(enter.isAccepted())
        errors = []
        area.unsupported_drop.connect(errors.append)
        event = QDropEvent(QPointF(2, 2), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        area.dropEvent(event)
        self.assertTrue(event.isAccepted())
        self.assertEqual(len(errors), 1)
        self.assertIn('sans fichier joint', errors[0])

    def test_existing_folder_and_space_permissions(self):
        self.window.open_process(self.pid)
        panel = self.tab('Registre documentaire').widget(0)
        existing = Path(panel.demo_folder) / 'Affaire existante'
        legacy = existing / '06_FABRICATION' / '01_Mise en fabrication'
        legacy.mkdir(parents=True)
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(existing)):
            panel.associate_folder()
        self.assertEqual(Path(panel.root), existing)
        self.assertIn(legacy.relative_to(existing).as_posix(), panel.folders)
        self.assertNotIn('06_QUALITE', panel.folders)
        with self.assertRaises(Error):
            self.api.request('/processes/1/folder', {'path': str(existing)})
        with self.assertRaises(Error):
            self.api.request('/processes/2/project-documents')
        for pid in (1, 2, 3):
            self.window.open_process(pid)
            self.assertIsInstance(self.tab('Registre documentaire'), DocumentRegisterPanel)
            self.assertIsInstance(self.tab('Portefeuille et coûts'), FinancialsPanel)

    def test_cost_tree_persists_and_margin_is_optional(self):
        self.window.open_process(2)
        panel = self.tab('Portefeuille et coûts')
        panel.add_row()
        panel.add_child()
        parent = panel.table.topLevelItem(0)
        parent.setText(3, '200')
        child = parent.child(0)
        child.setText(3, '100')
        child.setText(4, '20')
        panel.resize(1250, 500)
        panel.show()
        self.app.processEvents()
        header = panel.table.header()
        self.assertLess(header.sectionSize(4), 2 * header.sectionSize(3))
        self.assertLess(header.sectionViewportPosition(4) + header.sectionSize(4),
                        panel.table.viewport().width())
        self.assertIn('120,00', panel.actual_total.text())
        self.assertEqual(panel.margin.text(), '')
        panel.revenue.setValue(1000)
        self.assertIn('880,00', panel.margin.text())
        with patch.object(QMessageBox, 'information'), patch.object(QMessageBox, 'warning') as warning:
            panel.save()
            warning.assert_not_called()
        self.window.open_process(2)
        panel = self.tab('Portefeuille et coûts')
        self.assertIn('880,00', panel.margin.text())
        self.assertEqual(panel.table.topLevelItem(0).childCount(), 1)
        self.assertEqual(self.api.request('/processes/1/financials')['rows'], [])
        self.api.login('bruno', 'Demo-2026!')
        self.window.open_process(2)
        panel = self.tab('Portefeuille et coûts')
        self.assertFalse(panel.save_button.isEnabled())
        self.assertFalse(panel.table.topLevelItem(0).flags() & Qt.ItemIsEditable)
        with self.assertRaises(Error) as forbidden:
            self.api.request('/processes/2/financials', panel.data)
        self.assertEqual(forbidden.exception.status, 403)
