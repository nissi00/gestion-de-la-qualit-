"""API privée interne et client : aucune interface web publique."""
import json
import logging
import re
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, build_opener, HTTPSHandler, ProxyHandler
from core import Error
from reminder_service import ReminderService
from project_tools import FEATURES
from version import APP_VERSION, DATA_SCHEMA, SERVER_API


class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,address,store,mail_config=None):
        self.store=store
        self.stopping=threading.Event()
        super().__init__(address,Handler)
        try:
            self.reminders=ReminderService(store,mail_config)
            store.reminder_service=self.reminders
        except Exception:
            super().server_close()
            raise
        self.worker=threading.Thread(target=self.schedule,daemon=True)
        self.worker.start()

    def schedule(self):
        while not self.stopping.is_set():
            try:
                self.reminders.tick(self.stopping)
            except Exception:
                logging.exception('Traitement des rappels interrompu')
            self.stopping.wait(60)

    def server_close(self):
        self.stopping.set()
        self.worker.join(timeout=30)
        if not self.worker.is_alive():
            self.reminders.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version='TechProcess/' + APP_VERSION
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self,*_args):
        pass

    def do_GET(self):
        self.dispatch('GET')

    def do_POST(self):
        self.dispatch('POST')

    def reply(self,status,data):
        raw=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(raw)

    def dispatch(self,method):
        try:
            data={}
            if method=='POST':
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=15*1024*1024:
                        raise Error('Requête vide ou trop volumineuse.',413)
                    data=json.loads(self.rfile.read(length))
                    if not isinstance(data,dict):
                        raise ValueError
                except (ValueError,UnicodeDecodeError):
                    raise Error('Requête JSON invalide.')
            token=self.headers.get('Authorization','').removeprefix('Bearer ')
            s=self.server.store
            parsed=urlsplit(self.path)
            path=parsed.path
            query=parse_qs(parsed.query,keep_blank_values=True)
            if query and (method!='GET' or (path!='/cards' and not re.fullmatch(r'/processes/\d+',path)) or set(query)!={'archived'} or query['archived']!=['1']):
                raise Error('Paramètres de consultation invalides.')
            archived=query.get('archived')==['1']
            legacy_registry = bool(re.match(r'/processes/\d+/quality(?:/|$)', path))
            if legacy_registry and method == 'POST':
                with s.connect() as c:
                    s.user(c,token)
                raise Error('Le registre qualité est désormais commun. Mettez à jour Tech Process pour le modifier depuis le menu Registre qualité.',409)
            if method=='GET' and path=='/health':
                result={'ok':True,'version':APP_VERSION,'mail_mode':self.server.reminders.config.mode,'mail_provider':self.server.reminders.config.provider,'data_schema':DATA_SCHEMA,'api_version':SERVER_API,'features':['account_management','archives','quality_registry','space_details','client_planning_details','branding','registry_task_links','document_verifier','modeling','home_families','register_structure','register_sheet_deletion','register_mapping','document_names','space_creation','global_quality_registry','shared_space_read','task_mail_options','document_workflow','word_comments','account_functions','automatic_effect_date',*FEATURES]}
            elif path=='/quality/workflow/options' and method=='GET':
                result=s.workflow.options(token)
            elif path=='/quality/workflow/pending' and method=='GET':
                result=s.workflow.pending(token)
            elif path=='/quality/workflow/prepare' and method=='POST':
                result=s.workflow.prepare(token,data)
            elif (m:=re.fullmatch(r'/quality/workflow/operations/([a-f0-9-]{36})/(intent|commit|cancel)',path)) and method=='POST':
                result=s.workflow.update_operation(token,m[1],m[2],data)
            elif (m:=re.fullmatch(r'/quality/documents/(\d+)/workflow',path)) and method=='GET':
                result=s.workflow.snapshot(token,int(m[1]))
            elif path=='/modeling' and method=='GET':
                result=s.modeling.spaces(token)
            elif (m:=re.fullmatch(r'/processes/(\d+)/diagrams',path)) and method=='GET':
                result=s.modeling.listing(token,int(m[1]))
            elif (m:=re.fullmatch(r'/processes/(\d+)/diagrams',path)) and method=='POST':
                result=s.modeling.save(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/diagrams/(\d+)',path)) and method=='GET':
                result=s.modeling.document(token,int(m[1]),int(m[2]))
            elif (m:=re.fullmatch(r'/processes/(\d+)/diagrams/(\d+)',path)) and method=='POST':
                result=s.modeling.save(token,int(m[1]),data,int(m[2]))
            elif path=='/branding' and method=='GET':
                result=s.get_branding(token)
            elif path=='/branding' and method=='POST':
                result=s.save_branding(token,data)
            elif method=='POST' and path in ('/outlook/claim','/outlook/result'):
                reminders=self.server.reminders
                reminders.authorize_outlook(token,self.client_address[0])
                result=reminders.claim_outlook() if path=='/outlook/claim' else reminders.finish_outlook(data)
            elif method=='GET' and path=='/cards':
                result=s.cards(archived,token)
            elif method=='POST' and path=='/login':
                result=s.login(data,self.client_address[0])
            elif method=='POST' and path=='/change-password':
                result=s.change_password(token,data)
            elif method=='POST' and path=='/logout':
                with s.lock:
                    s.sessions.pop(token,None)
                result={'ok':True}
            elif method=='GET' and path=='/dashboard':
                result=s.dashboard(token)
                if self.headers.get('X-TechProcess-Stage-Deadlines') != '1':
                    # Les anciens tableaux de bord exigent une échéance ISO pour ces lignes.
                    result['document_actions'] = [item for item in result['document_actions'] if item['due']]
            elif path=='/users':
                result=s.directory(token) if method=='GET' else s.create_user(token,data)
            elif method=='POST' and (m:=re.fullmatch(r'/users/(\d+)',path)):
                result=s.save_user(token,int(m[1]),data)
            elif method=='POST' and (m:=re.fullmatch(r'/users/(\d+)/reset-password',path)):
                result=s.reset_password(token,int(m[1]),data)
            elif method=='POST' and (m:=re.fullmatch(r'/users/(\d+)/delete',path)):
                result=s.delete_user(token,int(m[1]))
            elif method=='POST' and (m:=re.fullmatch(r'/users/(\d+)/email',path)):
                result=s.update_email(token,int(m[1]),data)
            elif method=='GET' and path=='/admin':
                result=s.admin(token)
            elif method=='POST' and path=='/reminders':
                result=s.reminders(token)
            elif method=='POST' and path=='/processes':
                result=s.create_process(token,data)
            elif (m:=re.fullmatch(r'/processes/(\d+)',path)) and method=='GET':
                result=s.detail(token,int(m[1]),archived)
            elif (m:=re.fullmatch(r'/processes/(\d+)',path)) and method=='POST':
                result=s.update_process(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/planning-baseline',path)) and method=='POST':
                result=s.freeze_planning(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/archive',path)) and method=='POST':
                result=s.archive_process(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/delete',path)) and method=='POST':
                result=s.delete_process(token,int(m[1]))
            elif (m:=re.fullmatch(r'/processes/(\d+)/members',path)) and method=='POST':
                result=s.members(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/financials',path)) and method in ('GET','POST'):
                result=s.project_tools.project_financials(token,int(m[1]),data if method=='POST' else None)
            elif path=='/cost-designations' and method=='GET':
                result=s.project_tools.cost_designations(token)
            elif (m:=re.fullmatch(r'/processes/(\d+)/cost-designations',path)) and method=='POST':
                if set(data) != {'label'} or not isinstance(data['label'], str):
                    raise Error('Désignation invalide.')
                result=s.project_tools.cost_designations(token,int(m[1]),data['label'])
            elif (m:=re.fullmatch(r'/processes/(\d+)/folder',path)) and method=='POST':
                result=s.project_tools.set_project_folder(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/processes/(\d+)/project-documents',path)) and method in ('GET','POST'):
                result=s.project_tools.project_documents(token,int(m[1]),data if method=='POST' else None)
            elif (m:=re.fullmatch(r'/processes/(\d+)/document-register',path)) and method=='GET':
                result=s.quality.document_register(token,int(m[1]))
            elif (m:=re.fullmatch(r'/processes/(\d+)/document-register',path)) and method=='POST':
                result=s.quality.assign_documents(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/structure',path)) and method=='GET':
                result=s.register.snapshot(token,(int(m[1]) if m[1] else None))
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/structure',path)) and method=='POST':
                result=s.register.save_layout(token,(int(m[1]) if m[1] else None),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/import-auto',path)) and method=='POST':
                from register_import import apply_import
                result=apply_import(s.register,token,(int(m[1]) if m[1] else None),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/workbook',path)) and method=='POST':
                result=s.register.import_workbook(token,(int(m[1]) if m[1] else None),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/sheets/([A-Za-z0-9_-]+)/delete',path)) and method=='POST':
                result=s.register.delete_sheet(token,(int(m[1]) if m[1] else None),m[2],data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/sheets/([A-Za-z0-9_-]+)/rows(?:/([A-Za-z0-9_-]+))?',path)) and method=='POST':
                result=s.register.save_row(token,(int(m[1]) if m[1] else None),m[2],data,m[3])
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality',path)) and method=='GET':
                result=s.quality.snapshot(token,(int(m[1]) if m[1] else None))
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/documents',path)) and method=='POST':
                result=s.quality.save_document(token,(int(m[1]) if m[1] else None),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/documents/(\d+)',path)) and method=='POST':
                result=s.quality.save_document(token,(int(m[1]) if m[1] else None),data,int(m[2]))
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/documents/(\d+)/revisions',path)) and method=='POST':
                result=s.quality.revise_document(token,(int(m[1]) if m[1] else None),int(m[2]),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/settings',path)) and method=='POST':
                result=s.quality.save_settings(token,(int(m[1]) if m[1] else None),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/import',path)) and method=='POST':
                result=s.quality.import_register(token,(int(m[1]) if m[1] else None),data)
            elif path=='/tasks' and method=='POST':
                result=s.save_task(token,data)
            elif (m:=re.fullmatch(r'/tasks/(\d+)',path)) and method=='POST':
                result=s.save_task(token,data,int(m[1]))
            elif (m:=re.fullmatch(r'/tasks/(\d+)/archive',path)) and method=='POST':
                result=s.archive_task(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/tasks/(\d+)/delete',path)) and method=='POST':
                result=s.delete_task(token,int(m[1]))
            elif (m:=re.fullmatch(r'/tasks/(\d+)/quality-documents',path)) and method=='POST':
                result=s.quality.link_task(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'(?:/processes/(\d+))?/quality/documents/(\d+)/location',path)) and method=='GET':
                result=s.quality.location(token,(int(m[1]) if m[1] else None),int(m[2]))
            elif (m:=re.fullmatch(r'/tasks/(\d+)/documents',path)) and method=='POST':
                result=s.upload(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/tasks/(\d+)/comments',path)) and method=='POST':
                result=s.comment(token,int(m[1]),data)
            elif (m:=re.fullmatch(r'/documents/(\d+)',path)) and method=='GET':
                result=s.download(token,int(m[1]))
            else:
                raise Error('Adresse inconnue.',404)
            if legacy_registry and method == 'GET' and isinstance(result,dict):
                result.update(can_edit=False,can_manage=False)
            self.reply(200,result)
        except Error as exc:
            self.reply(exc.status,{'error':str(exc)})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            pass
        except Exception:
            logging.exception('Erreur du service central')
            self.reply(500,{'error':'Erreur interne. Consultez le journal du serveur.'})


class Client:
    def __init__(self,address,ca_file=None):
        self.address=address.rstrip('/')
        if not (self.address.startswith('https://') or self.address.startswith('http://127.0.0.1:') or self.address.startswith('http://localhost:')):
            raise Error('Une connexion partagée doit utiliser HTTPS. HTTP est réservé au mode local.')
        self.token,self.user='',None
        self.opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))

    def request(self,path,data=None):
        headers={'Content-Type':'application/json'}
        if path == '/dashboard':
            headers['X-TechProcess-Stage-Deadlines'] = '1'
        if self.token:
            headers['Authorization']='Bearer '+self.token
        request=Request(self.address+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
        try:
            with self.opener.open(request,timeout=12) as response:
                return json.load(response)
        except HTTPError as exc:
            try:
                message=json.load(exc)['error']
            except Exception:
                message=f'Erreur serveur ({exc.code}).'
            if exc.code==401:
                self.token,self.user='',None
            raise Error(message,exc.code)
        except (URLError,TimeoutError,OSError):
            raise Error('Serveur indisponible. Vérifiez le réseau et son adresse.',503)

    def login(self,username,password):
        r=self.request('/login',dict(username=username,password=password))
        self.token,self.user=r['token'],r['user']

    def logout(self):
        try:
            if self.token:
                self.request('/logout',{})
        finally:
            self.token,self.user='',None

