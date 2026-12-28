"""A prospect's contacts (docs/design/crm.md §2.6, §9.1, §9.2): normalisation, encryption under DATA_KEK, keyed
digests, the duplicate check (existence only, throttled), the POST lookup, the reveal (audited, throttled), and no
contact data in lists, the audit log, logs or URLs."""

from __future__ import annotations

import base64
import json
import logging
import secrets

import pytest
from django.core.cache import cache

from audit.models import AuditEvent
from crm import contacts
from crm.models import Prospect
from vault import services as vault

from .conftest import LEAD, SALES, error_of, fresh, make_prospect, phone, sign_in, staff

pytestmark = pytest.mark.django_db


def _events(action: str, outcome: str = "success"):
    return list(AuditEvent.objects.filter(action=action, outcome=outcome).order_by("seq"))


# --- normalisation ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("010 0000 0001", "+201000000001"),
        ("01000000001", "+201000000001"),
        ("1000000001", "+201000000001"),
        ("+20 100-000-0001", "+201000000001"),
        ("0020 100 000 0001", "+201000000001"),
        ("(+20) 100.000.0001", "+201000000001"),
        ("\u0660\u0661\u0660\u0660\u0660\u0660\u0660\u0660\u0660\u0660\u0661", "+201000000001"),
        ("+44 20 0000 0000", "+442000000000"),
    ],
)
def test_phone_numbers_are_normalised_to_e164_with_egypt_by_default(typed, stored):
    assert contacts.normalize_phone(typed) == stored


@pytest.mark.parametrize("typed", ["abc", "+0 100 000 0001", "+20 1", "+2010000000000000", "010-abc-0001", "++20100"])
def test_a_phone_number_that_is_not_one_is_refused(typed):
    with pytest.raises(contacts.InvalidContact) as refused:
        contacts.normalize_phone(typed)
    assert typed not in str(refused.value)


def test_emails_are_trimmed_and_lower_cased_and_checked():
    assert contacts.normalize_email("  Someone@Example.TEST ") == "someone@example.test"
    assert contacts.normalize_email("") == ""
    for bad in ("nobody", "a@", "a" * 250 + "@example.test"):
        with pytest.raises(contacts.InvalidContact):
            contacts.normalize_email(bad)


# --- encryption and digests -------------------------------------------------------------------------------------------


def test_contacts_round_trip_through_encryption_and_the_row_holds_no_plaintext(clock):
    owner = staff("seller@example.test", SALES)
    prospect = make_prospect(owner, phone=phone(1), whatsapp=phone(2), email="someone@example.test")
    row = fresh(prospect)
    assert contacts.unseal(row, "phone") == phone(1)
    assert contacts.unseal(row, "whatsapp") == phone(2)
    assert contacts.unseal(row, "email") == "someone@example.test"
    for field, plain in (("phone", phone(1)), ("whatsapp", phone(2)), ("email", "someone@example.test")):
        stored = bytes(getattr(row, f"{field}_ciphertext"))
        assert plain.encode() not in stored
        assert plain not in getattr(row, f"{field}_digest")
        assert getattr(row, f"{field}_key_version") == vault.current_key_id()
    assert contacts.unseal(make_prospect(owner), "phone") is None


def test_the_aad_binds_each_ciphertext_to_its_row_and_field(clock):
    owner = staff("seller@example.test", SALES)
    a = fresh(make_prospect(owner, phone=phone(1)))
    b = fresh(make_prospect(owner))
    sealed = vault.EncryptedValue(a.phone_key_version, bytes(a.phone_nonce), bytes(a.phone_ciphertext), "")
    assert vault.decrypt(sealed, table="crm_prospect", row_id=str(a.pk), field="phone") == phone(1).encode()
    with pytest.raises(vault.DecryptionError):
        vault.decrypt(sealed, table="crm_prospect", row_id=str(b.pk), field="phone")  # moved to another prospect
    with pytest.raises(vault.DecryptionError):
        vault.decrypt(sealed, table="crm_prospect", row_id=str(a.pk), field="whatsapp")  # moved to another field
    Prospect.objects.filter(pk=b.pk).update(  # guard: unscoped-ok: test
        phone_key_version=a.phone_key_version,
        phone_nonce=a.phone_nonce,
        phone_ciphertext=a.phone_ciphertext,
        phone_digest=a.phone_digest,
    )
    with pytest.raises(vault.DecryptionError):
        contacts.unseal(fresh(b), "phone")


def test_the_digest_is_the_same_for_phone_and_whatsapp_and_differs_for_email(clock):
    owner = staff("seller@example.test", SALES)
    a = fresh(make_prospect(owner, phone=phone(5)))
    b = fresh(make_prospect(owner, whatsapp=phone(5)))
    # guard: not-a-secret: the test asserts which keyed digests are equal (the shared phone/WhatsApp purpose)
    assert a.phone_digest == b.whatsapp_digest
    # guard: not-a-secret: the test asserts which keyed digests are equal (the shared phone/WhatsApp purpose)
    assert contacts.digest("phone", phone(5)) == contacts.digest("whatsapp", phone(5))
    # guard: not-a-secret: the test asserts which keyed digests are equal (the shared phone/WhatsApp purpose)
    assert contacts.digest("email", phone(5)) != contacts.digest("phone", phone(5))
    # guard: not-a-secret: the test asserts which keyed digests are equal (the shared phone/WhatsApp purpose)
    assert a.phone_digest != fresh(make_prospect(owner, phone=phone(6))).phone_digest


def test_a_lookup_still_finds_rows_written_before_a_data_kek_rotation(clock, settings):
    lead = sign_in(clock, "lead@example.test", LEAD)
    old = make_prospect(lead.user, phone=phone(7))
    settings.DATA_KEK_RETIRED = f"{settings.DATA_KEK_ID}:{settings.DATA_KEK}"
    settings.DATA_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.DATA_KEK_ID = settings.DATA_KEK_ID + 1
    found = lead.send("post", "/api/crm/prospects/lookup/", {"phone": phone(7)}).json()["results"]
    assert [row["id"] for row in found] == [str(old.pk)]
    duplicate = lead.send("post", "/api/crm/prospects/", {"name": "Prospect B", "whatsapp": phone(7)})
    assert error_of(duplicate) == "duplicate_contact"
    assert contacts.unseal(fresh(old), "phone") == phone(7)  # the retired key still decrypts


# --- the duplicate check ----------------------------------------------------------------------------------------------


def test_the_duplicate_check_looks_across_every_prospect_and_says_only_that_one_exists(clock):
    hidden_owner = staff("other@example.test", SALES)
    hidden = make_prospect(hidden_owner, name="Prospect Hidden", whatsapp=phone(8), email="hidden@example.test")
    sales = sign_in(clock, "sales@example.test", SALES)
    for body in ({"phone": "0100 000 0008"}, {"whatsapp": phone(8)}, {"email": "Hidden@Example.test"}):
        response = sales.send("post", "/api/crm/prospects/", {"name": "Prospect New", **body})
        assert (response.status_code, error_of(response)) == (409, "duplicate_contact"), body
        text = response.content.decode()
        for leak in (str(hidden.pk), "Hidden", str(hidden_owner.pk), hidden_owner.email):
            assert leak not in text
    assert Prospect.objects.count() == 1  # guard: unscoped-ok: test


def test_an_edit_that_sets_a_taken_contact_is_refused_but_keeping_its_own_is_not(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    make_prospect(staff("other@example.test", SALES), phone=phone(9))
    mine = make_prospect(sales.user, phone=phone(10))
    taken = sales.send("patch", f"/api/crm/prospects/{mine.pk}/", {"version": 1, "whatsapp": phone(9)})
    assert (taken.status_code, error_of(taken)) == (409, "duplicate_contact")
    own = sales.send(
        "patch", f"/api/crm/prospects/{mine.pk}/", {"version": 1, "phone": phone(10), "whatsapp": phone(10)}
    )
    assert own.status_code == 200, own.content
    # guard: not-a-secret: the test asserts which keyed digests are equal (the shared phone/WhatsApp purpose)
    assert fresh(mine).phone_digest == fresh(mine).whatsapp_digest


def test_the_duplicate_check_is_throttled_like_a_reveal_and_the_refusal_is_recorded(clock, low_contact_budget):
    sales = sign_in(clock, "sales@example.test", SALES)
    for n in range(2):
        assert (
            sales.send("post", "/api/crm/prospects/", {"name": "Prospect", "phone": phone(20 + n)}).status_code == 201
        )
    response = sales.send("post", "/api/crm/prospects/", {"name": "Prospect", "phone": phone(30)})
    assert (response.status_code, error_of(response)) == (429, "throttled")
    assert 0 < response.json()["retry_after"] <= 3600 and response["Retry-After"]
    (refused,) = _events("crm.prospect_created", "refused")
    assert refused.details == {"refusal": "throttled"}
    assert sales.send("post", "/api/crm/prospects/", {"name": "Prospect, no contact"}).status_code == 201
    mine = make_prospect(sales.user)
    edit = sales.send("patch", f"/api/crm/prospects/{mine.pk}/", {"version": 1, "email": "new@example.test"})
    assert (edit.status_code, error_of(edit)) == (429, "throttled")
    assert _events("crm.prospect_updated", "refused")[0].details == {"refusal": "throttled"}
    assert sales.send("patch", f"/api/crm/prospects/{mine.pk}/", {"version": 1, "notes": "x"}).status_code == 200


def test_reveal_and_lookup_share_one_budget_and_saving_a_lead_has_its_own(clock, low_contact_budget):
    sales = sign_in(clock, "sales@example.test", SALES)
    mine = make_prospect(sales.user, phone=phone(40))
    assert sales.send("post", f"/api/crm/prospects/{mine.pk}/reveal/", {"field": "phone"}).status_code == 200
    assert sales.send("post", "/api/crm/prospects/lookup/", {"phone": phone(40)}).status_code == 200
    assert sales.send("post", "/api/crm/prospects/lookup/", {"phone": phone(40)}).status_code == 429
    for n in range(2):
        body = {"name": "Prospect", "phone": phone(41 + n)}
        assert sales.send("post", "/api/crm/prospects/", body).status_code == 201


def test_ten_leads_with_three_contacts_each_are_saved_and_each_save_counts_once(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    for n in range(10):
        body = {"name": f"Prospect {n}", "phone": phone(100 + n), "whatsapp": phone(200 + n)}
        body["email"] = f"lead{n}@example.test"
        response = sales.send("post", "/api/crm/prospects/", body)
        assert response.status_code == 201, response.content
    spent = cache.get(f"throttle_crm_contact_dupcheck_{sales.user.pk}")
    assert len(spent) == 10 and cache.get(f"throttle_crm_contact_reveal_{sales.user.pk}") is None


def test_a_burst_of_reveals_is_still_refused_and_recorded(clock):
    """The rate as it ships: copying contacts one by one stops at 120 in an hour."""
    sales = sign_in(clock, "sales@example.test", SALES)
    mine = make_prospect(sales.user, phone=phone(43))
    path = f"/api/crm/prospects/{mine.pk}/reveal/"
    answers = [sales.send("post", path, {"field": "phone"}).status_code for _ in range(122)]
    assert answers == [200] * 120 + [429] * 2
    assert len(_events("crm.contact_revealed", "refused")) == 2


def test_the_budget_is_per_user(clock, low_contact_budget):
    first = sign_in(clock, "first@example.test", SALES)
    second = sign_in(clock, "second@example.test", SALES)
    for n in range(2):
        first.send("post", "/api/crm/prospects/lookup/", {"phone": phone(50 + n)})
    assert first.send("post", "/api/crm/prospects/lookup/", {"phone": phone(52)}).status_code == 429
    assert second.send("post", "/api/crm/prospects/lookup/", {"phone": phone(52)}).status_code == 200


# --- the lookup -------------------------------------------------------------------------------------------------------


def test_the_lookup_matches_phone_in_both_fields_and_email_exactly(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    a = make_prospect(lead.user, phone=phone(60), email="a@example.test")
    b = make_prospect(lead.user, whatsapp=phone(60))

    def ids(body) -> set[str]:
        response = lead.send("post", "/api/crm/prospects/lookup/", body)
        assert response.status_code == 200, response.content
        assert response["Cache-Control"] == "no-store"
        results = response.json()["results"]
        assert all(not {"phone", "whatsapp", "email", "contacts"} & set(row) for row in results)
        return {row["id"] for row in results}

    assert ids({"phone": "0100 000 0060"}) == {str(a.pk), str(b.pk)}
    assert ids({"email": "A@example.test"}) == {str(a.pk)}
    assert ids({"phone": "0100 000 0061"}) == set()
    assert lead.send("post", "/api/crm/prospects/lookup/", {"email": "a@example"}).status_code == 400
    assert lead.send("post", "/api/crm/prospects/lookup/", {}).status_code == 400
    both = {"phone": phone(60), "email": "a@example.test"}
    assert lead.send("post", "/api/crm/prospects/lookup/", both).status_code == 400


def test_the_lookup_takes_no_query_string(clock):
    lead = sign_in(clock, "lead@example.test", LEAD)
    make_prospect(lead.user, phone=phone(62))
    assert lead.get(f"/api/crm/prospects/lookup/?phone={phone(62)}").status_code == 405
    listed = lead.get(f"/api/crm/prospects/?search={phone(62)}").json()
    assert listed["results"] == []  # the list's search reads names only, never a contact


# --- the reveal -------------------------------------------------------------------------------------------------------


def test_a_reveal_returns_one_contact_is_recorded_with_the_field_only_and_is_never_cached(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user, phone=phone(70), email="seventy@example.test")
    response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "email"})
    assert response.status_code == 200
    assert response.json() == {"field": "email", "value": "seventy@example.test"}
    assert response["Cache-Control"] == "no-store"
    (event,) = _events("crm.contact_revealed")
    assert (event.target_type, event.target_id, event.details) == ("prospect", str(prospect.pk), {"field": "email"})
    assert event.actor_id == sales.user.pk


def test_a_reveal_is_throttled_and_the_refusal_is_recorded(clock, low_contact_budget):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user, phone=phone(71))
    for _ in range(2):
        assert sales.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "phone"}).status_code == 200
    response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "phone"})
    assert (response.status_code, error_of(response)) == (429, "throttled")
    assert phone(71) not in response.content.decode()
    assert len(_events("crm.contact_revealed")) == 2
    (refused,) = _events("crm.contact_revealed", "refused")
    assert (refused.target_id, refused.details) == (str(prospect.pk), {"field": "phone", "refusal": "throttled"})


def test_a_reveal_needs_crm_manage_covering_the_prospect(clock):
    other = staff("other@example.test", SALES)
    theirs = make_prospect(other, phone=phone(72))
    viewer = sign_in(clock, "viewer@example.test", {"crm.view": "all"})
    assert viewer.send("post", f"/api/crm/prospects/{theirs.pk}/reveal/", {"field": "phone"}).status_code == 403
    mixed = sign_in(clock, "mixed@example.test", {"crm.view": "all", "crm.manage": "own"})
    refused = mixed.send("post", f"/api/crm/prospects/{theirs.pk}/reveal/", {"field": "phone"})
    assert (refused.status_code, error_of(refused)) == (403, "permission_denied")
    assert phone(72) not in refused.content.decode()
    assert _events("crm.contact_revealed", "refused")[0].details == {"refusal": "permission_denied"}
    own = sign_in(clock, "own@example.test", SALES)
    assert own.send("post", f"/api/crm/prospects/{theirs.pk}/reveal/", {"field": "phone"}).status_code == 404
    assert _events("crm.contact_revealed") == []


def test_a_reveal_of_a_contact_that_is_not_set_reveals_nothing(clock):
    sales = sign_in(clock, "sales@example.test", SALES)
    prospect = make_prospect(sales.user)
    response = sales.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "whatsapp"})
    assert (response.status_code, error_of(response)) == (404, "contact_not_set")
    assert sales.send("post", f"/api/crm/prospects/{prospect.pk}/reveal/", {"field": "name"}).status_code == 400
    assert _events("crm.contact_revealed") == []


# --- no contact data in lists, the audit log, logs or URLs ------------------------------------------------------------


def test_a_whole_journey_leaves_no_contact_data_in_lists_audit_logs_or_urls(clock, caplog):
    caplog.set_level(logging.DEBUG)
    lead = sign_in(clock, "lead@example.test", LEAD)
    seller = staff("seller@example.test", SALES)
    national, email, whatsapp = "0100 000 0090", "ninety.person@example.test", phone(91)
    stored_phone = contacts.normalize_phone(national)
    secrets_to_find = [stored_phone, stored_phone[3:], "000 0090", email, "ninety.person", whatsapp, whatsapp[3:]]
    answers, paths = [], []

    def call(method: str, path: str, body=None):
        response = lead.get(path) if method == "get" else lead.send(method, path, body)
        paths.append(path)
        if not path.endswith("/reveal/"):
            answers.append(response.content.decode())
        return response

    created = call("post", "/api/crm/prospects/", {"name": "Prospect Ninety", "phone": national, "email": email})
    pk = created.json()["id"]
    call("patch", f"/api/crm/prospects/{pk}/", {"version": 1, "whatsapp": whatsapp, "notes": "Call after six"})
    call("post", f"/api/crm/prospects/{pk}/stage/", {"version": 2, "stage": "contacted"})
    call("post", f"/api/crm/prospects/{pk}/assign/", {"version": 3, "assignee": str(seller.pk)})
    call("post", f"/api/crm/prospects/{pk}/reveal/", {"field": "phone"})
    call("post", f"/api/crm/prospects/{pk}/reveal/", {"field": "email"})
    call("post", "/api/crm/prospects/lookup/", {"phone": national})
    call("post", "/api/crm/prospects/", {"name": "Prospect Twin", "email": email})  # the duplicate check
    call("post", f"/api/crm/prospects/{pk}/lost/", {"version": 4, "reason": "price"})
    call("get", "/api/crm/prospects/?include_closed=true")
    detail = call("get", f"/api/crm/prospects/{pk}/").json()
    assert detail["contacts"] == {"phone": "•••• 90", "whatsapp": "•••• 91", "email": "n•••@•••"}

    audit_text = json.dumps(
        list(AuditEvent.objects.values("action", "details", "target_id", "actor_label")), default=str
    )
    assert "crm.contact_revealed" in audit_text
    logs = caplog.text
    for value in secrets_to_find:
        for where, text in (("answers", "\n".join(answers)), ("audit", audit_text), ("logs", logs)):
            assert value not in text, (value, where)
        assert all(value not in path for path in paths), value
