"""releases.github, the only network code: the fixed host, TLS, no redirects, the size cap, strict JSON, bounded
pages, the strict tag filter and the fixed error codes (GitHub is faked at the HTTP boundary)."""

from __future__ import annotations

import json
import ssl

import pytest

from releases import github

from .conftest import REPO, SHA_A, Response, release, sha

CODES = {"network", "rate_limited", "unauthorized", "bad_response", "not_configured"}


def _fetch_error(fake) -> str:
    with pytest.raises(github.FetchError) as caught:
        github.fetch()
    assert str(caught.value) in CODES  # the text is the code only
    return caught.value.code


def test_one_fixed_host_over_verified_tls_with_a_short_timeout(fake_github):
    fake_github.serve({"v1.0.0": SHA_A}, [release("v1.0.0")])
    github.fetch()
    assert fake_github.requests
    for request in fake_github.requests:
        assert (request["host"], request["port"], request["method"]) == ("api.github.com", 443, "GET")
        assert request["timeout"] <= 10
        context = request["context"]
        assert isinstance(context, ssl.SSLContext)
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        assert request["path"].startswith(f"/repos/{REPO}/")


def test_the_token_is_sent_only_when_set(fake_github, monkeypatch):
    fake_github.serve({}, [])
    github.fetch()
    assert all("Authorization" not in r["headers"] for r in fake_github.requests)
    monkeypatch.setenv(github.TOKEN_ENV, "fake_token_for_header_test_0001")
    github.fetch()
    # guard: not-a-secret: a fake value set by this test, compared to prove the header is built from it
    assert fake_github.requests[-1]["headers"]["Authorization"] == "Bearer fake_token_for_header_test_0001"


@pytest.mark.parametrize(
    "repo", ["", "no-slash", "evil.example/x", "../x/y", "a/b/c", "owner/..", "owner/na me", "owner/na\nme"]
)
def test_a_missing_or_malformed_repository_is_not_configured_and_nothing_is_sent(fake_github, monkeypatch, repo):
    monkeypatch.setenv(github.REPO_ENV, repo)
    assert _fetch_error(fake_github) == "not_configured"
    assert fake_github.requests == []


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_never_followed(fake_github, status):
    fake_github.answer(status, b"", {"Location": "https://evil.example/repos/x"})
    assert _fetch_error(fake_github) == "bad_response"
    assert len(fake_github.requests) == 1 and fake_github.requests[0]["host"] == "api.github.com"


def test_a_body_over_the_cap_is_refused_and_never_read_whole(fake_github):
    Response.reads.clear()
    fake_github.answer(200, b"[" + b" " * (github.MAX_BODY - 1) + b"]")  # valid JSON, one byte over the cap
    assert _fetch_error(fake_github) == "bad_response"
    assert Response.reads and all(0 < amount <= github.MAX_BODY + 1 for amount in Response.reads)
    fake_github.answer(200, b"[" + b" " * (github.MAX_BODY - 2) + b"]")  # exactly the cap: accepted
    assert github.fetch().entries == []


@pytest.mark.parametrize("body", [b"[NaN]", b'{"a": 1}', b"[1, 2]", b"\xff\xfe", b"not json", b'[{"a": Infinity}]'])
def test_only_strict_json_lists_of_objects_are_read(fake_github, body):
    fake_github.answer(200, body)
    assert _fetch_error(fake_github) == "bad_response"


@pytest.mark.parametrize(
    ("status", "headers", "expected"),
    [
        (401, {}, "unauthorized"),
        (403, {}, "unauthorized"),
        (403, {"X-RateLimit-Remaining": "0"}, "rate_limited"),
        (429, {}, "rate_limited"),
        (404, {}, "bad_response"),
        (500, {}, "bad_response"),
    ],
)
def test_http_failures_map_to_fixed_codes(fake_github, status, headers, expected):
    fake_github.answer(status, b'{"message": "server text is never kept"}', headers)
    assert _fetch_error(fake_github) == expected
    assert len(fake_github.requests) == 1  # one attempt, no retry


@pytest.mark.parametrize("error", [OSError("refused"), TimeoutError("slow"), ssl.SSLError("bad certificate")])
def test_network_failures_are_one_error(fake_github, error):
    fake_github.error = error
    assert _fetch_error(fake_github) == "network"
    assert len(fake_github.requests) == 1


def test_pagination_is_bounded(fake_github):
    full = json.dumps([{"name": f"v0.0.{n}", "commit": {"sha": sha(n)}} for n in range(github.PER_PAGE)]).encode()
    fake_github.routes[f"/repos/{REPO}/tags"] = [Response(200, full)]  # every page is full
    fake_github.routes[f"/repos/{REPO}/releases"] = [Response(200, b"[]")]
    github.fetch()
    tag_pages = [r for r in fake_github.requests if "/tags" in r["path"]]
    assert len(tag_pages) == github.MAX_PAGES
    assert [r["path"].rsplit("page=", 1)[1] for r in tag_pages] == [str(n) for n in range(1, github.MAX_PAGES + 1)]


def test_only_strict_semver_tags_of_published_releases_are_kept(fake_github):
    good = ["v1.2.3", "v0.0.1", "v10.20.30", "v1.2.3-rc.1", "v1.0.0-alpha-2.x", "v1.0.0-0", "v1.0.0-0a.10"]
    bad = [
        "1.2.3",
        "v1.2",
        "v01.2.3",
        "v1.02.3",
        "v1.2.3+build.5",
        "v1.2.3-",
        "latest",
        "v1.2.3-rc..1",
        "V1.2.3",
        "v1.2.3 ",
        "v1.2.3\n",
        "v1.2.3-01",
        "v1.2.3-rc.01",
        "v" + "1" * 70 + ".0.0",
    ]
    tags = {tag: sha(n) for n, tag in enumerate(good + bad, start=1)}
    releases = [release(tag) for tag in good + bad]
    releases += [
        release("v2.0.0", draft=True),  # a draft
        release("v3.0.0"),  # no such tag: no commit to record
        release("v4.0.0", repo="other-owner/other-repo"),  # an URL outside the configured repository
        release("v1.2.3"),  # a duplicate
        release("v5.0.0", prerelease="yes"),  # a malformed field
        release("v6.0.0", published_at=12),
    ]
    tags.update({"v2.0.0": sha(90), "v4.0.0": sha(91), "v5.0.0": sha(92), "v6.0.0": sha(93)})
    fake_github.serve(tags, releases)
    fetched = github.fetch()
    assert [entry.tag for entry in fetched.entries] == sorted(good)
    assert fetched.ignored == len(bad) + 6
    entry = next(e for e in fetched.entries if e.tag == "v1.2.3")
    assert entry.commit_sha == tags["v1.2.3"] and entry.html_url == f"https://github.com/{REPO}/releases/tag/v1.2.3"


def test_the_tag_pattern_matches_the_models():
    from releases.models import TAG_PATTERN

    assert github._TAG.pattern == TAG_PATTERN


@pytest.mark.parametrize(
    "token",
    ["line\nbreak_token_value_0001", "trailing_newline_token_0001\n", "has space token value 0001", "short", "é" * 30],
)
def test_an_unusable_token_is_refused_before_any_connection_and_never_echoed(fake_github, monkeypatch, token):
    monkeypatch.setenv(github.TOKEN_ENV, token)
    fake_github.serve({}, [])
    with pytest.raises(github.FetchError) as caught:
        github.fetch()
    assert str(caught.value) in {"not_configured"} and token not in str(caught.value) + repr(caught.value)
    assert fake_github.requests == []
