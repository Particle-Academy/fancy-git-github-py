# Changelog

All notable changes to `fancy-git-github` (the Python twin) are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Pre-1.0: breaking changes land in MINOR releases.** Read this file before
> upgrading a minor.

## [Unreleased]

## [0.1.0] - 2026-12-26

First release.

### Added

- **`GitHubProvider`**, fancy-git's `GitProvider` and `IssueProvider` for
  github.com and GitHub Enterprise: `identify`, `repository`, `list_reviews`,
  `get_review`, `create_review`, `compare`, `checks`, `list_issues`,
  `get_issue`, `create_issue`, `update_issue` and `comment_on_issue`, over an
  injectable `fancy_git.http` transport.
- **`next_link()`**, a linear `Link` header parser.
- **Lists:** `limit` is held to GitHub's 1 to 100; one that is not a number is the
  default, 30. `list_reviews` with no `state` lists every state.
- **Parity as a test:** 444 cases written by running
  `particle-academy/fancy-git-github` 0.5.0, and a 59-mutation sweep.

### Security

The rules of the PHP and Node adapters:

- The token goes only to the API's own origin: a redirect is followed only for a GET
  on the same origin.
- An owner or name that is not one plain path segment, and a ref git would not allow,
  is refused before a request.
- A base URL must use `https`, with no credentials, query or fragment. Anything else
  raises `invalid_argument` before a request, and the message does not repeat the URL.
- The token is removed from every message, and nothing is chained onto an error.

### Dependencies

- **Runtime:** `fancy-git-core` `>=0.1.0,<2.0` (fancy-git's name on PyPI, imported as
  `fancy_git`). Nothing else; the HTTP client is the standard library's.
- **Development:** `pytest`, `ruff` and `mypy`, as in every Python package of the
  kit.
