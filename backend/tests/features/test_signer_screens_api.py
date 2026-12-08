"""What the signer screens read (decision 36, design/signer.md §4, §5): the chosen set a ``features.sign`` holder is
asked to sign, the held banner's fields and the files list's package name. Never a file's bytes, a seal or a session.

Test-only keys, made in the test run. Neutral names only ("Client A")."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils.dateparse import parse_datetime

from features import signer
from features.models import Package
from tests.features.conftest import make_client, sign_in
from tests.features.test_signer import SIGN, A, B, ask, choose_for, confirmed_file, make_request, new_kek

pytestmark = pytest.mark.django_db


@pytest.fixture
def key(settings):
    settings.SIGN_KEK = new_kek()  # a test-only key, made in this run
    return signer.generate_key()


@pytest.fixture
def requester(clock):
    return sign_in(clock, "signer.person@example.test", {SIGN: "all", "clients.view": "all"})


def test_a_sign_only_holder_reads_the_chosen_set_it_would_sign(requester, clock):
    client = make_client()
    choose_for(client)
    response = requester.get(f"/api/clients/{client.pk}/features/sign/")
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["version"] == 1 and data["chosen_package"]["features"] == [A, B]
    assert data["chosen_package"]["custom"] is True and data["delivered"] is False
    assert data["chosen_package"]["matches_package"] is False  # a custom set is never named as a package


def test_the_package_is_named_alone_only_when_the_set_matches_it(requester, clock):
    """Supervisor (#57): never a package name next to a set it does not match."""
    client = make_client()
    package = Package.objects.create(name="Package One", features=[A, B], version=1)  # guard: unscoped-ok: test
    choice = choose_for(client, (A, B))
    choice.package, choice.package_version = package, 1
    choice.save(update_fields=["package", "package_version"])
    chosen = requester.get(f"/api/clients/{client.pk}/features/sign/").json()["chosen_package"]
    assert chosen["matches_package"] is True
    choice.features = [A]
    choice.save(update_fields=["features"])
    chosen = requester.get(f"/api/clients/{client.pk}/features/sign/").json()["chosen_package"]
    assert chosen["matches_package"] is False  # the set differs: "+ changes"
    choice.features = [A, B]
    choice.save(update_fields=["features"])
    Package.objects.filter(pk=package.pk).update(version=2)  # guard: unscoped-ok: test
    chosen = requester.get(f"/api/clients/{client.pk}/features/sign/").json()["chosen_package"]
    assert chosen["matches_package"] is False and chosen["outdated"] is True


def test_the_chosen_set_to_sign_needs_features_sign_and_a_client_reader(db, clock):
    manager = sign_in(clock, "manager@example.test", {"features.manage": "all", "clients.view": "all"})
    client = make_client()
    choose_for(client, user=manager.user)
    path = f"/api/clients/{client.pk}/features/sign/"
    assert manager.get(path).status_code == 403  # managing packages is not signing
    no_reader = sign_in(clock, "no.reader@example.test", {SIGN: "all"})
    assert no_reader.get(path).status_code == 403


def test_a_stale_version_tells_a_sign_only_holder_the_current_one(requester, clock):
    client = make_client()
    choose_for(client)
    response, _ = ask(requester, clock, client, version=7)
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    assert response.json()["version"] == 1  # before: 0, so the dialog could never sign
    assert response.json()["current"]["chosen_package"]["features"] == [A, B]


def test_a_held_request_says_what_it_removes_and_when_its_hold_ends(requester, key, settings):
    settings.FEATURES_HOLD_MINUTES = 90
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    listed = requester.get(f"/api/clients/{client.pk}/features/requests/").json()["results"]
    held = next(row for row in listed if row["id"] == str(req.pk))
    detail = requester.get(f"/api/features/requests/{req.pk}/").json()
    for row in (held, detail):
        assert row["state"] == "held" and row["removed"] == [B]
        assert parse_datetime(row["hold_ends_at"]) == req.hold_started_at + timedelta(minutes=90)
        assert not {"hold_seal", "step_up_session_ref", "step_up_at", "content"} & set(row)
    signed = next(row for row in listed if row["id"] != str(req.pk))  # the confirmed file's own request
    assert signed["hold_ends_at"] is None and signed["removed"] is None


def test_a_request_decided_after_its_hold_keeps_what_it_removed_but_no_end(requester, key, monkeypatch):
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    signer.sign(req.pk)
    real = signer.timezone.now
    later = type("Later", (), {"now": staticmethod(lambda: real() + timedelta(hours=2))})
    monkeypatch.setattr(signer, "timezone", later)
    assert signer.sign(req.pk) == "signed"
    row = requester.get(f"/api/features/requests/{req.pk}/").json()
    assert row["state"] == "signed" and row["hold_ends_at"] is None and row["removed"] == [B]


def test_the_files_list_names_the_package(requester, key):
    client = make_client()
    package = Package.objects.create(name="Courses only", features=[A, B])  # guard: unscoped-ok: test setup
    req = make_request(requester, client, package=package, package_version=1)
    assert signer.sign(req.pk) == "signed"
    (row,) = requester.get(f"/api/clients/{client.pk}/features/files/").json()["results"]
    assert row["package_name"] == "Courses only" and row["package_version"] == 1 and row["enabled"] == [A, B]
    assert "content" not in row
