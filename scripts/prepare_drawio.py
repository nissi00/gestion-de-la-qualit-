"""Préparer l'éditeur local épinglé. Téléchargement de construction uniquement."""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
LOCK=json.loads((ROOT/'drawio.lock.json').read_text())
DEST=ROOT/'vendor'/'drawio'
CSP="default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; object-src 'none'; form-action 'none'; base-uri 'self'; worker-src 'none'"


def prepare(archive=None):
    marker=DEST/'techprocess-bundle.json'
    patch_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if marker.is_file() and json.loads(marker.read_text()).get('sha256')==LOCK['archive_sha256'] and json.loads(marker.read_text()).get('patch_sha256')==patch_sha:
        return DEST
    with tempfile.TemporaryDirectory(prefix='techprocess-drawio-') as tmp:
        temp=Path(tmp);source=Path(archive) if archive else temp/'source.tar.gz'
        if archive is None:
            with urlopen(LOCK['archive_url'],timeout=90) as response,source.open('wb') as output:
                shutil.copyfileobj(response,output)
        if hashlib.sha256(source.read_bytes()).hexdigest()!=LOCK['archive_sha256']:
            raise ValueError('Archive draw.io différente de la version approuvée.')
        with tarfile.open(source) as bundle:
            for member in bundle.getmembers():
                path=Path(member.name)
                if path.is_absolute() or '..' in path.parts or member.issym() or member.islnk():
                    raise ValueError('Chemin non autorisé dans l’archive draw.io.')
            bundle.extractall(temp/'source',filter='data')
        upstream=temp/'source'/('drawio-'+LOCK['commit']);stage=temp/'bundle';stage.mkdir()
        shutil.copytree(upstream/'src/main/webapp',stage/'editor',ignore=shutil.ignore_patterns('WEB-INF','META-INF','connect','plugins','service-worker*','workbox-*'))
        (stage/'licenses').mkdir()
        for name in ('LICENSE','README.md','VERSION'):
            shutil.copy2(upstream/name,stage/'licenses'/('drawio-'+name+'.txt'))
        for folder in ('img','stencils','shapes','templates','js/libavoid-js'):
            file=upstream/'src/main/webapp'/folder/'LICENSE'
            if file.is_file():shutil.copy2(file,stage/'licenses'/(folder.replace('/','-')+'-LICENSE.txt'))
        for filename,addition in [('PreConfig.js',"""
// Modified for Tech Process: local resources only; cloud/AI integrations disabled.
window.EXPORT_URL = null;
window.DRAWIO_BASE_URL = 'techprocess-model://editor/editor/';
window.DRAWIO_LIGHTBOX_URL = window.DRAWIO_BASE_URL;
window.DRAWIO_VIEWER_URL = window.DRAWIO_BASE_URL + 'js/viewer-static.min.js';
window.DRAW_MATH_URL = 'math4/es5';
window.DRAWIO_CONFIG = {enableAi:false, enableChatGpt:false, plugins:[], customFonts:[],
  defaultFonts:['Arial','Verdana','Times New Roman','Courier New'], suppressNewWindows:true};
urlParams['plugins']='0'; urlParams['gapi']='0'; urlParams['db']='0';
urlParams['gh']='0'; urlParams['gl']='0'; urlParams['od']='0';
urlParams['ms365']='0'; urlParams['tr']='0'; urlParams['pwa']='0';
"""),('PostConfig.js',"""
// Modified for Tech Process: prevent every remote service fallback after Init.js.
window.EXPORT_URL=null; window.PROXY_URL=null; window.SAVE_URL=null;
window.ICONSEARCH_PATH=null; window.ICON_SERVICE_PATH=null;
window.REALTIME_URL=null; window.RT_WEBSOCKET_URL=null; window.NOTIFICATIONS_URL=null;
window.VSS_CONVERT_URL=null; window.DRAWIO_GITLAB_URL=null;
if (typeof Editor!=='undefined') {Editor.enableAi=false; Editor.enableChatGpt=false;}
// Keep the active editor instance private to this embedded frame (no credentials here).
if (typeof EditorUi!=='undefined') {
  var tpInstallMessageHandler=EditorUi.prototype.installMessageHandler;
  EditorUi.prototype.installMessageHandler=function() {
    window.techProcessUi=this;
    return tpInstallMessageHandler.apply(this,arguments);
  };
}
""")]:
            file=stage/'editor/js'/filename;file.write_text(file.read_text()+addition,encoding='utf-8')
        index=stage/'editor/index.html';content=index.read_text()
        content=content.replace('<head>','<head>\n<meta http-equiv="Content-Security-Policy" content="'+CSP+'">',1)
        index.write_text('<!-- Modified by Tech Process: internal-only Content Security Policy. -->\n'+content,encoding='utf-8')
        (stage/'techprocess-bundle.json').write_text(json.dumps({'version':LOCK['version'],'commit':LOCK['commit'],'sha256':LOCK['archive_sha256'],'patch_sha256':patch_sha,'modified':['editor/index.html','editor/js/PreConfig.js','editor/js/PostConfig.js']},indent=2))
        DEST.parent.mkdir(parents=True,exist_ok=True)
        if DEST.exists():shutil.rmtree(DEST)
        shutil.copytree(stage,DEST)
    return DEST

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--archive',type=Path);args=parser.parse_args()
    print(prepare(args.archive))
