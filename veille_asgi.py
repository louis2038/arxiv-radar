"""Serve the native MCP endpoint and the existing Flask site in one process."""

from collections.abc import Mapping
from contextlib import asynccontextmanager
from pathlib import Path
import secrets
from typing import Any
from urllib.parse import urlsplit

from a2wsgi import WSGIMiddleware
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from veille_mcp import create_mcp
from veille_server import create_app


def create_asgi_app(config: Mapping[str, Any] | None = None) -> ASGIApp:
    flask = create_app(config)
    web = WSGIMiddleware(flask, workers=4)
    token = flask.config['IMPORT_TOKEN']
    bearer = f'Bearer {token}'.encode() if token else None
    public_url = flask.config['PUBLIC_URL']
    origin = public_url.rstrip('/') if public_url else None
    allowed_hosts = ['127.0.0.1', '127.0.0.1:*', 'localhost', 'localhost:*', '[::1]', '[::1]:*']
    if origin:
        allowed_hosts.append(urlsplit(origin).netloc)

    manager = StreamableHTTPSessionManager(
        app=create_mcp(Path(flask.config['DB_PATH'])), stateless=True, json_response=True,
        max_request_body_size=2_097_152,
        security_settings=TransportSecuritySettings(allowed_hosts=allowed_hosts, allowed_origins=[origin] if origin else []),
    )

    class ImportEndpoint:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            request = Headers(scope=scope)
            if bearer is None or not secrets.compare_digest(request.get('authorization', '').encode('latin-1'), bearer):
                response = Response(status_code=401, headers={'WWW-Authenticate': 'Bearer', 'Cache-Control': 'no-store'})
            elif any(value != origin for value in request.getlist('origin')):
                response = Response(status_code=403)
            else:
                await manager.handle_request(scope, receive, send)
                return
            await response(scope, receive, send)

    @asynccontextmanager
    async def lifespan(_app):
        async with manager.run():
            yield

    mcp = Starlette(routes=[Route('/mcp', ImportEndpoint())], lifespan=lifespan)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] == 'lifespan' or (scope['type'] == 'http' and scope['path'] == '/mcp'):
            await mcp(scope, receive, send)
        else:
            await web(scope, receive, send)

    return app
