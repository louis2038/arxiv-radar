import base64
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from article_store import ArticleStore
from axis_evaluations import AxisEvaluationService
from server_store import RevisionConflict, ServerStore
from veille_server import DELEGATION_SECONDS, create_app


def basic(username='admin', password='admin-secret'):
    encoded = base64.b64encode(f'{username}:{password}'.encode()).decode()
    return {'Authorization': f'Basic {encoded}'}


def token(response):
    return re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))[1]


class ServerAccountsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'test.sqlite3'
        self.app = create_app({'TESTING': True, 'DB_PATH': self.db, 'SECRET_KEY': 'test-only'})
        with ServerStore(self.db) as store:
            self.alice_id = store.create_account('alice', 'alice-secret')
            self.bob_id = store.create_account('bob', 'bob-secret')

    def provision(self, password='admin-secret'):
        result = self.app.test_cli_runner().invoke(args=['set-admin-password'], input=f'{password}\n{password}\n')
        self.assertEqual(result.exit_code, 0, result.output)

    def login(self, client, username, password):
        return client.post('/login', data=dict(username=username, password=password, csrf_token=token(client.get('/login'))))

    def enter(self, client, account_id):
        csrf = token(client.get('/admin/', headers=basic()))
        result = client.post(f'/admin/accounts/{account_id}/enter', headers=basic(), data={'csrf_token': csrf})
        self.assertEqual((result.status_code, result.location), (303, '/'))
        return csrf

    def test_basic_is_separate_from_normal_auth_and_legacy_admin(self):
        client = self.app.test_client()
        entry = client.get('/admin')
        self.assertEqual((entry.status_code, entry.location), (302, '/admin/'))
        self.assertNotIn('WWW-Authenticate', entry.headers)
        unconfigured = client.get('/admin/')
        self.assertEqual(unconfigured.status_code, 503)
        self.assertNotIn('WWW-Authenticate', unconfigured.headers)
        with ServerStore(self.db) as store, store.connection:
            store.connection.execute('UPDATE accounts SET username = ? WHERE id = ?', ('admin', self.bob_id))
        self.provision()
        self.assertNotIn(b'admin-secret', self.db.read_bytes())
        self.assertEqual(self.login(client, 'admin', 'admin-secret').status_code, 401)
        self.assertEqual(self.login(client, 'admin', 'bob-secret').status_code, 302)
        for headers in ({}, basic(password='bob-secret'), basic(username='alice')):
            response = client.get('/admin/', headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers['WWW-Authenticate'], 'Basic realm="Arxiv Radar Admin", charset="UTF-8"')
        self.assertEqual(client.get('/admin/', headers=basic()).status_code, 200)
        anon = self.app.test_client()
        for path, status in (('/', 302), ('/api/data', 401), ('/change_password', 302), ('/login', 200)):
            response = anon.get(path, headers=basic())
            self.assertEqual(response.status_code, status)
            self.assertNotIn('WWW-Authenticate', response.headers)

    def test_create_and_permanent_delete(self):
        self.provision()
        client = self.app.test_client()
        page = client.get('/admin/', headers=basic())
        self.assertIn(b'Total accounts">2', page.data)
        payload = dict(csrf_token=token(page), username='charlie', new_password='charlie-secret',
                       confirm_password='charlie-secret')
        url = '/admin/accounts'
        self.assertEqual(client.post(url, data=payload).status_code, 401)
        self.assertEqual(client.post(url, headers=basic(), data={**payload, 'csrf_token': ''}).status_code, 403)
        self.assertEqual(client.post(url, headers=basic(), data={**payload, 'username': 'ADMIN'}).status_code, 400)
        invalid = client.post(url, headers=basic(), data={**payload, 'confirm_password': 'other'})
        self.assertEqual(invalid.status_code, 400)
        self.assertNotIn(b'charlie-secret', invalid.data)
        self.assertEqual(client.post(url, headers=basic(), data=payload).status_code, 303)
        self.assertEqual(client.post(url, headers=basic(), data=payload).status_code, 409)
        self.assertNotIn(b'charlie-secret', self.db.read_bytes())
        self.assertIn(b'Total accounts">3', client.get('/admin/', headers=basic()).data)
        with ServerStore(self.db) as store:
            charlie_id, _ = store.authenticate('charlie', 'charlie-secret')
        charlie = self.app.test_client()
        self.assertEqual(self.login(charlie, 'charlie', 'charlie-secret').status_code, 302)
        url = f'/admin/accounts/{charlie_id}/delete'
        page = client.get(url, headers=basic())
        self.assertIn(b'charlie', page.data)
        self.assertEqual(charlie.get('/').status_code, 200)
        self.assertEqual(client.post(url, headers=basic(), data={'username': 'charlie'}).status_code, 403)
        self.assertEqual(client.post(url, headers=basic(), data=dict(username='bob', csrf_token=token(page))).status_code, 400)
        self.assertEqual(client.post(url, headers=basic(), data=dict(username='charlie', csrf_token=token(page))).status_code, 303)
        self.assertEqual(client.get(url, headers=basic()).status_code, 404)
        self.assertEqual(charlie.get('/api/data').status_code, 401)
        self.assertIn(b'Total accounts">2', client.get('/admin/', headers=basic()).data)

    def test_delegation_uses_target_and_restores_ordinary_session(self):
        self.provision()
        client = self.app.test_client()
        self.assertEqual(self.login(client, 'bob', 'bob-secret').status_code, 302)
        before = token(client.get('/'))
        old_admin = self.enter(client, self.alice_id)
        delegated = client.get('/')
        delegated_csrf = token(delegated)
        self.assertNotIn(delegated_csrf, {before, old_admin})
        self.assertIn(b'You are using the account alice', delegated.data)
        self.assertNotIn(b'/change_password', delegated.data)
        self.assertEqual(client.get('/admin/', headers=basic()).location, '/')
        self.assertEqual(client.get(f'/admin/accounts/{self.bob_id}/delete', headers=basic()).status_code, 403)
        self.assertEqual(client.get('/change_password').status_code, 403)
        self.assertEqual(client.post('/change_password', data={'csrf_token': delegated_csrf}).status_code, 403)
        axis = dict(name='Alice only', context='Research context', questions=['Why?'])
        self.assertEqual(client.post('/api/axes', json=axis, headers={'X-CSRF-Token': before}).status_code, 403)
        self.assertEqual(client.post('/api/axes', json=axis, headers={'X-CSRF-Token': delegated_csrf}).status_code, 200)
        self.assertEqual([axis['name'] for axis in client.get('/api/data').json['axes']], ['Alice only'])
        self.assertEqual(client.post('/admin/leave', data={'csrf_token': delegated_csrf}).status_code, 401)
        result = client.post('/admin/leave', headers=basic(), data={'csrf_token': delegated_csrf})
        self.assertEqual((result.status_code, result.location), (303, '/admin/'))
        self.assertEqual(client.get('/api/data').json['axes'], [])
        self.assertEqual(client.post('/api/axes', json=axis, headers={'X-CSRF-Token': delegated_csrf}).status_code, 403)
        self.assertIn(b'/change_password', client.get('/').data)

    def test_delegation_expiry_and_admin_rotation_do_not_fall_back_in_same_request(self):
        self.provision()
        client = self.app.test_client()
        self.login(client, 'bob', 'bob-secret')
        with patch('veille_server.time', return_value=100):
            self.enter(client, self.alice_id)
        with patch('veille_server.time', return_value=100 + DELEGATION_SECONDS):
            response = client.get('/api/data')
        self.assertEqual((response.status_code, response.json['code']), (401, 'delegation_expired'))
        self.assertEqual(client.get('/api/data').status_code, 200)
        self.enter(client, self.alice_id)
        self.provision('rotated')
        self.assertEqual(client.get('/').location, '/admin/')
        self.assertEqual(client.get('/admin/', headers=basic()).status_code, 401)
        self.assertEqual(client.get('/admin/', headers=basic(password='rotated')).status_code, 200)

    def test_deleting_a_delegated_target_invalidates_other_admin_sessions(self):
        self.provision()
        delegated = self.app.test_client()
        self.enter(delegated, self.alice_id)
        client = self.app.test_client()
        url = f'/admin/accounts/{self.alice_id}/delete'
        csrf = token(client.get(url, headers=basic()))
        self.assertEqual(client.post(url, headers=basic(), data=dict(username='alice', csrf_token=csrf)).status_code, 303)
        self.assertEqual(delegated.get('/api/data').json['code'], 'delegation_expired')
        self.assertEqual(delegated.get('/api/data').status_code, 401)

    def test_password_change_validates_form_and_revokes_sessions(self):
        self.provision()
        url = '/change_password'
        first, second, bob, delegated = (self.app.test_client() for _ in range(4))
        self.assertEqual(first.get(url).location, '/login')
        self.assertEqual(first.post(url).location, '/login')
        for client, username in ((first, 'alice'), (second, 'alice'), (bob, 'bob')):
            self.assertEqual(self.login(client, username, f'{username}-secret').status_code, 302)
        self.enter(delegated, self.alice_id)
        data = dict(csrf_token=token(first.get(url)), current_password='alice-secret', new_password='new-secret',
                    confirm_password='new-secret', account_id=self.bob_id)
        self.assertEqual(first.post(url, data={**data, 'csrf_token': 'incorrect'}).status_code, 403)
        self.assertEqual(first.post(url, data={k: v for k, v in data.items() if k != 'csrf_token'}).status_code, 403)
        for changes in (dict(current_password='wrong'), dict(confirm_password='wrong'),
                        dict(new_password='', confirm_password='')):
            invalid = first.post(url, data={**data, **changes})
            self.assertEqual(invalid.status_code, 400)
            self.assertNotIn(b'new-secret', invalid.data)
        result = first.post(url, data=data, follow_redirects=True)
        self.assertIn(b'Password changed.', result.data)
        self.assertEqual(first.get('/').location, '/login')
        self.assertEqual(second.get('/api/data').status_code, 401)
        self.assertEqual(delegated.get('/api/data').json['code'], 'delegation_expired')
        self.assertEqual(bob.get('/api/data').status_code, 200)
        self.assertEqual(self.login(first, 'alice', 'alice-secret').status_code, 401)
        self.assertEqual(self.login(first, 'alice', 'new-secret').status_code, 302)
        self.assertEqual(self.login(bob, 'bob', 'bob-secret').status_code, 302)

    def test_concurrent_reset_cannot_be_overwritten(self):
        client = self.app.test_client()
        self.login(client, 'alice', 'alice-secret')
        data = dict(csrf_token=token(client.get('/change_password')), current_password='alice-secret',
                    new_password='second-secret', confirm_password='second-secret')
        real_hash = ServerStore._password_hash

        def simulate_reset_between_read_and_update(password):
            with ServerStore(self.db) as other, other.connection:
                other.connection.execute('UPDATE accounts SET password_hash = ?, auth_revision = auth_revision + 1 WHERE id = ?',
                                         (real_hash('first-secret'), self.alice_id))
            return real_hash(password)

        with patch.object(ServerStore, '_password_hash', staticmethod(simulate_reset_between_read_and_update)):
            self.assertEqual(client.post('/change_password', data=data).status_code, 409)
        self.assertEqual(self.login(client, 'alice', 'second-secret').status_code, 401)
        self.assertEqual(self.login(client, 'alice', 'first-secret').status_code, 302)

    def test_account_purge_is_atomic_and_preserves_shared_data(self):
        uid = '1706.03762'
        articles = ArticleStore(self.db)
        try:
            articles.add_articles([dict(arxiv_id=uid, date='2017-06-12', title='Paper', abstract='Abstract',
                                        categories=['quant-ph'], authors=['Example'])])
        finally:
            articles.close()
        with ServerStore(self.db) as store:
            alice = store.save_axis(self.alice_id, 'Alice', 'Context', ['Why?'])
            bob = store.save_axis(self.bob_id, 'Bob', 'Context', ['Why?'])
            store.edit_list(self.alice_id, dict(action='create', ids=[uid], name='Alice list'))
            store.edit_list(self.bob_id, dict(action='create', ids=[uid], name='Bob list'))
            for owner in (self.alice_id, self.bob_id):
                store.save_settings(owner, dict(area_weights=[0, 10, 50, 100], min_context=0.6, min_confidence=0.5))
            # Include a prior version with a private request and a current result sharing a request with Bob.
            updated = store.save_axis(self.alice_id, 'Alice', 'New context', ['Why?'], axis_id=alice['id'],
                                      expected_version=alice['version_id'])
            store.save_axis_results(uid, [(alice['version_id'], {})], 'private', 5)
            store.save_axis_results(uid, [(updated['version_id'], {}), (bob['version_id'], {})], 'shared', 10)
            with store.connection:
                store.connection.execute('''CREATE TRIGGER test_rollback BEFORE DELETE ON accounts
                    BEGIN SELECT RAISE(ABORT, 'test rollback'); END''')
            with self.assertRaises(sqlite3.IntegrityError):
                store.delete_account(self.alice_id, 'alice')
            self.assertEqual(store.connection.execute('SELECT count(*) FROM axis_results').fetchone()[0], 3)
            self.assertEqual(store.connection.execute('SELECT count(*) FROM account_list_items').fetchone()[0], 2)
            with store.connection:
                store.connection.execute('DROP TRIGGER test_rollback')

        service = AxisEvaluationService(self.db)
        service.reviews = {'alice': {'owner_id': self.alice_id}, 'bob': {'owner_id': self.bob_id}}
        service.jobs[self.alice_id] = {'status': 'running'}
        with self.assertRaises(RevisionConflict):
            service.delete_account(self.alice_id, 'alice')
        self.assertIn('alice', service.reviews)
        service.jobs[self.alice_id]['status'] = 'done'
        service.delete_account(self.alice_id, 'alice')
        self.assertNotIn(self.alice_id, service.jobs)
        self.assertEqual(list(service.reviews), ['bob'])
        with ServerStore(self.db) as store:
            for table, count in (('accounts', 1), ('articles', 1), ('axes', 1), ('axis_versions', 1), ('axis_results', 1),
                                 ('account_lists', 1), ('account_list_items', 1), ('account_settings', 1)):
                self.assertEqual(store.connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0], count, table)
            self.assertEqual(store.connection.execute('SELECT model FROM axis_model_requests').fetchone()[0], 'shared')
            self.assertEqual(len(store.connection.execute('SELECT id FROM axis_model_requests').fetchall()), 1)
            self.assertEqual(store.connection.execute('PRAGMA foreign_key_check').fetchall(), [])
