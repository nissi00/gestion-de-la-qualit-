"""Installation atomique depuis une source interne de confiance.

La confiance repose sur HTTPS ou les droits du partage : seuls les responsables
de publication doivent pouvoir modifier le flux. Les SHA-256 vérifient les octets,
ils ne remplacent pas une signature d'éditeur ni les permissions de publication.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener

FORMAT = 1
LAUNCHER_PROTOCOL = 1
DATA_SCHEMA = 1
MAX_PACKAGE = 700 * 1024 * 1024
MAX_UNPACKED = 2 * 1024 * 1024 * 1024
MAX_FILES = 20000
APP = 'tech-process'


class UpdateError(Exception):
    pass


class AlreadyRunning(UpdateError):
    pass


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', value):
        raise UpdateError('Numéro de version invalide.')
    values = tuple(map(int, value.split('.')))
    if any(n > 2**31 - 1 for n in values):
        raise UpdateError('Numéro de version hors limites.')
    return values


def sha256(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.' + path.name + '-' + uuid.uuid4().hex)
    try:
        with tmp.open('w', encoding='utf-8', newline='\n') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    path = Path(path)
    if path.stat().st_size > 65536:
        raise UpdateError('Fichier de configuration trop volumineux.')
    with path.open(encoding='utf-8') as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise UpdateError('Configuration JSON invalide.')
    return value


class FileLock:
    """Verrou détenu jusqu'à la fermeture de l'application enfant."""
    def __init__(self, path):
        self.path, self.stream = Path(path), None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open('a+b')
        self.stream.seek(0, 2)
        if self.stream.tell() == 0:
            self.stream.write(b'0')
            self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            self.stream = None
            raise AlreadyRunning('Tech Process est déjà ouvert pour cet utilisateur. Fermez-le avant de le relancer.')
        return self

    def __exit__(self, *_args):
        if self.stream:
            try:
                self.stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
            finally:
                self.stream.close()


class HTTPSOnlyRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise UpdateError('Une redirection non HTTPS a été refusée.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Feed:
    def __init__(self, source, ca_file=None):
        if not isinstance(source, str) or not source.strip():
            raise UpdateError('Choisissez le dossier de mises à jour fourni par l’informatique.')
        self.source = source.strip()
        parsed = urlsplit(self.source)
        self.remote = parsed.scheme.lower() == 'https'
        if '://' in self.source and not self.remote:
            raise UpdateError('La source réseau doit utiliser HTTPS ou un dossier partagé Windows.')
        if self.remote:
            if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise UpdateError('Utilisez une adresse de dossier HTTPS sans identifiant ni paramètres.')
            self.base = self.source.rstrip('/') + '/'
            self.opener = build_opener(ProxyHandler({}), HTTPSOnlyRedirect(),
                HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))
        else:
            self.directory = Path(self.source).expanduser().resolve()

    def open(self, name):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,179}', name) or '..' in name:
            raise UpdateError('Nom de paquet invalide.')
        if self.remote:
            return self.opener.open(Request(urljoin(self.base, name), headers={'User-Agent': 'TechProcessLauncher/1'}), timeout=20)
        path = (self.directory / name).resolve()
        if path.parent != self.directory:
            raise UpdateError('Le paquet sort du dossier autorisé.')
        return path.open('rb')

    def manifest(self):
        with self.open('channel.json') as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise UpdateError('Le manifeste dépasse la taille autorisée.')
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise UpdateError('Le manifeste de mise à jour est illisible.')
        return validate_manifest(data)


def validate_manifest(data):
    if not isinstance(data, dict) or type(data.get('format')) is not int or data.get('format') != FORMAT or data.get('app') != APP:
        raise UpdateError('Ce flux n’est pas un flux Tech Process compatible.')
    version_tuple(data.get('version'))
    if type(data.get('launcher_protocol')) is not int or data.get('launcher_protocol') != LAUNCHER_PROTOCOL:
        raise UpdateError('Cette version demande un nouveau lanceur. Contactez l’informatique.')
    if type(data.get('data_schema')) is not int or data.get('data_schema') != DATA_SCHEMA:
        raise UpdateError('Cette version demande une migration de données. Publication automatique bloquée.')
    package = data.get('package')
    if not isinstance(package, dict) or not re.fullmatch(r'TechProcess-client-[0-9]+\.[0-9]+\.[0-9]+\.zip', str(package.get('file', ''))):
        raise UpdateError('Nom de paquet invalide.')
    size = package.get('size')
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_PACKAGE:
        raise UpdateError('Taille de paquet invalide.')
    for value in [package.get('sha256'), data.get('entry_sha256')]:
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
            raise UpdateError('Empreinte de vérification invalide.')
    if package['file'] != 'TechProcess-client-' + data['version'] + '.zip':
        raise UpdateError('Le paquet ne correspond pas à sa version.')
    return data


def safe_extract(archive, target):
    """Extraction sans liens, noms Windows réservés, traversée ou doublons."""
    target = Path(target).resolve()
    seen, total = set(), 0
    reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {f'{prefix}{i}' for prefix in ('COM', 'LPT') for i in range(1, 10)}
    with zipfile.ZipFile(archive) as source:
        infos = source.infolist()
        if len(infos) > MAX_FILES:
            raise UpdateError('Le paquet contient trop de fichiers.')
        for info in infos:
            if info.orig_filename != info.filename:
                raise UpdateError('Nom de fichier normalisé interdit dans le paquet.')
            name = info.filename.rstrip('/')
            parts = PurePosixPath(name).parts
            if not parts or '\\' in name or any(ch in name for ch in ':<>"|?*') or any(ord(ch) < 32 for ch in name) or name.startswith('/') or any(p in ('.', '..') or p.rstrip(' .') != p or p.split('.')[0].upper() in reserved for p in parts):
                raise UpdateError('Chemin interdit dans le paquet.')
            if PurePosixPath(name).as_posix() != name:
                raise UpdateError('Chemin non canonique dans le paquet.')
            key = name.casefold()
            if key in seen:
                raise UpdateError('Le paquet contient des chemins en double.')
            seen.add(key)
            kind = (info.external_attr >> 16) & 0o170000
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise UpdateError('Liens et fichiers spéciaux interdits dans le paquet.')
            total += info.file_size
            if total > MAX_UNPACKED:
                raise UpdateError('Le paquet décompressé est trop volumineux.')
            destination = (target / name).resolve()
            if not destination.is_relative_to(target):
                raise UpdateError('Chemin sortant du dossier d’installation.')
            if info.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with source.open(info) as src, destination.open('xb') as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b''):
                    written += len(chunk)
                    if written > info.file_size:
                        raise UpdateError('Taille extraite invalide.')
                    dst.write(chunk)
            if written != info.file_size:
                raise UpdateError('Fichier incomplet dans le paquet.')
    if not (target / 'TechProcess.exe').is_file():
        raise UpdateError('Le paquet ne contient pas TechProcess.exe.')


def check_executable(directory, manifest):
    with tempfile.TemporaryDirectory(prefix='techprocess-check-') as tmp:
        result = Path(tmp) / 'result.json'
        options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
        environment = os.environ.copy()
        environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        completed = subprocess.run([str(Path(directory) / 'TechProcess.exe'), '--check-installation', str(result)],
            cwd=directory, timeout=60, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        if completed.returncode != 0 or not result.is_file():
            raise UpdateError('Le contrôle de démarrage de la nouvelle version a échoué.')
        data = read_json(result)
        if data != {'ok': True, 'version': manifest['version'], 'data_schema': DATA_SCHEMA}:
            raise UpdateError('Le programme ne correspond pas à la version annoncée.')


class Installer:
    def __init__(self, cache, validator=check_executable, status=lambda _message: None):
        self.cache = Path(cache).resolve()
        self.versions = self.cache / 'versions'
        self.versions.mkdir(parents=True, exist_ok=True)
        self.state_path = self.cache / 'launcher' / 'state.json'
        self.validator, self.status = validator, status

    def state(self):
        try:
            return read_json(self.state_path)
        except (OSError, ValueError, UpdateError):
            return {}

    def usable(self, record):
        try:
            version_tuple(record['version'])
            if not re.fullmatch(r'[0-9a-f]{64}', record['sha256']):
                return None
            directory = self.versions / (record['version'] + '-' + record['sha256'][:16])
            executable = directory / 'TechProcess.exe'
            if executable.is_file() and sha256(executable) == record['entry_sha256']:
                return directory
        except (KeyError, TypeError, OSError, UpdateError):
            pass
        return None

    def prepare(self, feed):
        state = self.state()
        old = state.get('current')
        old_path = self.usable(old)
        if not old_path and self.usable(state.get('previous')):
            old = state['previous']
            old_path = self.usable(old)
        try:
            manifest = feed.manifest()
            if manifest['package']['sha256'] == state.get('rejected_sha256'):
                raise UpdateError('Cette version a déjà échoué au démarrage. La version précédente est conservée.')
            if old_path:
                comparison = version_tuple(manifest['version']) <= version_tuple(old['version'])
                if manifest['version'] == old['version'] and manifest['package']['sha256'] != old['sha256']:
                    raise UpdateError('Une version déjà publiée a été remplacée : mise à jour refusée.')
                if comparison:
                    return old_path, ''
            self.status('Téléchargement de la version ' + manifest['version'] + '…')
            with tempfile.TemporaryDirectory(prefix='.install-', dir=self.cache) as tmp:
                tmp = Path(tmp)
                archive = tmp / 'package.zip'
                package = manifest['package']
                count, result = 0, hashlib.sha256()
                with feed.open(package['file']) as src, archive.open('xb') as dst:
                    for chunk in iter(lambda: src.read(1024 * 1024), b''):
                        count += len(chunk)
                        if count > package['size']:
                            raise UpdateError('Le téléchargement dépasse la taille annoncée.')
                        result.update(chunk)
                        dst.write(chunk)
                if count != package['size'] or result.hexdigest() != package['sha256']:
                    raise UpdateError('Paquet incomplet ou empreinte SHA-256 incorrecte.')
                self.status('Vérification de la nouvelle version…')
                stage = tmp / 'app'
                stage.mkdir()
                safe_extract(archive, stage)
                if sha256(stage / 'TechProcess.exe') != manifest['entry_sha256']:
                    raise UpdateError('Empreinte du programme incorrecte.')
                self.validator(stage, manifest)
                record = {'version': manifest['version'], 'sha256': package['sha256'], 'entry_sha256': manifest['entry_sha256']}
                destination = self.versions / (record['version'] + '-' + record['sha256'][:16])
                if destination.exists():
                    quarantine = destination.with_name(destination.name + '-incomplete-' + uuid.uuid4().hex)
                    os.replace(destination, quarantine)
                os.replace(stage, destination)
                atomic_json(self.state_path, {'current': record, 'previous': old if old_path else state.get('previous')})
                return destination, ''
        except Exception as exc:
            # Une panne de flux ou une archive invalide ne détruit jamais la version saine.
            if old_path:
                return old_path, 'Mise à jour non appliquée. La dernière version utilisable est conservée.\n' + str(exc)
            raise UpdateError('La première installation a échoué : ' + str(exc)) from exc

    def previous(self):
        state = self.state()
        previous = state.get('previous')
        directory = self.usable(previous)
        if not directory:
            raise UpdateError('Aucune version précédente utilisable.')
        return directory

    def rollback(self):
        state = self.state()
        if not self.usable(state.get('previous')):
            raise UpdateError('Retour arrière impossible.')
        atomic_json(self.state_path, {'current': state['previous'], 'previous': state.get('current'),
            'rejected_sha256': (state.get('current') or {}).get('sha256')})
        return self.usable(state['previous'])
