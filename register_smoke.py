"""Contrôle du registre dans l’exécutable, sur données temporaires fictives."""
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from zipfile import ZipFile


def run_check(destination):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QDialog
    from core import Store
    from transport import Server, Client
    from quality_ui import QualityPanel
    from register_excel import read_workbook
    from register_structure import identifier
    from register_ui import META, ImportDialog
    from version import APP_VERSION
    result = dict(ok=False, version=APP_VERSION)
    app = QApplication.instance() or QApplication([])
    try:
        with tempfile.TemporaryDirectory(prefix='tp-register-check-') as directory:
            root = Path(directory); store = Store(root/'data', demo=True)
            store.sessions['smoke'] = (1, time.monotonic()+300)
            server = Server(('127.0.0.1', 0), store); thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            host = None
            try:
                api = Client(f'http://127.0.0.1:{server.server_port}'); api.token = 'smoke'
                path = root/'fictif.xlsx'
                ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
                rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
                with ZipFile(path, 'w') as z:
                    z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="Suivi fictif" sheetId="1" r:id="s1"/></sheets></workbook>')
                    z.writestr('xl/_rels/workbook.xml.rels', f'<Relationships><Relationship Id="s1" Type="{rel}/worksheet" Target="worksheets/s1.xml"/></Relationships>')
                    z.writestr('xl/worksheets/s1.xml', f'<worksheet xmlns="{ns}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Libellé</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Avant</t></is></c></row></sheetData></worksheet>')
                payload = read_workbook(path); api.request('/quality/workbook', dict(version=0, sheets=payload['sheets'], rows=payload['rows']))
                host = QWidget(); host.resize(1100, 720); panel = QualityPanel(api, None, host); QVBoxLayout(host).addWidget(panel); host.show(); app.processEvents()
                sheet = payload['sheets'][0]; page = panel.structure.free_pages[sheet['id']]
                panel.tabs.setCurrentWidget(page); meta = page.table.item(0, 0).data(META)
                panel.structure.save_cell(meta, 'Après'); app.processEvents()
                panel.reload(); app.processEvents()
                assert panel.structure.free_pages[sheet['id']].table.item(0, 0).text() == 'Après'
                result.update(imported=True, edited=True, reopened=True)
                layout = panel.structure.state['layout']; layout['sheets'].extend([
                    dict(id=identifier(), kind='table', name=name, columns=[dict(id=identifier('c'), label='Texte', type='text', native=False, options=[])])
                    for name in ('Neuvième feuille', 'Dixième feuille')])
                api.request('/quality/structure', layout); panel.reload(); app.processEvents()
                panel.tabs.setCurrentIndex(0); app.processEvents(); assert panel.structure.right.isEnabled()
                panel.structure.right.click(); app.processEvents(); assert panel.tabs.currentIndex() == 8
                # Même bouton que dans le client : le modèle connu remplit la
                # Liste Maître ; sa colonne supplémentaire ne crée pas de doublon.
                model_path=root/'modele.xlsx'
                with ZipFile(model_path,'w')as z:
                    z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="Liste Maître" sheetId="1" r:id="s1"/></sheets></workbook>')
                    z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships><Relationship Id="s1" Type="{rel}/worksheet" Target="worksheets/s1.xml"/></Relationships>')
                    labels=['Référence','Intitulé','Site'];values=['PR-SMQ-777','Document fictif','Paris']
                    xml=''.join(f'<row r="{row}">'+''.join(f'<c r="{chr(65+i)}{row}" t="inlineStr"><is><t>{value}</t></is></c>'for i,value in enumerate(items))+'</row>'for row,items in ((1,labels),(2,values)))
                    z.writestr('xl/worksheets/s1.xml',f'<worksheet xmlns="{ns}"><sheetData>{xml}</sheetData></worksheet>')
                before=panel.tabs.count();dialog=ImportDialog(model_path,panel.structure)
                assert dialog.payload['mapped_sheets']==1 and dialog.payload['added_sheets']==0
                dialog.save();assert dialog.result()==QDialog.Accepted
                panel.reload();app.processEvents();assert panel.tabs.count()==before
                assert panel.documents_table.rowCount()==1 and panel.documents_table.item(0,panel.documents_table.columnCount()-1).text()=='Paris'
                assert panel.tabs.currentIndex()==0
                result['native_mapping']=True
                result.update(pagination=True, ok=True)
            finally:
                if host is not None: host.close(); host.deleteLater(); app.processEvents()
                server.shutdown(); server.server_close(); thread.join(timeout=5)
    except Exception as error:
        result['error'] = str(error)
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    return result
