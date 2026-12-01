from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from article_store import ArticleStore
from domain_scoring import aggregate, metric
from migrate_legacy import migrate_legacy
from server_store import ServerStore
from tests.test_catalog_import import ARTICLE
from veille_server import create_app


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.source, self.dest = (Path(temp.name) / f'{name}.sqlite3' for name in ('legacy', 'server'))
        store = ArticleStore(self.source)
        try:
            articles = [dict(ARTICLE, arxiv_id=uid) for uid in ('1706.03762', '1710.00001', '1710.00002')]
            store.add_articles(articles)
            store.save_scites(articles[:1])
            previous = store.register_description('Alice', '# A\nOld topic\n## 1\nWhy?')
            current = store.register_description('Alice', '# A\nCrypto\n## 1\nWhy?')
            store.register_description('secret', '# A\nPrivate\n## 1\nWhy?')
            self.list_id = store.edit_list('create', ['1706.03762'], name='À lire')['list_id']
            for version, description, uid in ((previous, 'Old topic', '1710.00001'), (current, 'Crypto', '1706.03762')):
                domain = dict(id='A', description=description, questions=[dict(id='A1', text='Why?')],
                              raw_score=2, confidence=.8, context=.9, probabilities={2: 1.0}, **metric({2: 1.0}))
                store.save_evaluations(uid, dict(model='test-model', input_tokens=123,
                                                 evaluations=[dict(aggregate([domain]), version=version)]))
            store.save_scores(previous, [dict(arxiv_id='1710.00002', score=70)])
        finally:
            store.close()
        self.app = create_app({'TESTING': True, 'DB_PATH': self.dest, 'SECRET_KEY': 'test-only'})
        with ServerStore(self.dest) as store:
            self.alice = store.create_account('alice', 'correct')
            self.bob = store.create_account('bob', 'correct')
        self.mapping = {'profiles': {'Alice': 'alice'}, 'lists': {str(self.list_id): 'bob'}}

    def data(self, account):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.update(account_id=account, auth_revision=1)
        return client.get('/api/data').json

    def test_import_only_assigned_and_matching_without_touching_source(self):
        before = sha256(self.source.read_bytes()).digest()
        report = migrate_legacy(self.source, self.dest, self.mapping)
        self.assertEqual(sha256(self.source.read_bytes()).digest(), before)
        self.assertEqual(report['skipped_aggregate_scores'], 1)
        self.assertEqual(report['skipped_unmatched_domains'], 1)
        self.assertEqual(report['unassigned_profiles'], ['secret'])
        alice, bob = self.data(self.alice), self.data(self.bob)
        self.assertEqual([axis['name'] for axis in alice['axes']], ['Alice-A'])
        self.assertEqual(alice['articles'][0]['scites'], 7)
        result, = alice['articles'][0]['evaluations'].values()
        self.assertEqual((result['score'], result['input_tokens'], result['model']), (50, 123, 'test-model'))
        self.assertEqual(alice['articles'][1]['evaluations'], {})
        self.assertEqual([x['name'] for x in bob['lists']], ['À lire'])
        self.assertEqual((alice['lists'], bob['axes']), ([], []))
        self.assertTrue(all(not article['evaluations'] for article in bob['articles']))
        with self.assertRaisesRegex(ValueError, 'empty destination'):
            migrate_legacy(self.source, self.dest, self.mapping)

    def test_server_refuses_to_initialize_a_legacy_catalogue_in_place(self):
        digest = sha256(self.source.read_bytes()).digest()
        with self.assertRaisesRegex(RuntimeError, 'legacy catalogue'):
            create_app({'TESTING': True, 'DB_PATH': self.source, 'SECRET_KEY': 'test-only'})
        self.assertEqual(sha256(self.source.read_bytes()).digest(), digest)

    def test_bad_mapping_and_same_source_leave_databases_unchanged(self):
        before = self.data(self.alice)
        with self.assertRaises(ValueError):
            migrate_legacy(self.source, self.dest, {'profiles': {'Alice': 'alice'}, 'lists': {str(self.list_id): 'invalid'}})
        self.assertEqual(self.data(self.alice), before)
        digest = sha256(self.source.read_bytes()).digest()
        with self.assertRaises(ValueError):
            migrate_legacy(self.source, self.source, self.mapping)
        self.assertEqual(sha256(self.source.read_bytes()).digest(), digest)
