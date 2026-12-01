from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

from article_store import ArticleStore
from server_store import ServerStore
from veille_server import create_app


class ServerSpacesTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = Path(temp.name) / 'test.sqlite3'
        self.app = create_app({'TESTING': True, 'DB_PATH': db, 'SECRET_KEY': 'test-only'})
        with ServerStore(db) as store:
            store.create_account('alice', 'correct')
            store.create_account('bob', 'correct')
        legacy = ArticleStore(db)
        try:
            legacy.add_articles([{'arxiv_id': '1706.03762', 'date': '2017-06-12', 'title': 'Paper',
                                  'abstract': 'Abstract', 'categories': ['quant-ph'], 'authors': ['Example']}])
            legacy.register_description('legacy_secret', '# A\nSecret\n## 1\nQuestion?')
            legacy.edit_list('create', ['1706.03762'], name='Legacy private list')
        finally:
            legacy.close()
        self.alice, self.bob = (self.login(name) for name in ('alice', 'bob'))

    def login(self, name):
        client = self.app.test_client()
        html = client.get('/login').get_data(as_text=True)
        self.assertEqual(client.post('/login', data={'username': name, 'password': 'correct',
                         'csrf_token': re.search(r'name="csrf_token" value="([^"]+)"', html)[1]}).status_code, 302)
        return client

    def post(self, client, endpoint, body):
        client.get('/')
        with client.session_transaction() as session:
            csrf = session['csrf']
        return client.post(f'/api/{endpoint}', json=body, headers={'X-CSRF-Token': csrf})

    def create_axis(self, client):
        result = self.post(client, 'axes', {'name': 'Crypto', 'context': 'Research context', 'questions': ['Why?']})
        self.assertEqual(result.status_code, 200)
        return result.json

    def test_equal_names_do_not_share_axes_lists_or_settings(self):
        alice_axis, bob_axis = (self.create_axis(c) for c in (self.alice, self.bob))
        self.assertNotEqual(alice_axis['id'], bob_axis['id'])
        alice_list, bob_list = (self.post(c, 'lists', {'action': 'create', 'ids': ['1706.03762'], 'name': 'À lire'}).json
                                for c in (self.alice, self.bob))
        self.assertNotEqual(alice_list['list_id'], bob_list['list_id'])
        self.assertEqual(self.post(self.alice, 'settings', {'area_weights': [0, 5, 50, 100],
                         'min_context': 0.6, 'min_confidence': 0.4}).status_code, 200)
        alice, bob = (c.get('/api/data').json for c in (self.alice, self.bob))
        self.assertEqual(alice['articles'][0]['arxiv_id'], bob['articles'][0]['arxiv_id'])
        self.assertEqual(bob['articles'][0]['list_ids'], [bob_list['list_id']])
        self.assertEqual([a['id'] for a in bob['axes']], [bob_axis['id']])
        self.assertEqual([x['name'] for x in bob['lists']], ['À lire'])
        self.assertEqual(bob['area_weights'], [0, 10, 50, 100])
        self.assertEqual(alice['area_weights'], [0, 5, 50, 100])
        self.assertEqual(self.post(self.bob, 'lists', {'action': 'remove', 'ids': ['1706.03762'],
                         'list_id': alice_list['list_id']}).status_code, 404)

    def test_foreign_axis_not_visible_and_optimistic_versioning(self):
        axis = self.create_axis(self.alice)
        identity = {'axis_id': axis['id'], 'expected_version': axis['version_id']}
        change = {**identity, 'name': 'Crypto', 'context': 'Revised', 'questions': ['Why?']}
        self.assertEqual(self.post(self.bob, 'axes', change).status_code, 404)
        self.assertEqual(self.post(self.bob, 'delete-axis', identity).status_code, 404)
        self.assertEqual(self.alice.post('/api/axes', json=change).status_code, 403)
        new = self.post(self.alice, 'axes', change)
        self.assertEqual(new.status_code, 200)
        self.assertEqual([v['context'] for v in new.json['versions']], ['Revised', 'Research context'])
        self.assertEqual(self.post(self.alice, 'axes', change).status_code, 409)
        self.assertEqual(self.post(self.alice, 'delete-axis', {'axis_id': axis['id'],
                         'expected_version': new.json['version_id']}).status_code, 200)
        self.assertEqual(self.alice.get('/api/data').json['axes'], [])

    def test_empty_questions_rejected(self):
        bad = self.post(self.alice, 'axes', {'name': 'Crypto', 'context': 'Research context', 'questions': ['']})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.alice.get('/api/data').json['axes'], [])
