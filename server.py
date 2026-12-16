#!/usr/bin/env python3
"""Local MCP server that reads Reddit through the Arctic Shift archive.

Reddit ended its public RSS feeds on 2026-11-13 and is closing public Data API
access, so this server reads the public Arctic Shift archive
(https://arctic-shift.photon-reddit.com) instead. No account, key or OAuth.

It does not search all of Reddit: the archive cannot, and searching the web from
here is not workable. The model finds threads and communities with its own web
search and reads them here. There are no scores or comment counts: the archive
only has snapshots from when it stored an item.
"""

from __future__ import annotations

import asyncio
import os
import random
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

USER_AGENT = os.environ.get(
    "REDDIT_USER_AGENT", "reddit-rss-mcp (+https://github.com/jorgen-k/reddit-mcp)"
)
TIMEOUT = 30.0
TEXT_MAX = 2000

# Retry rate limits (429) and archive overload with backoff (honoring
# Retry-After) and keep a global minimum gap between requests rather than
# failing fast.
MAX_RETRIES = 7  # retries after the first attempt: ~2,4,8,16,32,64,128s backoff
MAX_TOTAL_WAIT = 60.0  # seconds; a tool call gives up rather than outlast the client
BACKOFF_BASE = 2.0  # seconds; per-retry sleep is BACKOFF_BASE * 2**attempt + jitter
MIN_INTERVAL = 1.0  # minimum seconds between outbound requests

ARCHIVE_BASE = "https://arctic-shift.photon-reddit.com"
OVERLOAD_RETRIES = 3

INSTRUCTIONS = """\
This server reads Reddit threads and subreddits from the Arctic Shift archive. \
It cannot search all of Reddit. To find discussions or communities on a topic, \
use your own web search with `site:reddit.com <topic>`, then read the threads it \
finds with get_post, which returns the post and its comment tree. Use \
browse_subreddit and search_reddit to look inside a community you already know. \
Before suggesting where to post, look the subreddit up with find_subreddits and \
read its rules, self-promotion rules especially. The archive can lag Reddit by \
minutes and can be temporarily unavailable; unavailable is not the same as no results.
"""

mcp = MCPServer("reddit", instructions=INSTRUCTIONS)


# Only a ToolError's message reaches the client; the SDK hides any other
# exception behind "Error executing tool X". These carry the reason to the model.
class ArchiveUnavailable(ToolError, RuntimeError):
    """The archive did not answer usefully (overloaded, rate-limiting or down)."""


class ToolUsageError(ToolError, ValueError):
    """The call cannot work as asked; the message says what to do instead."""


class NotInArchive(ToolError, RuntimeError):
    """The archive does not have the requested item."""


def _iso(ts: float | None) -> str | None:
    """A Unix timestamp as UTC ISO 8601, e.g. 2026-12-10T13:34:16Z."""
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_overload(resp) -> bool:
    """Arctic Shift's "try again" answers: 422 "Timeout..." or "Query timed out"."""
    if resp.status_code < 400 or resp.status_code >= 500:
        return False
    try:
        body = resp.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    error = str(body.get("error") or "")
    return error.startswith("Timeout") or "timed out" in error.lower()


async def _archive_get(path: str, params: dict, patient: bool = True) -> list | dict:
    """GET an Arctic Shift endpoint and return its `data` field.

    patient=False makes one attempt, for calls that have a fallback.
    """
    async with httpx.AsyncClient(
        timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        resp = await _get_with_retry(client, f"{ARCHIVE_BASE}{path}", params, patient)
    if resp.status_code >= 500:
        raise ArchiveUnavailable(
            f"The Arctic Shift archive is unavailable right now (HTTP {resp.status_code}). "
            "Try again in a few minutes."
        )
    try:
        body = resp.json()
    except ValueError:
        raise ArchiveUnavailable(
            f"The Arctic Shift archive sent an unreadable answer (HTTP {resp.status_code})."
        )
    if not isinstance(body, dict):
        raise ArchiveUnavailable("The Arctic Shift archive sent an unexpected answer.")
    if body.get("error"):
        raise ToolUsageError(f"The Arctic Shift archive refused the request: {body['error']}")
    return body.get("data")

# Serialize the throttle so concurrent tool calls still respect MIN_INTERVAL.
_throttle_lock = asyncio.Lock()
_last_request_at = 0.0


async def _throttle() -> None:
    """Sleep so successive outbound requests are at least MIN_INTERVAL apart."""
    global _last_request_at
    if MIN_INTERVAL <= 0:
        return
    async with _throttle_lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last_request_at)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_request_at = time.monotonic()


def _parse_retry_after(value: str | None) -> float | None:
    """A wait header as seconds; the HTTP-date form is ignored."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _wait_hint(headers) -> float | None:
    """Seconds the server asks us to wait: X-RateLimit-Reset, else Retry-After."""
    return _parse_retry_after(headers.get("X-RateLimit-Reset")) or _parse_retry_after(
        headers.get("Retry-After")
    )


async def _get_with_retry(
    client: httpx.AsyncClient, url: str, params: dict | None = None, patient: bool = True
) -> httpx.Response:
    """GET with throttling, retrying rate limits, overload and network errors.

    A 429 waits for the server's hint (X-RateLimit-Reset or Retry-After) or an
    exponential backoff with jitter. Overload answers and network errors get the
    same backoff but only OVERLOAD_RETRIES times. All waiting together stays
    under MAX_TOTAL_WAIT, so a struggling archive fails within a minute with
    ArchiveUnavailable instead of outlasting the client's tool timeout.
    With patient=False it makes one attempt and never waits.
    """
    waited = 0.0
    trouble = 0  # overload answers and network errors so far
    for attempt in range(MAX_RETRIES + 1):
        await _throttle()
        hint = None
        try:
            resp = await client.get(url, params=params)
        except httpx.TransportError:
            trouble += 1
        else:
            if resp.status_code == 429:
                hint = _wait_hint(resp.headers)
            elif _is_overload(resp):
                # "Timeout. Maybe slow down a bit" is a rate limit in practice and
                # carries the same reset header as a 429.
                hint = _wait_hint(resp.headers)
                trouble += 1
            else:
                return resp
        if not patient or trouble > OVERLOAD_RETRIES or attempt == MAX_RETRIES:
            break
        budget = MAX_TOTAL_WAIT - waited
        if budget < 1:
            break
        delay = hint if hint is not None else BACKOFF_BASE * (2**attempt) + random.random()
        delay = min(delay, budget)
        await asyncio.sleep(delay)
        waited += delay

    raise ArchiveUnavailable(
        "The Arctic Shift archive is overloaded, rate-limiting or unreachable right "
        "now. Try again in a few minutes; this is not the same as no results."
    )


# --------------------------------------------------------------------------- #
# Refinement helpers
# --------------------------------------------------------------------------- #
def _truncate(text: str | None, limit: int = TEXT_MAX) -> str | None:
    if not text:
        return text
    if len(text) <= limit:
        return text
    return text[:limit] + f"… [truncated, {len(text)} chars total]"


_POST_ID = re.compile(r"[0-9a-z]+")


def _post_id_from_url(url: str) -> str:
    """The post id in a Reddit thread URL (.../comments/<id>/, /gallery/<id>, redd.it/<id>)."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().split(":")[0]
    segments = [s for s in parts.path.split("/") if s]
    candidate = None
    for marker in ("comments", "gallery"):
        if marker in segments:
            i = segments.index(marker)
            if i + 1 < len(segments):
                candidate = segments[i + 1]
            break
    if candidate is None and host in ("redd.it", "www.redd.it") and len(segments) == 1:
        candidate = segments[0]
    if candidate is not None:
        match = _POST_ID.match(candidate.lower())
        if match:
            return match.group(0)
    if len(segments) >= 3 and segments[-2] == "s":
        raise ToolUsageError(
            f"{url!r} is a Reddit share link, which this server cannot resolve. "
            "Open it to get the thread URL (with /comments/<id>/) and pass that."
        )
    raise ToolUsageError(
        f"{url!r} is not a Reddit thread URL. Expected "
        "https://www.reddit.com/r/<subreddit>/comments/<id>/... or https://redd.it/<id>."
    )


def _refine_post(p: dict) -> dict:
    """Reduce an archived post to the useful fields (no vote counts: they are stale)."""
    permalink = p.get("permalink") or ""
    text = p.get("selftext") if p.get("is_self", True) else p.get("url")
    return {
        "id": p.get("id"),
        "title": p.get("title"),
        "author": p.get("author"),
        "subreddit": p.get("subreddit"),
        "created": _iso(p.get("created_utc")),
        "link": f"https://www.reddit.com{permalink}" if permalink else p.get("url"),
        "text": _truncate(text),
        "locked": bool(p.get("locked")),
    }


def _refine_tree(nodes: list) -> tuple[list[dict], int]:
    """Comments as a nested tree, plus how many replies the archive left collapsed."""
    comments: list[dict] = []
    hidden = 0
    for node in nodes or []:
        data = node.get("data") or {}
        if node.get("kind") == "more":
            hidden += len(data.get("children") or [])
            continue
        replies = data.get("replies")
        children = (
            (replies.get("data") or {}).get("children") or [] if isinstance(replies, dict) else []
        )
        nested, nested_hidden = _refine_tree(children)
        hidden += nested_hidden
        comments.append(
            {
                "id": data.get("id"),
                "author": data.get("author"),
                "created": _iso(data.get("created_utc")),
                "text": _truncate(data.get("body")),
                "replies": nested,
            }
        )
    return comments, hidden


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
def _sub_name(subreddit: str) -> str:
    """A subreddit name from "name", "r/name", "/r/name" or a subreddit URL."""
    segments = [s for s in urlsplit(subreddit.strip()).path.split("/") if s]
    for i, seg in enumerate(segments[:-1]):
        if seg.lower() == "r":
            return segments[i + 1]
    return segments[-1] if segments else ""


def _clamp(limit: int, high: int = 100) -> int:
    return max(1, min(int(limit), high))


@mcp.tool()
async def browse_subreddit(
    subreddit: str,
    sort: str = "hot",
    time_filter: str = "day",
    limit: int = 25,
) -> dict:
    """See what a subreddit has posted lately, newest first.

    Use this when the question is about what a specific community is talking
    about right now, or to find fresh threads worth joining in a community you
    already know. Follow up with get_post to read a thread and its comments.

    Posts always come newest first: the archive has no hot/top ranking, so
    `sort` and `time_filter` are accepted but have no effect. No scores or
    comment counts.

    Args:
        subreddit: Subreddit name, with or without the "r/" prefix.
        sort: Accepted for compatibility; posts are always newest first.
        time_filter: Accepted for compatibility; has no effect.
        limit: Number of posts (1-100).
    """
    sub = _sub_name(subreddit)
    posts = await _archive_get(
        "/api/posts/search", {"subreddit": sub, "sort": "desc", "limit": _clamp(limit)}
    )
    refined = [_refine_post(p) for p in posts or []]
    return {"subreddit": sub, "count": len(refined), "posts": refined}


@mcp.tool()
async def get_post(url: str, comment_limit: int = 50) -> dict:
    """Read one Reddit thread in full: the original post plus its comment tree.

    Use this once a web search or a subreddit listing turns up a promising
    thread and you need what people actually wrote in it: the details,
    corrections and disagreements a title never carries, and what has already
    been said before anyone adds a comment. `locked: true` means the thread
    takes no new comments.

    Comments come back nested, replies under the comment they answer.
    `hidden_replies` counts replies the archive left collapsed. There are no
    scores or vote counts. Content comes from the Arctic Shift archive, which
    can lag Reddit by minutes.

    Args:
        url: A Reddit thread URL (e.g.
            https://www.reddit.com/r/python/comments/abc123/title/ or
            https://redd.it/abc123).
        comment_limit: Max comments to return (deeper ones are collapsed).
    """
    post_id = _post_id_from_url(url)
    posts = await _archive_get("/api/posts/ids", {"ids": post_id})
    if not posts:
        raise NotInArchive(
            f"The Arctic Shift archive has no post {post_id} (yet). It may be very "
            "new, removed, or the URL may be wrong."
        )
    limit = max(1, min(int(comment_limit), 25000))
    tree = await _archive_get("/api/comments/tree", {"link_id": f"t3_{post_id}", "limit": limit})
    comments, hidden = _refine_tree(tree)
    return {"post": _refine_post(posts[0]), "comments": comments, "hidden_replies": hidden}


@mcp.tool()
async def search_reddit(
    query: str,
    subreddit: str | None = None,
    sort: str = "relevance",
    time_filter: str = "all",
    limit: int = 25,
) -> dict:
    """Find threads on a topic inside one known subreddit.

    Use this when you know which community discusses the topic and want its
    threads about it, newest first. Follow up with get_post to read one.

    It cannot search all of Reddit. To find threads or communities on a topic
    anywhere on Reddit, use your own web search with `site:reddit.com <topic>`
    and pass the thread URLs to get_post. When the archive's keyword search is
    unavailable, only the subreddit's 100 newest posts are searched and the
    result says so in `note`.

    Args:
        query: Keywords, matched in titles and post text.
        subreddit: The subreddit to search (required; with or without "r/").
        sort: Accepted for compatibility; results are always newest first.
        time_filter: Accepted for compatibility; has no effect.
        limit: Number of results (1-100).
    """
    if not subreddit:
        raise ToolUsageError(
            "search_reddit needs a subreddit: the archive cannot search all of Reddit. "
            "Use your own web search with site:reddit.com to find threads, then "
            "read them with get_post."
        )
    sub = _sub_name(subreddit)
    limit = _clamp(limit)
    try:
        posts = await _archive_get(
            "/api/posts/search",
            {"subreddit": sub, "query": query, "sort": "desc", "limit": limit},
            patient=False,
        )
    except ArchiveUnavailable:
        # The archive's keyword search is often switched off or overloaded while
        # plain listings still work: filter the newest posts here instead.
        newest = await _archive_get(
            "/api/posts/search", {"subreddit": sub, "sort": "desc", "limit": 100}
        )
        words = query.lower().split()
        posts = [
            p
            for p in newest or []
            if all(w in f"{p.get('title') or ''} {p.get('selftext') or ''}".lower() for w in words)
        ][:limit]
        refined = [_refine_post(p) for p in posts]
        return {
            "query": query,
            "count": len(refined),
            "results": refined,
            "note": "The archive's keyword search was unavailable, so only the "
            f"subreddit's 100 newest posts were searched. Older threads on {query!r} "
            "may exist: use your own web search with site:reddit.com for those.",
        }
    refined = [_refine_post(p) for p in posts or []]
    return {"query": query, "count": len(refined), "results": refined}


@mcp.tool()
async def find_subreddits(prefix: str, limit: int = 10) -> dict:
    """Look up subreddits by name, with their size, description and rules.

    Use this when choosing where to post: it shows how big each community is
    and its posting rules. Read the rules (self-promotion rules especially)
    before suggesting a post anywhere.

    It matches the start of subreddit names, not topics. To find communities
    on a topic, use your own web search with `site:reddit.com <topic>` first,
    then look up the names it turns up here.

    Args:
        prefix: The start of a subreddit name, with or without "r/".
        limit: Number of subreddits (1-25).
    """
    found = await _archive_get(
        "/api/subreddits/search",
        {"subreddit_prefix": _sub_name(prefix), "limit": _clamp(limit, 25)},
    )
    found = found or []
    names = [s.get("display_name") for s in found if s.get("display_name")]
    rules_by_name: dict[str, list] = {}
    rules_missing = False
    rules: list = []
    if names:
        try:
            rules = await _archive_get("/api/subreddits/rules", {"subreddits": ",".join(names)})
        except ArchiveUnavailable:
            rules_missing = True
        for entry in rules or []:
            rules_by_name[str(entry.get("subreddit", "")).lower()] = [
                {"title": r.get("short_name"), "description": _truncate(r.get("description"), 600)}
                for r in entry.get("rules") or []
            ]
    subreddits = [
        {
            "name": s.get("display_name"),
            "subscribers": s.get("subscribers"),
            "description": s.get("public_description"),
            "rules": None
            if rules_missing
            else rules_by_name.get(str(s.get("display_name", "")).lower(), []),
        }
        for s in found
    ]
    result: dict = {"count": len(subreddits), "subreddits": subreddits}
    if rules_missing:
        result["note"] = (
            "The archive did not return the rules this time (rules: null means unknown, "
            "not none). Try again before relying on them."
        )
    return result


def main() -> None:
    """Run the server over stdio for MCP clients."""
    mcp.run()


if __name__ == "__main__":
    main()
