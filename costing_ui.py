"""Portefeuille et coûts sous forme d'arborescence d'articles repliable."""
from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCompleter, QComboBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QMenu,
    QMessageBox, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)
from core import Error
from widgets import button, label


def amount(value):
    text=str(value or '').replace('\u202f','').replace('\xa0','').replace(' ','').replace('€','').replace(',','.')
    result=Decimal(text) if text else Decimal(0)
    if not result.is_finite() or abs(result) > Decimal('999999999999'):
        raise InvalidOperation
    return result


def euro(value):
    return f"{value:,.2f} €".replace(',',' ').replace('.',',')


class FinancialsPanel(QWidget):
    """Editable project budget table with reusable designations and nested rows."""
    def __init__(self,api,pid,manager,archived=False,parent=None):
        super().__init__(parent)
        self.api,self.pid=api,pid
        self.can_edit = bool(manager and not archived)
        self.data=self.api.request(f'/processes/{pid}/financials')
        self.columns=list(self.data['columns']);self.rows=list(self.data['rows']);self.version=self.data.get('version',0)
        if self.columns and self.columns[0].get('id')=='item':self.columns[0]['label']='Article / désignation'
        self.designations=self.api.request('/cost-designations').get('designations',[])
        self._combos=[]
        self.layout=QVBoxLayout(self);self.layout.setContentsMargins(14,14,14,14);self.layout.setSpacing(10)
        self.layout.addWidget(label('PORTEFEUILLE ET COÛTS','eyebrow'))

        portfolio=QHBoxLayout();portfolio.addWidget(label('Montant client (facultatif)','subtitle'))
        self.revenue=QDoubleSpinBox();self.revenue.setRange(0,999999999999);self.revenue.setDecimals(2);self.revenue.setSuffix(' €')
        self.revenue.setSpecialValueText('Non renseigné')
        self.revenue.setValue(float(amount(self.data.get('portfolio'))));self.revenue.setEnabled(self.can_edit)
        self.revenue.valueChanged.connect(self.update_totals);portfolio.addWidget(self.revenue);portfolio.addStretch();self.layout.addLayout(portfolio)

        actions=QHBoxLayout()
        self.settings=QToolButton();self.settings.setText('⚙');self.settings.setToolTip('Réglages avancés')
        self.settings.setAccessibleName('Réglages avancés');self.settings.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.settings.setFixedSize(40,34);self.settings.setEnabled(self.can_edit)
        menu=QMenu(self.settings)
        for title,fn in [('+ Ajouter un article',self.add_row),('+ Ajouter un sous-élément',self.add_child),
                         ('Remonter d’un niveau',self.outdent),('Supprimer l’article sélectionné',self.delete_row),
                         ('Ajouter une colonne',self.add_column),('Renommer la colonne sélectionnée',self.rename_column),
                         ('Supprimer la colonne sélectionnée',self.delete_column)]:
            menu.addAction(title,fn)
        menu.addSeparator();menu.addAction('Développer toute l’arborescence',self.tree_expand);menu.addAction('Replier toute l’arborescence',self.tree_collapse)
        self.settings.setMenu(menu);actions.addWidget(self.settings)
        self.save_button=button('Enregistrer',self.save,True);self.save_button.setEnabled(self.can_edit);actions.addWidget(self.save_button)
        actions.addStretch();self.layout.addLayout(actions)

        self.table=QTreeWidget();self.table.setAlternatingRowColors(True);self.table.setSortingEnabled(False)
        self.table.header().setStretchLastSection(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked|QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setStyleSheet('QTreeWidget{background:white;border:1px solid #e0e8ee;alternate-background-color:#f8fafb;selection-background-color:#e4f2f4;selection-color:#124858;} QHeaderView::section{background:#f3f7f9;color:#627a8d;border:none;border-bottom:1px solid #e1e9ef;padding:12px 8px;font-weight:600;}')
        self.table.itemChanged.connect(self.update_totals);self.layout.addWidget(self.table,1)
        summary=QHBoxLayout();self.plan_total=QLabel();self.order_total=QLabel();self.actual_total=QLabel();self.margin=QLabel()
        for widget in (self.plan_total,self.order_total,self.actual_total,self.margin):
            widget.setStyleSheet('font-size:14px;font-weight:700;color:#004d79;padding:8px;');summary.addWidget(widget)
        summary.addStretch();self.layout.addLayout(summary)
        self.render_table();self.update_totals()

    def render_table(self):
        self.table.blockSignals(True);self._combos=[];self.table.clear()
        self.table.setColumnCount(len(self.columns));self.table.setHeaderLabels([c['label'] for c in self.columns])
        self.table.setColumnWidth(0,270)
        by_parent={}
        for row in self.rows:by_parent.setdefault(row.get('parent'),[]).append(row)
        def add_row(row,parent_item=None):
            values=[row.get('label','')]+[row.get('values',{}).get(col['id'],'') or '' for col in self.columns[1:]]
            item=QTreeWidgetItem(values)
            if parent_item is None:self.table.addTopLevelItem(item)
            else:parent_item.addChild(item)
            item.setData(0,Qt.UserRole,row['id'])
            if not self.can_edit:
                for i, col in enumerate(self.columns[1:], 1):
                    if col.get('type') == 'money':
                        item.setTextAlignment(i, Qt.AlignRight | Qt.AlignVCenter)
                for child in by_parent.get(row['id'], []):
                    add_row(child, item)
                return item
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            combo=QComboBox(self.table);combo.setEditable(True);combo.setInsertPolicy(QComboBox.NoInsert)
            combo.setCompleter(QCompleter(self.designations,combo));combo.completer().setCaseSensitivity(Qt.CaseInsensitive)
            combo.setDuplicatesEnabled(False);combo.addItems(self.designations);combo.setCurrentText(row.get('label',''))
            combo.setToolTip('Choisissez une désignation existante ou saisissez-en une nouvelle.')
            combo.activated.connect(lambda _index,w=item:self.table.setCurrentItem(w,0))
            combo.currentTextChanged.connect(lambda text,w=item:self.designation_changed(w,text))
            combo.lineEdit().editingFinished.connect(lambda w=item,c=combo:self.remember_designation(w,c.currentText()))
            self.table.setItemWidget(item,0,combo);self._combos.append(combo)
            for i,col in enumerate(self.columns[1:],1):
                if col.get('type')=='money':item.setTextAlignment(i,Qt.AlignRight|Qt.AlignVCenter)
            for child in by_parent.get(row['id'],[]):add_row(child,item)
            if item.childCount():
                combo.setStyleSheet('font-weight:700;color:#004d79;')
                for col_index in range(1,len(self.columns)):
                    item.setFont(col_index,QFont('Segoe UI',9,QFont.DemiBold))
            return item
        for row in by_parent.get(None,[]):add_row(row)
        self.table.resizeColumnToContents(0)
        self.table.setColumnWidth(0,max(235,min(360,self.table.columnWidth(0))))
        for i in range(1,len(self.columns)):self.table.resizeColumnToContents(i)
        self.table.expandAll();self.table.blockSignals(False)

    def designation_changed(self,item,value):
        self.table.setCurrentItem(item,0)
        item.setText(0,value)
        self.update_totals()

    def remember_designation(self,item,value):
        value=value.strip()
        if not value or any(value.casefold()==x.casefold() for x in self.designations):return
        try:
            self.api.request(f'/processes/{self.pid}/cost-designations',{'label':value})
            self.designations.append(value);self.designations.sort(key=str.casefold)
            for combo in self._combos:
                current=combo.currentText();combo.blockSignals(True);combo.clear();combo.addItems(self.designations);combo.setCurrentText(current)
                completer=QCompleter(self.designations,combo);completer.setCaseSensitivity(Qt.CaseInsensitive);combo.setCompleter(completer);combo.blockSignals(False)
        except Error as exc:QMessageBox.warning(self,'Désignation non enregistrée',str(exc))

    def tree_expand(self):self.table.expandAll()
    def tree_collapse(self):self.table.collapseAll()
    def selected_item(self):return self.table.currentItem()
    def selected_row(self):
        item=self.selected_item();return item.data(0,Qt.UserRole) if item else None

    def add_row(self):
        self.collect_table();self.rows.append({'id':uuid.uuid4().hex[:16],'parent':None,'label':'Nouvel article','values':{}});self.render_table()
        item=self.table.topLevelItem(self.table.topLevelItemCount()-1)
        if item:self.table.setCurrentItem(item,0);self.table.editItem(item,0)

    def add_child(self):
        selected=self.selected_row()
        if not selected:
            QMessageBox.information(self,'Sous-élément','Sélectionnez d’abord l’article qui contiendra le sous-élément.');return
        self.collect_table();self.rows.append({'id':uuid.uuid4().hex[:16],'parent':selected,'label':'Nouvel élément','values':{}});self.render_table()
        item=self.find_item(self.rows[-1]['id'])
        if item and item.parent():item.parent().setExpanded(True)
        if item:self.table.setCurrentItem(item,0);item.setExpanded(True)

    def find_item(self,rid):
        def search(parent):
            for i in range(parent.childCount()):
                item=parent.child(i)
                if item.data(0,Qt.UserRole)==rid:return item
                found=search(item)
                if found:return found
        for i in range(self.table.topLevelItemCount()):
            item=self.table.topLevelItem(i)
            if item.data(0,Qt.UserRole)==rid:return item
            found=search(item)
            if found:return found
        return None

    def outdent(self):
        selected=self.selected_row()
        if not selected:return
        self.collect_table();row=next((x for x in self.rows if x['id']==selected),None)
        if not row or not row.get('parent'):return
        parent=next((x for x in self.rows if x['id']==row['parent']),None)
        row['parent']=parent.get('parent') if parent else None;self.render_table()
        item=self.find_item(selected)
        if item:self.table.setCurrentItem(item,0)

    def delete_row(self):
        selected=self.selected_row()
        if not selected:return
        self.collect_table();remove={selected};changed=True
        while changed:
            changed=False
            for row in self.rows:
                if row.get('parent') in remove and row['id'] not in remove:remove.add(row['id']);changed=True
        self.rows=[row for row in self.rows if row['id'] not in remove];self.render_table();self.update_totals()

    def add_column(self):
        name,ok=QInputDialog.getText(self,'Ajouter une colonne','Nom de la colonne :')
        if not ok or not name.strip():return
        kind,ok=QInputDialog.getItem(self,'Type de colonne','Type :',['Texte','Montant (€)'],0,False)
        if not ok:return
        self.collect_table();self.columns.append({'id':uuid.uuid4().hex[:16],'label':name.strip()[:80],'type':'money' if kind.startswith('Montant') else 'text'});self.render_table()

    def rename_column(self):
        index=self.table.currentColumn()
        if index<=0 or index>=len(self.columns):
            QMessageBox.information(self,'Renommer la colonne','Sélectionnez une colonne personnalisable.');return
        name,ok=QInputDialog.getText(self,'Renommer la colonne','Nom :',text=self.columns[index]['label'])
        if ok and name.strip():self.columns[index]['label']=name.strip()[:80];self.render_table()

    def delete_column(self):
        index=self.table.currentColumn()
        if index<=0 or index>=len(self.columns):
            QMessageBox.information(self,'Supprimer la colonne','Sélectionnez une colonne personnalisable.');return
        column=self.columns.pop(index);[row.get('values',{}).pop(column['id'],None) for row in self.rows];self.render_table();self.update_totals()

    def collect_table(self):
        rows=[]
        def visit(item,parent_id=None):
            rid=item.data(0,Qt.UserRole)
            combo=self.table.itemWidget(item,0)
            designation=combo.currentText().strip() if combo else item.text(0).strip()
            values={col['id']:item.text(i+1) for i,col in enumerate(self.columns[1:])}
            rows.append({'id':rid,'parent':parent_id,'label':designation,'values':values})
            for i in range(item.childCount()):visit(item.child(i),rid)
        for i in range(self.table.topLevelItemCount()):visit(self.table.topLevelItem(i))
        self.rows=rows

    def update_totals(self,*_):
        if not hasattr(self,'table'):return
        self.collect_table()
        leaves=[]
        def visit(item):
            if not item.childCount():leaves.append(item)
            for i in range(item.childCount()):visit(item.child(i))
        for i in range(self.table.topLevelItemCount()):visit(self.table.topLevelItem(i))
        try:
            sums={col['id']:sum((amount(item.text(index+1)) for item in leaves),Decimal(0))
                  for index,col in enumerate(self.columns[1:]) if col.get('type')=='money'}
        except InvalidOperation:
            self.actual_total.setText('Corrigez les montants invalides');self.margin.setText('');return
        planned=sums.get('planned',Decimal(0));ordered=sums.get('ordered',Decimal(0))
        actual=sums.get('actual',Decimal(0))+sums.get('transport',Decimal(0))
        self.plan_total.setText('Prévu : '+euro(planned));self.order_total.setText('Commandé : '+euro(ordered))
        self.actual_total.setText('Réel + transport : '+euro(actual))
        revenue = Decimal(str(self.revenue.value()))
        self.margin.setText('Marge estimée : ' + euro(revenue - actual) if revenue else '')

    def save(self):
        self.collect_table()
        try:
            for col in self.columns[1:]:
                if col.get('type')=='money':
                    for row in self.rows:amount(row.get('values',{}).get(col['id']))
        except InvalidOperation:
            QMessageBox.warning(self,'Montant invalide','Saisissez un montant numérique dans chaque colonne de type montant.');return
        for row in self.rows:self.remember_designation(None,row['label'])
        payload={'portfolio':f'{self.revenue.value():.2f}' if self.revenue.value() else '','columns':self.columns,'rows':self.rows,'version':self.version}
        try:
            result=self.api.request(f'/processes/{self.pid}/financials',payload);self.version=result['version']
            QMessageBox.information(self,'Portefeuille enregistré','Les articles et les montants ont été enregistrés.')
        except Error as exc:QMessageBox.warning(self,'Enregistrement impossible',str(exc))
