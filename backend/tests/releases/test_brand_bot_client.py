"""Unit tests for the brand-edit bot's GitHub client at the HTTP boundary."""

import http.client
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from core.security import constant_time_equals
from releases import github

from .conftest import SHA_A, SHA_B, Response

REPO = "example-owner/example-platform"
REPO_PATH = f"/repos/{REPO}"
MAIN_REF = f"{REPO_PATH}/git/ref/heads/main"
BRANCH = "panel/brand-example-co-3"
TOKEN = "t" * 40
PULL_NUMBER = 17
PULL_FILES = f"{REPO_PATH}/pulls/{PULL_NUMBER}/files"
PULL_URL = f"https://github.com/{REPO}/pull/{PULL_NUMBER}"


@pytest.fixture
def bot_http(fake_github, monkeypatch):
    routes: dict[tuple[str, str], list[Response]] = {}
    connections = []
    requests = []

    class Connection:
        def __init__(self, host, port, *, timeout, context):
            self.host = host
            self.port = port
            connections.append((host, port))

        def request(self, method, path, body=None, headers=None):
            requests.append(
                {
                    "host": self.host,
                    "port": self.port,
                    "method": method,
                    "path": path,
                    "body": body,
                    "headers": dict(headers or {}),
                }
            )
            self.route = method, path.partition("?")[0]

        def getresponse(self):
            return routes[self.route].pop(0)

        def close(self):
            pass

    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    monkeypatch.setenv("RELEASES_GITHUB_REPO", REPO)
    monkeypatch.setenv("BRAND_EDIT_GITHUB_TOKEN", TOKEN)

    yield routes, connections, requests

    for request in requests:
        assert (request["host"], request["port"]) == ("api.github.com", 443)
        assert request["path"].startswith(REPO_PATH)
        assert constant_time_equals(request["headers"]["Authorization"], f"Bearer {TOKEN}")


def json_response(status, data):
    return Response(status, json.dumps(data).encode())


@pytest.mark.parametrize("token", [None, "bad token\n"], ids=["missing", "invalid"])
def test_unusable_token_prevents_connection(bot_http, monkeypatch, token):
    _, connections, requests = bot_http
    if token is None:
        monkeypatch.delenv("BRAND_EDIT_GITHUB_TOKEN")
    else:
        monkeypatch.setenv("BRAND_EDIT_GITHUB_TOKEN", token)

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo()

    assert constant_time_equals(error.value.code, "not_configured")
    assert connections == []
    assert requests == []


def test_repr_hides_token(bot_http):
    assert TOKEN not in repr(github.PlatformRepo())


def test_fetch_error_hides_token(bot_http):
    routes, _, _ = bot_http
    routes["GET", MAIN_REF] = [json_response(401, {"message": TOKEN})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().main_tip()

    assert TOKEN not in str(error.value)


def test_main_tip_returns_ref_sha(bot_http):
    routes, _, requests = bot_http
    routes["GET", MAIN_REF] = [json_response(200, {"object": {"sha": SHA_A}})]

    assert github.PlatformRepo().main_tip() == SHA_A
    (request,) = requests
    assert (request["method"], request["path"]) == ("GET", MAIN_REF)


@pytest.mark.parametrize("sha", ["a" * 39, "z" * 40], ids=["short", "non-hex"])
def test_main_tip_rejects_invalid_sha(bot_http, sha):
    routes, _, _ = bot_http
    routes["GET", MAIN_REF] = [json_response(200, {"object": {"sha": sha}})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().main_tip()

    assert constant_time_equals(error.value.code, "bad_response")


def test_redirect_is_not_followed(bot_http):
    routes, connections, requests = bot_http
    routes["GET", MAIN_REF] = [Response(301, b"", {"Location": "https://example.com/redirect"})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().main_tip()

    assert constant_time_equals(error.value.code, "bad_response")
    assert len(connections) == len(requests) == 1


@pytest.mark.parametrize(
    ("status", "headers", "code"),
    [(401, {}, "unauthorized"), (403, {"X-RateLimit-Remaining": "0"}, "rate_limited")],
)
def test_http_error_code(bot_http, status, headers, code):
    routes, _, _ = bot_http
    routes["GET", MAIN_REF] = [Response(status, b"", headers)]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().main_tip()

    assert constant_time_equals(error.value.code, code)


def test_create_branch_posts_ref_and_sha(bot_http):
    routes, _, requests = bot_http
    path = f"{REPO_PATH}/git/refs"
    routes["POST", path] = [json_response(201, {})]

    github.PlatformRepo().create_branch(BRANCH, SHA_A)

    (request,) = requests
    assert (request["method"], request["path"]) == ("POST", path)
    assert json.loads(request["body"]) == {"ref": f"refs/heads/{BRANCH}", "sha": SHA_A}


def test_create_branch_reports_existing_branch(bot_http):
    routes, _, _ = bot_http
    routes["POST", f"{REPO_PATH}/git/refs"] = [json_response(422, {})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().create_branch(BRANCH, SHA_A)

    assert constant_time_equals(error.value.code, github.BRANCH_EXISTS) and github.BRANCH_EXISTS == "branch_exists"


@pytest.mark.parametrize("branch", ["main", "panel/brand-x-1/../main"])
def test_create_branch_rejects_invalid_name(bot_http, branch):
    _, _, requests = bot_http

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().create_branch(branch, SHA_A)

    assert constant_time_equals(error.value.code, "bad_response")
    assert requests == []


@pytest.mark.parametrize("path", ["README.md", "clients/example-co/../brand.json"])
def test_create_tree_rejects_invalid_path(bot_http, path):
    _, _, requests = bot_http

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().create_tree(SHA_A, {path: SHA_B})

    assert constant_time_equals(error.value.code, "bad_response")
    assert requests == []


def test_create_tree_posts_blob_changes(bot_http):
    routes, _, requests = bot_http
    path = f"{REPO_PATH}/git/trees"
    routes["POST", path] = [json_response(201, {"sha": "c" * 40})]
    added = "clients/example-co/brand.json"
    removed = "clients/example-co/logo.png"

    assert github.PlatformRepo().create_tree(SHA_A, {added: SHA_B, removed: None}) == "c" * 40

    (request,) = requests
    assert (request["method"], request["path"]) == ("POST", path)
    body = json.loads(request["body"])
    assert body["base_tree"] == SHA_A
    assert sorted(body["tree"], key=lambda entry: entry["path"]) == [
        {"path": added, "mode": "100644", "type": "blob", "sha": SHA_B},
        {"path": removed, "mode": "100644", "type": "blob", "sha": None},
    ]


def test_merge_sends_head_sha_and_returns_merge_sha(bot_http):
    routes, _, requests = bot_http
    path = f"{REPO_PATH}/pulls/{PULL_NUMBER}/merge"
    routes["PUT", path] = [json_response(200, {"merged": True, "sha": SHA_B})]

    assert github.PlatformRepo().merge(PULL_NUMBER, SHA_A, "squash") == (True, SHA_B)

    (request,) = requests
    assert (request["method"], request["path"]) == ("PUT", path)
    assert json.loads(request["body"]) == {"sha": SHA_A, "merge_method": "squash"}


@pytest.mark.parametrize("status", [409, 405])
def test_merge_returns_false_when_github_refuses(bot_http, status):
    routes, _, _ = bot_http
    routes["PUT", f"{REPO_PATH}/pulls/{PULL_NUMBER}/merge"] = [json_response(status, {})]

    assert github.PlatformRepo().merge(PULL_NUMBER, SHA_A, "squash") == (False, None)


def test_merge_rejects_rebase(bot_http):
    _, _, requests = bot_http

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().merge(PULL_NUMBER, SHA_A, "rebase")

    assert constant_time_equals(error.value.code, "bad_response")
    assert requests == []


@pytest.mark.parametrize(
    ("allow_squash", "allow_merge", "expected"),
    [(True, True, "squash"), (False, True, "merge"), (False, False, None)],
)
def test_merge_method_uses_repo_settings(bot_http, allow_squash, allow_merge, expected):
    routes, _, requests = bot_http
    routes["GET", REPO_PATH] = [
        json_response(200, {"allow_squash_merge": allow_squash, "allow_merge_commit": allow_merge})
    ]

    assert github.PlatformRepo().merge_method() == expected

    (request,) = requests
    assert (request["method"], request["path"]) == ("GET", REPO_PATH)


def test_pull_files_reads_the_second_page(bot_http):
    routes, _, requests = bot_http
    files = [{"filename": f"clients/example-co/file-{number}.png"} for number in range(103)]
    routes["GET", PULL_FILES] = [json_response(200, files[:100]), json_response(200, files[100:])]

    assert github.PlatformRepo().pull_files(PULL_NUMBER) == files
    assert [parse_qs(urlsplit(request["path"]).query)["page"] for request in requests] == [["1"], ["2"]]


def test_pull_files_rejects_a_full_last_page(bot_http):
    routes, _, requests = bot_http
    full_page = json_response(200, [{"filename": f"clients/example-co/file-{number}.png"} for number in range(100)])
    routes["GET", PULL_FILES] = [full_page] * github.MAX_PR_PAGES

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().pull_files(PULL_NUMBER)

    assert constant_time_equals(error.value.code, "bad_response")
    assert [parse_qs(urlsplit(request["path"]).query)["page"] for request in requests] == [
        [str(page)] for page in range(1, github.MAX_PR_PAGES + 1)
    ]


def test_open_pull_posts_branches_and_returns_number_and_url(bot_http):
    routes, _, requests = bot_http
    path = f"{REPO_PATH}/pulls"
    routes["POST", path] = [json_response(201, {"number": PULL_NUMBER, "html_url": PULL_URL})]

    assert github.PlatformRepo().open_pull(BRANCH, "Update brand", "Update the logo") == (PULL_NUMBER, PULL_URL)

    (request,) = requests
    assert (request["method"], request["path"]) == ("POST", path)
    assert json.loads(request["body"]) == {
        "title": "Update brand",
        "head": BRANCH,
        "base": "main",
        "body": "Update the logo",
        "maintainer_can_modify": False,
    }


@pytest.mark.parametrize(
    "url",
    [
        f"http://github.com/{REPO}/pull/{PULL_NUMBER}",
        f"https://example.com/{REPO}/pull/{PULL_NUMBER}",
        f"https://github.com/example-owner/other-platform/pull/{PULL_NUMBER}",
        f"https://github.com/{REPO}/issues/{PULL_NUMBER}",
    ],
    ids=["http", "other-host", "other-repo", "issue"],
)
def test_open_pull_rejects_invalid_url(bot_http, url):
    routes, _, _ = bot_http
    routes["POST", f"{REPO_PATH}/pulls"] = [json_response(201, {"number": PULL_NUMBER, "html_url": url})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().open_pull(BRANCH, "Update brand", "Update the logo")

    assert constant_time_equals(error.value.code, "bad_response")


def test_blob_decodes_base64(bot_http):
    routes, _, _ = bot_http
    routes["GET", f"{REPO_PATH}/git/blobs/{SHA_A}"] = [json_response(200, {"encoding": "base64", "content": "AP8="})]

    assert github.PlatformRepo().blob(SHA_A) == b"\x00\xff"


def test_blob_rejects_unknown_encoding(bot_http):
    routes, _, _ = bot_http
    routes["GET", f"{REPO_PATH}/git/blobs/{SHA_A}"] = [json_response(200, {"encoding": "utf-8", "content": "example"})]

    with pytest.raises(github.FetchError) as error:
        github.PlatformRepo().blob(SHA_A)

    assert constant_time_equals(error.value.code, "bad_response")


def test_open_pulls_for_asks_by_head_and_keeps_only_this_repositorys_branch(bot_http):
    routes, _, requests = bot_http
    owner = REPO.split("/")[0]
    ours = {"number": 7, "head": {"ref": BRANCH, "repo": {"full_name": REPO}}}
    fork = {"number": 8, "head": {"ref": BRANCH, "repo": {"full_name": "someone/fork"}}}
    other = {"number": 9, "head": {"ref": "panel/brand-other-1", "repo": {"full_name": REPO}}}
    routes["GET", f"{REPO_PATH}/pulls"] = [json_response(200, [ours, fork, other])]

    assert github.PlatformRepo().open_pulls_for(BRANCH) == [7]

    (request,) = requests
    assert request["path"].startswith(f"{REPO_PATH}/pulls?state=open&head={owner}:{BRANCH}&")


def test_open_pulls_for_rejects_an_invalid_branch_without_a_request(bot_http):
    _, connections, _ = bot_http
    with pytest.raises(github.FetchError):
        github.PlatformRepo().open_pulls_for("main")
    assert connections == []
