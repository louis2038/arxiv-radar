"""Private Veille arXiv server factory and local administration commands."""

from collections.abc import Mapping
import os
from pathlib import Path
import secrets
from typing import Any

import click
from flask import Flask, abort, current_app, g, redirect, render_template_string, request, send_from_directory, session, url_for
from flask.cli import with_appcontext

from axis_evaluations import AxisEvaluationService
from catalog_import import IMPORT_PATH, MAX_BODY_BYTES, import_articles, utcp_manual
from server_store import NotFound, RevisionConflict, ServerStore

WEB_ROOT = Path(__file__).resolve().parent / 'web'
LOGIN_PAGE = '''<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Veille arXiv — Sign in</title>
<main><h1>Sign in to Veille arXiv</h1>{% if error %}<p role="alert">Invalid username or password.</p>{% endif %}
<form action="{{ url_for('login') }}" method="post">
<input type="hidden" name="csrf_token" value="{{ csrf }}">
<label>Username <input name="username" autocomplete="username" required></label>
<label>Password <input type="password" name="password" autocomplete="current-password" required></label>
<button>Sign in</button></form></main></html>'''


def csrf_token() -> str:
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def verify_csrf(submitted: str | None) -> None:
    expected = session.get('csrf')
    if not expected or not submitted or not secrets.compare_digest(expected.encode(), submitted.encode()):
        abort(403)


def create_app(config: Mapping[str, Any] | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_mapping(
        DB_PATH=os.environ.get('VEILLE_DB'),
        SECRET_KEY=os.environ.get('VEILLE_SESSION_SECRET'),
        SESSION_COOKIE_NAME='veille_session',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('VEILLE_SECURE_COOKIE', '').lower() in {'1', 'true'},
        PUBLIC_URL=os.environ.get('VEILLE_PUBLIC_URL'),
        IMPORT_TOKEN=os.environ.get('VEILLE_IMPORT_TOKEN'),
        MAX_CONTENT_LENGTH=MAX_BODY_BYTES,
    )
    if config:
        app.config.update(config)
    if not app.config['DB_PATH'] or not app.config['SECRET_KEY']:
        raise RuntimeError('Set VEILLE_DB and VEILLE_SESSION_SECRET before starting the server.')
    db = Path(app.config['DB_PATH'])
    ServerStore.initialize(db)
    evaluations = AxisEvaluationService(db)

    @app.before_request
    def load_user():
        if request.endpoint == 'receive_articles':
            return None
        account_id = session.get('account_id')
        g.account_id = None
        if account_id is not None:
            with ServerStore(db) as store:
                if store.session_valid(account_id, session.get('auth_revision')):
                    g.account_id = account_id
                else:
                    session.clear()
        if request.path.startswith('/api/'):
            if g.account_id is None:
                return {'error': 'Sign in required.'}, 401
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                verify_csrf(request.headers.get('X-CSRF-Token'))

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.errorhandler(403)
    def forbidden(error):
        if request.path.startswith('/api/'):
            return {'error': 'Unauthorized request.'}, 403
        return error

    @app.get('/')
    def home():
        if g.account_id is None:
            return redirect(url_for('login'))
        return (WEB_ROOT / 'index.html').read_text(encoding='utf-8').replace('__TOKEN__', csrf_token())

    @app.get('/vendor/<path:asset>')
    def vendor(asset):
        return send_from_directory(WEB_ROOT / 'vendor', asset)

    @app.get('/<string:asset>')
    def web_asset(asset):
        if asset not in {'app.js', 'axis-editor.js', 'rich-text.js', 'style.css'}:
            abort(404)
        return send_from_directory(WEB_ROOT, asset)

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'GET':
            return render_template_string(LOGIN_PAGE, csrf=csrf_token(), error=False)
        verify_csrf(request.form.get('csrf_token'))
        with ServerStore(db) as store:
            identity = store.authenticate(request.form.get('username', ''), request.form.get('password', ''))
        if identity is None:
            return render_template_string(LOGIN_PAGE, csrf=csrf_token(), error=True), 401
        session.clear()
        session['account_id'], session['auth_revision'] = identity
        return redirect(url_for('home'))

    @app.post('/logout')
    def logout():
        verify_csrf(request.form.get('csrf_token'))
        session.clear()
        return redirect(url_for('login'))

    @app.get('/utcp')
    def manual():
        base = app.config['PUBLIC_URL']
        if not base:
            return {'error': 'Configure VEILLE_PUBLIC_URL on the server.'}, 503
        return utcp_manual(base)

    @app.post(IMPORT_PATH)
    def receive_articles():
        token = app.config['IMPORT_TOKEN']
        header = request.headers.get('Authorization', '')
        if not token or not secrets.compare_digest(header.encode(), f'Bearer {token}'.encode()):
            return {'error': 'Import key required.'}, 401
        body = json_body()
        if set(body) != {'articles'}:
            raise ValueError('Expected an articles array.')
        return import_articles(db, body['articles'])

    @app.get('/api/data')
    def data():
        job = evaluations.status(g.account_id)
        with ServerStore(db) as store:
            return dict(store.snapshot(g.account_id), job=job, model_error=evaluations.readiness())

    @app.post('/api/axes')
    def save_axis():
        body = json_body()
        with ServerStore(db) as store:
            return store.save_axis(g.account_id, body.get('name'), body.get('context'), body.get('questions'),
                                   axis_id=body.get('axis_id'), expected_version=body.get('expected_version'))

    @app.post('/api/delete-axis')
    def delete_axis():
        body = json_body()
        evaluations.delete_axis(g.account_id, body.get('axis_id'), body.get('expected_version'))
        return {'ok': True}

    @app.post('/api/review')
    def prepare_evaluation():
        body = json_body()
        return evaluations.prepare(g.account_id, body.get('ids'), body.get('axis_ids'), body.get('force', False))

    @app.post('/api/run')
    def run_evaluation():
        return evaluations.start(g.account_id, json_body().get('review_id'))

    @app.post('/api/lists')
    def edit_list():
        with ServerStore(db) as store:
            return store.edit_list(g.account_id, json_body())

    @app.post('/api/settings')
    def save_settings():
        with ServerStore(db) as store:
            store.save_settings(g.account_id, json_body())
        return {'ok': True}

    @app.errorhandler(ValueError)
    def invalid_data(error):
        status = 404 if isinstance(error, NotFound) else 409 if isinstance(error, RevisionConflict) else 400
        return {'error': str(error)}, status

    app.cli.add_command(create_account)
    app.cli.add_command(reset_password)
    return app


def json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError('Expected a JSON object.')
    return body


@click.command('create-account')
@click.argument('username')
@with_appcontext
def create_account(username: str):
    _change_account('create_account', username)


@click.command('reset-password')
@click.argument('username')
@with_appcontext
def reset_password(username: str):
    _change_account('reset_password', username)


def _change_account(action: str, username: str) -> None:
    password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
    try:
        with ServerStore(Path(current_app.config['DB_PATH'])) as store:
            getattr(store, action)(username, password)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
