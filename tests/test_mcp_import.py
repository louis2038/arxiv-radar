import asyncio
from contextlib import asynccontextmanager, contextmanager
import json
from pathlib import Path
import re
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest

from veille_asgi import create_asgi_app
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import uvicorn

from server_store import ServerStore
from tests.test_catalog_import import ARTICLE, TOKEN

HEADERS = {'Authorization': f'Bearer {TOKEN}'}


@contextmanager
def live_server(db, *, hostname='127.0.0.1', **config):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        base = f'http://{hostname}:{sock.getsockname()[1]}'
        app = create_asgi_app({'DB_PATH': db, 'SECRET_KEY': 'test-only', 'IMPORT_TOKEN': TOKEN,
                               'PUBLIC_URL': base, **config})
        server = uvicorn.Server(uvicorn.Config(app, lifespan='on', log_level='critical', ws='none'))
        thread = Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(250):
                if server.started:
                    break
                if not thread.is_alive():
                    raise RuntimeError('Test server stopped during startup')
                time.sleep(.02)
            else:
                raise RuntimeError('Test server did not start')
            yield base
        finally:
            server.should_exit = True
            thread.join(5)


@asynccontextmanager
async def mcp_session(base):
    async with httpx.AsyncClient(headers=HEADERS, timeout=5) as http:
        async with streamable_http_client(base + '/mcp', http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                yield session


def sign_in(client):
    page = client.get('/login')
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text)[1]
    response = client.post('/login', data=dict(username='test', password='password', csrf_token=csrf))
    assert response.status_code == 302, response.text


class MCPImportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'server.sqlite3'
        self.base = self.enterContext(live_server(self.db))

    def count(self):
        with ServerStore(self.db) as store:
            return store.connection.execute('SELECT count(*) FROM articles').fetchone()[0]

    def test_discovery_and_replay(self):
        async def run():
            async with mcp_session(self.base) as client:
                info = await client.initialize()
                tools = (await client.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], ['import_articles'])
                self.assertIsNone(info.capabilities.resources)
                self.assertIsNone(info.capabilities.prompts)
                for version, counts in [('v1', {'inserted': 1, 'existing': 0}), ('v2', {'inserted': 0, 'existing': 1})]:
                    result = await client.call_tool('import_articles', {'articles': [dict(ARTICLE, arxiv_id='1706.03762'+version)]})
                    self.assertFalse(result.isError, result)
                    self.assertEqual(result.structuredContent, counts)
        asyncio.run(run())
        self.assertEqual(self.count(), 1)

    def test_retired_import_endpoints(self):
        with ServerStore(self.db) as store:
            store.create_account('test', 'password')
        with httpx.Client(base_url=self.base) as http:
            self.assertEqual(http.get('/utcp').status_code, 404)
            self.assertEqual(http.post('/api/import/articles', headers=HEADERS, json={'articles': [ARTICLE]}).status_code, 404)
            sign_in(http)
            html = http.get('/').text
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', html)[1]
            self.assertEqual(http.post('/api/import/articles', headers={'X-CSRF-Token': csrf}, json={'articles': [ARTICLE]}).status_code, 404)
        self.assertEqual(self.count(), 0)

    def test_invalid_batch_is_atomic(self):
        async def run():
            async with mcp_session(self.base) as client:
                await client.initialize()
                result = await client.call_tool('import_articles', {'articles': [ARTICLE, dict(ARTICLE, arxiv_id='1710.00001', title='')]})
                self.assertTrue(result.isError)
        asyncio.run(run())
        self.assertEqual(self.count(), 0)

    def test_mcp_permissions_and_limits(self):
        with ServerStore(self.db) as store:
            store.create_account('test', 'password')
        with httpx.Client(base_url=self.base) as http:
            def status(headers=None):
                return http.post('/mcp', headers=headers, json={}).status_code
            self.assertEqual(status(), 401)
            self.assertEqual(status({'Authorization': 'Bearer incorrect'}), 401)
            self.assertEqual(http.get('/api/data', headers=HEADERS).status_code, 401)
            sign_in(http)
            self.assertEqual(http.get('/api/data').status_code, 200)
            self.assertEqual(status(), 401)
            self.assertEqual(status({**HEADERS, 'Origin': 'http://example.test'}), 403)
            self.assertNotEqual(status({**HEADERS, 'Origin': self.base}), 403)
            chunks = (chunk for chunk in (b'x' * 1_048_576, b'x' * 1_048_576, b'x'))
            self.assertEqual(http.post('/mcp', headers=HEADERS, content=chunks).status_code, 413)
        with live_server(self.db, IMPORT_TOKEN=None) as closed, httpx.Client(base_url=closed) as http:
            self.assertEqual(http.post('/mcp', headers=HEADERS, json={}).status_code, 401)
            self.assertEqual(http.get('/login').status_code, 200)
        with live_server(self.db, PUBLIC_URL=None) as closed, httpx.Client(base_url=closed) as http:
            self.assertEqual(http.post('/mcp', headers={**HEADERS, 'Origin': closed}, json={}).status_code, 403)

        async def run():
            async with mcp_session(self.base) as client:
                await client.initialize()
                baseline = len(json.dumps({'articles': [dict(ARTICLE, abstract='')]}, separators=(',', ':')).encode())
                article = dict(ARTICLE, abstract='x' * (1_048_577 - baseline))
                result = await client.call_tool('import_articles', {'articles': [article]})
                self.assertTrue(result.isError)
                self.assertEqual(self.count(), 0)
                article['abstract'] = article['abstract'][:-1]
                result = await client.call_tool('import_articles', {'articles': [article]})
                self.assertEqual(result.structuredContent, {'inserted': 1, 'existing': 0})
        asyncio.run(run())
