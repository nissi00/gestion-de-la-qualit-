"""Import local de métadonnées OOXML, sur des archives entièrement synthétiques."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Error
from quality_excel import read_register


NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
HEADERS = ['Référence', 'Intitulé du document', 'Type', 'Processus', 'N°', 'Indice',
           "Date d'effet", 'Rédacteur', 'Approbateur', 'Statut', 'Classification',
           'Prochaine revue', 'Alerte revue', 'Contrôle', 'Emplacement GED / lien']


def sheet(rows):
    data = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row, 1):
            if value is None:
                continue
            col, n = '', c
            while n:
                n, digit = divmod(n - 1, 26)
                col = chr(65 + digit) + col
            address = col + str(r)
            if type(value) in (int, float):
                cells.append(f'<c r="{address}"><v>{value}</v></c>')
            elif isinstance(value, dict):
                cache = f'<v>{escape(value["cached"])}</v>' if value.get('cached') is not None else ''
                cells.append(f'<c r="{address}" t="str"><f>""</f>{cache}</c>')
            else:
                cells.append(f'<c r="{address}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        data.append(f'<row r="{r}">{"".join(cells)}</row>')
    return f'<worksheet xmlns="{NS}"><sheetData>{"".join(data)}</sheetData></worksheet>'


def fixture(path, *, row=None, epoch=False, history=True, workbook_xml=None, history_nature='Création exemple'):
    if row is None:
        row = [dict(cached=None), 'Procédure exemple', 'PR', 'SMQ', 7, 'A', 45351,
               'Rédacteur exemple', 'Approbateur exemple', 'En vigueur', 'Interne',
               'formule ignorée', 'formule ignorée', 'colonne ignorée', r'\\partage\qualite\exemple.docx']
    names = ['Liste Maître', 'Historique des révisions'] if history else ['Liste Maître']
    sheets = ''.join(f'<sheet name="{name}" sheetId="{i}" r:id="r{i}"/>' for i, name in enumerate(names, 1))
    document = workbook_xml or (f'<workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                                f'<workbookPr date1904="{int(epoch)}"/><sheets>{sheets}</sheets></workbook>')
    relationships = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + ''.join(
        f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
        for i in range(1, len(names) + 1)) + '</Relationships>'
    with ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', document)
        z.writestr('xl/_rels/workbook.xml.rels', relationships)
        z.writestr('xl/worksheets/sheet1.xml', sheet([HEADERS, row]))
        if history:
            z.writestr('xl/worksheets/sheet2.xml', sheet([
                ['Référence', 'Intitulé (auto)', 'Indice', "Date d'effet", 'Nature de la modification', 'Motif', 'Rédacteur', 'Approbateur'],
                ['PR-SMQ-007', 'Procédure exemple', 'A', 45351, history_nature, 'Création', 'Rédacteur exemple', 'Approbateur exemple'],
                [None, dict(cached='')],
            ]))
        # Le parseur doit ignorer ce contenu, sans jamais l'exécuter.
        z.writestr('xl/vbaProject.bin', b'ignored macro bytes')


class QualityExcelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'registre.xlsm'

    def tearDown(self):
        self.temp.cleanup()

    def test_optional_verifier_column_is_mapped_without_requiring_it_in_old_history(self):
        row=[None,'Procédure exemple','PR','SMQ',7,'A',45351,'Rédacteur','Approbateur',
             'En vigueur','Interne','','','',r'\\serveur\qualite\exemple.docx','Vérificateur déclaré']
        with patch(__name__+'.HEADERS',HEADERS+['Vérificateur']):
            fixture(self.path,row=row)
        result=read_register(self.path)
        self.assertEqual(result['documents'][0]['verifier'],'Vérificateur déclaré')
        self.assertEqual(result['history'][0]['verifier'],'')

    def test_metadata_reference_dates_and_history_without_changing_source(self):
        fixture(self.path)
        before = hashlib.sha256(self.path.read_bytes()).digest()
        result = read_register(self.path)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).digest(), before)
        self.assertEqual(len(result['documents']), 1)
        self.assertEqual(len(result['history']), 1)
        doc = result['documents'][0]
        self.assertEqual(doc['reference'], 'PR-SMQ-007')
        self.assertEqual(doc['effect_date'], '2024-02-29')
        self.assertNotIn('review_date', doc)
        self.assertNotIn('control', doc)
        self.assertTrue(doc['location'].endswith('.docx'))
        self.assertEqual(result['history'][0]['reference'], doc['reference'])
        self.assertEqual(list(Path(self.temp.name).iterdir()), [self.path])

    def test_excel_1904_epoch_is_respected(self):
        fixture(self.path, epoch=True)
        result = read_register(self.path)
        self.assertEqual(result['documents'][0]['effect_date'], '2028-03-01')

    def test_reference_cache_conflict_does_not_silently_renumber(self):
        row = ['PR-SMQ-008', 'Exemple', 'PR', 'SMQ', 7, 'A']
        fixture(self.path, row=row, history=False)
        with self.assertRaisesRegex(Error, 'incohérente'):
            read_register(self.path)

    def test_missing_number_is_reported_instead_of_recreated(self):
        fixture(self.path, row=['', 'Exemple', 'PR', 'SMQ', None, 'A'])
        with self.assertRaisesRegex(Error, 'N°'):
            read_register(self.path)

    def test_french_date_and_missing_optional_history(self):
        fixture(self.path, row=['', 'Exemple', 'PR', 'SMQ', 7, 'A', '29/02/2024'], history=False)
        result = read_register(self.path)
        self.assertEqual(result['documents'][0]['effect_date'], '2024-02-29')
        self.assertEqual(result['history'], [])

    def test_retired_reference_in_excel_history_remains_reserved(self):
        fixture(self.path, history_nature='Changement de type / processus - ancienne référence : REG-R&D-015')
        self.assertEqual(read_register(self.path)['history'][0]['old_reference'], 'REG-R&D-015')

    def test_xml_doctype_rejected_for_utf8_and_utf16(self):
        text = f'<!DOCTYPE workbook [<!ENTITY test "forbidden">]><workbook xmlns="{NS}">&test;</workbook>'
        for encoding in ('utf-8', 'utf-16'):
            with self.subTest(encoding=encoding):
                fixture(self.path, workbook_xml=text.encode(encoding))
                with self.assertRaisesRegex(Error, 'XML non autorisée'):
                    read_register(self.path)

    def test_unreadable_encrypted_or_unsupported_archive_is_a_user_error(self):
        fixture(self.path)
        for error in (RuntimeError('encrypted'), NotImplementedError('compression'), EOFError('truncated')):
            with self.subTest(error=type(error).__name__), patch('quality_excel.ZipFile', side_effect=error):
                with self.assertRaisesRegex(Error, 'Lecture du classeur impossible'):
                    read_register(self.path)

    def test_size_and_format_limits(self):
        fixture(self.path)
        with patch('quality_excel.MAX_FILE_BYTES', 1), self.assertRaisesRegex(Error, '8 Mo'):
            read_register(self.path)
        with patch('quality_excel.MAX_EXPANDED_BYTES', 1), self.assertRaisesRegex(Error, 'décompressé'):
            read_register(self.path)
        with self.assertRaisesRegex(Error, '.xlsx ou .xlsm'):
            read_register(self.path.with_suffix('.txt'))


if __name__ == '__main__':
    unittest.main()
