# Contributing to fancy-git-github (Python)

Notes for anyone, human or agent, working ON this package's code. How to USE the
package is in [AGENTS.md](./AGENTS.md); what it is, is in [README.md](./README.md).
`CLAUDE.md` is a symlink to this file, so Claude Code reads these notes when it
works in this repo.

The Python twin of `particle-academy/fancy-git-github` (PHP, the reference) and
`@particle-academy/fancy-git-github` (Node). Process rules live in the
envelope's `RULES.md` and are not repeated here.

## Where things are

- `src/fancy_git_github/provider.py`: `GitHubProvider` (the requests, the retry
  and rate-limit loop, redirects, the mapping) and `next_link()`. The PHP
  adapter splits this between `GitHubProvider` and `GitHubTransport`.
- `_php.py`: PHP truthiness, `trim()`, `(int)`, `(string)`, `strtok()`,
  `parse_str()` and `http_build_query()`, for the places they reach the output.
- `scripts/generate_fixtures.php` writes `tests/fixtures/php-reference.json`.

## Commands

```bash
pip install -e . --group dev
python -m pytest
python -m ruff check . && python -m ruff format --check .
python -m mypy
python tests/sabotage.py
```

This installs the published `fancy-git-core`, which is what CI and a consumer get.
Test against that, not a checkout of fancy-git-py.

## Invariants a change must keep

- **PHP is the reference.** Where the Node twin disagrees, follow PHP: the
  headers (`Accept: application/vnd.github.v3+json`, `Authorization: token`),
  the query order, the error messages and the retry waits.
- **Never write an expected value of `php-reference.json` by hand or from this
  port.** Add the input to the generator, run it against a PHP checkout with
  `vendor/`, and commit both files:

  ```bash
  php scripts/generate_fixtures.php ../fancy-git-github-php
  ```

  The file records the PHP commit and the fancy-git and knplabs versions.
- **The token goes to the API origin and nowhere else.** Only a GET is
  redirected, only within the same origin, at most 5 times.
- **Nothing is chained, and every message is scrubbed.** Errors are raised
  outside `except` blocks; server and network text goes through `scrub()`.
- **Parsers of server text are linear**, and a `Link` header over 8 KiB is an
  error.

## Where this port leaves PHP, on purpose

Each one is a named row in `tests/test_php_reference.py`, or a test in
`tests/test_hostile.py`.

- A 2xx body that is not JSON is a `GitError`; PHP throws a `TypeError`.
- `get_issue` on a pull request raises `GitError` (`invalid_argument`); PHP
  throws a `RuntimeException`.
- A compared commit with an empty message has the subject `""`; PHP's
  `strtok()` gives `false`.
- `identify` keeps an owner or name of `"0"`, which PHP's `array_filter()`
  drops.

Where Node differs from PHP, this port has PHP's answer: Node sends
`Authorization: Bearer`, `application/vnd.github+json` and an API version, falls
back to the commit's GitHub login for `authorName`, and
takes the text before the first newline as the subject. Its `GitHubApiError`
fields and its `GitHubClient` are not ported.

## Mutations

`tests/sabotage.py` applies 59 mutations to the rules that matter (where the
token goes, what errors carry, retries, rate limits, pagination and the mapping)
and runs the suite against each. Every one must be caught. Add a mutation with
every new rule.
