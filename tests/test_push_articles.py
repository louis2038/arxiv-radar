from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from catalog_import import import_articles
from push_articles import _mcp_url, push_export
from tests.test_catalog_import import ARTICLE, TOKEN
from tests.test_mcp_import import live_server


class PushTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'articles.json'
        self.url = self.enterContext(live_server(Path(temp.name) / 'test.sqlite3'))
        self.sent = []

    def write_export(self, count, abstract='Abstract'):
        self.path.write_text(json.dumps({'schema_version': 5, 'articles': [dict(ARTICLE, arxiv_id=f'1710.{i:05d}',
                            abstract=abstract, score=100) for i in range(count)]}), encoding='utf-8')

    def record(self, db, articles):
        self.sent.append(len(articles))
        self.assertTrue(all('score' not in article for article in articles))
        return import_articles(db, articles)

    def cli(self, token=TOKEN):
        with patch.dict('os.environ', {'VEILLE_IMPORT_TOKEN': token}):
            return subprocess.run([sys.executable, 'push_articles.py', '--server', self.url, '--input', str(self.path)],
                                  capture_output=True, timeout=10)

    def test_batch_size_and_field_projection(self):
        self.write_export(101)
        with patch('catalog_import.import_articles', side_effect=self.record):
            self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 101, 'existing': 0})
            self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 0, 'existing': 101})
        self.assertEqual(self.sent, [100, 1, 100, 1])
        proc = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(b'0 new articles, 101 already known.', proc.stdout)

    def test_utf8_bytes_make_larger_articles_split(self):
        self.write_export(3, 'é' * 180000)
        with patch('catalog_import.import_articles', side_effect=self.record):
            self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 3, 'existing': 0})
        self.assertEqual(self.sent, [2, 1])

    def test_replay_after_second_batch_fails_preserves_export(self):
        self.write_export(101)
        before = self.path.read_bytes()

        def fail_second(db, articles):
            if len(articles) == 1:
                raise ValueError(f'Tool failure: {TOKEN}')
            return self.record(db, articles)

        with patch('catalog_import.import_articles', side_effect=fail_second):
            proc = self.cli()
        self.assertEqual(proc.returncode, 1)
        self.assertIn(b'Import:', proc.stderr)
        self.assertNotIn(TOKEN.encode(), proc.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.sent, [100])
        self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 1, 'existing': 100})

    def test_bad_token_or_unexpected_counts_fail(self):
        self.write_export(1)
        wrong = 'wrong-secret-value'
        proc = self.cli(wrong)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(wrong.encode(), proc.stderr)
        with patch('catalog_import.import_articles', return_value={'inserted': 2, 'existing': 0}):
            proc = self.cli()
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn(TOKEN.encode(), proc.stderr)

    def test_cleartext_urls_accept_ipv4_and_ipv6_outside_loopback(self):
        for origin in ('http://10.0.0.1:8765', 'http://[fd42::1]:8765', 'http://192.0.2.1'):
            with self.subTest(origin=origin):
                self.assertEqual(_mcp_url(origin), origin + '/mcp')

    def test_cleartext_named_server_imports_over_mcp(self):
        self.write_export(1)
        origin = self.enterContext(live_server(self.path.with_name('named.sqlite3'), hostname='veille.test'))
        getaddrinfo = socket.getaddrinfo

        def resolve(host, *args, **kwargs):
            if host in ('veille.test', b'veille.test'):
                host = '127.0.0.1'
            return getaddrinfo(host, *args, **kwargs)

        with patch('socket.getaddrinfo', side_effect=resolve):
            self.assertEqual(push_export(self.path, origin, TOKEN), {'inserted': 1, 'existing': 0})

    def test_cleartext_ignores_environment_proxies(self):
        self.write_export(1)
        with patch.dict('os.environ', {'HTTP_PROXY': 'http://127.0.0.1:0', 'NO_PROXY': ''}, clear=True):
            self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 1, 'existing': 0})

    def test_never_follows_redirects_even_on_same_origin(self):
        self.write_export(1)
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(self.path)
                self.send_response(307 if self.path == '/mcp' else 500)
                self.send_header('Location', self.server.target)
                self.end_headers()

            def log_message(self, *args):
                pass

        def serve():
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
            return server

        proxy, downstream = serve(), serve()
        self.url = f'http://127.0.0.1:{proxy.server_port}'
        for destination in ('/target', f'http://127.0.0.1:{downstream.server_port}/target'):
            with self.subTest(destination=destination):
                requests.clear()
                proxy.target = destination
                proc = self.cli()
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(requests, ['/mcp'])
                self.assertNotIn(TOKEN.encode(), proc.stderr)
