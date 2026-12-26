"""What a hostile server, remote or caller gets out of the adapter: never the token."""

from __future__ import annotations

import pickle
import time
import traceback
from typing import Any

import pytest
from fancy_git import GitError, GitProvider, IssueProvider, ProviderRegistry, supports_issues
from fancy_git.http import HttpResponse, TransportError
from fancy_git.testing import FakeTransport, UnexpectedRequest, json_response

from fancy_git_github import GitHubProvider, next_link

TOKEN = "ghp_" + "Zx9" * 12
REF: Any = {"provider": "github", "owner": "acme", "name": "app"}
REPO = {"id": 42, "html_url": "https://github.com/acme/app", "default_branch": "main", "private": False}
PULL = {
    "id": 1,
    "number": 1,
    "title": "T",
    "state": "open",
    "html_url": "https://github.com/acme/app/pull/1",
    "head": {"ref": "f"},
    "base": {"ref": "main"},
}
NEW_PULL: Any = {"title": "T", "sourceBranch": "f", "targetBranch": "main"}


def provider(*answers: HttpResponse | Exception, token: Any = TOKEN, base_url: str = "https://api.github.com"):
    transport = FakeTransport(answers)
    return GitHubProvider(transport, token, base_url, sleep=lambda _: None), transport


def every_text(error: BaseException) -> str:
    parts = [str(error), repr(error), repr(error.args), "".join(traceback.format_exception(error))]
    parts += [repr(error.__cause__), repr(error.__context__), repr(pickle.loads(pickle.dumps(error)).__dict__)]
    return "\n".join(parts)


def caught(call: Any) -> GitError:
    with pytest.raises(GitError) as info:
        call()
    return info.value


def test_it_is_a_git_provider_and_an_issue_provider() -> None:
    github = GitHubProvider(FakeTransport())
    assert isinstance(github, GitProvider) and isinstance(github, IssueProvider)
    assert supports_issues(github)
    assert ProviderRegistry().register(github).get("github") is github


def test_the_token_goes_in_the_authorization_header_and_nowhere_else() -> None:
    github, transport = provider(json_response(REPO))
    github.repository(REF)
    [request] = transport.requests
    assert request.headers["Authorization"] == f"token {TOKEN}"
    assert TOKEN not in request.url and TOKEN not in repr(request) and TOKEN not in repr(github)
    assert request.headers["User-Agent"]


@pytest.mark.parametrize("token", ["", " ", f"{TOKEN}\n", f"{TOKEN}\r\nX-Evil: 1", "a b", "t\x00k", "tökén"])
def test_a_malformed_token_is_refused_before_anything_is_sent(token: str) -> None:
    github, transport = provider(json_response(REPO), token=token)
    error = caught(lambda: github.repository(REF))
    assert transport.requests == []
    if token.strip():
        assert token.strip() not in every_text(error)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://api.github.com",
        "https://user:pass@ghe.example.com",
        "https://ghe.example.com?x=1",
        "https://ghe.example.com#x",
        "https://ghe.example.com/../x",
        "file:///etc/passwd",
        "https://ghe.example.com\\@evil.example",
        "",
    ],
)
def test_a_base_url_that_could_send_the_token_elsewhere_is_refused(base_url: str) -> None:
    with pytest.raises(GitError) as info:
        GitHubProvider(FakeTransport(), TOKEN, base_url)
    assert "pass" not in str(info.value)


def test_an_enterprise_host_is_reached_at_api_v3_with_its_port() -> None:
    github, transport = provider(json_response(REPO), base_url="https://ghe.example.com:8443/api/v3/")
    github.repository(REF)
    assert transport.requests[0].url == "https://ghe.example.com:8443/api/v3/repos/acme/app"


@pytest.mark.parametrize("field", ["owner", "name"])
@pytest.mark.parametrize("value", ["", ".", "..", "a/b", "a\\b", "a b", "a\x00", None, 5])
def test_an_owner_or_name_is_one_plain_segment(field: str, value: Any) -> None:
    github, transport = provider(json_response(REPO))
    with pytest.raises(GitError):
        github.repository({**REF, field: value})
    assert transport.requests == []


@pytest.mark.parametrize("value", ["", ".", "..", "../x", "a/../b", "a b", "a\n", None, 5])
def test_a_ref_git_would_not_allow_is_refused_everywhere(value: Any) -> None:
    github, transport = provider(json_response({}))
    for call in (
        lambda: github.compare(REF, value, "main"),
        lambda: github.compare(REF, "main", value),
        lambda: github.checks(REF, value),
    ):
        with pytest.raises(GitError):
            call()
    assert transport.requests == []


def test_a_ref_with_a_slash_stays_one_segment() -> None:
    github, transport = provider(json_response({"ahead_by": 0, "behind_by": 0, "commits": [], "html_url": "x"}))
    github.compare(REF, "feature/x", "a/b/c")
    assert transport.requests[0].url == ("https://api.github.com/repos/acme/app/compare/feature%2Fx...a%2Fb%2Fc")


@pytest.mark.parametrize("number", ["1/../../x", "5", 1.5, None])
def test_a_number_must_be_an_integer(number: Any) -> None:
    github, transport = provider(json_response({}))
    for call in (
        lambda: github.get_review(REF, number),
        lambda: github.get_issue(REF, number),
        lambda: github.update_issue(REF, number, {"title": "x"}),
        lambda: github.comment_on_issue(REF, number, "x"),
    ):
        with pytest.raises(TypeError):
            call()
    assert transport.requests == []


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_another_origin_is_never_followed(status: int) -> None:
    github, transport = provider(HttpResponse(status, {"Location": "https://evil.example/steal"}), json_response(REPO))
    error = caught(lambda: github.repository(REF))
    assert len(transport.requests) == 1
    assert TOKEN not in every_text(error)


@pytest.mark.parametrize(
    "location",
    [
        "http://api.github.com/repos/acme/app",
        "https://api.github.com:444/x",
        "https://api.github.com.evil.example/x",
        "//evil.example/x",
        "",
    ],
)
def test_a_downgrade_another_port_or_a_lookalike_is_not_followed(location: str) -> None:
    github, transport = provider(HttpResponse(301, {"Location": location}), json_response(REPO))
    with pytest.raises(GitError):
        github.repository(REF)
    assert len(transport.requests) == 1


def test_a_renamed_repository_redirect_on_the_same_origin_is_followed() -> None:
    github, transport = provider(HttpResponse(301, {"Location": "/repositories/42"}), json_response(REPO))
    assert github.repository(REF)["id"] == "42"
    assert transport.requests[1].url == "https://api.github.com/repositories/42"
    assert transport.requests[1].headers["Authorization"] == f"token {TOKEN}"


def test_a_post_or_patch_is_never_redirected() -> None:
    github, transport = provider(HttpResponse(307, {"Location": "/x"}), HttpResponse(308, {"Location": "/x"}))
    with pytest.raises(GitError):
        github.create_review(REF, NEW_PULL)
    with pytest.raises(GitError):
        github.update_issue(REF, 1, {"title": "x"})
    assert len(transport.requests) == 2


def test_a_redirect_loop_ends() -> None:
    github, transport = provider(*[HttpResponse(302, {"Location": "/x"})] * 10)
    with pytest.raises(GitError):
        github.repository(REF)
    assert len(transport.requests) == 6


def test_a_network_failure_never_carries_the_token_or_a_chain() -> None:
    github, _ = provider(TransportError(f"failed: Authorization: token {TOKEN}"))
    error = caught(lambda: github.create_review(REF, NEW_PULL))
    assert error.__cause__ is None and error.__context__ is None
    assert TOKEN not in every_text(error)


def test_a_network_failure_that_names_the_bare_token_is_scrubbed() -> None:
    # A token of no recognisable shape, so fancy-git's generic redaction cannot
    # stand in for the adapter's own scrub of the exact token it holds.
    opaque = "Zq7Lm2Vx9Pw4-opaque"
    github, _ = provider(TransportError(f"proxy refused {opaque} here"), token=opaque)
    error = caught(lambda: github.create_review(REF, NEW_PULL))
    assert opaque not in every_text(error)
    assert "[REDACTED]" in error.message


def test_network_failures_on_a_get_are_retried_three_times() -> None:
    waits: list[float] = []
    transport = FakeTransport([TransportError("down")] * 4)
    with pytest.raises(GitError):
        GitHubProvider(transport, TOKEN, sleep=waits.append).repository(REF)
    assert waits == [0.5, 1.0, 2.0]


def test_a_post_is_never_replayed_after_a_5xx() -> None:
    github, transport = provider(json_response({"message": "x"}, 502), json_response(PULL, 201))
    with pytest.raises(GitError):
        github.create_review(REF, NEW_PULL)
    assert len(transport.requests) == 1


def test_an_unplanned_request_is_not_swallowed() -> None:
    github, _ = provider()
    with pytest.raises(UnexpectedRequest):
        github.repository(REF)


@pytest.mark.parametrize(
    "body",
    [
        {"message": f"bad credentials {TOKEN}"},
        {"message": f"Authorization: token {TOKEN}"},
        {"message": TOKEN[4:] + TOKEN},
    ],
)
def test_an_error_body_that_echoes_the_token_is_scrubbed(body: Any) -> None:
    github, _ = provider(json_response(body, 401))
    error = caught(lambda: github.repository(REF))
    assert TOKEN not in every_text(error)


@pytest.mark.parametrize("after", ["99999999999999999999", "61", "1e9"])
def test_a_long_rate_limit_is_raised_not_waited(after: str) -> None:
    waits: list[float] = []
    transport = FakeTransport([json_response({"message": "slow"}, 429, {"Retry-After": after}), json_response(REPO)])
    error = caught(lambda: GitHubProvider(transport, TOKEN, sleep=waits.append).repository(REF))
    assert error.code.value == "rate_limited"
    assert waits == []


def test_a_rate_limit_reset_is_read_from_the_clock() -> None:
    waits: list[float] = []
    headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1030"}
    transport = FakeTransport([json_response({"message": "quota"}, 403, headers), json_response(REPO)])
    GitHubProvider(transport, TOKEN, sleep=waits.append, clock=lambda: 1000.0).repository(REF)
    assert waits == [30]


def test_a_negative_retry_after_waits_nothing() -> None:
    waits: list[float] = []
    transport = FakeTransport([json_response({"message": "slow"}, 429, {"Retry-After": "-5"}), json_response(REPO)])
    GitHubProvider(transport, TOKEN, sleep=waits.append).repository(REF)
    assert waits == [0]


def test_an_oversized_link_header_is_refused_on_every_response() -> None:
    github, _ = provider(json_response(REPO, 200, {"Link": "x" * 8193}))
    with pytest.raises(GitError):
        github.repository(REF)


@pytest.mark.parametrize("header", ["<" * 8000, "," * 8192, "<a>;" * 2000, '<a>; rel="' + " " * 8000, "<a>; rel="])
def test_link_parsing_is_linear_and_never_crashes(header: str) -> None:
    started = time.perf_counter()
    assert next_link(header) is None
    assert time.perf_counter() - started < 0.5


def test_next_link_refuses_an_oversized_header_itself() -> None:
    with pytest.raises(GitError):
        next_link('<https://api.github.com/x?page=2>; rel="next"' + " " * 8192)
    assert next_link('<https://api.github.com/x?page=2>; rel="next"' + " " * 8000) == "https://api.github.com/x?page=2"


def test_a_body_of_the_wrong_shape_is_a_git_error() -> None:
    for body in ([1, 2], "text", None, {"id": 1}):
        github, _ = provider(json_response(body))
        with pytest.raises(GitError):
            github.repository(REF)
        github, _ = provider(json_response(body))
        with pytest.raises(GitError):
            github.list_reviews(REF)
        github, _ = provider(json_response(body))
        with pytest.raises(GitError):
            github.list_issues(REF)


def test_a_body_that_is_not_json_is_a_git_error() -> None:
    github, _ = provider(HttpResponse(200, {"Content-Type": "text/html"}, b"<html>"))
    error = caught(lambda: github.repository(REF))
    assert error.code.value == "unknown"


def test_identify_keeps_an_owner_of_zero_and_refuses_it_nothing() -> None:
    github = GitHubProvider(FakeTransport())
    assert github.identify({"fetchUrl": "git@github.com:0/0.git"}) == {"provider": "github", "owner": "0", "name": "0"}


@pytest.mark.parametrize(("hint", "wait"), [("86400", 60), ("9" * 30, 60), ("1e999", 0), ("9" * 5000, 0), ("-5", 0)])
def test_a_server_cannot_choose_a_long_or_impossible_wait(hint: str, wait: int) -> None:
    waits: list[float] = []
    answers = [json_response({}, 503, {"Retry-After": hint}), json_response(REPO)]
    GitHubProvider(FakeTransport(answers), TOKEN, sleep=waits.append).repository(REF)
    assert waits == [wait]


@pytest.mark.parametrize("name", ["Retry-After", "X-RateLimit-Reset"])
@pytest.mark.parametrize("value", ["1e999", "9" * 5000, "9" * 30])
def test_a_rate_limit_with_an_absurd_number_is_still_a_git_error(name: str, value: str) -> None:
    limited = json_response({}, 429, {"X-RateLimit-Remaining": "0", name: value})
    github, _ = provider(limited, limited)
    assert caught(lambda: github.repository(REF)).code == "rate_limited"


@pytest.mark.parametrize("status", [200, 404])
def test_a_body_nested_past_every_limit_is_a_git_error(status: int) -> None:
    github, _ = provider(HttpResponse(status, {"Content-Type": "application/json"}, b"[" * 200_000))
    caught(lambda: github.repository(REF))


def test_a_redirect_to_a_malformed_address_is_a_git_error() -> None:
    github, transport = provider(HttpResponse(301, {"Location": "https://[bad"}))
    caught(lambda: github.repository(REF))
    assert len(transport.requests) == 1


@pytest.mark.parametrize(
    ("limit", "sent"), [(float("inf"), 100), (float("-inf"), 1), (float("nan"), 30), (10**400, 100), ("9" * 5000, 100)]
)
def test_a_limit_json_cannot_write_is_still_held(limit: Any, sent: int) -> None:
    github, transport = provider(json_response([]))
    github.list_reviews(REF, {"limit": limit})
    assert transport.requests[0].url.endswith(f"per_page={sent}")
