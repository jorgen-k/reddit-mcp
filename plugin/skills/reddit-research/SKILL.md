---
name: reddit-research
description: Use when finding Reddit discussions on a topic, deciding whether a thread is worth commenting in, or choosing which subreddits to post in. Covers searching with your own web search and reading threads and subreddit rules with the reddit MCP server.
---

# Finding and reading Reddit discussions

The reddit MCP server reads Reddit from the Arctic Shift archive. It cannot search all of Reddit, so finding is your job and reading is the server's.

## Finding discussions on a topic

1. Search the web with your own search tool: `site:reddit.com <topic>`. Add words that favour recent threads (the current year or month) when freshness matters. Run two or three phrasings; one query misses threads.
2. Keep the thread URLs (`/r/<subreddit>/comments/<id>/...`). Note which subreddits keep coming up.
3. Read the most promising threads with `get_post`. It returns the post and the nested comment tree.
4. For a community you already know, `browse_subreddit` lists its newest posts and `search_reddit` finds threads on a keyword inside it. They complement web search, which lags new threads.

## Deciding whether to comment

Report per thread:

- what it asks and how old it is (`created`);
- what has already been said, and whether your point is already made;
- whether it is `locked` (no new comments possible);
- `hidden_replies`: replies the archive collapsed, so the picture may be incomplete.

There are no scores or comment counts. Do not guess them.

## Choosing where to post

1. Find candidate communities with web search (`site:reddit.com <topic>`) and from the subreddits the threads above live in.
2. Look each name up with `find_subreddits` for its size, description and rules.
3. Quote the rule that decides it, self-promotion rules especially, and say plainly when a subreddit forbids the post.

## When the archive fails

The archive can be overloaded or down. An "unavailable" error is not "no results": say the archive is unavailable and try again later rather than concluding nobody has discussed the topic. When the archive's keyword search is unavailable, `search_reddit` searches only the 100 newest posts and says so in `note`; use web search for older threads.
