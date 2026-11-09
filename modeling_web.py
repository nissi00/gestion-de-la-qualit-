"""Éditeur draw.io embarqué : profil éphémère, ressources locales, réseau fermé."""
from __future__ import annotations
import json
import mimetypes
import os
from pathlib import Path
import threading
from urllib.parse import unquote

# Ces options ne concernent que le moteur Chromium de ce composant, pas urllib ni Outlook.
_FLAGS='--disable-background-networking --disable-component-update --disable-sync --disable-domain-reliability --no-pings --dns-prefetch-disable --force-webrtc-ip-handling-policy=disable_non_proxied_udp'
os.environ['QTWEBENGINE_CHROMIUM_FLAGS']=(os.environ.get('QTWEBENGINE_CHROMIUM_FLAGS','')+' '+_FLAGS).strip()

from PySide6.QtCore import QObject,Signal,Slot,QUrl,QFile,QIODevice,QCoreApplication,Qt,QBuffer,QByteArray
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (QWebEngineUrlScheme,QWebEngineUrlSchemeHandler,QWebEngineUrlRequestJob,
    QWebEngineUrlRequestInterceptor,QWebEngineProfile,QWebEnginePage,QWebEngineSettings,QWebEngineScript)
from PySide6.QtWebEngineWidgets import QWebEngineView

SCHEME='techprocess-model'
ORIGIN=SCHEME+'://editor'
ROOT=Path(__file__).resolve().parent
_scheme=QWebEngineUrlScheme(SCHEME.encode())
_scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
_scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme|
                 QWebEngineUrlScheme.Flag.CorsEnabled|QWebEngineUrlScheme.Flag.FetchApiAllowed)
QWebEngineUrlScheme.registerScheme(_scheme)

SECURITY_JS="""
// Network-capable APIs not needed by the local editor are unavailable in every frame.
for (const key of ['RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','WebTransport','WebSocket','EventSource']) {
  try {Object.defineProperty(window,key,{value:undefined,writable:false,configurable:false});} catch(e) {}
}
try {Object.defineProperty(navigator,'sendBeacon',{value:()=>false,writable:false,configurable:false});} catch(e) {}
"""


def resource_path(url):
    if url.scheme()!=SCHEME or url.host()!='editor' or url.port()!=-1 or url.userName() or url.password():return None
    path=unquote(url.path())
    parts=path.split('/')
    if '..' in parts or '\\' in path or '\x00' in path:return None
    if path.startswith('/editor/'):
        root=ROOT/'vendor'/'drawio'/'editor';file=root/path.removeprefix('/editor/')
    elif path.startswith('/licenses/'):
        root=ROOT/'vendor'/'drawio'/'licenses';file=root/path.removeprefix('/licenses/')
    elif path in ('/host.html','/host.js'):
        root=ROOT/'modeling_assets';file=root/path[1:]
    else:return None
    resolved=file.resolve()
    return resolved if resolved.is_relative_to(root.resolve()) and resolved.is_file() else None


class NetworkPolicy(QWebEngineUrlRequestInterceptor):
    blocked=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent);self.events=[];self.lock=threading.Lock()
    @staticmethod
    def allows(url):
        if url.scheme() in ('data','blob'):return True
        return (url.scheme()==SCHEME and url.host()=='editor' and url.port()==-1 and
                not url.userName() and not url.password())
    def interceptRequest(self,info):
        url=info.requestUrl();allowed=self.allows(url)
        # Pas de contenu, de jeton, de query string ni de fragment dans ce journal.
        target=ORIGIN+url.path() if allowed and url.scheme()==SCHEME else url.scheme()+'://'+url.host()
        with self.lock:
            if len(self.events)<20000:self.events.append({'allowed':allowed,'target':target,'type':info.resourceType().value})
        if not allowed:info.block(True);self.blocked.emit(target)


class Assets(QWebEngineUrlSchemeHandler):
    def __init__(self,parent=None):
        super().__init__(parent);self._devices=set()
    def requestStarted(self,job):
        if bytes(job.requestMethod())!=b'GET':job.fail(QWebEngineUrlRequestJob.Error.RequestDenied);return
        url=job.requestUrl()
        if url.scheme()==SCHEME and url.host()=='editor' and url.path()=='/qwebchannel.js':
            source=QFile(':/qtwebchannel/qwebchannel.js')
            if not source.open(QIODevice.ReadOnly):job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound);return
            raw=bytes(source.readAll());source.close();mime='application/javascript'
        else:
            path=resource_path(url)
            if path is None:job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound);return
            try:raw=path.read_bytes()
            except OSError:job.fail(QWebEngineUrlRequestJob.Error.RequestFailed);return
            mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            if path.suffix=='.js':mime='application/javascript'
            elif path.suffix in ('.xml','.drawio'):mime='application/xml'
            elif path.suffix=='.wasm':mime='application/wasm'
        buffer=QBuffer(self);buffer.setData(QByteArray(raw));buffer.open(QIODevice.ReadOnly)
        self._devices.add(buffer)
        job.reply(mime.encode('ascii'),buffer)


class ClosedPage(QWebEnginePage):
    console=Signal(str)
    def __init__(self,profile,parent=None,*,allow_inline=False):
        super().__init__(profile,parent);self.allow_inline=allow_inline
    def acceptNavigationRequest(self,url,kind,is_main_frame):
        if url.toString()=='about:blank':return True
        if url.scheme() in ('data','blob'):return self.allow_inline
        return NetworkPolicy.allows(url)
    def createWindow(self,kind):return None
    def javaScriptConsoleMessage(self,level,message,line,source):
        if level==QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:self.console.emit(message[:300])


class Bridge(QObject):
    received=Signal(dict)
    @Slot(str)
    def message(self,text):
        if len(text)>64*1024*1024:return
        try:data=json.loads(text)
        except (ValueError,TypeError):return
        if type(data) is dict:self.received.emit(data)


class EditorView(QWebEngineView):
    protocol=Signal(dict)
    failure=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent);self.setAcceptDrops(False);self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.profile=QWebEngineProfile(QCoreApplication.instance()) # Sans nom : off-the-record, aucun cookie/cache persistant.
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
        self.policy=NetworkPolicy(self.profile);self.profile.setUrlRequestInterceptor(self.policy)
        self.assets=Assets(self.profile);self.profile.installUrlSchemeHandler(SCHEME.encode(),self.assets)
        self.profile.downloadRequested.connect(lambda request:request.cancel())
        self.editor_page=ClosedPage(self.profile,self)
        self.editor_page.destroyed.connect(self.profile.deleteLater)
        self.editor_page.permissionRequested.connect(lambda permission:permission.deny())
        settings=self.editor_page.settings()
        for name in ('LocalContentCanAccessRemoteUrls','LocalContentCanAccessFileUrls','JavascriptCanOpenWindows',
                     'JavascriptCanAccessClipboard','JavascriptCanPaste','LocalStorageEnabled','HyperlinkAuditingEnabled',
                     'DnsPrefetchEnabled','FullScreenSupportEnabled','ScreenCaptureEnabled','WebGLEnabled','PdfViewerEnabled'):
            settings.setAttribute(getattr(QWebEngineSettings.WebAttribute,name),False)
        script=QWebEngineScript();script.setName('techprocess-network-guard')
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld);script.setRunsOnSubFrames(True);script.setSourceCode(SECURITY_JS)
        self.profile.scripts().insert(script)
        self.channel=QWebChannel(self.editor_page);self.bridge=Bridge(self.channel)
        self.channel.registerObject('bridge',self.bridge);self.editor_page.setWebChannel(self.channel)
        self.bridge.received.connect(self.protocol)
        self.setPage(self.editor_page)
        self.loadFinished.connect(lambda ok:self.failure.emit('Chargement de l’éditeur local impossible.') if not ok else None)
        self.setUrl(QUrl(ORIGIN+'/host.html'))
    def send(self,data):
        self.page().runJavaScript('window.tpSend && window.tpSend('+json.dumps(data,ensure_ascii=True)+');')
    def shutdown(self):
        if getattr(self,'_stopping',False):return
        self._stopping=True;self.stop();self.editor_page.setWebChannel(None);self.editor_page.deleteLater()
    def closeEvent(self,event):
        self.shutdown();super().closeEvent(event)
