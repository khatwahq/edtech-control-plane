"""The setup of a client's domain (decision 50), against the fake Cloudflare: no test reaches the network."""

from __future__ import annotations

from datetime import timedelta

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from django.test import Client as DjangoClient
from django.utils import timezone

from accounts.exceptions import SessionEnded
from accounts.models import StaffUser, UserSession
from audit.models import AuditEvent
from cloudflare import dns, gate, services, tasks
from cloudflare.models import DomainRecord, DomainSetup
from core.security import constant_time_equals
from fleet.models import Server
from rbac import catalog
from rbac.exceptions import Forbidden
from tests.fleet.conftest import make_server
from tests.rbac.conftest import as_request, sign_in

from .conftest import ADDRESS, DOMAIN, report

pytestmark = pytest.mark.django_db

HOSTS = [DOMAIN, f"www.{DOMAIN}", f"dashboard.{DOMAIN}", f"api.{DOMAIN}"]


def records(site):
    zone = site.cf.zones[DOMAIN]["id"]
    return {r["name"]: (r["type"], r["content"], r["proxied"]) for r in site.cf.dns[zone]}


def confirm_real_ip(site):
    """By an Owner, the only one who may."""
    owner = sign_in(site.clock, "owner@example.test", owner=True)
    owner.step_up(site.clock, services.PURPOSE)
    response = owner.send("post", f"{site.url}real-ip/", {"server": str(site.server.pk), "label": site.server.label})
    assert response.status_code == 200, response.content


def ready_to_proxy(site):
    site.do("zone")
    site.do("records")
    site.cf.activate(DOMAIN)
    site.do("check")
    confirm_real_ip(site)


# --- zone ------------------------------------------------------------------------------------------------------------


def test_zone_is_added_once_and_shows_the_nameservers_with_instructions(site):
    state = site.do("zone")
    assert state["zone"]["name_servers"] == ["ada.ns.example.test", "bob.ns.example.test"]
    assert state["zone"]["created_by_panel"] and state["zone"]["status"] == "pending"
    assert any("ada.ns.example.test, bob.ns.example.test" in line for line in state["instructions"])
    again = site.do("zone")
    assert again["zone"]["created_by_panel"]
    assert [w[0] for w in site.cf.writes] == ["create_zone"]


def test_an_existing_zone_is_used_and_not_counted_as_ours(site):
    site.cf.add_zone(DOMAIN)
    state = site.do("zone")
    assert state["zone"]["added"] and not state["zone"]["created_by_panel"]
    assert site.cf.writes == []


def test_the_tick_polls_until_the_zone_is_active(site):
    site.do("zone")
    services.tick(site.cf)
    assert site.state()["zone"]["status"] == "pending"
    site.cf.activate(DOMAIN)
    services.tick(site.cf)
    state = site.state()
    assert state["zone"]["status"] == "active" and state["instructions"] == []


def test_the_tick_ends_a_stuck_step_and_resends_a_lost_one(site):
    site.post("zone")
    row = DomainSetup.objects.all()
    row.update(action_at=timezone.now() - timedelta(minutes=3))
    services.tick(site.cf)
    assert len(site.sent) == 2
    row.update(action_state="running", action_at=timezone.now() - timedelta(minutes=11))
    services.tick(site.cf)
    assert (site.state()["step_state"], site.state()["error"]) == ("failed", "timeout")


def test_a_failure_is_a_fixed_code_and_the_step_can_be_run_again(site):
    site.cf.fail["create_zone"] = "unauthorized"
    state = site.do("zone")
    assert (state["step_state"], state["error"], state["error_numbers"]) == ("failed", "unauthorized", [1000])
    assert AuditEvent.objects.filter(action="domain.failed").exists()
    site.cf.fail.clear()
    assert site.do("zone")["zone"]["added"]


def test_a_second_delivery_of_the_same_message_does_nothing(site):
    site.do("zone")
    writes = list(site.cf.writes)
    services.run(site.sent[-1], site.cf)
    assert site.cf.writes == writes


def test_one_step_at_a_time(site):
    assert site.post("zone").status_code == 202
    response = site.post("zone")
    assert (response.status_code, response.json()["code"]) == (409, "busy")


def test_the_task_ends_before_its_step_counts_as_stuck():
    task = tasks.run
    assert 0 < task.soft_time_limit < task.time_limit < services.STUCK.total_seconds()


def test_the_soft_time_limit_is_a_recorded_failure(site, monkeypatch):
    def slow(*args):
        raise SoftTimeLimitExceeded

    monkeypatch.setattr(site.cf, "find_zone", slow)
    state = site.do("zone")
    assert (state["step_state"], state["error"]) == ("failed", "timeout")


@pytest.mark.parametrize("action", ["zone", "check"])
def test_a_request_checks_the_actor_and_the_session_again_under_the_lock(site, action):
    site.do("zone")
    user = StaffUser.objects.get(email="manager@example.test")
    request = as_request(user)
    session = request.staff_session
    sent = list(site.sent)

    def ask():
        services.request_action(user, session, site.client, action, {}, request=request)

    UserSession.objects.filter(pk=session.pk).update(revoked_at=timezone.now())
    with pytest.raises(SessionEnded):
        ask()
    StaffUser.objects.filter(pk=user.pk).update(is_active=False)
    with pytest.raises(Forbidden) as refused:
        ask()
    assert refused.value.code in {"actor_inactive"}
    assert site.sent == sent and DomainSetup.objects.get().action_state == "done"


def test_a_request_without_the_permission_after_the_lock_is_refused(site):
    user = sign_in(site.clock, "other@example.test", {"clients.view": "all"}).user
    with pytest.raises(Forbidden):
        services.request_action(user, None, site.client, "zone", {})
    with pytest.raises(Forbidden):
        services.confirm_real_ip(user, None, site.client, site.server.pk, site.server.label)
    assert not DomainSetup.objects.exists()


# --- records ---------------------------------------------------------------------------------------------------------


def test_records_are_created_dns_only_and_a_rerun_writes_nothing(site):
    site.do("zone")
    state = site.do("records")
    assert records(site) == {
        DOMAIN: ("A", ADDRESS, False),
        f"www.{DOMAIN}": ("CNAME", DOMAIN, False),
        f"dashboard.{DOMAIN}": ("A", ADDRESS, False),
        f"api.{DOMAIN}": ("A", ADDRESS, False),
    }
    assert {r["name"] for r in state["records"]} == set(HOSTS)
    count = len(site.cf.writes)
    assert site.do("records")["error"] == ""
    assert len(site.cf.writes) == count


def test_a_record_the_panel_did_not_create_needs_a_confirmation_naming_it(site):
    site.cf.add_zone(DOMAIN)
    old = site.cf.add_record(DOMAIN, "A", DOMAIN, "203.0.113.99")
    site.cf.add_record(DOMAIN, "MX", DOMAIN, "mail.example.test")
    site.do("zone")
    state = site.do("records")
    assert state["error"] == "needs_confirmation"
    assert old["content"] == "203.0.113.99"
    item = next(i for i in state["plan"] if i["name"] == DOMAIN)
    assert item["action"] == dns.CONFIRM and item["current"][0]["content"] == "203.0.113.99"

    assert site.do("records", confirm=["0" * 24])["error"] == "needs_confirmation"
    assert records(site)[f"api.{DOMAIN}"] == ("A", ADDRESS, False)

    state = site.do("records", confirm=[item["ref"]])
    assert state["error"] == ""
    assert next(r for r in site.cf.dns[site.cf.zones[DOMAIN]["id"]] if r["id"] == old["id"])["content"] == ADDRESS
    assert not DomainRecord.objects.get(record_id=old["id"]).created_by_panel
    assert [r for r in site.cf.dns[site.cf.zones[DOMAIN]["id"]] if r["type"] == "MX"]  # left alone


def test_a_confirmation_does_not_apply_after_the_record_changed(site):
    site.cf.add_zone(DOMAIN)
    old = site.cf.add_record(DOMAIN, "A", DOMAIN, "203.0.113.99")
    site.do("zone")
    item = next(i for i in site.do("records")["plan"] if i["name"] == DOMAIN)
    old["content"] = "203.0.113.98"
    assert site.do("records", confirm=[item["ref"]])["error"] == "needs_confirmation"
    assert old["content"] == "203.0.113.98"


def test_where_only_a_delete_would_help_nothing_is_written_to_that_name(site):
    site.cf.add_zone(DOMAIN)
    site.cf.add_record(DOMAIN, "A", DOMAIN, ADDRESS)
    site.cf.add_record(DOMAIN, "AAAA", DOMAIN, "2001:db8::1")
    site.do("zone")
    state = site.do("records")
    item = next(i for i in state["plan"] if i["name"] == DOMAIN)
    assert (item["action"], state["error"]) == (dns.MANUAL, "needs_confirmation")
    assert not [w for w in site.cf.writes if w[1] == DOMAIN]


def test_our_own_record_follows_the_server_but_not_if_someone_else_changed_it(site):
    site.do("zone")
    site.do("records")
    other = make_server(client=site.client, address="203.0.113.20", status=Server.Status.READY)
    site.do("records", server=str(other.pk))
    assert records(site)[DOMAIN] == ("A", "203.0.113.20", False)
    site.cf.dns[site.cf.zones[DOMAIN]["id"]][0]["content"] = "203.0.113.77"
    assert site.do("records", server=str(other.pk))["error"] == "needs_confirmation"


def test_a_record_whose_row_was_lost_is_known_by_its_comment(site):
    site.do("zone")
    site.do("records")
    DomainRecord.objects.all().delete()
    other = make_server(client=site.client, address="203.0.113.20", status=Server.Status.READY)
    item = next(i for i in site.do("records", server=str(other.pk))["plan"] if i["name"] == DOMAIN)
    assert item["action"] == dns.UPDATE


# --- proxying and its gate -------------------------------------------------------------------------------------------


def test_proxy_sets_strict_then_the_cache_rule_then_proxies_the_web_names(site):
    ready_to_proxy(site)
    before = len(site.cf.writes)
    state = site.do("proxy")
    assert (state["error"], state["ssl_strict"], state["cache_rule"]) == ("", True, True)
    assert [w[0] for w in site.cf.writes[before:]] == ["set_ssl_strict", "create_cache_ruleset"] + ["update_record"] * 3
    assert [records(site)[host][2] for host in HOSTS] == [True, True, True, False]
    count = len(site.cf.writes)
    assert site.do("proxy")["error"] == "" and len(site.cf.writes) == count

    state = site.do("unproxy")
    assert not any(records(site)[host][2] for host in HOSTS) and state["error"] == ""


def test_the_api_host_is_proxied_only_when_asked(site):
    ready_to_proxy(site)
    state = site.do("proxy", proxy_api=True)
    assert records(site)[f"api.{DOMAIN}"][2] is True
    assert "100 MB" in state["warnings"]["api_upload_limit"]


def test_the_cache_rule_never_caches_api_or_pages():
    expression = dns.cache_expression(DOMAIN)
    assert f'http.host eq "api.{DOMAIN}" and not (' in expression
    assert f'http.host in {{"{DOMAIN}" "www.{DOMAIN}" "dashboard.{DOMAIN}"}}' in expression
    assert '"/assets/"' in expression and "/protected-media/" not in expression and '"/media/"' not in expression


def test_other_peoples_cache_rules_stay_and_ours_is_kept_last(site):
    ready_to_proxy(site)
    zone = site.cf.zones[DOMAIN]["id"]
    theirs = {"id": "f" * 32, "description": "theirs", "action_parameters": {"cache": True}}
    site.cf.rulesets[zone] = {"id": "e" * 32, "rules": [dict(theirs)]}
    site.do("proxy")
    assert site.cf.rulesets[zone]["rules"][0] == theirs and len(site.cf.rulesets[zone]["rules"]) == 2
    later = {"id": "d" * 32, "description": "later"}
    site.cf.rulesets[zone]["rules"].append(later)
    site.do("proxy")
    assert [r["description"] for r in site.cf.rulesets[zone]["rules"]][:2] == ["theirs", "later"]


def test_an_existing_zones_ssl_mode_changes_only_with_a_confirmation(site):
    site.cf.add_zone(DOMAIN, ssl="flexible")
    ready_to_proxy(site)
    before = len(site.cf.writes)
    assert site.do("proxy")["error"] == "needs_zone_confirmation"
    assert len(site.cf.writes) == before
    assert site.do("proxy", confirm_zone_settings=True)["error"] == ""
    assert site.cf.ssl[site.cf.zones[DOMAIN]["id"]] == "strict"


def test_a_foreign_record_is_proxied_only_with_a_confirmation(site):
    site.cf.add_zone(DOMAIN, ssl="strict")
    site.cf.add_record(DOMAIN, "A", DOMAIN, ADDRESS)
    ready_to_proxy(site)
    before = len(site.cf.writes)
    state = site.do("proxy")
    assert state["error"] == "needs_confirmation" and len(site.cf.writes) == before
    refs = [i["ref"] for i in state["plan"] if i["action"] == dns.CONFIRM]
    assert site.do("proxy", confirm=refs)["error"] == ""


@pytest.mark.parametrize(
    ("breakage", "code"),
    [
        ("no_minimum", "min_release_unset"),
        ("old", "release_too_old"),
        ("silent", "version_unknown"),
        ("stale", "version_unknown"),
        ("unconfirmed", "real_ip_unconfirmed"),
        ("moved", "real_ip_unconfirmed"),
        ("panel_host", "panel_host"),
    ],
)
def test_proxying_fails_closed(site, settings, breakage, code):
    ready_to_proxy(site)
    if breakage == "no_minimum":
        settings.CLOUDFLARE_MIN_RELEASE = ""
    elif breakage == "old":
        report(site.server, "v1.9.9")
    elif breakage == "silent":
        report(site.server, "")
    elif breakage == "stale":
        report(site.server, "v2.0.0", at=timezone.now() - timedelta(hours=1))
    elif breakage == "unconfirmed":
        DomainSetup.objects.all().update(real_ip_server=None)
    elif breakage == "moved":
        Server.objects.filter(pk=site.server.pk).update(address="203.0.113.11")
    else:
        settings.CLOUDFLARE_PANEL_ADDRESSES = ["203.0.113.0/24"]
    response = site.post("proxy", {"server": str(site.server.pk)})
    assert response.status_code == 409 and constant_time_equals(response.json()["code"], code)
    blockers = site.actor.get(f"{site.url}?server={site.server.pk}").json()["proxy_blockers"]
    assert code in [b["code"] for b in blockers]


def test_the_worker_checks_the_gate_again(site):
    ready_to_proxy(site)
    assert site.post("proxy", {"server": str(site.server.pk)}).status_code == 202
    report(site.server, "v1.0.0")
    before = len(site.cf.writes)
    services.run(site.sent[-1], site.cf)
    assert site.state()["error"] == "release_too_old" and len(site.cf.writes) == before


def test_a_proxied_record_is_not_repointed_to_a_server_that_fails_the_gate(site):
    ready_to_proxy(site)
    site.do("proxy")
    other = make_server(client=site.client, address="203.0.113.20", status=Server.Status.READY)
    before = len(site.cf.writes)
    assert site.do("records", server=str(other.pk))["step_state"] == "failed"
    assert len(site.cf.writes) == before


def test_a_server_of_another_client_is_refused(site):
    site.do("zone")
    stranger = make_server(address="203.0.113.30", status=Server.Status.READY)
    response = site.post("records", {"server": str(stranger.pk)})
    assert (response.status_code, response.json()["code"]) == (400, "server_unknown")


def test_the_records_can_be_written_before_the_server_is_prepared(site):
    """Prepare's certificate step needs them; Cloudflare in front, and the Owner's nginx word, still wait."""
    site.do("zone")
    planned = Server.objects.filter(pk=site.server.pk)  # guard: unscoped-ok: test
    planned.update(status="planned", ssh_host_key_fingerprint="")
    refused = site.post("records", {"server": str(site.server.pk)})
    assert (refused.status_code, refused.json()["code"]) == (400, "server_unknown")
    planned.update(ssh_host_key_fingerprint="SHA256:" + "A" * 43)
    site.do("records")
    assert set(records(site)) == set(HOSTS) and records(site)[DOMAIN] == ("A", ADDRESS, False)

    site.cf.activate(DOMAIN)
    site.do("check")
    assert site.post("proxy", {"server": str(site.server.pk)}).status_code == 409
    owner = sign_in(site.clock, "owner@example.test", owner=True)
    owner.step_up(site.clock, services.PURPOSE)
    body = {"server": str(site.server.pk), "label": site.server.label}
    refused = owner.send("post", f"{site.url}real-ip/", body)
    assert (refused.status_code, refused.json()["code"]) == (400, "server_unknown")


def test_the_domain_never_moves_from_a_set_up_server_to_a_planned_one(site):
    """QA on #420: the panel owns the records, so nothing else would ask before a live site went to an empty server."""
    site.do("zone")
    site.do("records")
    before = records(site)
    empty = make_server(
        label="empty", client=site.client, address="203.0.113.20", status="planned",
        ssh_host_key_fingerprint="SHA256:" + "A" * 43,
    )  # fmt: skip
    refused = site.post("records", {"server": str(empty.pk)})
    assert (refused.status_code, refused.json()["code"]) == (400, "server_unknown")
    assert records(site) == before


def test_a_server_set_up_after_the_request_stops_the_move_too(site):
    """The worker asks again: the step was queued while no server of the client was set up."""
    site.do("zone")
    Server.objects.filter(pk=site.server.pk).update(  # guard: unscoped-ok: test
        status="planned", ssh_host_key_fingerprint="SHA256:" + "A" * 43
    )
    assert site.post("records", {"server": str(site.server.pk)}).status_code == 202
    make_server(label="in-use", client=site.client, address="203.0.113.21", status=Server.Status.READY)
    before = len(site.cf.writes)
    services.run(site.sent[-1], site.cf)
    assert site.state()["error"] == "server_unknown" and len(site.cf.writes) == before


# --- access, settings ------------------------------------------------------------------------------------------------


def test_off_unless_set(site, settings):
    settings.CLOUDFLARE_ACCOUNT_ID = ""
    response = site.post("zone")
    assert (response.status_code, response.json()["code"]) == (409, "cloudflare_disabled")
    assert site.state()["enabled"] is False and site.sent == []


def test_every_write_needs_a_step_up(site):
    response = site.post("zone", step_up=False)
    assert (response.status_code, response.json()["purpose"]) == (403, "clients.domain_manage")
    assert not DomainSetup.objects.exists() and site.sent == []


def test_the_panels_own_domain_is_refused(site, settings):
    settings.PUBLIC_BASE_URL = f"https://panel.{DOMAIN}"
    assert site.post("zone").json()["code"] == "panel_domain"


@pytest.mark.parametrize(
    ("perms", "status"),
    [(None, 401), ({}, 403), ({"clients.view": "all", "clients.manage": "all"}, 403)],
)
def test_writes_need_the_permission(site, perms, status):
    http = DjangoClient() if perms is None else sign_in(site.clock, "reader@example.test", perms).client
    for action in ("zone", "check", "records", "proxy", "unproxy", "real-ip"):
        response = http.post(f"{site.url}{action}/", {}, content_type="application/json")
        assert response.status_code == status, (action, response.content)


def test_only_an_owner_confirms_the_real_ip(site):
    site.actor.step_up(site.clock, services.PURPOSE)
    response = site.actor.send("post", f"{site.url}real-ip/", {"server": str(site.server.pk), "label": "x"})
    assert response.status_code == 403
    assert DomainSetup.objects.filter(real_ip_server__isnull=False).count() == 0


def test_the_permission_is_dangerous_and_has_no_default():
    permission = catalog.get("clients.domain.manage")
    assert permission.dangerous is True and permission.scopes == ("all",)


def test_the_address_must_be_public():
    assert gate.panel_networks() == []  # unset: the feature is off
    server = Server(address="10.0.0.5")
    assert gate.address_of(server) is None


def observed_names(row):
    return {name: [r["content"] for r in records] for name, records in row.observed.items()}


def the_row(site):
    return DomainSetup.objects.get(client=site.client)  # guard: unscoped-ok: test


def test_check_and_a_write_read_the_records_back(site):
    site.do("zone")
    site.cf.activate(DOMAIN)
    site.do("check")
    assert observed_names(the_row(site)) == {"@": [], "www": [], "dashboard": [], "api": []}
    site.do("records")
    row = the_row(site)
    assert row.records_checked_at is not None
    assert observed_names(row)["api"] == [ADDRESS] and observed_names(row)["www"] == [DOMAIN]


def test_the_tick_reads_an_active_zone_once_a_day_with_reads_only(site):
    site.do("zone")
    site.cf.activate(DOMAIN)
    site.cf.add_record(DOMAIN, "A", f"api.{DOMAIN}", ADDRESS)
    site.cf.writes.clear()
    services.tick(site.cf)
    row = the_row(site)
    assert row.zone_status == "active" and observed_names(row)["api"] == [ADDRESS]
    site.cf.dns[row.zone_id][0]["content"] = "203.0.113.77"  # changed at Cloudflare
    services.tick(site.cf)
    assert observed_names(the_row(site))["api"] == [ADDRESS]  # not due yet
    old = timezone.now() - timedelta(hours=24)
    DomainSetup.objects.update(records_checked_at=old, records_tried_at=old)  # guard: unscoped-ok: test
    services.tick(site.cf)
    assert observed_names(the_row(site))["api"] == ["203.0.113.77"]
    assert site.cf.writes == []


def test_a_failed_refresh_keeps_the_old_reading_and_waits(site):
    site.do("zone")
    site.cf.activate(DOMAIN)
    services.tick(site.cf)
    old = timezone.now() - timedelta(hours=24)
    DomainSetup.objects.update(records_checked_at=old, records_tried_at=old)  # guard: unscoped-ok: test
    site.cf.fail["records"] = "unreachable"
    services.tick(site.cf)
    row = the_row(site)
    assert row.records_checked_at == old and row.records_tried_at > old
