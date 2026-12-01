from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
import re
import time
import unittest

from axis_evaluations import AxisEvaluationService
from article_store import ArticleStore
from server_store import ServerStore
from veille_server import create_app


class AxisEvaluationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = Path(temp.name) / 'test.sqlite3'
        self.app = create_app({'TESTING': True, 'DB_PATH': db, 'SECRET_KEY': 'test-only'})
        self.sdk_calls = []
        self.entered, self.release = Event(), Event()
        self.release.set()
        patcher = patch.object(AxisEvaluationService, 'client', self.fake_client)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(AxisEvaluationService, 'readiness', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        legacy = ArticleStore(db)
        try:
            legacy.add_articles([{'arxiv_id': '1706.03762', 'date': '2017-06-12', 'title': 'Paper',
                                  'abstract': 'Abstract', 'categories': ['quant-ph'], 'authors': ['Example']}])
        finally:
            legacy.close()
        with ServerStore(db) as store:
            alice = store.create_account('alice', 'correct')
            bob = store.create_account('bob', 'correct')
            self.crypto = store.save_axis(alice, 'Crypto', 'Crypto context', ['Question crypto?'])
            self.optics = store.save_axis(alice, 'Optics', 'Optics context', ['Question optics?'])
            self.foreign = store.save_axis(bob, 'Bob axis', 'Bob context', ['Question Bob?'])
        self.alice, self.bob = (self.login(name) for name in ('alice', 'bob'))

    @contextmanager
    def fake_client(self):
        yield SimpleNamespace(system_one=self.system_one)

    def system_one(self, *, state, questions):
        self.sdk_calls.append(questions)
        self.entered.set()
        if not self.release.wait(5):
            raise TimeoutError('Test release not signalled')
        score = SimpleNamespace(score=2, confidence=.8, probabilities={'2': 1.0})
        return SimpleNamespace(scores={k: score for k in questions if not k.endswith('_context')},
                               nouls={k: SimpleNamespace(noul=.9) for k in questions if k.endswith('_context')},
                               usage=SimpleNamespace(input_tokens=123), model='fake-model')

    def login(self, name):
        client = self.app.test_client()
        html = client.get('/login').get_data(as_text=True)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', html)[1]
        client.post('/login', data={'username': name, 'password': 'correct', 'csrf_token': csrf})
        client.get('/')
        return client

    def post(self, client, endpoint, body):
        with client.session_transaction() as session:
            csrf = session['csrf']
        return client.post(f'/api/{endpoint}', json=body, headers={'X-CSRF-Token': csrf})

    def review(self, client, axes, force=False):
        return self.post(client, 'review', {'ids': ['1706.03762'], 'axis_ids': [a['id'] for a in axes], 'force': force})

    def run_review(self, client, review):
        self.assertEqual(self.post(client, 'run', {'review_id': review.json['review_id']}).status_code, 200)

    def finished(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            data = self.alice.get('/api/data').json
            if data['job']['status'] != 'running':
                self.assertEqual(data['job']['status'], 'done', data['job'])
                return data
            time.sleep(.01)
        self.fail('Evaluation did not complete')

    def test_selective_evaluation_and_owner_bound_confirmation(self):
        foreign = self.review(self.alice, [self.foreign])
        self.assertEqual(foreign.status_code, 404)
        self.run_review(self.alice, self.review(self.alice, [self.optics]))
        saved_optics = self.finished()['articles'][0]['evaluations'][str(self.optics['id'])]
        self.entered.clear()
        self.release.clear()
        review = self.review(self.alice, [self.crypto], force=True)
        self.assertEqual([axis['name'] for axis in review.json['axes']], ['Crypto'])
        self.assertEqual(review.json['papers'], [{'arxiv_id': '1706.03762', 'title': 'Paper'}])
        self.assertEqual(self.post(self.bob, 'run', {'review_id': review.json['review_id']}).status_code, 404)
        self.run_review(self.alice, review)
        try:
            self.assertTrue(self.entered.wait(5))
            self.assertEqual(self.alice.get('/api/data').json['job']['status'], 'running')
            bob = self.bob.get('/api/data').json
            self.assertEqual(bob['job']['status'], 'idle')
            self.assertEqual(bob['articles'][0]['evaluations'], {})
        finally:
            self.release.set()
        final = self.finished()
        evaluations = final['articles'][0]['evaluations']
        self.assertEqual(evaluations[str(self.optics['id'])], saved_optics)
        self.assertEqual(evaluations[str(self.crypto['id'])]['score'], 50)
        self.assertEqual(final['job']['input_tokens'], 123)
        self.assertEqual(len(self.sdk_calls[-1]), 2)
        self.assertTrue(all('Crypto context' in str(value) for value in self.sdk_calls[-1].values()))

    def test_reuses_previous_complete_version_and_expires_review(self):
        self.run_review(self.alice, self.review(self.alice, [self.crypto, self.optics]))
        self.assertEqual(self.finished()['job']['input_tokens'], 123)
        revised = self.post(self.alice, 'axes', {'axis_id': self.crypto['id'], 'name': self.crypto['name'],
                            'expected_version': self.crypto['version_id'], 'context': 'Revised', 'questions': ['New?']})
        self.assertEqual(revised.status_code, 200)
        self.run_review(self.alice, self.review(self.alice, [self.crypto]))
        evaluation = self.finished()['articles'][0]['evaluations'][str(self.crypto['id'])]
        self.assertTrue(evaluation['outdated'])
        self.assertEqual(len(self.sdk_calls), 1)
        with patch('axis_evaluations.time.monotonic', return_value=100):
            review = self.review(self.alice, [self.crypto])
        with patch('axis_evaluations.time.monotonic', return_value=701):
            self.assertEqual(self.post(self.alice, 'run', {'review_id': review.json['review_id']}).status_code, 404)
