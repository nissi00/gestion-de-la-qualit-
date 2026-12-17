"""Feuilles libres et réglages de structure du registre qualité."""
from __future__ import annotations

import copy
from datetime import date, datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QTabWidget,
    QListWidget, QLineEdit, QTableWidget, QTableWidgetItem, QComboBox, QDialogButtonBox,
    QFormLayout, QAbstractItemView, QStyledItemDelegate, QInputDialog, QMessageBox,
    QScrollArea, QHeaderView, QSpinBox, QTextEdit, QTabBar, QMenu)

from core import Error
from document_naming import document_name
from widgets import label, button
from register_structure import identifier, cell_value, default_layout, MAX_SHEETS, MAX_COLUMNS

TYPE_LABELS = [('text', 'Texte'), ('number', 'Nombre'), ('date', 'Date'),
               ('boolean', 'Oui / Non'), ('choice', 'Liste de choix')]
META = Qt.UserRole + 20


def localize_buttons(buttons):
    for role, text in ((QDialogButtonBox.Save, 'Enregistrer'), (QDialogButtonBox.Cancel, 'Annuler'), (QDialogButtonBox.Close, 'Fermer')):
        widget = buttons.button(role)
        if widget: widget.setText(text)
    return buttons


class RegisterTabBar(QTabBar):
    """Huit libellés au maximum, sans deuxième paire de flèches Qt."""
    def __init__(self, parent=None):
        super().__init__(parent); self.setUsesScrollButtons(False); self.setExpanding(False); self.setElideMode(Qt.ElideRight)

    def tabSizeHint(self, index):
        size = super().tabSizeHint(index)
        count = max(1, min(8, sum(self.isTabVisible(i) for i in range(self.count()))))
        width = max(360, self.parentWidget().width()-100)
        size.setWidth(min(size.width(), max(45, width//count-2)))
        return size


def display(value, column):
    if value == '' or value is None:
        return ''
    if column.get('type') == 'boolean':
        return 'Oui' if value else 'Non'
    if column.get('type') == 'date':
        try:
            return date.fromisoformat(value).strftime('%d/%m/%Y')
        except (ValueError, TypeError):
            pass
    return str(value)


def master_text(document, column, extras):
    """Présentation commune à la Liste Maître et aux registres des espaces."""
    cid = column['id']
    value = document.get(cid, '') if column.get('native') else extras.get(cid, '')
    if column.get('native') and cid == 'title':
        return document_name(document)
    if column.get('native') and cid in ('effect_date', 'review_date'):
        return display(value, dict(column,type='date'))
    return display(value,column)


def input_value(widget, column):
    value = widget.currentData() if isinstance(widget, QComboBox) else widget.text()
    if column.get('type') == 'date' and isinstance(value, str) and '/' in value:
        try:
            value = datetime.strptime(value, '%d/%m/%Y').date().isoformat()
        except ValueError:
            raise Error('Saisissez une date jj/mm/aaaa ou AAAA-MM-JJ.') from None
    return cell_value(value, column, value if column.get('type') == 'choice' else None)


def editor(column, value='', parent=None):
    kind = column.get('type')
    if kind in ('choice', 'boolean'):
        widget = QComboBox(parent); widget.addItem('', '')
        choices = [('Oui', True), ('Non', False)] if kind == 'boolean' else [(v, v) for v in column.get('options', [])]
        for text, data in choices:
            widget.addItem(text, data)
        if value != '' and widget.findData(value) < 0:
            widget.addItem(str(value), value)
        widget.setCurrentIndex(max(0, widget.findData(value)))
    else:
        widget = QLineEdit(display(value, column), parent)
        if kind == 'date': widget.setPlaceholderText('jj/mm/aaaa')
    return widget


class CellDelegate(QStyledItemDelegate):
    def __init__(self, save, report, parent=None):
        super().__init__(parent); self.save, self.report = save, report

    def createEditor(self, parent, option, index):
        meta = index.data(META)
        return editor(meta['column'], meta['value'], parent) if meta else None

    def setEditorData(self, widget, index):
        pass  # L’éditeur est initialisé avec la valeur brute, jamais le texte formaté.

    def setModelData(self, widget, model, index):
        meta = copy.deepcopy(index.data(META))
        if not meta:
            return
        try:
            value = input_value(widget, meta['column'])
        except Error as error:
            self.report(error); return
        if type(value) is type(meta['value']) and value == meta['value']:
            return
        QTimer.singleShot(0, lambda: self.save(meta, value))


class SheetEditor(QWidget):
    def __init__(self, sheets, parent=None):
        super().__init__(parent); self.sheets = copy.deepcopy(sheets); self.current = -1
        root = QVBoxLayout(self); row = QHBoxLayout()
        self.list = QListWidget(); self.list.setMaximumWidth(230); row.addWidget(self.list)
        right = QVBoxLayout(); self.name = QLineEdit(); self.name.setPlaceholderText('Nom de la feuille')
        right.addWidget(label('Feuille', 'eyebrow')); right.addWidget(self.name)
        self.columns = QTableWidget(0, 3); self.columns.setHorizontalHeaderLabels(['Colonne', 'Type', 'Options (une par ligne)'])
        self.columns.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.columns.setSelectionBehavior(QAbstractItemView.SelectRows); right.addWidget(self.columns, 1)
        self.add_column = button('+ Colonne', self.new_column); right.addWidget(self.add_column, 0, Qt.AlignLeft)
        row.addLayout(right, 1); root.addLayout(row, 1)
        root.addWidget(button('+ Feuille', self.new_sheet), 0, Qt.AlignLeft)
        self.note = label('Renommer conserve les données et les liens. Les colonnes documentaires intégrées gardent leur type et leurs règles. '
                          'Les options des feuilles libres peuvent être personnalisées.', 'subtitle', True)
        root.addWidget(self.note)
        self.list.currentRowChanged.connect(self.select)
        self.refresh()

    def refresh(self, selected=0):
        self.list.blockSignals(True); self.list.clear()
        for sheet in self.sheets: self.list.addItem(sheet['name'] or 'Nouvelle feuille')
        self.list.blockSignals(False); self.current = -1
        if self.sheets: self.list.setCurrentRow(min(selected, len(self.sheets)-1))
        else: self.select(-1)

    def commit(self):
        if self.current < 0: return
        sheet = self.sheets[self.current]; sheet['name'] = self.name.text().strip()
        for row, col in enumerate(sheet['columns']):
            col['label'] = self.columns.item(row, 0).text().strip()
            kind = self.columns.cellWidget(row, 1).currentData()
            choices = list(dict.fromkeys(v.strip() for v in self.columns.cellWidget(row, 2).toPlainText().splitlines() if v.strip()))
            if choices != col.get('options', []) or kind != col['type']:
                col.pop('source', None); col.pop('rules', None)
            col['type'] = kind
            col['options'] = choices
        self.list.item(self.current).setText(sheet['name'] or 'Nouvelle feuille')

    def select(self, index):
        self.commit(); self.current = index
        sheet = self.sheets[index] if index >= 0 else None
        self.name.setText(sheet['name'] if sheet else ''); self.name.setEnabled(sheet is not None)
        self.columns.setRowCount(len(sheet['columns']) if sheet else 0)
        for row, col in enumerate(sheet['columns'] if sheet else []):
            self.columns.setItem(row, 0, QTableWidgetItem(col['label']))
            types = QComboBox()
            for value, title in TYPE_LABELS: types.addItem(title, value)
            types.setCurrentIndex(max(0, types.findData(col['type']))); types.setEnabled(not col.get('native'))
            self.columns.setCellWidget(row, 1, types)
            choices = QTextEdit('\n'.join(col.get('options', []))); choices.setReadOnly(bool(col.get('native')))
            choices.setToolTip('Une option par ligne. Modifier cette liste remplace sa liaison éventuelle à une autre feuille.')
            self.columns.setCellWidget(row, 2, choices); self.columns.setRowHeight(row, 76)
        self.add_column.setEnabled(bool(sheet) and sheet['kind'] in ('table', 'master', 'history'))

    def new_sheet(self):
        self.commit()
        if len(self.sheets) >= MAX_SHEETS: return
        used = {s['name'] for s in self.sheets}; n = 1
        while f'Nouvelle feuille {n}' in used: n += 1
        self.sheets.append(dict(id=identifier(), kind='table', name=f'Nouvelle feuille {n}', columns=[dict(
            id=identifier('c'), label='Colonne 1', type='text', options=[], native=False)]))
        self.refresh(len(self.sheets)-1)

    def new_column(self):
        self.commit()
        if self.current < 0 or len(self.sheets[self.current]['columns']) >= MAX_COLUMNS: return
        columns = self.sheets[self.current]['columns']; used = {c['label'] for c in columns}; n = 1
        while f'Colonne {n}' in used: n += 1
        columns.append(dict(id=identifier('c'), label=f'Colonne {n}', type='text', options=[], native=False))
        index = self.current; self.current = -1; self.select(index)

    def result(self):
        self.commit(); return self.sheets


class StructureDialog(QDialog):
    def __init__(self, controller, new=False):
        super().__init__(controller.panel); self.controller = controller
        self.setWindowTitle('Réglages avancés du registre'); self.resize(980, 650)
        root = QVBoxLayout(self); root.addWidget(label('Structure propre à cet espace', 'cardTitle'))
        self.tabs = QTabWidget(); self.existing = SheetEditor(controller.state['layout']['sheets'])
        self.new = SheetEditor([]); self.tabs.addTab(self.existing, 'Existant'); self.tabs.addTab(self.new, 'Nouveau')
        if new: self.new.new_sheet(); self.tabs.setCurrentIndex(1)
        root.addWidget(self.tabs, 1); self.error = label('', 'error', True); root.addWidget(self.error)
        buttons = localize_buttons(QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel))
        buttons.accepted.connect(self.save); buttons.rejected.connect(self.reject); root.addWidget(buttons)

    def save(self):
        try:
            sheets = self.existing.result() + self.new.result()
            self.controller.post('/structure', dict(version=self.controller.state['layout']['version'], sheets=sheets))
        except Error as error:
            self.error.setText(str(error)); self.controller.panel.report_error(error) if error.status in (401, 403) else None
            return
        self.accept()


class ImportDialog(QDialog):
    def __init__(self, path, controller):
        super().__init__(controller.panel); self.path, self.controller = path, controller
        self.setWindowTitle('Aperçu de l’import Excel'); self.resize(1000, 680)
        root = QVBoxLayout(self)
        self.summary = label('Comparaison du classeur avec le modèle du registre…', 'subtitle', True); root.addWidget(self.summary)
        self.tabs = QTabWidget(); self.tabs.setUsesScrollButtons(True); root.addWidget(self.tabs, 1)
        self.headers = {}; self.payload = {}; self.warning = label('', 'note', True)
        self.warning.setMaximumHeight(140); scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(self.warning)
        scroll.setMaximumHeight(150); root.addWidget(scroll)
        self.error = label('', 'error', True); root.addWidget(self.error)
        buttons = localize_buttons(QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel))
        buttons.button(QDialogButtonBox.Save).setText('Importer'); buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject); root.addWidget(buttons); self.read()

    def read(self, focus=0):
        from register_import import read_import_plan
        self.payload = read_import_plan(self.path, self.controller.state['layout'], header_rows=self.headers)
        self.summary.setText(f"{self.payload['mapped_sheets']} feuille(s) rattachée(s) au modèle · {self.payload['added_sheets']} nouvelle(s) feuille(s) · {self.payload['added_columns']} colonne(s) supplémentaire(s). Les données existantes sont conservées.")
        while self.tabs.count():
            page = self.tabs.widget(0); self.tabs.removeTab(0); page.deleteLater()
        for sheet in self.payload['preview']:
            page = QWidget(); layout = QVBoxLayout(page); controls = QHBoxLayout()
            layout.addWidget(label(sheet['mapping'], 'eyebrow', True))
            controls.addWidget(label('Ligne des en-têtes Excel')); header = QSpinBox(); header.setRange(0, 1000000); header.setSpecialValueText('Sans en-têtes')
            header.setValue(sheet['header_row']); controls.addWidget(header); controls.addStretch(); layout.addLayout(controls)
            preview = QTableWidget(0, len(sheet['columns'])); preview.setHorizontalHeaderLabels([c['label'] for c in sheet['columns']])
            preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
            rows = sheet.get('preview_rows', [])
            preview.setRowCount(min(20, len(rows)))
            for row, data in enumerate(rows[:20]):
                for col, definition in enumerate(sheet['columns']):
                    preview.setItem(row, col, QTableWidgetItem(display(data['values'].get(definition['id'], ''), definition)))
            layout.addWidget(preview, 1); layout.addWidget(label(f'{sheet.get("preview_count",len(rows))} ligne(s) · {len(sheet["columns"])} colonne(s) · aperçu de 20 lignes maximum', 'subtitle'))
            self.tabs.addTab(page, sheet['name'])
            header.valueChanged.connect(lambda value, name=sheet['source_name'], index=self.tabs.count()-1: self.change_header(name, value, index))
        self.tabs.setCurrentIndex(min(focus, self.tabs.count()-1)); self.warning.setText('\n'.join(self.payload['warnings']))

    def change_header(self, name, value, index):
        previous = self.headers.get(name)
        self.headers[name] = value
        try: self.read(index)
        except Error as error:
            if previous is None: self.headers.pop(name, None)
            else: self.headers[name] = previous
            self.error.setText(str(error))

    def save(self):
        try:
            result = self.controller.post('/import-auto', dict(version=self.controller.state['layout']['version'],
                **{k:self.payload[k] for k in ('sheets','rows','native','master_values','history_values')}))
        except Error as error:
            self.error.setText(str(error)); self.controller.panel.report_error(error) if error.status in (401, 403) else None
            return
        self.controller.focus_sheet = self.payload['focus']; self.accept()


class FreeSheet(QWidget):
    def __init__(self, controller, sheet):
        super().__init__(controller.panel); self.controller, self.sheet = controller, sheet
        layout = QVBoxLayout(self); actions = QHBoxLayout(); self.search = QLineEdit()
        self.search.setPlaceholderText('Rechercher dans cette feuille…'); actions.addWidget(self.search, 1)
        self.add = button('Nouvelle ligne', self.new_row, True); actions.addWidget(self.add); layout.addLayout(actions)
        self.table = QTableWidget(); self.table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setItemDelegate(CellDelegate(controller.save_cell, controller.panel.report_error, self.table))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().sectionDoubleClicked.connect(lambda index: controller.rename_column(sheet['id'], index))
        layout.addWidget(self.table, 1); self.count = label('', 'subtitle'); layout.addWidget(self.count)
        self.search.textChanged.connect(self.render)
        self.render()

    def render(self):
        state, sheet = self.controller.state, self.sheet
        query = self.search.text().casefold()
        rows = [r for r in state['rows'] if r['sheet_id'] == sheet['id'] and (not query or query in ' '.join(map(str, r['values'].values())).casefold())]
        table = self.table; table.setSortingEnabled(False); table.clear()
        table.setColumnCount(len(sheet['columns'])); table.setHorizontalHeaderLabels([c['label'] for c in sheet['columns']]); table.setRowCount(len(rows))
        self.add.setEnabled(state['can_edit'])
        for row, data in enumerate(rows):
            for col, definition in enumerate(sheet['columns']):
                definition = dict(definition)
                if data['id'] in definition.get('rules', {}):
                    rule = definition['rules'][data['id']]; definition.update(rule); definition['type'] = rule.get('type', 'choice')
                value = data['values'].get(definition['id'], '')
                item = QTableWidgetItem(display(value, definition)); item.setToolTip(str(value))
                item.setData(META, dict(sheet_id=sheet['id'], row_id=data['id'], column=definition, value=value, version=data['version']))
                if not state['can_edit']: item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(row, col, item)
            table.setRowHeight(row, 38)
        for col in range(table.columnCount()): table.setColumnWidth(col, 180)
        self.count.setText(f'{len(rows)} ligne(s) · Double-cliquez une cellule pour la modifier. Entrée : valider · Échap : annuler.')

    def new_row(self):
        self.controller.row_form(self.sheet)


class StructureController:
    def __init__(self, panel, actions):
        self.panel, self.state = panel, None; self.free_pages = {}; self.focus_sheet = None; self.page = 0; self._pending_focus = None
        self.gear = button('⚙', self.advanced); self.gear.setFixedSize(34, 34)
        self.gear.setStyleSheet('color:#718293;padding:2px;font-size:19px;')
        self.gear.setToolTip('Réglages avancés du registre'); self.gear.setAccessibleName('Réglages avancés du registre')
        actions.insertWidget(actions.indexOf(panel.import_button), self.gear); self.gear.hide()
        self.audit = button('Historique des cellules', self.history); actions.insertWidget(1, self.audit); self.audit.hide()
        self.native_pages = {kind: panel.tabs.widget(i) for i, kind in enumerate(('master', 'revision', 'history', 'dashboard', 'inputs', 'cover', 'help'))}
        corner = QWidget(); row = QHBoxLayout(corner); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(3)
        self.plus = button('+', lambda: self.advanced(True)); self.plus.setToolTip('Ajouter une feuille')
        self.left = button('‹', lambda: self.turn(-1)); self.right = button('›', lambda: self.turn(1))
        for widget, name in ((self.left, 'Feuilles précédentes'), (self.right, 'Feuilles suivantes'), (self.plus, 'Ajouter une feuille')):
            widget.setFixedSize(25, 27); widget.setStyleSheet('padding:0;font-size:17px;'); widget.setAccessibleName(name); row.addWidget(widget)
        panel.tabs.setCornerWidget(corner); self.corner = corner; corner.hide()
        panel.tabs.tabBarDoubleClicked.connect(self.rename_sheet)
        tab_bar = panel.tabs.tabBar()
        tab_bar.setContextMenuPolicy(Qt.CustomContextMenu)
        tab_bar.customContextMenuRequested.connect(self.sheet_menu)
        panel.tabs.currentChanged.connect(self.tab_changed)
        panel.documents_table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        panel.documents_table.setItemDelegate(CellDelegate(self.save_cell, panel.report_error, panel.documents_table))
        panel.documents_table.horizontalHeader().sectionDoubleClicked.connect(lambda index: self.rename_column('native-master', index))
        panel.history_table.horizontalHeader().sectionDoubleClicked.connect(lambda index: self.rename_column('native-history', index))
        panel.history_table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        panel.history_table.setItemDelegate(CellDelegate(self.save_cell, panel.report_error, panel.history_table))

    def post(self, suffix, data):
        return self.panel.api.request(self.panel.endpoint + suffix, data)

    def load(self):
        self._pending_focus = self.focus_sheet
        if 'register_structure' not in self.panel.snapshot.get('features', []):
            self.clear(); return
        self.state = self.panel.api.request(self.panel.endpoint + '/structure')
        self.gear.setVisible(self.state['can_manage']); self.plus.setEnabled(self.state['can_manage'])
        self.audit.show(); self.corner.show(); self.sync_tabs(); self.native_headers()
        mapping = 'register_mapping' in self.panel.snapshot.get('features', [])
        self.panel.import_button.setEnabled(self.state['can_manage'] and mapping)
        self.panel.import_button.setToolTip('Mapper le modèle reconnu et ajouter les compléments.' if mapping else 'Mettez à jour le serveur pour activer l’import comparatif.')

    def clear(self):
        self.state = None; self._pending_focus=None; self.gear.hide(); self.audit.hide(); self.corner.hide()
        for page in self.free_pages.values():
            index = self.panel.tabs.indexOf(page)
            if index >= 0: self.panel.tabs.removeTab(index)
            page.table.clear(); page.table.setRowCount(0); page.deleteLater()
        self.free_pages = {}
        tabs = self.panel.tabs; tabs.blockSignals(True)
        while tabs.count(): tabs.removeTab(0)
        for sheet in default_layout()['sheets']:
            if sheet['kind'] == 'revision':
                continue
            page = self.native_pages[sheet['kind']]; page.setProperty('sheet_id', sheet['id']); tabs.addTab(page, sheet['name'])
            if sheet['kind'] in ('master', 'history'):
                table = self.panel.documents_table if sheet['kind'] == 'master' else self.panel.history_table
                table.setColumnCount(len(sheet['columns'])); table.setHorizontalHeaderLabels([c['label'] for c in sheet['columns']])
        tabs.blockSignals(False)

    def sync_tabs(self):
        tabs = self.panel.tabs; current = self.focus_sheet or (tabs.currentWidget().property('sheet_id') if tabs.currentWidget() else None)
        self.focus_sheet = None; tabs.blockSignals(True)
        positions = {sid: (page.search.text(), page.table.horizontalScrollBar().value(), page.table.verticalScrollBar().value())
                     for sid, page in self.free_pages.items()}
        for page in self.free_pages.values():
            index = tabs.indexOf(page)
            if index >= 0: tabs.removeTab(index)
            page.deleteLater()
        self.free_pages = {}
        while tabs.count(): tabs.removeTab(0)
        for sheet in self.state['layout']['sheets']:
            if sheet['kind'] == 'revision':
                continue
            if sheet['kind'] == 'table':
                page = FreeSheet(self, sheet); self.free_pages[sheet['id']] = page
                if sheet['id'] in positions:
                    query, h, v = positions[sheet['id']]; page.search.setText(query)
                    QTimer.singleShot(0, page, lambda page=page, h=h, v=v: (page.table.horizontalScrollBar().setValue(h), page.table.verticalScrollBar().setValue(v)))
            else: page = self.native_pages[sheet['kind']]
            page.setProperty('sheet_id', sheet['id']); index = tabs.addTab(page, sheet['name']); tabs.setTabToolTip(index, sheet['name'])
            if sheet['id'] == current: tabs.setCurrentIndex(index)
        tabs.blockSignals(False); self.page = max(0, tabs.currentIndex()) // 8; self.paginate()

    def native_headers(self):
        if not self.state: return
        for sid, widget in (('native-master', self.panel.documents_table), ('native-history', self.panel.history_table)):
            sheet = next(s for s in self.state['layout']['sheets'] if s['id'] == sid)
            labels=[('Nom' if sid=='native-master' and c['id']=='title' and c['label'] in ('Intitulé','Intitulé du document') else c['label']) for c in sheet['columns']]
            widget.setColumnCount(len(sheet['columns'])); widget.setHorizontalHeaderLabels(labels)
            for index, column in enumerate(sheet['columns']):
                widget.setColumnHidden(index, sid == 'native-master' and column['id'] == 'number')

    def decorate_master(self):
        if not self.state: return
        table = self.panel.documents_table
        sorting = table.isSortingEnabled(); table.setSortingEnabled(False)
        columns = next(s['columns'] for s in self.state['layout']['sheets'] if s['id'] == 'native-master')
        docs = {d['id']: d for d in self.panel.snapshot.get('documents', [])}
        editable = {'title', 'writer', 'verifier', 'approver', 'status', 'classification', 'location'}
        if 'automatic_effect_date' not in self.panel.snapshot.get('features',[]):editable.add('effect_date')
        self.native_headers()
        for row in range(table.rowCount()):
            first = table.item(row, 0)
            if not first: continue
            did = first.data(Qt.UserRole); doc = docs.get(did)
            if not doc: continue
            extras = self.state['native_values'].get(str(did), {})
            for col, definition in enumerate(columns):
                definition = dict(definition); cid = definition['id']; native = definition.get('native')
                value = doc.get(cid, '') if native else extras.get(cid, '')
                if cid in ('status', 'classification'):
                    catalog = 'statuses' if cid == 'status' else 'classifications'
                    definition.update(type='choice', options=self.panel.snapshot['settings']['catalogs'][catalog])
                if cid == 'effect_date': definition['type'] = 'date'
                item = table.item(row, col)
                if item is None:
                    item = QTableWidgetItem(display(value, definition)); table.setItem(row, col, item)
                item.setText(master_text(doc, definition, extras))
                if native and cid == 'title':
                    item.setText(document_name(doc))
                    item.setToolTip(document_name(doc)+'\nNom saisi : '+str(value))
                can_edit = self.state['can_edit'] and (not native or cid in editable)
                item.setFlags((item.flags() | Qt.ItemIsEditable) if can_edit else (item.flags() & ~Qt.ItemIsEditable))
                if can_edit: item.setData(META, dict(sheet_id='native-master', row_id=did, column=definition, value=value, version=doc['version']))
                else:
                    item.setData(META, None)
                    item.setToolTip(str(value)+'\nChamp documentaire calculé ou géré par « Modifier la fiche » / « Nouvelle révision ».')
        table.setSortingEnabled(sorting)

    def save_cell(self, meta, value):
        if not self.state or not self.state['can_edit']: return
        try:
            sid, rid, cid = meta['sheet_id'], meta['row_id'], meta['column']['id']
            if sid == 'native-master':
                payload = dict(version=meta['version'])
                if meta['column'].get('native'): payload[cid] = value
                else: payload.update(register_values={cid: value}, layout_version=self.state['layout']['version'])
                self.post('/documents/'+str(rid), payload)
            else:
                self.post(f'/sheets/{sid}/rows/{rid}', dict(version=meta['version'], layout_version=self.state['layout']['version'], values={cid: value}))
            self.panel.reload(); self.panel.changed.emit()
        except Error as error:
            self.panel.report_error(error)

    def decorate_history(self):
        if not self.state: return
        table = self.panel.history_table; sorting=table.isSortingEnabled(); table.setSortingEnabled(False)
        columns=next(s['columns'] for s in self.state['layout']['sheets'] if s['id']=='native-history')
        extra_rows={r['id']:r for r in self.state['rows'] if r['sheet_id']=='native-history'}
        self.native_headers()
        for row in range(table.rowCount()):
            first=table.item(row,0)
            if first is None: continue
            rid='history-'+str(first.data(Qt.UserRole)); data=extra_rows.get(rid,dict(values={},version=0))
            for index,col in enumerate(columns):
                item=table.item(row,index)
                if col.get('native'):
                    if item: item.setFlags(item.flags() & ~Qt.ItemIsEditable); item.setData(META,None)
                    continue
                value=data['values'].get(col['id'],'')
                if item is None: item=QTableWidgetItem();table.setItem(row,index,item)
                item.setText(display(value,col));item.setData(META,dict(sheet_id='native-history',row_id=rid,column=col,value=value,version=data['version']))
                item.setFlags((item.flags()|Qt.ItemIsEditable) if self.state['can_edit'] else (item.flags() & ~Qt.ItemIsEditable))
        table.setSortingEnabled(sorting)

    def row_form(self, sheet):
        dialog = QDialog(self.panel); dialog.setWindowTitle('Nouvelle ligne · '+sheet['name']); dialog.resize(520, 500)
        root = QVBoxLayout(dialog); scroll = QScrollArea(); scroll.setWidgetResizable(True); body = QWidget(); form = QFormLayout(body)
        fields = [(col, editor(col)) for col in sheet['columns']]
        for col, widget in fields: form.addRow(col['label'], widget)
        scroll.setWidget(body); root.addWidget(scroll, 1); error_label = label('', 'error', True); root.addWidget(error_label)
        buttons = localize_buttons(QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)); root.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)
        def save():
            try:
                values = {col['id']: input_value(widget, col) for col, widget in fields}
                self.post('/sheets/'+sheet['id']+'/rows', dict(layout_version=self.state['layout']['version'], values=values))
            except Error as error:
                error_label.setText(str(error)); return
            dialog.accept(); self.panel.reload(); self.panel.changed.emit()
        buttons.accepted.connect(save); dialog.exec()

    def advanced(self, new=False):
        if self.state and self.state['can_manage']:
            if StructureDialog(self, bool(new)).exec() == QDialog.Accepted: self.panel.reload()

    def sheet_menu(self, position):
        if not self.state or not self.state['can_manage']:
            return
        if 'register_sheet_deletion' not in self.panel.snapshot.get('features', []):
            return
        tab_bar = self.panel.tabs.tabBar()
        index = tab_bar.tabAt(position)
        if index < 0:
            return
        sid = self.panel.tabs.widget(index).property('sheet_id')
        sheet = next((item for item in self.state['layout']['sheets'] if item['id'] == sid), None)
        if not sheet or sheet['kind'] != 'table':
            return
        menu = QMenu(tab_bar)
        delete = menu.addAction('Supprimer la feuille…')
        if menu.exec(tab_bar.mapToGlobal(position)) == delete:
            self.delete_sheet(sheet)

    def delete_sheet(self, sheet):
        dialog = QMessageBox(QMessageBox.Warning, 'Supprimer la feuille',
            f'La feuille « {sheet["name"]} » et toutes ses lignes et colonnes seront supprimées définitivement.',
            QMessageBox.NoButton, self.panel)
        cancel = dialog.addButton('Annuler', QMessageBox.RejectRole)
        delete = dialog.addButton('Supprimer définitivement', QMessageBox.DestructiveRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton() != delete:
            return
        try:
            self.post('/sheets/' + sheet['id'] + '/delete', {'version': self.state['layout']['version']})
        except Error as error:
            self.panel.report_error(error)
            return
        self.panel.reload()
        self.panel.changed.emit()

    def rename_sheet(self, index):
        if not self.state or not self.state['can_manage'] or index < 0: return
        sid = self.panel.tabs.widget(index).property('sheet_id')
        sheet = next((item for item in self.state['layout']['sheets'] if item['id'] == sid), None)
        if not sheet:
            return
        text, ok = QInputDialog.getText(self.panel, 'Renommer la feuille', 'Nom de la feuille', text=sheet['name'])
        if ok: self.rename(sheet['id'], None, text)

    def rename_column(self, sid, index):
        if not self.state or not self.state['can_manage']: return
        sheet = next(s for s in self.state['layout']['sheets'] if s['id'] == sid)
        if index < 0 or index >= len(sheet['columns']): return
        col = sheet['columns'][index]
        text, ok = QInputDialog.getText(self.panel, 'Renommer la colonne', 'Nom de la colonne', text=col['label'])
        if ok: self.rename(sid, col['id'], text)

    def rename(self, sid, cid, text):
        layout = copy.deepcopy(self.state['layout'])
        sheet = next(s for s in layout['sheets'] if s['id'] == sid)
        if cid is None: sheet['name'] = text
        else: next(c for c in sheet['columns'] if c['id'] == cid)['label'] = text
        try: self.post('/structure', layout); self.panel.reload()
        except Error as error: self.panel.report_error(error)

    def paginate(self):
        tabs = self.panel.tabs; total = tabs.count(); self.page = max(0, min(self.page, (total-1)//8))
        current = tabs.currentIndex(); tabs.blockSignals(True)
        for index in range(total): tabs.setTabVisible(index, self.page*8 <= index < (self.page+1)*8)
        selected = current if self.page*8 <= current < (self.page+1)*8 else self.page*8
        tabs.setCurrentIndex(selected); tabs.blockSignals(False)
        self.left.setEnabled(self.page > 0); self.right.setEnabled((self.page+1)*8 < total)

    def turn(self, direction):
        self.page += direction; self.paginate()

    def tab_changed(self, index):
        if self.state and index >= 0 and index//8 != self.page:
            self.page = index//8; self.paginate()

    def finish_reload(self):
        if not self._pending_focus:return
        for index in range(self.panel.tabs.count()):
            if self.panel.tabs.widget(index).property('sheet_id')==self._pending_focus:
                self.page=index//8;self.paginate();self.panel.tabs.setCurrentIndex(index);break
        self._pending_focus=None

    def history(self):
        if not self.state: return
        dialog = QDialog(self.panel); dialog.setWindowTitle('Historique des cellules · 500 dernières opérations'); dialog.resize(1050, 600)
        root = QVBoxLayout(dialog); table = QTableWidget(0, 7); table.setHorizontalHeaderLabels(['Date', 'Auteur', 'Action', 'Feuille', 'Colonne', 'Avant', 'Après'])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers); changes = self.state['changes']; table.setRowCount(len(changes))
        sheets = {s['id']: s for s in self.state['layout']['sheets']}
        for row, change in enumerate(changes):
            sheet = sheets.get(change['sheet_id'], {}); cols = {c['id']: c['label'] for c in sheet.get('columns', [])}
            values = [change['created_at'], change['actor_name'], change['action'], sheet.get('name', ''),
                      cols.get(change['column_id'], ''), change['old'], change['new']]
            for col, value in enumerate(values):
                text = str(value) if value is not None else ''; item = QTableWidgetItem(text[:2000]); item.setToolTip(text[:4000]); table.setItem(row, col, item)
        root.addWidget(table); buttons = localize_buttons(QDialogButtonBox(QDialogButtonBox.Close)); buttons.rejected.connect(dialog.reject); root.addWidget(buttons); dialog.exec()

    def form_fields(self, form, document):
        if not self.state: return
        columns = next(s['columns'] for s in self.state['layout']['sheets'] if s['id'] == 'native-master')
        extras = self.state['native_values'].get(str((document or {}).get('id')), {})
        form.register_fields = []
        for col in columns:
            if col.get('native'):
                widget = getattr(form, col['id'], None)
                if widget:
                    caption = form.form.labelForField(widget)
                    name='Nom' if col['id']=='title' and col['label'] in ('Intitulé','Intitulé du document') else col['label']
                    if caption: caption.setText(name+' *')
            else:
                widget = editor(col, extras.get(col['id'], '')); form.form.addRow(col['label']+' *', widget)
                form.register_fields.append((col, widget))

    def form_payload(self, form, payload):
        if not self.state or not getattr(form, 'register_fields', None): return
        payload['layout_version'] = self.state['layout']['version']
        payload['register_values'] = {col['id']: input_value(widget, col) for col, widget in form.register_fields}
        missing=[col['label'] for col,_ in form.register_fields if payload['register_values'][col['id']] in ('',None)]
        if missing:raise Error('Champs obligatoires : '+', '.join(missing)+'.')
