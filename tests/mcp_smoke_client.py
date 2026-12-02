"""SDK probe used by the standalone Podman smoke test (not a deployment CLI)."""

import asyncio
import json
import os
from pathlib import Path
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def probe(origin: str, fixture: Path) -> None:
    headers = {'Authorization': f'Bearer {os.environ["VEILLE_IMPORT_TOKEN"]}'}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=5) as http:
        async with streamable_http_client(f'{origin}/mcp', http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert [tool.name for tool in tools.tools] == ['import_articles'], tools
                result = await session.call_tool('import_articles', json.loads(fixture.read_text(encoding='utf-8')))
                assert not result.isError and result.structuredContent is not None, result
                counts = result.structuredContent
                assert set(counts) == {'inserted', 'existing'}, counts
                print(counts['inserted'], counts['existing'])


if __name__ == '__main__':
    origin, fixture = sys.argv[1:]
    asyncio.run(asyncio.wait_for(probe(origin, Path(fixture)), timeout=15))
