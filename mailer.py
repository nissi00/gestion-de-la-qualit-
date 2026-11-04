"""Envoi Microsoft Graph et paramètres privés du serveur, sans dépendance Outlook."""
from __future__ import annotations
import ctypes
import getpass
import json
import os
import re
import secrets
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler


class MailError(Exception):
    def __init__(self, message, kind='failed', delay=300):
        super().__init__(message)
        self.kind, self.delay = kind, delay


def email(value):
    value = str(value).strip()
    if len(value) > 254 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}", value):
        raise ValueError('Une adresse mail valide est requise.')
    return value


@dataclass
class MailConfig:
    mode: str = 'simulation'
    tenant: str = ''
    client: str = ''
    sender: str = ''
    test_recipient: str = ''
    hour: int = 8
    secret: str = field(default='', repr=False)
    secret_file: str = ''
    error: str = ''
    provider: str = 'graph'
    agent_port: int = 8765
    agent_ca_file: str = ''

    def validate(self):
        if any(not isinstance(getattr(self, name), str) for name in
               ('mode', 'tenant', 'client', 'sender', 'test_recipient', 'secret', 'secret_file', 'error', 'provider', 'agent_ca_file')):
            raise ValueError('Les paramètres Microsoft 365 doivent être du texte.')
        if self.mode not in ('simulation', 'test', 'live'):
            raise ValueError('Mode attendu : simulation, test ou live.')
        if self.provider not in ('graph', 'outlook') or type(self.agent_port) is not int or not 1 <= self.agent_port <= 65535:
            raise ValueError('Fournisseur mail ou port de l’agent invalide.')
        if type(self.hour) is not int or not 0 <= self.hour <= 23:
            raise ValueError('L’heure des rappels doit être comprise entre 0 et 23.')
        if self.mode != 'simulation':
            if self.provider == 'graph':
                uuid.UUID(self.tenant); uuid.UUID(self.client)
            self.sender = email(self.sender)
            if not self.secret:
                raise ValueError('Le secret de connexion mail est absent.')
            if self.provider=='outlook' and len(self.secret)<32:
                raise ValueError('La clé locale de l’agent Outlook est invalide.')
            if self.mode == 'test':
                self.test_recipient = email(self.test_recipient)
        return self

    def public(self):
        return dict(mode=self.mode, sender=self.sender, test_recipient=self.test_recipient,
                    ready=not self.error, error=self.error, hour=self.hour, provider=self.provider)


def crypt_secret(raw, decrypt=False):
    """DPAPI machine : compatible avec la tâche S4U, accès borné par la DACL."""
    if os.name != 'nt':
        raise ValueError('La configuration des secrets est réservée au serveur Windows.')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    source, target = Blob(len(raw), buffer), Blob()
    if decrypt:
        fn = api.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        fn = api.CryptProtectData
        fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(source), 'Tech Process Microsoft 365', None, None, None, 5, ctypes.byref(target))
    if not ok:
        raise ValueError('La protection Windows du secret a échoué.')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


def private_directory(root):
    """Restreindre le dossier avant d’écrire le moindre secret ou paramètre."""
    root = Path(root) / 'mail-private'
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != 'nt':
        raise ValueError('Configurez les mails sur le serveur Windows.')
    # CSV Windows localisé : la valeur du SID reste indépendante de la langue.
    import csv
    sid = list(csv.reader(subprocess.check_output(['whoami', '/user', '/fo', 'csv', '/nh'], text=True).splitlines()))[0][1]
    if not re.fullmatch(r'S-1-[0-9-]+', sid):
        raise ValueError('Impossible de déterminer le compte Windows du serveur.')
    from ctypes import wintypes
    api = ctypes.WinDLL('advapi32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    api.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                                                        ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    api.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    descriptor = ctypes.c_void_p()
    if not api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f'D:P(A;OICI;FA;;;{sid})(A;OICI;FA;;;SY)', 1, ctypes.byref(descriptor), None):
        raise ValueError('Impossible de protéger les paramètres mail Windows.')
    try:
        if not api.SetFileSecurityW(str(root), 0x80000004, descriptor):
            raise ValueError('Impossible de protéger les paramètres mail Windows.')
    finally:
        kernel.LocalFree(descriptor)
    return root


def load_config(directory):
    root = Path(directory) / 'mail-private'
    config = root / 'mail-config.json'
    if not config.exists():
        return MailConfig()
    try:
        data = json.loads(config.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Configuration JSON invalide.')
        # Le secret n’est jamais accepté dans le JSON ni dans un partage.
        data.pop('secret', None)
        result = MailConfig(**data)
        if result.mode != 'simulation':
            if not re.fullmatch(r'mail-secret-[0-9a-f]{32}\.bin', result.secret_file):
                raise ValueError('Fichier de secret invalide.')
            result.secret = crypt_secret((root / result.secret_file).read_bytes(), decrypt=True).decode('utf-8')
        return result.validate()
    except (OSError, ValueError, TypeError, UnicodeError):
        return MailConfig(mode='error', error='Configuration mail indisponible ou invalide. Relancez --configure-mail sur le serveur.')


def worker_lock(directory, filename='mail-worker.lock'):
    """Un seul serveur ou configurateur à la fois, y compris entre processus."""
    guard = (Path(directory) / filename).open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            guard.seek(0, 2)
            if not guard.tell():
                guard.write(b'0'); guard.flush()
            guard.seek(0)
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        guard.close()
        raise ValueError('Arrêtez le serveur Tech Process avant de configurer les mails ; ce dossier est déjà utilisé.') from None
    return guard


def configure(directory, outlook=False):
    with worker_lock(directory):
        return _configure(directory, outlook)


def _configure(directory, outlook=False):
    """Configuration uniquement locale ; aucune requête Microsoft ni envoi implicite."""
    print('Configuration Outlook classique' if outlook else 'Configuration Microsoft 365')
    print('Redémarrez ensuite TechProcess-Serveur.')
    mode = input('Mode [simulation / test / live] : ').strip() or ('test' if outlook else 'simulation')
    config = MailConfig(mode=mode, provider='outlook' if outlook else 'graph')
    if mode != 'simulation':
        if not outlook:
            config.tenant = input('ID du locataire Microsoft (tenant GUID) : ').strip()
            config.client = input('ID de l’application Microsoft (client GUID) : ').strip()
        config.sender = input('Adresse de votre boîte professionnelle : ').strip()
        if mode == 'test':
            config.test_recipient = input('Destinataire unique de TOUS les rappels de test : ').strip()
        config.hour = int(input('Heure locale des rappels [8] : ').strip() or '8')
        if outlook:
            config.agent_port = int(input('Port HTTPS du serveur local [8765] : ').strip() or '8765')
            default_ca = str(Path(directory).resolve().parent / 'certificats' / 'autorite.crt')
            config.agent_ca_file = input(f'Certificat de l’autorité [{default_ca}] : ').strip() or default_ca
            if not Path(config.agent_ca_file).is_file():
                raise ValueError('Certificat de l’autorité introuvable.')
            config.secret = secrets.token_urlsafe(32)
        else:
            config.secret = getpass.getpass('Secret de l’application Microsoft (saisie masquée, jamais votre mot de passe Outlook) : ')
        config.validate()
        if mode == 'live' and input('Les responsables recevront des mails. Tapez ACTIVER pour confirmer : ').strip() != 'ACTIVER':
            raise ValueError('Activation annulée ; configuration précédente conservée.')
    else:
        config.validate()
    root = private_directory(directory)
    # Fichiers versionnés par identifiant pour ne jamais associer un ancien JSON à un nouveau secret.
    # L’administrateur arrête le service avant cette commande (guide d’installation).
    if config.secret:
        secret = crypt_secret(config.secret.encode('utf-8'))
        config.secret_file = 'mail-secret-' + uuid.uuid4().hex + '.bin'
        with (root / config.secret_file).open('xb') as stream:
            stream.write(secret)
    public = {k: v for k, v in vars(config).items() if k not in ('secret', 'error')}
    temp = root / ('config-' + uuid.uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, root / 'mail-config.json')
    finally:
        temp.unlink(missing_ok=True)
    print('Configuration enregistrée localement. Aucun mail envoyé.')
    return config


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GraphMailer:
    def __init__(self, config, opener=None):
        self.config = config.validate()
        self.opener = opener or build_opener(HTTPSHandler(), NoRedirect())
        self.token, self.expires = '', 0

    def access_token(self):
        if self.token and time.monotonic() < self.expires:
            return self.token
        c = self.config
        request = Request(f'https://login.microsoftonline.com/{c.tenant}/oauth2/v2.0/token',
                          data=urlencode(dict(client_id=c.client, client_secret=c.secret,
                                              scope='https://graph.microsoft.com/.default', grant_type='client_credentials')).encode(),
                          headers={'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            with self.opener.open(request, timeout=10) as response:
                payload = json.load(response)
            token = payload['access_token']
            if not isinstance(token, str) or not token:
                raise ValueError
            lifetime = max(0, min(86400, int(payload.get('expires_in', 3600))) - 60)
        except HTTPError as exc:
            kind = 'retry' if exc.code in (429, 500, 502, 503, 504) else 'failed'
            raise MailError(f'Authentification Microsoft refusée (HTTP {exc.code}). Vérifiez l’application et son secret.', kind) from None
        except (URLError, OSError, ValueError, KeyError, TypeError):
            raise MailError('Connexion à Microsoft impossible avant envoi. Nouvelle tentative différée.', 'retry') from None
        self.token, self.expires = token, time.monotonic() + lifetime
        return token

    def send(self, recipient, subject, body):
        c = self.config
        if c.mode not in ('test', 'live'):
            raise MailError('Envoi interdit : mode simulation.')
        recipient = email(recipient)
        if c.mode == 'test' and recipient.casefold() != c.test_recipient.casefold():
            raise MailError('Le destinataire ne correspond pas au mode test.')
        token = self.access_token()  # Une erreur ici garantit qu’aucun mail n’a été soumis.
        payload = dict(message=dict(subject=subject, body=dict(contentType='Text', content=body),
                                   toRecipients=[dict(emailAddress=dict(address=recipient))]), saveToSentItems=True)
        request = Request(f'https://graph.microsoft.com/v1.0/users/{quote(c.sender, safe="")}/sendMail',
                          data=json.dumps(payload).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
        try:
            with self.opener.open(request, timeout=10) as response:
                if response.status != 202:
                    raise MailError('Réponse Microsoft inattendue : résultat de l’envoi incertain.', 'uncertain')
        except HTTPError as exc:
            if exc.code == 401:
                self.token, self.expires = '', 0
                raise MailError('Jeton Microsoft refusé. Nouvelle authentification différée.', 'retry') from None
            if exc.code == 429:
                try: delay = max(60, min(86400, int(exc.headers.get('Retry-After', '300'))))
                except (ValueError, TypeError): delay = 300
                raise MailError('Microsoft limite le débit. Nouvelle tentative différée.', 'retry', delay) from None
            if exc.code >= 500 or exc.code == 408:
                raise MailError(f'Réponse Microsoft HTTP {exc.code} : envoi incertain, vérification manuelle requise.', 'uncertain') from None
            raise MailError(f'Envoi refusé par Microsoft (HTTP {exc.code}). Vérifiez la boîte et ses autorisations.', 'failed') from None
        except (URLError, OSError):
            # Le serveur a pu accepter le POST avant la coupure : ne pas le répéter aveuglément.
            raise MailError('Connexion interrompue pendant l’envoi : résultat incertain. Vérifiez les éléments envoyés.', 'uncertain') from None


def send_test(config):
    if config.provider == 'outlook':
        raise ValueError('Pour Outlook, utilisez le mode test et lancez TechProcessOutlook.exe (voir MAIL_OUTLOOK.md).')
    if config.mode not in ('test', 'live') or config.error:
        raise ValueError('Configurez d’abord le mode test ou live.')
    recipient = config.test_recipient if config.mode == 'test' else config.sender
    if input(f'Envoyer un mail de contrôle à {recipient} ? Tapez ENVOYER : ').strip() != 'ENVOYER':
        raise ValueError('Envoi annulé.')
    GraphMailer(config).send(recipient, '[Tech Process] Test de connexion Microsoft 365',
                             'La connexion mail de Tech Process fonctionne. Ceci est un test demandé depuis le serveur.')
    print('Mail de contrôle accepté par Microsoft. Vérifiez sa réception et les éléments envoyés.')
