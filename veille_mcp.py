"""Native MCP tools for the shared article catalogue."""

import asyncio
import json
from pathlib import Path

from mcp.server.lowlevel import Server
from mcp.types import Tool
from pydantic import BaseModel, ConfigDict, Field

import catalog_import


class Article(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    arxiv_id: str
    date: str = Field(description='Publication date, YYYY-MM-DD.')
    title: str
    abstract: str
    authors: list[str] = Field(min_length=1)
    categories: list[str] = Field(min_length=1)
    scites: int | None = Field(default=None, ge=0)
    scites_fetched_at: str | None = Field(default=None, description='ISO 8601 observation time with timezone.')


class ImportArguments(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    articles: list[Article] = Field(min_length=1, max_length=catalog_import.MAX_ARTICLES)


class ImportCounts(BaseModel):
    inserted: int = Field(ge=0)
    existing: int = Field(ge=0)


def create_mcp(db: Path) -> Server:
    server = Server('Veille arXiv')
    tool = Tool(name='import_articles', description='Import an arXiv catalogue batch. No model evaluation is requested.',
                inputSchema=ImportArguments.model_json_schema(), outputSchema=ImportCounts.model_json_schema())

    @server.list_tools()
    async def list_tools():
        return [tool]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> dict[str, int]:
        if name != tool.name:
            raise ValueError('Unknown tool.')
        if len(json.dumps(arguments, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')) > catalog_import.MAX_BODY_BYTES:
            raise ValueError('Import arguments exceed 1 MiB.')
        try:
            batch = ImportArguments.model_validate(arguments).model_dump(exclude_unset=True)
        except ValueError:
            raise ValueError('Invalid import arguments.') from None
        return await asyncio.to_thread(catalog_import.import_articles, db, batch['articles'])

    return server
