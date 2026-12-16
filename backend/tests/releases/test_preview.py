"""The platform's brand preview (W-1b): the tarball's safety rules (nothing is written for a refused bundle), the worker
job with the network faked at ``mirror.fetch_release_asset``, and what /preview/ answers (the headers exact, in the
development configuration and in the production-like one, path-traversal safe, only a version in state ``ok``)."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest
from django.test import Client, override_settings

from core.security import constant_time_equals
from releases import mirror, preview, preview_jobs
from releases.models import Release, ReleasePreview, SignatureState

pytestmark = pytest.mark.django_db
TAG = "v1.3.0"
STUB = Path(__file__).resolve().parents[1] / "fixtures" / "brand_preview_stub"
PLATFORM_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)


# --- building tarballs ---------------------------------------------------------------------------------------------


def tar_of(entries: list[tuple[str, bytes | None] | tarfile.TarInfo], *, compress: bool = True) -> bytes:
    """``(name, bytes)`` is a regular file, ``(name, None)`` a directory; a TarInfo is added as given."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:") as archive:
        for entry in entries:
            if isinstance(entry, tarfile.TarInfo):
                archive.addfile(entry)
                continue
            name, data = entry
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)
            else:
                info.size = len(data)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    return gzip.compress(raw, mtime=0) if compress else raw


def stub_tar() -> bytes:
    entries: list = [("assets", None)]
    for path in sorted(STUB.rglob("*")):
        if path.is_file() and path.name != "README.txt":
            entries.append((path.relative_to(STUB).as_posix(), path.read_bytes()))
    return tar_of(entries)


def link(name: str, kind: bytes, target: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = target
    return info


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def store(tmp_path, settings):
    settings.PREVIEW_DATA_DIR = str(tmp_path / "preview-data")
    return Path(settings.PREVIEW_DATA_DIR)


def written(store: Path) -> list[str]:
    return sorted(p.name for p in store.rglob("*")) if store.exists() else []


GOOD = [("index.html", b"<!doctype html><script src=a.js></script>"), ("a.js", b"1")]


# --- tar safety: refused, and nothing written ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entries", "code"),
    [
        ([*GOOD, link("evil", tarfile.SYMTYPE, "/etc/passwd")], "not_regular"),
        ([*GOOD, link("evil", tarfile.LNKTYPE, "index.html")], "not_regular"),
        ([*GOOD, ("../escape.js", b"x")], "bad_name"),
        ([*GOOD, ("a/../../escape.js", b"x")], "bad_name"),
        ([*GOOD, ("/abs/escape.js", b"x")], "bad_name"),
        ([*GOOD, (".hidden.js", b"x")], "bad_name"),
        ([*GOOD, ("a.js", b"again")], "bad_name"),
        ([*GOOD, ("run.sh", b"x")], "bad_type"),
        ([("a.js", b"1")], "no_index"),
        (GOOD + [(f"f{n}.js", b"x") for n in range(preview.MAX_FILES)], "too_many_files"),
        ([*GOOD, ("big.txt", b"0" * (preview.MAX_UNPACKED + 1))], "unpacks_too_big"),
        ([*GOOD, ("a.js/b.js", b"x")], "bad_name"),
    ],
    ids=[
        "symlink", "hardlink", "dotdot", "dotdot-inside", "absolute", "hidden", "repeat", "extension", "no-index",
        "too-many-files", "too-big", "file-and-dir",
    ],
)  # fmt: skip
def test_a_bundle_that_breaks_a_rule_is_refused_and_nothing_is_written(store, entries, code):
    with pytest.raises(preview.Refusal) as refused:
        preview.unpack(tar_of(entries), TAG, "a" * 64)
    assert constant_time_equals(refused.value.code, code)
    assert written(store) == []


def test_two_big_files_that_only_add_up_to_too_much_are_refused(store):
    half = b"0" * (preview.MAX_UNPACKED // 2 + 1)
    with pytest.raises(preview.Refusal) as refused:
        preview.unpack(tar_of([*GOOD, ("one.txt", half), ("two.txt", half)]), TAG, "a" * 64)
    assert constant_time_equals(refused.value.code, "unpacks_too_big")
    assert written(store) == []


def test_a_gzip_bomb_stops_at_the_limit_not_in_memory(store):
    bomb = gzip.compress(b"\0" * (preview.MAX_UNPACKED * 3), compresslevel=9)
    assert len(bomb) < preview.MAX_ARCHIVE
    with pytest.raises(preview.Refusal) as refused:
        preview.unpack(bomb, TAG, "a" * 64)
    assert constant_time_equals(refused.value.code, "unpacks_too_big")
    assert written(store) == []


def test_something_that_is_not_a_gzip_tar_is_refused(store):
    for junk in (b"not a tarball", tar_of(GOOD, compress=False), gzip.compress(b"plain text, no tar")):
        with pytest.raises(preview.Refusal) as refused:
            preview.unpack(junk, TAG, "a" * 64)
        assert constant_time_equals(refused.value.code, "bad_archive")
    assert written(store) == []


def test_a_wrong_size_or_sha256_is_refused_before_unpacking(store):
    data = tar_of(GOOD)
    field = preview.Field("brand-preview-1.tar.gz", sha_of(data), len(data))
    preview.verify(data, field)
    with pytest.raises(preview.Refusal) as refused:
        preview.verify(data, preview.Field(field.file, "0" * 64, len(data)))
    assert constant_time_equals(refused.value.code, "sha_mismatch")
    with pytest.raises(preview.Refusal) as refused:
        preview.verify(data, preview.Field(field.file, field.sha256, len(data) + 1))
    assert constant_time_equals(refused.value.code, "size_mismatch")
    with pytest.raises(preview.Refusal) as refused:
        preview.verify(b"0" * (preview.MAX_ARCHIVE + 1), field)
    assert constant_time_equals(refused.value.code, "too_big")
    assert written(store) == []


def test_a_good_bundle_is_unpacked_read_only_and_atomically(store):
    result = preview.unpack(stub_tar(), TAG, "b" * 64)
    assert result.directory == store / f"{TAG}.{'b' * 16}"
    assert (result.directory / "index.html").is_file() and (result.directory / "assets" / "preview.js").is_file()
    assert (result.directory / "index.html").stat().st_mode & 0o222 == 0
    assert [p.name for p in store.iterdir()] == [result.directory.name]  # no staging directory left
    assert preview.unpack(stub_tar(), TAG, "b" * 64).directory == result.directory  # the same bytes again: no change


# --- the worker job ------------------------------------------------------------------------------------------------


def release_json_with(field: dict | None) -> bytes:
    body: dict = {"version": TAG, "images": {}}
    if field is not None:
        body["artifacts"] = {"brand_preview": field}
    return json.dumps(body).encode()


def make_release(
    field=None, *, signature=SignatureState.VERIFIED, raw: bytes | None = None, tag=TAG, **extra
) -> Release:
    body = raw if raw is not None else release_json_with(field)
    return Release.objects.create(
        tag=tag,
        commit_sha="a" * 40,
        html_url=f"https://github.com/example-owner/example-repo/releases/tag/{tag}",
        release_json=body,
        release_json_sha256=sha_of(body),
        release_signature=signature,
        release_json_sig=b"sig" if not constant_time_equals(signature, SignatureState.UNSIGNED) else None,
        published_at=extra.pop("published_at", None),
        **extra,
    )


@pytest.fixture
def served(monkeypatch):
    """The fake of the one network function: name -> bytes; records the calls."""
    calls: list[tuple] = []
    data: dict[str, bytes | Exception] = {}

    def fake(tag, name, limit):
        calls.append((tag, name, limit))
        value = data[name]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(mirror, "fetch_release_asset", fake)
    fake.calls, fake.data = calls, data  # type: ignore[attr-defined]
    return fake


def field_for(data: bytes, name="brand-preview-1.3.0.tar.gz") -> dict:
    return {"file": name, "sha256": sha_of(data), "size": len(data)}


def test_a_release_with_the_field_gets_its_bundle_and_state_ok(store, served):
    data = stub_tar()
    served.data["brand-preview-1.3.0.tar.gz"] = data
    release = make_release(field_for(data))
    row = preview_jobs.run(release.pk)
    assert (row.state, row.sha256, row.archive_size) == ("ok", sha_of(data), len(data))
    assert constant_time_equals(row.code, "")
    assert served.calls == [(TAG, "brand-preview-1.3.0.tar.gz", preview.MAX_ARCHIVE)]
    assert preview_jobs.newest_ok().release == release


def test_a_release_without_the_field_is_none_and_nothing_is_fetched(store, served):
    release = make_release(None)
    row = preview_jobs.run(release.pk)
    assert (row.state, served.calls) == ("none", []) and written(store) == []
    assert preview_jobs.status() == {"state": "none", "reason": "none"}


def test_an_unverified_release_json_is_not_believed(store, served):
    release = make_release(field_for(b"x"), signature=SignatureState.UNVERIFIED)
    row = preview_jobs.run(release.pk)
    assert (row.state, served.calls) == ("refused", [])
    assert constant_time_equals(row.code, "unsigned_release")


@pytest.mark.parametrize(
    "field",
    [
        {"file": "../x.tar.gz", "sha256": "a" * 64, "size": 5},
        {"file": "brand-preview-1.tar.gz", "sha256": "A" * 64, "size": 5},
        {"file": "brand-preview-1.tar.gz", "sha256": "a" * 64, "size": "5"},
        {"file": "brand-preview-1.tar.gz", "sha256": "a" * 64},
        {"file": "brand-preview-1.tar.gz", "sha256": "a" * 64, "size": 5, "extra": 1},
        "a string",
    ],
)
def test_a_malformed_field_is_refused_without_a_fetch(store, served, field):
    row = preview_jobs.run(make_release(field).pk)
    assert (row.state, served.calls) == ("refused", [])
    assert constant_time_equals(row.code, "bad_field")


def test_a_declared_size_over_15_mb_is_refused_without_a_fetch(store, served):
    row = preview_jobs.run(make_release({**field_for(b"x"), "size": preview.MAX_ARCHIVE + 1}).pk)
    assert (row.state, served.calls) == ("refused", [])
    assert constant_time_equals(row.code, "too_big")


def test_a_sha_mismatch_refuses_and_writes_nothing(store, served):
    data = stub_tar()
    served.data["brand-preview-1.3.0.tar.gz"] = data
    row = preview_jobs.run(make_release({**field_for(data), "sha256": "0" * 64}).pk)
    assert row.state == "refused" and written(store) == []
    assert constant_time_equals(row.code, "sha_mismatch")
    assert preview_jobs.serving(TAG) is None


def test_a_network_failure_is_recorded_as_failed_and_asked_again(store, served):
    data = stub_tar()
    release = make_release(field_for(data))
    served.data["brand-preview-1.3.0.tar.gz"] = mirror.MirrorError("network")
    failed = preview_jobs.run(release.pk)
    assert failed.state == "failed"
    assert constant_time_equals(failed.code, "network")
    assert preview_jobs.failed_to_retry() == [release]
    served.data["brand-preview-1.3.0.tar.gz"] = data
    assert preview_jobs.run(release.pk).state == "ok"


def test_the_sweep_queues_only_releases_that_want_one(store, served, monkeypatch, django_capture_on_commit_callbacks):
    from releases import tasks

    queued: list[str] = []
    monkeypatch.setattr(tasks.fetch_preview, "delay", lambda release_id: queued.append(release_id))
    fresh = make_release(None)
    make_release(None, tag="v1.2.0", signature=SignatureState.UNSIGNED)  # not verified: not asked
    done = make_release(None, tag="v1.1.0")
    ReleasePreview.objects.create(release=done, state="none")
    with django_capture_on_commit_callbacks(execute=True):
        preview_jobs.request_missing()
    assert queued == [str(fresh.pk)]


def test_the_newest_ok_release_wins_and_a_withdrawn_one_does_not(store, served):
    from datetime import UTC, datetime

    data = stub_tar()
    served.data["brand-preview-1.3.0.tar.gz"] = data
    older = make_release(field_for(data), tag="v1.2.0", published_at=datetime(2026, 11, 1, tzinfo=UTC))
    newer = make_release(field_for(data), tag="v1.3.0", published_at=datetime(2026, 12, 1, tzinfo=UTC))
    for release in (older, newer):
        preview_jobs.run(release.pk)
    assert preview_jobs.newest_ok().release == newer
    Release.objects.filter(pk=newer.pk).update(withdrawn=True)
    assert preview_jobs.newest_ok().release == older


# --- what /preview/ answers ----------------------------------------------------------------------------------------

PRODUCTION_LIKE = {
    "SECURE_SSL_REDIRECT": True,
    "SECURE_HSTS_SECONDS": 300,
    "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https"),
    "X_FRAME_OPTIONS": "DENY",
    "SESSION_COOKIE_SECURE": True,
}


@pytest.fixture(params=["development", "production-like"])
def web(request, store, served):
    """A browser-like client against a release whose bundle is ``ok``, once under the test (development) settings and
    once with the production settings that touch response headers."""
    data = stub_tar()
    served.data["brand-preview-1.3.0.tar.gz"] = data
    preview_jobs.run(make_release(field_for(data)).pk)
    if request.param == "production-like":
        with override_settings(**PRODUCTION_LIKE):
            yield Client(HTTP_X_FORWARDED_PROTO="https", HTTP_HOST="testserver")
    else:
        yield Client()


def secure(response):
    return {k.lower(): v for k, v in response.items()}


def test_the_page_carries_the_platforms_csp_exactly_and_the_frame_headers(web):
    for path in (f"/preview/{TAG}/", f"/preview/{TAG}/index.html"):
        response = web.get(path, secure=True)
        assert response.status_code == 200, response.content
        assert response["Content-Security-Policy"] == PLATFORM_CSP
        assert response["X-Content-Type-Options"] == "nosniff"
        assert response["X-Frame-Options"] == "SAMEORIGIN"
        assert response["Content-Type"] == "text/html; charset=utf-8"
        assert "Access-Control-Allow-Origin" not in response
        assert b"preview.js" in b"".join(response.streaming_content)


def test_an_asset_allows_any_origin_and_is_not_a_document(web):
    response = web.get(f"/preview/{TAG}/assets/preview.js", secure=True)
    assert response.status_code == 200
    assert response["Access-Control-Allow-Origin"] == "*"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["X-Frame-Options"] == "SAMEORIGIN"
    assert response["Content-Type"] == "text/javascript; charset=utf-8"
    assert response["Content-Security-Policy"] == "sandbox; default-src 'none'; style-src 'unsafe-inline'"


def test_the_frame_headers_are_on_every_answer_under_preview_including_refusals(web):
    for path, method in [
        (f"/preview/{TAG}/nope.js", "get"),
        ("/preview/v9.9.9/", "get"),
        ("/preview/", "get"),
        (f"/preview/{TAG}/", "post"),
    ]:
        response = getattr(web, method)(path, secure=True)
        assert response.status_code in (404, 405), (path, response.status_code)
        assert response["X-Content-Type-Options"] == "nosniff" and response["X-Frame-Options"] == "SAMEORIGIN"


def test_no_login_is_needed_and_the_rest_of_the_panel_keeps_its_headers(web):
    assert web.get(f"/preview/{TAG}/", secure=True).status_code == 200  # an anonymous client
    health = web.get("/api/health/", secure=True)
    assert health["X-Frame-Options"] == "DENY"
    assert "frame-src 'self'" in health["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in health["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in health


@pytest.mark.parametrize(
    "path",
    [
        "../index.html",
        "assets/../../x.js",
        "%2e%2e/index.html",
        "assets/%2e%2e/%2e%2e/index.html",
        "..%2findex.html",
        "assets\\preview.js",
        "assets/preview.js%00.png",
        ".hidden",
        "assets/",
        "README.txt.exe",
        "assets/preview.map",
    ],
)
def test_a_path_that_leaves_the_bundle_or_is_not_served_is_a_404(web, path):
    response = web.get(f"/preview/{TAG}/{path}", secure=True)
    assert response.status_code == 404
    assert b"root:" not in response.content


def test_a_symlink_planted_in_the_store_is_not_followed(web, store):
    bundle = next(store.iterdir())
    secret = store / "outside.js"
    secret.write_text("secret")
    bundle.chmod(0o755)
    (bundle / "evil.js").symlink_to(secret)
    assert web.get(f"/preview/{TAG}/evil.js", secure=True).status_code == 404


def test_only_a_version_in_state_ok_is_served(store, served):
    data = stub_tar()
    served.data["brand-preview-1.3.0.tar.gz"] = data
    release = make_release(field_for(data))
    client = Client()
    assert client.get(f"/preview/{TAG}/").status_code == 404  # no record yet
    preview_jobs.run(release.pk)
    assert client.get(f"/preview/{TAG}/").status_code == 200
    for state in ("refused", "failed", "none"):
        ReleasePreview.objects.filter(release=release).update(state=state, code="" if state == "none" else "network")
        assert client.get(f"/preview/{TAG}/").status_code == 404, state
        assert client.get(f"/preview/{TAG}/assets/preview.js").status_code == 404, state
    assert client.get("/preview/not-a-version/").status_code == 404


def test_the_edge_sends_preview_to_django_in_both_configurations():
    root = Path(__file__).resolve().parents[3] / "deploy" / "edge"
    for name in ("Caddyfile", "Caddyfile.proxy"):
        text = (root / name).read_text()
        api, prev = text.index("reverse_proxy /api/* backend:8000"), text.index("reverse_proxy /preview/* backend:8000")
        assert api < prev < text.index("reverse_proxy spa:8080", api), name  # before the SPA catch-all


def test_the_volume_is_writable_for_the_worker_and_read_only_for_the_backend():
    compose = (Path(__file__).resolve().parents[3] / "deploy" / "compose.prod.yml").read_text()
    assert "- preview-data:/var/lib/preview:ro" in compose and "- preview-data:/var/lib/preview " in compose
    assert compose.count("preview-data:/var/lib/preview") == 2
