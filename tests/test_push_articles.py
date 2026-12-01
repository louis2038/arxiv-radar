from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from push_articles import push_export
from tests.test_catalog_import import ARTICLE, TOKEN


class PushTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'articles.json'
        self.sent, self.fail_requests = [], False
        tests = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers['Content-Length']))
                tests.sent.append((self.path, self.headers['Authorization'], raw))
                if tests.fail_requests:
                    self.send_response(503); self.end_headers(); return
                response = json.dumps(dict(inserted=len(json.loads(raw)['articles']), existing=0)).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(response)))
                self.end_headers(); self.wfile.write(response)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}'

    def write_export(self, count, abstract='Abstract'):
        self.path.write_text(json.dumps({'schema_version': 5, 'articles': [dict(ARTICLE, arxiv_id=f'1710.{i:05d}',
                            abstract=abstract, score=100) for i in range(count)]}), encoding='utf-8')

    def test_batch_size_and_field_projection(self):
        self.write_export(101)
        self.assertEqual(push_export(self.path, self.url, TOKEN), {'inserted': 101, 'existing': 0})
        self.assertEqual([len(json.loads(raw)['articles']) for _, _, raw in self.sent], [100, 1])
        path, token, body = self.sent[0]
        self.assertEqual((path, token), ('/api/import/articles', f'Bearer {TOKEN}'))
        self.assertNotIn('score', json.loads(body)['articles'][0])

    def test_utf8_bytes_make_larger_articles_split(self):
        self.write_export(3, 'é' * 180000)
        push_export(self.path, self.url, TOKEN)
        self.assertEqual([len(json.loads(raw)['articles']) for _, _, raw in self.sent], [2, 1])
        self.assertTrue(all(len(raw) <= 1048576 for _, _, raw in self.sent))

    def test_failed_cli_push_preserves_export(self):
        self.write_export(1)
        before = self.path.read_bytes()
        self.fail_requests = True
        with patch.dict('os.environ', {'VEILLE_IMPORT_TOKEN': TOKEN}):
            proc = subprocess.run([sys.executable, 'push_articles.py', '--server', self.url, '--input', str(self.path)],
                                  capture_output=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b'503', proc.stderr)
        self.assertNotIn(TOKEN.encode(), proc.stderr)
        self.assertEqual(self.path.read_bytes(), before)
