"""Export complet des filtres, pagination et images ; sans Office et sans données d'entreprise."""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from PySide6.QtCore import QDate, QSize
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtWidgets import QApplication, QDialog
    from PySide6.QtPdf import QPdfDocument
    from planning_pdf import snapshot, page_plan, export_pdf
    from space_ui import SpaceForm
    from branding_ui import normalize_logo
    from pdf_check import loaded_pdf, pdf_contents, ensure_pdf_fonts
    QT_AVAILABLE = True
except ModuleNotFoundError as exc:
    if not (exc.name or '').startswith(('PySide6', 'shiboken6')): raise
    QT_AVAILABLE = False
from core import Error


def task(tid, **changes):
    value = dict(id=tid, title=f'Action de contrôle {tid}', assignee_name='Collaborateur exemple',
        start='2026-11-01', end='2026-12-31', status='En cours', progress=45, predecessor=None, doc_count=0, required_doc=False)
    value.update(changes); return value


class FakeAPI:
    def __init__(self): self.saved = None
    def request(self, path, data=None):
        if path == '/users': return [dict(id=1, name='Coordinateur exemple', active=1)]
        if path == '/cards': return [dict(id=3, title='Processus parent')]
        self.saved = data; return {'id': 9}


@unittest.skipUnless(QT_AVAILABLE, 'PySide6 nécessaire pour le PDF et le formulaire')
class PlanningPDFTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ensure_pdf_fonts()

    def setUp(self): self.temp = tempfile.TemporaryDirectory()
    def tearDown(self): self.app.processEvents(); self.temp.cleanup()

    def data(self, tasks=(), start='2026-11-01', end='2026-11-30', mode='Jour', **changes):
        process = dict(id=1, title='Projet exemple client', kind='Projet', project_type='Client',
            case_number='AFF-2026-001', project_start='2026-10-01')
        process.update(changes)
        return snapshot(process, tasks, start, end, mode, today=date(2026, 11, 6),
                        exported_at=datetime(2026, 11, 6, 12, 0, tzinfo=timezone.utc))

    def read_pdf(self, path):
        return pdf_contents(path)

    def test_snapshot_filters_overlap_and_is_independent_of_later_edits(self):
        tasks = [task(1, end='2026-11-01'), task(2, start='2026-11-30'), task(3, start='2026-12-01')]
        data = self.data(tasks)
        tasks[0]['title'] = 'Modifié après clic'
        self.assertEqual([t['id'] for t in data.tasks], [1, 2])
        self.assertNotEqual(data.tasks[0]['title'], tasks[0]['title'])

    def test_export_all_rows_and_dates_beyond_the_viewport_with_repeated_headers(self):
        data = self.data([task(i) for i in range(1, 22)], end='2026-12-31')
        path = Path(self.temp.name) / 'planning.pdf'
        expected = len(page_plan(data)[0]) * len(page_plan(data)[1])
        self.assertEqual(export_pdf(path, data), expected)
        count, text = self.read_pdf(path)
        self.assertEqual(count, expected); self.assertGreater(count, 3)
        for value in ['Action de contrôle 1', 'Action de contrôle 21', '31/12/2026', 'AFF-2026-001', f'Page {count}/{count}']:
            self.assertIn(value, text)
        self.assertEqual(text.count('TÂCHE / RESPONSABLE'), count)
        self.assertEqual(text.count('Projet exemple client'), count)

    def test_scales_december_january_empty_range_and_page_limit(self):
        counts = []
        for mode in ('Jour', 'Semaine', 'Mois'):
            data = self.data([task(1, start='2026-12-01', end='2027-01-31')], start='2026-12-01', end='2027-01-31', mode=mode)
            path = Path(self.temp.name) / (mode + '.pdf')
            counts.append(export_pdf(path, data)); self.assertIn('2027', self.read_pdf(path)[1])
        self.assertGreater(counts[0], counts[1]); self.assertGreaterEqual(counts[1], counts[2])
        path = Path(self.temp.name) / 'vide.pdf'; export_pdf(path, self.data())
        self.assertIn('Aucune tâche', self.read_pdf(path)[1])
        original = path.read_bytes()
        with self.assertRaisesRegex(Error, '500 pages'):
            export_pdf(path, self.data(start='2026-01-01', end='2125-12-31'))
        self.assertEqual(path.read_bytes(), original)
        short = Path(self.temp.name) / 'trois-jours.pdf'
        export_pdf(short,self.data(start='2027-01-13',end='2027-01-15',mode='Semaine'))
        self.assertIn('01/27',self.read_pdf(short)[1])

    def test_logo_normalization_transparency_and_pdf_render(self):
        original = QImage(1200, 300, QImage.Format_RGBA8888); original.fill(QColor(0, 106, 123, 80))
        source = Path(self.temp.name) / 'logo.png'; original.save(str(source))
        logo = normalize_logo(source)
        path = Path(self.temp.name) / 'logo.pdf'; export_pdf(path, self.data([task(1)]), logo)
        with loaded_pdf(path) as doc:
            image = doc.render(0, QSize(1120, 790)); self.assertFalse(image.isNull())
            self.assertEqual(image.pixelColor(0,0),QColor('white'))
        broken = Path(self.temp.name) / 'faux.png'; broken.write_bytes(b'not a png')
        with self.assertRaises(Error): normalize_logo(broken)

    def test_long_names_are_fully_exported_and_dependencies_cross_page_boundaries(self):
        title = 'Étude et vérification de conception avec contrôle des interfaces et validation de toutes les contraintes du client avant transmission du dossier final'
        data = self.data([task(1, title=title), task(2, predecessor=1)], title='Projet de conception et de validation ' * 4)
        path = Path(self.temp.name) / 'long.pdf'; export_pdf(path, data)
        _, text = self.read_pdf(path)
        self.assertIn('dossier final', ' '.join(text.split()))

    def test_dynamic_fields_internal_client_process_and_subprocess(self):
        api = FakeAPI(); dialog = SpaceForm(api)
        dialog.show(); self.app.processEvents()
        self.assertTrue(dialog.nature.isVisible()); self.assertFalse(dialog.case_number.isVisible())
        dialog.nature.setCurrentText('Client'); self.assertTrue(dialog.case_number.isVisible()); self.assertTrue(dialog.project_start.isVisible())
        dialog.case_number.setText('AFF-99'); dialog.project_start.setDate(QDate(2026, 11, 6))
        dialog.title.setText('Projet'); dialog.desc.setPlainText('Description'); dialog.save()
        self.assertEqual(dialog.result(), QDialog.Accepted); self.assertEqual(api.saved['case_number'], 'AFF-99')
        dialog.show(); self.app.processEvents()
        for kind in ('Processus qualité', 'Sous-processus'):
            dialog.kind.setCurrentText(kind)
            self.assertFalse(dialog.nature.isVisible()); self.assertFalse(dialog.case_number.isVisible()); self.assertTrue(dialog.family.isVisible())
        dialog.deleteLater()

    def test_legacy_server_form_sends_only_original_fields(self):
        api = FakeAPI(); dialog = SpaceForm(api, supports_details=False)
        dialog.show(); self.app.processEvents()
        self.assertFalse(dialog.nature.isVisible()); self.assertFalse(dialog.family.isVisible())
        dialog.title.setText('Projet'); dialog.desc.setPlainText('Description'); dialog.save()
        self.assertEqual(set(api.saved), {'title', 'kind', 'description', 'owner_id', 'parent_id'})
        dialog.deleteLater()


if __name__ == '__main__': unittest.main()
