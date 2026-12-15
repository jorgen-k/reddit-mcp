# Arctic Shift reads Implementation Plan

> **Routing:** native. Steps use checkbox (`- [ ]`) syntax for tracking. Five tasks in one file (`server.py`) plus a skill, so it runs inline.

**Goal:** Every tool reads from the Arctic Shift archive instead of Reddit's ended RSS feeds; the model does the searching with its own web search.

**Architecture:** One helper, `_archive_get`, is the only outbound call and goes through `_throttle`/`_get_with_retry`. Four tools sit on it: `get_post`, `browse_subreddit` and `search_reddit` (names and signatures kept so existing users upgrade without changes) and the new `find_subreddits`. The workflow (web search with `site:reddit.com`, then read) is taught by the server's `instructions` and by a skill in `plugin/`.

**Tech Stack:** Python 3.10+, `mcp>=2.1.1,<3` (`MCPServer`), `httpx`, pytest with a faked `httpx.AsyncClient`.

**Spec:** `docs/superpowers/specs/2026-12-10-arctic-shift-reads-design.md`

## Global Constraints

- Base URL `https://arctic-shift.photon-reddit.com`; the server never calls reddit.com.
- Every outbound request goes through `_throttle` and `_get_with_retry`.
- No `score`, `num_comments` or other vote fields in any output (archive snapshots, not live values).
- Dependency caps unchanged: `mcp>=2.1.1,<3`, `httpx>=0.28.1,<1`.
- Tests never touch the network; `httpx.AsyncClient` is faked as in `tests/test_fetch_json_scope.py`.
- Committed version fields are not touched. Commits only when Jörgen asks (project CLAUDE.md).
- Customer-facing text (README, CHANGELOG, `server.json`/`extension/manifest.json`/`pyproject.toml` descriptions, plugin description) is drafted and shown to Jörgen, never committed without his yes.

## Review Focus

- Arctic Shift overloaded: HTTP 422 with body `{"error": "Timeout. Maybe slow down a bit"}`. Expect retries, then an error saying the archive is unavailable, never an empty result. Test in Task 1.
- A thread URL in the forms web search returns: `https://www.reddit.com/r/x/comments/abc123/slug/`, `https://old.reddit.com/r/x/comments/abc123/`, `https://redd.it/abc123`, with or without query string. Expect the same post id `abc123`. Test in Task 2.
- A URL that is not a thread (a subreddit page, a user page). Expect a `ValueError` naming what was expected, no request made. Test in Task 2.
- A post the archive does not have yet (empty `data`). Expect an error that says the archive does not have it, not a crash on `data[0]`. Test in Task 2.
- A collapsed comment branch (`"kind": "more"`). Expect it summarized as a count of hidden replies, not dropped silently and not shown as a comment. Test in Task 2.

---

### Task 1: Archive client

**Files:**
- Modify: `server.py` (constants, `_get_with_retry`, new `_archive_get`, `_iso`)
- Test: `tests/test_retry.py`, new `tests/test_archive.py`

**Interfaces:**
- Produces: `ARCHIVE_BASE = "https://arctic-shift.photon-reddit.com"`; `async def _archive_get(path: str, params: dict) -> list | dict` returning the response's `data` field; `class ArchiveUnavailable(RuntimeError)`; `def _iso(ts: float | int | None) -> str | None` (UTC ISO 8601).

- [ ] **Step 1: Write failing tests.** In `tests/test_retry.py`: `test_overload_422_is_retried` (first response 422 with JSON `{"data": null, "error": "Timeout. Maybe slow down a bit"}`, second 200; asserts the 200 is returned and one backoff sleep happened). In `tests/test_archive.py`: `test_archive_get_returns_data` (200 `{"data": [{"id": "a"}]}` → `[{"id": "a"}]`, requested URL starts with `ARCHIVE_BASE`); `test_archive_overload_exhausted_raises_unavailable` (always 422 timeout → `pytest.raises(ArchiveUnavailable)`); `test_archive_error_field_raises` (400 `{"data": null, "error": "..."}` → `ValueError`); `test_iso` (`_iso(0) == "1970-01-01T00:00:00Z"`, `_iso(None) is None`).
- [ ] **Step 2: Run `uv run --group dev pytest -q tests/test_retry.py tests/test_archive.py`.** Expected: the new tests fail on their assertions (add `ARCHIVE_BASE`, `ArchiveUnavailable`, a stub `_archive_get` and `_iso` returning `None` first so they import).
- [ ] **Step 3: Implement.** `_get_with_retry` treats 429 and a 422 whose JSON `error` starts with `"Timeout"` as retryable; on exhaustion it raises `ArchiveUnavailable`. `_archive_get` opens the client with `USER_AGENT`, calls `_get_with_retry`, raises `ValueError` with the `error` text when it is set, otherwise returns `data`. Default `USER_AGENT` becomes `"reddit-rss-mcp (+https://github.com/jorgen-k/reddit-mcp)"`; `REDDIT_USER_AGENT` override kept.
- [ ] **Step 4: Run the same command.** Expected: PASS, including the existing retry tests.

### Task 2: `get_post` from the archive

**Files:**
- Modify: `server.py` (`get_post`, new `_post_id_from_url`, `_refine_post`, `_refine_tree`)
- Test: `tests/test_get_post.py`

**Interfaces:**
- Consumes: `_archive_get`, `_iso`, `_truncate` (Task 1 / existing).
- Produces: `def _post_id_from_url(url: str) -> str`; `def _refine_post(p: dict) -> dict` with keys `id, title, author, subreddit, created, link, text, locked` (`link` = `"https://www.reddit.com" + permalink`, `text` = `selftext` truncated, or the post's `url` for link posts); `async def get_post(url: str, comment_limit: int = 50) -> dict` returning `{"post": ..., "comments": [...], "hidden_replies": int}`, each comment `{id, author, created, text, replies: [...]}`.

- [ ] **Step 1: Write failing tests** with fixtures shaped like the real responses (`/api/posts/ids?ids=<id>` → `{"data": [post]}`; `/api/comments/tree?link_id=t3_<id>&limit=<n>` → `{"data": [{"kind": "t1", "data": {..., "replies": {"data": {"children": [...]}}}}, {"kind": "more", "data": {"children": ["x", "y"]}}]}`; `replies` may be `""`):
  - `test_post_id_from_url` parametrized over the three URL forms in Review Focus, plus a query string → `"abc123"`.
  - `test_post_id_rejects_non_thread_url` (`https://www.reddit.com/r/python/`, `https://www.reddit.com/user/x`) → `ValueError`, and no request recorded.
  - `test_get_post_nests_replies` (reply sits under its parent's `replies`).
  - `test_get_post_counts_collapsed` (`more` with 2 children → `hidden_replies == 2`, no comment with kind `more`).
  - `test_get_post_has_no_vote_fields` (no `score`/`num_comments` anywhere in the output, checked recursively).
  - `test_get_post_missing_from_archive` (`{"data": []}` → `RuntimeError` that is not `IndexError`).
  - `test_get_post_passes_comment_limit` (`limit` param equals `comment_limit`).
- [ ] **Step 2: Run `uv run --group dev pytest -q tests/test_get_post.py`.** Expected: fail on assertions (stubs in place first).
- [ ] **Step 3: Implement.** `_post_id_from_url`: id is the segment after `comments` in the path, or the single path segment on `redd.it`. `get_post` fetches post, then tree; `text` of comments is `body` truncated. Docstring per the project rule (situation, not mechanism): read one thread in full to see what has been said before deciding to comment; mentions that the reply tree is included, that `locked` means no new comments, and that content comes from an archive that can lag Reddit by minutes.
- [ ] **Step 4: Run the same command.** Expected: PASS.

### Task 3: `browse_subreddit`, `search_reddit`, `find_subreddits`

**Files:**
- Modify: `server.py`
- Test: `tests/test_subreddits.py`

**Interfaces:**
- Consumes: `_archive_get`, `_refine_post`.
- Produces: `async def browse_subreddit(subreddit: str, sort: str = "hot", time_filter: str = "day", limit: int = 25) -> dict` → `{"subreddit", "count", "posts": [_refine_post...]}` via `/api/posts/search` with `sort=desc` (`sort`/`time_filter` accepted, ignored); `async def search_reddit(query: str, subreddit: str | None = None, sort: str = "relevance", time_filter: str = "all", limit: int = 25) -> dict` → `{"query", "count", "results": [...]}` via `/api/posts/search` with `subreddit`, `query`, `sort=desc`; `async def find_subreddits(prefix: str, limit: int = 10) -> dict` → `{"count", "subreddits": [{"name", "subscribers", "description", "rules": [{"title", "description"}]}]}` via `/api/subreddits/search` (`subreddit_prefix`, `limit`) and one `/api/subreddits/rules` call with all names comma-joined.

- [ ] **Step 1: Write failing tests:** `test_browse_params` (`r/` prefix stripped, `sort == "desc"`, limit clamped to 1..100, old `sort="top"` still accepted); `test_search_params` (`query` and `subreddit` sent); `test_search_without_subreddit_raises` (`ValueError`, no request recorded); `test_find_subreddits_attaches_rules` (rules matched by name, case-insensitive; a subreddit with no rules entry gets `[]`); `test_find_subreddits_one_rules_call` (two subreddits → exactly one rules request).
- [ ] **Step 2: Run `uv run --group dev pytest -q tests/test_subreddits.py`.** Expected: fail on assertions.
- [ ] **Step 3: Implement.** Docstrings: `browse_subreddit` for seeing what a known community posts lately, newest first; `search_reddit` for finding threads on a topic inside a known community, saying that it cannot search all of Reddit (use your own web search with `site:reddit.com` for that) and can time out on very large subreddits; `find_subreddits` for choosing where to post, saying to read the rules (self-promotion especially) before suggesting a post, and that the prefix matches names, not topics.
- [ ] **Step 4: Run the same command.** Expected: PASS.

### Task 4: Remove RSS, add `instructions`

**Files:**
- Modify: `server.py` (delete `fetch_json`, `_fetch_feed`, `_refine_entry`, `_html_to_text`, `_is_reddit_host`, `_allow_any_url`, `ATOM`, `REDDIT_BASE`, `xml`/`html` imports; module docstring), `.github/workflows/test.yml` (tool-name assertion), `CLAUDE.md` (tool count, `fetch_json` constraint, RSS rate-limit note)
- Delete: `tests/test_fetch_json_scope.py` (its subject no longer exists)

- [ ] **Step 1: Delete the code and the test file; set `MCPServer("reddit", instructions=...)`.** Instructions, in plain prose for the model: this server cannot search all of Reddit; find threads and subreddits with your own web search (`site:reddit.com <topic>`), then read threads with `get_post`; use `find_subreddits` and its rules before suggesting where to post; content comes from the Arctic Shift archive, which can lag and can be unavailable.
- [ ] **Step 2: CI assertion becomes** `['browse_subreddit', 'find_subreddits', 'get_post', 'search_reddit']`; run that snippet locally: `uv run python -c "import asyncio, server; print(sorted(t.name for t in asyncio.run(server.mcp.list_tools())))"`. Expected: those four names.
- [ ] **Step 3: Update this repo's `CLAUDE.md`** to the new state (four tools, archive source, no `fetch_json`).
- [ ] **Step 4: Run `uv run --group dev pytest -q`.** Expected: PASS.

### Task 5: Upgrade path, skill and copy drafts

**Files:**
- Modify: `extension/manifest.json` (`args` → `["reddit-rss-mcp@latest"]`)
- Create: `plugin/skills/reddit-research/SKILL.md` (name is a proposal for Jörgen)
- Draft only, not committed: README "Not working" banner, tool sections and install commands with `@latest`, an upgrade note for existing users (`uv cache clean reddit-rss-mcp` or `@latest` in their config), CHANGELOG entry with the same note, descriptions in `pyproject.toml`, `server.json`, `extension/manifest.json`, `plugin/.claude-plugin/plugin.json`

- [ ] **Step 0: Set the `.mcpb` to `@latest`.** Change `extension/manifest.json`'s server `args` to `["reddit-rss-mcp@latest"]` and check the file still parses: `python3 -c "import json; json.load(open('extension/manifest.json'))"`.
- [ ] **Step 1: Write the skill.** Frontmatter `description` triggers on finding Reddit discussions to join or subreddits to post in. Body: the workflow from the `instructions`, in more detail: search the web with `site:reddit.com` and recency words, read the top candidates with `get_post`, report per thread what has been said, whether it is `locked`, and how old it is; for posting, use web search for topic candidates, `find_subreddits` for size and rules, and quote the rule that matters.
- [ ] **Step 2: Draft the copy** in a scratch file and show it to Jörgen. Commit nothing of it until his yes.

## Not in this plan

- Renaming the package `reddit-rss-mcp`, the PyPI project, or the registry entry.
- User pages, multireddits, `/domain/` (what `fetch_json` covered).
- Reddit short links (`/r/x/s/<code>`), which need Arctic Shift's `/api/short_links`.
- Posting or commenting.
- Bumping the plugin's pinned version in `plugin/.mcp.json` or any version field; that rides Jörgen's release.
- Closing issue #8 or writing on GitHub.
- A worktree: `main` stays clean except for these edits, since nothing is committed without Jörgen's word.
