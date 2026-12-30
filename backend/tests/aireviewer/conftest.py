"""A fake of the AI Speaking Reviewer's admin API, put where the panel opens its HTTPS connection: no test touches the
network. Every credential is generated for the run; every name and number is invented."""

from __future__ import annotations

import json
import secrets
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache

from aireviewer import client as service
from tests.currencies import placeholder_currencies  # noqa: F401  (autouse)
from tests.fleet.conftest import make_client  # noqa: F401
from tests.rbac.conftest import Actor, owner, sign_in  # noqa: F401

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture

HOST = "speaking.example.test"
NOW = "2026-03-02T10:00:00Z"
API = "/api/ai-reviewer/"


class FakeService:
    def __init__(self, admin_key: str):
        self.admin_key = admin_key
        self.tenants: dict[str, dict] = {}
        self.keys: dict[str, list[dict]] = {}
        self.requests: dict[str, dict] = {}
        self.issued: list[str] = []
        self.packs: dict[str, dict] = {}
        self.usage_rows: list[dict] = []  # GET /admin/reports/usage
        self.cost_rows: list[dict] | None = None  # GET /admin/reports/costs; None: an older service, 404
        self.spend: dict | None = None  # GET /admin/reports/provider-spend; None: an older service, 404
        self.providers: list[dict] | None = None  # GET /admin/providers; None: an older service, 404
        self.settings: dict | None = None  # GET /admin/settings; None: an older service, 404
        self.settings_history: list[dict] = []  # newest first
        self.tested: list[str] = []
        self.timeouts: list[int] = []  # of every connection, in order
        self.queries: list[tuple[str, dict]] = []
        self.calls: list[tuple[str, str, dict | None]] = []
        self.fail: dict[tuple[str, str], object] = {}  # (method, path) -> an exception, or (status, body bytes)

    def writes(self) -> list[tuple[str, str, dict | None]]:
        return [call for call in self.calls if call[0] != "GET"]

    def add_tenant(self, slug: str, **fields) -> dict:
        row = {
            "id": str(uuid.uuid4()),
            "slug": slug,
            "name": "Sample tenant",
            "status": "active",
            "cycle_day": 1,
            "pool_ms": 6_000_000,
            "default_student_ms": 120_000,
            "created_at": NOW,
            **fields,
        }
        self.tenants[row["id"]] = row
        return row

    def add_request(self, tenant: dict, **fields) -> dict:
        row = {
            "id": str(uuid.uuid4()),
            "tenant_id": tenant["id"],
            "ms": 60_000_000,
            "status": "pending",
            "note": "more please",
            "cycle_start": None,
            "created_at": NOW,
            "decided_at": None,
            "decided_by": None,
            "pack_id": None,
            "price_minor": None,
            "currency": None,
            **fields,
        }
        self.requests[row["id"]] = row
        return row

    def add_usage(self, tenant: dict, **fields) -> dict:
        row = {
            "tenant_id": tenant["id"],
            "slug": tenant["slug"],
            "cycle_start": "2026-03-01",
            "attempts": 3,
            "billed_ms": 90_000,
            "pool_ms": tenant["pool_ms"],
            "extra_ms": 0,
            "grant_ms": 0,
            "cost_micro_usd": 4321,
            "storage_bytes": 2048,
            "pack_amount_minor": 0,
            "currency": "USD",
            **fields,
        }
        self.usage_rows.append(row)
        return row

    def add_cost(self, tenant: dict, *, speech: int, anthropic: int = 0, deepseek: int = 0, **fields) -> dict:
        row = {
            "tenant_id": tenant["id"],
            "attempts": 3,
            "billed_ms": 90_000,
            "speech_micro_usd": speech,
            "feedback": [
                {"provider": "anthropic", "micro_usd": anthropic},
                {"provider": "deepseek", "micro_usd": deepseek},
            ],
            "unsplit_micro_usd": 0,
            "cost_micro_usd": speech + anthropic + deepseek,
            **fields,
        }
        self.cost_rows = [*(self.cost_rows or []), row]
        return row

    def handle(self, method, url, body, headers) -> tuple[int, bytes]:
        parts = urlsplit(url)
        path = parts.path
        self.calls.append((method, path, body))
        forced = self.fail.get((method, path))
        if isinstance(forced, Exception):
            raise forced
        if forced is not None:
            return forced
        if headers.get("X-Admin-Key") != self.admin_key:
            return 401, b"{}"
        status, data = self.route(method, path.strip("/").split("/")[1:], parse_qs(parts.query), body)
        return status, json.dumps(data).encode()

    def settings_route(self, method, p, query, body):
        """As the service: all of the changes or none, on the version they name."""
        if self.settings is None:
            return 404, {"detail": "Not Found"}
        if len(p) == 2:
            before = int(query.get("before", [2**31])[0])
            rows = [row for row in self.settings_history if row["version"] < before]
            return 200, {"changes": rows[: int(query["limit"][0])]}
        if method == "PATCH":
            if body["version"] != self.settings["version"]:
                return 409, {"code": "stale_version", "settings": []}
            held = self.settings["settings"]
            changes = []
            for name, value in body["changes"].items():
                changes.append({"name": name, "before": held[name]["value"], "after": value})
                held[name]["value"] = held[name]["default"] if value is None else value
                held[name]["source"] = "env" if value is None else "panel"
            head = {"version": body["version"] + 1, "changed_at": NOW, "changed_by": body["changed_by"]}
            self.settings.update(head)
            self.settings_history.insert(0, {**head, "changes": changes})
        return 200, self.settings

    def route(self, method, p, query, body):
        if p[0] == "reports":
            self.queries.append((p[1], {name: values[0] for name, values in query.items()}))
            if p[1] == "provider-spend":
                return (404, {}) if self.spend is None else (200, self.spend)
            rows = self.usage_rows if p[1] == "usage" else self.cost_rows
            return (404, {}) if rows is None else (200, {"rows": rows, "totals": {}})
        if p[0] == "providers":
            if self.providers is None:
                return 404, {}
            if len(p) == 1:
                return 200, {"providers": self.providers}
            self.tested.append(p[1])
            return 200, {"ok": True, "code": None, "checked_at": NOW}
        if p[0] == "settings":
            return self.settings_route(method, p, query, body)
        if p == ["tenants"]:
            if method == "GET":
                return 200, list(self.tenants.values())
            if any(t["slug"] == body["slug"] for t in self.tenants.values()):
                return 409, {}
            fields = {"name": body["name"], "cycle_day": body.get("cycle_day", 1)}
            if "pool_minutes" in body:
                fields["pool_ms"] = body["pool_minutes"] * 60_000
            return 201, self.add_tenant(body["slug"], **fields)
        if p[0] == "extra-requests":
            if len(p) == 1:
                wanted = query.get("status", [None])[0]
                return 200, [r for r in self.requests.values() if wanted in (None, r["status"])]
            row = self.requests.get(p[1])
            if row is None:
                return 404, {}
            if row["status"] != "pending":
                return 409, {}
            row["status"] = {"approve": "approved", "reject": "rejected"}[p[2]]
            row["decided_at"] = NOW
            row["decided_by"] = (body or {}).get("decided_by")
            return 200, row
        tenant = self.tenants.get(p[1])
        if tenant is None:
            return 404, {}
        if len(p) == 2:
            if method == "PATCH":
                if not body.get("changed_by", "").strip():
                    return 422, {}  # as the service: every edit names the person
                for name, value in body.items():
                    if name == "changed_by":
                        continue
                    if name.endswith("_minutes"):
                        tenant[name.removesuffix("_minutes") + "_ms"] = value * 60_000
                    else:
                        tenant[name] = value
            return 200, tenant
        if p[2] == "packs":
            held = self.packs.setdefault(tenant["id"], {"version": 0, "currency": "USD", "packs": []})
            if method == "PUT":
                if body["version"] != held["version"]:
                    return 409, {}
                held.update(version=held["version"] + 1, packs=body["packs"])
            return 200, held
        keys = self.keys.setdefault(tenant["id"], [])
        if p[2] == "keys" and len(p) == 3:
            if method == "GET":
                return 200, keys
            raw = "aisr_" + secrets.token_urlsafe(32)
            self.issued.append(raw)
            row = {
                "id": str(uuid.uuid4()),
                "label": body["label"],
                "prefix": raw[:8],
                "revoked_at": None,
                "last_used_at": None,
                "created_at": NOW,
            }
            keys.append(row)
            return 201, {**row, "key": raw}
        if p[2] == "keys":
            row = next((k for k in keys if k["id"] == p[3]), None)
            if row is None:
                return 404, {}
            row["revoked_at"] = row["revoked_at"] or NOW
            return 200, row
        if p[2] == "standing":
            return 200, {
                "cycle_start": "2026-03-01",
                "tenant_limit_ms": tenant["pool_ms"],
                "tenant_used_ms": 90_000,
                "tenant_remaining_ms": tenant["pool_ms"] - 90_000,
                "student_limit_ms": None,
                "student_used_ms": None,
                "student_remaining_ms": None,
            }
        return 200, {
            "cycle_start": "2026-03-01",
            "attempts": 3,
            "billed_ms": 90_000,
            "deepseek_tokens_cached": 0,
            "deepseek_tokens_uncached": 0,
            "deepseek_tokens_out": 0,
            "cost_micro_usd": 4321,
            "storage_bytes": 2048,
        }


class _Response:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self.body = body

    def read(self, limit: int) -> bytes:
        return self.body[:limit]


@pytest.fixture
def fake(monkeypatch) -> FakeService:
    admin_key = secrets.token_urlsafe(32)
    server = FakeService(admin_key)

    class Connection:
        def __init__(self, host, port, timeout, context):
            assert (host, port) == (HOST, 443) and context.check_hostname
            server.timeouts.append(timeout)

        def request(self, method, url, body=None, headers=None):
            self.answer = server.handle(method, url, json.loads(body) if body else None, headers)

        def getresponse(self):
            return _Response(*self.answer)

        def close(self):
            pass

    monkeypatch.setenv(service.URL_ENV, f"https://{HOST}")
    monkeypatch.setenv(service.KEY_ENV, admin_key)
    monkeypatch.setattr(service.http.client, "HTTPSConnection", Connection)
    return server


@pytest.fixture(autouse=True)
def unthrottled_step_ups(monkeypatch):
    original = Actor.step_up

    def step_up(self, clock, purpose):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


ALL_KEYS = {f"aireviewer.{name}": "all" for name in ("view", "manage", "keys", "costs")}


@pytest.fixture
def operator(db, clock):
    return sign_in(clock, "speaking.operator@example.test", ALL_KEYS)


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "speaking.viewer@example.test", {"aireviewer.view": "all"})


def client_path(client, tail: str = "") -> str:
    return f"{API}clients/{client.pk}/{tail}"


def link(actor, clock, client, **body) -> dict:
    actor.step_up(clock, "aireviewer.tenant")
    response = actor.send("post", client_path(client), body)
    assert response.status_code == 201, response.content
    return response.json()
