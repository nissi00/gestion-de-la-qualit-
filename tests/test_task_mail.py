"""Alertes de création et cadence, sans envoyer de vrais mails."""
import copy
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from core import Store, Error
from mailer import MailConfig
from reminder_service import ReminderService, PENDING, ACCEPTED, OUTLOOK_ACCEPTED, CANCELED, UNCERTAIN

NOW=datetime(2026,11,16,18,tzinfo=timezone(timedelta(hours=1)))
GUID='12345678-1234-1234-1234-123456789abc'


class Recorder:
    def __init__(self): self.calls=[]
    def send(self,*args): self.calls.append(args)


class TaskMailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=tempfile.TemporaryDirectory(); Store(cls.base.name,demo=True)

    @classmethod
    def tearDownClass(cls): cls.base.cleanup()

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name); self.services=[]
        self.store.sessions.update({str(uid):(uid,time.monotonic()+3600) for uid in range(1,5)})
        with self.store.connect() as c: c.execute("UPDATE tasks SET status='Terminée',progress=100")

    def tearDown(self):
        for s in self.services: s.close()
        self.tmp.cleanup()

    def service(self,provider='graph',mode='live',hour=8):
        config=MailConfig(provider=provider,mode=mode,hour=hour,tenant=GUID,client=GUID,
            sender='sender@example.test',test_recipient='test@example.test',secret='x'*43)
        s=ReminderService(self.store,config,Recorder()); self.services.append(s); self.store.reminder_service=s
        return s

    def payload(self,**changes):
        return dict(pid=1,title='Nouvelle mission',description='Consignes précises',assignee=3,
            start=NOW.date().isoformat(),end=(NOW.date()+timedelta(days=10)).isoformat(),
            status='À faire',progress=0,reminder_days=3,reminder_interval_days=1,alert_now=False) | changes

    def create(self,at=NOW,token='2',**changes):
        with patch('task_mail.datetime') as clock:
            clock.now.return_value=at
            return self.store.save_task(token,self.payload(**changes))['id']

    def rows(self):
        with self.store.connect() as c: return [dict(r) for r in c.execute('SELECT * FROM mail_outbox ORDER BY id')]

    def task(self,tid):
        with self.store.connect() as c: return dict(c.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone())

    def edit(self,tid,**changes):
        data=self.task(tid); data.update(changes)
        return self.store.save_task('2',data,tid)

    def error(self,status,fn):
        with self.assertRaises(Error) as cm: fn()
        self.assertEqual(cm.exception.status,status,str(cm.exception))

    def test_initial_alert_at_creation_before_hour_and_outside_reminder_window(self):
        s=self.service(hour=23); tid=self.create(alert_now=True)
        self.assertEqual(s.generate(now=NOW)['count'],0)
        self.assertEqual((self.rows()[0]['kind'],self.rows()[0]['status']),('creation',PENDING))
        s.dispatch(now=NOW)
        self.assertEqual(self.rows()[0]['status'],ACCEPTED)
        self.assertEqual(len(s.mailer.calls),1)
        recipient,subject,body=s.mailer.calls[0]
        self.assertEqual(recipient,'bruno@example.invalid'); self.assertIn('Nouvelle tâche',subject)
        for text in ('Nouvelle mission','Consignes précises','Préparation de l’audit',self.task(tid)['end']): self.assertIn(text,body)
        s.dispatch(now=NOW+timedelta(minutes=1)); self.assertEqual(len(s.mailer.calls),1)

    def test_unchecked_box_does_not_send_initial_mail(self):
        s=self.service(); tid=self.create()
        self.assertEqual(self.rows(),[]); s.generate(now=NOW); s.dispatch(now=NOW)
        self.assertEqual(s.mailer.calls,[]); self.assertEqual(self.task(tid)['reminder_interval_days'],1)

    def test_initial_alert_suppresses_same_day_reminder(self):
        s=self.service(); self.create(alert_now=True,reminder_days=10)
        self.assertEqual(s.generate(now=NOW)['count'],0)
        s.dispatch(now=NOW)
        self.assertEqual(s.generate(now=NOW+timedelta(hours=2))['count'],0)
        s.dispatch(now=NOW+timedelta(hours=2)); self.assertEqual(len(s.mailer.calls),1)
        self.assertEqual(s.generate(now=(NOW+timedelta(days=1)).replace(hour=8))['count'],1)

    def test_interval_applies_in_window_and_continues_in_overdue_period(self):
        s=self.service(); self.create(end=(NOW.date()+timedelta(days=3)).isoformat(),reminder_interval_days=3)
        for day,expected in ((0,1),(1,0),(2,0),(3,1),(4,0),(5,0),(6,1)):
            now=NOW+timedelta(days=day)
            self.assertEqual(s.generate(now=now)['count'],expected,day)
            s.dispatch(now=now)
        self.assertEqual(len(s.mailer.calls),3); self.assertIn('Retard',s.mailer.calls[-1][1])

    def test_initial_and_repeated_mails_keep_interval_and_reminder_start(self):
        s=self.service(); self.create(alert_now=True,reminder_interval_days=7)
        s.dispatch(now=NOW)
        for day in range(1,7): self.assertEqual(s.generate(now=NOW+timedelta(days=day))['count'],0)
        self.assertEqual(s.generate(now=NOW+timedelta(days=7))['count'],1)
        s.dispatch(now=NOW+timedelta(days=7))
        self.assertEqual(s.generate(now=NOW+timedelta(days=10))['count'],0)
        self.assertEqual(s.generate(now=NOW+timedelta(days=14))['count'],1)

    def test_outlook_claims_initial_before_hour_once_with_no_duplicate(self):
        s=self.service(provider='outlook',hour=23); tid=self.create(alert_now=True,reminder_days=10,reminder_interval_days=3)
        job=s.claim_outlook(now=NOW)['job']; self.assertEqual(job['recipient'],'bruno@example.invalid')
        self.assertIsNone(s.claim_outlook(now=NOW)['job'])
        s.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertEqual(self.rows()[0]['status'],OUTLOOK_ACCEPTED)
        self.assertIsNone(s.claim_outlook(now=NOW.replace(hour=23))['job'])
        self.assertIsNone(s.claim_outlook(now=(NOW+timedelta(days=2)).replace(hour=23))['job'])
        next_job=s.claim_outlook(now=(NOW+timedelta(days=3)).replace(hour=23))['job']
        self.assertIsNotNone(next_job); self.assertEqual(len(self.rows()),2)
        self.assertEqual(self.task(tid)['reminder_interval_days'],3)

    def test_creation_waiting_offline_survives_restart_and_uses_delivery_day(self):
        s=self.service(provider='outlook'); self.create(alert_now=True,reminder_days=10,reminder_interval_days=2)
        self.assertEqual(s.generate(now=NOW)['count'],0); s.close()
        s=self.service(provider='outlook')
        delivered=(NOW+timedelta(days=1)).replace(hour=7)
        job=s.claim_outlook(now=delivered)['job']; self.assertIsNotNone(job)
        self.assertEqual(self.rows()[0]['day'],delivered.date().isoformat())
        s.finish_outlook(dict(id=job['id'],claim=job['claim'],state='accepted'))
        self.assertEqual(s.generate(now=NOW+timedelta(days=2))['count'],0)
        self.assertEqual(s.generate(now=NOW+timedelta(days=3))['count'],1)
        self.assertEqual(sum(r['kind']=='creation' for r in self.rows()),1)

    def test_creation_does_not_release_regular_reminders_before_their_hour(self):
        s=self.service(); self.create(end=NOW.date().isoformat())
        s.generate(now=NOW); s.config.hour=23
        self.create(alert_now=True); s.dispatch(now=NOW)
        self.assertEqual(len(s.mailer.calls),1); self.assertIn('Nouvelle tâche',s.mailer.calls[0][1])
        self.assertEqual([r['status'] for r in self.rows()],[PENDING,ACCEPTED])
        s.dispatch(now=NOW.replace(hour=23)); self.assertEqual(len(s.mailer.calls),2)

    def test_uncertain_initial_is_not_replayed_after_restart(self):
        s=self.service(provider='outlook'); self.create(alert_now=True,reminder_days=10,reminder_interval_days=3)
        self.assertIsNotNone(s.claim_outlook(now=NOW)['job']); s.close()
        s=self.service(provider='outlook')
        self.assertIsNone(s.claim_outlook(now=NOW)['job'])
        self.assertEqual(self.rows()[0]['status'],UNCERTAIN); self.assertEqual(len(self.rows()),1)
        self.assertIsNone(s.claim_outlook(now=NOW+timedelta(days=2))['job'])
        self.assertIsNotNone(s.claim_outlook(now=NOW+timedelta(days=3))['job'])
        self.assertEqual(sum(r['kind']=='creation' for r in self.rows()),1)

    def test_unavailable_mail_configuration_does_not_silently_discard_alert(self):
        s=self.service(); s.config.mode='error'; s.config.error='Essai de panne'
        self.error(503,lambda:self.create(alert_now=True))
        self.assertEqual(self.rows(),[])
        self.assertIsInstance(self.create(alert_now=False),int)

    def test_initial_payload_refreshes_edits_without_creating_another_alert(self):
        s=self.service(); tid=self.create(alert_now=True)
        self.edit(tid,title='Mission corrigée',description='Consignes corrigées',end=(NOW.date()+timedelta(days=12)).isoformat())
        s.dispatch(now=NOW)
        self.assertEqual(len(s.mailer.calls),1); self.assertIn('Mission corrigée',s.mailer.calls[0][1])
        self.assertIn('Consignes corrigées',s.mailer.calls[0][2]); self.assertIn(self.task(tid)['end'],s.mailer.calls[0][2])
        self.assertEqual(len(self.rows()),1)
        self.error(400,lambda:self.edit(tid,alert_now=True))

    def test_closed_archived_deactivated_reassigned_or_changed_email_cancels_initial(self):
        changes=("UPDATE tasks SET status='Terminée' WHERE id=?",
                 'UPDATE tasks SET archived=1 WHERE id=?',
                 'UPDATE tasks SET assignee=2 WHERE id=?',
                 'UPDATE processes SET archived=1 WHERE id=1',
                 'UPDATE users SET active=0 WHERE id=3',
                 "UPDATE users SET email='other@example.test' WHERE id=3",
                 'DELETE FROM members WHERE pid=1 AND uid=3')
        for sql in changes:
            with self.subTest(sql=sql):
                s=self.service(hour=23); tid=self.create(alert_now=True)
                with self.store.connect() as c: c.execute(sql,(tid,) if '?' in sql else ())
                s.dispatch(now=NOW)
                self.assertEqual(self.rows()[-1]['status'],CANCELED); self.assertEqual(s.mailer.calls,[])
                s.close()
                with self.store.connect() as c:
                    c.execute('DELETE FROM mail_outbox')
                    c.execute("UPDATE tasks SET status='Terminée'")
                    c.execute('UPDATE processes SET archived=0 WHERE id=1')
                    c.execute("UPDATE users SET active=1,email='bruno@example.invalid' WHERE id=3")
                    c.execute('INSERT OR IGNORE INTO members VALUES(1,3)')

    def test_test_mode_redirects_creation_notification(self):
        s=self.service(mode='test'); self.create(alert_now=True)
        s.dispatch(now=NOW)
        self.assertEqual(s.mailer.calls[0][0],'test@example.test')
        self.assertIn('[TEST]',s.mailer.calls[0][1]); self.assertIn('bruno@example.invalid',s.mailer.calls[0][2])

    def test_invalid_fields_or_address_roll_back_task_and_mail_together(self):
        s=self.service()
        with self.store.connect() as c: initial=c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        for value in (0,-1,366,1.5,True,'incorrect'):
            self.error(400,lambda:self.create(alert_now=True,reminder_interval_days=value))
        self.error(400,lambda:self.create(alert_now='oui'))
        with self.store.connect() as c: c.execute("UPDATE users SET email='' WHERE id=3")
        self.error(400,lambda:self.create(alert_now=True))
        with self.store.connect() as c: self.assertEqual(c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0],initial)
        self.assertEqual(self.rows(),[]); self.assertEqual(s.mailer.calls,[])

    def test_failure_after_queue_insert_rolls_back_entire_creation(self):
        self.service()
        with self.store.connect() as c: initial=c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        with patch.object(self.store,'audit',side_effect=RuntimeError('Echec fictif du journal')):
            with self.assertRaises(RuntimeError): self.create(alert_now=True)
        self.assertEqual(self.rows(),[])
        with self.store.connect() as c: self.assertEqual(c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0],initial)

    def test_old_client_edits_keep_interval_and_collaborator_cannot_change_it(self):
        self.service(); tid=self.create(reminder_interval_days=4)
        data=self.task(tid); data.pop('reminder_interval_days'); data.update(title='Ancien client')
        self.store.save_task('2',data,tid)
        self.assertEqual(self.task(tid)['reminder_interval_days'],4)
        self.error(403,lambda:self.store.save_task('3',dict(version=self.task(tid)['version'],reminder_interval_days=1),tid))
        self.error(403,lambda:self.create(token='4',alert_now=True))

    def test_increasing_interval_cancels_an_early_pending_reminder(self):
        s=self.service(); tid=self.create(reminder_days=10)
        s.generate(now=NOW); s.dispatch(now=NOW)
        tomorrow=NOW+timedelta(days=1); self.assertEqual(s.generate(now=tomorrow)['count'],1)
        self.edit(tid,reminder_interval_days=3); s.dispatch(now=tomorrow)
        self.assertEqual(self.rows()[-1]['status'],CANCELED); self.assertEqual(len(s.mailer.calls),1)
        self.assertEqual(s.generate(now=NOW+timedelta(days=3))['count'],1)

    def test_simulation_never_replays_initial_alert_when_switching_to_live(self):
        s=self.service(mode='simulation'); self.create(alert_now=True,reminder_days=10,reminder_interval_days=3)
        self.assertEqual(s.generate(now=NOW)['count'],0)
        self.assertEqual(s.generate(now=NOW+timedelta(days=2))['count'],0)
        self.assertEqual(s.generate(now=NOW+timedelta(days=3))['count'],1)
        self.assertEqual(self.rows(),[]); self.assertEqual(s.mailer.calls,[]); s.close()
        s=self.service(); s.generate(now=NOW)
        self.assertTrue(self.rows()); self.assertTrue(all(r['kind']=='reminder' for r in self.rows()))

    def test_additive_upgrade_keeps_old_tasks_daily_and_does_not_create_alerts(self):
        s=self.service(); tid=self.create(reminder_days=10)
        s.generate(now=NOW); s.close()
        with self.store.connect() as c:
            c.execute('ALTER TABLE tasks DROP COLUMN reminder_interval_days')
            c.execute('ALTER TABLE mail_outbox DROP COLUMN kind')
            expected=[tuple(r) for r in c.execute('SELECT id,pid,title,status,progress,version FROM tasks ORDER BY id')]
        self.store=Store(self.tmp.name); s=self.service()
        with self.store.connect() as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT id,pid,title,status,progress,version FROM tasks ORDER BY id')],expected)
            self.assertEqual({r[0] for r in c.execute('SELECT reminder_interval_days FROM tasks')},{1})
        self.assertEqual(len(self.rows()),1); self.assertEqual(self.rows()[0]['kind'],'reminder')
        self.assertEqual(self.task(tid)['reminder_interval_days'],1)
