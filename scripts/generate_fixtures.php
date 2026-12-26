<?php

declare(strict_types=1);

/**
 * Writes tests/fixtures/php-reference.json by RUNNING particle-academy/fancy-git-github.
 *
 *     php scripts/generate_fixtures.php ../fancy-git-github-php
 *
 * Every row is a call, the responses a fake GitHub gives, and what the PHP
 * adapter sent through knplabs' whole plugin stack, how long it asked to sleep,
 * and what it returned (or threw). Nothing here is computed by the Python port.
 * The bodies start from the PHP package's own fixtures (ContractTest.php's
 * ghRepo/ghPull, IssuesTest.php) and vary one field at a time.
 *
 * Every token here is fake.
 */

use FancyGit\Error\GitException;
use FancyGit\GitHub\GitHubProvider;
use FancyGit\GitHub\GitHubTransport;
use Github\Client;
use Github\HttpClient\Builder;
use GuzzleHttp\Psr7\Request;
use GuzzleHttp\Psr7\Response;
use Http\Client\Exception\NetworkException;
use Psr\Http\Client\ClientInterface;
use Psr\Http\Message\RequestInterface;
use Psr\Http\Message\ResponseInterface;

$source = $argv[1] ?? null;
if ($source === null || ! is_file("$source/vendor/autoload.php")) {
    fwrite(STDERR, "usage: php scripts/generate_fixtures.php <fancy-git-github-php checkout with vendor/>\n");
    exit(2);
}
require "$source/vendor/autoload.php";
error_reporting(E_ALL & ~E_WARNING & ~E_DEPRECATED);

const TOKEN = 'gh-fake-token-0001';
const REF = ['provider' => 'github', 'owner' => 'acme', 'name' => 'app'];
const REPO = ['id' => 42, 'html_url' => 'https://github.com/acme/app', 'default_branch' => 'main', 'private' => false, 'description' => null];
const PULL = ['id' => 1001, 'number' => 1, 'title' => 'PR 1', 'state' => 'open', 'html_url' => 'https://github.com/acme/app/pull/1', 'head' => ['ref' => 'feature-1'], 'base' => ['ref' => 'main'], 'user' => ['login' => 'mona'], 'body' => 'Body', 'mergeable' => true, 'created_at' => '2026-01-01T00:00:00Z', 'updated_at' => '2026-01-02T00:00:00Z', 'draft' => false, 'merged' => false];
const COMMIT = ['sha' => '0123456789abcdef0123456789abcdef01234567', 'parents' => [['sha' => 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa']], 'commit' => ['author' => ['name' => 'Mona', 'email' => 'mona@example.com', 'date' => '2026-01-01T00:00:00Z'], 'message' => "Subject\n\nBody"], 'author' => ['login' => 'mona']];
const RUN = ['id' => 7, 'name' => 'build', 'status' => 'completed', 'conclusion' => 'success', 'html_url' => 'https://github.com/acme/app/runs/7', 'started_at' => '2026-01-01T00:00:00Z', 'completed_at' => '2026-01-01T00:05:00Z'];
const STATUS = ['id' => 8, 'context' => 'ci/legacy', 'state' => 'success', 'target_url' => 'https://ci.example.com/8'];
const ISSUE = ['id' => 501, 'number' => 5, 'title' => 'Bug', 'state' => 'open', 'html_url' => 'https://github.com/acme/app/issues/5', 'user' => ['login' => 'mona'], 'labels' => [['name' => 'bug']], 'assignees' => [['login' => 'octo']], 'created_at' => '2026-01-01T00:00:00Z', 'updated_at' => '2026-01-02T00:00:00Z', 'body' => 'It broke', 'closed_at' => null, 'comments' => 2];

final class Fake implements ClientInterface
{
    /** @var list<RequestInterface> */
    public array $requests = [];

    public function __construct(private array $queue) {}

    public function sendRequest(RequestInterface $request): ResponseInterface
    {
        $this->requests[] = $request;
        $next = array_shift($this->queue);
        if ($next === null) {
            throw new LogicException('no response queued');
        }
        if (isset($next['network'])) {
            throw new NetworkException($next['network'], $request);
        }

        return new Response($next['status'], $next['headers'], $next['body']);
    }
}

function json(mixed $body, int $status = 200, array $headers = []): array
{
    return ['status' => $status, 'body' => json_encode($body, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), 'headers' => ['Content-Type' => 'application/json; charset=utf-8'] + $headers];
}

function raw(int $status, string $body, array $headers = []): array
{
    return ['status' => $status, 'body' => $body, 'headers' => $headers];
}

function run(array $case): array
{
    $fake = new Fake($case['responses']);
    $slept = [];
    $base = $case['baseUrl'] ?? 'https://api.github.com';
    $client = new Client(new Builder($fake), null, $base === 'https://api.github.com' ? null : rtrim($base, '/'));
    $client->authenticate(TOKEN, null, Client::AUTH_ACCESS_TOKEN);
    $provider = new GitHubProvider($client, rtrim($base, '/'), new GitHubTransport(sleep: function (int $ms) use (&$slept): void {
        $slept[] = $ms;
    }));

    $row = $case;
    foreach ($row['responses'] as $i => $r) {
        if (! isset($r['network'])) {
            $row['responses'][$i]['reason'] = (new Response($r['status']))->getReasonPhrase();
        }
    }
    try {
        $row['result'] = $provider->{$case['call']}(...$case['args']);
    } catch (GitException $e) {
        $row['error'] = ['class' => 'GitException', 'code' => $e->errorCode->value, 'message' => $e->getMessage(), 'exitCode' => $e->getCode()];
    } catch (Throwable $e) {
        $row['error'] = ['class' => get_class($e), 'message' => $e->getMessage()];
    }
    $row['slept'] = $slept;
    $row['requests'] = array_map(static function (RequestInterface $request): array {
        $headers = [];
        foreach (['Accept', 'Authorization', 'Content-Type', 'X-GitHub-Api-Version'] as $name) {
            if ($request->hasHeader($name)) {
                $headers[$name] = $request->getHeaderLine($name);
            }
        }
        $request->getBody()->rewind();
        $body = (string) $request->getBody();

        return ['method' => $request->getMethod(), 'url' => (string) $request->getUri(), 'headers' => $headers, 'json' => $body === '' ? null : json_decode($body, true)];
    }, $fake->requests);

    return $row;
}

$cases = [];
$add = static function (string $call, array $args, array $responses, array $extra = []) use (&$cases): void {
    $cases[] = ['call' => $call, 'args' => $args, 'responses' => $responses] + $extra;
};

// identify, on github.com and on an Enterprise host.
$urls = [
    'git@github.com:acme/app.git', 'https://github.com/acme/app.git', 'https://github.com/acme/app', 'ssh://git@github.com/acme/app.git',
    'http://github.com/acme/app', 'git@github.com:acme/app.git.git', 'git@gitlab.com:acme/app.git', 'git@GITHUB.COM:acme/app.git',
    'git@github.com:acme/app/extra', "git@github.com:acme/app.git\n", 'git@github.com:0/app.git', 'git@github.com:acme/0', 'git@github.com:../app.git',
    'git@ghe.example.com:acme/app.git', 'https://ghe.example.com/acme/app.git', 'https://ghe.example.com:8443/acme/app.git', '', 'https://user@github.com/acme/app.git',
];
foreach (['https://api.github.com', 'https://ghe.example.com', 'https://ghe.example.com/api/v3'] as $base) {
    foreach ($urls as $url) {
        $add('identify', [['name' => 'origin', 'fetchUrl' => $url]], [], ['baseUrl' => $base]);
    }
}

// repository.
$add('repository', [REF], [json(REPO)]);
foreach (['A repo', '', '0', null] as $description) {
    $add('repository', [REF], [json(['description' => $description] + REPO)]);
}
$add('repository', [REF + ['baseUrl' => 'https://ghe.example.com']], [json(REPO)]);
$add('repository', [REF + ['baseUrl' => '']], [json(REPO)]);
$add('repository', [REF], [json(['private' => true, 'id' => 9007199254740993] + REPO)]);
foreach ([['a b', 'c/d'], ['ü', 'ß'], ['a%2F', 'x#y'], ['a?b', 'c&d'], ['~u', 'n.m'], ['0', '0'], ['x+y', 'z;w']] as [$owner, $name]) {
    $add('repository', [['provider' => 'github', 'owner' => $owner, 'name' => $name]], [json(REPO)]);
}
foreach (['https://ghe.example.com', 'https://ghe.example.com/api/v3', 'https://ghe.example.com/'] as $base) {
    $add('repository', [REF], [json(REPO)], ['baseUrl' => $base]);
}

// listReviews: state, cursor, limit and pagination.
$pulls = static fn (int $n): array => array_map(static fn (int $i): array => ['id' => 1000 + $i, 'number' => $i, 'title' => "PR $i"] + PULL, range(1, $n));
foreach ([[], ['state' => 'open'], ['state' => 'draft'], ['state' => 'merged'], ['state' => 'closed'], ['state' => 'all'], ['state' => 'OPEN'], ['cursor' => '2'], ['cursor' => 'abc'], ['cursor' => '2x'], ['cursor' => ''], ['cursor' => '-1'], ['limit' => 2], ['limit' => 100], ['cursor' => '3', 'limit' => 2]] as $query) {
    $add('listReviews', [REF, $query], [json($pulls(2))]);
}
foreach ([null, 0, -5, 1, 9, 10, 11, 49, 50, 51, 99, 100, 101, 5000, 7.9, 0.5, '20', '-3', '500', '99999999999999999999', 'abc', '7x', '', ' 7', '7.5', "7\n", '30&state=MERGED', true, false, [5], []] as $limit) {
    $add('listReviews', [REF, ['limit' => $limit]], [json($pulls(2))]);
    $add('listIssues', [REF, ['limit' => $limit]], [json([ISSUE])]);
}
$add('listReviews', [REF, ['state' => null]], [json($pulls(1))]);
$add('listReviews', [REF, ['limit' => 500]], [json($pulls(100))]);
$links = [
    '<https://api.github.com/repositories/1/pulls?page=2>; rel="next", <https://api.github.com/repositories/1/pulls?page=5>; rel="last"',
    '<https://api.github.com/x?page=1>; rel="prev"', '<https://api.github.com/x?per_page=2>; rel="next"', '<https://api.github.com/x?page=>; rel="next"',
    '<https://api.github.com/x?page=7&page=8>; rel="next"', '<https://api.github.com/x?page=a+b>; rel="next"', '<https://api.github.com/x?page=2>; rel="prev next"',
    '<https://api.github.com/x?page=2>; REL = "next"', '<https://api.github.com/x?page=2>; rel=next', '<https://api.github.com/x?page=2>; rel=""', '<>; rel="next"',
    'garbage', '', '<https://api.github.com/x?page=2>; title="a,b"; rel="next"', '<https://api.github.com/x?page=2>; rel="next"; rel="prev"',
    ' <https://api.github.com/x?page=4> ; rel="next" ', '<https://api.github.com/x?page=2>; rel=', '<https://api.github.com/x?page=2>; rel="', '<https://api.github.com/x?page=2>; rel="nextx"', '<https://api.github.com/x?page=2>; rel=x next"', '<https://api.github.com/x?page=2>; rel=next"', '<https://api.github.com/x?page[]=2>; rel="next"', '<?page=9>; rel="next"', '<https://api.github.com/x?page=2>',
];
foreach ($links as $link) {
    $add('listReviews', [REF, ['limit' => 2]], [json($pulls(2), 200, $link === '' ? [] : ['Link' => $link])]);
}
$add('listReviews', [REF, ['limit' => 2]], [json($pulls(1))]);
$add('listReviews', [REF, ['limit' => 2]], [json($pulls(2), 200, ['Link' => '<https://api.github.com/x?page=2>; rel="next", '.str_repeat('a', 8200)])]);
$add('listReviews', [REF, ['limit' => 2]], [json($pulls(2), 200, ['Link' => str_repeat('x', 8192)])]);
$add('listReviews', [REF, []], [json([['merged' => true] + PULL, ['draft' => true] + PULL, ['state' => 'closed'] + PULL, ['state' => 'weird'] + PULL, ['merged' => null, 'draft' => null] + PULL, ['user' => null] + PULL, ['merged' => true, 'draft' => true] + PULL])]);

// getReview.
$add('getReview', [REF, 1], [json(PULL)]);
foreach ([['mergeable' => null], ['mergeable' => false], ['body' => null], ['body' => ''], ['merged' => true]] as $change) {
    $add('getReview', [REF, 3], [json($change + PULL)]);
}
$noMergeable = PULL;
unset($noMergeable['mergeable'], $noMergeable['body']);
$add('getReview', [REF, 3], [json($noMergeable)]);

// createReview: only the keys given are sent.
foreach ([
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main'],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'body' => 'B'],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'body' => ''],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'body' => null],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => true],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => false],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => null],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => 1],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => 0],
    ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main', 'draft' => 'yes'],
    ['title' => 'ü "q" /', 'sourceBranch' => 'feat/x', 'targetBranch' => 'main', 'body' => "a\nb"],
] as $input) {
    $add('createReview', [REF, $input], [json(PULL, 201)]);
}

// compare.
$add('compare', [REF, 'main', 'feature'], [json(['ahead_by' => 1, 'behind_by' => 0, 'html_url' => 'https://github.com/acme/app/compare/main...feature', 'commits' => [COMMIT]])]);
foreach ([['main', 'feat/x'], ['a b', 'c#d'], ['v1.0', 'v2.0'], ['~x', 'ü'], ['HEAD~1', 'HEAD^']] as [$from, $to]) {
    $add('compare', [REF, $from, $to], [json(['ahead_by' => 0, 'behind_by' => 2, 'html_url' => 'https://github.com/acme/app/compare/x', 'commits' => []])]);
}
$authorless = COMMIT;
$authorless['commit']['author'] = null;
foreach (["\n\nLeading", '', "\n", 'One line', "a\r\nb"] as $message) {
    $c = COMMIT;
    $c['commit']['message'] = $message;
    $add('compare', [REF, 'main', 'feature'], [json(['ahead_by' => 1, 'behind_by' => 0, 'html_url' => 'https://github.com/x', 'commits' => [$c]])]);
}
$add('compare', [REF, 'main', 'feature'], [json(['ahead_by' => 1, 'behind_by' => 0, 'html_url' => 'https://github.com/x', 'commits' => [['parents' => [['sha' => 'p1'], ['url' => 'x'], ['sha' => 'p2']]] + COMMIT]])]);
$add('compare', [REF, 'main', 'feature'], [json(['ahead_by' => 2, 'behind_by' => 0, 'html_url' => 'https://github.com/x', 'commits' => [$authorless, ['parents' => []] + COMMIT]])]);

// checks: check runs and commit statuses together.
$add('checks', [REF, 'abc123'], [json(['check_runs' => [RUN]]), json(['statuses' => [STATUS]])]);
$add('checks', [REF, 'feat/x'], [json(['check_runs' => []]), json(['statuses' => []])]);
$add('checks', [REF, 'abc'], [json([]), json([])]);
foreach ([['queued', null], ['pending', null], ['in_progress', null], ['completed', 'success'], ['completed', 'neutral'], ['completed', 'cancelled'], ['completed', 'skipped'], ['completed', 'failure'], ['completed', 'timed_out'], ['completed', null], [null, null], ['completed', 'action_required']] as [$status, $conclusion]) {
    $add('checks', [REF, 'abc'], [json(['check_runs' => [['status' => $status, 'conclusion' => $conclusion] + RUN]]), json(['statuses' => []])]);
}
foreach (['success', 'pending', 'failure', 'error', null] as $state) {
    $add('checks', [REF, 'abc'], [json(['check_runs' => []]), json(['statuses' => [['state' => $state] + STATUS]])]);
}
$add('checks', [REF, 'abc'], [json(['check_runs' => [['html_url' => null, 'started_at' => null, 'completed_at' => null] + RUN]]), json(['statuses' => [['target_url' => null] + STATUS]])]);

// Owners, names and refs that are not one plain segment, or not a ref git allows.
foreach (['', '.', '..', 'a/b', 'a\\b', 'a b', "a\nb", "a\x7F", 'a..b', '...', '.a'] as $value) {
    $add('repository', [['owner' => $value] + REF], [json(REPO)]);
    $add('repository', [['name' => $value] + REF], [json(REPO)]);
}
foreach (['', '.', '..', '../x', 'a/./b', 'a/..', ' ', "main\n", "a\x7F", 'a..b', '.a', 'a//b', '/a', 'a/'] as $value) {
    foreach ([[$value, 'main'], ['main', $value], [$value, '..']] as [$from, $to]) {
        $add('compare', [REF, $from, $to], [json(['ahead_by' => 0, 'behind_by' => 0, 'html_url' => 'https://github.com/x', 'commits' => []])]);
    }
    $add('checks', [REF, $value], [json(['check_runs' => []]), json(['statuses' => []])]);
}
$add('compare', [['owner' => '..'] + REF, '..', 'main'], [json(['ahead_by' => 0, 'behind_by' => 0, 'html_url' => 'https://github.com/x', 'commits' => []])]);

// Issues.
foreach ([[], ['state' => 'closed'], ['state' => 'all'], ['labels' => ['bug', 'p1']], ['labels' => []], ['assignee' => 'mona'], ['assignee' => ''], ['assignee' => '0'], ['labels' => ['a b', 'c~d', 'ü,x']], ['assignee' => 'x y+z'], ['state' => 'all closed'], ['cursor' => '2', 'limit' => 2]] as $query) {
    $add('listIssues', [REF, $query], [json([ISSUE, ['pull_request' => ['url' => 'x'], 'id' => 502, 'number' => 6] + ISSUE])]);
}
$add('listIssues', [REF, ['limit' => 2]], [json([['pull_request' => []] + ISSUE, ['pull_request' => null] + ISSUE])]);
$add('listIssues', [REF, ['limit' => 2]], [json([ISSUE], 200, ['Link' => '<https://api.github.com/x?page=3>; rel="next"'])]);
$add('listIssues', [REF, []], [json([['labels' => ['plain', ['name' => 'obj'], []], 'assignees' => [[], ['login' => 'a']]] + ISSUE, ['user' => null, 'labels' => null, 'assignees' => null, 'state' => 'weird'] + ISSUE])]);
$add('getIssue', [REF, 5], [json(ISSUE)]);
$add('getIssue', [REF, 6], [json(['pull_request' => ['url' => 'x']] + ISSUE)]);
$bare = ISSUE;
unset($bare['comments'], $bare['closed_at'], $bare['body'], $bare['created_at']);
$add('getIssue', [REF, 5], [json($bare)]);
foreach ([
    ['title' => 'T'], ['title' => 'T', 'body' => 'B', 'labels' => ['bug'], 'assignees' => ['mona']], ['title' => 'T', 'body' => '', 'labels' => [], 'assignees' => []],
    ['title' => 'T', 'body' => '0'],
] as $input) {
    $add('createIssue', [REF, $input], [json(ISSUE, 201)]);
}
foreach ([[], ['title' => 'New'], ['state' => 'closed'], ['body' => null], ['labels' => []], ['assignees' => ['a', 'b'], 'title' => 'x', 'body' => 'y', 'state' => 'open', 'labels' => ['l']]] as $input) {
    $add('updateIssue', [REF, 5, $input], [json(ISSUE)]);
}
$add('commentOnIssue', [REF, 5, 'Hello'], [json(['id' => 99, 'html_url' => 'https://github.com/acme/app/issues/5#issuecomment-99'], 201)]);

// Failures.
foreach ([400, 401, 404, 405, 409, 410, 418, 422, 451] as $status) {
    $add('repository', [REF], [json(['message' => 'nope'], $status)]);
}
$add('repository', [REF], [json(['message' => 'nope'], 403, ['X-RateLimit-Remaining' => '4999'])]);
$add('repository', [REF], [json(['message' => 'nope'], 404, ['X-GitHub-Request-Id' => 'ABCD:1234'])]);
$add('repository', [REF], [json(['message' => 5], 404)]);
$add('repository', [REF], [json(['nomessage' => 1], 404)]);
$add('repository', [REF], [raw(404, 'plain text body')]);
$add('repository', [REF], [raw(404, '')]);
$add('repository', [REF], [json(['message' => 'echo '.TOKEN], 401)]);
$add('repository', [REF], [json(['message' => "multi\nline"], 422)]);
// Rate limits.
foreach (['0', '1', '60', '61', ' 5 ', 'abc', '1.5', '-1'] as $after) {
    $add('repository', [REF], [json(['message' => 'slow down'], 429, ['Retry-After' => $after]), json(REPO)]);
}
$add('repository', [REF], [json(['message' => 'slow down'], 429), json(REPO)]);
$add('repository', [REF], [json(['message' => 'slow'], 429, ['Retry-After' => '1']), json(['message' => 'slow'], 429, ['Retry-After' => '1'])]);
$add('repository', [REF], [json(['message' => 'quota'], 403, ['X-RateLimit-Remaining' => '0', 'X-RateLimit-Reset' => '1000']), json(REPO)]);
$add('repository', [REF], [json(['message' => 'quota'], 403, ['X-RateLimit-Remaining' => '0']), json(REPO)]);
$add('repository', [REF], [json(['message' => 'You have exceeded a Secondary Rate Limit.'], 403), json(REPO)]);
$add('repository', [REF], [json(['message' => 'forbidden'], 403, ['Retry-After' => '2']), json(REPO)]);
$add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [json(['message' => 'slow'], 429, ['Retry-After' => '1']), json(PULL, 201)]);
// 5xx and network failures.
foreach ([500, 502, 503, 504] as $status) {
    $add('repository', [REF], [json(['message' => 'down'], $status), json(REPO)]);
    $add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [json(['message' => 'down'], $status), json(PULL, 201)]);
}
$add('repository', [REF], [json([], 503), json([], 503), json([], 503), json([], 503), json(REPO)]);
$add('repository', [REF], [json([], 503, ['Retry-After' => '3']), json(REPO)]);
$add('repository', [REF], [json([], 501), json(REPO)]);
$add('repository', [REF], [json([], 599), json(REPO)]);
$add('updateIssue', [REF, 5, ['title' => 'x']], [json([], 502), json(ISSUE)]);
$add('repository', [REF], [['network' => 'Connection refused'], json(REPO)]);
$add('repository', [REF], [['network' => 'a'], ['network' => 'b'], ['network' => 'c'], ['network' => 'd'], json(REPO)]);
$add('createReview', [REF, ['title' => 'T', 'sourceBranch' => 'f', 'targetBranch' => 'main']], [['network' => 'reset']]);
$add('repository', [REF], [raw(200, 'not json', ['Content-Type' => 'application/json'])]);
$add('repository', [REF], [raw(200, '{"id":1}', ['Content-Type' => 'text/plain'])]);

$rows = array_map('run', $cases);

$baseUrls = [];
foreach ([
    'https://git.example.com', 'https://git.example.com/', 'https://git.example.com//', 'https://git.example.com/api/v3', 'https://git.example.com/api/v3//', 'HTTPS://GIT.example.COM/API/v3',
    'https://git.example.com:443', 'https://git.example.com:8443/2.0', 'https://git.example.com:0', 'https://git.example.com:99999', 'https://git.example.com:abc', 'https://git.example.com:',
    'http://git.example.com', 'HTTP://git.example.com', 'http://u:p@git.example.com', 'ftp://git.example.com', 'file:///etc/passwd', 'git.example.com', '//git.example.com', 'https:git.example.com', 'https://', 'https:///x', '://x',
    'https://u:p@git.example.com', 'https://u@git.example.com', 'https://git.example.com/a@b', 'https://git.example.com?x=1', 'https://git.example.com#x', 'https://git.example.com/?',
    'https://git.example.com\\@evil.example', "https://git.example.com\n", "https://git.example.com\t", "https://git.example.com/\x00", "https://git.example.com/\x7F", ' https://git.example.com', 'https://git.example.com /x', '', ' ',
    'https://git.example.com/a//b', 'https://git.example.com/../x', 'https://git.example.com/./x', 'https://git.example.com/...', 'https://git.example.com/%2e%2e', 'https://git.example.com/ü', 'https://git.example.com/~u/a.b-c_d',
    'https://[::1]', 'https://[::1]:8443/x', 'https://[zz]', 'https://[]', 'https://127.0.0.1', 'https://-bad.example', 'https://bad-.example', 'https://a..b', 'https://a_b.example', 'https://ü.example',
] as $url) {
    try {
        $baseUrls[] = ['url' => $url, 'result' => GitHubProvider::normalizeBaseUrl($url)];
    } catch (GitException $e) {
        $baseUrls[] = ['url' => $url, 'refused' => $e->errorCode->value];
    }
}
$commit = trim((string) shell_exec('git -C '.escapeshellarg($source).' rev-parse HEAD'));
$versions = [];
foreach (['particle-academy/fancy-git', 'knplabs/github-api'] as $package) {
    $versions[$package] = \Composer\InstalledVersions::getPrettyVersion($package);
}
$out = ['_source' => $commit, '_versions' => $versions, 'token' => TOKEN, 'rows' => $rows, 'baseUrls' => $baseUrls];
file_put_contents(__DIR__.'/../tests/fixtures/php-reference.json', json_encode($out, JSON_THROW_ON_ERROR | JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PRESERVE_ZERO_FRACTION)."\n");
fwrite(STDOUT, count($rows).' rows, '.count($baseUrls)." base URLs\n");
