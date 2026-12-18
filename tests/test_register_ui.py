"""Parcours Qt réels sur le service HTTP : import, édition, formulaires et onglets."""
import copy
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Store
from transport import Server, Client
from test_register_structure import free_sheet, workbook, cells

try:
    from PySide6.QtCore import Qt, QTimer, QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QDialog, QDialogButtonBox, QLineEdit, QMenu
    from PySide6.QtTest import QTest
    from quality_ui import QualityPanel, DocumentForm
    from register_ui import StructureDialog, ImportDialog, META
    from register_structure import identifier
    from widgets import STYLE
    QT = True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6', 'shiboken6')): raise
    QT = False


@unittest.skipUnless(QT, 'Qt nécessaire aux parcours réels du registre adaptable')
class RegisterUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.base = tempfile.TemporaryDirectory(); Store(cls.base.name, demo=True)

    @classmethod
    def tearDownClass(cls): cls.base.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); shutil.copytree(self.base.name, self.tmp.name, dirs_exist_ok=True)
        self.store = Store(self.tmp.name); self.store.sessions['test'] = (1, time.monotonic()+3600)
        self.server = Server(('127.0.0.1', 0), self.store); threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = Client(f'http://127.0.0.1:{self.server.server_port}'); self.api.token = 'test'
        self.host = QWidget(); self.host.setStyleSheet(STYLE); self.host.resize(1180, 760)
        self.panel = QualityPanel(self.api, None, self.host); QVBoxLayout(self.host).addWidget(self.panel)
        self.host.show(); self.events()

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            if isinstance(widget, QDialog): widget.reject(); widget.deleteLater()
        self.host.close(); self.host.deleteLater(); self.events()
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def events(self):
        self.app.processEvents(); QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete); self.app.processEvents()

    def add(self, count=1):
        layout = self.store.register.snapshot('test', None)['layout']; sheets = [free_sheet('Libre '+str(i)) for i in range(count)]
        layout['sheets'] += sheets; self.store.register.save_layout('test', None, layout); self.panel.reload(); self.events(); return sheets

    def capture(self, name):
        directory = os.environ.get('TP_REGISTER_CAPTURE_DIR')
        if directory:
            Path(directory).mkdir(parents=True, exist_ok=True); self.host.grab().save(str(Path(directory)/(name+'.png')))

    def test_context_menu_copies_full_name_without_changing_document_or_simple_name_editor(self):
        doc=self.store.quality.save_document('test',None,dict(doc_type='REG',process_code='STR',title='loi de france',indice='A'))['document']
        self.panel.reload();self.events();table=self.panel.documents_table;table.setColumnWidth(1,55)
        self.panel.select_document(doc['id']);self.events()
        position=table.visualItemRect(table.item(table.currentRow(),1)).center()
        errors=[]
        def choose():
            menu=self.app.activePopupWidget()
            try:
                self.assertIsInstance(menu,QMenu)
                self.assertEqual(menu.actions()[0].text(),'Copier le nom complet')
                menu.actions()[0].trigger()
            except Exception as error:errors.append(error)
            finally:
                for widget in table.findChildren(QMenu):widget.close()
        QTimer.singleShot(0,choose);self.panel.document_context_menu(position)
        if errors:raise errors[0]
        self.assertEqual(self.app.clipboard().text(),'REG-STR-001_loi_de_france_A')
        current=self.store.quality.snapshot('test',None)['documents'][0]
        self.assertEqual(current['title'],'loi de france');self.assertEqual(current['version'],doc['version'])
        index=table.model().index(table.currentRow(),1)
        field=table.itemDelegate().createEditor(table,None,index)
        self.assertEqual(field.text(),'loi de france');field.deleteLater()

    def test_right_click_deletes_exact_free_tab_only_after_confirmation(self):
        first, second = self.add(2)
        controller = self.panel.structure
        tabs = self.panel.tabs
        bar = tabs.tabBar()
        target = tabs.indexOf(controller.free_pages[second['id']])
        position = bar.tabRect(target).center()
        with patch('register_ui.QMenu') as menu, patch('register_ui.QMessageBox') as box:
            menu.return_value.exec.return_value = menu.return_value.addAction.return_value
            box.return_value.addButton.side_effect = lambda text, role: text
            box.return_value.clickedButton.return_value = 'Annuler'
            controller.sheet_menu(position)
            self.assertIn(second['id'], controller.free_pages)
            box.return_value.clickedButton.return_value = 'Supprimer définitivement'
            controller.sheet_menu(position)
        self.assertIn(first['id'], controller.free_pages)
        self.assertNotIn(second['id'], controller.free_pages)

    def test_copy_name_survives_space_archive_and_stops_after_private_data_is_cleared(self):
        doc=self.store.quality.save_document('test',None,dict(doc_type='PR',process_code='SMQ',title='Document consultable',indice='B'))['document']
        self.store.archive_process('test',1,dict(archived=True));self.panel.reload();self.events()
        self.assertTrue(self.panel.can_edit)
        self.panel.copy_document_name(doc['id'])
        self.assertEqual(self.app.clipboard().text(),'PR-SMQ-001_Document_consultable_B')
        self.store.sessions.clear();self.panel.reload();self.events()
        self.app.clipboard().setText('Sentinelle');self.panel.copy_document_name(doc['id'])
        self.assertEqual(self.app.clipboard().text(),'Sentinelle')
        self.assertEqual(self.panel.documents_table.rowCount(),0)

    def test_effect_date_column_stays_visible_and_is_read_only(self):
        doc=self.store.quality.save_document('test',None,dict(doc_type='PR',process_code='SMQ',
            title='Date automatique',indice='A',status='En vigueur'))['document']
        self.panel.reload();self.events()
        columns=next(s['columns'] for s in self.panel.structure.state['layout']['sheets'] if s['id']=='native-master')
        index=next(i for i,c in enumerate(columns) if c['id']=='effect_date')
        table=self.panel.documents_table;item=table.item(0,index)
        self.assertTrue(item.text())
        self.assertFalse(bool(item.flags() & Qt.ItemIsEditable))
        self.assertIsNone(item.data(META))
        self.assertEqual(self.store.quality.snapshot('test',None)['documents'][0]['effect_date'],doc['effect_date'])

    def test_import_preview_real_save_reopen_and_cell_delegate_edits_server(self):
        path = Path(self.tmp.name)/'exemple.xlsx'
        workbook(path, [('Suivi libre', cells([['Libellé', 'Montant'], ['Avant', 12]]))])
        dialog = ImportDialog(path, self.panel.structure); self.assertEqual(dialog.tabs.count(), 1)
        dialog.save(); self.assertEqual(dialog.result(), QDialog.Accepted); self.panel.reload(); self.events()
        structure = self.panel.structure; sheet = structure.state['layout']['sheets'][-1]; page = structure.free_pages[sheet['id']]
        self.panel.tabs.setCurrentWidget(page); self.events(); self.capture('registre-importe')
        index = page.table.model().index(0, 0); delegate = page.table.itemDelegate()
        field = delegate.createEditor(page.table, None, index); field.setText('Après modification')
        delegate.setModelData(field, page.table.model(), index); self.events()
        values = self.store.register.snapshot('test', None)['rows'][0]['values']
        self.assertEqual(values[sheet['columns'][0]['id']], 'Après modification')
        self.assertEqual(self.panel.tabs.currentWidget().property('sheet_id'), sheet['id'])
        self.panel.reload(); self.events()
        self.assertEqual(self.panel.structure.free_pages[sheet['id']].table.item(0, 0).text(), 'Après modification')

    def test_advanced_native_labels_form_extras_and_cell_edit_preserve_document(self):
        doc = self.store.quality.save_document('test', None, dict(doc_type='PR', process_code='SMQ', title='Avant',
            indice='A',effect_date='2026-01-01',writer='Rédacteur',verifier='Vérificateur',
            approver='Approbateur',classification='Interne',location=r'\\serveur\qualite\procedure.docx'))
        layout = self.panel.structure.state['layout']; dialog = StructureDialog(self.panel.structure)
        dialog.existing.name.setText('Documents de notre site')
        dialog.existing.columns.item(1, 0).setText('Désignation locale')
        dialog.existing.new_column(); row = dialog.existing.columns.rowCount()-1
        dialog.existing.columns.item(row, 0).setText('Agence'); dialog.save()
        self.assertEqual(dialog.result(), QDialog.Accepted); self.panel.reload(); self.events()
        self.assertEqual(self.panel.tabs.tabText(0), 'Documents de notre site')
        self.assertEqual(self.panel.documents_table.horizontalHeaderItem(1).text(), 'Désignation locale')
        self.panel.select_document(doc['id']); form = DocumentForm(self.panel, self.panel.selected_document())
        self.assertEqual(form.form.labelForField(form.title).text(), 'Désignation locale *')
        self.assertEqual(len(form.register_fields), 1)
        form.register_fields[0][1].setText('Paris'); form.title.setText('Après'); form.save(); self.panel.reload(); self.events()
        table = self.panel.documents_table
        self.assertEqual(table.item(0, table.columnCount()-1).text(), 'Paris')
        self.assertFalse(bool(table.item(0, 0).flags() & Qt.ItemIsEditable))
        self.assertTrue(bool(table.item(0, 1).flags() & Qt.ItemIsEditable))
        meta = table.item(0, 1).data(META); self.panel.structure.save_cell(meta, 'Cellule modifiée'); self.events()
        self.assertEqual(self.store.quality.snapshot('test', None)['documents'][0]['title'], 'Cellule modifiée')
        self.capture('registre-personnalise')

    def test_small_arrows_activate_only_after_eight_tabs_and_plus_adds_sheet(self):
        s = self.panel.structure
        self.assertEqual(self.panel.tabs.count(), 6); self.assertFalse(s.left.isEnabled()); self.assertFalse(s.right.isEnabled())
        self.add(); self.assertEqual(self.panel.tabs.count(), 7); self.assertFalse(s.right.isEnabled())
        layout = s.state['layout']; layout['sheets'].extend([free_sheet('Neuvième feuille'), free_sheet('Dixième feuille')])
        self.store.register.save_layout('test', None, layout); self.panel.reload(); self.events()
        self.assertTrue(s.right.isEnabled()); s.right.click(); self.events()
        self.assertTrue(s.left.isEnabled()); self.assertEqual(self.panel.tabs.currentIndex(), 8)
        self.assertEqual(sum(self.panel.tabs.isTabVisible(i) for i in range(9)), 1)
        s.left.click(); self.events(); self.assertEqual(sum(self.panel.tabs.isTabVisible(i) for i in range(9)), 8)
        dialog = StructureDialog(s, new=True); self.assertEqual(dialog.tabs.currentIndex(), 1)
        dialog.new.name.setText('Feuille créée sans Excel'); dialog.save(); self.assertEqual(dialog.result(), QDialog.Accepted)
        self.panel.reload(); self.assertEqual(self.panel.tabs.count(), 10)

    def test_editing_global_sheet_stays_available_when_a_space_is_archived(self):
        sheet = self.add()[0]; cid = sheet['columns'][0]['id']
        layout = self.panel.structure.state['layout']; column = layout['sheets'][-1]['columns'][0]
        column.update(type='choice', options=['A', 'B']); self.store.register.save_layout('test', None, layout)
        row = self.store.register.save_row('test', None, sheet['id'], dict(layout_version=2, values={cid: 'A'}))
        self.panel.reload(); self.events(); page = self.panel.structure.free_pages[sheet['id']]
        self.panel.tabs.setCurrentWidget(page); self.events(); index = page.table.model().index(0, 0)
        field = page.table.itemDelegate().createEditor(page.table, None, index)
        self.assertEqual([field.itemText(i) for i in range(field.count())], ['', 'A', 'B']); field.deleteLater()
        self.store.archive_process('test',1, {'archived': True}); self.panel.reload(); self.events()
        page = self.panel.structure.free_pages[sheet['id']]
        self.assertTrue(page.add.isEnabled()); self.assertTrue(page.table.item(0, 0).flags() & Qt.ItemIsEditable)
        self.assertTrue(self.panel.structure.gear.isVisible())

    def test_no_privacy_leak_when_authentication_is_revoked(self):
        sheet = self.add()[0]; self.store.register.save_row('test', None, sheet['id'], dict(layout_version=1, values={sheet['columns'][0]['id']: 'Privé'}))
        self.panel.reload(); self.events(); self.assertTrue(self.panel.structure.free_pages)
        self.store.sessions.clear(); self.panel.reload(); self.events()
        self.assertIsNone(self.panel.structure.state); self.assertFalse(self.panel.structure.free_pages)
        self.assertEqual(self.panel.documents_table.rowCount(), 0); self.assertFalse(self.panel.tabs.isEnabled())

    def test_comparative_import_maps_original_tabs_and_exposes_extra_history_cell(self):
        from test_register_mapping import HEADERS,DOCUMENT,HISTORY,REVISION
        path=Path(self.tmp.name)/'modele.xlsx'
        workbook(path,[('Liste Maître',cells([HEADERS+['Site'],DOCUMENT+['Paris']])),
                      ('Historique des révisions',cells([HISTORY+['Observation'],REVISION+['Note source']]))])
        dialog=ImportDialog(path,self.panel.structure)
        self.assertIn('2 feuille(s) rattachée(s)',dialog.summary.text())
        self.assertEqual(dialog.payload['added_sheets'],0)
        dialog.save();self.assertEqual(dialog.result(),QDialog.Accepted);self.panel.reload();self.events()
        self.assertEqual(self.panel.tabs.count(),6);self.assertEqual(self.panel.tabs.currentIndex(),0)
        self.assertEqual(self.panel.documents_table.rowCount(),1)
        self.assertEqual(self.panel.documents_table.item(0,self.panel.documents_table.columnCount()-1).text(),'Paris')
        table=self.panel.history_table;self.assertEqual(table.item(0,table.columnCount()-1).text(),'Note source')
        self.assertFalse(bool(table.item(0,0).flags() & Qt.ItemIsEditable))
        meta=table.item(0,table.columnCount()-1).data(META)
        self.panel.structure.save_cell(meta,'Note corrigée');self.events()
        self.assertEqual(self.panel.history_table.item(0,table.columnCount()-1).text(),'Note corrigée')


if __name__ == '__main__': unittest.main()
