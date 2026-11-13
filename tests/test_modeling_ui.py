"""Isolation de l'éditeur et insertion dans la navigation existante."""
import base64
import os
from pathlib import Path
import tempfile
import threading
import unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from modeling_web import NetworkPolicy,resource_path,ORIGIN
    from modeling_ui import export_bytes,filename,ModelingPanel
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication
    from ui import MainWindow
    QT=True
except ModuleNotFoundError as error:
    if not (error.name or '').startswith(('PySide6','shiboken6')):raise
    QT=False
from core import Store,Error
from transport import Server,Client

@unittest.skipUnless(QT,'Qt nécessaire')
class ModelingUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_network_and_resource_boundary(self):
        for url in ('https://example.com','http://127.0.0.1:8765','file:///etc/passwd','wss://example.com',
                    'techprocess-model://other/host.js','techprocess-model://user@editor/host.js','qrc:/test.js'):
            with self.subTest(url=url):self.assertFalse(NetworkPolicy.allows(QUrl(url)))
        self.assertTrue(NetworkPolicy.allows(QUrl(ORIGIN+'/host.js')))
        self.assertTrue(resource_path(QUrl(ORIGIN+'/host.js')).is_file())
        for path in ('/editor/%2e%2e/%2e%2e/core.py','/editor/%5c..%5ccore.py','/unknown','/core.py'):
            self.assertIsNone(resource_path(QUrl(ORIGIN+path)))
    def test_self_contained_export(self):
        def svg(value):return 'data:image/svg+xml;base64,'+base64.b64encode(value.encode()).decode()
        valid='<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><text>Préparer</text></svg>'
        self.assertEqual(export_bytes(svg(valid),'svg').decode(),valid)
        linked='<svg xmlns="http://www.w3.org/2000/svg"><a href="https://example.com"><foreignObject><div xmlns="http://www.w3.org/1999/xhtml"><b>Vérification</b></div></foreignObject></a></svg>'
        cleaned=export_bytes(svg(linked),'svg').decode()
        self.assertNotIn('https://example.com',cleaned);self.assertIn('<div xmlns=',cleaned);self.assertIn('<b xmlns=',cleaned)
        for value in ('<svg><image href="https://example.com/a.png"/></svg>','<svg onload="evil()"/>',
                      '<svg><script>evil()</script></svg>','<svg><style>@import "https://example.com";</style></svg>'):
            with self.assertRaises(Error):export_bytes(svg(value),'svg')
        self.assertEqual(filename('CON'),'_CON');self.assertEqual(filename('abc/def'),'abc_def')
    def test_navigation_and_space_tab_with_old_server_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp,demo=True);server=Server(('127.0.0.1',0),store)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            window=None
            try:
                api=Client(f'http://127.0.0.1:{server.server_port}');api.login('bruno','Demo-2026!')
                window=MainWindow(api,True);window.show();window.open_process(1)
                self.assertIn('Identification',[window._tabs.tabText(i) for i in range(window._tabs.count())])
                window.modeling();self.assertIsInstance(window.modeling_panel,ModelingPanel)
                self.assertFalse(window.nav_modeling.isHidden());self.assertTrue(window.nav_admin.isHidden())
                self.assertEqual({window.modeling_panel.spaces.itemData(i) for i in range(1,window.modeling_panel.spaces.count())},{1,2,3,4})
                window.server_features.discard('modeling');window.modeling();self.assertIsNone(window.modeling_panel)
            finally:
                if window:window.close();self.app.processEvents()
                server.shutdown();server.server_close()

if __name__=='__main__':unittest.main()
