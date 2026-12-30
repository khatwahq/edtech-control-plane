"""The tables: each mode's own fields, one link at a time, and nothing changed or deleted by any way in."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from accounts.models import StaffUser
from tests.video.conftest import PRICE, RATE, make_client
from video.models import AppendOnlyError, VideoLibrary, VideoPlan, VideoPrice, VideoRate

pytestmark = pytest.mark.django_db
DAY = date(2026, 1, 1)
EMPTY = dict.fromkeys(("markup_bp", "package_price_micro", "storage_limit_bytes", "delivery_limit_bytes"))
FULL = {"package_price_micro": 1, "storage_limit_bytes": 1, "delivery_limit_bytes": 1}


def make_library(user, client, version=1, **fields) -> VideoLibrary:
    fields = {"library_uuid": uuid.uuid4(), **fields}
    return VideoLibrary.objects.create(client=client, version=version, linked_by=user, **fields)


def make_plan(user, client, version=1, **fields) -> VideoPlan:
    fields = {"mode": "price_list", "drm_tier": "basic", "gpu_allowed": False, "starts_on": DAY, **fields}
    return VideoPlan.objects.create(client=client, version=version, created_by=user, **fields)


def make_rate(user, version=1) -> VideoRate:
    return VideoRate.objects.create(version=version, created_by=user, **{**RATE, "starts_on": DAY})


def make_price(user, version=1, **fields) -> VideoPrice:
    return VideoPrice.objects.create(version=version, created_by=user, **{**PRICE, "starts_on": DAY, **fields})


def make_list(make):
    return lambda user, _: make(user)


def refused_by_database(statement: str, *params) -> None:
    with pytest.raises(DatabaseError) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # else TRUNCATE stops at a pending foreign key check first
        cursor.execute(statement, params)
    assert caught.value.__cause__.sqlstate == "42501", caught.value  # the trigger's own refusal, nothing else


@pytest.mark.parametrize("make", [make_library, make_plan, make_list(make_rate), make_list(make_price)])
def test_a_row_is_never_changed_or_deleted(owner, make):
    row = make(owner.user, make_client())
    model = type(row)
    # guard: unscoped-ok: the test tries what must be refused
    everything = model.objects.all()
    row.version = 9
    for change in (
        row.save,
        row.delete,
        everything.delete,
        lambda: everything.update(version=9),
        lambda: everything.bulk_update([row], ["version"]),
        lambda: everything.update_or_create(pk=row.pk, defaults={"version": 9}),
    ):
        with pytest.raises(AppendOnlyError):
            change()
    table = model._meta.db_table
    for statement in ("UPDATE {} SET version = 9", "DELETE FROM {}", "TRUNCATE {}"):
        refused_by_database(statement.format(table))
    assert everything.get().version == 1


def test_a_link_changes_once_to_be_unlinked(owner):
    row = make_library(owner.user, make_client())
    unlinking = "UPDATE video_videolibrary SET unlinked_at = now(), unlinked_by_id = %s"
    refused_by_database(unlinking + ", library_uuid = gen_random_uuid()", owner.user.pk)
    row.unlinked_at, row.unlinked_by = timezone.now(), owner.user
    row.save(update_fields=sorted(VideoLibrary.UNLINKING))
    refused_by_database("UPDATE video_videolibrary SET unlinked_at = NULL, unlinked_by_id = NULL")
    refused_by_database(unlinking, owner.user.pk)
    refused_by_database("DELETE FROM video_videolibrary")


def test_one_library_per_client_and_one_client_per_library_at_a_time(owner):
    first, second, library = make_client(), make_client(), uuid.uuid4()
    row = make_library(owner.user, first, library_uuid=library)
    for client, version, fields in ((first, 2, {}), (second, 1, {"library_uuid": library})):
        with pytest.raises(IntegrityError), transaction.atomic():
            make_library(owner.user, client, version, **fields)
    row.unlinked_at, row.unlinked_by = timezone.now(), owner.user
    row.save(update_fields=sorted(VideoLibrary.UNLINKING))
    make_library(owner.user, second, library_uuid=library)
    make_library(owner.user, first, 2)
    with pytest.raises(IntegrityError), transaction.atomic():  # a date with nobody's name
        make_library(owner.user, make_client(), unlinked_at=timezone.now())


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "price_list"},
        {"mode": "pass_through", "reason": "test_client"},
        {"mode": "pass_through", "reason": "other", "note": "x"},
        {"mode": "markup", "markup_bp": 1},
        {"mode": "package", **FULL},
        {"mode": "package", **FULL, "package_price_micro": 0, "reason": "own_client"},
        {"mode": "package", **FULL, "reason": "agreement", "note": "x"},
    ],
)
def test_a_plan_with_its_modes_fields_is_kept(owner, fields):
    assert make_plan(owner.user, make_client(), **fields).pk


@pytest.mark.parametrize(
    "fields",
    [
        {"mode": "price_list", "markup_bp": 1},
        *({"mode": "price_list", name: value} for name, value in FULL.items()),
        {"mode": "pass_through", "reason": "other", "markup_bp": 1},
        *({"mode": "pass_through", "reason": "other", name: value} for name, value in FULL.items()),
        # no margin and no reason, or one that is not of the list
        {"mode": "pass_through"},
        {"mode": "pass_through", "note": "x"},
        {"mode": "pass_through", "reason": "friend"},
        {"mode": "package", **FULL, "package_price_micro": 0},
        # a reason, or a note, where there is a margin
        {"mode": "price_list", "reason": "other"},
        {"mode": "price_list", "note": "x"},
        {"mode": "markup", "markup_bp": 1, "reason": "other"},
        # a package may have a reason: only the service can compare its price with the cost of its limits
        {"mode": "package", **FULL, "note": "x"},
        {"mode": "package", **FULL, "reason": "friend"},
        {"mode": "markup"},
        {"mode": "markup", "markup_bp": 0},
        *({"mode": "markup", "markup_bp": 1, name: value} for name, value in FULL.items()),
        *({"mode": "package", **FULL, name: None} for name in FULL),
        {"mode": "package", **FULL, "markup_bp": 1},
        {"mode": "package", **FULL, "storage_limit_bytes": 0},
        {"mode": "package", **FULL, "delivery_limit_bytes": 0},
        {"mode": "free"},
        {"drm_tier": "none"},
        {"version": 0},
    ],
)
def test_the_database_refuses_a_plan_of_another_shape(owner, fields):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_plan(owner.user, make_client(), **{**EMPTY, **fields})


@pytest.mark.parametrize(
    "fields",
    [
        {"reason": "friend", "no_margin_items": ["gpu_hour_micro"]},
        {"note": "x"},
        {"version": 0},
        {"reason": "other"},  # for which item?
        {"no_margin_items": ["gpu_hour_micro"]},  # why?
    ],
)
def test_the_database_refuses_a_price_list_of_another_shape(owner, fields):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_price(owner.user, **fields)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_plan_made_before_the_reasons_stays_and_a_new_one_is_held_to_the_rule():
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()

    def migrate(targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    old = migrate([("video", "0005_job_colour_and_test")])
    try:
        user = StaffUser.objects.create(email="video.old@example.test", name="o")
        client = make_client()
        plans = old.get_model("video", "VideoPlan").objects
        fields = {"client_id": client.pk, "drm_tier": "basic", "gpu_allowed": False, "starts_on": DAY}
        fields["created_by_id"] = user.pk
        plans.create(version=1, mode="pass_through", **fields)
        plans.create(version=2, mode="package", **{**FULL, "package_price_micro": 0}, **fields)
        migrate(latest)
        # guard: unscoped-ok: test
        kept = VideoPlan.objects.order_by("version").values_list("version", "mode", "reason")
        assert list(kept) == [(1, "pass_through", ""), (2, "package", "")]
        with pytest.raises(IntegrityError), transaction.atomic():
            make_plan(user, client, 3, mode="pass_through")
        assert make_plan(user, client, 3, mode="pass_through", reason="agreement").pk
    finally:
        migrate(latest)
