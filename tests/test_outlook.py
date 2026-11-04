"""Outlook : réservations et reprises vérifiées sans envoyer de vrais mails."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date,datetime,timedelta
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error
from mailer import MailConfig,MailError
import mailer
from outlook_agent import cycle,OutlookSender,POWERSHELL,powershell,valid_job
from reminder_service import ReminderService,PENDING,SENDING,UNCERTAIN,CANCELED,OUTLOOK_ACCEPTED
from transport import Server,Client


def config(mode='test'):
    return MailConfig(provider='outlook',mode=mode,sender='sender@example.test',
                      test_recipient='test@example.test',secret='x'*43,hour=0)


class Sender:
    def __init__(self,failure=None):self.calls=[];self.failure=failure
    def check(self,sender):pass
    def send(self,job):
        self.calls.append(job)
        if self.failure:raise self.failure


class Bridge:
    def __init__(self,service):self.service=service;self.drop=False
    def request(self,path,data):
        if path=='/outlook/claim':return self.service.claim_outlook()
        if self.drop:
            self.drop=False
            raise OSError('Résultat non reçu')
        return self.service.finish_outlook(data)


class OutlookQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template=tempfile.TemporaryDirectory();Store(cls.template.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.template.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        shutil.copytree(self.template.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name)
        with self.store.connect() as c:
            c.execute("UPDATE tasks SET status='Terminée'")
            c.execute("UPDATE tasks SET status='En cours',start=?,end=? WHERE id=2",(str(date.today()-timedelta(days=1)),str(date.today())))
        self.receipt=Path(self.tmp.name)/'receipt.json'
    def service(self,mode='test'):
        service=ReminderService(self.store,config(mode));self.addCleanup(service.close);return service
    def row(self):
        with self.store.connect() as c:return dict(c.execute('SELECT * FROM mail_outbox ORDER BY id DESC LIMIT 1').fetchone())

    def test_claim_once_redirect_daily_and_no_graph_send(self):
        s=self.service();s.generate();s.dispatch()
        self.assertEqual(self.row()['status'],PENDING)
        job=s.claim_outlook()['job']
        self.assertEqual(job['recipient'],'test@example.test')
        self.assertEqual(self.row()['status'],SENDING)
        self.assertIsNone(s.claim_outlook()['job'])
        s.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)
        self.assertIsNone(s.claim_outlook()['job'])

    def test_auth_rejects_remote_user_session_and_wrong_key(self):
        s=self.service()
        for token,peer in [('bad','127.0.0.1'),(s.config.secret,'192.168.1.12'),('','127.0.0.1')]:
            with self.subTest(peer=peer),self.assertRaises(Error):s.authorize_outlook(token,peer)
        s.authorize_outlook(s.config.secret,'127.0.0.1')
        self.assertTrue(s.summary()['agent_last_seen'])

    def test_canceled_task_never_claimed(self):
        s=self.service();s.generate()
        with self.store.connect() as c:c.execute("UPDATE tasks SET status='Terminée' WHERE id=2")
        self.assertIsNone(s.claim_outlook()['job'])
        self.assertEqual(self.row()['status'],CANCELED)

    def test_claim_and_ack_are_durable_and_result_idempotent(self):
        s=self.service();job=s.claim_outlook()['job'];s.close()
        s=ReminderService(self.store,config());self.addCleanup(s.close)
        self.assertEqual(self.row()['status'],UNCERTAIN)
        data=dict(id=job['id'],claim=job['claim'],state='accepted')
        self.assertTrue(s.finish_outlook(data)['ok']);self.assertTrue(s.finish_outlook(data)['ok'])
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)
        with self.assertRaises(Error):s.finish_outlook(dict(data,state='failed'))
        with self.assertRaises(Error):s.finish_outlook(dict(data,claim='bad'))

    def test_lost_claim_expires_without_retransmission(self):
        s=self.service();job=s.claim_outlook()['job']
        s.claim_outlook(now=datetime.now().astimezone()+timedelta(seconds=181))
        self.assertEqual(self.row()['status'],UNCERTAIN)
        self.assertIsNone(s.claim_outlook()['job'])
        s.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)

    def test_agent_receipt_precedes_send_and_success_ack(self):
        s=self.service();sender=Sender()
        def send(job):
            self.assertEqual(json.loads(self.receipt.read_text())['state'],'uncertain')
            self.assertEqual(self.row()['status'],SENDING)
            sender.calls.append(job)
        sender.send=send
        self.assertEqual(cycle(s.config,self.receipt,Bridge(s),sender),1)
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)
        self.assertFalse(self.receipt.exists())

    def test_lost_ack_replays_only_receipt_never_email(self):
        s=self.service();bridge=Bridge(s);bridge.drop=True;sender=Sender()
        with self.assertRaises(OSError):cycle(s.config,self.receipt,bridge,sender)
        self.assertEqual(json.loads(self.receipt.read_text())['state'],'accepted')
        cycle(s.config,self.receipt,bridge,sender)
        self.assertEqual(len(sender.calls),1)
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)

    def test_crash_during_send_restarts_as_uncertain_without_send(self):
        s=self.service();sender=Sender(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):cycle(s.config,self.receipt,Bridge(s),sender)
        cycle(s.config,self.receipt,Bridge(s),sender)
        self.assertEqual(len(sender.calls),1)
        self.assertEqual(self.row()['status'],UNCERTAIN)

    def test_outlook_unavailable_keeps_queue_pending(self):
        s=self.service();s.generate();sender=Sender()
        sender.check=Mock(side_effect=ValueError('Outlook indisponible'))
        with self.assertRaises(ValueError):cycle(s.config,self.receipt,Bridge(s),sender)
        self.assertEqual(self.row()['status'],PENDING)
        self.assertEqual(sender.calls,[])

    def test_invalid_or_expired_test_recipient_never_sent(self):
        s=self.service();job=s.claim_outlook()['job']
        for change in [dict(recipient='someone@example.test'),dict(expires=time.time()-1),dict(sender='other@example.test')]:
            with self.subTest(change=change),self.assertRaises(ValueError):valid_job(dict(job,**change),s.config)

    def test_actual_http_routes_require_local_agent_key(self):
        server=Server(('127.0.0.1',0),self.store,config())
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        client=Client(f'http://127.0.0.1:{server.server_port}')
        with self.assertRaises(Error):client.request('/outlook/claim',{})
        client.login('admin','Demo-2026!')
        with self.assertRaises(Error):client.request('/outlook/claim',{})
        client.token=config().secret
        job=client.request('/outlook/claim',{})['job']
        self.assertIsNotNone(job)
        client.request('/outlook/result',dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertEqual(self.row()['status'],OUTLOOK_ACCEPTED)
        self.assertNotIn('secret',client.request('/health'))


class OutlookSenderTests(unittest.TestCase):
    def test_powershell_receives_json_without_interpolating_mail(self):
        runner=Mock(return_value=subprocess.CompletedProcess([],0,b'{"state":"accepted"}',b''))
        payload=dict(sender='s@example.test',recipient='r@example.test',subject="';$(Stop-Process)",body='échéance')
        OutlookSender(runner).send(payload)
        script,job=runner.call_args.args
        self.assertNotIn(payload['subject'],script)
        self.assertEqual(job['body'],payload['body'])
        self.assertEqual(job['op'],'send')

    def test_ambiguous_results_and_timeouts_do_not_retry(self):
        for outcome in [subprocess.TimeoutExpired('powershell',45),subprocess.CompletedProcess([],1,b'',b'error'),
                        subprocess.CompletedProcess([],0,b'{"state":"uncertain"}',b'')]:
            runner=Mock(side_effect=outcome) if isinstance(outcome,Exception) else Mock(return_value=outcome)
            with self.subTest(outcome=outcome),self.assertRaises(MailError) as caught:OutlookSender(runner).send({})
            self.assertEqual(caught.exception.kind,'uncertain')
            self.assertEqual(runner.call_count,1)

    @unittest.skipUnless(os.name=='nt','Transport PowerShell Windows')
    def test_real_powershell_unicode_transport_without_outlook(self):
        result=powershell(POWERSHELL,dict(op='selftest',text='échéance vérifiée'))
        self.assertEqual(result.returncode,0)
        self.assertEqual(json.loads(result.stdout.decode('utf-8-sig')),dict(state='checked',text='échéance vérifiée'))

    @unittest.skipUnless(os.name=='nt','Configuration Outlook et protection Windows')
    def test_outlook_configuration_needs_no_microsoft_admin_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            ca=Path(directory)/'autorite.crt';ca.write_text('certificat fictif pour la configuration')
            answers=['test','sender@example.test','test@example.test','8','8765',str(ca)]
            with patch('builtins.input',side_effect=answers),patch('getpass.getpass',side_effect=AssertionError('Aucun secret Microsoft requis')),patch('builtins.print'):
                mailer.configure(directory,outlook=True)
            loaded=mailer.load_config(directory)
            self.assertEqual((loaded.provider,loaded.mode),('outlook','test'))
            self.assertGreaterEqual(len(loaded.secret),32)
            self.assertEqual((loaded.tenant,loaded.client),('',''))
            self.assertNotIn(loaded.secret,(Path(directory)/'mail-private'/'mail-config.json').read_text())


if __name__=='__main__':unittest.main()
