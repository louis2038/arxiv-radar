import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from server_store import ServerStore
from veille_server import create_app


class ServerAuthTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'test.sqlite3'
        self.app = create_app({'TESTING': True, 'DB_PATH': self.db, 'SECRET_KEY': 'test-only'})
        with ServerStore(self.db) as store:
            store.create_account('alice', 'correct')

    def csrf(self, client):
        html = client.get('/login').get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html)[1]

    def login(self, client, password):
        return client.post('/login', data={'username': 'alice', 'password': password, 'csrf_token': self.csrf(client)})

    def test_login_required_and_invalid_credentials(self):
        client = self.app.test_client()
        self.assertEqual(client.get('/').location, '/login')
        self.assertEqual(client.get('/api/data').status_code, 401)
        self.assertEqual(client.post('/login', data={'username': 'alice', 'password': 'correct'}).status_code, 403)
        self.assertEqual(self.login(client, 'wrong').status_code, 401)
        self.assertEqual(self.login(client, 'correct').status_code, 302)
        self.assertEqual(client.get('/').status_code, 200)

    def test_session_cookie_and_logout_require_csrf(self):
        self.app.config['SESSION_COOKIE_SECURE'] = True
        client = self.app.test_client()
        header = self.login(client, 'correct').headers['Set-Cookie']
        for attribute in ('HttpOnly', 'SameSite=Lax', 'Secure'):
            self.assertIn(attribute, header)
        self.assertEqual(client.post('/logout').status_code, 403)
        self.assertEqual(client.get('/').status_code, 200)
        self.assertEqual(client.post('/logout', data={'csrf_token': self.csrf(client)}).status_code, 302)
        self.assertEqual(client.get('/').location, '/login')

    def test_local_password_reset_revokes_existing_session(self):
        client = self.app.test_client()
        self.login(client, 'correct')
        result = self.app.test_cli_runner().invoke(args=['reset-password', 'alice'], input='nouveau\nnouveau\n')
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(client.get('/').location, '/login')
        self.assertEqual(self.login(client, 'correct').status_code, 401)
        self.assertEqual(self.login(client, 'nouveau').status_code, 302)

    def test_local_create_account_hashes_password(self):
        runner = self.app.test_cli_runner()
        result = runner.invoke(args=['create-account', 'bob'], input='password-bob\npassword-bob\n')
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn(b'password-bob', self.db.read_bytes())
        client = self.app.test_client()
        self.assertEqual(client.post('/login', data={'username': 'bob', 'password': 'password-bob',
                                                    'csrf_token': self.csrf(client)}).status_code, 302)
