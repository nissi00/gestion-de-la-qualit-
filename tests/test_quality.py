"""Règles du registre, sans documents métier ni données du classeur source."""
import copy
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Error, Store, digest
from quality import QualityStore, default_settings, next_index


class QualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.TemporaryDirectory()
        store = Store(cls.template.name)
        cls.q = QualityStore(store)
        with store.connect() as c:
            for uid in range(1, 5):
                c.execute('INSERT INTO users(id,username,name,email,password,admin) VALUES(?,?,?,?,?,?)',
                          (uid, 'compte' + str(uid), 'Compte de test ' + str(uid), '', digest('Test-password-2026!'), uid == 1))
            for pid, owner in ((1, 2), (2, 4), (3, 2)):
                c.execute('INSERT INTO processes(id,title,kind,description,owner_id) VALUES(?,?,?,?,?)',
                          (pid, 'Espace de test ' + str(pid), 'Projet', '', owner))
                c.execute('INSERT INTO members(pid,uid) VALUES(?,?)', (pid, owner))
            c.execute('INSERT INTO members(pid,uid) VALUES(1,3)')

    @classmethod
    def tearDownClass(cls):
        cls.template.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        shutil.copytree(self.template.name, self.tmp.name, dirs_exist_ok=True)
        self.s = Store(self.tmp.name)
        self.q = QualityStore(self.s)
        self.tokens = {}
        for uid in range(1, 5):
            token = 'session-test-' + str(uid)
            self.s.sessions[token] = (uid, time.monotonic() + 3600)
            self.tokens[uid] = token
        self.admin, self.owner, self.member, self.other = (self.tokens[i] for i in range(1, 5))

    def tearDown(self):
        self.tmp.cleanup()

    def error(self, code, fn):
        with self.assertRaises(Error) as cm:
            fn()
        self.assertEqual(cm.exception.status, code, str(cm.exception))

    def create(self, pid=1, token=None, **changes):
        data = dict(doc_type='PR', process_code='SMQ', title='Fiche de test')
        data.update(changes)
        return self.q.save_document(token or self.member, pid, data)['document']

    def revision(self, doc, **changes):
        data = dict(version=doc['version'], indice='B', effect_date='2026-01-01',
                    status='En vigueur', nature='Modification déclarée', reason='Révision',
                    writer='Rédaction déclarée', approver='Approbation déclarée')
        data.update(changes)
        return data

    def payload(self, **changes):
        result = dict(settings=default_settings(), documents=[dict(
            doc_type='PR', process_code='SMQ', number=12, reference='PR-SMQ-012',
            title='Fiche importée de test', indice='C', effect_date='2024-02-29',
            status='En vigueur', classification='Interne', writer='', approver='', location='')],
            history=[dict(reference='PR-SMQ-012', indice=i, effect_date=d, nature='Historique déclaré',
                          reason='Révision', writer='', approver='')
                     for i, d in [('A', '2022-01-01'), ('B', '2023-01-01'), ('C', '2024-02-29')]])
        result.update(changes)
        return result

    def count(self, table, pid=1):
        with self.s.connect() as c:
            return c.execute(f'SELECT COUNT(*) FROM {table} WHERE pid=?', (pid,)).fetchone()[0]

    def test_generic_defaults_are_independent_and_have_source_codes(self):
        settings = default_settings()
        self.assertEqual(len(settings['catalogs']['processes']), 23)
        self.assertEqual(len(settings['catalogs']['types']), 7)
        self.assertIn('R&D', {r['code'] for r in settings['catalogs']['processes']})
        self.assertIn('En vérification', settings['catalogs']['statuses'])
        self.assertNotIn('En validation', settings['catalogs']['statuses'])
        self.assertEqual(settings['catalogs']['people'], [])
        labels = {r['code']: r['label'] for key in ('processes', 'types') for r in settings['catalogs'][key]}
        for code, expected in {'ETAG': 'Étalonnage Générateur', 'FORM': 'Formation Externe',
                               'VPC': 'Vente de produits catalogue', 'IT': 'Instruction de Travail',
                               'FOR': 'Formulaire / Trame', 'REG': 'Registre',
                               'RSE': 'RSE', 'SMQ': 'SMQ', 'ADM': 'Administratif / Finance'}.items():
            self.assertEqual(labels[code], expected)
        settings['catalogs']['types'].clear()
        self.assertEqual(len(default_settings()['catalogs']['types']), 7)

    def test_next_index_matches_declared_rules(self):
        for value, expected in [('A', 'B'), ('Z', 'AA'), ('AA', ''), ('AZ', ''), ('ZZ', ''),
                                ('0', '1'), ('009', '10'), ('a', 'B'), ('A1', ''), ('', ''), (None, '')]:
            self.assertEqual(next_index(value), expected)

    def test_read_empty_is_pure_and_space_remains_deletable(self):
        with self.s.connect() as c:
            self.assertEqual(c.execute('SELECT total_changes()').fetchone()[0], 0)
        snapshot = self.q.snapshot(self.owner, 3)
        self.assertEqual(snapshot['documents'], [])
        self.assertTrue(snapshot['can_manage'])
        for table in ('quality_settings', 'quality_documents', 'quality_history', 'quality_references', 'audit'):
            self.assertEqual(self.count(table, 3), 0)
        self.assertEqual(len(snapshot['next_numbers']), 23 * 7)
        self.s.delete_process(self.owner, 3)

    def test_permissions_and_space_isolation(self):
        self.error(401, lambda: self.q.snapshot('', 1))
        self.assertFalse(self.q.snapshot(self.other, 1)['can_edit'])
        self.error(403, lambda: self.create(pid=2))
        doc = self.create()
        self.error(404, lambda: self.q.save_document(self.admin, 2, dict(version=1, title='Autre'), doc['id']))
        self.error(404, lambda: self.q.revise_document(self.admin, 2, doc['id'], self.revision(doc)))
        self.assertFalse(self.q.snapshot(self.member, 1)['can_manage'])
        self.assertTrue(self.q.snapshot(self.member, 1)['can_edit'])
        self.error(403, lambda: self.q.save_settings(self.member, 1, default_settings()))
        self.error(403, lambda: self.q.import_register(self.member, 1, self.payload()))
        self.q.save_settings(self.owner, 1, default_settings())

    def test_password_and_deactivated_session_are_respected(self):
        with self.s.connect() as c:
            c.execute('UPDATE users SET must_change_password=1 WHERE id=3')
        self.error(428, lambda: self.q.snapshot(self.member, 1))
        self.error(428, lambda: self.create())
        with self.s.connect() as c:
            c.execute('UPDATE users SET active=0 WHERE id=3')
        self.error(401, lambda: self.q.snapshot(self.member, 1))

    def test_archive_blocks_every_write_but_retains_manager_flag(self):
        doc = self.create()
        self.s.archive_process(self.admin, 1, {'archived': True})
        snapshot = self.q.snapshot(self.owner, 1)
        self.assertTrue(snapshot['can_manage'])
        self.assertFalse(snapshot['can_edit'])
        self.error(409, lambda: self.create())
        self.error(409, lambda: self.q.save_document(self.owner, 1, {'version': 1, 'title': 'Autre'}, doc['id']))
        self.error(409, lambda: self.q.revise_document(self.owner, 1, doc['id'], self.revision(doc)))
        self.error(409, lambda: self.q.save_settings(self.owner, 1, default_settings()))
        self.error(409, lambda: self.q.import_register(self.owner, 1, self.payload()))

    def test_creation_blank_optional_metadata_and_declared_names(self):
        doc = self.create(writer='Nom déclaré libre', approver='Autre nom déclaré')
        self.assertEqual(doc['reference'], 'PR-SMQ-001')
        self.assertEqual(doc['status'], 'En rédaction')
        self.assertEqual(doc['indice'], '')
        self.assertEqual(doc['effect_date'], '')
        self.assertEqual(doc['classification'], '')
        self.assertEqual(doc['review_alert'], '')
        self.assertEqual(doc['version'], 1)
        self.assertEqual(doc['writer'], 'Nom déclaré libre')
        partial = self.create(status='')
        self.assertEqual(partial['status'], '')
        self.q.save_document(self.member, 1, {'version': 1, 'status': ''}, partial['id'])

    def test_global_pair_numbering_persistent_after_obsolescence_and_restart(self):
        first = self.create()
        second = self.create(pid=2, token=self.other)
        self.assertEqual(second['reference'], 'PR-SMQ-002')
        self.q.save_document(self.member, 1, {'version': 1, 'status': 'Obsolète'}, first['id'])
        other = Store(self.tmp.name)
        other.sessions['token'] = (3, time.monotonic() + 100)
        third = QualityStore(other).save_document('token', 1, dict(doc_type='PR', process_code='SMQ', title='Suite'))
        self.assertEqual(third['reference'], 'PR-SMQ-003')
        different = self.create(doc_type='IT', process_code='R&D')
        self.assertEqual(different['reference'], 'IT-R&D-001')

    def test_confirmed_reference_change_reserves_alias_and_new_number(self):
        first = self.create(indice='A')
        self.create(doc_type='IT')
        data = dict(version=1, doc_type='IT')
        self.error(409, lambda: self.q.save_document(self.member, 1, data, first['id']))
        self.error(400, lambda: self.q.save_document(self.member, 1, {**data, 'confirm_reference_change': 'true'}, first['id']))
        changed = self.q.save_document(self.member, 1, {**data, 'confirm_reference_change': True}, first['id'])['document']
        self.assertEqual(changed['reference'], 'IT-SMQ-002')
        self.assertEqual(changed['indice'], 'A')
        history = self.q.snapshot(self.member, 1)['history']
        self.assertEqual(history[0]['old_reference'], 'PR-SMQ-001')
        self.assertEqual(history[0]['old_snapshot']['reference'], 'PR-SMQ-001')
        self.assertEqual(self.create()['reference'], 'PR-SMQ-002')
        settings = default_settings()
        settings['catalogs']['types'] = [r for r in settings['catalogs']['types'] if r['code'] != 'PR']
        self.error(409, lambda: self.q.save_settings(self.owner, 1, settings))

    def test_manual_reference_number_and_simple_indice_changes_rejected(self):
        self.error(400, lambda: self.create(number=10))
        doc = self.create(indice='A')
        for changes in ({'number': 12}, {'number': True}, {'reference': 'PR-SMQ-900'}, {'indice': 'B'}):
            self.error(400, lambda changes=changes: self.q.save_document(self.member, 1, {'version': 1, **changes}, doc['id']))
        self.assertEqual(self.q.snapshot(self.member, 1)['documents'][0]['version'], 1)

    def test_simple_review_effect_date_and_audit(self):
        doc = self.create(indice='A', effect_date='2020-01-01', status='En vigueur')
        changed = self.q.save_document(self.member, 1, dict(version=1, effect_date='2026-10-01'), doc['id'])['document']
        self.assertEqual(changed['indice'], 'A')
        self.assertEqual(doc['effect_date'], date.today().isoformat())
        self.assertEqual(changed['effect_date'], doc['effect_date'])
        self.assertEqual(self.count('quality_history'), 0)
        with self.s.connect() as c:
            row = c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual(row['uid'], 3)
        self.assertIn(doc['reference'], row['action'])
        self.assertTrue(row['created'])

    def test_version_is_required_and_stale_edit_or_revision_rejected(self):
        doc = self.create(indice='A')
        self.error(400, lambda: self.q.save_document(self.member, 1, {'title': 'Suite'}, doc['id']))
        self.error(400, lambda: self.q.save_document(self.member, 1, {'version': '1'}, doc['id']))
        self.q.save_document(self.member, 1, {'version': 1, 'title': 'Suite'}, doc['id'])
        self.error(409, lambda: self.q.save_document(self.member, 1, {'version': 1, 'title': 'Perdu'}, doc['id']))
        self.error(409, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc)))

    def test_concurrent_edits_keep_one_winner(self):
        doc = self.create()
        barrier, results = threading.Barrier(2), []
        def update(title):
            barrier.wait(timeout=3)
            try:
                self.q.save_document(self.member, 1, {'version': 1, 'title': title}, doc['id'])
                results.append('ok')
            except Error as exc:
                results.append(exc.status)
        threads = [threading.Thread(target=update, args=(v,)) for v in ('Premier', 'Second')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertCountEqual(results, ['ok', 409])

    def test_revision_keeps_unique_document_reference_classification_link(self):
        doc = self.create(indice='A', classification='Interne', location='https://example.invalid/fiche')
        revised = self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, indice='D'))['document']
        self.assertEqual(revised['id'], doc['id'])
        self.assertEqual(revised['reference'], doc['reference'])
        self.assertEqual(revised['classification'], 'Interne')
        self.assertEqual(revised['location'], doc['location'])
        self.assertEqual(revised['indice'], 'D')
        self.assertEqual(revised['version'], 2)
        self.assertEqual(self.count('quality_documents'), 1)
        history = self.q.snapshot(self.member, 1)['history'][0]
        self.assertEqual(history['actor_id'], 3)
        self.assertEqual(history['old_snapshot']['indice'], 'A')
        self.assertEqual(history['document_id'], doc['id'])

    def test_revision_required_fields_and_no_side_effect_on_failure(self):
        doc = self.create(indice='A')
        for key in ('indice', 'status', 'nature', 'reason', 'writer', 'approver'):
            self.error(400, lambda key=key: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, **{key: ''})))
        self.error(400, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, indice='A')))
        self.error(400, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, classification='Public')))
        with patch.object(self.q, '_history', side_effect=Error('Échec de journalisation')):
            self.error(400, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc)))
        saved = self.q.snapshot(self.member, 1)['documents'][0]
        self.assertEqual((saved['indice'], saved['version']), ('A', 1))
        self.assertEqual(self.count('quality_history'), 0)

    def test_revision_normalizes_new_indice_and_compares_without_case(self):
        doc = self.create(indice='a')
        self.error(400, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, indice='A')))
        self.error(400, lambda: self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, indice=' a ')))
        revised = self.q.revise_document(self.member, 1, doc['id'], self.revision(doc, indice=' b '))['document']
        self.assertEqual(revised['indice'], 'B')
        self.assertEqual(self.q.snapshot(self.member, 1)['history'][0]['indice'], 'B')

    def test_field_types_bounds_dates_and_unknown_catalog_values(self):
        for changes in ({'title': ''}, {'title': 'x' * 501}, {'writer': 'x' * 201}, {'location': 'x' * 2001},
                        {'indice': []},
                        {'status': 'Statut inconnu'}, {'classification': 'Inconnu'}, {'doc_type': 'ZZ'},
                        {'process_code': 'SMQ-INVALID'}, {'process_code': None}):
            self.error(400, lambda changes=changes: self.create(**changes))
        self.assertEqual(self.count('quality_documents'), 0)
        self.assertEqual(self.create()['number'], 1)


    def test_review_months_end_of_month_and_leap_year(self):
        settings = default_settings()
        settings['review_months'] = 1
        doc = self.q._render(dict(status='En vigueur',effect_date='2024-01-31'),settings)
        self.assertEqual(doc['review_date'], '2024-02-29')
        settings['review_months'] = 12
        changed = self.q._render(dict(status='En vigueur',effect_date='2024-02-29'),settings)
        self.assertEqual(changed['review_date'], '2025-02-28')

    def test_review_alerts_90_days_boundary_and_applicable_statuses(self):
        settings = default_settings()
        settings['review_months'] = 12
        self.q.save_settings(self.owner, 1, settings)
        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 1, 1)
        with patch('quality.date', FixedDate):
            for delta, alert in [(-1, 'En retard'), (0, '< 3 mois'), (90, '< 3 mois'), (91, 'OK')]:
                target = FixedDate.today() + timedelta(days=delta)
                effect = target.replace(year=target.year - 1).isoformat()
                doc = self.create(status='En vigueur')
                # Simule une date historique conservée lors d'un import.
                with self.s.connect() as c:c.execute('UPDATE quality_documents SET effect_date=? WHERE id=?',(effect,doc['id']))
                doc = self.q._render(dict(doc,effect_date=effect),settings)
                self.assertEqual(doc['review_alert'], alert)
            for status in ('En rédaction', 'En vérification', 'En approbation', 'Obsolète'):
                doc = self.create(effect_date='2020-01-01', status=status)
                self.assertEqual((doc['review_date'], doc['review_alert']), ('', ''))
            stats = self.q.snapshot(self.member, 1)['stats']
            self.assertEqual(stats['overdue'], 1)
            self.assertEqual(stats['due_soon'], 2)
            self.assertEqual(stats['total'], 8)

    def test_settings_strict_shape_and_prevent_used_classification_removal(self):
        self.create(classification='Interne')
        settings = default_settings()
        settings['catalogs']['classifications'].remove('Interne')
        self.error(409, lambda: self.q.save_settings(self.owner, 1, settings))
        for months in (0, True, '36', 1201):
            settings = default_settings()
            settings['review_months'] = months
            self.error(400, lambda: self.q.save_settings(self.owner, 1, settings))
        settings = default_settings()
        settings['catalogs']['types'].append(dict(code='PR', label='Doublon'))
        self.error(400, lambda: self.q.save_settings(self.owner, 1, settings))

    def test_import_preserves_three_history_rows_and_never_overwrites(self):
        result = self.q.import_register(self.owner, 1, self.payload())
        self.assertEqual((result['documents_imported'], result['history_imported']), (1, 3))
        snapshot = self.q.snapshot(self.member, 1)
        doc = snapshot['documents'][0]
        self.assertEqual((doc['reference'], doc['number'], doc['indice'], doc['effect_date']),
                         ('PR-SMQ-012', 12, 'C', '2024-02-29'))
        self.assertEqual({h['indice'] for h in snapshot['history']}, {'A', 'B', 'C'})
        self.assertTrue(all(h['actor_name'].startswith('Import Excel · ') for h in snapshot['history']))
        self.error(409, lambda: self.q.import_register(self.owner, 1, self.payload()))
        self.assertEqual(self.create()['reference'], 'PR-SMQ-013')

    def test_import_unknown_history_reserves_number_and_codes(self):
        payload = self.payload(documents=[], history=[dict(reference='PR-R&D-057', indice='A', effect_date='2023-01-01')])
        self.q.import_register(self.owner, 1, payload)
        row = self.q.snapshot(self.member, 1)['history'][0]
        self.assertIsNone(row['document_id'])
        self.assertEqual(self.create(process_code='R&D')['reference'], 'PR-R&D-058')
        self.error(409, lambda: self.q.import_register(self.owner, 1, self.payload()))

    def test_import_history_title_fallback_and_current_title_are_preserved(self):
        payload = self.payload()
        for row in payload['history']:
            row['title'] = 'Titre historique source'
        payload['history'].append(dict(reference='PR-R&D-057', indice='A',
                                       title='Titre source orphelin', effect_date='2023-01-01'))
        self.q.import_register(self.owner, 1, payload)
        snap = self.q.snapshot(self.member, 1)
        linked = [h for h in snap['history'] if h['document_id'] is not None]
        orphan = [h for h in snap['history'] if h['document_id'] is None]
        self.assertEqual(len(linked), 3)
        self.assertTrue(all(h['title'] == payload['documents'][0]['title'] for h in linked))
        self.assertEqual(orphan[0]['title'], 'Titre source orphelin')
        doc = snap['documents'][0]
        self.q.save_document(self.member, 1, {'version': 1, 'title': 'Titre actuel modifié'}, doc['id'])
        snap = self.q.snapshot(self.member, 1)
        self.assertTrue(all(h['title'] == 'Titre actuel modifié' for h in snap['history'] if h['document_id']))
        with self.s.connect() as c:
            self.assertEqual(c.execute('SELECT title FROM quality_history WHERE document_id IS NOT NULL LIMIT 1').fetchone()[0],
                             'Titre historique source')

    def test_import_history_saisie_date_is_import_instant_and_effect_date_is_unchanged(self):
        payload = self.payload()
        for row in payload['history']:
            row['created_at'] = '1999-01-01T00:00:00+00:00'
        instant = '2026-11-05T12:34:56+00:00'
        with patch('quality.stamp', return_value=instant):
            self.q.import_register(self.owner, 1, payload)
        history = self.q.snapshot(self.member, 1)['history']
        self.assertTrue(all(h['created_at'] == instant for h in history))
        self.assertEqual({h['effect_date'] for h in history}, {h['effect_date'] for h in payload['history']})

    def test_history_title_migration_is_additive_and_preserves_existing_rows(self):
        with self.s.connect() as c:
            # Simule le schéma immédiatement antérieur à l'ajout du titre.
            c.execute('ALTER TABLE quality_history DROP COLUMN title')
            c.execute('''INSERT INTO quality_history(pid,reference,indice,effect_date,nature,reason,
                         writer,approver,actor_name,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                      (1, 'PR-SMQ-099', 'A', '2024-01-01', 'Trace de test', '', '', '', '', '2024-01-01'))
        QualityStore(self.s)
        with self.s.connect() as c:
            row = c.execute('SELECT * FROM quality_history').fetchone()
            self.assertEqual((row['reference'], row['indice'], row['title']), ('PR-SMQ-099', 'A', ''))

    def test_import_global_duplicate_and_midway_failure_roll_back_everything(self):
        self.create(pid=2, token=self.other)
        payload = self.payload()
        payload['documents'].append(dict(doc_type='PR', process_code='SMQ', number=1, title='Conflit'))
        self.error(409, lambda: self.q.import_register(self.owner, 1, payload))
        for table in ('quality_documents', 'quality_history', 'quality_references', 'quality_settings', 'audit'):
            self.assertEqual(self.count(table), 0)
        self.assertEqual(self.create()['number'], 2)

    def test_import_validation_and_catalog_extension(self):
        for value in (True, '12', 1.0, 0):
            payload = self.payload()
            payload['documents'][0]['number'] = value
            self.error(400, lambda: self.q.import_register(self.owner, 1, payload))
        payload = self.payload()
        payload['history'][2]['effect_date'] = '2025-02-29'
        self.error(400, lambda: self.q.import_register(self.owner, 1, payload))
        self.assertEqual(self.count('quality_documents'), 0)
        self.assertEqual(self.count('quality_settings'), 0)
        payload = self.payload()
        payload['settings']['catalogs']['processes'].append(dict(code='NEW', label='Processus additionnel'))
        payload['documents'][0].update(process_code='NEW', reference='PR-NEW-012')
        payload['history'] = []
        self.q.import_register(self.owner, 1, payload)
        self.assertEqual(self.q.snapshot(self.member, 1)['documents'][0]['process_code'], 'NEW')

    def test_import_row_caps_and_duplicate_references(self):
        payload = self.payload()
        payload['documents'] *= 5001
        self.error(400, lambda: self.q.import_register(self.owner, 1, payload))
        payload = self.payload()
        payload['documents'].append(copy.deepcopy(payload['documents'][0]))
        self.error(409, lambda: self.q.import_register(self.owner, 1, payload))
        self.assertEqual(self.count('quality_documents'), 0)

    def test_registry_creates_no_files_attachments_or_mail(self):
        before = {str(p.relative_to(self.s.root)) for p in self.s.root.rglob('*') if p.is_file()}
        doc = self.create(indice='A', location='C:/Qualite/document.pdf')
        self.q.revise_document(self.member, 1, doc['id'], self.revision(doc))
        self.q.snapshot(self.member, 1)
        after = {str(p.relative_to(self.s.root)) for p in self.s.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(list(self.s.docs.iterdir()), [])
        with self.s.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM documents').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM reminders').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
