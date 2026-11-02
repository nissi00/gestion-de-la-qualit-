"""Point d'entrée stable pour Toolhub. Pas d'identifiant GitHub sur les postes."""
from __future__ import annotations
import argparse
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from updater_core import AlreadyRunning, Feed, FileLock, Installer, UpdateError, atomic_json, read_json


def default_cache():
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local' / 'share')) / 'TechProcess'


def base_directory():
    return Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent


def load_config(args, cache, base):
    config = {}
    common = base / 'techprocess-launcher.json'
    local = cache / 'launcher' / 'config.json'
    if common.is_file():
        config = read_json(common)
        if 'locked' in config and type(config['locked']) is not bool:
            raise UpdateError('Le paramètre locked doit être un booléen.')
        for field in ('feed', 'server', 'ca_file'):
            if config.get(field) is not None and not isinstance(config[field], str):
                raise UpdateError('Configuration de lancement invalide : ' + field)
        if config.get('feed') and '://' not in config['feed'] and not Path(config['feed']).is_absolute():
            config['feed'] = str((base / config['feed']).resolve())
        if config.get('ca_file') and not Path(config['ca_file']).is_absolute():
            config['ca_file'] = str((base / config['ca_file']).resolve())
    if local.is_file() and not config.get('locked', False):
        config.update(read_json(local))
    for field in ('feed', 'server', 'ca_file'):
        value = getattr(args, field, None)
        if value:
            config[field] = value
    if not config.get('feed') and (base / 'updates' / 'channel.json').is_file():
        config['feed'] = str(base / 'updates')
    for field in ('feed', 'server', 'ca_file'):
        if config.get(field) is not None and not isinstance(config[field], str):
            raise UpdateError('Configuration de lancement invalide : ' + field)
    if config.get('server') and not config['server'].startswith('https://'):
        raise UpdateError('Le service partagé doit utiliser une adresse HTTPS.')
    return config


def child_arguments(config):
    if config.get('server'):
        values = ['--server', config['server']]
        if config.get('ca_file'):
            values += ['--ca-file', config['ca_file']]
        return values
    return ['--demo']


def start_application(installer, directory, config, previous=False, started=lambda: None):
    """Le lanceur attend la fermeture pour empêcher un second démarrage concurrent."""
    environment = os.environ.copy()
    environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    begin = time.monotonic()
    process = subprocess.Popen([str(directory / 'TechProcess.exe'), *child_arguments(config)],
        cwd=directory, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started()
    code = process.wait()
    if code and code not in (75, 78) and time.monotonic() - begin < 10 and not previous:
        logging.error('Échec de démarrage de la version courante, code %s', code)
        directory = installer.rollback()
        return start_application(installer, directory, config, previous=True, started=started)
    return code


def headless(args, config, cache):
    with FileLock(cache / 'launcher' / 'instance.lock'):
        installer = Installer(cache)
        directory, warning = installer.prepare(Feed(config['feed'], config.get('ca_file')))
        result = {'ok': True, 'directory': str(directory), 'warning': warning,
                  'version': directory.name.split('-', 1)[0]}
        if args.result:
            atomic_json(args.result, result)
        if not args.install_only:
            return start_application(installer, directory, config)
        return 0


def gui(args, config, cache):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    root.title('Tech Process — Démarrage')
    root.geometry('600x360')
    root.resizable(False, False)
    root.configure(background='#f4f7fa')
    events = queue.Queue()
    status = tk.StringVar(value='Vérification des mises à jour…')
    source = tk.StringVar(value=config.get('feed', ''))
    tk.Label(root, text='Tech Process', bg='#f4f7fa', fg='#004d79', font=('Segoe UI', 21, 'bold')).pack(anchor='w', padx=25, pady=(24, 5))
    tk.Label(root, text='L’application se met à jour avant de s’ouvrir.', bg='#f4f7fa', fg='#587486', font=('Segoe UI', 10)).pack(anchor='w', padx=25)
    tk.Label(root, textvariable=status, bg='#f4f7fa', fg='#006a7b', wraplength=540, justify='left', font=('Segoe UI', 10)).pack(anchor='w', padx=25, pady=20)
    progress = ttk.Progressbar(root, mode='indeterminate')
    progress.pack(fill='x', padx=25)
    form = tk.Frame(root, bg='#f4f7fa')
    form.pack(fill='x', padx=25, pady=(18, 8))
    tk.Label(form, text='Dossier de mises à jour ou adresse HTTPS :', bg='#f4f7fa', fg='#35576b').pack(anchor='w')
    row = tk.Frame(form, bg='#f4f7fa')
    row.pack(fill='x', pady=6)
    entry = ttk.Entry(row, textvariable=source)
    entry.pack(side='left', fill='x', expand=True)
    def browse():
        chosen = filedialog.askdirectory(title='Choisir le dossier contenant channel.json')
        if chosen:
            source.set(chosen)
    choose = ttk.Button(row, text='Parcourir…', command=browse)
    choose.pack(side='left', padx=(8, 0))
    actions = tk.Frame(root, bg='#f4f7fa')
    actions.pack(fill='x', padx=25, pady=8)
    busy = {'value': False}

    def work(current_config):
        try:
            with FileLock(cache / 'launcher' / 'instance.lock'):
                installer = Installer(cache, status=lambda text: events.put(('status', text)))
                if args.previous:
                    directory, warning = installer.previous(), ''
                else:
                    directory, warning = installer.prepare(Feed(current_config['feed'], current_config.get('ca_file')))
                if warning:
                    logging.warning('%s', warning)
                    events.put(('warning', warning))
                events.put(('status', 'Ouverture de Tech Process…'))
                code = start_application(installer, directory, current_config, args.previous,
                    started=lambda: events.put(('started', None)))
                events.put(('finished', code))
        except Exception as exc:
            logging.exception('Le lancement a échoué')
            events.put(('error', str(exc)))

    def begin(save=False):
        if busy['value']:
            return
        try:
            config['feed'] = source.get().strip()
            Feed(config['feed'], config.get('ca_file'))
            if save:
                if config.get('locked'):
                    raise UpdateError('Cette configuration est gérée par l’informatique.')
                atomic_json(cache / 'launcher' / 'config.json', {k: config[k] for k in ('feed', 'server', 'ca_file') if config.get(k)})
        except Exception as exc:
            messagebox.showerror('Configuration', str(exc))
            return
        busy['value'] = True
        launch.configure(state='disabled')
        entry.configure(state='disabled')
        choose.configure(state='disabled')
        progress.start(12)
        threading.Thread(target=work, args=(dict(config),), daemon=True).start()

    launch = ttk.Button(actions, text='Ouvrir' if config.get('locked') else 'Enregistrer et ouvrir', command=lambda: begin(save=not config.get('locked', False)))
    launch.pack(side='right')
    ttk.Button(actions, text='Fermer', command=lambda: close()).pack(side='right', padx=8)
    # Fermer pendant l'installation attend la fin du traitement : pas de processus
    # abandonné ou de verrou libéré alors que l'application continue à tourner.
    def close():
        if busy['value']:
            messagebox.showinfo('Tech Process', 'Fermez la fenêtre de Tech Process pour terminer la session.')
        else:
            root.destroy()
    root.protocol('WM_DELETE_WINDOW', close)

    def poll():
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == 'status':
                    status.set(value)
                elif kind == 'warning':
                    messagebox.showwarning('Dernière version conservée', value)
                elif kind == 'started':
                    root.withdraw()
                elif kind == 'finished':
                    if value:
                        root.deiconify()
                        messagebox.showerror('Tech Process', 'L’application s’est arrêtée avec une erreur. Consultez le journal ou contactez l’informatique.')
                    root.destroy()
                    return
                elif kind == 'error':
                    root.deiconify()
                    busy['value'] = False
                    progress.stop()
                    launch.configure(state='normal')
                    if not config.get('locked'):
                        entry.configure(state='normal')
                        choose.configure(state='normal')
                    status.set('Lancement interrompu. Votre dernière version et vos données sont conservées.')
                    messagebox.showerror('Tech Process', value)
        except queue.Empty:
            pass
        root.after(100, poll)
    if config.get('locked'):
        entry.configure(state='disabled')
        choose.configure(state='disabled')
    root.after(100, poll)
    if config.get('feed') and not args.configure:
        root.after(200, begin)
    else:
        status.set('Choisissez la source fournie par l’informatique, puis cliquez sur « Enregistrer et ouvrir ».')
    root.mainloop()
    return 0


def main():
    parser = argparse.ArgumentParser(description='Tech Process — lanceur de mises à jour')
    parser.add_argument('--feed')
    parser.add_argument('--server')
    parser.add_argument('--ca-file')
    parser.add_argument('--cache', type=Path)
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--previous', action='store_true', help='Ouvrir une fois la version précédente')
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--install-only', action='store_true')
    parser.add_argument('--result', type=Path)
    parser.add_argument('--self-test', type=Path)
    args = parser.parse_args()
    if args.self_test:
        import tkinter
        atomic_json(args.self_test, {'ok': True, 'launcher_protocol': 1})
        return 0
    cache = (args.cache or default_cache()).resolve()
    logdir = cache / 'launcher'
    logdir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(logdir / 'launcher.log', maxBytes=1000000, backupCount=3, encoding='utf-8')])
    try:
        config = load_config(args, cache, base_directory())
        if args.headless:
            return headless(args, config, cache)
        return gui(args, config, cache)
    except Exception as exc:
        logging.exception('Erreur du lanceur')
        if args.result:
            atomic_json(args.result, {'ok': False, 'error': str(exc)})
        if args.headless:
            if sys.stderr:
                print(str(exc), file=sys.stderr)
        else:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror('Tech Process', str(exc))
            root.destroy()
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
