"""Registres libres : droits, transactions, concurrence, listes et import OOXML."""
import copy
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Store, Error
from register_structure import identifier, default_layout
from register_excel import read_workbook


def free_sheet(name='Feuille libre'):
    return dict(id=identifier(), kind='table', name=name, columns=[
        dict(id=identifier('c'), label='Nom', type='text', options=[], native=False),
        dict(id=identifier('c'), label='Montant', type='number', options=[], native=False)])


def workbook(path, definitions, extra_workbook='', styles=''):
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with ZipFile(path, 'w') as z:
        sheets = ''.join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="r{i}"/>' for i, (name, _) in enumerate(definitions, 1))
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>{sheets}</sheets>{extra_workbook}</workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships>'+''.join(
            f'<Relationship Id="r{i}" Target="worksheets/s{i}.xml" Type="{rel}/worksheet"/>' for i in range(1, len(definitions)+1))+'</Relationships>')
        for i, (_, content) in enumerate(definitions, 1):
            z.writestr(f'xl/worksheets/s{i}.xml', f'<worksheet xmlns="{ns}">{content}</worksheet>')
        if styles: z.writestr('xl/styles.xml', styles)


def cells(rows):
    from register_excel import column_name
    result = []
    for r, values in enumerate(rows, 1):
        for col, value in enumerate(values, 1):
            address = column_name(col)+str(r)
            if value is None: continue
            if type(value) in (float, int): result.append(f'<c r="{address}"><v>{value}</v></c>')
            else: result.append(f'<c r="{address}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
    return '<sheetData>'+''.join(result)+'</sheetData>'


class RegisterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory(); Store(cls.template.name, demo=True)

    @classmethod
    def tearDownClass(cls): cls.template.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); shutil.copytree(self.template.name, self.tmp.name, dirs_exist_ok=True)
        self.store = Store(self.tmp.name); self.r = self.store.register
        for uid in range(1, 5): self.store.sessions[str(uid)] = (uid, time.monotonic()+3600)
        self.token = '1'; self.pid = 1

    def tearDown(self): self.tmp.cleanup()

    def layout(self): return self.r.snapshot(self.token, 1)['layout']

    def add_sheet(self):
        sheet = free_sheet(); layout = self.layout(); layout['sheets'].append(sheet)
        self.r.save_layout(self.token, 1, layout); return sheet

    def write(self, sheet, values, rid=None, version=1, token='1'):
        return self.r.save_row(token, 1, sheet['id'], dict(layout_version=self.layout()['version'], version=version, values=values), rid)

    def error(self, code, fn):
        with self.assertRaises(Error) as cm: fn()
        self.assertEqual(cm.exception.status, code, str(cm.exception))

    def test_read_defaults_does_not_persist_and_structure_is_per_space(self):
        self.assertEqual(self.layout(), default_layout())
        with self.store.connect() as c: self.assertEqual(c.execute('SELECT COUNT(*) FROM register_layout').fetchone()[0], 0)
        layout = self.layout(); layout['sheets'][0]['name'] = 'Nos documents'; layout['sheets'][0]['columns'][1]['label'] = 'Désignation'
        self.r.save_layout(self.token, 1, layout)
        self.assertEqual(self.layout()['sheets'][0]['name'], 'Nos documents')
        self.assertEqual(self.r.snapshot(self.token, 2)['layout'], default_layout())
        self.error(409, lambda: self.r.save_layout(self.token, 1, layout))
        bad = self.layout(); bad['sheets'].pop()
        self.error(400, lambda: self.r.save_layout(self.token, 1, bad))

    def test_row_edit_is_versioned_logged_and_does_not_change_other_space(self):
        sheet = self.add_sheet(); a, b = [c['id'] for c in sheet['columns']]
        row = self.write(sheet, {a: 'Avant', b: '12,5'})
        result = self.write(sheet, {a: 'Après'}, row['id'])
        self.assertEqual(result['version'], 2)
        self.error(409, lambda: self.write(sheet, {a: 'Périmé'}, row['id']))
        snap = self.r.snapshot(self.token, 1)
        self.assertEqual(snap['rows'][0]['values'], {a: 'Après', b: 12.5})
        change = snap['changes'][0]
        self.assertEqual((change['old'], change['new'], change['actor_id']), ('Avant', 'Après', 1))
        self.assertEqual(self.r.snapshot(self.token, 2)['rows'], [])
        self.error(400, lambda: self.write(sheet, {b: 'pas un nombre'}, row['id'], 2))
        self.error(404, lambda: self.r.save_row(self.token, 2, sheet['id'], dict(layout_version=0, values={a: 'Autre'})))

    def test_permissions_archives_and_no_public_access(self):
        sheet = self.add_sheet(); cid = sheet['columns'][0]['id']
        self.error(401, lambda: self.r.snapshot('', 1))
        self.assertFalse(self.r.snapshot('4', 1)['can_edit'])
        self.error(403, lambda: self.r.save_layout('3', 1, self.layout()))
        self.write(sheet, {cid: 'Saisie membre'}, token='3')
        self.store.archive_process(self.token, 1, {'archived': True})
        self.assertFalse(self.r.snapshot('3', 1)['can_edit'])
        self.error(409, lambda: self.write(sheet, {cid: 'Interdit'}))

    def test_confirmed_free_sheet_deletion_removes_rows_and_respects_links(self):
        sheet = self.add_sheet()
        column = sheet['columns'][0]['id']
        row = self.write(sheet, {column: 'Donnée à supprimer'})
        linked = free_sheet('Utilise la liste')
        linked['columns'][0].update(type='choice', source={'sheet':sheet['id'], 'column':column, 'rows':[row['id']]})
        layout = self.layout()
        layout['sheets'].append(linked)
        self.r.save_layout(self.token, 1, layout)
        version = {'version': self.layout()['version']}
        self.error(403, lambda: self.r.delete_sheet('3', 1, sheet['id'], version))
        self.error(403, lambda: self.r.delete_sheet('1', 1, 'native-master', version))
        self.error(409, lambda: self.r.delete_sheet('1', 1, sheet['id'], version))
        self.r.delete_sheet('1', 1, linked['id'], version)
        self.error(409, lambda: self.r.delete_sheet('1', 1, sheet['id'], version))
        self.r.delete_sheet('1', 1, sheet['id'], {'version': self.layout()['version']})
        snapshot = self.r.snapshot('1', 1)
        self.assertNotIn(sheet['id'], {value['id'] for value in snapshot['layout']['sheets']})
        self.assertEqual(snapshot['rows'], [])
        self.assertFalse(any('Donnée à supprimer' in str(value) for value in snapshot['changes']))

    def test_import_is_additive_atomic_and_preserves_document_links(self):
        before_files = {p.name for p in self.store.docs.iterdir()}
        doc = self.store.quality.save_document(self.token, 1, dict(doc_type='PR', process_code='SMQ', title='Document existant'))
        sheet = free_sheet('Import entreprise'); cid = sheet['columns'][0]['id']
        rows = [dict(id=identifier('r'), sheet_id=sheet['id'], values={cid: 'Ligne Excel'})]
        bad = copy.deepcopy(rows)+[dict(id=identifier('r'), sheet_id=sheet['id'], values={'inconnu': 'Erreur'})]
        self.error(400, lambda: self.r.import_workbook(self.token, 1, dict(version=0, sheets=[sheet], rows=bad)))
        self.assertEqual(self.layout()['version'], 0); self.assertFalse(self.r.snapshot(self.token, 1)['rows'])
        self.r.import_workbook(self.token, 1, dict(version=0, sheets=[sheet], rows=rows))
        self.assertEqual(len(self.layout()['sheets']), 8)
        native = self.store.quality.snapshot(self.token, 1)['documents']
        self.assertEqual([d['id'] for d in native], [doc['id']])
        self.assertEqual({p.name for p in self.store.docs.iterdir()}, before_files)

    def test_native_additional_fields_are_atomic_and_keep_identifier_on_rename(self):
        layout = self.layout(); col = dict(id=identifier('c'), label='Site', type='choice', options=['Paris', 'Lyon'], native=False)
        layout['sheets'][0]['columns'].append(col); self.r.save_layout(self.token, 1, layout)
        payload = dict(doc_type='PR', process_code='SMQ', title='Avec champ libre', layout_version=1, register_values={col['id']: 'Paris'})
        doc = self.store.quality.save_document(self.token, 1, payload)
        self.assertEqual(self.r.snapshot(self.token, 1)['native_values'][str(doc['id'])][col['id']], 'Paris')
        payload = dict(title='Ne pas enregistrer', version=doc['version'], layout_version=1, register_values={col['id']: 'Invalide'})
        self.error(400, lambda: self.store.quality.save_document(self.token, 1, payload, doc['id']))
        self.assertEqual(self.store.quality.snapshot(self.token, 1)['documents'][0]['title'], 'Avec champ libre')
        layout = self.layout(); layout['sheets'][0]['columns'][-1]['label'] = 'Agence'; self.r.save_layout(self.token, 1, layout)
        self.assertEqual(self.r.snapshot(self.token, 1)['native_values'][str(doc['id'])][col['id']], 'Paris')

    def test_lists_follow_source_cell_changes_and_reject_new_invalid_values(self):
        source, target = free_sheet('Options'), free_sheet('Suivi')
        rid = identifier('r'); sc, tc = source['columns'][0]['id'], target['columns'][0]['id']
        target['columns'][0].update(type='choice', options=['Ancien'], source=dict(sheet=source['id'], column=sc, rows=[rid]))
        self.r.import_workbook(self.token, 1, dict(version=0, sheets=[source, target], rows=[dict(id=rid, sheet_id=source['id'], values={sc: 'Ancien'})]))
        self.write(source, {sc: 'Nouveau'}, rid)
        state = self.r.snapshot(self.token, 1)
        definition = state['layout']['sheets'][-1]['columns'][0]
        self.assertEqual(definition['options'], ['Nouveau'])
        self.error(400, lambda: self.write(target, {tc: 'Ancien'}))
        row = self.write(target, {tc: 'Nouveau'})
        self.assertTrue(row['ok'])

    def test_failed_type_change_rolls_back_and_import_keeps_legacy_numeric_choices(self):
        sheet = self.add_sheet(); cid = sheet['columns'][0]['id']
        self.write(sheet, {cid: 'Texte conservé'})
        layout = self.layout(); layout['sheets'][-1]['columns'][0]['type'] = 'number'
        self.error(400, lambda: self.r.save_layout(self.token, 1, layout))
        self.assertEqual(self.layout()['version'], 1)
        self.assertEqual(self.r.snapshot(self.token, 1)['rows'][0]['values'][cid], 'Texte conservé')
        imported = free_sheet('Choix importés'); imported['columns'][0].update(type='choice', options=['A'])
        self.r.import_workbook(self.token, 1, dict(version=1, sheets=[imported], rows=[dict(id=identifier('r'), sheet_id=imported['id'], values={imported['columns'][0]['id']: 12})]))
        self.assertEqual(self.r.snapshot(self.token, 1)['rows'][-1]['values'][imported['columns'][0]['id']], '12')


class WorkbookTests(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name)/'registre.xlsm'
    def tearDown(self): self.tmp.cleanup()

    def test_arbitrary_sheets_headers_values_inline_and_named_validation(self):
        defined = '<definedNames><definedName name="Sites">\'Paramètres\'!$A$2:$A$3</definedName></definedNames>'
        data = cells([['Nom interne', 'Site', 'État'], ['Exemple', 'Paris', 'A']])
        data += '<dataValidations><dataValidation type="list" sqref="B2:B50"><formula1>Sites</formula1></dataValidation>'
        data += '<dataValidation type="list" sqref="C2:C50"><formula1>"A,B,C"</formula1></dataValidation></dataValidations>'
        workbook(self.path, [('Sans taxonomie métier', data), ('Paramètres', cells([['Sites'], ['Paris'], ['Lyon']]))], defined)
        before = self.path.read_bytes(); result = read_workbook(self.path)
        self.assertEqual(self.path.read_bytes(), before)
        main, source = result['sheets']; self.assertEqual(main['name'], 'Sans taxonomie métier')
        self.assertEqual([c['label'] for c in main['columns']], ['Nom interne', 'Site', 'État'])
        self.assertEqual(main['columns'][1]['options'], ['Paris', 'Lyon'])
        self.assertEqual(main['columns'][1]['source']['sheet'], source['id'])
        self.assertEqual(main['columns'][2]['options'], ['A', 'B', 'C'])
        self.assertEqual(len(result['rows']), 3)

    def test_header_correction_duplicate_labels_and_preamble_keep_values(self):
        workbook(self.path, [('Liste Maître', cells([['Titre'], ['Code', 'Code', None], ['A', 'B', 12]]))])
        result = read_workbook(self.path, header_rows={'Liste Maître': 2}, existing_names=['Liste Maître'])
        sheet = result['sheets'][0]
        self.assertEqual(sheet['name'], 'Liste Maître (2)')
        self.assertEqual([c['label'] for c in sheet['columns']], ['Code', 'Code (2)', 'Colonne C'])
        self.assertEqual(len(result['rows']), 2)
        self.assertIn('Titre', result['rows'][0]['values'].values())

    def test_cached_formulas_dates_and_unresolved_external_lists_are_reported(self):
        ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        styles = f'<styleSheet xmlns="{ns}"><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>'
        data = cells([['Date', 'Total', 'État']])
        data = data.replace('</sheetData>', '<c r="A2" s="1"><v>45351</v></c><c r="B2"><f>2+2</f><v>4</v></c></sheetData>')
        data += '<dataValidations><dataValidation type="list" sqref="C2"><formula1>INDIRECT("inconnu")</formula1></dataValidation></dataValidations>'
        workbook(self.path, [('Dates', data)], styles=styles)
        result = read_workbook(self.path); sheet = result['sheets'][0]; values = result['rows'][0]['values']
        self.assertEqual(values[sheet['columns'][0]['id']], '2024-02-29')
        self.assertEqual(values[sheet['columns'][1]['id']], 4)
        self.assertTrue(any('cache' in w for w in result['warnings']))
        self.assertTrue(any('non résolue' in w for w in result['warnings']))

    def test_xml_entities_and_non_ooxml_rejected(self):
        self.path.write_bytes(b'not a zip')
        with self.assertRaises(Error): read_workbook(self.path)
        workbook(self.path, [('Données', cells([['Nom'], ['Valeur']]))])
        with ZipFile(self.path, 'a') as z: z.writestr('xl/sharedStrings.xml', '<!DOCTYPE x [<!ENTITY a "test">]><sst>&a;</sst>')
        with self.assertRaises(Error): read_workbook(self.path)

    def test_extended_excel_validation_and_unvalidated_cells_remain_free(self):
        data = cells([['Valeur'], ['Paris'], ['Texte libre']])
        data += '<extLst><ext uri="test"><x:dataValidations xmlns:x="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main" xmlns:m="http://schemas.microsoft.com/office/excel/2006/main">'
        data += '<x:dataValidation type="list"><x:formula1><m:f>\'Options\'!$A$2:$A$3</m:f></x:formula1><m:sqref>A2</m:sqref></x:dataValidation></x:dataValidations></ext></extLst>'
        workbook(self.path, [('Suivi', data), ('Options', cells([['Sites'], ['Paris'], ['Lyon']]))])
        result = read_workbook(self.path)
        col = result['sheets'][0]['columns'][0]
        self.assertEqual(col['options'], ['Paris', 'Lyon'])
        self.assertEqual(col['rules'][result['rows'][1]['id']]['type'], 'text')
        no_header = read_workbook(self.path, header_rows={'Suivi': 0})
        self.assertEqual(no_header['sheets'][0]['columns'][0]['label'], 'Colonne A')
        self.assertEqual(sum(r['sheet_id'] == no_header['sheets'][0]['id'] for r in no_header['rows']), 3)


if __name__ == '__main__': unittest.main()
