"""Mappage initial, différences de structure, réimport et transaction globale."""
import copy
import shutil
import sys
import tempfile
import time
import unittest
from zipfile import ZipFile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,Error
from register_structure import default_layout
from register_import import read_import_plan,apply_import
from test_register_structure import workbook,cells


HEADERS=['Référence','Intitulé du document','Type','Processus','N°','Indice',"Date d'effet",'Rédacteur','Approbateur','Statut','Classification']
DOCUMENT=['PR-SMQ-007','Procédure exemple','PR','SMQ',7,'A','2026-01-01','Rédacteur','Approbateur','En vigueur','Interne']
HISTORY=['Référence','Intitulé (auto)','Indice',"Date d'effet",'Nature de la modification','Motif','Rédacteur','Approbateur']
REVISION=['PR-SMQ-007','Procédure exemple','A','2026-01-01','Création exemple','Création','Rédacteur','Approbateur']


class MappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=tempfile.TemporaryDirectory();Store(cls.base.name,demo=True)
    @classmethod
    def tearDownClass(cls):cls.base.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();shutil.copytree(self.base.name,self.tmp.name,dirs_exist_ok=True)
        self.store=Store(self.tmp.name);self.path=Path(self.tmp.name)/'registre.xlsx'
        for uid in range(1,5):self.store.sessions[str(uid)]=(uid,time.monotonic()+3600)
    def tearDown(self):self.tmp.cleanup()
    def plan(self):return read_import_plan(self.path,self.store.register.snapshot('1',1)['layout'])
    def submit(self,plan=None,token='1',version=None):
        plan=plan or self.plan()
        version=self.store.register.snapshot('1',1)['layout']['version'] if version is None else version
        return apply_import(self.store.register,token,1,dict(version=version,**{k:plan[k] for k in ('sheets','rows','native','master_values','history_values')}))
    def error(self,code,fn):
        with self.assertRaises(Error) as cm:fn()
        self.assertEqual(cm.exception.status,code,str(cm.exception))

    def test_identical_model_populates_native_docs_history_and_dashboard_without_duplicate_tabs(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT])),('Historique des révisions',cells([HISTORY,REVISION]))])
        plan=self.plan();self.assertEqual((plan['mapped_sheets'],plan['added_sheets'],plan['added_columns']),(2,0,0))
        result=self.submit(plan);self.assertEqual(result['documents_imported'],1);self.assertEqual(result['history_imported'],1)
        snap=self.store.quality.snapshot('1',1)
        self.assertEqual(snap['documents'][0]['reference'],'PR-SMQ-007');self.assertEqual(snap['stats']['total'],1)
        self.assertEqual(snap['documents'][0]['review_date'],'2029-01-01')
        self.assertEqual(len(self.store.register.snapshot('1',1)['layout']['sheets']),7)

    def test_four_matching_sheets_map_without_adding_the_missing_default_sheets(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT])),('Historique des révisions',cells([HISTORY,REVISION])),
                            ('Tableau de bord',cells([['Titre'],['Synthèse']])),("Mode d'emploi",cells([['Titre'],['Consigne']]))])
        plan=self.plan();self.assertEqual(plan['mapped_sheets'],4);self.assertEqual(plan['added_sheets'],0)
        self.submit(plan);self.assertEqual(len(self.store.register.snapshot('1',1)['layout']['sheets']),7)

    def test_extra_master_history_columns_and_new_sheet_are_preserved_and_editable(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS+['Site'],DOCUMENT+['Paris']])),
            ('Historique des révisions',cells([HISTORY+['Observation'],REVISION+['Commentaire source']])),
            ('Actions',cells([['Action','État'],['Préparer audit','Ouvert']]))])
        plan=self.plan();self.assertEqual((plan['mapped_sheets'],plan['added_sheets'],plan['added_columns']),(2,1,4))
        self.submit(plan);snap=self.store.register.snapshot('1',1);native=self.store.quality.snapshot('1',1)
        master=next(s for s in snap['layout']['sheets']if s['id']=='native-master');history=next(s for s in snap['layout']['sheets']if s['id']=='native-history')
        self.assertEqual(master['columns'][-1]['label'],'Site');self.assertEqual(history['columns'][-1]['label'],'Observation')
        did=native['documents'][0]['id'];hid=native['history'][0]['id']
        self.assertEqual(snap['native_values'][str(did)][master['columns'][-1]['id']],'Paris')
        extra=next(r for r in snap['rows']if r['id']=='history-'+str(hid))
        self.assertEqual(extra['values'][history['columns'][-1]['id']],'Commentaire source')
        self.store.register.save_row('3',1,'native-history',dict(layout_version=1,version=1,values={history['columns'][-1]['id']:'Corrigé'}),extra['id'])
        self.error(400,lambda:self.store.register.save_row('3',1,'native-history',dict(layout_version=1,version=2,values={'indice':'Z'}),extra['id']))

    def test_reimport_is_idempotent_and_preserves_modified_fiche_and_task_links(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT])),('Historique des révisions',cells([HISTORY,REVISION])),('Suivi',cells([['Nom'],['Exemple']]))])
        self.submit();doc=self.store.quality.snapshot('1',1)['documents'][0]
        self.store.quality.save_document('1',1,dict(version=doc['version'],title='Modification conservée',task_ids=[1]),doc['id'])
        again=self.submit();self.assertEqual(again['documents_imported'],0);self.assertEqual(again['documents_kept'],1)
        self.assertEqual(again['history_imported'],0);self.assertEqual(again['rows_imported'],0)
        snap=self.store.quality.snapshot('1',1);self.assertEqual(snap['documents'][0]['title'],'Modification conservée')
        self.assertEqual(snap['documents'][0]['task_ids'],[1]);self.assertEqual(len(snap['history']),1)
        self.assertEqual(len(self.store.register.snapshot('1',1)['layout']['sheets']),8)

    def test_existing_free_sheet_receives_only_new_columns_and_preserves_lists(self):
        workbook(self.path,[('Suivi libre',cells([['Nom'],['Exemple']]))]);self.submit()
        workbook(self.path,[('Suivi libre',cells([['Nom','Site'],['Autre','Paris']]))]);plan=self.plan()
        self.assertEqual(plan['added_sheets'],0);self.assertEqual(plan['added_columns'],1)
        self.submit(plan);state=self.store.register.snapshot('1',1)
        self.assertEqual(len(state['layout']['sheets']),8);self.assertEqual(len(state['rows']),2)

    def test_invalid_extra_rolls_back_native_records_counters_and_structure(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT])),('Autre',cells([['Valeur'],['Texte']]))])
        plan=self.plan();plan['rows'][0]['values']['inconnu']='Invalide'
        self.error(400,lambda:self.submit(plan))
        self.assertEqual(self.store.quality.snapshot('1',1)['documents'],[])
        state=self.store.register.snapshot('1',1);self.assertEqual(state['layout']['version'],0);self.assertEqual(state['rows'],[])
        with self.store.connect()as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM quality_counters').fetchone()[0],0)

    def test_permissions_archived_and_stale_structure(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT]))]);plan=self.plan()
        self.error(403,lambda:self.submit(plan,'3'));self.error(401,lambda:self.submit(plan,''))
        self.error(409,lambda:self.submit(plan,version=9))
        self.store.archive_process('1',1,{'archived':True});self.error(409,lambda:self.submit(plan))

    def test_header_order_and_missing_number_with_explicit_reference(self):
        workbook(self.path,[('Liste Maitre',cells([['Intitulé','Référence','Statut'],['Document','PR-SMQ-007','En rédaction']]))])
        result=self.submit();self.assertEqual(result['documents_imported'],1)
        self.assertEqual(self.store.quality.snapshot('1',1)['documents'][0]['number'],7)

    def test_identical_history_occurrences_are_kept_but_not_duplicated_on_reimport(self):
        workbook(self.path,[('Liste Maître',cells([HEADERS,DOCUMENT])),('Historique des révisions',cells([HISTORY,REVISION,REVISION]))])
        self.assertEqual(self.submit()['history_imported'],2)
        self.assertEqual(self.submit()['history_imported'],0)
        self.assertEqual(len(self.store.quality.snapshot('1',1)['history']),2)

    def test_imported_dropdown_extends_its_existing_internal_source_on_reimport(self):
        validation='<dataValidations><dataValidation type="list" sqref="B2:B99"><formula1>Options!$A$2:$A$4</formula1></dataValidation></dataValidations>'
        workbook(self.path,[('Suivi',cells([['Nom','Site'],['A','Paris']])+validation),('Options',cells([['Site'],['Paris']]))])
        self.submit()
        workbook(self.path,[('Suivi',cells([['Nom','Site'],['A','Paris'],['B','Lyon']])+validation),('Options',cells([['Site'],['Paris'],['Lyon']]))])
        self.submit();state=self.store.register.snapshot('1',1)
        sheet=next(s for s in state['layout']['sheets']if s['name']=='Suivi')
        self.assertEqual(sheet['columns'][1]['options'],['Paris','Lyon'])

    def test_original_hyperlink_mapping_keeps_target_instead_of_display_caption(self):
        rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        link=f'<hyperlinks><hyperlink xmlns:r="{rel}" ref="L2" r:id="doc"/></hyperlinks>'
        workbook(self.path,[('Liste Maître',cells([HEADERS+['Emplacement GED / lien'],DOCUMENT+['Ouvrir']])+link)])
        with ZipFile(self.path,'a')as z:
            z.writestr('xl/worksheets/_rels/s1.xml.rels','<Relationships><Relationship Id="doc" Target="\\\\serveur\\qualite\\exemple.docx" TargetMode="External"/></Relationships>')
        self.submit()
        self.assertEqual(self.store.quality.snapshot('1',1)['documents'][0]['location'],r'\\serveur\qualite\exemple.docx')


if __name__=='__main__':unittest.main()
