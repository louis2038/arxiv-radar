import unittest
from unittest.mock import patch
from pathlib import Path
from research_profiles import parse_profile,format_profile
from domain_scoring import metric,aggregate,SCORING_VERSION
from score_articles import load_profiles
from veille_ui import Application
from tests import test_article_store as fixtures
from tests.test_score_articles import result_entry


class ProfileFormatTests(unittest.TestCase):
    def test_roundtrip_and_question_ids(self):
        draft=[dict(description='Group representations $X^2=I$',questions=['Stability?','Extraction?']),
               dict(description='Remote preparation',questions=['Blindness?'])]
        text=format_profile(draft)
        parsed=parse_profile(text)
        self.assertEqual([q['id'] for d in parsed for q in d['questions']],['A1','A2','B1'])
        self.assertTrue(text.startswith('# A\n'))
        self.assertIn('\n# B\n',text)
        self.assertEqual(parsed[0]['description'],draft[0]['description'])

    def test_invalid_structure_is_rejected(self):
        for text in ['# B\nArea\n## 1\nQuestion', '# A\nArea\n## 2\nQuestion', '# A\nArea', '# A\n\n## 1\nQuestion', '# A\nArea\n## 1\n', '# A\nArea\n### Q\nQuestion']:
            with self.subTest(text=text),self.assertRaises(ValueError):parse_profile(text)
        with self.assertRaises(ValueError):
            format_profile([dict(description='Area\n## 1\nInjected',questions=['Original'])])

    def test_weights_and_max_not_average(self):
        for level,score in enumerate([0,10,50,100]):
            self.assertEqual(metric({level:1})['score'],score)
        mixed=metric({0:.1,1:.2,2:.3,3:.4})
        self.assertAlmostEqual(mixed['score'],57)
        self.assertAlmostEqual(mixed['s1'],.9)
        self.assertAlmostEqual(mixed['s2'],.7)
        self.assertAlmostEqual(mixed['s3'],.4)
        result=aggregate([dict(id='A',score=10),dict(id='B',score=90)])
        self.assertEqual((result['score'],result['winning_domain']),(90,'B'))


class VersionedProfileTests(unittest.TestCase):
    setUp=fixtures.StoreTests.setUp
    tearDown=fixtures.StoreTests.tearDown

    def test_sqlite_versions_keep_old_scores_and_exact_prompts(self):
        self.store.save_evaluations(fixtures.ARTICLE['arxiv_id'],dict(model='offline',input_tokens=12,
                                         evaluations=[result_entry(self.version,{3:1.})]))
        app=Application(self.db,self.prompts)
        saved=app.save_profile(dict(name='test',expected_revision=self.version,
                                   domains=[dict(description='New research',questions=['A new question?'])]))
        with patch('score_articles.readiness',return_value=None):
            snapshot=app.snapshot()
        e=snapshot['articles'][0]['evaluations']['test']
        self.assertTrue(e['outdated']);self.assertEqual(e['score'],100)
        self.assertEqual(e['version'],self.version)
        self.assertEqual(e['version_number'],1)
        p=snapshot['profiles'][0]
        self.assertEqual(p['version_number'],2)
        self.assertEqual(p['version'],saved['revision'])
        original=next(v for v in p['versions'] if v['version']==self.version)
        self.assertEqual(original['description'],fixtures.PROFILE)
        self.assertEqual(len(snapshot['articles'][0]['history']),1)
        self.assertEqual(self.store.connection.execute('select count(*) from model_requests').fetchone()[0],1)
        with self.assertRaises(ValueError):
            app.save_profile(dict(name='test',expected_revision=self.version,domains=[dict(description='Conflict',questions=['Question?'])]))

    def test_files_are_only_initial_imports_and_people_are_independent(self):
        load_profiles(self.store,self.prompts)
        self.profile.write_text('# A\nOverwritten file\n## 1\nDifferent question?\n')
        app=Application(self.db,self.prompts)
        app.save_profile(dict(name='second',expected_revision=None,domains=[dict(description='A second person',questions=['Question?'])]))
        profiles=load_profiles(self.store,self.prompts)
        self.assertEqual(next(p for p in profiles if p['name']=='test')['description'],fixtures.PROFILE)
        self.assertEqual(next(p for p in profiles if p['name']=='second')['version_number'],1)
        self.assertEqual(self.store.connection.execute('select count(*) from scoring_specs where version=?',(SCORING_VERSION,)).fetchone()[0],1)

    def test_recalculate_current_keeps_previous_result_in_history(self):
        self.store.save_evaluations(fixtures.ARTICLE['arxiv_id'],dict(model='offline',input_tokens=1,evaluations=[result_entry(self.version)]))
        new=self.store.register_description('test','# A\nNew context\n## 1\nNew question?\n')
        self.store.save_evaluations(fixtures.ARTICLE['arxiv_id'],dict(model='offline',input_tokens=1,evaluations=[result_entry(new,{3:1.})]))
        snapshot=Application(self.db,self.prompts).snapshot()
        self.assertEqual(len(snapshot['articles'][0]['history']),2)
        e=snapshot['articles'][0]['evaluations']['test']
        self.assertFalse(e['outdated']);self.assertEqual(e['score'],100)
