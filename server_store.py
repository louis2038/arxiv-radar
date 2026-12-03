"""SQLite accounts and private server state, distinct from legacy local profiles."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from werkzeug.security import check_password_hash, generate_password_hash

from article_store import ArticleStore
from domain_scoring import RUBRIC, WEIGHTS, metric
from scite_metrics import scite_indicator


class NotFound(ValueError):
    pass


class RevisionConflict(ValueError):
    pass


class ServerStore:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys = ON')
        self.connection.execute('''CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            auth_revision INTEGER NOT NULL DEFAULT 1
        )''')

    @classmethod
    def initialize(cls, path: Path) -> None:
        path = Path(path).resolve()
        if path.exists():
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as existing:
                tables = {row[0] for row in existing.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if 'articles' in tables and 'accounts' not in tables:
                raise RuntimeError('Refusing to open a legacy catalogue in place. Migrate a copy into a new server database.')
        ArticleStore(path).close()
        with cls(path) as store:
            store.connection.executescript('''
                CREATE TABLE IF NOT EXISTS admin_identity (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    password_hash TEXT NOT NULL,
                    auth_revision INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS axes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id INTEGER NOT NULL REFERENCES accounts(id),
                    name TEXT NOT NULL, name_key TEXT NOT NULL,
                    UNIQUE(owner_id, name_key)
                );
                CREATE TABLE IF NOT EXISTS axis_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    axis_id INTEGER NOT NULL REFERENCES axes(id) ON DELETE CASCADE,
                    version_number INTEGER NOT NULL,
                    context TEXT NOT NULL, questions TEXT NOT NULL,
                    UNIQUE(axis_id, version_number)
                );
                CREATE TABLE IF NOT EXISTS account_lists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id INTEGER NOT NULL REFERENCES accounts(id),
                    name TEXT NOT NULL, name_key TEXT NOT NULL,
                    UNIQUE(owner_id, name_key)
                );
                CREATE TABLE IF NOT EXISTS account_list_items (
                    list_id INTEGER NOT NULL REFERENCES account_lists(id) ON DELETE CASCADE,
                    arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
                    PRIMARY KEY(list_id, arxiv_id)
                );
                CREATE TABLE IF NOT EXISTS account_settings (
                    owner_id INTEGER PRIMARY KEY REFERENCES accounts(id), definition TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS axis_model_requests (
                    id INTEGER PRIMARY KEY,
                    arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
                    model TEXT NOT NULL, input_tokens INTEGER
                );
                CREATE TABLE IF NOT EXISTS axis_results (
                    arxiv_id TEXT NOT NULL REFERENCES articles(arxiv_id),
                    axis_version_id INTEGER NOT NULL REFERENCES axis_versions(id) ON DELETE CASCADE,
                    definition TEXT NOT NULL,
                    request_id INTEGER REFERENCES axis_model_requests(id),
                    evaluated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                    PRIMARY KEY (arxiv_id, axis_version_id)
                );
            ''')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.connection.close()

    @staticmethod
    def _username(username: str) -> str:
        if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', username):
            raise ValueError('Use 1–80 letters, digits, dots, underscores or hyphens.')
        return username.lower()

    @staticmethod
    def _password_hash(password: str) -> str:
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise ValueError('Use a nonempty password of up to 1024 characters.')
        return generate_password_hash(password, method='scrypt')

    def create_account(self, username: str, password: str) -> int:
        username = self._username(username)
        if username == 'admin':
            raise ValueError('This username is reserved.')
        values = (username, self._password_hash(password))
        try:
            with self.connection:
                cursor = self.connection.execute('INSERT INTO accounts(username, password_hash) VALUES (?, ?)', values)
                return cursor.lastrowid
        except sqlite3.IntegrityError as exc:
            raise RevisionConflict('Account already exists.') from exc

    def reset_password(self, username: str, password: str) -> None:
        values = (self._password_hash(password), self._username(username))
        with self.connection:
            cursor = self.connection.execute('''UPDATE accounts
                SET password_hash = ?, auth_revision = auth_revision + 1 WHERE username = ?''', values)
            if not cursor.rowcount:
                raise ValueError('No such account.')

    def authenticate(self, username: str, password: str) -> tuple[int, int] | None:
        if not 1 <= len(password) <= 1024:
            return None
        try:
            username = self._username(username)
        except ValueError:
            return None
        row = self.connection.execute('SELECT * FROM accounts WHERE username = ?', (username,)).fetchone()
        if row and check_password_hash(row['password_hash'], password):
            return row['id'], row['auth_revision']
        return None

    def session_valid(self, account_id: int, revision: int) -> bool:
        return self.connection.execute('SELECT 1 FROM accounts WHERE id = ? AND auth_revision = ?',
                                       (account_id, revision)).fetchone() is not None

    def set_admin_password(self, password: str) -> None:
        password_hash = self._password_hash(password)
        with self.connection:
            self.connection.execute('''INSERT INTO admin_identity (id, password_hash) VALUES (1, ?)
                ON CONFLICT(id) DO UPDATE SET password_hash = excluded.password_hash,
                auth_revision = admin_identity.auth_revision + 1''', (password_hash,))

    def admin_revision(self) -> int | None:
        row = self.connection.execute('SELECT auth_revision FROM admin_identity WHERE id = 1').fetchone()
        return row[0] if row else None

    def authenticate_admin(self, username: str, password: str) -> int | None:
        if username != 'admin' or not 1 <= len(password) <= 1024:
            return None
        row = self.connection.execute('SELECT password_hash, auth_revision FROM admin_identity WHERE id = 1').fetchone()
        if row and check_password_hash(row['password_hash'], password):
            return row['auth_revision']
        return None

    def account_identity(self, account_id: int) -> dict:
        row = self.connection.execute('SELECT id, username, auth_revision FROM accounts WHERE id = ?',
                                      (self._id(account_id),)).fetchone()
        if row is None:
            raise NotFound('Account not found.')
        return dict(row)

    def list_accounts(self) -> list[dict]:
        return [dict(row) for row in self.connection.execute('SELECT id, username FROM accounts ORDER BY username')]

    def change_password(self, account_id: int, revision: int, current: str, new: str) -> None:
        row = self.connection.execute('SELECT password_hash, auth_revision FROM accounts WHERE id = ?',
                                      (account_id,)).fetchone()
        if row is None or row['auth_revision'] != revision:
            raise RevisionConflict('This session has changed. Sign in again.')
        if not 1 <= len(current) <= 1024 or not check_password_hash(row['password_hash'], current):
            raise ValueError('Current password is incorrect.')
        password_hash = self._password_hash(new)
        with self.connection:
            cursor = self.connection.execute('''UPDATE accounts SET password_hash = ?,
                auth_revision = auth_revision + 1 WHERE id = ? AND auth_revision = ?''',
                                             (password_hash, account_id, revision))
            if not cursor.rowcount:
                raise RevisionConflict('This session has changed. Sign in again.')

    def delete_account(self, account_id: int, confirmation: str) -> None:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            if self.account_identity(account_id)['username'] != confirmation:
                raise ValueError('Enter the exact username to confirm deletion.')
            request_ids = self.connection.execute('''SELECT DISTINCT r.request_id FROM axis_results r
                JOIN axis_versions v ON v.id = r.axis_version_id JOIN axes a ON a.id = v.axis_id
                WHERE a.owner_id = ? AND r.request_id IS NOT NULL''', (account_id,)).fetchall()
            self.connection.execute('DELETE FROM account_settings WHERE owner_id = ?', (account_id,))
            self.connection.execute('DELETE FROM account_lists WHERE owner_id = ?', (account_id,))
            self.connection.execute('DELETE FROM axes WHERE owner_id = ?', (account_id,))
            self.connection.execute('DELETE FROM accounts WHERE id = ?', (account_id,))
            self.connection.executemany('''DELETE FROM axis_model_requests WHERE id = ? AND NOT EXISTS (
                SELECT 1 FROM axis_results WHERE request_id = axis_model_requests.id)''', request_ids)

    @staticmethod
    def _name(value: str) -> str:
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 120:
            raise ValueError('Use a name with 1–120 characters.')
        return value.strip()

    @staticmethod
    def _id(value: int) -> int:
        if type(value) is not int or not 0 < value <= 2**63 - 1:
            raise ValueError('Invalid ID.')
        return value

    def _axis_row(self, owner_id: int, axis_id: int) -> sqlite3.Row:
        axis = self.connection.execute('SELECT id, name FROM axes WHERE owner_id = ? AND id = ?',
                                       (owner_id, self._id(axis_id))).fetchone()
        if axis is None:
            raise NotFound('Axis not found.')
        return axis

    def _with_versions(self, axis: sqlite3.Row) -> dict:
        versions = [dict(row) for row in self.connection.execute('''SELECT id, version_number, context, questions
            FROM axis_versions WHERE axis_id = ? ORDER BY version_number DESC''', (axis['id'],))]
        for version in versions:
            version['questions'] = json.loads(version['questions'])
        current = versions[0]
        return {**current, **dict(axis), 'version_id': current['id'], 'versions': versions}

    def save_axis(self, owner_id: int, name: str, context: str, questions: list[str], *,
                  axis_id: int | None = None, expected_version: int | None = None) -> dict:
        name = self._name(name)
        if not isinstance(context, str) or not context.strip():
            raise ValueError('Research context is required.')
        if not isinstance(questions, list) or not questions or not all(isinstance(q, str) and q.strip() for q in questions):
            raise ValueError('At least one nonempty research question is required.')
        context, questions = context.strip(), [q.strip() for q in questions]
        try:
            with self.connection:
                self.connection.execute('BEGIN IMMEDIATE')
                if axis_id is None:
                    if expected_version is not None:
                        raise ValueError('Unexpected version for a new axis.')
                    axis_id = self.connection.execute('INSERT INTO axes(owner_id, name, name_key) VALUES (?, ?, ?)',
                                                      (owner_id, name, name.casefold())).lastrowid
                    number = 1
                else:
                    axis = self._with_versions(self._axis_row(owner_id, axis_id))
                    if self._id(expected_version) != axis['version_id']:
                        raise RevisionConflict('This axis has changed. Reload it before saving.')
                    self.connection.execute('UPDATE axes SET name = ?, name_key = ? WHERE id = ? AND owner_id = ?',
                                            (name, name.casefold(), axis_id, owner_id))
                    if (context, questions) == (axis['context'], axis['questions']):
                        return self._with_versions(self._axis_row(owner_id, axis_id))
                    number = axis['version_number'] + 1
                self.connection.execute('INSERT INTO axis_versions(axis_id, version_number, context, questions) VALUES (?, ?, ?, ?)',
                                        (axis_id, number, context, json.dumps(questions)))
                return self._with_versions(self._axis_row(owner_id, axis_id))
        except sqlite3.IntegrityError as exc:
            raise RevisionConflict('An axis with this name already exists.') from exc

    def axes(self, owner_id: int) -> list[dict]:
        return [self._with_versions(row) for row in self.connection.execute(
            'SELECT id, name FROM axes WHERE owner_id = ? ORDER BY name_key', (owner_id,))]

    def delete_axis(self, owner_id: int, axis_id: int, expected_version: int) -> None:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            axis = self._with_versions(self._axis_row(owner_id, axis_id))
            if self._id(expected_version) != axis['version_id']:
                raise RevisionConflict('This axis has changed. Reload it before deleting.')
            self.connection.execute('DELETE FROM axes WHERE owner_id = ? AND id = ?', (owner_id, axis_id))

    def edit_list(self, owner_id: int, body: dict) -> dict:
        action, ids, list_id = body.get('action'), body.get('ids'), body.get('list_id')
        if action not in ('create', 'add', 'remove') or not isinstance(ids, list) or not 1 <= len(ids) <= 10000:
            raise ValueError('Invalid list action or selection.')
        ids = list(dict.fromkeys(ArticleStore.normalize_id(uid) for uid in ids))
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            if action == 'create':
                name = self._name(body.get('name'))
                try:
                    list_id = self.connection.execute('''INSERT INTO account_lists(owner_id, name, name_key)
                        VALUES (?, ?, ?)''', (owner_id, name, name.casefold())).lastrowid
                except sqlite3.IntegrityError as exc:
                    raise RevisionConflict('A list with this name already exists.') from exc
            elif not self.connection.execute('SELECT 1 FROM account_lists WHERE owner_id = ? AND id = ?',
                                             (owner_id, self._id(list_id))).fetchone():
                raise NotFound('List not found.')
            before = self.connection.total_changes
            sql = ('DELETE FROM account_list_items WHERE list_id = ? AND arxiv_id = ?' if action == 'remove'
                   else 'INSERT OR IGNORE INTO account_list_items(list_id, arxiv_id) VALUES (?, ?)')
            try:
                self.connection.executemany(sql, [(list_id, uid) for uid in ids])
            except sqlite3.IntegrityError as exc:
                raise NotFound('Article not found.') from exc
            changed = self.connection.total_changes - before
            self.connection.execute('''DELETE FROM account_lists WHERE id = ? AND owner_id = ?
                AND NOT EXISTS (SELECT 1 FROM account_list_items WHERE list_id = ?)''', (list_id, owner_id, list_id))
            return {'list_id': list_id, 'changed': changed}

    def save_settings(self, owner_id: int, body: dict) -> None:
        def valid(value, upper):
            return type(value) in (int, float) and 0 <= value <= upper

        weights = body.get('area_weights')
        if (not isinstance(weights, list) or len(weights) != 4 or not all(valid(w, 100) for w in weights)
                or weights != sorted(weights)):
            raise ValueError('Use four ascending level weights between 0 and 100.')
        context, confidence = body.get('min_context'), body.get('min_confidence')
        if not all(valid(value, 1) for value in (context, confidence)):
            raise ValueError('Thresholds must be between 0 and 1.')
        definition = json.dumps(dict(area_weights=weights, min_context=context, min_confidence=confidence))
        with self.connection:
            self.connection.execute('''INSERT INTO account_settings VALUES (?, ?)
                ON CONFLICT(owner_id) DO UPDATE SET definition = excluded.definition''', (owner_id, definition))

    def reviewed_axes(self, owner_id: int, axis_ids: list[int]) -> list[dict]:
        return [self._with_versions(self._axis_row(owner_id, axis_id)) for axis_id in axis_ids]

    def has_axis_result(self, uid: str, owner_id: int, axis_id: int) -> bool:
        return self.connection.execute('''SELECT 1 FROM axis_results r
            JOIN axis_versions v ON v.id = r.axis_version_id JOIN axes a ON a.id = v.axis_id
            WHERE r.arxiv_id = ? AND a.owner_id = ? AND a.id = ? LIMIT 1''', (uid, owner_id, axis_id)).fetchone() is not None

    def save_axis_results(self, uid: str, results: list[tuple[int, dict]], model: str, tokens: int | None) -> None:
        with self.connection:
            request_id = self.connection.execute('''INSERT INTO axis_model_requests(arxiv_id, model, input_tokens)
                VALUES (?, ?, ?)''', (uid, model, tokens)).lastrowid
            self.connection.executemany('''INSERT INTO axis_results(arxiv_id, axis_version_id, definition, request_id)
                VALUES (?, ?, ?, ?) ON CONFLICT(arxiv_id, axis_version_id) DO UPDATE SET
                definition = excluded.definition, request_id = excluded.request_id, evaluated_at = excluded.evaluated_at''',
                [(uid, version_id, json.dumps(result), request_id) for version_id, result in results])

    def _attach_evaluations(self, articles: dict, axes: list[dict], owner_id: int, weights: list[int]) -> None:
        current = {axis['id']: axis['version_id'] for axis in axes}
        rows = self.connection.execute('''SELECT e.*, a.id AS axis_id, v.version_number, r.model, r.input_tokens
            FROM axis_results e JOIN axis_versions v ON v.id = e.axis_version_id
            JOIN axes a ON a.id = v.axis_id LEFT JOIN axis_model_requests r ON r.id = e.request_id
            WHERE a.owner_id = ? ORDER BY e.evaluated_at DESC, v.version_number DESC''', (owner_id,))
        for row in rows:
            axis_id, version_id = row['axis_id'], row['axis_version_id']
            value = json.loads(row['definition'])
            value.update(metric(value['probabilities'], weights), axis_id=axis_id, version_id=version_id,
                         version_number=row['version_number'], outdated=current[axis_id] != version_id,
                         model=row['model'], input_tokens=row['input_tokens'], evaluated_at=row['evaluated_at'])
            article = articles[row['arxiv_id']]
            article['history'].append(value)
            if axis_id not in article['evaluations'] or not value['outdated']:
                article['evaluations'][axis_id] = value

    def snapshot(self, owner_id: int) -> dict:
        with self.connection:
            self.connection.execute('BEGIN')
            settings = self.connection.execute('SELECT definition FROM account_settings WHERE owner_id = ?', (owner_id,)).fetchone()
            settings = json.loads(settings[0]) if settings else dict(area_weights=WEIGHTS, min_context=.7, min_confidence=.5)
            articles = [ArticleStore.decode(row) for row in self.connection.execute('SELECT * FROM articles ORDER BY arxiv_id')]
            by_id = {}
            for article in articles:
                article.update(list_ids=[], evaluations={}, history=[], scite_indicator=scite_indicator(article))
                by_id[article['arxiv_id']] = article
            for row in self.connection.execute('''SELECT i.list_id, i.arxiv_id FROM account_list_items i
                    JOIN account_lists l ON l.id = i.list_id WHERE l.owner_id = ? ORDER BY i.list_id''', (owner_id,)):
                by_id[row['arxiv_id']]['list_ids'].append(row['list_id'])
            lists = [dict(row) for row in self.connection.execute('''SELECT l.id, l.name, count(i.arxiv_id) AS count
                FROM account_lists l JOIN account_list_items i ON i.list_id = l.id WHERE l.owner_id = ?
                GROUP BY l.id ORDER BY l.name_key''', (owner_id,))]
            axes = self.axes(owner_id)
            self._attach_evaluations(by_id, axes, owner_id, settings['area_weights'])
            return dict(axes=axes, articles=articles, lists=lists, area_rubric=RUBRIC, **settings)
