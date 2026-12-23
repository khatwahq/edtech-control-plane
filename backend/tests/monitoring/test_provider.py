"""The Contabo read (decision 49): a fake ``http.client.HTTPSConnection`` answers; no test opens a socket. Every
credential, id, name and address is made up."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from audit.models import AuditEvent
from core.security import constant_time_equals
from monitoring import contabo, provider, provider_sync
from monitoring.models import ProviderInstance, ProviderSync, ServerHealth
from notifications.models import Alert

from .conftest import make_server, sign_in

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=UTC)
SECRETS = {
    "CONTABO_CLIENT_ID": "fake-client-id",
    "CONTABO_CLIENT_SECRET": "fake-client-secret-value",
    "CONTABO_API_USER": "fake-api-user@example.test",
    "CONTABO_API_PASSWORD": "fake api&password=value",
}
TOKEN = "fake.access.token"
TAG = "panel-test"
IP = "11.0.0.7"


def instance(instance_id: int, ip: str = IP, **fields) -> dict:
    return {
        "instanceId": instance_id,
        "name": f"vmd{instance_id}",
        "displayName": "Sample",
        "status": "running",
        "region": "EU",
        "regionName": "European Union",
        "dataCenter": "European Union 1",
        "productId": "V1",
        "productName": "Sample VPS",
        "osType": "Linux",
        "cpuCores": 4,
        "ramMb": 8192,
        "diskMb": 204800,
        "ipConfig": {"v4": {"ip": ip}, "v6": {"ip": "2001:db8::1"}},
        "additionalIps": [],
        "createdDate": "2026-01-01T00:00:00.000Z",
        "cancelDate": "",
        "sshKeys": [999],
        **fields,
    }


def page(items: list, total: int = 1) -> dict:
    return {"data": items, "_pagination": {"totalPages": total}}


class Fake:
    """Plays auth.contabo.com and api.contabo.com. ``override[path]`` is (status, body, headers) instead."""

    def __init__(self):
        self.requests: list[tuple] = []
        self.instances = [instance(101)]
        self.tagged = ["101"]
        self.tags = [{"tagId": 7, "name": TAG}, {"tagId": 8, "name": f"{TAG}-old"}]
        self.override: dict = {}

    def __call__(self, host, port, **kwargs):
        fake = self

        class Connection:
            def request(self, method, target, body=None, headers=None):
                fake.requests.append((method, host, target, body, headers))
                self.path = urlsplit(target).path
                self.query = parse_qs(urlsplit(target).query)

            def getresponse(self):
                status, payload, extra = fake.override.get(self.path) or (200, fake.answer(self.path, self.query), {})

                class Response:
                    def read(self, size):
                        return payload if isinstance(payload, bytes) else json.dumps(payload).encode()

                    def getheader(self, name):
                        return extra.get(name)

                Response.status = status
                return Response()

            def close(self):
                pass

        return Connection()

    def answer(self, path, query):
        if path.endswith("/openid-connect/token"):
            return {"access_token": TOKEN, "expires_in": 300}
        if path == "/v1/tags":
            return page(self.tags)
        if path == "/v1/tags/7/assignments":
            rows = [{"resourceType": "instance", "resourceId": i} for i in self.tagged]
            return page([*rows, {"resourceType": "image", "resourceId": "abc"}])
        return page(self.instances)  # ignores the id filter on purpose

    def calls(self, path):
        return [r for r in self.requests if urlsplit(r[2]).path == path]


@pytest.fixture
def fake(monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CONTABO_TAG", TAG)
    contabo.forget_token()
    api = Fake()
    monkeypatch.setattr(contabo.http.client, "HTTPSConnection", api)
    yield api
    contabo.forget_token()


@pytest.mark.parametrize("unset", [*SECRETS, "CONTABO_TAG"])
def test_off_while_any_setting_is_unset(fake, monkeypatch, unset):
    monkeypatch.delenv(unset)
    assert provider_sync.run(NOW) == "not_configured"
    assert fake.requests == []
    assert ProviderSync.objects.get().outcome == "not_configured"


def test_only_tagged_instances_are_read_and_stored(fake):
    fake.instances = [instance(101), instance(202, ip="11.0.0.8")]  # 202 carries no tag
    assert provider_sync.run(NOW) == "ok"
    row = ProviderInstance.objects.get()
    assert (row.instance_id, row.status, row.vcpu, row.ram_mb, row.disk_mb, row.ipv4) == (
        101,
        "running",
        4,
        8192,
        204800,
        IP,
    )
    assert parse_qs(urlsplit(fake.calls("/v1/compute/instances")[0][2]).query)["instanceIds"] == ["101"]


def test_every_request_is_a_read_but_the_token_exchange(fake):
    provider_sync.run(NOW)
    method, host, path, body, headers = fake.requests[0]
    assert [method, host] == ["POST", "auth.contabo.com"] and path.endswith("/openid-connect/token")
    assert parse_qs(body)["grant_type"] == ["password"]
    assert SECRETS["CONTABO_API_PASSWORD"] in parse_qs(body).get("password", [])
    for method, host, target, body, headers in fake.requests[1:]:
        assert (method, host, body) == ("GET", "api.contabo.com", None)
        assert any(p.fullmatch(urlsplit(target).path) for p in contabo.READ_PATHS)
        assert constant_time_equals(headers["Authorization"], f"Bearer {TOKEN}")
        assert len(headers["x-request-id"]) == 36
    assert len(fake.calls(contabo.TOKEN_PATH)) == 1  # one token for the whole read


@pytest.mark.parametrize(
    "path",
    ["/v1/compute/instances/101", "/v1/compute/instances/101/actions/stop", "/v1/secrets", "/v1/users", "/v1/tags/7"],
)
def test_the_client_refuses_any_other_path_before_a_connection(fake, path):
    with pytest.raises(contabo.ProviderError):
        contabo._get(path, {})
    assert fake.requests == []


def test_the_token_is_cached_for_minutes_only(fake, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(contabo.time, "monotonic", lambda: clock[0])
    contabo.tagged_instances()
    clock[0] += 239
    contabo.tagged_instances()
    assert len(fake.calls(contabo.TOKEN_PATH)) == 1
    clock[0] += 2
    contabo.tagged_instances()
    assert len(fake.calls(contabo.TOKEN_PATH)) == 2


def test_an_instance_that_lost_the_tag_leaves_the_snapshot(fake):
    provider_sync.run(NOW)
    fake.tagged = []
    assert provider_sync.run(NOW + timedelta(minutes=16)) == "ok"
    assert not ProviderInstance.objects.exists()
    assert len(fake.calls("/v1/compute/instances")) == 1  # nothing tagged: no instance call


def test_reads_are_spaced_and_a_request_brings_one_forward(fake):
    assert provider_sync.run(NOW) == "ok"
    assert provider_sync.run(NOW + timedelta(minutes=14)) is None
    ProviderSync.objects.update(requested_at=NOW + timedelta(minutes=1))
    assert provider_sync.run(NOW + timedelta(minutes=4)) is None  # never within 5 minutes
    assert provider_sync.run(NOW + timedelta(minutes=6)) == "ok"
    assert provider_sync.run(NOW + timedelta(minutes=12)) is None
    assert provider_sync.run(NOW + timedelta(minutes=21)) == "ok"


@pytest.mark.parametrize(("retry_after", "pause"), [(None, 1), ("7200", 2), ("999999", 24)])
def test_a_429_pauses_the_reads(fake, retry_after, pause):
    fake.override["/v1/tags"] = (429, b"", {"Retry-After": retry_after})
    assert provider_sync.run(NOW) == "rate_limited"
    ProviderSync.objects.update(requested_at=NOW + timedelta(minutes=10))
    assert provider_sync.run(NOW + timedelta(hours=pause, seconds=-1)) is None
    del fake.override["/v1/tags"]
    assert provider_sync.run(NOW + timedelta(hours=pause)) == "ok"


@pytest.mark.parametrize(
    ("path", "answer", "outcome"),
    [
        (contabo.TOKEN_PATH, (401, b"", {}), "unauthorized"),
        (contabo.TOKEN_PATH, (400, b"", {}), "unauthorized"),
        (contabo.TOKEN_PATH, (200, {"access_token": "bad\r\ntoken"}, {}), "bad_response"),
        ("/v1/tags", (403, b"", {}), "unauthorized"),
        ("/v1/tags", (302, b"", {"Location": "https://elsewhere.example.test"}), "bad_response"),
        ("/v1/tags", (200, page([]), {}), "tag_not_found"),
        ("/v1/tags/7/assignments", (500, b"oops", {}), "bad_response"),
        ("/v1/compute/instances", (200, b"not json", {}), "bad_response"),
        ("/v1/compute/instances", (200, page([instance(101)], total=99), {}), "bad_response"),
        ("/v1/compute/instances", (200, b"x" * (contabo.MAX_BODY + 1), {}), "bad_response"),
    ],
)
def test_a_failed_read_keeps_the_last_snapshot_and_says_only_the_outcome(fake, caplog, path, answer, outcome):
    provider_sync.run(NOW)
    contabo.forget_token()
    fake.override[path] = answer
    with caplog.at_level(logging.DEBUG):
        assert provider_sync.run(NOW + timedelta(minutes=20)) == outcome
    state = ProviderSync.objects.get()
    assert (state.outcome, state.succeeded_at) == (outcome, NOW)
    assert ProviderInstance.objects.get().fetched_at == NOW
    for secret in (*SECRETS.values(), TOKEN, "elsewhere.example.test", "oops"):
        assert secret not in caplog.text


def test_a_network_error_is_a_fixed_code(fake, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError(f"cannot send {SECRETS['CONTABO_CLIENT_SECRET']}")

    monkeypatch.setattr(Fake, "answer", fail)
    with pytest.raises(contabo.ProviderError) as caught:
        contabo.tagged_instances()
    assert str(caught.value) == "network" and caught.value.__cause__ is None


# --- linking and the API ----------------------------------------------------------------------------------------------


def test_linking_by_ref_then_address_and_never_a_doubtful_one(fake):
    by_ref = make_server(provider="Contabo", provider_ref="VMD101")
    other_provider = make_server(provider="Elsewhere", provider_ref="vmd202")
    by_address = make_server(address="11.0.0.9")
    make_server(address="11.0.0.10")
    make_server(address="11.0.0.10")
    gone = make_server(address="11.0.0.11", status="decommissioned")
    fake.instances = [
        instance(101),
        instance(202, ip="11.0.0.8"),
        instance(303, ip="11.0.0.9"),
        instance(404, ip="11.0.0.10"),
        instance(505, ip="11.0.0.11"),
    ]
    fake.tagged = ["101", "202", "303", "404", "505"]
    provider_sync.run(NOW)
    links, doubtful, _ = provider.link(
        list(ProviderInstance.objects.all()), [by_ref, other_provider, by_address, *_twins(), gone]
    )
    by_id = {row.pk: row.instance_id for row in ProviderInstance.objects.all()}
    assert {by_id[pk]: (server.pk, how) for pk, (server, how) in links.items()} == {
        101: (by_ref.pk, "provider_ref"),
        303: (by_address.pk, "address"),
        505: (gone.pk, "address"),  # link() takes what it is given; the reads leave decommissioned servers out
    }
    assert {by_id[pk] for pk in doubtful} == {404}


def _twins():
    from fleet.models import Server

    return list(Server.objects.filter(address="11.0.0.10"))


def test_two_instances_claiming_one_server_link_neither(fake):
    server = make_server(address=IP)
    fake.instances = [instance(101), instance(102)]
    fake.tagged = ["101", "102"]
    provider_sync.run(NOW)
    links, doubtful, servers = provider.link(list(ProviderInstance.objects.all()), [server])
    assert links == {} and len(doubtful) == 2 and servers == {server.pk}


def test_the_api_needs_both_permissions(fake, clock):
    server = make_server(address=IP)
    url = f"/api/servers/{server.pk}/provider/"
    only_server = sign_in(clock, "viewer@example.test", {"servers.view": "all"})
    only_provider = sign_in(clock, "other@example.test", {"servers.provider": "all"})
    for actor in (only_server, only_provider):
        assert actor.get("/api/provider/instances/").status_code == 403
        assert actor.get(url).status_code == 403
        assert actor.send("post", "/api/provider/refresh/").status_code == 403


def test_the_api_reads_the_snapshot_and_never_calls_contabo(fake, clock):
    server = make_server(address=IP)
    decommissioned = make_server(address="11.0.0.8", status="decommissioned")
    fake.instances = [instance(101), instance(102, ip="11.0.0.8")]
    fake.tagged = ["101", "102"]
    provider_sync.run(NOW)
    before = len(fake.requests)
    actor = sign_in(clock, "ops@example.test", {"servers.view": "all", "servers.provider": "all"})

    listed = actor.get("/api/provider/instances/")
    assert listed.status_code == 200, listed.content
    assert listed.json()["state"]["outcome"] == "ok"
    first, second = sorted(listed.json()["results"], key=lambda row: row["instance_id"])
    assert first["server"] == {"id": str(server.pk), "label": server.label}
    assert second["server"] is None and str(decommissioned.pk) not in listed.content.decode()
    assert "sshKeys" not in listed.content.decode() and TOKEN not in listed.content.decode()

    one = actor.get(f"/api/servers/{server.pk}/provider/").json()
    assert (one["instance"]["instance_id"], one["matched_by"], one["usage"]) == (101, "address", None)

    ServerHealth.objects.create(
        server=server, last_report_at=NOW, current={"values": {"cpu_pct": 12.5, "mem_used": 1, "mem_total": 2}}
    )
    usage = actor.get(f"/api/servers/{server.pk}/provider/").json()["usage"]
    assert (usage["cpu_pct"], usage["disk_pct_max"], usage["fresh"]) == (12.5, None, False)
    assert len(fake.requests) == before


def test_a_refresh_only_records_the_request(fake, clock):
    actor = sign_in(clock, "ops@example.test", {"servers.view": "all", "servers.provider": "all"})
    assert actor.send("post", "/api/provider/refresh/", {"tag": "x"}).status_code == 400
    response = actor.send("post", "/api/provider/refresh/")
    assert response.status_code == 202 and response.json()["state"]["requested_at"]
    assert fake.requests == []
    assert AuditEvent.objects.filter(action="provider.refresh_requested").count() == 1


def test_a_list_that_empties_the_snapshot_opens_an_alert_until_it_fills_again(fake):
    opened = Alert.objects.filter(kind="provider.snapshot_empty")  # guard: unscoped-ok: test
    fake.tagged = []
    provider_sync.run(NOW)
    assert not opened.exists()  # nothing was there to lose
    fake.tagged = ["101"]
    provider_sync.run(NOW + timedelta(minutes=16))
    fake.tagged = []
    provider_sync.run(NOW + timedelta(minutes=32))
    provider_sync.run(NOW + timedelta(minutes=48))
    (alert,) = opened
    assert alert.resolved_at is None and alert.severity == "warning"
    fake.tagged = ["101"]
    provider_sync.run(NOW + timedelta(minutes=64))
    assert opened.get().resolved_at is not None
