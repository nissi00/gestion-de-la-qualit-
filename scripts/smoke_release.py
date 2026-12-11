"""Vérifie les exécutables construits et le démarrage natif sur Windows."""
from __future__ import annotations
import argparse
from contextlib import closing
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path


def run_checked(command, result):
    env = os.environ.copy()
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    process = subprocess.run([str(v) for v in command], timeout=100, env=env, capture_output=True)
    if not result.is_file():
        raise RuntimeError(f'Échec du contrôle exécutable ({process.returncode}) : {command[0]}')
    data = json.loads(result.read_text(encoding='utf-8'))
    if process.returncode or not data.get('ok'):
        raise RuntimeError(str(data))
    return data


def check_gui(executable, data_dir):
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    env = os.environ.copy()
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    process = subprocess.Popen([str(executable), '--demo', '--data-dir', str(data_dir)], env=env)
    windows = []
    @callback_type
    def observe(hwnd, _value):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid and user32.IsWindowVisible(hwnd):
            windows.append(hwnd)
        return True
    try:
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            user32.EnumWindows(observe, 0)
            if windows:
                break
            if process.poll() is not None:
                raise RuntimeError('Le client compilé s’est arrêté avant d’afficher sa fenêtre.')
            time.sleep(0.25)
        if not windows:
            raise RuntimeError('La fenêtre du client compilé est introuvable.')
        for hwnd in windows:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, uniquement au PID de ce test.
        if process.wait(timeout=30):
            raise RuntimeError('Le client compilé s’est fermé avec une erreur.')
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, type=Path)
    args = parser.parse_args()
    output = args.directory.resolve()
    manifest = json.loads((output / 'channel.json').read_text(encoding='utf-8'))
    version = manifest['version']
    if os.name != 'nt':
        raise RuntimeError('Ce contrôle des exécutables doit être lancé sur Windows.')
    with tempfile.TemporaryDirectory(prefix='techprocess-smoke-') as tmp:
        root = Path(tmp)
        initial = root / 'installation'
        with zipfile.ZipFile(output / f'TechProcess-Installation-{version}.zip') as archive:
            archive.extractall(initial)
        launcher = initial / 'TechProcessDemarrer.exe'
        result = root / 'launcher-check.json'
        assert run_checked([launcher, '--self-test', result], result)['launcher_protocol'] == 1
        publisher = initial / 'administration' / 'TechProcessPublication.exe'
        pub_result = root / 'publisher-check.json'
        run_checked([publisher, '--self-test', pub_result], pub_result)
        server_dir = root / 'server'
        with zipfile.ZipFile(output / f'TechProcess-Serveur-{version}.zip') as archive:
            archive.extractall(server_dir)
        server = server_dir / 'TechProcessServeur.exe'
        agent_result=root/'outlook-agent-check.json'
        assert run_checked([server_dir/'TechProcessOutlook.exe','--self-test',agent_result],agent_result)['version']==version
        server_data = root / 'server-mail-status-data'
        server_result = root / 'server-check.json'
        assert run_checked([server, '--check-installation', server_result, '--data-dir', server_data], server_result) == {
            'ok': True, 'version': version, 'data_schema': 1}
        env = os.environ.copy()
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        status = subprocess.run([str(server), '--mail-status', '--data-dir', str(server_data)],
                                timeout=100, env=env, capture_output=True)
        if status.returncode:
            raise RuntimeError('Le contrôle du mode mail du serveur compilé a échoué.')
        mail = json.loads(status.stdout)
        assert mail['mode'] == 'simulation' and mail['ready'] is True and not mail.get('error')
        assert not {'secret', 'secret_file', 'client_secret', 'access_token', 'refresh_token', 'password'} & mail.keys()
        assert not list(server_data.rglob('*.sqlite3')), 'Le contrôle mail ne doit pas créer de base de données.'
        cache = root / 'cache'
        first = root / 'first.json'
        command = [launcher, '--headless', '--install-only', '--feed', initial / 'updates', '--cache', cache]
        installed = run_checked([*command, '--result', first], first)
        assert installed['version'] == version and not installed['warning']
        second = root / 'second.json'
        again = run_checked([*command, '--result', second], second)
        assert again['directory'] == installed['directory'] and not again['warning']
        check_gui(Path(installed['directory']) / 'TechProcess.exe', root / 'demo-data')
        model_result=root/'modeling-check.json'
        model=run_checked([Path(installed['directory'])/'TechProcess.exe','--check-modeling',model_result],model_result)
        assert model['created_saved'] and model['reopened'] and model['network']['native_api_ok']
        assert model['network']['probe_connections_received']==0
        assert all(model['export_'+kind]>100 for kind in ('drawio','png','svg','pdf'))
        register_result=root/'register-check.json'
        register=run_checked([Path(installed['directory'])/'TechProcess.exe','--check-register',register_result],register_result)
        assert all(register[key] for key in ('imported','edited','reopened','pagination','native_mapping'))
        client_result=root/'client-lot-check.json'
        client=run_checked([Path(installed['directory'])/'TechProcess.exe','--check-client-lot',client_result],client_result)
        assert all(client[key] for key in ('document_name','required_fields','subspace_cards','client_pdf','copy_name','user_creation','global_registry','shared_read','exclusive_assignment','task_mail_options','task_mail_cadence','document_workflow','document_recovery','word_comments'))
        assert (root / 'demo-data' / 'tech_process.sqlite3').is_file()
        # La nouvelle commande destructive n'est testée que sur les copies fictives du smoke test.
        cleanup = subprocess.run([str(server), '--cleanup-legacy-documents', '--data-dir', str(root / 'demo-data')],
                                 timeout=100, env=env, capture_output=True)
        if cleanup.returncode:
            raise RuntimeError('Nettoyage compilé en échec : ' + cleanup.stderr.decode(errors='replace'))
        cleaned = json.loads(cleanup.stdout)
        assert cleaned['ok'] and cleaned['removed_records'] == 2 and cleaned['pending_files'] == 0
        with zipfile.ZipFile(cleaned['backup']) as saved:
            assert saved.testzip() is None
            assert 'tech_process.sqlite3' in saved.namelist()
            assert len([name for name in saved.namelist() if name.startswith('documents/')]) == 2
        import sqlite3
        with closing(sqlite3.connect(root / 'demo-data' / 'tech_process.sqlite3')) as database:
            assert database.execute('SELECT COUNT(*) FROM documents').fetchone()[0] == 0
            assert database.execute('SELECT COUNT(*) FROM tasks').fetchone()[0] == 10
    print('Exécutables vérifiés : client, serveur et mode mail, lanceur, publication Windows, GUI, nettoyage fictif, draw.io intégré, enregistrement/réouverture, exports drawio/PNG/SVG/PDF et filtrage réseau.')


if __name__ == '__main__':
    main()
