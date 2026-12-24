"""Construction Windows reproductible et création du flux de mises à jour."""
from __future__ import annotations
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from updater_core import atomic_json, sha256, version_tuple, validate_manifest


def zip_directory(directory, output):
    directory = Path(directory)
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(directory.rglob('*')):
            if file.is_file():
                archive.write(file, file.relative_to(directory).as_posix())


def package_release(client_dir, launcher_exe, publisher_exe, server_dir, output, version):
    version_tuple(version)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copy2(publisher_exe, output / 'TechProcessPublication.exe')
    client_dir, server_dir = Path(client_dir), Path(server_dir)
    if not (client_dir / 'TechProcess.exe').is_file():
        raise ValueError('TechProcess.exe absent de la construction.')
    client_zip = output / f'TechProcess-client-{version}.zip'
    zip_directory(client_dir, client_zip)
    manifest = validate_manifest({'format': 1, 'app': 'tech-process', 'version': version,
        'launcher_protocol': 1, 'data_schema': 1, 'entry_sha256': sha256(client_dir / 'TechProcess.exe'),
        'package': {'file': client_zip.name, 'size': client_zip.stat().st_size, 'sha256': sha256(client_zip)}})
    atomic_json(output / 'channel.json', manifest)
    with tempfile.TemporaryDirectory(prefix='techprocess-installation-') as tmp:
        initial = Path(tmp)
        shutil.copy2(launcher_exe, initial / 'TechProcessDemarrer.exe')
        atomic_json(initial / 'techprocess-launcher.json', {'feed': 'updates'})
        (initial / 'updates').mkdir()
        shutil.copy2(client_zip, initial / 'updates' / client_zip.name)
        shutil.copy2(output / 'channel.json', initial / 'updates' / 'channel.json')
        (initial / 'administration').mkdir()
        shutil.copy2(publisher_exe, initial / 'administration' / 'TechProcessPublication.exe')
        (initial / 'LIRE_MOI.txt').write_text(
            'TECH PROCESS — INSTALLATION INITIALE\n\n'
            'Extraire tout ce dossier, puis lancer TechProcessDemarrer.exe.\n'
            'Aucun Python ni recompilation ne sont nécessaires sur les postes.\n'
            'Le dossier updates inclus permet un premier essai local. Pour recevoir les versions\n'
            'suivantes automatiquement, configurer une source de mises à jour entretenue\n'
            'par le compte de publication (voir UPDATE_AUTOMATIQUE.md dans le dépôt).\n'
            'Toolhub doit lancer TechProcessDemarrer.exe, pas le programme en cache.\n'
            'Le premier lanceur remplace une fois votre ancien raccourci.\n'
            'Les données existantes restent hors des dossiers de versions.\n', encoding='utf-8')
        for name in ('UPDATE_AUTOMATIQUE.md', 'GUIDE_TECHNIQUE.md', 'MAIL_MICROSOFT365.md', 'MAIL_OUTLOOK.md', 'GESTION_ET_PLANNING.md', 'REGISTRE_QUALITE.md', 'REGISTRE_ADAPTABLE.md', 'MODELISATION.md', 'THIRD_PARTY_NOTICES.md', 'ACCUEIL_ESPACES.md', 'LOT_DOCUMENTS_PDF.md', 'LOT_REGISTRE_COMMUN.md', 'LOT_ALERTES_TACHES.md', 'LOT_CIRCUIT_DOCUMENTAIRE.md'):
            if (ROOT / name).is_file():
                shutil.copy2(ROOT / name, initial / name)
        zip_directory(initial, output / f'TechProcess-Installation-{version}.zip')
    if not (server_dir / 'TechProcessServeur.exe').is_file():
        raise ValueError('TechProcessServeur.exe absent de la construction.')
    for name in ('MODELISATION.md','THIRD_PARTY_NOTICES.md','ACCUEIL_ESPACES.md','REGISTRE_ADAPTABLE.md','LOT_DOCUMENTS_PDF.md', 'LOT_REGISTRE_COMMUN.md', 'LOT_ALERTES_TACHES.md', 'LOT_CIRCUIT_DOCUMENTAIRE.md'):
        if (ROOT/name).is_file():shutil.copy2(ROOT/name,server_dir/name)
    zip_directory(server_dir, output / f'TechProcess-Serveur-{version}.zip')
    return manifest


def build(version, output):
    if os.name != 'nt':
        raise RuntimeError('Les exécutables Windows doivent être construits sur Windows.')
    version_tuple(version)
    from prepare_drawio import prepare
    editor_bundle=prepare()
    output = Path(output).resolve()
    with tempfile.TemporaryDirectory(prefix='techprocess-build-') as tmp:
        stage = Path(tmp) / 'sources'
        stage.mkdir()
        for file in ROOT.glob('*.py'):
            shutil.copy2(file, stage / file.name)
        (stage / 'version.py').write_text(f'APP_VERSION = {version!r}\nDATA_SCHEMA = 1\nSERVER_API = 1\n', encoding='utf-8')
        for folder in ('modeling_assets','third_party','document_templates','folder_generator'):
            shutil.copytree(ROOT/folder,stage/folder)
        for name in ('THIRD_PARTY_NOTICES.md','MODELISATION.md'):
            shutil.copy2(ROOT/name,stage/name)
        shutil.copytree(editor_bundle,stage/'vendor'/'drawio')
        shutil.copy2(ROOT/'drawio.lock.json',stage/'drawio.lock.json')
        dist = Path(tmp) / 'dist'
        specs = Path(tmp) / 'specs'
        specs.mkdir()
        jobs = [('TechProcess', 'app.py', '--onedir', '--windowed'),
                ('TechProcessServeur', 'app.py', '--onedir', '--console'),
                ('TechProcessDemarrer', 'launcher.py', '--onefile', '--windowed'),
                ('TechProcessPublication', 'publisher.py', '--onefile', '--console'),
                ('TechProcessOutlook', 'outlook_agent.py', '--onefile', '--windowed')]
        for name, entry, mode, console in jobs:
            extra=[]
            if entry=='app.py':
                for folder in (('modeling_assets','third_party','vendor/drawio','document_templates') if name=='TechProcess' else ('third_party','document_templates')):
                    extra.extend(['--add-data',str(stage/folder)+os.pathsep+folder])
                if name == 'TechProcess':
                    extra.extend(['--add-data', str(stage/'folder_generator'/'structure.json')+os.pathsep+'folder_generator'])
                for filename in ('THIRD_PARTY_NOTICES.md','MODELISATION.md'):
                    extra.extend(['--add-data',str(stage/filename)+os.pathsep+'.'])
            subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', mode, console,
                '--name', name, '--distpath', str(dist), '--workpath', str(Path(tmp) / 'work' / name),
                '--specpath', str(specs), *extra, str(stage / entry)], cwd=stage, check=True)
        shutil.copy2(dist / 'TechProcessOutlook.exe', dist / 'TechProcessServeur' / 'TechProcessOutlook.exe')
        package_release(dist / 'TechProcess', dist / 'TechProcessDemarrer.exe', dist / 'TechProcessPublication.exe',
                        dist / 'TechProcessServeur', output, version)
    print(f'Paquets Windows prêts : {output}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'release-out')
    args = parser.parse_args()
    build(args.version, args.output)


if __name__ == '__main__':
    main()
