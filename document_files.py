"""Écriture Office sous la session utilisateur, avec journal local de reprise.

Le serveur ne lit jamais les partages réseau. Une reprise vérifie les empreintes
avant tout remplacement ; un fichier extérieur n'est jamais écrasé à la création.
"""
from __future__ import annotations
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile
from xml.parsers.expat import ExpatError
from xml.etree.ElementTree import ParseError
from core import Error
from document_generation import generate, digest
from word_review import content_digest, SCHEME
from excel_review import content_digest as excel_digest, LEGACY_SCHEME as EXCEL_LEGACY_SCHEME
from excel_review import SCHEMES as EXCEL_SCHEMES


class FileConflict(Error):
    """Le fichier a changé ; une reprise doit préserver la version du partage."""
    def __init__(self,message):
        super().__init__(message,409)


class ContentChanged(Error):
    """Refus avant écriture : la tentative préparée peut être libérée immédiatement."""
    def __init__(self):
        super().__init__('Le contenu du document a changé depuis la dernière étape. Demandez des corrections pour revenir en rédaction. Les commentaires seuls sont autorisés.',409)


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
            result=self.cancel(op)
            return {'ok':True,'canceled':True,'id':(op['payload'].get('old') or {}).get('id'),'cancellation':result}
        ident=op['id']; p=op['payload']; folder=self._journal(ident)
        destination=self.resolve(p['destination']); source=self.resolve(p['source']) if p['source'] else None
        record=folder/'journal.json'; staged=folder/'after.office'; backup=folder/'before.office'
        previous = p.get('old_workflow') or {}
        previous_scheme = previous.get('content_scheme')
        content_check = None
        if p.get('word_comments'):
            content_check = ('word_content', SCHEME, content_digest, content_digest, previous_scheme == SCHEME)
        elif p.get('excel_comments'):
            scheme = p.get('excel_scheme', EXCEL_LEGACY_SCHEME)
            known = previous_scheme in EXCEL_SCHEMES
            before_check = partial(excel_digest, scheme=previous_scheme if known else scheme)
            after_check = partial(excel_digest, scheme=scheme)
            content_check = ('excel_content', scheme, before_check, after_check, known)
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
                if content_check and source and previous.get('stage') in ('review','approval','approved') and p['workflow']['stage'] != 'writing':
                    _, _, before_check, _, known = content_check
                    same = before_check(before) == previous.get('content_digest') if known else digest(before) == previous.get('file_digest')
                    if not same:
                        self.cancel(op)
                        raise ContentChanged()
                after=generate(p['meta'],before if source else None)
                journal=dict(destination=p['destination'],source=p['source'],before_digest=digest(before) if source else '',after_digest=digest(after))
                self._atomic(staged,after)
                if source:self._atomic(backup,before)
                self._atomic(record,json.dumps(journal).encode('utf-8'))
            proof={k:journal[k] for k in ('before_digest','after_digest')}
            if content_check:
                key, scheme, before_check, after_check, _ = content_check
                proof[key] = dict(scheme=scheme,before=before_check(before) if source else '',after=after_check(after))
            latest=self.api.request('/quality/workflow/operations/'+ident+'/intent',proof)
            # A lost commit response must never replay a file write after another
            # actor has continued the circuit or changed the document.
            if latest['state']=='committed':
                self._atomic(folder/'receipt.json',json.dumps(latest['result']).encode())
                for name in ('after.office','before.office','journal.json'):(folder/name).unlink(missing_ok=True)
                return latest['result']
            current=digest(destination.read_bytes()) if destination.is_file() else None
            if current!=journal['after_digest']:
                if source and destination==source:
                    if current!=journal['before_digest']: raise FileConflict('Le fichier partagé a changé depuis la préparation de cette tentative. Aucun remplacement effectué.')
                    self._atomic(destination,after)
                else:
                    if destination.exists(): raise FileConflict('Un fichier différent existe à destination. Aucun remplacement effectué.')
                    # Source must not change while a revision/new filename is prepared.
                    if source and digest(source.read_bytes())!=journal['before_digest']: raise FileConflict('Le fichier source a changé depuis la préparation. Aucun remplacement effectué.')
                    self._create(destination,after)
            if digest(destination.read_bytes())!=journal['after_digest']: raise Error('La vérification du fichier créé a échoué.',409)
            result=self.api.request('/quality/workflow/operations/'+ident+'/commit',{'after_digest':journal['after_digest']})
            # Keep a small receipt; remove local document copies after a confirmed commit.
            self._atomic(folder/'receipt.json',json.dumps(result['result']).encode())
            staged.unlink(missing_ok=True); backup.unlink(missing_ok=True); record.unlink(missing_ok=True)
            return result['result']
        except Error: raise
        except (OSError,ValueError,KeyError,BadZipFile,ExpatError,ParseError) as error:
            raise Error('Impossible de terminer l’opération sur le fichier partagé. Enregistrez et fermez Word/Excel, vérifiez le dossier puis reprenez l’opération. '+str(error))

    def cancel(self,op):
        """Annule la tentative en préservant les modifications extérieures."""
        try:return self._cancel(op)
        except Error:raise
        except (OSError,ValueError,KeyError) as error:
            raise Error('Impossible de terminer l’annulation. Fermez Word/Excel puis reprenez cette opération. '+str(error))

    def _cancel(self,op):
        latest=self.api.request('/quality/workflow/operations/'+op['id']+'/cancel',{})
        if latest['state'] in ('committed','canceled'):return latest
        folder=self._journal(op['id']); record=folder/'journal.json'
        preserved=False; missing=False
        if not record.exists() and latest['after_digest']:
            destination=self.resolve(op['payload']['destination'])
            if destination.exists() and digest(destination.read_bytes())==latest['after_digest']:
                raise Error('L’annulation doit être terminée depuis le poste disposant du journal de reprise.',409)
        if record.exists():
            j=json.loads(record.read_text(encoding='utf-8')); destination=self.resolve(j['destination'])
            if j['destination']!=op['payload']['destination'] or j['source']!=op['payload']['source']:
                raise Error('Le journal local ne correspond pas à cette opération.',409)
            source=self.resolve(j['source']) if j['source'] else None
            in_place=source is not None and source==destination
            current=destination.read_bytes() if destination.is_file() else None
            current_hash=digest(current) if current is not None else None
            if current_hash==j['after_digest']:
                if in_place:
                    before=(folder/'before.office').read_bytes()
                    if digest(before)!=j['before_digest']:raise Error('La copie de reprise est endommagée. Le fichier partagé est conservé.',409)
                    self._atomic(destination,before)
                else: destination.unlink()
            elif (in_place and current_hash!=j['before_digest']) or (not in_place and destination.exists()):
                # The operation never owns these new bytes. Preserve the share,
                # keep the before/after journal and snapshot the observed file.
                preserved=True; missing=current is None
                if current is not None:self._atomic(folder/'current.office',current)
                self._atomic(folder/'cancellation.json',json.dumps(dict(operation_id=op['id'],
                    destination=j['destination'],source=j['source'],before_digest=j['before_digest'],
                    after_digest=j['after_digest'],observed_digest=current_hash,preserved_current=True,
                    file_missing=missing),ensure_ascii=False).encode('utf-8'))
        result=self.api.request('/quality/workflow/operations/'+op['id']+'/cancel',{'rollback_complete':True})
        # Do not remove evidence until the server confirms cancellation.
        if not preserved:
            for name in ('journal.json','after.office','before.office'): (folder/name).unlink(missing_ok=True)
        return dict(result,preserved_current=preserved,file_missing=missing,new_document=op['payload']['kind']=='create')
