"""The archive client: one GET helper that returns Arctic Shift's `data` field.

No network: httpx.AsyncClient is faked and the throttle is disabled.
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

import pytest

import server


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self._payload


class FakeClient:
    """Stands in for httpx.AsyncClient; answers from a queue, records requests."""

    queue: ClassVar[list] = []
    requested: ClassVar[list] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None):
        FakeClient.requested.append((url, dict(params or {})))
        return FakeClient.queue.pop(0)


@pytest.fixture
def fake_http(monkeypatch):
    FakeClient.queue = []
    FakeClient.requested = []
    monkeypatch.setattr(server.httpx, "AsyncClient", FakeClient)

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(server, "_throttle", noop)
    monkeypatch.setattr(server.asyncio, "sleep", noop)
    return FakeClient


def test_archive_get_returns_data(fake_http):
    fake_http.queue = [FakeResponse({"data": [{"id": "a"}]})]
    data = asyncio.run(server._archive_get("/api/posts/ids", {"ids": "a"}))
    assert data == [{"id": "a"}]
    url, params = fake_http.requested[0]
    assert url == server.ARCHIVE_BASE + "/api/posts/ids"
    assert params == {"ids": "a"}


def test_archive_overload_exhausted_raises_unavailable(fake_http):
    overload = {"data": None, "error": "Timeout. Maybe slow down a bit"}
    fake_http.queue = [FakeResponse(overload, 422) for _ in range(20)]
    with pytest.raises(server.ArchiveUnavailable):
        asyncio.run(server._archive_get("/api/posts/search", {"subreddit": "x"}))


def test_archive_error_field_raises(fake_http):
    fake_http.queue = [FakeResponse({"data": None, "error": "bad parameter"}, 400)]
    with pytest.raises(ValueError):
        asyncio.run(server._archive_get("/api/posts/search", {}))


def test_archive_server_error_raises_unavailable(fake_http):
    fake_http.queue = [FakeResponse(None, 502)]
    with pytest.raises(server.ArchiveUnavailable):
        asyncio.run(server._archive_get("/api/posts/search", {}))


def test_iso():
    assert server._iso(0) == "1970-01-01T00:00:00Z"
    assert server._iso(None) is None
