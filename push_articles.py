"""Send a local catalogue export to the Veille server without recollecting."""

import argparse
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from catalog_import import MAX_ARTICLES, MAX_BODY_BYTES, OPTIONAL, REQUIRED, import_url

PREFIX, SUFFIX = b'{"articles":[', b']}'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _batch_bodies(articles):
    entries, size = [], len(PREFIX) + len(SUFFIX)
    empty_size = size
    for article in articles:
        if not isinstance(article, dict) or not all(key in article for key in REQUIRED):
            raise ValueError('Export contains an incomplete catalogue entry.')
        payload = {key: article[key] for key in (*REQUIRED, *OPTIONAL) if key in article}
        encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if empty_size + len(encoded) > MAX_BODY_BYTES:
            raise ValueError('One article exceeds the maximum import size.')
        if len(entries) == MAX_ARTICLES or size + len(encoded) + bool(entries) > MAX_BODY_BYTES:
            yield PREFIX + b','.join(entries) + SUFFIX
            entries, size = [], empty_size
        size += len(encoded) + bool(entries)
        entries.append(encoded)
    if entries:
        yield PREFIX + b','.join(entries) + SUFFIX


def push_export(path: Path, server_url: str, token: str) -> dict[str, int]:
    url = import_url(server_url)
    if not token or any(ord(char) < 33 or ord(char) > 126 for char in token):
        raise ValueError('Configure VEILLE_IMPORT_TOKEN with a nonempty import key.')
    data = json.loads(path.read_text(encoding='utf-8'))
    articles = data.get('articles') if isinstance(data, dict) else None
    if not isinstance(articles, list):
        raise ValueError('Expected an export containing an articles array.')
    totals = dict(inserted=0, existing=0)
    opener = build_opener(NoRedirect())
    for batch in _batch_bodies(articles):
        request = Request(url, batch, headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
        try:
            with opener.open(request, timeout=30) as response:
                result = json.loads(response.read(4096))
        except HTTPError as exc:
            raise ValueError(f'Import failed (HTTP {exc.code}); the export is unchanged.') from exc
        except (URLError, TimeoutError) as exc:
            raise ValueError('Import server unreachable; the export is unchanged.') from exc
        if not isinstance(result, dict) or not all(type(result.get(key)) is int and result[key] >= 0 for key in totals):
            raise ValueError('Unexpected import response; the export is unchanged.')
        for key in totals:
            totals[key] += result[key]
    return totals


def report(totals: dict[str, int]) -> None:
    print(f"Import: {totals['inserted']} new articles, {totals['existing']} already known.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', required=True)
    parser.add_argument('--input', type=Path, required=True)
    options = parser.parse_args()
    try:
        report(push_export(options.input, options.server, os.environ.get('VEILLE_IMPORT_TOKEN', '')))
    except (OSError, ValueError) as exc:
        print(f'Import: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
