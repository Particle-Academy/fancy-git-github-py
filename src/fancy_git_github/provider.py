"""The GitHub adapter for fancy-git: reviews, comparisons, checks and issues."""

from __future__ import annotations

import json
import operator
import re
import time
from collections.abc import Callable, Mapping
from typing import Any, Final, Literal, TypeVar, cast
from urllib.parse import urljoin, urlsplit

from fancy_git import (
    CheckState,
    CheckSummary,
    ComparedCommit,
    Comparison,
    CreateIssueInput,
    CreateReviewInput,
    GitError,
    GitErrorCode,
    GitRemote,
    HostedRepository,
    Issue,
    IssueComment,
    IssueDetails,
    IssuePage,
    IssueQuery,
    ProviderRepositoryRef,
    Review,
    ReviewDetails,
    ReviewPage,
    ReviewQuery,
    ReviewState,
    UpdateIssueInput,
)
from fancy_git.http import (
    HttpRequest,
    HttpResponse,
    HttpTransport,
    UrllibTransport,
    origin_of,
    path_segment,
    require_base_url,
    require_token,
    scrub,
)

from . import _php

DEFAULT_BASE_URL: Final = "https://api.github.com"
USER_AGENT: Final = "fancy-git-github-py"

TokenSource = str | Callable[[], str] | None
_Page = TypeVar("_Page", ReviewPage, IssuePage)

_REMOTE = re.compile(r"^(?:https?://|ssh://git@|git@)([^/:]+)[:/]([^/]+)/([^/]+?)(?:\.git)?$")
_IDEMPOTENT = ("GET", "HEAD", "PUT", "PATCH", "DELETE")
_RETRYABLE_STATUS = (500, 502, 503, 504)
_REDIRECTS = (301, 302, 303, 307, 308)
_MAX_REDIRECTS = 5
# GitHub's documented `per_page`: 30 by default, 100 at most.
_DEFAULT_PAGE_LENGTH = 30
_MIN_PAGE_LENGTH = 1
_MAX_PAGE_LENGTH = 100
_SHAPE_ERRORS = (KeyError, TypeError, AttributeError, IndexError, ValueError)


class GitHubProvider:
    """`GitProvider` and `IssueProvider` for github.com and GitHub Enterprise.

    `transport` sends the requests (`UrllibTransport()` when left out). `token`
    is a string, a callable returning one (asked once per call), or None for
    anonymous access. `base_url` is `https://api.github.com`, or an Enterprise
    host, bare or as `https://<host>/api/v3`: either way the API is at
    `https://<host>/api/v3`, as in the PHP adapter. `sleep` (seconds) and
    `clock` are injectable for tests.
    """

    #: Retries for an idempotent request that hit a 5xx or a network failure.
    RETRIES: Final = 3
    #: Longest rate-limit wait, in seconds, that is waited out rather than raised.
    MAX_RETRY_AFTER: Final = 60
    #: Longest pagination `Link` header parsed. GitHub's are a few hundred bytes.
    MAX_LINK_HEADER_LENGTH: Final = 8 * 1024

    def __init__(
        self,
        transport: HttpTransport | None = None,
        token: TokenSource = None,
        base_url: str = DEFAULT_BASE_URL,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._transport: HttpTransport = UrllibTransport() if transport is None else transport
        self._token = token
        self.base_url = require_base_url(base_url, "GitHub")
        authority = urlsplit(self.base_url).netloc
        self._api = DEFAULT_BASE_URL if self.base_url == DEFAULT_BASE_URL else f"https://{authority}/api/v3"
        self._sleep = sleep
        self._clock = clock

    @classmethod
    def with_token(cls, token: str, base_url: str = DEFAULT_BASE_URL) -> GitHubProvider:
        """The default transport and this token, as `GitHubProvider::withToken()` in PHP."""
        return cls(None, token, base_url)

    def __repr__(self) -> str:
        return f"GitHubProvider(base_url={self.base_url!r})"

    @property
    def kind(self) -> Literal["github"]:
        return "github"

    # ------------------------------------------------------------- GitProvider

    def identify(self, remote: GitRemote) -> ProviderRepositoryRef | None:
        match = _REMOTE.match(remote["fetchUrl"])
        if match is None:
            return None
        default = self.base_url == DEFAULT_BASE_URL
        expected = "github.com" if default else urlsplit(self.base_url).hostname
        if match[1] != expected:
            return None
        ref: ProviderRepositoryRef = {"provider": "github", "owner": match[2], "name": match[3]}
        if not default:
            ref["baseUrl"] = self.base_url
        return ref

    def repository(self, ref: ProviderRepositoryRef) -> HostedRepository:
        data, what = self._call("GET", f"/repos/{self._key(ref)}")
        try:
            repository: HostedRepository = {
                "provider": "github",
                "owner": ref["owner"],
                "name": ref["name"],
                "id": _php.string(data["id"]),
                "webUrl": data["html_url"],
                "defaultBranch": data["default_branch"],
                "private": data["private"],
                "description": data.get("description"),
            }
            if ref.get("baseUrl", "") not in ("", None):
                repository["baseUrl"] = ref["baseUrl"]
            return repository
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def list_reviews(self, ref: ProviderRepositoryRef, query: ReviewQuery | None = None) -> ReviewPage:
        query = query or {}
        given = query.get("state")
        state = "closed" if given in ("merged", "closed") else "open" if given in ("open", "draft") else "all"
        page = _php.to_int(_coalesce(query.get("cursor"), 1))
        per_page = _page_length(query.get("limit"))
        params = {"state": state, "page": page, "per_page": per_page}
        data, what, response = self._list(f"/repos/{self._key(ref)}/pulls", params)
        try:
            result: ReviewPage = {"items": [_review(item) for item in data]}
            return self._paged(result, response, len(data), page, per_page)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def get_review(self, ref: ProviderRepositoryRef, number: int) -> ReviewDetails:
        data, what = self._call("GET", f"/repos/{self._key(ref)}/pulls/{operator.index(number)}")
        try:
            details = {
                **_review(data),
                "body": data.get("body"),
                "mergeable": data.get("mergeable"),
                "createdAt": data["created_at"],
                "updatedAt": data["updated_at"],
            }
            return cast(ReviewDetails, details)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def create_review(self, ref: ProviderRepositoryRef, input: CreateReviewInput) -> Review:
        # Only the keys given are sent, as in PHP: GitHub takes a pull request with
        # only a title.
        params: dict[str, Any] = {"title": input["title"]}
        if input.get("body") is not None:
            params["body"] = input["body"]
        params["head"] = input["sourceBranch"]
        params["base"] = input["targetBranch"]
        if input.get("draft") is not None:
            params["draft"] = bool(input["draft"])
        data, what = self._call("POST", f"/repos/{self._key(ref)}/pulls", body=params, content_type=True)
        try:
            return _review(data)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def compare(self, ref: ProviderRepositoryRef, base: str, head: str) -> Comparison:
        repository = self._key(ref)
        span = f"{_revision(base, 'base')}...{_revision(head, 'head')}"
        data, what = self._call("GET", f"/repos/{repository}/compare/{span}")
        try:
            commits: list[ComparedCommit] = []
            for commit in data["commits"]:
                author = _dig(commit, "commit", "author")
                commits.append(
                    {
                        "id": commit["sha"],
                        "shortId": commit["sha"][:7],
                        "parents": [parent["sha"] for parent in commit["parents"] if "sha" in parent],
                        "authorName": _coalesce(_dig(author, "name"), "unknown"),
                        "authorEmail": _coalesce(_dig(author, "email"), ""),
                        "authoredAt": _coalesce(_dig(author, "date"), ""),
                        "subject": _php.first_line(commit["commit"]["message"]),
                    }
                )
            return {
                "aheadBy": data["ahead_by"],
                "behindBy": data["behind_by"],
                "commits": commits,
                "patchUrl": data["html_url"] + ".diff",
            }
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def checks(self, ref: ProviderRepositoryRef, revision: str) -> list[CheckSummary]:
        # A commit carries both check runs and commit statuses; a summary that
        # dropped either would report a red commit as green.
        commit = f"/repos/{self._key(ref)}/commits/{_revision(revision, 'revision')}"
        # knplabs asks for the check-runs preview media type; PHP sends it, so this does.
        runs, what, _ = self._request(
            "GET", f"{commit}/check-runs", accept="application/vnd.github.antiope-preview+json"
        )
        statuses, _, _ = self._request("GET", f"{commit}/status")
        # PHP reads both with `?? []`, so an empty JSON array is an empty answer.
        runs = {} if runs == [] else runs
        statuses = {} if statuses == [] else statuses
        try:
            found: list[CheckSummary] = []
            for run in _coalesce(runs.get("check_runs"), []):
                summary = {
                    "id": _php.string(run["id"]),
                    "name": run["name"],
                    "state": _check_state(run.get("status"), run.get("conclusion")),
                    "webUrl": run.get("html_url"),
                    "startedAt": run.get("started_at"),
                    "completedAt": run.get("completed_at"),
                }
                found.append(cast(CheckSummary, {key: value for key, value in summary.items() if value is not None}))
            for status in _coalesce(statuses.get("statuses"), []):
                summary = {
                    "id": _php.string(status["id"]),
                    "name": status["context"],
                    "state": _check_state(status.get("state"), status.get("state")),
                    "webUrl": status.get("target_url"),
                }
                found.append(cast(CheckSummary, {key: value for key, value in summary.items() if value is not None}))
            return found
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    # ------------------------------------------------------------ IssueProvider

    def list_issues(self, ref: ProviderRepositoryRef, query: IssueQuery | None = None) -> IssuePage:
        """List issues, without the pull requests GitHub's issues endpoint also returns."""
        query = query or {}
        page = _php.to_int(_coalesce(query.get("cursor"), 1))
        per_page = _page_length(query.get("limit"))
        params: dict[str, Any] = {"page": page, "state": _coalesce(query.get("state"), "open"), "per_page": per_page}
        if not _php.falsy(query.get("labels")):
            params["labels"] = ",".join(query["labels"])
        if not _php.falsy(query.get("assignee")):
            params["assignee"] = query["assignee"]
        data, what, response = self._list(f"/repos/{self._key(ref)}/issues", params)
        try:
            items = [_issue(item) for item in data if _dig(item, "pull_request") is None]
            # Paginate on what GitHub returned, not on what survived the filter.
            result: IssuePage = {"items": items}
            return self._paged(result, response, len(data), page, per_page)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def get_issue(self, ref: ProviderRepositoryRef, number: int) -> IssueDetails:
        number = operator.index(number)
        data, what = self._call("GET", f"/repos/{self._key(ref)}/issues/{number}")
        if _dig(data, "pull_request") is not None:
            raise GitError(
                GitErrorCode.INVALID_ARGUMENT,
                f"#{number} in {ref['owner']}/{ref['name']} is a pull request, not an issue. "
                "Use getReview for pull requests.",
            )
        try:
            details = {
                **_issue(data),
                "body": data.get("body"),
                "closedAt": data.get("closed_at"),
                "commentCount": data.get("comments"),
            }
            return cast(IssueDetails, details)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def create_issue(self, ref: ProviderRepositoryRef, input: CreateIssueInput) -> Issue:
        given = cast(dict[str, Any], input)
        params: dict[str, Any] = {"title": given["title"]}
        for key in ("body", "labels", "assignees"):
            if not _php.falsy(given.get(key)):
                params[key] = given[key]
        data, what = self._call("POST", f"/repos/{self._key(ref)}/issues", body=params)
        try:
            return _issue(data)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def update_issue(self, ref: ProviderRepositoryRef, number: int, input: UpdateIssueInput) -> Issue:
        """Only the keys present are sent, so nothing someone else changed is overwritten."""
        given = cast(dict[str, Any], input)
        params: dict[str, Any] = {k: given[k] for k in ("title", "body", "state", "labels", "assignees") if k in given}
        path = f"/repos/{self._key(ref)}/issues/{operator.index(number)}"
        data, what = self._call("PATCH", path, body=params or None)
        try:
            return _issue(data)
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    def comment_on_issue(self, ref: ProviderRepositoryRef, number: int, body: str) -> IssueComment:
        path = f"/repos/{self._key(ref)}/issues/{operator.index(number)}/comments"
        data, what = self._call("POST", path, body={"body": body})
        try:
            return {"id": _php.string(data["id"]), "webUrl": data["html_url"]}
        except _SHAPE_ERRORS:
            pass
        raise _unrecognised(what)

    # ------------------------------------------------------------- plumbing

    def _key(self, ref: ProviderRepositoryRef) -> str:
        return f"{_segment(ref, 'owner', 'owner')}/{_segment(ref, 'name', 'repository name')}"

    def _paged(self, result: _Page, response: HttpResponse, count: int, page: int, per_page: int) -> _Page:
        """GitHub's `Link` header decides when there is one: no `rel="next"`, no next page."""
        if response.has_header("Link"):
            target = next_link(response.header("Link"))
            if target is None:
                return result
            result["nextCursor"] = _php.query_page(target) or str(page + 1)
            return result
        if count == per_page:
            result["nextCursor"] = str(page + 1)
        return result

    def _list(self, path: str, params: dict[str, Any]) -> tuple[list[Any], str, HttpResponse]:
        data, what, response = self._request("GET", path + "?" + _php.build_query(params))
        if not isinstance(data, list):
            raise _unrecognised(what)
        return data, what, response

    def _call(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        content_type: bool = False,
        accept: str = "application/vnd.github.v3+json",
    ) -> tuple[dict[str, Any], str]:
        data, what, _ = self._request(method, path, body, content_type, accept)
        if not isinstance(data, dict):
            raise _unrecognised(what)
        return data, what

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        content_type: bool = False,
        accept: str = "application/vnd.github.v3+json",
    ) -> tuple[Any, str, HttpResponse]:
        """One call: the decoded body, "METHOD url" for errors, and the response.

        - Errors carry the fancy-git code; the HTTP status is the exit code.
        - A rate limit is waited out ONCE when the wait is at most MAX_RETRY_AFTER.
        - A 5xx or a network failure is retried up to RETRIES times, for
          idempotent methods only: a gateway error can arrive after GitHub
          already created the thing.
        - A redirect is followed only for a GET on the same origin, so the token
          never goes to another host.
        """
        token = self._token() if callable(self._token) else self._token
        if token is not None:
            require_token(token, "GitHub")
        url = self._api + path
        headers = {"Accept": accept, "User-Agent": USER_AGENT}
        if token is not None:
            headers["Authorization"] = f"token {token}"
        if content_type:
            headers["Content-Type"] = "application/json"
        payload = None if body is None else json.dumps(body, separators=(",", ":")).encode()
        request = HttpRequest(method, url, headers, payload)
        idempotent = method in _IDEMPOTENT
        server_retries = 0
        rate_limit_retried = False
        redirects = 0

        while True:
            failure = None
            try:
                response = self._transport.send(request)
            except Exception as error:
                # The message only, raised below and outside this handler.
                failure = scrub(str(error) or type(error).__name__, token)
            if failure is not None:
                if idempotent and server_retries < self.RETRIES:
                    self._sleep(_backoff(server_retries))
                    server_retries += 1
                    continue
                raise GitError(GitErrorCode.UNKNOWN, f"GitHub API 0 {method} {url}: network error: {failure}")

            status = response.status
            if 300 <= status <= 399 and status != 304:
                request = self._redirect(request, response, url)
                redirects += 1
                if redirects > _MAX_REDIRECTS:
                    raise GitError(
                        GitErrorCode.UNKNOWN, f"GitHub API {status} {method} {url}: too many redirects", status
                    )
                continue
            if status < 400:
                if len(response.header("Link").encode()) > self.MAX_LINK_HEADER_LENGTH:
                    raise _oversized_link()
                return _content(response, f"{method} {url}"), f"{method} {url}", response

            content = _json(response.body)
            message = content.get("message") if isinstance(content, dict) else None
            message = message if isinstance(message, str) else None

            wait = self._rate_limit_wait(response, message)
            if wait is not False:
                if not rate_limit_retried and wait is not None and wait <= self.MAX_RETRY_AFTER:
                    rate_limit_retried = True
                    self._sleep(max(0, wait))
                    continue
                raise _error(method, url, response, message, True, wait, token)

            if idempotent and status in _RETRYABLE_STATUS and server_retries < self.RETRIES:
                hinted = _int_header(response, "Retry-After")
                self._sleep(
                    max(0, min(hinted, self.MAX_RETRY_AFTER)) if hinted is not None else _backoff(server_retries)
                )
                server_retries += 1
                continue

            raise _error(method, url, response, message, False, None, token)

    def _redirect(self, request: HttpRequest, response: HttpResponse, url: str) -> HttpRequest:
        location = response.header("Location")
        target = _target(request.url, location)
        same_origin = origin_of(target) is not None and origin_of(target) == origin_of(self._api)
        if request.method != "GET" or response.status not in _REDIRECTS or not same_origin:
            raise GitError(
                GitErrorCode.UNKNOWN,
                f"GitHub API {response.status} {request.method} {url}: a redirect this adapter does not follow. "
                "Only a GET on the same origin is followed, so the token stays with the base URL.",
                response.status,
            )
        return HttpRequest(request.method, target, request.headers, request.body)

    def _rate_limit_wait(self, response: HttpResponse, message: str | None) -> int | Literal[False] | None:
        """False when this is no rate limit; else the seconds to wait, or None when unknown."""
        status = response.status
        retry_after = _int_header(response, "Retry-After")
        exhausted = _int_header(response, "X-RateLimit-Remaining") == 0
        secondary = re.search("secondary rate limit", message or "", re.IGNORECASE) is not None
        if not (status == 429 or (status == 403 and (exhausted or retry_after is not None or secondary))):
            return False
        if retry_after is not None:
            return retry_after
        reset = _int_header(response, "X-RateLimit-Reset")
        if exhausted and reset is not None:
            return max(0, reset - int(self._clock()))
        return None


# --------------------------------------------------------------- helpers


def _page_length(limit: object) -> int:
    """The `per_page` for a list call, held to what GitHub serves.

    A whole number written as a string counts as a number, because a limit often
    comes from a query string; anything else that is not a number is the default.
    """
    if isinstance(limit, str) and re.fullmatch(r"-?[0-9]+", limit):
        limit = float(limit)
    if isinstance(limit, bool) or not isinstance(limit, int | float) or limit != limit:
        return _DEFAULT_PAGE_LENGTH
    return int(max(_MIN_PAGE_LENGTH, min(_MAX_PAGE_LENGTH, limit)))


def _segment(ref: ProviderRepositoryRef, key: Literal["owner", "name"], label: str) -> str:
    """An owner or name as one encoded path segment. The value is not echoed: it may hold control characters."""
    value: object = ref.get(key)
    if not isinstance(value, str) or value in ("", ".", "..") or re.search(r"[/\\\x00-\x20\x7F]", value):
        raise GitError(
            GitErrorCode.INVALID_ARGUMENT,
            f'Refusing this GitHub {label}: it must be one non-empty path segment, not "." or "..", with no '
            "slash, backslash, whitespace or control character. Nothing was sent.",
        )
    return path_segment(value, label)


def _revision(value: str, label: str) -> str:
    """A ref as one encoded path segment, by the rules git has for a ref name. `feature/x` is fine."""
    parts = value.split("/") if isinstance(value, str) else [""]
    if parts == [""] or "." in parts or ".." in parts or re.search(r"[\x00-\x20\x7F]", value):
        raise GitError(
            GitErrorCode.INVALID_ARGUMENT,
            f'Refusing this {label}: a ref must be non-empty, with no whitespace, control character or "." or ".." '
            "component. Nothing was sent.",
        )
    return path_segment(value, label)


def next_link(header: str) -> str | None:
    """The `rel="next"` target of a `Link` header, or None. Linear: find and slice only."""
    if header == "":
        return None
    if len(header.encode()) > GitHubProvider.MAX_LINK_HEADER_LENGTH:
        raise _oversized_link()
    for part in header.split(","):
        opened = part.find("<")
        if opened == -1:
            continue
        closed = part.find(">", opened + 1)
        if closed == -1 or closed <= opened + 1:
            continue
        target = part[opened + 1 : closed]
        for param in part[closed + 1 :].split(";"):
            eq = param.find("=")
            if eq == -1 or _php.trim(param[:eq]).lower() != "rel":
                continue
            value = _php.trim(param[eq + 1 :])
            end = value.find('"', 1)
            if not value.startswith('"') or end <= 1:
                break
            if "next" in re.split(r"[ \t\n\r\x0b\f]+", value[1:end]):
                return target
            break
    return None


def _oversized_link() -> GitError:
    return GitError(
        GitErrorCode.UNKNOWN,
        f"GitHub sent a pagination Link header longer than {GitHubProvider.MAX_LINK_HEADER_LENGTH} characters. "
        "It was not parsed, and the page was not returned, because the list may be incomplete.",
    )


def _error(
    method: str,
    url: str,
    response: HttpResponse,
    message: str | None,
    rate_limited: bool,
    retry_after: int | None,
    token: str | None,
) -> GitError:
    status = response.status
    what = f"HTTP {status}" if message is None else message
    request_id = response.header("X-GitHub-Request-Id")
    text = f"GitHub API {status} {method} {url}: {what}" + (f" (request {request_id})" if request_id != "" else "")
    if rate_limited and retry_after is not None:
        text += f". Retry after {retry_after} seconds."
    return GitError(_error_code(status, rate_limited), scrub(text, token), status)


def _error_code(status: int, rate_limited: bool = False) -> GitErrorCode:
    """The fancy-git contract code for a GitHub HTTP status, the same table every adapter uses."""
    if rate_limited or status == 429:
        return GitErrorCode.RATE_LIMITED
    if status in (401, 403):
        return GitErrorCode.AUTH
    if status in (400, 422):
        return GitErrorCode.INVALID_ARGUMENT
    return {404: GitErrorCode.NOT_FOUND, 405: GitErrorCode.UNSUPPORTED, 409: GitErrorCode.CONFLICT}.get(
        status, GitErrorCode.UNKNOWN
    )


def _int_header(response: HttpResponse, name: str) -> int | None:
    value = _php.trim(response.header(name))
    return _php.to_int(value) if value != "" and _php.is_numeric(value) else None


def _target(url: str, location: str) -> str:
    """Where a redirect leads, or "" when it names no address."""
    try:
        return urljoin(url, location) if location else ""
    except ValueError:
        return ""


def _backoff(attempt: int) -> float:
    return 0.5 * (1 << attempt)


def _json(body: bytes) -> Any:
    try:
        return json.loads(body.decode())
    except (ValueError, RecursionError):
        return None


def _content(response: HttpResponse, what: str) -> Any:
    """knplabs' ResponseMediator: JSON when the content type says so. Anything else is refused."""
    if response.header("Content-Type").startswith("application/json"):
        try:
            return json.loads(response.body.decode())
        except (ValueError, RecursionError):
            pass
    raise GitError(GitErrorCode.UNKNOWN, f"GitHub answered {what} with a body that is not JSON.", response.status)


def _unrecognised(what: str) -> GitError:
    return GitError(GitErrorCode.UNKNOWN, f"GitHub answered {what} with a body this adapter does not recognise.")


def _check_state(status: object, conclusion: object) -> CheckState:
    if status in ("queued", "pending"):
        return "queued"
    if status == "in_progress":
        return "running"
    if conclusion in ("success", "neutral"):
        return "passed"
    if conclusion == "cancelled":
        return "cancelled"
    if conclusion == "skipped":
        return "skipped"
    if conclusion is not None:
        return "failed"
    return "unknown"


def _review(item: Mapping[str, Any]) -> Review:
    state: ReviewState
    if not _php.falsy(item.get("merged")):
        state = "merged"
    elif not _php.falsy(item.get("draft")):
        state = "draft"
    else:
        state = "open" if item["state"] == "open" else "closed"
    return {
        "id": _php.string(item["id"]),
        "number": item["number"],
        "title": item["title"],
        "state": state,
        "webUrl": item["html_url"],
        "sourceBranch": item["head"]["ref"],
        "targetBranch": item["base"]["ref"],
        "author": _coalesce(_dig(item, "user", "login"), "unknown"),
    }


def _issue(item: Mapping[str, Any]) -> Issue:
    labels = _coalesce(item.get("labels"), [])
    assignees = _coalesce(item.get("assignees"), [])
    return {
        "id": _php.string(item["id"]),
        "number": item["number"],
        "title": item["title"],
        "state": "closed" if _coalesce(item.get("state"), "open") == "closed" else "open",
        "webUrl": item["html_url"],
        "author": _coalesce(_dig(item, "user", "login"), "unknown"),
        "labels": [label if isinstance(label, str) else _coalesce(_dig(label, "name"), "") for label in labels],
        "assignees": [_coalesce(_dig(user, "login"), "") for user in assignees],
        "createdAt": _coalesce(item.get("created_at"), ""),
        "updatedAt": _coalesce(item.get("updated_at"), ""),
    }


def _dig(data: Any, *keys: str) -> Any:
    """`$data['a']['b']` under `??` or `isset()`: None when any step is missing."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _coalesce(value: Any, default: Any) -> Any:
    return default if value is None else value
