from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from catalog_import import import_articles
from server_store import ServerStore

ARTICLE = dict(arxiv_id='1706.03762v1', date='2017-06-12', title='Original', abstract='Abstract',
               categories=['quant-ph'], authors=['Example'], scites=7, scites_fetched_at='2026-10-12T12:00:00Z')
TOKEN = 'local-test-import-key'


class CatalogueImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'test.sqlite3'
        ServerStore.initialize(self.db)

    def send(self, *articles):
        return import_articles(self.db, list(articles))

    def catalogue(self):
        with ServerStore(self.db) as store:
            return [tuple(row) for row in store.connection.execute('SELECT * FROM articles ORDER BY arxiv_id')]

    def test_import_retries_and_only_strictly_newer_scites(self):
        self.assertEqual(self.send(ARTICLE), {'inserted': 1, 'existing': 0})
        self.assertEqual(self.send(dict(ARTICLE, arxiv_id='1706.03762v2', title='Replacement', scites=99,
                                        scites_fetched_at='2026-10-12T08:00:00-04:00')), {'inserted': 0, 'existing': 1})
        with ServerStore(self.db) as store:
            row = store.connection.execute('SELECT title, scites FROM articles').fetchone()
            self.assertEqual(tuple(row), ('Original', 7))
        self.send(dict(ARTICLE, scites=8, scites_fetched_at='2026-10-13T12:00:00Z'))
        self.send(dict(ARTICLE, scites=None, scites_fetched_at=None))
        with ServerStore(self.db) as store:
            self.assertEqual(store.connection.execute('SELECT scites FROM articles').fetchone()[0], 8)

    def test_invalid_batch_rolls_back_without_catalogue_changes(self):
        self.send(ARTICLE)
        before = self.catalogue()
        valid = dict(ARTICLE, arxiv_id='1710.00001')
        for invalid in (dict(ARTICLE, scites=True), dict(ARTICLE, scites_fetched_at=None), dict(ARTICLE, title=''), valid):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.send(valid, invalid)
            self.assertEqual(self.catalogue(), before)
