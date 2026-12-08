"""The client's contract dates become finance's read-only mirror once it has a contract (design/finance.md §1.1):
fleet refuses a direct edit (409 ``contract_managed_by_finance``) and keeps every other field editable."""

from __future__ import annotations

import pytest

from fleet.models import Client

from .conftest import create, make_client, sign_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def fleet_manager(db, clock):
    return sign_in(clock, "fleet.editor@example.test", {"clients.manage": "all"})


def _version(client) -> int:
    return Client.objects.get(pk=client.pk).version  # guard: unscoped-ok: test


@pytest.mark.parametrize("change", [{"contract_start": "2025-01-01"}, {"contract_end": "2030-01-01"}])
def test_a_direct_edit_of_the_mirrored_dates_is_refused(manager, fleet_manager, clock, change):
    client = make_client()
    create(manager, clock, client)
    path = f"/api/clients/{client.pk}/"
    response = fleet_manager.send("patch", path, {"version": _version(client), **change})
    assert response.status_code == 409 and response.json()["code"] == "contract_managed_by_finance"
    stored = Client.objects.get(pk=client.pk)  # guard: unscoped-ok: test
    assert (str(stored.contract_start), stored.contract_end) == ("2026-01-01", None)

    same = {"version": _version(client), "contract_start": "2026-01-01", "contract_end": None, "notes": "Kept"}
    ok = fleet_manager.send("patch", path, same)  # the same dates are not a change; other fields stay editable
    assert ok.status_code == 200, ok.content
    assert ok.json()["notes"] == "Kept"


def test_without_a_contract_the_dates_stay_editable(fleet_manager):
    client = make_client()
    response = fleet_manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "contract_start": "2025-01-01"})
    assert response.status_code == 200 and response.json()["contract_start"] == "2025-01-01"


def test_an_edit_made_on_the_dates_before_the_mirror_is_stale(manager, fleet_manager, clock):
    client = make_client()
    seen = _version(client)
    create(manager, clock, client)
    response = fleet_manager.send("patch", f"/api/clients/{client.pk}/", {"version": seen, "notes": "Late"})
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
