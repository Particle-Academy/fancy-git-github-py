"""Mutation sweep: break one rule at a time and require the suite to notice.

A mutation that SURVIVES (the suite still passes) is a gap in the suite. Many
of these are what the PHP or Node adapter does, or what plain Python does,
which is where a port drifts when nobody is looking.

    python tests/sabotage.py

Each file is restored in a `finally`. The suite's output goes to a file and the
verdict is read from the exit code, never through a pipe.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "fancy_git_github"

# (name, file, find, replace). `find` must occur exactly once.
MUTATIONS = [
    (
        "an owner may hold a slash or a space",
        "provider.py",
        'or re.search(r"[/\\\\\\x00-\\x20\\x7F]", value):',
        "or False:",
    ),
    ("an empty owner is sent", "provider.py", 'value in ("", ".", "..")', 'value in (".", "..")'),
    (
        "a ref may have a dot component",
        "provider.py",
        'if parts == [""] or "." in parts or ".." in parts or',
        'if value in ("", ".", "..") or',
    ),
    ("a ref may hold a space", "provider.py", ' or re.search(r"[\\x00-\\x20\\x7F]", value):', ":"),
    ("a malformed token is sent", "provider.py", 'require_token(token, "GitHub")', "pass"),
    (
        "an owner of .. is sent as it is",
        "provider.py",
        "f\"{_segment(ref, 'owner', 'owner')}/",
        "f\"{ref['owner']}/",
    ),
    ("a compare base of .. is sent as it is", "provider.py", "{_revision(base, 'base')}...", "{base}..."),
    ("a revision of .. is sent as it is", "provider.py", "_revision(revision, 'revision')", "revision"),
    (
        "a review number may be any text",
        "provider.py",
        'f"/repos/{self._key(ref)}/pulls/{operator.index(number)}"',
        'f"/repos/{self._key(ref)}/pulls/{number}"',
    ),
    (
        "a comment number may be any text",
        "provider.py",
        'f"/repos/{self._key(ref)}/issues/{operator.index(number)}/comments"',
        'f"/repos/{self._key(ref)}/issues/{number}/comments"',
    ),
    (
        "a redirect to another origin is followed",
        "provider.py",
        "same_origin = origin_of(target) is not None and origin_of(target) == origin_of(self._api)",
        "same_origin = True",
    ),
    (
        "a POST is redirected",
        "provider.py",
        'if request.method != "GET" or response.status not in _REDIRECTS or not same_origin:',
        "if response.status not in _REDIRECTS or not same_origin:",
    ),
    ("redirects never end", "provider.py", "if redirects > _MAX_REDIRECTS:", "if False:"),
    (
        "the Bearer scheme, as Node sends",
        "provider.py",
        'headers["Authorization"] = f"token {token}"',
        'headers["Authorization"] = f"Bearer {token}"',
    ),
    ("an Enterprise base URL keeps its own path", "provider.py", 'f"https://{authority}/api/v3"', "self.base_url"),
    (
        "an error body may echo the token",
        "provider.py",
        "return GitError(_error_code(status, rate_limited), scrub(text, token), status)",
        "return GitError(_error_code(status, rate_limited), text, status)",
    ),
    (
        "a network failure may echo the token",
        "provider.py",
        "failure = scrub(str(error) or type(error).__name__, token)",
        "failure = str(error) or type(error).__name__",
    ),
    (
        "a network failure is chained",
        "provider.py",
        "failure = scrub(str(error) or type(error).__name__, token)",
        "raise GitError(GitErrorCode.UNKNOWN, scrub(str(error), token))",
    ),
    (
        "a POST is retried after a network failure",
        "provider.py",
        "if idempotent and server_retries < self.RETRIES:",
        "if server_retries < self.RETRIES:",
    ),
    (
        "a POST is retried after a 5xx",
        "provider.py",
        "if idempotent and status in _RETRYABLE_STATUS and server_retries < self.RETRIES:",
        "if status in _RETRYABLE_STATUS and server_retries < self.RETRIES:",
    ),
    (
        "a 501 is retried",
        "provider.py",
        "_RETRYABLE_STATUS = (500, 502, 503, 504)",
        "_RETRYABLE_STATUS = (500, 501, 502, 503, 504)",
    ),
    (
        "a rate limit is waited out twice",
        "provider.py",
        "if not rate_limit_retried and wait is not None",
        "if wait is not None",
    ),
    ("any rate-limit wait is waited out", "provider.py", "and wait <= self.MAX_RETRY_AFTER:", ":"),
    ("a negative wait is passed to sleep", "provider.py", "self._sleep(max(0, wait))", "self._sleep(wait)"),
    (
        "a 403 with quota left is a rate limit",
        "provider.py",
        "status == 403 and (exhausted or retry_after is not None or secondary)",
        "status == 403",
    ),
    (
        "a secondary limit is not recognised",
        "provider.py",
        'secondary = re.search("secondary rate limit", message or "", re.IGNORECASE) is not None',
        "secondary = False",
    ),
    (
        "the secondary-limit match is case-sensitive",
        "provider.py",
        'secondary = re.search("secondary rate limit", message or "", re.IGNORECASE) is not None',
        'secondary = "secondary rate limit" in (message or "")',
    ),
    ("the reset is ignored", "provider.py", "return max(0, reset - int(self._clock()))", "return None"),
    ("backoff does not double", "provider.py", "return 0.5 * (1 << attempt)", "return 0.5"),
    (
        "Retry-After may not be a decimal",
        "_php.py",
        '_NUMERIC = re.compile(r"[ \\t\\n\\r\\x0b\\f]*[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[eE][+-]?\\d+)?[ \\t\\n\\r\\x0b\\f]*")',
        '_NUMERIC = re.compile(r"[+-]?\\d+")',
    ),
    (
        "an oversized Link header on a single object is read",
        "provider.py",
        'if len(response.header("Link").encode()) > self.MAX_LINK_HEADER_LENGTH:',
        "if False:",
    ),
    (
        "an oversized Link header is parsed",
        "provider.py",
        "    if len(header.encode()) > GitHubProvider.MAX_LINK_HEADER_LENGTH:\n        raise _oversized_link()",
        "    pass",
    ),
    ("an unquoted rel counts", "provider.py", "if not value.startswith('\"') or end <= 1:", "if False:"),
    (
        "rel next is matched as a substring",
        "provider.py",
        'if "next" in re.split(r"[ \\t\\n\\r\\x0b\\f]+", value[1:end]):',
        'if "next" in value:',
    ),
    ("a full page without a Link is the last", "provider.py", "        if count == per_page:\n", "        if False:\n"),
    (
        "a Link without a page number is the last",
        "provider.py",
        "_php.query_page(target) or str(page + 1)",
        "_php.query_page(target)",
    ),
    (
        "a non-numeric cursor is sent as it is",
        "provider.py",
        'page = _php.to_int(_coalesce(query.get("cursor"), 1))\n        per_page = _page_length(query.get("limit"))\n        params = {"state"',
        'page = _coalesce(query.get("cursor"), 1)\n        per_page = _page_length(query.get("limit"))\n        params = {"state"',
    ),
    ("(int) reads only digits", "_php.py", "        return int(value)\n    digits", "        return 0\n    digits"),
    ("a server sets any wait", "provider.py", "max(0, min(hinted, self.MAX_RETRY_AFTER))", "max(0, hinted)"),
    ("a number past every float is read", "_php.py", 'if value in (float("inf"), float("-inf")):', "if False:"),
    ("pull requests are listed as issues", "provider.py", 'if _dig(item, "pull_request") is None]', "]"),
    (
        "pagination counts the filtered page",
        "provider.py",
        "return self._paged(result, response, len(data), page, per_page)\n        except _SHAPE_ERRORS:\n            pass\n        raise _unrecognised(what)\n\n    def get_issue",
        "return self._paged(result, response, len(items), page, per_page)\n        except _SHAPE_ERRORS:\n            pass\n        raise _unrecognised(what)\n\n    def get_issue",
    ),
    (
        "a pull request is returned as an issue",
        "provider.py",
        'if _dig(data, "pull_request") is not None:',
        "if False:",
    ),
    (
        "an update sends every key",
        "provider.py",
        'for k in ("title", "body", "state", "labels", "assignees") if k in given}',
        'for k in ("title", "body", "state", "labels", "assignees") if given.get(k) is not None}',
    ),
    (
        "an assignee of 0 is sent",
        "provider.py",
        'if not _php.falsy(query.get("assignee")):',
        'if query.get("assignee"):',
    ),
    ("a null body is sent", "provider.py", 'if input.get("body") is not None:', "if True:"),
    (
        "draft is sent as given",
        "provider.py",
        'params["draft"] = bool(input["draft"])',
        'params["draft"] = input["draft"]',
    ),
    (
        "merged and draft are read in the other order",
        "provider.py",
        'if not _php.falsy(item.get("merged")):',
        'if not _php.falsy(item.get("draft")) and False:',
    ),
    (
        "draft reviews are listed as closed",
        "provider.py",
        '"open" if given in ("open", "draft") else "all"',
        '"open" if given == "open" else "all"',
    ),
    (
        "the subject is the text before the first newline, as Node does",
        "_php.py",
        'return message.lstrip("\\n").split("\\n", 1)[0]',
        'return message.split("\\n", 1)[0]',
    ),
    (
        "a parent without a sha fails the comparison",
        "provider.py",
        'for parent in commit["parents"] if "sha" in parent]',
        'for parent in commit["parents"]]',
    ),
    ("a falsy 0 is not falsy", "_php.py", '        return value in ("", "0")', '        return value == ""'),
    ("a boolean limit is a number", "provider.py", "if isinstance(limit, bool) or not", "if not"),
    ("a NaN limit is a number", "provider.py", "int | float) or limit != limit:", "int | float):"),
    (
        "a numeric string is not a number",
        "provider.py",
        'if isinstance(limit, str) and re.fullmatch(r"-?[0-9]+", limit):',
        "if False:",
    ),
    (
        "a limit is read from the start of a text",
        "provider.py",
        're.fullmatch(r"-?[0-9]+", limit):\n        limit = float(limit)',
        're.match(r"-?[0-9]+", limit):\n        limit = float(re.match(r"-?[0-9]+", limit)[0])',
    ),
    ("a limit has no most", "provider.py", "min(_MAX_PAGE_LENGTH, limit)", "limit"),
    (
        "a limit has no least",
        "provider.py",
        "int(max(_MIN_PAGE_LENGTH, min(_MAX_PAGE_LENGTH, limit)))",
        "int(min(_MAX_PAGE_LENGTH, limit))",
    ),
    ("the base URL is not checked", "provider.py", 'require_base_url(base_url, "GitHub")', "base_url"),
]


def run_suite() -> int:
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as log:
        path = log.name
    with open(path, "w", encoding="utf-8") as out:
        code = subprocess.call(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
    os.unlink(path)
    return code


def main() -> int:
    if run_suite() != 0:
        print("The unmutated suite fails; fix that before reading any mutation result.")
        return 1
    survived = []
    for name, file, find, replace in MUTATIONS:
        target = SRC / file
        original = target.read_bytes()
        source = original.decode("utf-8")
        if source.count(find) != 1:
            print(f"STALE  {name}: the text to mutate occurs {source.count(find)} times in {file}")
            survived.append(name)
            continue
        try:
            target.write_bytes(source.replace(find, replace).encode("utf-8"))
            code = run_suite()
        finally:
            target.write_bytes(original)
        # 1 is "tests failed". Anything else (a collection error) proves nothing.
        caught = code == 1
        print(f"{'caught' if caught else f'SURVIVED ({code})':8} {name}", flush=True)
        if not caught:
            survived.append(name)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} mutations caught")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
