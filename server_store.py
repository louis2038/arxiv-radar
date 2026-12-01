"""SQLite accounts and private server state, distinct from legacy local profiles."""

from pathlib import Path
import re
import sqlite3

from werkzeug.security import check_password_hash, generate_password_hash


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
        values = (self._username(username), self._password_hash(password))
        try:
            with self.connection:
                cursor = self.connection.execute('INSERT INTO accounts(username, password_hash) VALUES (?, ?)', values)
                return cursor.lastrowid
        except sqlite3.IntegrityError as exc:
            raise ValueError('Account already exists.') from exc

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
