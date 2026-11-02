"""Sauvegarde SQLite cohérente et documents associés."""
import argparse
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime,timezone


def backup(directory,output):
    directory,output=Path(directory).resolve(),Path(output).resolve()
    if not (directory/'tech_process.sqlite3').is_file():raise ValueError('Base introuvable.')
    if output.exists():raise ValueError('Le fichier de destination existe déjà.')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        snapshot=Path(tmp)/'tech_process.sqlite3'
        source=sqlite3.connect(directory/'tech_process.sqlite3');target=sqlite3.connect(snapshot)
        try:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Intégrité de la base à vérifier.')
            files=target.execute('SELECT storage FROM documents').fetchall()
        finally:source.close();target.close()
        root=(directory/'documents').resolve();docs=[]
        for (storage,) in files:
            file=(root/storage).resolve()
            if file.parent!=root or not file.is_file():raise ValueError('Document référencé manquant : sauvegarde interrompue.')
            docs.append(file)
        try:
            with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as z:
                z.write(snapshot,'tech_process.sqlite3')
                for file in docs:z.write(file,'documents/'+file.name)
                z.writestr('sauvegarde.json',json.dumps({'app':'Tech Process','version':'0.1.0','created':datetime.now(timezone.utc).isoformat()}))
        except Exception:output.unlink(missing_ok=True);raise
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data-dir',required=True);p.add_argument('--output',required=True);args=p.parse_args()
    try:print(backup(args.data_dir,args.output))
    except (ValueError,OSError,sqlite3.Error) as e:p.exit(1,'Sauvegarde impossible : '+str(e)+'\n')
