"""Noms calculés, validations et conservation des références historiques."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error


class DocumentNamingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name,demo=True)
        self.store.sessions['test']=(1,time.monotonic()+3600)
        self.q=self.store.quality

    def tearDown(self):self.tmp.cleanup()

    def payload(self,**changes):
        data=dict(doc_type='REG',process_code='STR',name='loi de france',indice='A',
            effect_date='2026-11-12',writer='Rédacteur',verifier='Vérificateur',approver='Approbateur',
            status='En rédaction',classification='Interne',location=r'\\serveur\qualite\loi.docx',complete_document=True)
        data.update(changes);return data

    def test_name_recomputed_on_edit_reference_and_revision_without_renaming_link(self):
        created=self.q.save_document('test',1,self.payload());doc=created['document'];did=doc['id']
        self.assertEqual(doc['display_name'],'REG-STR-001_loi_de_france_A')
        self.assertEqual(doc['title'],'loi de france')
        changed=self.q.save_document('test',1,dict(version=doc['version'],name='texte de loi'),did)['document']
        self.assertEqual(changed['display_name'],'REG-STR-001_texte_de_loi_A')
        changed=self.q.save_document('test',1,dict(version=changed['version'],process_code='SMQ',confirm_reference_change=True),did)['document']
        self.assertEqual(changed['display_name'],'REG-SMQ-001_texte_de_loi_A')
        revised=self.q.revise_document('test',1,did,dict(version=changed['version'],indice='B',effect_date='2026-11-13',
            status='En vigueur',nature='Mise à jour',reason='Révision',writer='Rédacteur',approver='Approbateur'))['document']
        self.assertEqual(revised['display_name'],'REG-SMQ-001_texte_de_loi_B')
        self.assertEqual(revised['location'],doc['location'])
        with self.store.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_references').fetchone()[0],2)

    def test_incomplete_form_is_rejected_without_reserving_a_reference(self):
        for field in ('name','indice','effect_date','writer','verifier','approver','classification','location'):
            with self.subTest(field=field):
                with self.assertRaisesRegex(Error,'obligatoire'):
                    self.q.save_document('test',1,self.payload(**{field:''}))
        self.assertEqual(self.q.snapshot('test',1)['documents'],[])
        with self.store.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_counters').fetchone()[0],0)

    def test_legacy_imports_and_partial_updates_keep_their_original_metadata(self):
        doc=self.q.save_document('test',1,dict(doc_type='PR',process_code='SMQ',title='Ancien titre'))['document']
        self.assertEqual(doc['title'],'Ancien titre')
        self.assertEqual(doc['display_name'],'PR-SMQ-001_Ancien_titre')
        self.q.save_document('test',1,dict(version=doc['version'],title='Titre corrigé'),doc['id'])
        self.assertEqual(self.q.snapshot('test',1)['documents'][0]['display_name'],'PR-SMQ-001_Titre_corrigé')


if __name__=='__main__':unittest.main()
