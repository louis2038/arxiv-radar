"""Loopback launcher; use Gunicorn for VPN deployment."""

import argparse
import os
from pathlib import Path
import secrets

from veille_server import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'Create an account first with: VEILLE_DB=veille-server.sqlite3 '
        'VEILLE_SESSION_SECRET=<local-secret> flask --app veille_server create-account USERNAME. '
        'The local launcher uses a new database by default; do not point it at the original catalogue.'))
    parser.add_argument('--db', type=Path, default=Path('veille-server.sqlite3'))
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    app = create_app({'DB_PATH': args.db, 'SECRET_KEY': os.environ.get('VEILLE_SESSION_SECRET') or secrets.token_urlsafe(32)})
    app.run(host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
