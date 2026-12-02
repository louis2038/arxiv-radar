"""Send a local catalogue export to the Veille server without recollecting."""

import argparse
import asyncio
from datetime import timedelta
from ipaddress import ip_address
from itertools import chain
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

from catalog_import import MAX_ARTICLES, MAX_BODY_BYTES, OPTIONAL, REQUIRED

PREFIX, SUFFIX = b'{"articles":[', b']}'


def _mcp_url(base: str) -> str:
    if any(ord(char) <= 32 or ord(char) == 127 or char in '\\?#' for char in base):
        raise ValueError('Specify an HTTP(S) server origin, without credentials, path, query or fragment.')
    parts = urlsplit(base)
    if (parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username is not None
            or parts.path not in ('', '/')):
        raise ValueError('Specify an HTTP(S) server origin, without credentials, path, query or fragment.')
    if parts.port == 0:
        raise ValueError('Specify a valid server port.')
    if parts.scheme == 'http' and parts.hostname != 'localhost':
        try:
            loopback = ip_address(parts.hostname).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError('HTTPS is required outside loopback.')
    return base.rstrip('/') + '/mcp'


def _batches(articles):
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
            yield entries
            entries, size = [], empty_size
        size += len(encoded) + bool(entries)
        entries.append(payload)
    if entries:
        yield entries


def push_export(path: Path, server_url: str, token: str) -> dict[str, int]:
    url = _mcp_url(server_url)
    if not token or any(ord(char) < 33 or ord(char) > 126 for char in token):
        raise ValueError('Configure VEILLE_IMPORT_TOKEN with a nonempty import key.')
    data = json.loads(path.read_text(encoding='utf-8'))
    articles = data.get('articles') if isinstance(data, dict) else None
    if not isinstance(articles, list):
        raise ValueError('Expected an export containing an articles array.')
    return asyncio.run(_push(url, token, _batches(articles)))


async def _push(url: str, token: str, batches) -> dict[str, int]:
    import httpx
    from mcp import ClientSession, McpError
    from mcp.client.streamable_http import streamable_http_client

    async def reject_redirect(response):
        # The MCP SDK otherwise follows selected same-origin redirects itself.
        if response.is_redirect:
            raise httpx.RequestError('MCP redirects are disabled.', request=response.request)

    totals = dict(inserted=0, existing=0)
    first = next(batches, None)
    if first is None:
        return totals

    error = None
    try:
        # Cleartext is allowed only on loopback; do not send its Bearer token through an environment proxy.
        async with httpx.AsyncClient(headers={'Authorization': f'Bearer {token}'}, timeout=30,
                                     trust_env=urlsplit(url).scheme == 'https', follow_redirects=False,
                                     event_hooks={'response': [reject_redirect]}) as http:
            async with streamable_http_client(url, http_client=http) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as session:
                    await session.initialize()
                    for batch in chain((first,), batches):
                        result = await session.call_tool('import_articles', {'articles': batch})
                        counts = result.structuredContent
                        if result.isError:
                            error = 'The server rejected the import batch.'
                            break
                        if (not isinstance(counts, dict) or set(counts) != totals.keys()
                                or not all(type(value) is int and value >= 0 for value in counts.values())
                                or sum(counts.values()) != len(batch)):
                            error = 'Unexpected MCP import response.'
                            break
                        for key in totals:
                            totals[key] += counts[key]
    except (ExceptionGroup, httpx.HTTPError, McpError):
        error = 'MCP connection or protocol error; check the server URL and import key.'
    if error:
        raise ValueError(f'{error} The export is unchanged.')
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
