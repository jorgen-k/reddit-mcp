# reddit-mcp

<!-- mcp-name: io.github.jorgen-k/reddit-mcp -->

**Read Reddit from local MCP-compatible clients, including Claude Code, Codex, and ChatGPT Desktop, without an API key.** No app registration, no account.

**Working again since 2.0.0.** Reddit ended its public RSS feeds on 13 November 2026 and is closing public access to its Data API. This server now reads Reddit from [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift), a public archive of Reddit posts and comments that runs minutes behind the site.

It does not search all of Reddit; the archive cannot. Your AI client finds threads and communities with its own web search (`site:reddit.com <topic>`), and this server reads them: a thread with its full comment tree, a subreddit's newest posts, keyword search inside a subreddit, and a subreddit's rules.

**What you don't get:** scores, upvote ratios, comment counts, and search across all of Reddit. The archive's scores are snapshots from when it stored a post, so they are left out rather than shown wrong.

**Already installed?** `uvx` keeps running the version it has cached, so restarting is not enough. Run `uv cache clean reddit-rss-mcp` once, or change `reddit-rss-mcp` to `reddit-rss-mcp@latest` in your configuration so every start picks up the newest release. Tool names are unchanged; only `fetch_json` is gone.

## Install

`reddit-rss-mcp` is on PyPI (the plain `reddit-mcp` name belongs to an unrelated
project). You need [`uv`](https://docs.astral.sh/uv/) on your machine; it handles
Python and dependencies itself, and there is nothing else to set up.

**Claude Code:**

```sh
claude mcp add reddit --scope user -- uvx reddit-rss-mcp@latest
```

Verify with `claude mcp get reddit` or `claude mcp list`. If Claude Code cannot
find `uvx`, use its absolute path (`which uvx`) instead of the bare command.

**Codex CLI:**

```sh
codex mcp add reddit -- uvx reddit-rss-mcp@latest
```

Verify with `codex mcp list`. To use a local checkout instead, run:

```sh
codex mcp add reddit -- uv --directory "$(pwd)" run server.py
```

Codex also supports a project-scoped `.codex/config.toml`, but this repository
does not include one because it would configure and launch the server
automatically for every trusted checkout.

**ChatGPT Desktop:** it shares MCP configuration with Codex, so the Codex command
above also installs Reddit for ChatGPT Desktop. Restart the ChatGPT app, then use
`/mcp` to see the connected server. You can also add it in **Settings → MCP
servers → Add server**, choose **STDIO**, and enter `uvx reddit-rss-mcp@latest`.

**ChatGPT Work on the web:** it does not read your local MCP configuration. It
uses plugins and their remote MCP tools instead.

**Claude Desktop, one click:** download `reddit-rss-mcp.mcpb` from the
[latest release](https://github.com/jorgen-k/reddit-mcp/releases/latest), then
double-click it, drag it into Claude Desktop, or choose **Settings → Extensions →
Advanced settings → Install Extension**. No JSON editing or absolute paths. (It
runs `uvx reddit-rss-mcp@latest`, so `uv` still needs to be on your PATH.)

**Claude Desktop, manual local-server configuration:** add this to
`~/Library/Application Support/Claude/claude_desktop_config.json`, using the
absolute path from `which uvx` (the app doesn't inherit your shell `PATH`):

```json
{
  "mcpServers": {
    "reddit": {
      "command": "/absolute/path/to/uvx",
      "args": ["reddit-rss-mcp@latest"]
    }
  }
}
```

If the file already has other top-level keys, add `mcpServers` alongside them
rather than overwriting the file. Then:

1. **Fully quit the app** (`Cmd+Q`, not just closing the window). The running app
   rewrites this file, so an edit made while it's open can be discarded.
2. **Relaunch.** It may take a couple of restarts before the server registers.
3. **Grant permission** when the app prompts to run the server.

**Cowork:** install the `.mcpb` bundle above through Claude Desktop Extensions.
Cowork does not load local servers from `claude_desktop_config.json`, so use the
bundle rather than the manual configuration.

## Tools

| Tool | What it does |
|------|--------------|
| `get_post(url, comment_limit=50)` | One thread in full: the post and its comment tree, replies nested under the comment they answer. Says whether the thread is locked. |
| `browse_subreddit(subreddit, sort="hot", time_filter="day", limit=25)` | A subreddit's newest posts. `sort` and `time_filter` are kept for compatibility; the archive has no hot/top ranking. |
| `search_reddit(query, subreddit, sort="relevance", time_filter="all", limit=25)` | Threads on a keyword inside one subreddit, newest first. A subreddit is required now. |
| `find_subreddits(prefix, limit=10)` | Subreddits whose names start with `prefix`, with size, description and posting rules. |

The plugin in `plugin/` also carries a `reddit-research` skill that walks the client through the search-then-read workflow, and through checking a subreddit's rules before suggesting a post.

## Other ways to install

### As a plugin

The `plugin/` directory is a plugin in the format Claude Code, Codex and RK share: it
runs `uvx reddit-rss-mcp`, the latest release. It is in a subdirectory rather than at the
repository root so that opening this repository in Claude Code does not offer to start the
server. RK lists it in its built-in marketplace; any marketplace can list it with a
`git-subdir` source:

```json
{ "name": "reddit", "source": { "source": "git-subdir", "url": "jorgen-k/reddit-mcp", "path": "plugin" } }
```

### From GitHub (latest `main`, no clone)

To run unreleased changes, point `uvx` at the repo and the `reddit-rss-mcp` entry
point. Append `@vX.Y.Z` (or any tag) to pin a release instead of tracking `main`:

```sh
claude mcp add reddit --scope user -- uvx --from git+https://github.com/jorgen-k/reddit-mcp reddit-rss-mcp
codex mcp add reddit -- uvx --from git+https://github.com/jorgen-k/reddit-mcp reddit-rss-mcp
```

### From a local clone

Prefer this if you want to edit the code:

```sh
git clone https://github.com/jorgen-k/reddit-mcp.git
cd reddit-mcp
claude mcp add reddit --scope user -- uv --directory "$(pwd)" run server.py
codex mcp add reddit -- uv --directory "$(pwd)" run server.py
```

For Claude Desktop, use the same config file as above, with absolute paths from
`which uv` and `pwd`:

```json
{
  "mcpServers": {
    "reddit": {
      "command": "/absolute/path/to/uv",
      "args": ["--directory", "/absolute/path/to/reddit-mcp", "run", "server.py"]
    }
  }
}
```

### Updating after a code change

The server is a long-lived process, spawned once when the client connects. Editing
`server.py` does not hot-reload it; the running process keeps the old code until
it's restarted.

- **Claude Code:** run `/mcp`, select `reddit`, and reconnect it (or restart Claude
  Code).
- **Codex CLI:** start a new Codex session. Use `codex mcp list` to confirm the
  configured server.
- **ChatGPT Desktop:** select **Restart** in **Settings → MCP servers**, or quit
  and relaunch the app.
- **Claude Desktop or Cowork:** fully quit the app (`Cmd+Q`) and relaunch.

## Limits worth knowing

Read-only, public content only. Be considerate with request volume; Arctic Shift is a free service run by one person.

**The archive can be slow or down.** It has no uptime guarantee. When it is overloaded, the server retries a few times with backoff and then says the archive is unavailable. That is not the same as no results.

**It depends on Reddit's API.** Arctic Shift collects through Reddit's Data API, whose public access Reddit closes in March 2027. What happens to the archive after that is not known.

**Keyword search needs a subreddit.** When the archive's keyword search is unavailable, which it often is, `search_reddit` searches the subreddit's 100 newest posts instead and says so.

**No scores, vote counts, or comment counts.** See above.

## License

MIT. See [LICENSE](LICENSE).
