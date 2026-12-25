"""A feature's ``group`` is the package editor's only: it changes no byte of a signed features file, no signature or
hash, and nothing a package stores."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import replace

import pytest
from django.db import transaction

from features import catalog, signer
from features.models import Package

from .conftest import create
from .test_signer import A, B, choose_for, file_of, kek, key, make_client, make_request, requester  # noqa: F401
from .test_signer_vector import CLIENT, EXPIRES_AT, ISSUED_AT, VERSION, vector_key

# The catalog's keys when groups were added, and the sha256 of the file below with them, made before groups existed
# (main at 65501ed). A key added later is not in this list, so the digest never has to be made again.
KEYS_BEFORE_GROUPS = (
    "interactive_questions", "lecture_chapters", "ai_speaking", "payment_gateway", "suspended_mode", "lecture_studio",
    "exams", "online_sales", "parent_portal", "student_tracking", "student_notes", "reports",
)  # fmt: skip
BEFORE_GROUPS = "b34362bae5db86e2e9925af10a3a582b132bedbd2f9cf864ada8be3a5e07f67e"


def regrouped() -> tuple[catalog.Feature, ...]:
    """The same catalog with every group taken away."""
    return tuple(replace(feature, group="") for feature in catalog.FEATURES)


def whole_catalog_file() -> bytes:
    """Every key the catalog had then, in catalog order as the signer orders them, signed with the vector's test key."""
    enabled = catalog.ordered(KEYS_BEFORE_GROUPS)
    return signer.build_file(
        vector_key(), client=CLIENT, version=VERSION, issued_at=ISSUED_AT, expires_at=EXPIRES_AT, enabled=enabled
    )


def test_the_signed_file_is_the_one_made_before_groups_existed(monkeypatch):
    signed = whole_catalog_file()
    # guard: not-a-secret: the digest of a test file made with the public test key
    assert hashlib.sha256(signed).hexdigest() == BEFORE_GROUPS
    monkeypatch.setattr(catalog, "FEATURES", regrouped())
    assert whole_catalog_file() == signed


@pytest.mark.django_db
def test_the_signer_writes_the_same_bytes_whatever_the_groups(requester, key, monkeypatch):  # noqa: F811
    """The whole signing path for a real request, twice at the same moment: as it is, and with every group gone."""
    moment = signer.timezone.now()

    class Fixed:
        @staticmethod
        def now():
            return moment

    monkeypatch.setattr(signer, "timezone", Fixed)
    client = make_client()
    choose_for(client, user=requester.user)
    files = []
    for features in (catalog.FEATURES, regrouped()):
        monkeypatch.setattr(catalog, "FEATURES", features)
        with transaction.atomic():
            request = make_request(requester, client)
            assert signer.sign(request.pk) == "signed"
            row = file_of(request)
            files.append((bytes(row.content), row.sha256, row.enabled))
            transaction.set_rollback(True)  # the second signing starts from the same place
    assert files[0] == files[1]
    payload = json.loads(base64.urlsafe_b64decode(json.loads(files[0][0])["payload"] + "=="))
    assert payload["enabled"] == [A, B] and not any("group" in name for name in payload)


@pytest.mark.django_db
def test_a_package_stores_the_same_with_or_without_groups(manager, clock, monkeypatch):
    chosen = ["reports", "exams", "online_sales", "parent_portal"]
    with_groups = create(manager, clock, name="With", features=chosen)
    monkeypatch.setattr(catalog, "FEATURES", regrouped())
    without = create(manager, clock, name="Without", features=chosen)
    assert with_groups["features"] == without["features"] == ["exams", "online_sales", "parent_portal", "reports"]
    assert with_groups.keys() == without.keys() and "group" not in with_groups
    assert not any("group" in field.name for field in Package._meta.get_fields())
