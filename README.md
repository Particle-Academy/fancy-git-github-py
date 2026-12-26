# fancy-git-github

**GitHub and GitHub Enterprise adapter for [fancy-git](https://github.com/Particle-Academy/fancy-git-py).**
Pull requests, comparisons, checks and issues behind fancy-git's normalized
`GitProvider` and `IssueProvider` contracts, so the same code works against
GitHub, GitLab and Bitbucket.

Python twin of `particle-academy/fancy-git-github` (PHP) and
`@particle-academy/fancy-git-github` (Node). Standard library only, fully typed,
with the HTTP transport injectable.

```python
from fancy_git_github import GitHubProvider

github = GitHubProvider.with_token(token)

ref = github.identify({"name": "origin", "fetchUrl": "git@github.com:acme/app.git"})
page = github.list_reviews(ref, {"state": "open", "limit": 20})
github.checks(ref, "a1b2c3d")
github.list_issues(ref, {"labels": ["bug"]})
```

<!-- fancy-agents-note:start -->
> **For agents.** This package is not listed on the Fancy MCP catalog server
> yet. The server, `https://ui.particle.academy/mcp` (streamable HTTP, no API key; MCP id
> `fancy-ui`), lists the released Fancy packages with install commands and
> docs. How an agent installs and uses this package is in [AGENTS.md](https://github.com/Particle-Academy/fancy-git-github-py/blob/main/AGENTS.md).
<!-- fancy-agents-note:end -->

## Install

```bash
pip install fancy-git-github
```

Python 3.11 or newer. The only dependency is `fancy-git-core`, which is what
PyPI calls fancy-git; the import is `fancy_git`.

## Where the token can go

| Route away from the API | What happens here |
|---|---|
| A base URL over http, with userinfo, a query or a backslash | refused, and the URL is not echoed |
| An owner or name that is empty, `.` or `..`, or has a slash, backslash, whitespace or control character | refused before a request |
| A base, head or revision that is empty, or has whitespace, a control character or a `.` or `..` component | refused before a request |
| A redirect to another origin, scheme or port, or any redirect of a POST | not followed |
| A same-origin redirect of a GET | followed, at most 5 times |
| A pagination `Link` over 8 KiB, or a hostile one | an error, not a crash or a short list; parsing is linear |
| A token with whitespace or control characters | refused before anything is sent |
| A server or network error that echoes the token | the token is removed; nothing is chained |

Idempotent requests are retried three times on a 5xx or a network failure
(0.5 s, 1 s, 2 s); a POST or PATCH never is. A rate limit is waited out once
when GitHub asks for 60 seconds or less, and raised otherwise.

## Parity

The suite replays 444 cases written by running the PHP adapter (389 provider calls
and 55 base URLs) and asserts the same requests, results, waits, error codes and
messages. Where this port departs
from PHP, the departure is a named row in the test, not a skipped one.

MIT.
