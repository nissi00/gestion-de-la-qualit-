"""Rappels Microsoft 365 : aucun accès réseau, aucune donnée d’entreprise."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mailer
from backup import backup
from core import Store, Error
from mailer import MailConfig, GraphMailer, MailError
from reminder_service import ReminderService, PENDING, SENDING, ACCEPTED, FAILED, UNCERTAIN, CANCELED

GUID = '12345678-1234-1234-1234-123456789abc'
NOW = datetime(2026, 11, 4, 9, 0, tzinfo=timezone(timedelta(hours=1)))


def configuration(mode='live', **changes):
    return replace(MailConfig(mode=mode, tenant=GUID, client=GUID,
                              sender='sender@example.test', test_recipient='test@example.test',
                              secret='fake-test-secret'), **changes)


class Response(io.BytesIO):
    def __init__(self, payload=b'', status=200):
        super().__init__(json.dumps(payload).encode() if isinstance(payload, dict) else payload)
        self.status = status


class Opener:
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def open(self, request, timeout):
        self.calls.append(request)
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result


def http_error(code, headers=None):
    return HTTPError('https://example.test', code, 'test', headers or {}, None)


class GraphTests(unittest.TestCase):
    def test_acceptance_payload_token_cached_and_no_secret_in_repr(self):
        opener = Opener(Response({'access_token': 'token', 'expires_in': 3600}), Response(status=202), Response(status=202))
        config = configuration()
        client = GraphMailer(config, opener)
        client.send('alice@example.test', 'Sujet é', 'Bonjour')
        client.send('bruno@example.test', 'Autre', 'Texte')
        self.assertEqual(len(opener.calls), 3)
        token = opener.calls[0]
        self.assertEqual(parse_qs(token.data.decode())['client_secret'], [config.secret])
        self.assertEqual(token.full_url, f'https://login.microsoftonline.com/{GUID}/oauth2/v2.0/token')
        message = json.loads(opener.calls[1].data)
        self.assertEqual(message['message']['toRecipients'], [{'emailAddress': {'address': 'alice@example.test'}}])
        self.assertTrue(message['saveToSentItems'])
        self.assertEqual(opener.calls[1].get_header('Authorization'), 'Bearer token')
        self.assertNotIn(config.secret, repr(config))
        self.assertNotIn('secret', config.public())

    def test_test_mode_refuses_any_other_recipient_before_network(self):
        opener = Opener()
        client = GraphMailer(configuration('test'), opener)
        with self.assertRaises(MailError):
            client.send('alice@example.test', 's', 'b')
        self.assertEqual(opener.calls, [])
        with self.assertRaises(MailError):
            GraphMailer(MailConfig(), opener).send('alice@example.test', 's', 'b')

    def test_authentication_errors_are_retryable_only_before_submission(self):
        for failure, kind in [(URLError('offline'), 'retry'), (http_error(503), 'retry'), (http_error(400), 'failed'), (Response({'access_token': ''}), 'retry')]:
            with self.subTest(failure=str(failure)):
                opener = Opener(failure)
                with self.assertRaises(MailError) as caught:
                    GraphMailer(configuration(), opener).send('alice@example.test', 's', 'b')
                self.assertEqual(caught.exception.kind, kind)
                self.assertEqual(len(opener.calls), 1)
                self.assertNotIn('fake-test-secret', str(caught.exception))

    def test_unauthorized_invalidates_token_and_next_attempt_reauthenticates(self):
        opener = Opener(Response({'access_token': 'old'}), http_error(401), Response({'access_token': 'new'}), Response(status=202))
        client = GraphMailer(configuration(), opener)
        with self.assertRaises(MailError) as caught:
            client.send('alice@example.test', 's', 'b')
        self.assertEqual(caught.exception.kind, 'retry')
        self.assertEqual(client.token, '')
        client.send('alice@example.test', 's', 'b')
        self.assertEqual(opener.calls[-1].get_header('Authorization'), 'Bearer new')

    def test_rate_limit_honors_bounded_retry_after(self):
        for header, delay in [('120', 120), ('1', 60), ('999999', 86400), ('bad', 300)]:
            with self.subTest(header=header):
                opener = Opener(Response({'access_token': 'token'}), http_error(429, {'Retry-After': header}))
                with self.assertRaises(MailError) as caught:
                    GraphMailer(configuration(), opener).send('alice@example.test', 's', 'b')
                self.assertEqual((caught.exception.kind, caught.exception.delay), ('retry', delay))

    def test_send_5xx_timeout_and_unexpected_success_are_uncertain(self):
        for failure in [http_error(500), http_error(503), http_error(408), URLError('timeout'), TimeoutError(), Response(status=200)]:
            with self.subTest(failure=str(failure)):
                opener = Opener(Response({'access_token': 'token'}), failure)
                with self.assertRaises(MailError) as caught:
                    GraphMailer(configuration(), opener).send('alice@example.test', 's', 'b')
                self.assertEqual(caught.exception.kind, 'uncertain')
                self.assertEqual(len(opener.calls), 2)

    def test_configuration_validation_and_no_redirect(self):
        for config in [configuration(mode='unknown'), configuration(tenant='invalid'), configuration(hour=True), configuration(hour=24), configuration(secret=''), configuration('test', test_recipient='invalid')]:
            with self.subTest(config=repr(config)), self.assertRaises(ValueError):
                config.validate()
        self.assertIsNone(mailer.NoRedirect().redirect_request(None, None, None))


class RecordingMailer:
    def __init__(self, failure=None, callback=None):
        self.calls, self.failure, self.callback = [], failure, callback

    def send(self, *args):
        self.calls.append(args)
        if self.callback:
            self.callback()
        if self.failure:
            raise self.failure


class ReminderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory()
        Store(cls.template.name, demo=True)

    @classmethod
    def tearDownClass(cls):
        cls.template.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        shutil.copytree(self.template.name, self.tmp.name, dirs_exist_ok=True)
        self.store = Store(self.tmp.name)
        self.services = []
        with self.store.connect() as c:
            c.execute("UPDATE tasks SET status='Terminée'")
            self.tid = c.execute('''INSERT INTO tasks(pid,title,description,assignee,start,end,status,progress,reminder_days)
                VALUES(1,'Contrôle','Consigne',3,?,?,'À faire',0,3)''',
                (str(NOW.date() - timedelta(days=2)), str(NOW.date()))).lastrowid

    def tearDown(self):
        for service in self.services:
            service.close()
        self.tmp.cleanup()

    def service(self, mode='live', recorder=None, **changes):
        service = ReminderService(self.store, configuration(mode, **changes), recorder or RecordingMailer())
        self.services.append(service)
        return service

    def row(self):
        with self.store.connect() as c:
            return dict(c.execute('SELECT * FROM mail_outbox ORDER BY id LIMIT 1').fetchone())

    def execute(self, sql, params=()):
        with self.store.connect() as c:
            c.execute(sql, params)

    def test_daily_dedup_hour_timezone_and_additive_simulations(self):
        self.store.simulate_reminders()
        with self.store.connect() as c:
            simulated = c.execute('SELECT COUNT(*) FROM reminders').fetchone()[0]
        service = self.service()
        self.assertEqual(service.generate(now=NOW.replace(hour=7)), {'count': 0, 'mode': 'live'})
        self.assertEqual(service.generate(now=NOW), {'count': 1, 'mode': 'live'})
        self.assertEqual(service.generate(now=NOW)['count'], 0)
        self.assertEqual(service.generate(now=NOW + timedelta(days=1))['count'], 1)
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM reminders').fetchone()[0], simulated)
        self.assertEqual(self.row()['day'], '2026-11-04')

    def test_generation_requires_admin_when_user_initiated(self):
        token = self.store.login(dict(username='bruno', password='Demo-2026!'))['token']
        service = self.service()
        with self.assertRaises(Error) as caught:
            service.generate(token, NOW)
        self.assertEqual(caught.exception.status, 403)
        admin = self.store.login(dict(username='admin', password='Demo-2026!'))['token']
        self.assertEqual(service.generate(admin, NOW)['count'], 1)

    def test_only_assigned_authorized_user_gets_one_reminder(self):
        service = self.service()
        self.execute('DELETE FROM members WHERE pid=1 AND uid=3')
        self.assertEqual(service.generate(now=NOW)['count'], 0)
        self.execute('UPDATE tasks SET assignee=2 WHERE id=?', (self.tid,))
        self.execute('DELETE FROM members WHERE pid=1 AND uid=2')
        self.assertEqual(service.generate(now=NOW)['count'], 1)  # coordinateur
        self.execute('UPDATE tasks SET assignee=1 WHERE id=?', (self.tid,))
        self.assertEqual(service.generate(now=NOW)['count'], 1)  # administrateur
        service.dispatch(now=NOW)
        self.assertEqual(len(service.mailer.calls), 1)
        self.assertEqual(service.mailer.calls[0][0], 'admin@example.invalid')

    def test_test_mode_redirects_without_sending_to_responsible(self):
        service = self.service('test')
        service.generate(now=NOW)
        service.dispatch(now=NOW)
        row = self.row()
        self.assertEqual(row['original_recipient'], 'bruno@example.invalid')
        self.assertEqual(row['recipient'], 'test@example.test')
        self.assertIn('[TEST]', row['subject'])
        self.assertIn('bruno@example.invalid', row['body'])
        self.assertEqual(service.mailer.calls[0][0], 'test@example.test')
        self.assertEqual(row['status'], ACCEPTED)

    def test_invalid_responsible_address_records_failure_without_post(self):
        self.execute("UPDATE users SET email='invalid' WHERE id=3")
        service = self.service('test')
        service.generate(now=NOW)
        service.dispatch(now=NOW)
        self.assertEqual(self.row()['status'], FAILED)
        self.assertEqual(self.row()['attempts'], 0)
        self.assertEqual(service.mailer.calls, [])

    def test_pending_canceled_when_task_or_account_changes(self):
        changes = [
            ("UPDATE tasks SET status='Terminée' WHERE id=?", (self.tid,)),
            ("UPDATE tasks SET status='Annulée' WHERE id=?", (self.tid,)),
            ('UPDATE tasks SET assignee=2 WHERE id=?', (self.tid,)),
            ("UPDATE tasks SET end='2026-11-05' WHERE id=?", (self.tid,)),
            ('DELETE FROM members WHERE pid=1 AND uid=3', ()),
            ("UPDATE users SET email='new@example.test' WHERE id=3", ()),
            ('UPDATE tasks SET reminder_days=0,end=? WHERE id=?', ('2026-11-06', self.tid))]
        for sql, params in changes:
            with self.subTest(sql=sql):
                service = self.service()
                service.generate(now=NOW)
                self.execute(sql, params)
                service.dispatch(now=NOW)
                self.assertEqual(self.row()['status'], CANCELED)
                self.assertEqual(service.mailer.calls, [])
                service.close()
                # Restaurer uniquement les données du cas suivant.
                self.execute('DELETE FROM mail_outbox')
                self.execute("UPDATE tasks SET assignee=3,status='À faire',end=?,reminder_days=3 WHERE id=?", (str(NOW.date()), self.tid))
                self.execute("UPDATE users SET email='bruno@example.invalid' WHERE id=3")
                self.execute('INSERT OR IGNORE INTO members VALUES(1,3)')

    def test_stale_day_and_changed_mode_sender_or_test_recipient_cancel(self):
        for change in ['day', 'mode', 'sender', 'recipient']:
            with self.subTest(change=change):
                service = self.service('test')
                service.generate(now=NOW)
                if change == 'mode':
                    service.config.mode = 'live'
                elif change == 'sender':
                    service.config.sender = 'other@example.test'
                elif change == 'recipient':
                    service.config.test_recipient = 'other@example.test'
                service.dispatch(now=NOW + timedelta(days=1) if change == 'day' else NOW)
                self.assertEqual(self.row()['status'], CANCELED)
                self.assertFalse(service.mailer.calls)
                service.close()
                self.execute('DELETE FROM mail_outbox')

    def test_claim_committed_before_network_and_no_sqlite_lock_during_post(self):
        def during_send():
            with self.store.connect() as c:
                row = c.execute('SELECT status,attempts FROM mail_outbox').fetchone()
                self.assertEqual(tuple(row), (SENDING, 1))
                c.execute("UPDATE tasks SET description='Concurrent edit' WHERE id=?", (self.tid,))
        recorder = RecordingMailer(callback=during_send)
        service = self.service(recorder=recorder)
        service.generate(now=NOW)
        service.dispatch(now=NOW)
        service.dispatch(now=NOW)
        self.assertEqual(self.row()['status'], ACCEPTED)
        self.assertEqual(len(recorder.calls), 1)

    def test_transient_errors_delayed_and_capped_at_three_attempts(self):
        recorder = RecordingMailer(MailError('Throttled', 'retry', delay=120))
        service = self.service(recorder=recorder)
        service.generate(now=NOW)
        service.dispatch(now=NOW)
        self.assertEqual((self.row()['status'], self.row()['attempts']), (PENDING, 1))
        service.dispatch(now=NOW + timedelta(seconds=119))
        self.assertEqual(len(recorder.calls), 1)
        service.dispatch(now=NOW + timedelta(seconds=120))
        service.dispatch(now=NOW + timedelta(seconds=240))
        self.assertEqual((self.row()['status'], self.row()['attempts']), (FAILED, 3))
        service.dispatch(now=NOW + timedelta(hours=1))
        self.assertEqual(len(recorder.calls), 3)

    def test_uncertain_and_unexpected_failure_are_never_repeated(self):
        for failure in [MailError('Uncertain', 'uncertain'), RuntimeError('client died')]:
            with self.subTest(failure=str(failure)):
                recorder = RecordingMailer(failure)
                service = self.service(recorder=recorder)
                service.generate(now=NOW)
                service.dispatch(now=NOW)
                service.dispatch(now=NOW + timedelta(hours=1))
                self.assertEqual((self.row()['status'], self.row()['attempts']), (UNCERTAIN, 1))
                self.assertEqual(service.generate(now=NOW)['count'], 0)
                self.assertEqual(len(recorder.calls), 1)
                service.close()
                self.execute('DELETE FROM mail_outbox')

    def test_interrupted_sending_becomes_uncertain_only_after_acquiring_worker_lock(self):
        service = self.service()
        service.generate(now=NOW)
        self.execute('UPDATE mail_outbox SET status=?,attempts=1', (SENDING,))
        with self.assertRaises((Error, ValueError)):
            self.service()
        self.assertEqual(self.row()['status'], SENDING)
        service.close()
        resumed = self.service()
        self.assertEqual(self.row()['status'], UNCERTAIN)
        resumed.dispatch(now=NOW)
        self.assertFalse(resumed.mailer.calls)

    def test_other_process_cannot_dispatch_and_close_releases_lock(self):
        service = self.service()
        script = '''import sys
from core import Store, Error
from mailer import MailConfig
from reminder_service import ReminderService
try:
 s=ReminderService(Store(sys.argv[1]),MailConfig(mode='test',tenant=sys.argv[2],client=sys.argv[2],sender='s@example.test',test_recipient='t@example.test',secret='fake'),mailer=object())
except (Error, ValueError):
 sys.exit(23)
s.close()
'''
        command = [sys.executable, '-c', script, self.tmp.name, GUID]
        result = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 23, result.stderr)
        service.close()
        result = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_closed_worker_does_not_send_and_tick_preserves_order(self):
        service = self.service()
        service.generate(now=NOW)
        service.close()
        service.dispatch(now=NOW)
        self.assertFalse(service.mailer.calls)
        with mock.patch.object(service, 'generate') as generate, mock.patch.object(service, 'dispatch') as dispatch:
            calls = mock.Mock()
            calls.attach_mock(generate, 'generate')
            calls.attach_mock(dispatch, 'dispatch')
            service.tick()
            self.assertEqual(calls.mock_calls, [mock.call.generate(), mock.call.dispatch(stopping=None)])

    def test_configure_refuses_running_worker_before_prompt_or_secret_access(self):
        service = self.service()
        with mock.patch('builtins.input') as prompt, mock.patch('getpass.getpass') as password:
            with self.assertRaises(ValueError):
                mailer.configure(self.tmp.name)
            prompt.assert_not_called()
            password.assert_not_called()
        service.close()

    def test_email_edit_requires_admin_validates_and_audits_without_secret(self):
        bruno = self.store.login(dict(username='bruno', password='Demo-2026!'))['token']
        admin = self.store.login(dict(username='admin', password='Demo-2026!'))['token']
        with self.assertRaises(Error) as caught:
            self.store.update_email(bruno, 3, {'email': 'new@example.test'})
        self.assertEqual(caught.exception.status, 403)
        with self.assertRaises(Error):
            self.store.update_email(admin, 3, {'email': 'not an email'})
        self.store.update_email(admin, 3, {'email': 'new@example.test'})
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT email FROM users WHERE id=3').fetchone()[0], 'new@example.test')
            self.assertTrue(c.execute("SELECT 1 FROM audit WHERE action LIKE '%bruno%'").fetchone())

    def test_backup_excludes_private_mail_configuration_and_secret(self):
        root = Path(self.tmp.name) / 'mail-private'
        root.mkdir()
        (root / 'mail-config.json').write_text('{"secret":"DO-NOT-EXPORT"}')
        (root / 'mail-secret-fake.bin').write_bytes(b'DO-NOT-EXPORT')
        archive = Path(self.tmp.name) / 'snapshot.zip'
        backup(self.tmp.name, archive)
        with zipfile.ZipFile(archive) as zipped:
            self.assertFalse(any('mail-private' in name for name in zipped.namelist()))
            for name in zipped.namelist():
                self.assertNotIn(b'DO-NOT-EXPORT', zipped.read(name))


class ConfigurationTests(unittest.TestCase):
    def test_missing_config_defaults_simulation_and_plaintext_secret_never_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(mailer.load_config(directory).mode, 'simulation')
            root = Path(directory) / 'mail-private'
            root.mkdir()
            (root / 'mail-config.json').write_text(json.dumps(dict(mode='live', tenant=GUID, client=GUID,
                sender='sender@example.test', secret='plaintext-not-allowed', secret_file='../secret.bin')))
            result = mailer.load_config(directory)
            self.assertEqual(result.mode, 'error')
            self.assertEqual(result.secret, '')
            self.assertNotIn('plaintext-not-allowed', result.error)
            for malformed in [[], {'mode': ['live']}, {'mode': 'test', 'tenant': 123}, {'mode': 'simulation', 'hour': None}]:
                with self.subTest(malformed=malformed):
                    (root / 'mail-config.json').write_text(json.dumps(malformed))
                    self.assertEqual(mailer.load_config(directory).mode, 'error')
            secret_file = 'mail-secret-' + 'a' * 32 + '.bin'
            (root / secret_file).write_bytes(b'encrypted-placeholder')
            for field in ['tenant', 'client', 'sender', 'secret_file']:
                malformed = dict(mode='live', tenant=GUID, client=GUID,
                                 sender='sender@example.test', secret_file=secret_file)
                malformed[field] = 123
                with self.subTest(field=field), mock.patch.object(mailer, 'crypt_secret', return_value=b'fake-secret'):
                    (root / 'mail-config.json').write_text(json.dumps(malformed))
                    self.assertEqual(mailer.load_config(directory).mode, 'error')

    @unittest.skipUnless(os.name == 'nt', 'DPAPI et DACL réelles réservées à Windows')
    def test_windows_dpapi_roundtrip_private_acl_and_configure_without_plaintext_secret(self):
        secret = 'Fake-local-secret-à-ç'
        encrypted = mailer.crypt_secret(secret.encode())
        self.assertNotIn(secret.encode(), encrypted)
        self.assertEqual(mailer.crypt_secret(encrypted, decrypt=True).decode(), secret)
        with tempfile.TemporaryDirectory() as directory:
            answers = ['test', GUID, GUID, 'sender@example.test', 'test@example.test', '8']
            with mock.patch('builtins.input', side_effect=answers), mock.patch('getpass.getpass', return_value=secret), mock.patch('builtins.print'):
                mailer.configure(directory)
            root = Path(directory) / 'mail-private'
            raw = (root / 'mail-config.json').read_text()
            self.assertNotIn(secret, raw)
            loaded = mailer.load_config(directory)
            self.assertEqual((loaded.mode, loaded.secret), ('test', secret))
            # Inspection réelle de la DACL : seules SYSTEM et l’identité actuelle ont accès.
            script = '$a=Get-Acl -LiteralPath $env:TP_MAIL_TEST_PATH; ConvertTo-Json -Compress @{protected=$a.AreAccessRulesProtected; identities=@($a.Access | ForEach-Object {$_.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value})}'
            result = subprocess.run([shutil.which('pwsh') or 'powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], capture_output=True, text=True, check=True, env=dict(os.environ, TP_MAIL_TEST_PATH=str(root)))
            acl = json.loads(result.stdout)
            self.assertTrue(acl['protected'])
            self.assertIn('S-1-5-18', acl['identities'])
            self.assertEqual(len(set(acl['identities'])), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
