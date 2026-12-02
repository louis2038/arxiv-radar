import unittest
from research_profiles import parse_profile,format_profile
from domain_scoring import metric,aggregate,SCORING_VERSION
from tests import test_article_store as fixtures


def result_entry(version, probabilities=None):
    probabilities = probabilities or {0: 1.}
    domain = dict(id='A', description='Quantum cryptography', questions=[dict(id='A1', text='Security?')],
                  raw_score=0, confidence=.9, context=.95, probabilities=probabilities, **metric(probabilities))
    return dict(aggregate([domain]), version=version)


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
        saved=self.store.register_description('test','# A\nNew research\n## 1\nA new question?\n',expected_revision=self.version)
        self.assertEqual(self.store.all_articles(self.version)[0]['score'],100)
        p=self.store.profiles()[0]
        self.assertEqual(p['version_number'],2)
        self.assertEqual(p['version'],saved)
        original=next(v for v in self.store.profile_history('test') if v['version']==self.version)
        self.assertEqual(original['description'],fixtures.PROFILE)
        self.assertEqual(self.store.connection.execute('select count(*) from model_requests').fetchone()[0],1)
        with self.assertRaises(ValueError):
            self.store.register_description('test','# A\nConflict\n## 1\nQuestion?\n',expected_revision=self.version)

    def test_files_are_only_initial_imports_and_people_are_independent(self):
        self.profile.write_text('# A\nOverwritten file\n## 1\nDifferent question?\n')
        self.store.register_description('second','# A\nIndependent research\n## 1\nQuestion?\n',expected_revision=None)
        profiles={p['profile_name']: p for p in self.store.profiles()}
        self.assertEqual(profiles['test']['description'],fixtures.PROFILE)
        self.assertEqual(profiles['second']['version_number'],1)
        self.assertEqual(self.store.connection.execute('select count(*) from scoring_specs where version=?',(SCORING_VERSION,)).fetchone()[0],1)

    def test_recalculate_current_keeps_previous_result_in_history(self):
        self.store.save_evaluations(fixtures.ARTICLE['arxiv_id'],dict(model='offline',input_tokens=1,evaluations=[result_entry(self.version)]))
        new=self.store.register_description('test','# A\nNew context\n## 1\nNew question?\n')
        self.store.save_evaluations(fixtures.ARTICLE['arxiv_id'],dict(model='offline',input_tokens=1,evaluations=[result_entry(new,{3:1.})]))
        self.assertEqual(len(self.store.profile_history('test')),2)
        self.assertIsNotNone(self.store.all_articles(self.version)[0]['score'])
        self.assertEqual(self.store.all_articles(new)[0]['score'],100)
