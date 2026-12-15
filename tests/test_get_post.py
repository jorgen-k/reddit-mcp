"""get_post reads one thread from the archive: the post plus its comment tree.

No network: _archive_get is replaced by a fake that answers per path.
"""

from __future__ import annotations

import asyncio

import pytest

import server

POST = {
    "id": "abc123",
    "title": "Which backup tool?",
    "author": "alice",
    "subreddit": "selfhosted",
    "created_utc": 1765000000,
    "permalink": "/r/selfhosted/comments/abc123/which_backup_tool/",
    "selftext": "I need advice.",
    "is_self": True,
    "url": "https://www.reddit.com/r/selfhosted/comments/abc123/which_backup_tool/",
    "locked": False,
    "score": 42,
    "num_comments": 3,
}


def comment(cid, parent, body, replies=None):
    return {
        "kind": "t1",
        "data": {
            "id": cid,
            "author": "bob",
            "parent_id": parent,
            "created_utc": 1765000100,
            "body": body,
            "score": 7,
            "replies": {"data": {"children": replies}} if replies else "",
        },
    }


TREE = [
    comment("c1", "t3_abc123", "Use restic.", [comment("c2", "t1_c1", "Agreed.")]),
    {"kind": "more", "data": {"id": "m1", "parent_id": "t3_abc123", "children": ["x", "y"]}},
]


@pytest.fixture
def archive(monkeypatch):
    calls: list = []
    answers = {"/api/posts/ids": [POST], "/api/comments/tree": TREE}

    async def fake(path, params):
        calls.append((path, dict(params)))
        return answers[path]

    monkeypatch.setattr(server, "_archive_get", fake)
    return {"calls": calls, "answers": answers}


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/selfhosted/comments/abc123/which_backup_tool/",
        "https://old.reddit.com/r/selfhosted/comments/abc123/",
        "https://redd.it/abc123",
        "https://www.reddit.com/r/selfhosted/comments/abc123/which_backup_tool/?utm_source=x",
        "/r/selfhosted/comments/abc123/which_backup_tool/",
        "https://www.redd.it/abc123",
        "https://www.reddit.com/gallery/abc123",
        "https://www.reddit.com/r/selfhosted/comments/ABC123/x/",
        "https://www.reddit.com/r/selfhosted/comments/abc123.json",
        "https://www.reddit.com/r/selfhosted/comments/abc123/slug/c9x8y7/",
    ],
)
def test_post_id_from_url(url):
    assert server._post_id_from_url(url) == "abc123"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/python/",
        "https://www.reddit.com/user/x",
        "https://www.reddit.com/r/python/s/AbCdEf123",
    ],
)
def test_post_id_rejects_non_thread_url(url, archive):
    with pytest.raises(ValueError):
        asyncio.run(server.get_post(url))
    assert archive["calls"] == []


def test_get_post_nests_replies(archive):
    out = asyncio.run(server.get_post(POST["url"]))
    assert out["post"]["id"] == "abc123"
    top = out["comments"][0]
    assert top["id"] == "c1"
    assert [r["id"] for r in top["replies"]] == ["c2"]


def test_get_post_counts_collapsed(archive):
    out = asyncio.run(server.get_post(POST["url"]))
    assert out["hidden_replies"] == 2
    assert [c["id"] for c in out["comments"]] == ["c1"]


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def test_get_post_has_no_vote_fields(archive):
    out = asyncio.run(server.get_post(POST["url"]))
    assert not {"score", "num_comments", "ups"} & set(_keys(out))


def test_get_post_reports_locked(archive):
    archive["answers"]["/api/posts/ids"] = [dict(POST, locked=True)]
    out = asyncio.run(server.get_post(POST["url"]))
    assert out["post"]["locked"] is True


def test_get_post_missing_from_archive(archive):
    archive["answers"]["/api/posts/ids"] = []
    with pytest.raises(RuntimeError):
        asyncio.run(server.get_post(POST["url"]))


def test_get_post_passes_comment_limit(archive):
    asyncio.run(server.get_post(POST["url"], comment_limit=7))
    tree_call = next(p for path, p in archive["calls"] if path == "/api/comments/tree")
    assert tree_call["limit"] == 7
    assert tree_call["link_id"] == "t3_abc123"


def test_get_post_caps_comment_limit(archive):
    asyncio.run(server.get_post(POST["url"], comment_limit=10**9))
    tree_call = next(p for path, p in archive["calls"] if path == "/api/comments/tree")
    assert tree_call["limit"] == 25000


def test_get_post_tolerates_null_replies(archive):
    node = comment("c3", "t3_abc123", "Hi")
    node["data"]["replies"] = {"data": None}
    archive["answers"]["/api/comments/tree"] = [node]
    out = asyncio.run(server.get_post(POST["url"]))
    assert out["comments"][0]["replies"] == []
