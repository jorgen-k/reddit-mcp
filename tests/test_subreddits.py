"""browse_subreddit, search_reddit and find_subreddits read the archive.

No network: _archive_get is replaced by a fake that answers per path.
"""

from __future__ import annotations

import asyncio

import pytest

import server

POST = {
    "id": "abc123",
    "title": "Backups",
    "author": "alice",
    "subreddit": "selfhosted",
    "created_utc": 1765000000,
    "permalink": "/r/selfhosted/comments/abc123/backups/",
    "selftext": "text",
}


@pytest.fixture
def archive(monkeypatch):
    calls: list = []
    answers = {
        "/api/posts/search": [POST],
        "/api/subreddits/search": [
            {"display_name": "selfhosted", "subscribers": 875198, "public_description": "Self-hosting."},
            {"display_name": "SelfHosting", "subscribers": 39272, "public_description": "Beginners."},
        ],
        "/api/subreddits/rules": [
            {"subreddit": "SELFHOSTED", "rules": [{"short_name": "No spam", "description": "Read the guidelines."}]},
        ],
    }

    async def fake(path, params, **kw):
        calls.append((path, dict(params)))
        return answers[path]

    monkeypatch.setattr(server, "_archive_get", fake)
    return {"calls": calls, "answers": answers}


def test_browse_params(archive):
    out = asyncio.run(server.browse_subreddit("r/selfhosted", sort="top", limit=500))
    path, params = archive["calls"][0]
    assert path == "/api/posts/search"
    assert params["subreddit"] == "selfhosted"
    assert params["sort"] == "desc"
    assert params["limit"] == 100
    assert out["posts"][0]["id"] == "abc123"


def test_search_params(archive):
    out = asyncio.run(server.search_reddit("backup", subreddit="selfhosted", limit=0))
    path, params = archive["calls"][0]
    assert path == "/api/posts/search"
    assert params["query"] == "backup"
    assert params["subreddit"] == "selfhosted"
    assert params["limit"] == 1
    assert out["results"][0]["id"] == "abc123"


def test_search_without_subreddit_raises(archive):
    with pytest.raises(ValueError):
        asyncio.run(server.search_reddit("backup"))
    assert archive["calls"] == []


def test_find_subreddits_attaches_rules(archive):
    out = asyncio.run(server.find_subreddits("selfhost"))
    by_name = {s["name"]: s for s in out["subreddits"]}
    assert by_name["selfhosted"]["rules"] == [{"title": "No spam", "description": "Read the guidelines."}]
    assert by_name["SelfHosting"]["rules"] == []
    assert by_name["selfhosted"]["subscribers"] == 875198


def test_find_subreddits_one_rules_call(archive):
    asyncio.run(server.find_subreddits("selfhost"))
    rules_calls = [p for path, p in archive["calls"] if path == "/api/subreddits/rules"]
    assert len(rules_calls) == 1
    assert set(rules_calls[0]["subreddits"].split(",")) == {"selfhosted", "SelfHosting"}


@pytest.mark.parametrize(
    "given", ["https://www.reddit.com/r/selfhosted/", "R/selfhosted", "/r/selfhosted", "selfhosted"]
)
def test_subreddit_name_forms(archive, given):
    asyncio.run(server.browse_subreddit(given))
    assert archive["calls"][0][1]["subreddit"] == "selfhosted"


def test_find_subreddits_keeps_list_when_rules_fail(monkeypatch):
    async def fake(path, params):
        if path == "/api/subreddits/rules":
            raise server.ArchiveUnavailable("overloaded")
        return [{"display_name": "selfhosted", "subscribers": 1, "public_description": "d"}]

    monkeypatch.setattr(server, "_archive_get", fake)
    out = asyncio.run(server.find_subreddits("selfhost"))
    assert out["subreddits"][0]["name"] == "selfhosted"
    assert out["subreddits"][0]["rules"] is None


def _newest(*titles):
    return [dict(POST, id=f"p{i}", title=t, selftext="") for i, t in enumerate(titles)]


def test_search_falls_back_to_filtering_newest(monkeypatch):
    calls = []

    async def fake(path, params, **kw):
        calls.append(dict(params))
        if "query" in params:
            raise server.ArchiveUnavailable("keyword search down")
        return _newest("Backup Tools for NAS", "DNS setup", "nas backup howto")

    monkeypatch.setattr(server, "_archive_get", fake)
    out = asyncio.run(server.search_reddit("backup nas", subreddit="selfhosted"))
    assert [p["title"] for p in out["results"]] == ["Backup Tools for NAS", "nas backup howto"]
    assert out.get("note")
    assert calls[-1]["limit"] == 100


def test_search_fallback_respects_limit(monkeypatch):
    async def fake(path, params, **kw):
        if "query" in params:
            raise server.ArchiveUnavailable("keyword search down")
        return _newest("backup a", "backup b", "backup c")

    monkeypatch.setattr(server, "_archive_get", fake)
    out = asyncio.run(server.search_reddit("backup", subreddit="selfhosted", limit=2))
    assert out["count"] == 2


def test_keyword_search_tried_without_long_retries(monkeypatch):
    seen = []

    async def fake(path, params, **kw):
        seen.append(kw)
        return [POST]

    monkeypatch.setattr(server, "_archive_get", fake)
    asyncio.run(server.search_reddit("backup", subreddit="selfhosted"))
    assert seen[0].get("patient") is False
