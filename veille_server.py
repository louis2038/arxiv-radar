"""Private Veille arXiv server factory and local administration commands."""

from collections.abc import Mapping
import logging
import os
from pathlib import Path
import secrets
from threading import Lock
from time import time
from typing import Any

import click
from flask import (Flask, abort, current_app, flash, g, redirect, render_template, render_template_string,
                   request, send_from_directory, session, url_for)
from flask.cli import with_appcontext
from flask.logging import default_handler

from axis_evaluations import AxisEvaluationService
from catalog_import import MAX_BODY_BYTES
from server_store import NotFound, RevisionConflict, ServerStore

WEB_ROOT = Path(__file__).resolve().parent / 'web'
DELEGATION_SECONDS = 30 * 60
ADMIN_CHALLENGE = 'Basic realm="Arxiv Radar Admin", charset="UTF-8"'
AUDIT_LOG = logging.getLogger(f'{__name__}.audit')
AUDIT_LOG.setLevel(logging.INFO)
AUDIT_LOG.addHandler(default_handler)
AUDIT_LOG.propagate = False
LOGIN_PAGE = '''<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Veille arXiv — Sign in</title>
<main><h1>Sign in to Veille arXiv</h1>{% if error %}<p role="alert">Invalid username or password.</p>{% endif %}
{% for message in get_flashed_messages() %}<p role="status">{{ message }}</p>{% endfor %}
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
    app = Flask(__name__, static_folder=None, template_folder='web')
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
    mutations = Lock()

    def end_delegation(reason: str) -> None:
        delegation = session.pop('delegation', None)
        if delegation:
            session.pop('csrf', None)
            AUDIT_LOG.info('delegation_%s account_id=%d', reason, delegation['account_id'])

    @app.before_request
    def load_user():
        if request.url_rule is None:
            return None
        endpoint = request.endpoint
        api = request.path.startswith('/api/')
        admin = request.path.startswith('/admin/')
        if not (api or admin or endpoint in {'home', 'change_password', 'login', 'logout'}):
            return None
        if admin:
            # Never accept the normal session cookie as proof of admin authentication.
            credentials = request.authorization
            with ServerStore(db) as store:
                if store.admin_revision() is None:
                    return 'Administration is not configured. Run set-admin-password locally.', 503
                g.admin_revision = (store.authenticate_admin(credentials.username or '', credentials.password or '')
                                    if credentials and credentials.type == 'basic' else None)
            if g.admin_revision is None:
                return 'Admin authentication required.', 401, {'WWW-Authenticate': ADMIN_CHALLENGE}
        if request.method == 'POST' and (api or endpoint in {'admin_delete', 'admin_enter', 'change_password'}):
            # Acquire before resolving identity so a request queued behind deletion cannot write as its target.
            # Evaluation methods take their own lock after this one.
            mutations.acquire()
            g.mutations_locked = True
        g.account_id = None
        g.delegated_account = None
        delegation = session.get('delegation')
        account_id = session.get('account_id')
        if delegation or account_id is not None:
            with ServerStore(db) as store:
                if delegation:
                    if (time() >= delegation['expires_at'] or
                            store.admin_revision() != delegation['admin_revision']):
                        end_delegation('expired')
                    else:
                        try:
                            target = store.account_identity(delegation['account_id'])
                        except NotFound:
                            target = None
                        if target and target['auth_revision'] == delegation['auth_revision']:
                            g.account_id = target['id']
                            g.delegated_account = target
                        else:
                            end_delegation('expired')
                    if g.delegated_account is None:
                        if api:
                            return {'error': 'Delegated session expired.', 'code': 'delegation_expired'}, 401
                        if endpoint in {'home', 'change_password'}:
                            return redirect(url_for('admin_dashboard'), code=303)
                elif account_id is not None and store.session_valid(account_id, session.get('auth_revision')):
                    g.account_id = account_id
                elif account_id is not None:
                    session.clear()
        if admin:
            if request.method == 'POST':
                verify_csrf(request.form.get('csrf_token'))
            if g.delegated_account is not None:
                if endpoint == 'admin_dashboard':
                    return redirect(url_for('home'))
                if endpoint != 'admin_leave':
                    abort(403)
        elif api:
            if g.account_id is None:
                return {'error': 'Sign in required.'}, 401
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                verify_csrf(request.headers.get('X-CSRF-Token'))

    @app.teardown_request
    def unlock_mutations(error):
        if g.pop('mutations_locked', False):
            mutations.release()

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
        return render_template('index.html', csrf=csrf_token(), delegated_account=g.delegated_account)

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
        if request.method != 'POST':
            return render_template_string(LOGIN_PAGE, csrf=csrf_token(), error=False)
        verify_csrf(request.form.get('csrf_token'))
        with ServerStore(db) as store:
            identity = store.authenticate(request.form.get('username', ''), request.form.get('password', ''))
        if identity is None:
            return render_template_string(LOGIN_PAGE, csrf=csrf_token(), error=True), 401
        end_delegation('left')
        session.clear()
        session['account_id'], session['auth_revision'] = identity
        return redirect(url_for('home'))

    @app.post('/logout')
    def logout():
        verify_csrf(request.form.get('csrf_token'))
        end_delegation('left')
        session.clear()
        return redirect(url_for('login'))

    @app.route('/change_password', methods=['GET', 'POST'])
    def change_password():
        if g.delegated_account is not None:
            abort(403)
        if g.account_id is None:
            return redirect(url_for('login'))
        if request.method != 'POST':
            return render_template('templates/change_password.html', csrf=csrf_token())
        verify_csrf(request.form.get('csrf_token'))
        try:
            with ServerStore(db) as store:
                store.change_password(g.account_id, session['auth_revision'],
                                      request.form.get('current_password', ''), new_password_from_form())
        except ValueError as exc:
            status = 409 if isinstance(exc, RevisionConflict) else 400
            return render_template('templates/change_password.html', csrf=csrf_token(), error=str(exc)), status
        session.clear()
        flash('Password changed. Sign in with your new password.')
        return redirect(url_for('login'), code=303)

    @app.get('/admin')
    def admin_entry():
        return redirect(url_for('admin_dashboard'))

    def render_dashboard(error=None, status=200):
        with ServerStore(db) as store:
            accounts = store.list_accounts()
        return render_template('templates/admin.html', accounts=accounts, csrf=csrf_token(), error=error), status

    @app.get('/admin/')
    def admin_dashboard():
        return render_dashboard()

    @app.post('/admin/accounts')
    def admin_create():
        try:
            with ServerStore(db) as store:
                account_id = store.create_account(request.form.get('username', ''), new_password_from_form())
        except ValueError as exc:
            return render_dashboard(str(exc), 409 if isinstance(exc, RevisionConflict) else 400)
        AUDIT_LOG.info('account_created account_id=%d', account_id)
        return redirect(url_for('admin_dashboard'), code=303)

    @app.post('/admin/accounts/<int:account_id>/enter')
    def admin_enter(account_id):
        with ServerStore(db) as store:
            account = store.account_identity(account_id)
        session['delegation'] = dict(account_id=account['id'], auth_revision=account['auth_revision'],
                                     admin_revision=g.admin_revision, expires_at=time() + DELEGATION_SECONDS)
        session.pop('csrf', None)
        AUDIT_LOG.info('delegation_entered account_id=%d', account_id)
        return redirect(url_for('home'), code=303)

    @app.post('/admin/leave')
    def admin_leave():
        end_delegation('left')
        return redirect(url_for('admin_dashboard'), code=303)

    @app.route('/admin/accounts/<int:account_id>/delete', methods=['GET', 'POST'])
    def admin_delete(account_id):
        with ServerStore(db) as store:
            account = store.account_identity(account_id)
        if request.method != 'POST':
            return render_template('templates/delete_account.html', account=account, csrf=csrf_token())
        try:
            evaluations.delete_account(account_id, request.form.get('username', ''))
        except ValueError as exc:
            status = 409 if isinstance(exc, RevisionConflict) else 404 if isinstance(exc, NotFound) else 400
            return render_template('templates/delete_account.html', account=account, csrf=csrf_token(),
                                   error=str(exc)), status
        AUDIT_LOG.info('account_deleted account_id=%d', account_id)
        return redirect(url_for('admin_dashboard'), code=303)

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
        if request.path.startswith('/admin/'):
            return render_dashboard(str(error), status)
        return {'error': str(error)}, status

    app.cli.add_command(create_account)
    app.cli.add_command(reset_password)
    app.cli.add_command(set_admin_password)
    return app


def new_password_from_form() -> str:
    password = request.form.get('new_password', '')
    if password != request.form.get('confirm_password', ''):
        raise ValueError('The new passwords do not match.')
    return password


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


@click.command('set-admin-password')
@with_appcontext
def set_admin_password():
    password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
    try:
        with ServerStore(Path(current_app.config['DB_PATH'])) as store:
            store.set_admin_password(password)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


def _change_account(action: str, username: str) -> None:
    password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
    try:
        with ServerStore(Path(current_app.config['DB_PATH'])) as store:
            getattr(store, action)(username, password)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
