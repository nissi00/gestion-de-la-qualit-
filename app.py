import argparse
import getpass
import logging
import json
import os
import ssl
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from core import Store,Error
from transport import Server,Client
from version import APP_VERSION, DATA_SCHEMA
from mailer import configure, load_config, send_test, MailConfig, MailError


def main():
    p=argparse.ArgumentParser(description='Tech Process — bureau Python / SQLite')
    p.add_argument('--demo',action='store_true',help='Démonstration locale (mode par défaut)')
    p.add_argument('--serve',action='store_true',help='Service central sans interface')
    p.add_argument('--server',help='Adresse HTTPS du service partagé')
    p.add_argument('--ca-file',help='Certificat de l’autorité interne')
    p.add_argument('--data-dir',type=Path)
    p.add_argument('--host',default='127.0.0.1')
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--cert')
    p.add_argument('--key')
    p.add_argument('--init-admin',action='store_true')
    mail_commands=p.add_mutually_exclusive_group()
    mail_commands.add_argument('--configure-mail',action='store_true',help='Configurer Microsoft 365 localement, sans envoyer')
    mail_commands.add_argument('--configure-outlook',action='store_true',help='Configurer l’agent Outlook classique local')
    mail_commands.add_argument('--install-outlook-task',action='store_true',help='Installer l’agent dans la session Windows connectée')
    mail_commands.add_argument('--test-mail',action='store_true',help='Envoyer un contrôle après confirmation locale')
    mail_commands.add_argument('--mail-status',action='store_true',help='Afficher le mode mail, sans secret')
    p.add_argument('--cleanup-legacy-documents',action='store_true',help='Retirer les anciennes copies déposées après sauvegarde locale (serveur arrêté)')
    p.add_argument('--backup-dir',type=Path,help='Dossier de sauvegarde pour le nettoyage documentaire')
    p.add_argument('--check-installation', type=Path, help='Contrôle interne sans ouverture de données')
    p.add_argument('--check-modeling', type=Path, help='Contrôle de conception sur données fictives temporaires uniquement')
    p.add_argument('--check-register', type=Path, help='Contrôle du registre adaptable sur données fictives temporaires uniquement')
    p.add_argument('--check-client-lot', type=Path, help='Contrôle des noms, cartes et PDF sur données fictives temporaires uniquement')
    p.add_argument('--version', action='version', version=APP_VERSION)
    args=p.parse_args()
    if args.check_client_lot:
        from client_lot_smoke import run_check
        result=run_check(args.check_client_lot)
        return 0 if result['ok'] else 1
    if args.check_register:
        from register_smoke import run_check
        result=run_check(args.check_register)
        return 0 if result['ok'] else 1
    if args.check_modeling:
        from modeling_smoke import run_check
        result=run_check(args.check_modeling)
        return 0 if result['ok'] else 1
    if args.check_installation:
        try:
            import PySide6.QtWidgets
            import ui, widgets, quality, document_naming, quality_excel, quality_ui, register_structure, register_excel, register_import, register_ui, registry_migration, document_register_ui, space_ui, subspace_cards, branding_ui, planning_pdf, client_planning_pdf, client_export_ui, shared_files, document_maintenance, modeling, modeling_web, modeling_ui, task_mail, document_generation, document_files, document_workflow, document_workflow_ui, document_mail
            result = {'ok': True, 'version': APP_VERSION, 'data_schema': DATA_SCHEMA}
            code = 0
        except Exception as exc:
            result = {'ok': False, 'error': str(exc)}
            code = 1
        args.check_installation.parent.mkdir(parents=True, exist_ok=True)
        args.check_installation.write_text(json.dumps(result), encoding='utf-8')
        return code
    mail_command=args.configure_mail or args.configure_outlook or args.install_outlook_task or args.test_mail or args.mail_status
    if mail_command and (args.server or args.demo or args.serve or args.init_admin):
        p.error('Les commandes mail sont des commandes locales séparées de --serve et --demo.')
    if args.server and (args.serve or args.demo or args.init_admin):
        p.error('--server est incompatible avec --serve, --demo et --init-admin.')
    if args.cleanup_legacy_documents and (mail_command or args.serve or args.server or args.demo or args.init_admin):
        p.error('Le nettoyage est une commande locale séparée du service et des commandes mail.')
    root=Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local'/'share'))/'TechProcess'
    directory=args.data_dir or root/('serveur' if args.serve or mail_command or args.cleanup_legacy_documents else 'demonstration')
    directory.mkdir(parents=True,exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(directory/'tech_process.log',maxBytes=1000000,backupCount=3,encoding='utf-8')])
    service=None
    maintenance_guard=None
    try:
        if args.cleanup_legacy_documents:
            from document_maintenance import cleanup_legacy
            result=cleanup_legacy(directory,args.backup_dir)
            print(json.dumps(result,ensure_ascii=False))
            return 0 if result['ok'] else 1
        if mail_command:
            if args.configure_mail or args.configure_outlook:configure(directory,outlook=args.configure_outlook)
            elif args.install_outlook_task:
                from outlook_agent import install_task
                if getattr(sys,'frozen',False):install_task(Path(sys.executable).with_name('TechProcessOutlook.exe'),directory)
                else:install_task(sys.executable,directory,[Path(__file__).with_name('outlook_agent.py')])
            elif args.test_mail:send_test(load_config(directory))
            else:print(json.dumps(load_config(directory).public(),ensure_ascii=False,indent=2))
            return 0
        if args.serve:
            from document_maintenance import server_lock
            maintenance_guard=server_lock(directory)
            maintenance_guard.__enter__()
            if args.host not in ('127.0.0.1','localhost') and not (args.cert and args.key):
                p.error('Certificat et clé TLS requis pour une écoute sur le réseau interne.')
            store=Store(directory,demo=args.demo)
            if args.init_admin:
                username=input('Identifiant administrateur : ').strip()
                name=input('Nom affiché : ').strip()
                password=getpass.getpass('Mot de passe (12 caractères minimum) : ')
                if password!=getpass.getpass('Confirmation : '):
                    raise Error('Les mots de passe diffèrent.')
                store.bootstrap(username,name,password)
            with store.connect() as c:
                if not c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                    raise Error('Initialisez le premier compte avec --init-admin.')
            service=Server((args.host,args.port),store,load_config(directory) if not args.demo else None)
            if args.cert and args.key:
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version=ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(args.cert,args.key)
                service.socket=context.wrap_socket(service.socket,server_side=True)
            print(f'Tech Process : service actif sur le port {service.server_port}. Mode mail : {service.reminders.config.mode}.')
            try:
                service.serve_forever(poll_interval=0.25)
            except KeyboardInterrupt:
                pass
            finally:
                service.server_close()
            return 0
        if args.server:
            client=Client(args.server,args.ca_file)
        else:
            service=Server(('127.0.0.1',0),Store(directory,demo=True),MailConfig(mode='simulation'))
            threading.Thread(target=service.serve_forever,daemon=True).start()
            client=Client(f'http://127.0.0.1:{service.server_port}')
        from PySide6.QtWidgets import QApplication
        from ui import MainWindow
        app=QApplication(sys.argv[:1])
        app.setApplicationName('Tech Process')
        app.setOrganizationName('Tech Systèmes')
        window=MainWindow(client,demo=not bool(args.server))
        screen=app.primaryScreen()
        if screen:
            size=screen.availableGeometry()
            window.resize(min(1536,max(1120,size.width()-40)),min(960,max(700,size.height()-50)))
        window.show()
        result=app.exec()
        if service:
            service.shutdown()
            service.server_close()
        return result
    except (Error,OSError,ValueError,MailError) as exc:
        print('Tech Process : '+str(exc),file=sys.stderr)
        if service:
            service.server_close()
        # Une indisponibilité réseau ou un réglage invalide ne prouve pas que
        # l'exécutable installé est défectueux : le lanceur ne doit pas le bannir.
        return 75 if isinstance(exc,OSError) or getattr(exc,'status',0)>=500 else 78
    finally:
        if maintenance_guard is not None:maintenance_guard.__exit__(None,None,None)


if __name__=='__main__':
    raise SystemExit(main())

