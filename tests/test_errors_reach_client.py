"""A tool's own explanation of a failure reaches the MCP client.

The SDK hides the message of any exception that is not a ToolError behind a
generic "Error executing tool X". The model needs the real reason (archive
unavailable is not "no results"; use web search for Reddit-wide search).
In-process client, no network.
"""

from __future__ import annotations

import asyncio

import pytest
from mcp.client import Client

import server


def _call(name, args):
    async def run():
        async with Client(server.mcp) as client:
            return await client.call_tool(name, args)

    return asyncio.run(run())


def _text(result):
    return " ".join(getattr(c, "text", "") for c in result.content)


def test_usage_error_explanation_reaches_client():
    with pytest.raises(Exception) as direct:
        asyncio.run(server.search_reddit("backup"))
    result = _call("search_reddit", {"query": "backup"})
    assert result.is_error
    assert str(direct.value) in _text(result)


def test_unavailable_explanation_reaches_client(monkeypatch):
    async def down(path, params):
        raise server.ArchiveUnavailable("archive down for test")

    monkeypatch.setattr(server, "_archive_get", down)
    result = _call("browse_subreddit", {"subreddit": "selfhosted"})
    assert result.is_error
    assert "archive down for test" in _text(result)
