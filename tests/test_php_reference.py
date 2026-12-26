"""Replays tests/fixtures/php-reference.json, written by running the PHP adapter.

Every expected value came out of `particle-academy/fancy-git-github`, through
knplabs' whole plugin stack. The rows where this port departs from PHP on
purpose are listed in full below and counted, never silently skipped.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from fancy_git import GitError
from fancy_git.http import HttpRequest, HttpResponse, TransportError
from fancy_git.testing import FakeTransport

from fancy_git_github import GitHubProvider

REFERENCE = json.loads((Path(__file__).parent / "fixtures" / "php-reference.json").read_text(encoding="utf-8"))
ROWS: list[dict[str, Any]] = REFERENCE["rows"]
TOKEN: str = REFERENCE["token"]

METHODS = {
    "identify": "identify",
    "repository": "repository",
    "listReviews": "list_reviews",
    "getReview": "get_review",
    "createReview": "create_review",
    "compare": "compare",
    "checks": "checks",
    "listIssues": "list_issues",
    "getIssue": "get_issue",
    "createIssue": "create_issue",
    "updateIssue": "update_issue",
    "commentOnIssue": "comment_on_issue",
}

# PHP's non-GitException failures -> the GitError this port raises instead.
OTHER_FAILURES = {
    # A 2xx body knplabs does not decode reaches the mapping as a string.
    ("TypeError", "Cannot access offset of type string on string"): ("unknown", "with a body that is not JSON"),
    # GitHub's issues endpoint answered with a pull request.
    ("RuntimeException", "#6 in acme/app is a pull request, not an issue. Use getReview for pull requests."): (
        "invalid_argument",
        "#6 in acme/app is a pull request, not an issue. Use getReview for pull requests.",
    ),
}


def answers(row: dict[str, Any]) -> list[HttpResponse | Exception]:
    queue: list[HttpResponse | Exception] = []
    for answer in row["responses"]:
        if "network" in answer:
            queue.append(TransportError(answer["network"]))
        else:
            queue.append(HttpResponse(answer["status"], answer["headers"], answer["body"].encode(), answer["reason"]))
    return queue


def replay(row: dict[str, Any]) -> tuple[Any, GitError | None, list[HttpRequest], list[float]]:
    transport = FakeTransport(answers(row))
    slept: list[float] = []
    provider = GitHubProvider(transport, TOKEN, row.get("baseUrl", "https://api.github.com"), sleep=slept.append)
    try:
        return getattr(provider, METHODS[row["call"]])(*row["args"]), None, transport.requests, slept
    except GitError as error:
        return None, error, transport.requests, slept


def sent(request: HttpRequest) -> dict[str, Any]:
    names = ("Accept", "Authorization", "Content-Type", "X-GitHub-Api-Version")
    return {
        "method": request.method,
        "url": request.url,
        "headers": {name: value for name, value in request.headers.items() if name in names},
        "json": None if request.body is None else json.loads(request.body),
    }


def php_result(row: dict[str, Any]) -> Any:
    result = copy.deepcopy(row["result"])
    if row["call"] == "compare":
        # strtok() gives false for a message with no text; the contract says a string.
        for commit in result["commits"]:
            if commit["subject"] is False:
                commit["subject"] = ""
    if row["call"] == "identify" and result is not None:
        # array_filter() drops an owner or name of "0"; the port keeps it.
        match = row["args"][0]["fetchUrl"].split(":", 1)[1].removesuffix(".git").split("/")
        result.setdefault("owner", match[0])
        result.setdefault("name", match[1])
    return result


def test_the_reference_is_the_expected_size() -> None:
    assert len(ROWS) == 389
    assert len(REFERENCE["baseUrls"]) == 55
    assert REFERENCE["_versions"] == {"particle-academy/fancy-git": "v0.5.1", "knplabs/github-api": "v3.17.0"}


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["call"])
def test_the_same_requests_sleeps_and_answers_as_php(row: dict[str, Any]) -> None:
    result, error, requests, slept = replay(row)

    assert [sent(request) for request in requests] == row["requests"]
    # PHP sleeps in milliseconds.
    assert [round(seconds * 1000) for seconds in slept] == row["slept"]
    if "result" in row:
        assert error is None, error
        assert result == php_result(row)
    elif row["error"]["class"] == "GitException":
        assert error is not None
        assert error.code.value == row["error"]["code"]
        assert error.exit_code == row["error"]["exitCode"]
        assert error.message == row["error"]["message"]
    else:
        code, text = OTHER_FAILURES[(row["error"]["class"], row["error"]["message"])]
        assert error is not None
        assert error.code.value == code
        assert text in error.message


@pytest.mark.parametrize("case", REFERENCE["baseUrls"], ids=lambda case: repr(case["url"]))
def test_base_urls_are_accepted_and_refused_as_in_php(case: dict[str, Any]) -> None:
    """The words of a refusal are fancy-git-core's here, so only its code is compared."""
    if "result" in case:
        assert GitHubProvider(FakeTransport(), None, case["url"]).base_url == case["result"]
        return
    with pytest.raises(GitError) as caught:
        GitHubProvider(FakeTransport(), None, case["url"])
    assert caught.value.code.value == case["refused"]
    if case["url"].strip():
        assert case["url"].strip() not in caught.value.message


def test_the_departures_are_the_known_ones() -> None:
    departures = []
    for row in ROWS:
        if "error" in row and row["error"]["class"] != "GitException":
            departures.append(row["error"]["class"])
        if row["call"] == "compare" and "result" in row:
            departures += ["strtok false" for c in row["result"]["commits"] if c["subject"] is False]
        if row["call"] == "identify" and row["result"] is not None and len(row["result"]) < 3:
            departures.append("array_filter")
    assert sorted(departures) == sorted(
        ["TypeError", "TypeError", "RuntimeException", *["strtok false"] * 2, *["array_filter"] * 2]
    )
