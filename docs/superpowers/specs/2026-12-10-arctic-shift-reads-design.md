# Reading Reddit again after RSS: Arctic Shift reads, the model searches

## Intent

Reddit ended RSS on 2026-11-13 and every tool is down (issue #8). Jörgen uses the server to find discussions on a topic and decide whether to comment, and to find subreddits to post in. Read-only is enough. We take what we can get.

## Decided

- **The server does not search the web.** Searching from Python is not workable (search engines block scrapers, search APIs need keys). The model uses its own web search with `site:reddit.com` and hands thread URLs to the server.
- **The server reads from Arctic Shift** (`https://arctic-shift.photon-reddit.com`), a public Reddit archive with no key. It never calls reddit.com.
- **A skill plus the server's `instructions` teach the workflow:** search with your own web search, read threads with the server, check a subreddit's rules before suggesting a post. The skill ships in `plugin/`; `instructions` carries the same core rule to clients that do not load skills (Claude Desktop via `.mcpb`, Cursor).

## Tools (my call)

- `get_post(url, comment_limit)`: same signature as today. The post and its comment tree (`/api/posts/ids`, `/api/comments/tree`). The reply tree is new; RSS never had it.
- `browse_subreddit(subreddit, sort, time_filter, limit)`: same name and parameters. Always the newest posts (`/api/posts/search`, `sort=desc`); the archive has no hot/top ranking, so `sort` and `time_filter` are accepted and ignored.
- `search_reddit(query, subreddit, sort, time_filter, limit)`: same name and parameters. Keyword search inside one subreddit (`/api/posts/search`, `query`). Without a subreddit it raises an error telling the model to use its own web search with `site:reddit.com`, since the archive cannot search all of Reddit.
- `find_subreddits(prefix)`: the one new tool. Subreddits by name prefix with subscribers and description, plus their rules (`/api/subreddits/search`, `/api/subreddits/rules`).
- `fetch_json` and all RSS code are removed; the archive has no counterpart to it.

## Upgrade path

An existing user upgrades without changing anything they wrote:

- Same package (`reddit-rss-mcp`), command, server name (`reddit`) and tool names where the meaning survives, so skills and prompts that name `get_post`, `browse_subreddit` or `search_reddit` keep working. Only `fetch_json` disappears.
- `uvx` keeps running the version in its cache until the cache is refreshed. New installs and the `.mcpb` therefore run `uvx reddit-rss-mcp@latest`; README and CHANGELOG tell existing users to run `uv cache clean reddit-rss-mcp` or switch their config to `@latest`.
- The plugin's pinned version in `plugin/.mcp.json` follows Jörgen's release as before.

## Constraints

- Outbound requests go through `_throttle` and `_get_with_retry`. Arctic Shift answers overload with HTTP 422 and `"error": "Timeout. Maybe slow down a bit"`; that is treated as retryable, then surfaced as "archive unavailable", never as "no results".
- Arctic Shift's `score` and `num_comments` are snapshots from when it archived the item, not live values. They are left out, in line with the README's honesty about what the server cannot give.
- Arctic Shift has no uptime guarantee and collects through Reddit's Data API, whose public access ends in March 2027. The README says so plainly.
- Tests mock HTTP; none hit Arctic Shift.

## Approaches

- **A, reading tools plus skill (chosen):** rules and per-subreddit listing are what web search does not give reliably, and each tool works on its own when another endpoint is down.
- **B, only `get_post`:** least code, but loses subreddit rules and listing.
- **Web search inside the server:** rejected, see Decided.

## Left out

- Renaming the package `reddit-rss-mcp` or the registry entry (names are Jörgen's; a separate decision).
- User pages, multireddits, `/domain/` (what `fetch_json` covered).
- Posting or commenting.
- README and CHANGELOG text: drafted and shown to Jörgen before commit.
