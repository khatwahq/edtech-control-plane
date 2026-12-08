"""A client's support WhatsApp group link: only https://chat.whatsapp.com/<invite code>, validated on the server, set or
cleared with clients.manage on the client's version, audited as "set" or "cleared" without the link (it is a join
credential), read by every client reader on the client's detail, and sent nowhere."""

from __future__ import annotations

import logging

import pytest

from audit.models import AuditEvent
from fleet.models import Client
from tests.rbac.conftest import sign_in

from .conftest import make_client, version_of

pytestmark = pytest.mark.django_db
LINK = "https://chat.whatsapp.com/DemoInviteCode0000000"
OTHER = "https://chat.whatsapp.com/OtherInviteCode000000"
CODE = "DemoInviteCode0000000"


def link_of(client) -> str | None:
    # guard: unscoped-ok: test
    return Client.objects.filter(pk=client.pk).values_list("support_whatsapp_url", flat=True).get()


def stored_audit() -> str:
    # guard: unscoped-ok: test
    return str(list(AuditEvent.objects.values_list("details", "target_id", "actor_label", "target_type", "action")))


def updates(client) -> list[AuditEvent]:
    # guard: unscoped-ok: test
    return list(AuditEvent.objects.filter(action="clients.updated", target_id=str(client.pk)).order_by("seq"))


# --- validation ------------------------------------------------------------------------------------------------------


def test_a_link_is_set_trimmed_and_read_back(manager):
    client = make_client()
    response = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": f"{LINK}  "})
    assert response.status_code == 200, response.content
    assert response.json()["support_whatsapp_url"] == LINK
    assert link_of(client) == LINK and version_of(client) == 2


@pytest.mark.parametrize(
    "bad",
    [
        f"http://chat.whatsapp.com/{CODE}",  # not https
        f"HTTPS://chat.whatsapp.com/{CODE}",  # the scheme exactly
        f"https://wa.me/{CODE}",  # another host
        f"https://chat.whatsapp.com.evil.com/{CODE}",
        f"https://evilchat.whatsapp.com/{CODE}",
        f"https://www.whatsapp.com/{CODE}",
        f"https://CHAT.WHATSAPP.COM/{CODE}",  # the host exactly
        f"https://user@chat.whatsapp.com/{CODE}",  # userinfo
        f"https://user:pw@chat.whatsapp.com/{CODE}",
        f"https://chat.whatsapp.com:443/{CODE}",  # a port
        f"https://chat.whatsapp.com/{CODE}?ref=x",  # a query
        f"https://chat.whatsapp.com/{CODE}?",
        f"https://chat.whatsapp.com/{CODE}#top",  # a fragment
        f"https://chat.whatsapp.com/{CODE}/",  # extra path
        f"https://chat.whatsapp.com/{CODE}/more",
        f"https://chat.whatsapp.com/invite/{CODE}",
        "https://chat.whatsapp.com/",  # no code
        "https://chat.whatsapp.com/Short0000",  # a code too short
        "https://chat.whatsapp.com/" + "A" * 25,  # a code too long
        "https://chat.whatsapp.com/Demo-Invite_Code000000",  # not letters and digits
        "https://chat.whatsapp.com/DemoInvite\x07Code000000",  # control characters
        "https://chat.whatsapp.com/DemoInvite\nCode0000000",
        "https://chat.whatsapp.com/DemoInvite\tCode0000000",
        "https://chat.whatsapp.com/DemoInvite\x00Code000000",
        f"https://chat.whatsapp.com/{CODE}​",  # an invisible character
        "https://chat.whatsapp.com/" + "A" * 60,  # too long for the field
        f"chat.whatsapp.com/{CODE}",  # no scheme
        f"javascript:alert(1)//chat.whatsapp.com/{CODE}",
    ],
)
def test_every_other_link_is_refused_without_repeating_it(manager, bad, caplog):
    client = make_client(support_whatsapp_url=OTHER)
    with caplog.at_level(logging.DEBUG):
        response = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": bad})
    assert response.status_code == 400, repr(bad)
    body = response.json()
    assert body["code"] == "invalid" and list(body["fields"]) == ["support_whatsapp_url"]
    text = response.content.decode()
    assert CODE not in text and (bad.strip() not in text or bad == "https://chat.whatsapp.com/")  # the hint names it
    assert link_of(client) == OTHER and version_of(client) == 1  # nothing changed
    assert CODE not in caplog.text and "OtherInviteCode" not in caplog.text
    assert "OtherInviteCode" not in stored_audit()


def test_a_new_client_takes_a_link_and_an_empty_one_is_none(manager):
    created = manager.send(
        "post", "/api/clients/", {"name": "Client L", "slug": "client-l", "support_whatsapp_url": LINK}
    )
    assert created.status_code == 201, created.content
    client = Client.objects.get(slug="client-l")  # guard: unscoped-ok: test
    assert link_of(client) == LINK
    refused = manager.send(
        "post", "/api/clients/", {"name": "Client M", "slug": "client-m", "support_whatsapp_url": "https://wa.me/x"}
    )
    assert refused.status_code == 400 and list(refused.json()["fields"]) == ["support_whatsapp_url"]
    for slug, empty in (("client-n", ""), ("client-o", "   "), ("client-p", None)):
        response = manager.send("post", "/api/clients/", {"name": slug, "slug": slug, "support_whatsapp_url": empty})
        assert response.status_code == 201, (empty, response.content)
        assert link_of(Client.objects.get(slug=slug)) is None  # guard: unscoped-ok: test
    created_events = AuditEvent.objects.filter(action="clients.created").order_by("seq")  # guard: unscoped-ok: test
    details = [event.details for event in created_events]
    assert details[0] == {"fields": ["name", "slug", "support_whatsapp_url"], "support_whatsapp": "set"}
    assert details[1:] == [{"fields": ["name", "slug"]}] * 3  # an empty link is no field set
    assert CODE not in stored_audit()


# --- write: permission, version, clearing ----------------------------------------------------------------------------


def test_clearing_with_empty_or_null_stores_null(manager):
    client = make_client(support_whatsapp_url=LINK)
    cleared = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": ""})
    assert cleared.status_code == 200 and cleared.json()["support_whatsapp_url"] is None
    assert link_of(client) is None
    again = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 2, "support_whatsapp_url": None})
    assert again.status_code == 200 and version_of(client) == 2  # already none: no change, no new version
    assert [event.details for event in updates(client)] == [
        {"fields": ["support_whatsapp_url"], "support_whatsapp": "cleared"}
    ]


def test_only_clients_manage_sets_it(clock):
    client = make_client()
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    response = reader.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": LINK})
    assert response.status_code == 403
    assert link_of(client) is None and version_of(client) == 1
    servers = sign_in(clock, "servers@example.test", {"servers.manage": "all"})
    response = servers.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": LINK})
    assert response.status_code == 403 and link_of(client) is None
    assert CODE not in stored_audit()


def test_a_stale_version_is_refused_and_nothing_is_saved(manager):
    client = make_client()
    assert manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "notes": "a"}).status_code == 200
    stale = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "support_whatsapp_url": LINK})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert link_of(client) is None and version_of(client) == 2
    missing = manager.send("patch", f"/api/clients/{client.pk}/", {"support_whatsapp_url": LINK})
    assert missing.status_code == 428 and link_of(client) is None
    refused = AuditEvent.objects.filter(action="clients.updated", outcome="refused")  # guard: unscoped-ok: test
    assert [event.details for event in refused] == [{"refusal": "stale_version"}]


# --- audit -----------------------------------------------------------------------------------------------------------


def test_the_audit_says_set_or_cleared_and_never_holds_the_link(manager, caplog):
    client = make_client()
    path = f"/api/clients/{client.pk}/"
    with caplog.at_level(logging.DEBUG):
        assert manager.send("patch", path, {"version": 1, "support_whatsapp_url": LINK}).status_code == 200
        assert manager.send("patch", path, {"version": 2, "support_whatsapp_url": OTHER}).status_code == 200
        assert manager.send("patch", path, {"version": 3, "support_whatsapp_url": OTHER}).status_code == 200  # same
        assert manager.send("patch", path, {"version": 3, "notes": "n"}).status_code == 200
        assert manager.send("patch", path, {"version": 4, "support_whatsapp_url": ""}).status_code == 200
    assert [event.details for event in updates(client)] == [
        {"fields": ["support_whatsapp_url"], "support_whatsapp": "set"},
        {"fields": ["support_whatsapp_url"], "support_whatsapp": "set"},
        {"fields": ["notes"]},
        {"fields": ["support_whatsapp_url"], "support_whatsapp": "cleared"},
    ]
    stored = stored_audit()
    for value in (LINK, OTHER, CODE, "OtherInviteCode", "chat.whatsapp.com"):
        assert value not in stored, value
        assert value not in caplog.text, value


# --- read ------------------------------------------------------------------------------------------------------------


def test_every_client_reader_sees_it_on_the_detail_only(clock):
    with_link = make_client(support_whatsapp_url=LINK)
    without = make_client()
    for email, perms in (
        ("viewer@example.test", {"clients.view": "all"}),
        ("editor@example.test", {"clients.manage": "all"}),
    ):
        reader = sign_in(clock, email, perms)
        assert reader.send("get", f"/api/clients/{with_link.pk}/").json()["support_whatsapp_url"] == LINK
        assert reader.send("get", f"/api/clients/{without.pk}/").json()["support_whatsapp_url"] is None
        listed = reader.send("get", "/api/clients/").json()["results"]
        assert listed and all("support_whatsapp_url" not in row for row in listed)  # the list does not carry it
        assert CODE not in reader.send("get", "/api/clients/choices/").content.decode()
    nobody = sign_in(clock, "servers.only@example.test", {"servers.view": "all"})
    assert nobody.send("get", f"/api/clients/{with_link.pk}/").status_code == 403


def test_an_empty_string_cannot_be_stored():
    from django.db import IntegrityError, transaction

    client = make_client()
    with pytest.raises(IntegrityError), transaction.atomic():
        Client.objects.filter(pk=client.pk).update(support_whatsapp_url="")  # guard: unscoped-ok: test
