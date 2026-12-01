import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from werkzeug.serving import make_server

from catalog_import import MAX_BODY_BYTES
from server_store import ServerStore
from veille_server import create_app

ARTICLE = dict(arxiv_id='1706.03762v1', date='2017-06-12', title='Original', abstract='Abstract',
               categories=['quant-ph'], authors=['Example'], scites=7, scites_fetched_at='2026-10-12T12:00:00Z')
TOKEN = 'local-test-import-key'


class CatalogueImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'test.sqlite3'
        self.app = create_app({'TESTING': True, 'DB_PATH': self.db, 'SECRET_KEY': 'test-only', 'IMPORT_TOKEN': TOKEN})
        self.client = self.app.test_client()
        self.headers = {'Authorization': f'Bearer {TOKEN}'}

    def send(self, *articles):
        return self.client.post('/api/import/articles', json={'articles': list(articles)}, headers=self.headers)

    def catalogue(self):
        with ServerStore(self.db) as store:
            return [tuple(row) for row in store.connection.execute('SELECT * FROM articles ORDER BY arxiv_id')]

    def test_import_retries_and_only_strictly_newer_scites(self):
        self.assertEqual(self.send(ARTICLE).json, {'inserted': 1, 'existing': 0})
        self.assertEqual(self.send(dict(ARTICLE, arxiv_id='1706.03762v2', title='Replacement', scites=99,
                                        scites_fetched_at='2026-10-12T08:00:00-04:00')).json, {'inserted': 0, 'existing': 1})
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
            with self.subTest(invalid=invalid):
                self.assertEqual(self.send(valid, invalid).status_code, 400)
                self.assertEqual(self.catalogue(), before)

    def test_bearer_is_not_a_browser_session_and_body_limit_applies(self):
        with ServerStore(self.db) as store:
            owner = store.create_account('test', 'password')
        with self.client.session_transaction() as session:
            session.update(account_id=owner, auth_revision=1, csrf='test')
        response = self.client.post('/api/import/articles', json={'articles':[ARTICLE]}, headers={'X-CSRF-Token':'test'})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.app.test_client().get('/api/data', headers=self.headers).status_code, 401)
        response = self.client.post('/api/import/articles', data=b'x'*(MAX_BODY_BYTES+1),
                                    content_type='application/json', headers=self.headers)
        self.assertEqual(response.status_code, 413)

    def test_official_utcp_client_registers_manual_and_imports(self):
        try:
            from utcp.utcp_client import UtcpClient
            from utcp_http.http_call_template import HttpCallTemplate
        except ImportError:
            self.skipTest('Install requirements-utcp-test.txt for the real UTCP integration test')
        server = make_server('127.0.0.1', 0, self.app)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        self.app.config['PUBLIC_URL'] = base
        manual = self.client.get('/utcp')
        self.assertEqual([tool['name'] for tool in manual.json['tools']], ['import_articles'])
        self.assertNotIn(TOKEN, manual.get_data(as_text=True))

        async def run():
            client = await UtcpClient.create()
            try:
                registered = await client.register_manual(HttpCallTemplate(name='veille', url=f'{base}/utcp', http_method='GET'))
                self.assertTrue(registered.success, registered)
                return await client.call_tool('veille.import_articles', {'body': {'articles': [ARTICLE]}})
            finally:
                await client.close()

        with patch.dict(os.environ, {'veille_VEILLE_IMPORT_TOKEN': TOKEN}):
            self.assertEqual(asyncio.run(run()), {'inserted': 1, 'existing': 0})
