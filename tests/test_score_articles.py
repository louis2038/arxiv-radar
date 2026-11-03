"""SDK contract: one shared article, multiple people/areas, weighted max and persistence."""
import json
import unittest
from unittest.mock import patch
import httpx2
from typesafe_sdk import TypeSafeClient
from score_articles import evaluate, score_article
from domain_scoring import metric, aggregate
from tests import test_article_store as fixtures
ARTICLE = fixtures.ARTICLE
PROFILE = fixtures.PROFILE


def result_entry(version, probabilities=None):
    probabilities = probabilities or {0:1.}
    domain = dict(id='A', description='Quantum cryptography', questions=[dict(id='A1',text='Security?')],
                  raw_score=0, confidence=.9, context=.95, probabilities=probabilities, **metric(probabilities))
    return dict(aggregate([domain]), version=version)


class SDKTests(unittest.TestCase):
    def test_one_shared_article_multiple_people_and_areas(self):
        requests=[]
        def handle(request):
            body=json.loads(request.content);requests.append(body)
            answers={}
            for name,q in body['questions'].items():
                if q['type']=='score':
                    level=3 if name=='person_0_B' else 2
                    answers[name]=dict(type='score',score=float(level),confidence=1.,
                                       legend={str(i):v for i,v in enumerate(q['criteria'])},probabilities={str(level):1.})
                else:
                    answers[name]=dict(type='noul',noul=.9)
            return httpx2.Response(200,json=dict(model='offline',usage=dict(input_tokens=456),answers=answers))
        profiles=[dict(name='Alice',version='a',description=PROFILE+'\n# B\nRemote preparation\n## 1\nHow to prepare a state?\n'),
                  dict(name='Bob',version='b',description=PROFILE)]
        with TypeSafeClient(api_key='offline-test',transport=httpx2.MockTransport(handle)) as client:
            result=score_article(client,ARTICLE,profiles)
        self.assertEqual(len(requests),1)
        self.assertEqual(len(requests[0]['questions']),6)
        self.assertEqual(requests[0]['state'],dict(title=ARTICLE['title'],abstract=ARTICLE['abstract']))
        self.assertNotIn(ARTICLE['abstract'],json.dumps(requests[0]['questions']))
        self.assertEqual(result['input_tokens'],456)
        alice,bob=result['evaluations']
        self.assertEqual((alice['score'],alice['winning_domain']),(100,'B'))
        self.assertEqual([d['score'] for d in alice['domains']],[50,100])
        self.assertEqual(bob['score'],50)

    def test_rounded_area_probabilities_preserved_and_normalized(self):
        probabilities={'0':.13,'1':.13,'2':.13,'3':.60}
        def handle(request):
            answers={}
            for name,q in json.loads(request.content)['questions'].items():
                answers[name]=(dict(type='score',score=2.21,confidence=.5,
                    legend={str(i):v for i,v in enumerate(q['criteria'])},probabilities=probabilities)
                    if q['type']=='score' else dict(type='noul',noul=.9))
            return httpx2.Response(200,json=dict(model='offline',usage=dict(input_tokens=123),answers=answers))
        with TypeSafeClient(api_key='offline-test',transport=httpx2.MockTransport(handle)) as client:
            result=score_article(client,ARTICLE,[dict(name='Alice',version='a',description=PROFILE)])
        entry=result['evaluations'][0]
        self.assertAlmostEqual(entry['score'],67.8/.99)
        self.assertEqual(entry['raw_score'],2.21)
        self.assertEqual(entry['probabilities'],{int(k):v for k,v in probabilities.items()})


class EvaluationTests(unittest.TestCase):
    setUp=fixtures.StoreTests.setUp
    tearDown=fixtures.StoreTests.tearDown

    def test_old_profile_scores_reused_until_explicit_recalculation(self):
        self.store.save_evaluations(ARTICLE['arxiv_id'],dict(model='offline',input_tokens=100,
                                                          evaluations=[result_entry(self.version)]))
        new_version=self.store.register_description('test',PROFILE.replace('security?','security with noise?'))
        profiles=[dict(name='test',version=new_version,description=PROFILE)]
        with patch('score_articles.readiness',return_value=None),patch('typesafe_sdk.TypeSafeClient'),patch('score_articles.score_article',return_value=dict(model='offline',input_tokens=200,
                evaluations=[result_entry(new_version,{3:1.})])) as scoring:
            self.assertEqual(evaluate(self.store,[ARTICLE],profiles),0)
            scoring.assert_not_called()
            self.assertEqual(evaluate(self.store,[ARTICLE],profiles,force=True),1)
            scoring.assert_called_once()
        self.assertEqual(self.store.all_articles(self.version)[0]['score'],0)
        self.assertEqual(self.store.all_articles(new_version)[0]['score'],100)
        self.assertEqual(self.store.connection.execute('select sum(input_tokens) from model_requests').fetchone()[0],300)
