"""Contrôle réel de l'éditeur local ; utilise exclusivement une installation fictive temporaire."""
from __future__ import annotations
import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path


def run_check(output):
    from modeling_web import QCoreApplication,Qt,ClosedPage,ORIGIN
    from PySide6.QtWidgets import QApplication,QDialog
    from PySide6.QtCore import QEvent,QUrl
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QImage
    from core import Store
    from modeling import EMPTY_DIAGRAM,validate_xml
    from modeling_ui import DiagramEditor
    from transport import Server,Client
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    def wait(predicate,label,seconds=35):
        deadline=time.monotonic()+seconds
        while not predicate() and time.monotonic()<deadline:QTest.qWait(20)
        if not predicate():raise AssertionError('Délai dépassé : '+label)
    def javascript(page,source):
        values=[];page.runJavaScript(source,lambda value:values.append(value))
        wait(lambda:bool(values),'réponse JavaScript')
        return values[0]
    result={};dialog=None;server=None;probe=None
    with tempfile.TemporaryDirectory(prefix='techprocess-model-test-') as temp:
        try:
            store=Store(temp,demo=True);server=Server(('127.0.0.1',0),store)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            api=Client(f'http://127.0.0.1:{server.server_port}');api.login('admin','Demo-2026!')
            doc=api.request('/processes/1/diagrams',dict(name='Circuit de préparation',xml=EMPTY_DIAGRAM))['document']
            dialog=DiagramEditor(api,1,doc,True);dialog.show();wait(lambda:dialog.loaded,'chargement local de draw.io')
            code="""(()=>{const f=document.getElementById('editor').contentWindow;const u=f.techProcessUi;
              if(!u)return 'no-editor';const g=u.editor.graph;g.model.beginUpdate();try{
                const p=g.getDefaultParent();
                const a=g.insertVertex(p,null,'Préparation',40,60,160,70,'rounded=1;fillColor=#006a7b;fontColor=#ffffff;strokeColor=#004d79;');
                const b=g.insertVertex(p,null,'Vérification',280,60,160,70,'rounded=1;fillColor=#004d79;fontColor=#ffffff;strokeColor=#004d79;');
                const c=g.insertVertex(p,null,'Approbation',520,60,160,70,'rounded=1;shape=label;image=img/lib/sap/Document.svg;imageWidth=24;imageHeight=24;fillColor=#c76d13;fontColor=#ffffff;strokeColor=#c76d13;');
                g.insertEdge(p,null,'Contrôler',a,b,'endArrow=block;');g.insertEdge(p,null,'Valider',b,c,'endArrow=block;');
              }finally{g.model.endUpdate();}g.fit(30,null,null,null,null,false);return g.getChildVertices(g.getDefaultParent()).length;})()"""
            assert javascript(dialog.view.page(),code)==3,'Insertion de formes impossible'
            wait(lambda:dialog.dirty,'détection de la modification')
            dialog.request('save');wait(lambda:not dialog.pending,'enregistrement interne')
            assert dialog.document['version']==2,dialog.notice.text()
            stored=api.request(f'/processes/1/diagrams/{doc["id"]}')['document']
            assert len(stored['xml'])>len(EMPTY_DIAGRAM);validate_xml(stored['xml'])
            result['created_saved']=True
            for kind in ('drawio','svg','png','pdf'):
                path=output.parent/('modele-test.'+kind)
                dialog.request(kind,path);wait(lambda:not dialog.pending,'export '+kind)
                assert path.is_file() and path.stat().st_size>100,(kind,dialog.notice.text())
                if kind=='drawio':validate_xml(path.read_text(encoding='utf-8'))
                elif kind=='png':assert not QImage(str(path)).isNull()
                elif kind=='pdf':assert path.read_bytes().startswith(b'%PDF-')
                result['export_'+kind]=path.stat().st_size
            dialog.grab().save(str(output.parent/'editeur-test.png'))
            baseline_events=list(dialog.view.policy.events)
            assert not [e for e in baseline_events if e['allowed'] and not e['target'].startswith((ORIGIN,'data://','blob://'))]
            # Détection effective d'arrivées TCP, pas seulement observation de l'intercepteur.
            hits=[]
            class Probe(BaseHTTPRequestHandler):
                def do_GET(self):hits.append(self.path);self.send_response(200);self.end_headers();self.wfile.write(b'test')
                def log_message(self,*args):pass
            probe=ThreadingHTTPServer(('127.0.0.1',0),Probe)
            threading.Thread(target=probe.serve_forever,daemon=True).start()
            # Une page d'épreuve sans CSP vérifie aussi le filtrage du profil, indépendamment de la CSP de l'éditeur.
            attack=ClosedPage(dialog.view.profile,dialog,allow_inline=True)
            attack.setHtml('<html><body><img src="http://127.0.0.1:'+str(probe.server_port)+'/interdit"><img src="https://example.com/techprocess-network-probe"><script>fetch("http://127.0.0.1:'+str(probe.server_port)+'/fetch").catch(()=>{});</script></body></html>',QUrl(ORIGIN+'/network-test'))
            QTest.qWait(1500)
            blocked=[e for e in dialog.view.policy.events if not e['allowed']]
            assert blocked and any(e['target']=='http://127.0.0.1' for e in blocked),blocked
            assert hits==[],hits
            disabled=javascript(dialog.view.page(),"(()=>{const f=document.getElementById('editor').contentWindow;return ['WebSocket','RTCPeerConnection','WebTransport','EventSource'].every(k=>f[k]===undefined)})()")
            assert disabled,'Une API réseau externe reste active'
            assert api.request('/health')['ok'],'Le filtrage du composant affecte le client natif'
            result['network']={'normal_requests':len(baseline_events),'blocked_attempts':len(blocked),'probe_connections_received':len(hits),'native_api_ok':True,
                               'targets':sorted({e['target'] for e in dialog.view.policy.events})}
            attack.deleteLater()
            dialog.dirty=False;dialog.reject();dialog.deleteLater();dialog=None
            app.sendPostedEvents(None,QEvent.DeferredDelete);QTest.qWait(100)
            reopened=DiagramEditor(api,1,stored,True);dialog=reopened;dialog.show();wait(lambda:dialog.loaded,'réouverture')
            count=javascript(dialog.view.page(),"(()=>{const u=document.getElementById('editor').contentWindow.techProcessUi;return u.editor.graph.getChildVertices(u.editor.graph.getDefaultParent()).length})()")
            assert count==3,count;result['reopened']=True
            # Les bibliothèques intégrées et la lecture seule sont exercées sur le moteur réel.
            libraries=javascript(dialog.view.page(),"(()=>{const u=document.getElementById('editor').contentWindow.techProcessUi;return Object.keys(u.sidebar.palettes).length})()")
            assert libraries>5,libraries;result['local_shape_libraries']=libraries
            dialog.dirty=False;dialog.reject();dialog.deleteLater();dialog=None
            app.sendPostedEvents(None,QEvent.DeferredDelete);QTest.qWait(100)
            store.archive_process(api.token,1,dict(archived=True))
            dialog=DiagramEditor(api,1,stored,False);dialog.show();wait(lambda:dialog.loaded,'lecture seule')
            enabled=javascript(dialog.view.page(),"document.getElementById('editor').contentWindow.techProcessUi.editor.graph.isEnabled()")
            assert enabled is False and not dialog.save_button.isEnabled();result['archived_read_only']=True
            dialog.dirty=False;dialog.reject();dialog.deleteLater();dialog=None
            app.sendPostedEvents(None,QEvent.DeferredDelete);QTest.qWait(100)
            result['ok']=True
        except Exception as error:
            result['ok']=False;result['error']=str(error)
            if dialog:
                result['notice']=dialog.notice.text()
                result['network_events']=dialog.view.policy.events[-12:]
        finally:
            if dialog:
                dialog.pending=None;dialog.dirty=False;dialog.reject();dialog.deleteLater()
                app.sendPostedEvents(None,QEvent.DeferredDelete);QTest.qWait(100)
            if probe:probe.shutdown();probe.server_close()
            if server:server.shutdown();server.server_close()
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    r=run_check(a.output);print(json.dumps(r,ensure_ascii=False));raise SystemExit(0 if r['ok'] else 1)
