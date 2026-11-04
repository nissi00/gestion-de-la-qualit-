"""Agent de session Windows : Outlook classique, sans accès direct à SQLite."""
from __future__ import annotations
import argparse
import base64
import json
import logging
import os
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler
import ssl
from mailer import MailError, NoRedirect, email, load_config, worker_lock
from version import APP_VERSION


POWERSHELL = r'''
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$sending = $false
try {
    $job = [Console]::In.ReadToEnd() | ConvertFrom-Json
    if ($job.op -eq 'selftest') {
        @{state='checked';text=$job.text} | ConvertTo-Json -Compress
        exit 0
    }
    $outlook = New-Object -ComObject Outlook.Application
    $account = $outlook.Session.Accounts | Where-Object { $_.SmtpAddress -ieq $job.sender } | Select-Object -First 1
    if (!$account) { throw 'account_missing' }
    if ($outlook.Session.Offline) { throw 'outlook_offline' }
    if ($job.op -eq 'check') {
        @{state='checked'} | ConvertTo-Json -Compress
        exit 0
    }
    $mail = $outlook.CreateItem(0)
    $mail.SendUsingAccount = $account
    $mail.To = $job.recipient
    $mail.Subject = $job.subject
    $mail.Body = $job.body
    if (!$mail.Recipients.ResolveAll()) { throw 'recipient_unresolved' }
    $sending = $true
    $mail.Send()
    @{state='accepted'} | ConvertTo-Json -Compress
} catch {
    $state = if ($sending) {'uncertain'} else {'failed'}
    @{state=$state} | ConvertTo-Json -Compress
}
'''


def powershell(script, payload=None, timeout=45):
    if os.name != 'nt':
        raise ValueError('L’agent Outlook nécessite Windows et Outlook classique.')
    encoded=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-STA','-EncodedCommand',encoded],
                          input=None if payload is None else json.dumps(payload,ensure_ascii=False).encode('utf-8'),
                          capture_output=True,timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW)


class OutlookSender:
    def __init__(self, runner=powershell):
        self.runner=runner

    def send(self, job):
        try:
            result=self.runner(POWERSHELL,dict(job,op='send'))
        except subprocess.TimeoutExpired:
            raise MailError('Outlook ne répond pas : envoi incertain. Vérifiez ses fenêtres et les éléments envoyés.','uncertain') from None
        except OSError:
            raise MailError('Impossible de démarrer le programme d’accès à Outlook.') from None
        try:
            if result.returncode:
                raise ValueError
            state=json.loads(result.stdout.decode('utf-8-sig'))['state']
        except (ValueError,KeyError,UnicodeError,TypeError):
            raise MailError('Résultat Outlook illisible : vérification manuelle requise.','uncertain') from None
        if state!='accepted':
            raise MailError('Outlook n’a pas confirmé la prise en charge du mail.', 'failed' if state=='failed' else 'uncertain')

    def check(self, sender):
        try:
            result=self.runner(POWERSHELL,dict(op='check',sender=sender))
            if result.returncode or json.loads(result.stdout.decode('utf-8-sig')).get('state')!='checked':
                raise ValueError
        except (OSError,subprocess.TimeoutExpired,ValueError,UnicodeError):
            raise ValueError('Outlook ou son compte est indisponible ; les rappels restent en attente.') from None


class LocalBridge:
    def __init__(self, config, opener=None):
        self.config=config.validate()
        self.address=f'https://127.0.0.1:{config.agent_port}'
        self.opener=opener or build_opener(ProxyHandler({}),NoRedirect(),
                                         HTTPSHandler(context=ssl.create_default_context(cafile=config.agent_ca_file)))

    def request(self, path, data):
        request=Request(self.address+path,data=json.dumps(data).encode('utf-8'),
                        headers={'Content-Type':'application/json','Authorization':'Bearer '+self.config.secret})
        try:
            with self.opener.open(request,timeout=12) as response:
                result=json.load(response)
            if not isinstance(result,dict):raise ValueError
            return result
        except HTTPError as exc:
            raise ValueError(f'Connexion de l’agent refusée par le serveur (HTTP {exc.code}).') from None
        except (URLError,OSError,ValueError):
            raise ValueError('Serveur local indisponible ou certificat invalide.') from None


def save_receipt(path, data):
    temp=path.with_suffix('.tmp')
    try:
        with temp.open('w',encoding='utf-8') as stream:
            json.dump(data,stream)
            stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def valid_job(job, config, now=None):
    if not isinstance(job,dict) or type(job.get('id')) is not int or job['id']<1:
        raise ValueError('Réservation Outlook invalide.')
    if not isinstance(job.get('claim'),str) or len(job['claim'])<32:
        raise ValueError('Réservation Outlook invalide.')
    if job.get('mode')!=config.mode or job.get('sender','').casefold()!=config.sender.casefold():
        raise ValueError('La configuration Outlook a changé.')
    email(job.get('recipient',''))
    if config.mode=='test' and job['recipient'].casefold()!=config.test_recipient.casefold():
        raise ValueError('Destinataire différent de l’adresse de test.')
    if not isinstance(job.get('expires'),(int,float)) or not 0 < job['expires']-(time.time() if now is None else now) <= 90:
        raise ValueError('Réservation Outlook expirée ; aucun mail envoyé.')
    if any(not isinstance(job.get(k),str) or len(job[k])>20000 for k in ('subject','body')):
        raise ValueError('Contenu Outlook invalide.')


def cycle(config, receipt, bridge=None, sender=None):
    """Une preuve locale est écrite AVANT Send ; la reprise ne réexpédie jamais le mail."""
    if config.provider!='outlook' or config.mode not in ('test','live') or config.error:
        return 0
    bridge=bridge or LocalBridge(config)
    sender=sender or OutlookSender()
    if receipt.exists():
        previous=json.loads(receipt.read_text(encoding='utf-8'))
        if bridge.request('/outlook/result',previous).get('ok') is not True:
            raise ValueError('Le serveur n’a pas confirmé le résultat précédent.')
        receipt.unlink()
    sender.check(config.sender)  # Ne réserver aucun rappel si Outlook est hors connexion.
    count=0
    for _ in range(20):
        job=bridge.request('/outlook/claim',{}).get('job')
        if job is None:break
        # Le journal provisoire signifie : interruption possible, donc jamais de second Send.
        result=dict(id=job['id'],claim=job['claim'],state='uncertain')
        save_receipt(receipt,result)
        try:
            valid_job(job,config)
            sender.send(job)
            result['state']='accepted'
        except ValueError:
            result['state']='failed'
            logging.warning('Réservation ou destinataire Outlook invalide, mail non envoyé.')
        except MailError as exc:
            result['state']='uncertain' if exc.kind=='uncertain' else 'failed'
            logging.warning('%s',exc)
        except Exception:
            # Le résultat provisoire reste incertain sans exposer les données du message.
            logging.warning('Erreur de l’agent : résultat Outlook incertain.')
        save_receipt(receipt,result)
        if bridge.request('/outlook/result',result).get('ok') is not True:
            raise ValueError('Le serveur n’a pas confirmé le résultat Outlook.')
        receipt.unlink()
        count+=1
        if result['state']!='accepted':break
    return count


def install_task(executable, directory, prefix=()):
    if os.name!='nt':raise ValueError('Installation de la tâche Outlook réservée à Windows.')
    config=load_config(directory)
    if config.provider!='outlook' or config.mode not in ('test','live') or config.error:
        raise ValueError('Configurez d’abord --configure-outlook sous le compte Windows qui utilise Outlook.')
    executable=Path(executable).resolve()
    if not executable.is_file():raise ValueError('TechProcessOutlook.exe introuvable à côté du serveur.')
    def ps(value):return "'"+str(value).replace("'","''")+"'"
    user=subprocess.check_output(['whoami'],text=True).strip()
    arguments=subprocess.list2cmdline([*map(str,prefix),'--data-dir',str(Path(directory).resolve())])
    script=f'''$ErrorActionPreference='Stop'
$a=New-ScheduledTaskAction -Execute {ps(executable)} -Argument {ps(arguments)} -WorkingDirectory {ps(executable.parent)}
$p=New-ScheduledTaskPrincipal -UserId {ps(user)} -LogonType Interactive -RunLevel Limited
$t=New-ScheduledTaskTrigger -AtLogOn -User {ps(user)}
$s=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'TechProcess-Outlook' -Action $a -Principal $p -Trigger $t -Settings $s -Force | Out-Null
'''
    result=powershell(script)
    if result.returncode:raise ValueError('Création de la tâche Outlook refusée. Réessayez sous le même compte Windows avec les droits nécessaires.')
    print('Tâche TechProcess-Outlook installée à la connexion Windows.')
    print("Pour la démarrer maintenant : Start-ScheduledTask -TaskName 'TechProcess-Outlook'")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--check-outlook',action='store_true',help='Contrôler le compte Outlook sans envoyer')
    parser.add_argument('--self-test',type=Path,help='Contrôle technique sans Outlook ni envoi')
    parser.add_argument('--version',action='version',version=APP_VERSION)
    args=parser.parse_args()
    if args.self_test:
        # Exerce le transport Unicode réel sans instancier Outlook, même sur le runner Windows.
        r=powershell(POWERSHELL,dict(op='selftest',text='échéance vérifiée'))
        data=json.loads(r.stdout.decode('utf-8-sig'))
        args.self_test.write_text(json.dumps(dict(ok=r.returncode==0 and data.get('text')=='échéance vérifiée',version=APP_VERSION)),encoding='utf-8')
        return 0
    directory=args.data_dir or Path(os.environ.get('LOCALAPPDATA',Path.home()))/'TechProcess'/'serveur'
    private=directory/'mail-private'
    try:
        if os.name!='nt':raise ValueError('L’agent Outlook nécessite Windows.')
        config=load_config(directory)
        if config.provider!='outlook' or config.mode not in ('test','live') or config.error:
            raise ValueError('Configurez d’abord --configure-outlook sur le serveur.')
        logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(private/'outlook-agent.log',maxBytes=500000,backupCount=2,encoding='utf-8')])
        if args.check_outlook:
            result=powershell(POWERSHELL,dict(op='check',sender=config.sender))
            if result.returncode or json.loads(result.stdout.decode('utf-8-sig')).get('state')!='checked':
                raise ValueError('Compte Outlook non accessible dans cette session.')
            logging.info('Compte Outlook accessible. Aucun mail envoyé.')
            return 0
        with worker_lock(private,'outlook-agent.lock'):
            while True:
                try:cycle(load_config(directory),private/'outlook-receipt.json')
                except (ValueError,OSError):logging.warning('Traitement Outlook suspendu. Vérifiez le serveur local, le certificat et la configuration.')
                if args.once:break
                threading.Event().wait(60)
        return 0
    except (ValueError,OSError):
        logging.error('Agent Outlook arrêté : configuration ou session indisponible.')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
