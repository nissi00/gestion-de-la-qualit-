"""Publication centralisée GitHub privé -> partage interne.

Le jeton de lecture GitHub reste dans le Gestionnaire d'informations
d'identification Windows du compte de publication, jamais dans le dépôt,
les paquets ou les postes des collaborateurs.
"""
from __future__ import annotations
import argparse
import ctypes
import getpass
import hashlib
import json
import logging
import os
import re
import ssl
import subprocess
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler

from updater_core import HTTPSOnlyRedirect, FileLock, UpdateError, atomic_json, read_json, sha256, validate_manifest, version_tuple, MAX_PACKAGE

DEFAULT_REPO = 'nissi00/gestion-de-la-qualit-'


def token_name(repo):
    return 'TechProcess/GitHub/' + repo


class CREDENTIALW(ctypes.Structure):
    _fields_ = [('Flags', wintypes.DWORD), ('Type', wintypes.DWORD), ('TargetName', wintypes.LPWSTR),
                ('Comment', wintypes.LPWSTR), ('LastWritten', wintypes.FILETIME),
                ('CredentialBlobSize', wintypes.DWORD), ('CredentialBlob', ctypes.POINTER(ctypes.c_ubyte)),
                ('Persist', wintypes.DWORD), ('AttributeCount', wintypes.DWORD),
                ('Attributes', ctypes.c_void_p), ('TargetAlias', wintypes.LPWSTR), ('UserName', wintypes.LPWSTR)]


def credential_api():
    if os.name != 'nt':
        raise UpdateError('Le stockage du jeton de publication nécessite Windows.')
    api = ctypes.WinDLL('advapi32', use_last_error=True)
    api.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    return api


def self_test(path):
    """Vérification du stockage Windows avec un jeton fictif, immédiatement supprimé."""
    repo = 'self-test/' + uuid.uuid4().hex
    value = 'dummy-' + uuid.uuid4().hex
    try:
        save_token(repo, value)
        # Le test ne doit pas lire une variable d'environnement de publication.
        original = os.environ.pop('TECHPROCESS_GITHUB_TOKEN', None)
        try:
            if load_token(repo) != value:
                raise UpdateError('Le stockage des informations d’identification ne répond pas correctement.')
        finally:
            if original is not None:
                os.environ['TECHPROCESS_GITHUB_TOKEN'] = original
        atomic_json(path, {'ok': True, 'credential_storage': 'WindowsCredentialManager'})
    finally:
        credential_api().CredDeleteW(token_name(repo), 1, 0)


def save_token(repo, token):
    if not token.strip() or len(token) > 2000:
        raise UpdateError('Jeton invalide.')
    api = credential_api()
    raw = token.encode('utf-8')
    buffer = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    item = CREDENTIALW()
    item.Type, item.Persist = 1, 2  # Generic ; persistant pour cet utilisateur sur cette machine.
    item.TargetName, item.UserName = token_name(repo), 'TechProcessPublisher'
    item.CredentialBlobSize, item.CredentialBlob = len(raw), buffer
    if not api.CredWriteW(ctypes.byref(item), 0):
        raise UpdateError('Impossible d’enregistrer le jeton dans Windows.')


def load_token(repo):
    if os.environ.get('TECHPROCESS_GITHUB_TOKEN'):
        return os.environ['TECHPROCESS_GITHUB_TOKEN']
    api = credential_api()
    pointer = ctypes.POINTER(CREDENTIALW)()
    if not api.CredReadW(token_name(repo), 1, 0, ctypes.byref(pointer)):
        raise UpdateError('Jeton de publication absent. Lancez --configure sous le compte de publication.')
    try:
        return ctypes.string_at(pointer.contents.CredentialBlob, pointer.contents.CredentialBlobSize).decode('utf-8')
    finally:
        api.CredFree(pointer)


class GitHubRedirect(HTTPSOnlyRedirect):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected:
            redirected.remove_header('Authorization')
        return redirected


class GitHub:
    def __init__(self, repo, token):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
            raise UpdateError('Nom de dépôt invalide.')
        self.repo, self.token = repo, token
        self.opener = build_opener(ProxyHandler({}), GitHubRedirect(), HTTPSHandler(context=ssl.create_default_context()))

    def open(self, path, binary=False):
        # Le jeton n'est envoyé qu'à api.github.com, puis supprimé sur redirection.
        url = 'https://api.github.com/repos/' + self.repo + '/' + path
        return self.opener.open(Request(url, headers={'Authorization': 'Bearer ' + self.token,
            'Accept': 'application/octet-stream' if binary else 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'TechProcessPublisher/1'}), timeout=60)

    def latest(self):
        with self.open('releases/latest') as stream:
            raw = stream.read(2 * 1024 * 1024)
        data = json.loads(raw)
        if data.get('draft') or data.get('prerelease'):
            raise UpdateError('La version GitHub n’est pas une publication stable.')
        return data

    def asset(self, item):
        asset_id = item.get('id')
        if isinstance(asset_id, bool) or not isinstance(asset_id, int) or asset_id <= 0:
            raise UpdateError('Identifiant de fichier GitHub invalide.')
        return self.open('releases/assets/' + str(asset_id), binary=True)


def mirror(github, directory):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(directory / '.publisher.lock'):
        release = github.latest()
        assets = {item['name']: item for item in release.get('assets', [])}
        if 'channel.json' not in assets:
            raise UpdateError('Cette release ne contient pas de flux de mise à jour.')
        with github.asset(assets['channel.json']) as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise UpdateError('Manifeste trop volumineux.')
        manifest = validate_manifest(json.loads(raw))
        if release.get('tag_name') != 'v' + manifest['version']:
            raise UpdateError('La release et le manifeste ne correspondent pas.')
        previous_path = directory / 'channel.json'
        if previous_path.is_file():
            previous = validate_manifest(read_json(previous_path))
            if version_tuple(previous['version']) > version_tuple(manifest['version']):
                raise UpdateError('Une ancienne release ne peut pas remplacer le flux courant.')
            if previous['version'] == manifest['version'] and previous['package']['sha256'] != manifest['package']['sha256']:
                raise UpdateError('Une version publiée doit rester immuable.')
        package = manifest['package']
        item = assets.get(package['file'])
        if not item or item.get('size') != package['size']:
            raise UpdateError('Le paquet de la release est absent ou incomplet.')
        destination = directory / package['file']
        if destination.exists() and sha256(destination) != package['sha256']:
            raise UpdateError('Un paquet existant a été altéré. Publication interrompue.')
        if not destination.exists():
            # Creer le fichier dans le partage pour heriter de ses ACL Windows.
            # Un TemporaryDirectory prive transmettrait ses restrictions au ZIP
            # lors du renommage et empecherait les collaborateurs de le lire.
            path = directory / ('.incoming-' + uuid.uuid4().hex + '.zip')
            try:
                count, checksum = 0, hashlib.sha256()
                with github.asset(item) as src, path.open('xb') as dst:
                    for chunk in iter(lambda: src.read(1024 * 1024), b''):
                        count += len(chunk)
                        if count > package['size'] or count > MAX_PACKAGE:
                            raise UpdateError('Téléchargement trop volumineux.')
                        checksum.update(chunk)
                        dst.write(chunk)
                if count != package['size'] or checksum.hexdigest() != package['sha256']:
                    raise UpdateError('Le paquet téléchargé est incomplet ou corrompu.')
                os.replace(path, destination)
            finally:
                path.unlink(missing_ok=True)
        # Le pointeur n'est publié qu'après le paquet intégralement vérifié.
        atomic_json(previous_path, manifest)
        return manifest['version']


def install_task(executable, config):
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        raise UpdateError('Utilisez TechProcessPublication.exe --install-task sur Windows.')
    # Script transmis sur stdin : aucune interpolation dans une commande shell.
    executable = str(Path(executable).resolve())
    config = str(Path(config).resolve())
    if '"' in executable or '"' in config:
        raise UpdateError('Chemin de configuration invalide.')
    def ps(value):
        return "'" + value.replace("'", "''") + "'"
    script = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name",
        "$action = New-ScheduledTaskAction -Execute " + ps(executable) + " -Argument " + ps('--config "' + config + '"'),
        "$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited",
        "$login = New-ScheduledTaskTrigger -AtLogOn -User $identity",
        "$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)",
        "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 12)",
        "Register-ScheduledTask -TaskName 'TechProcess-Publication' -Action $action -Trigger @($login,$repeat) -Principal $principal -Settings $settings -Description 'Récupère les versions Tech Process validées depuis le dépôt privé.' -Force | Out-Null",
    ])
    completed = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', '-'],
        input=script, text=True, capture_output=True, timeout=40)
    if completed.returncode:
        raise UpdateError('Windows n’a pas autorisé la création de la tâche. Demandez sa configuration à l’informatique. ' + completed.stderr.strip())


def main():
    root = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'TechProcess' / 'publication'
    parser = argparse.ArgumentParser(description='Tech Process — publication automatique interne')
    parser.add_argument('--config', type=Path, default=root / 'publisher.json')
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--install-task', action='store_true')
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--self-test', type=Path)
    args = parser.parse_args()
    if args.self_test:
        try:
            self_test(args.self_test)
            return 0
        except Exception as exc:
            atomic_json(args.self_test, {'ok': False, 'error': str(exc)})
            return 1
    root.mkdir(parents=True, exist_ok=True)
    from logging.handlers import RotatingFileHandler
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(root / 'publisher.log', maxBytes=1000000, backupCount=3, encoding='utf-8')])
    try:
        if args.configure:
            repo = input('Dépôt GitHub [nissi00/gestion-de-la-qualit-] : ').strip() or DEFAULT_REPO
            folder = input('Dossier de mises à jour du serveur commun : ').strip().strip('"')
            if not folder:
                raise UpdateError('Dossier obligatoire.')
            token = getpass.getpass('Jeton GitHub de lecture du dépôt (saisie masquée) : ')
            client = GitHub(repo, token)
            # Valider l'accès avant toute mémorisation du jeton.
            client.latest()
            save_token(repo, token)
            atomic_json(args.config, {'repo': repo, 'feed_directory': str(Path(folder).resolve())})
            print('Configuration enregistrée. Le jeton est conservé uniquement dans Windows.')
        config = read_json(args.config)
        if args.install_task:
            install_task(sys.executable, args.config)
            print('Vérification automatique installée : à la connexion et toutes les 15 minutes, pendant que ce compte est connecté.')
        while True:
            try:
                version = mirror(GitHub(config['repo'], load_token(config['repo'])), config['feed_directory'])
                logging.info('Version disponible dans le partage : %s', version)
                if sys.stdout:
                    print('Version prête dans le partage : ' + version)
            except Exception:
                logging.exception('Échec de publication ; le flux existant est conservé')
                if not args.watch:
                    raise
            if not args.watch:
                break
            time.sleep(900)
        return 0
    except Exception as exc:
        logging.exception('Publication interrompue')
        if sys.stderr:
            print('Publication interrompue : ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
