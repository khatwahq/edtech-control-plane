"""The database's own rules for prospects and stages (docs/design/crm.md §2.1, §2.2): whatever path writes a row, the
lost fields go with the lost stage, the conversion fields with the converted stage, a contact is sealed whole, and
only the two system stages are not open. The seeded pipeline is the note's neutral default."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from crm import permission_catalog
from crm.models import LostReason, Prospect, Source, Stage
from rbac import catalog

from .conftest import SALES, make_prospect, phone, staff

pytestmark = pytest.mark.django_db
_emails = iter(range(1000))


def _refused(**changes) -> None:
    owner = staff(f"seller{next(_emails)}@example.test", SALES)
    prospect = make_prospect(owner, phone=phone(1))
    with pytest.raises(IntegrityError), transaction.atomic():
        Prospect.objects.filter(pk=prospect.pk).update(**changes)  # guard: unscoped-ok: test


def test_the_lost_stage_and_the_lost_fields_go_together():
    _refused(stage_id="lost")  # no reason, no time
    _refused(lost_reason_id="price", lost_at=timezone.now())  # not on the lost stage
    _refused(lost_description="x")


def test_the_converted_stage_needs_a_client_and_only_it_has_one():
    _refused(stage_id="converted")
    _refused(converted_at=timezone.now())


def test_a_contact_is_stored_whole_or_not_at_all():
    _refused(phone_digest="")
    _refused(phone_ciphertext=None)
    _refused(email_digest="1$abc")


def test_only_the_two_system_stages_are_not_open_and_they_stay_active():
    for fields in (
        {"slug": "won_again", "name": "Won again", "order": 1, "kind": "won", "is_system": True},
        {"slug": "custom", "name": "Custom", "order": 1, "kind": "open", "is_system": True},
        {"slug": "converted_2", "name": "Lost two", "order": 1, "kind": "lost", "is_system": True},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            Stage.objects.create(**fields)
    with pytest.raises(IntegrityError), transaction.atomic():
        Stage.objects.filter(slug="lost").update(is_active=False)  # guard: unscoped-ok: test


def test_stages_reasons_and_sources_in_use_cannot_be_deleted():
    owner = staff("seller@example.test", SALES)
    make_prospect(owner, source_id="referral")
    for row in (Stage.objects.get(slug="new"), Source.objects.get(slug="referral")):  # guard: unscoped-ok: test
        with pytest.raises(ProtectedError), transaction.atomic():
            row.delete()


def test_the_seeded_pipeline_is_the_notes_neutral_default():
    stages = list(Stage.objects.values_list("slug", "kind", "is_system", "is_active"))  # guard: unscoped-ok: test
    assert stages == [
        ("new", "open", False, True),
        ("contacted", "open", False, True),
        ("qualified", "open", False, True),
        ("demo_scheduled", "open", False, True),
        ("demo_done", "open", False, True),
        ("offer_sent", "open", False, True),
        ("negotiating", "open", False, True),
        ("converted", "won", True, True),
        ("lost", "lost", True, True),
    ]
    reasons = list(LostReason.objects.values_list("slug", flat=True))  # guard: unscoped-ok: test
    assert reasons == ["not_interested", "price", "chose_other_provider", "no_response", "not_a_fit", "timing", "other"]
    sources = list(Source.objects.values_list("slug", flat=True))  # guard: unscoped-ok: test
    assert sources == ["referral", "facebook", "instagram", "whatsapp", "website", "event", "outreach", "other"]


def test_the_five_permissions_and_their_scopes():
    keys = {entry["key"] for entry in permission_catalog.PERMISSIONS}
    lists = {"crm.archive", "crm.delete", "crm.restore", "crm.view_deleted", "crm.view_rotated"}  # PR C-A
    lists_all = {"crm.purge", "crm.duplicates", "crm.rotation_settings"}
    assert keys == {"crm.view", "crm.manage", "crm.assign", "crm.erase", "pipeline.configure", *lists, *lists_all}
    assert all(catalog.get(key).scopes == ("all", "own") for key in lists)
    assert all(catalog.get(key).scopes == ("all",) for key in lists_all)
    assert catalog.get("crm.view").scopes == ("all", "own")
    assert catalog.get("crm.manage").scopes == ("all", "own")
    for key in ("crm.assign", "crm.erase", "pipeline.configure"):
        assert catalog.get(key).scopes == ("all",)
    assert not any(catalog.get(key).dangerous for key in keys)
    assert catalog.get("crm.erase").reserved
    assert not catalog.get("pipeline.configure").reserved  # built by PR C7


def test_a_prospects_string_form_is_its_id_never_its_name():
    owner = staff("seller@example.test", SALES)
    prospect = make_prospect(owner, name="Prospect Private")
    assert str(prospect) == str(prospect.pk)
