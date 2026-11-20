"""Écriture Office sous la session utilisateur, avec journal local de reprise.

Le serveur ne lit jamais les partages réseau. Une reprise vérifie les empreintes
avant tout remplacement ; un fichier extérieur n'est jamais écrasé à la création.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
from xml.parsers.expat import ExpatError
from core import Error
from document_generation import generate, digest


class DocumentFiles:
    def __init__(self, api, root=None, resolve=None):
        self.api=api; self.resolve=resolve or Path
        scope=hashlib.sha256((api.address+'|'+str(api.user['id'])).encode()).hexdigest()[:24]
        self.root=Path(root or Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'TechProcess'/'document-operations')/scope
        self.root.mkdir(parents=True,exist_ok=True)

    def _journal(self, ident):
        folder=self.root/ident; folder.mkdir(exist_ok=True)
        return folder

    @staticmethod
    def _atomic(path,data):
        fd,tmp=tempfile.mkstemp(prefix='.techprocess-',dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as file: file.write(data); file.flush(); os.fsync(file.fileno())
            os.replace(tmp,path)
        finally:
            Path(tmp).unlink(missing_ok=True)

    @staticmethod
    def _create(path,data):
        fd,tmp=tempfile.mkstemp(prefix='.techprocess-',suffix=path.suffix,dir=path.parent)
        try:
            with os.fdopen(fd,'wb') as file: file.write(data); file.flush(); os.fsync(file.fileno())
            if os.name=='nt': os.rename(tmp,path)  # Windows rename refuses an existing destination.
            else: os.link(tmp,path)  # Atomic exclusive creation for tests/Linux shares.
        finally: Path(tmp).unlink(missing_ok=True)

    def execute(self, op):
        if op['state']=='committed': return op['result']
        if op['state']=='canceled': raise Error('Cette opération est annulée.',409)
        if op['state']=='canceling':
            self.cancel(op)
            return {'ok':True,'canceled':True,'id':(op['payload'].get('old') or {}).get('id')}
        ident=op['id']; p=op['payload']; folder=self._journal(ident)
        destination=self.resolve(p['destination']); source=self.resolve(p['source']) if p['source'] else None
        record=folder/'journal.json'; staged=folder/'after.office'; backup=folder/'before.office'
        try:
            if record.exists():
                journal=json.loads(record.read_text(encoding='utf-8'))
                if journal['destination']!=p['destination'] or journal['source']!=p['source']: raise Error('Le journal local ne correspond pas à cette opération.',409)
                after=staged.read_bytes(); before=backup.read_bytes() if source else b''
                if digest(after)!=journal['after_digest']: raise Error('Le fichier de reprise local est endommagé.',409)
            else:
                # If intent exists but the local journal was lost, never regenerate arbitrary content.
                if op['state']=='intent':
                    if destination.is_file() and digest(destination.read_bytes())==op['after_digest']:
                        return self.api.request('/quality/workflow/operations/'+ident+'/commit',{'after_digest':op['after_digest']})['result']
                    raise Error('Le journal de reprise est absent sur ce poste. Reprenez sur le poste ayant commencé l’opération.',409)
                if not destination.parent.is_dir(): raise Error('Le dossier partagé est inaccessible. Vérifiez vos droits et le réseau.')
                if (not source or destination!=source) and destination.exists(): raise Error('Un fichier porte déjà ce nom. Aucun fichier n’a été remplacé.',409)
                before=source.read_bytes() if source else b''
                after=generate(p['meta'],before if source else None)
                journal=dict(destination=p['destination'],source=p['source'],before_digest=digest(before) if source else '',after_digest=digest(after))
                self._atomic(staged,after)
                if source:self._atomic(backup,before)
                self._atomic(record,json.dumps(journal).encode('utf-8'))
            proof={k:journal[k] for k in ('before_digest','after_digest')}
            self.api.request('/quality/workflow/operations/'+ident+'/intent',proof)
            current=digest(destination.read_bytes()) if destination.is_file() else None
            if current!=journal['after_digest']:
                if source and destination==source:
                    if current!=journal['before_digest']: raise Error('Le fichier partagé a changé. Aucun remplacement effectué ; reprenez depuis la fiche.',409)
                    self._atomic(destination,after)
                else:
                    if destination.exists(): raise Error('Un fichier différent existe à destination. Aucun remplacement effectué.',409)
                    # Source must not change while a revision/new filename is prepared.
                    if source and digest(source.read_bytes())!=journal['before_digest']: raise Error('Le fichier source a changé depuis la préparation.',409)
                    self._create(destination,after)
            if digest(destination.read_bytes())!=journal['after_digest']: raise Error('La vérification du fichier créé a échoué.',409)
            result=self.api.request('/quality/workflow/operations/'+ident+'/commit',{'after_digest':journal['after_digest']})
            # Keep a small receipt; remove local document copies after a confirmed commit.
            self._atomic(folder/'receipt.json',json.dumps(result['result']).encode())
            staged.unlink(missing_ok=True); backup.unlink(missing_ok=True); record.unlink(missing_ok=True)
            return result['result']
        except Error: raise
        except (OSError,ValueError,KeyError,BadZipFile,ExpatError) as error:
            raise Error('Impossible de terminer l’opération sur le fichier partagé. Enregistrez et fermez Word/Excel, vérifiez le dossier puis reprenez l’opération. '+str(error))

    def cancel(self,op):
        """Rollback only the exact bytes this operation wrote, before releasing the lock."""
        latest=self.api.request('/quality/workflow/operations/'+op['id']+'/cancel',{})
        if latest['state']=='committed':return latest
        folder=self._journal(op['id']); record=folder/'journal.json'
        if not record.exists() and latest['after_digest']:
            destination=self.resolve(op['payload']['destination'])
            if destination.exists() and digest(destination.read_bytes())==latest['after_digest']:
                raise Error('L’annulation doit être terminée depuis le poste disposant du journal de reprise.',409)
        if record.exists():
            j=json.loads(record.read_text()); destination=self.resolve(j['destination'])
            if destination.is_file() and digest(destination.read_bytes())==j['after_digest']:
                if j['source']==j['destination']:
                    self._atomic(destination,(folder/'before.office').read_bytes())
                else: destination.unlink()
            elif destination.exists() and j['source']==j['destination'] and digest(destination.read_bytes())!=j['before_digest']:
                raise Error('Le fichier a été modifié depuis cette opération. Annulation automatique impossible ; conservez le journal de reprise.',409)
        result=self.api.request('/quality/workflow/operations/'+op['id']+'/cancel',{'rollback_complete':True})
        # Do not remove evidence until the server confirms cancellation.
        for name in ('journal.json','after.office','before.office'): (folder/name).unlink(missing_ok=True)
        return result
