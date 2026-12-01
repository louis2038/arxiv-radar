"""Validate and atomically import a bounded catalogue batch."""

from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from article_store import ArticleStore

MAX_ARTICLES = 100
MAX_BODY_BYTES = 1_048_576
IMPORT_PATH = '/api/import/articles'
REQUIRED = ('arxiv_id', 'date', 'authors', 'title', 'abstract', 'categories')
OPTIONAL = ('scites', 'scites_fetched_at')


def import_url(base: str) -> str:
    parts = urlsplit(base)
    if (parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or parts.path not in ('', '/')):
        raise ValueError('Specify an HTTP(S) server origin, without credentials, path, query or fragment.')
    return base.rstrip('/') + IMPORT_PATH


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError('Invalid Scite timestamp.')
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('Scite timestamp must include a timezone.')
    try:
        return stamp.astimezone(timezone.utc)
    except OverflowError as exc:
        raise ValueError('Invalid Scite timestamp.') from exc


def _validate(article: dict) -> tuple:
    if not isinstance(article, dict) or set(article) - set((*REQUIRED, *OPTIONAL)) or not all(k in article for k in REQUIRED):
        raise ValueError('Invalid catalogue fields.')
    uid = ArticleStore.normalize_id(article['arxiv_id'])
    stamp = article['date']
    if not isinstance(stamp, str) or date.fromisoformat(stamp).isoformat() != stamp:
        raise ValueError('Use YYYY-MM-DD for the publication date.')
    for key in ('title', 'abstract'):
        if not isinstance(article[key], str) or not article[key].strip():
            raise ValueError(f'Invalid {key}.')
        article[key].encode('utf-8')
    for key in ('authors', 'categories'):
        items = article[key]
        if not isinstance(items, list) or not items or not all(isinstance(s, str) and s.strip() for s in items):
            raise ValueError(f'Invalid {key}.')
    scites, observed = (article.get(key) for key in OPTIONAL)
    if scites is not None or observed is not None:
        if type(scites) is not int or not 0 <= scites <= 2**63 - 1:
            raise ValueError('Expected a nonnegative integer Scite count and observation timestamp.')
        observed = _timestamp(observed)
    return (uid, stamp, json.dumps(article['authors']), article['title'], article['abstract'],
            json.dumps(article['categories']), scites, observed)


def import_articles(db: Path, articles: list[dict]) -> dict[str, int]:
    if not isinstance(articles, list) or not 1 <= len(articles) <= MAX_ARTICLES:
        raise ValueError(f'Provide between 1 and {MAX_ARTICLES} articles.')
    validated = [_validate(article) for article in articles]
    if len({row[0] for row in validated}) != len(validated):
        raise ValueError('A batch cannot repeat a canonical arXiv identifier.')
    connection = sqlite3.connect(db, timeout=30)
    inserted = 0
    try:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            for uid, stamp, authors, title, abstract, categories, scites, observed in validated:
                existing = connection.execute('SELECT scites_fetched_at FROM articles WHERE arxiv_id = ?', (uid,)).fetchone()
                if existing is None:
                    connection.execute('''INSERT INTO articles(arxiv_id, publication_date, authors, title, abstract,
                        categories, scites, scites_fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                        (uid, stamp, authors, title, abstract, categories, scites, observed.isoformat() if observed else None))
                    inserted += 1
                elif observed is not None and (existing[0] is None or observed > _timestamp(existing[0])):
                    connection.execute('UPDATE articles SET scites = ?, scites_fetched_at = ? WHERE arxiv_id = ?',
                                       (scites, observed.isoformat(), uid))
        return dict(inserted=inserted, existing=len(validated)-inserted)
    finally:
        connection.close()


def utcp_manual(base: str) -> dict:
    string = {'type': 'string', 'minLength': 1}
    strings = {'type': 'array', 'minItems': 1, 'items': string}
    article = {'type': 'object', 'required': list(REQUIRED), 'additionalProperties': False, 'properties': {
        'arxiv_id': string, 'date': {**string, 'format': 'date'}, 'authors': strings, 'title': string,
        'abstract': string, 'categories': strings, 'scites': {'type': ['integer', 'null'], 'minimum': 0},
        'scites_fetched_at': {'type': ['string', 'null'], 'format': 'date-time'},
    }}
    body = {'type': 'object', 'required': ['articles'], 'additionalProperties': False, 'properties': {
        'articles': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ARTICLES, 'items': article},
    }}
    return {'manual_version': '1.0.0', 'utcp_version': '1.2.0', 'tools': [{
        'name': 'import_articles', 'description': 'Import or refresh one batch of arXiv articles. No model evaluation is requested.',
        'inputs': {'type': 'object', 'required': ['body'], 'properties': {'body': body}},
        'outputs': {'type': 'object', 'required': ['inserted', 'existing'], 'properties': {
            key: {'type': 'integer', 'minimum': 0} for key in ('inserted', 'existing')}},
        'tool_call_template': {'call_template_type': 'http', 'url': import_url(base), 'http_method': 'POST', 'body_field': 'body',
                               'auth': {'auth_type': 'api_key', 'api_key': 'Bearer $VEILLE_IMPORT_TOKEN',
                                        'var_name': 'Authorization', 'location': 'header'}},
    }]}
