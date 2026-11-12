"""PDF client : confidentialité, semaines ISO, pagination et repères facultatifs."""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    from PySide6.QtWidgets import QApplication
    from client_planning_pdf import snapshot,export_pdf,page_plan,parse_options
    from pdf_check import pdf_contents,ensure_pdf_fonts
    QT=True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6','shiboken6')):raise
    QT=False
from core import Error


@unittest.skipUnless(QT,'Qt nécessaire pour vérifier le document client')
class ClientPDFTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);ensure_pdf_fonts()

    def test_client_export_omits_internal_metadata_and_preserves_source_tasks(self):
        tasks=[dict(id=i,title='Opération '+str(i),start='2026-12-01',end='2027-01-20',
            status='En cours',progress=40,assignee_name='NOM_CONFIDENTIEL',description='COMMENTAIRE_CONFIDENTIEL',
            doc_count=7,required_doc=True,predecessor=None) for i in range(1,31)]
        tasks+=[dict(tasks[0],id=40,title='ARCHIVE_INTERNE',archived=True),dict(tasks[0],id=41,title='ANNULEE_INTERNE',status='Annulée')]
        options=parse_options('20/01/2027','21/12/2026 - 03/01/2027')
        data=snapshot(dict(title='Projet client',kind='Projet'),tasks,'2026-12-01','2027-01-31',options=options)
        self.assertEqual(tasks[0]['progress'],40);self.assertNotIn('display_name',tasks[0])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'planning.pdf';count=export_pdf(path,data);pages,text=pdf_contents(path)
        self.assertEqual(count,pages);self.assertGreater(pages,1)
        for value in ('Opération 1','Opération 30','S53','S01','Janvier 2027','Livraison','Périodes de vacances'):
            self.assertIn(value,text)
        for value in ('NOM_CONFIDENTIEL','COMMENTAIRE_CONFIDENTIEL','Documents associés','40 %','ARCHIVE_INTERNE','ANNULEE_INTERNE'):
            self.assertNotIn(value,text)

    def test_options_reject_invalid_ranges_and_delivery_outside_export(self):
        with self.assertRaises(Error):parse_options('31/02/2026')
        with self.assertRaises(Error):parse_options('', '03/01/2027 - 21/12/2026')
        with self.assertRaises(Error):
            snapshot(dict(title='Projet',kind='Projet'),[],'2026-12-01','2026-12-31',options=parse_options('01/01/2027'))

    def test_period_pagination_empty_tasks_and_atomic_failure(self):
        data=snapshot(dict(title='Projet',kind='Projet'),[],'2026-01-01','2027-12-31')
        self.assertGreater(len(page_plan(data)[0]),1)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'planning.pdf';export_pdf(path,data);before=path.read_bytes()
            self.assertIn('Aucune tâche',pdf_contents(path)[1])
            tasks=[dict(id=i,title='Action '+str(i),start='2026-01-01',end='2125-12-31',status='À faire') for i in range(31)]
            huge=snapshot(dict(title='Projet',kind='Projet'),tasks,'2026-01-01','2125-12-31')
            with self.assertRaisesRegex(Error,'500 pages'):export_pdf(path,huge)
            self.assertEqual(path.read_bytes(),before)


if __name__=='__main__':unittest.main()
