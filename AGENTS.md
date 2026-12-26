# Using fancy-git-github (Python) — guide for agents

How an agent installs and uses this package in a consumer app. What the package
is, is in [README.md](./README.md). Notes for working ON this repo's code are in
[CONTRIBUTING.md](./CONTRIBUTING.md).

## Install

```bash
pip install fancy-git-github
```

- Python `>=3.11`. Import name: `fancy_git_github`.
- One dependency, `fancy-git-core` (`>=0.1.0,<2.0`): the PyPI name of fancy-git,
  imported as `fancy_git`. There is no `fancy-git` on PyPI.
- The twins are `particle-academy/fancy-git-github` (Composer) and
  `@particle-academy/fancy-git-github` (npm).

## Find it on the Fancy MCP server

Not listed on the Fancy MCP catalog server
(`https://ui.particle.academy/mcp`, MCP id `fancy-ui`) yet; it appears there
once published. Look for it later with `search-backend-packages` (stack
`python`).

## API essentials

- `GitHubProvider.with_token(token, base_url="https://api.github.com")`, or
  `GitHubProvider(transport=None, token=None, base_url=..., *, sleep=time.sleep,
  clock=time.time)`. `token` is a string, a callable returning one (asked once
  per call, for rotating credentials), or None for anonymous access.
- GitHub Enterprise: pass the host, bare or as `https://<host>/api/v3`; the API
  is `https://<host>/api/v3` either way.
- `GitProvider`: `identify`, `repository`, `list_reviews`, `get_review`,
  `create_review`, `compare`, `checks`. `IssueProvider`: `list_issues`,
  `get_issue`, `create_issue`, `update_issue`, `comment_on_issue`. Results are
  the TypedDicts in `fancy_git`, with camelCase keys.
- `next_link(header)` is the linear `Link` parser, exposed for reuse.
- Failures raise `fancy_git.GitError` with `code` (`auth`, `not_found`,
  `rate_limited`, `invalid_argument`, `conflict`, `unsupported`, `unknown`) and
  `exit_code` (the HTTP status, or 0).
- Tests: pass `fancy_git.testing.FakeTransport([...])` and `sleep=lambda _: None`.

## Traps

- `get_issue` on a pull request number raises `invalid_argument`: GitHub serves
  pull requests from the issues endpoint too, and they are not issues.
- `list_reviews` and `list_issues` take a `limit` of 1 to 100 (default 30); a number
  outside that is held to it. `list_reviews` with no `state` lists every state.
- `list_issues` leaves pull requests out of `items`, so a page can be shorter
  than `limit` while `nextCursor` is still set.
- `update_issue` sends only the keys present, so nothing someone else changed is
  overwritten.
- The token is sent as `Authorization: token <value>` with
  `Accept: application/vnd.github.v3+json`, as the PHP adapter sends it.
