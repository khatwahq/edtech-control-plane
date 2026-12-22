"""The vault's API: permission and step-up, append-only versions, download, drills and overdue alerts, audit."""

import hashlib
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from core.security import constant_time_equals
from envbackup import services
from envbackup.models import RestoreDrill, SealedCopy
from fleet.models import Client, Server
from notifications.models import Alert

from .conftest import public_key, sealed_file, sign_in

pytestmark = pytest.mark.django_db

ALL = {f"env_backups.{name}": "all" for name in ("view", "upload", "download", "drill")}
UPLOAD, DOWNLOAD = "env_backups.upload", "env_backups.download"


def url(client):
    return f"/api/clients/{client.pk}/env-backups/"


def actor_with(clock, perms=ALL, email="ops@example.test"):
    return sign_in(clock, email, perms)


def upload(actor, clock, client, blob=None, **extra):
    actor.step_up(clock, UPLOAD)
    return actor.send("post", url(client), {"blob": blob or sealed_file(), **extra})


def events(action, outcome="success"):
    return list(AuditEvent.objects.filter(action=action, outcome=outcome))


def test_upload_needs_step_up_then_stores_exactly_the_file(clock, client_row):
    actor, blob = actor_with(clock), sealed_file()
    response = actor.send("post", url(client_row), {"blob": blob})
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert not SealedCopy.objects.exists()

    response = upload(actor, clock, client_row, blob)
    assert response.status_code == 201, response.content
    body = response.json()
    assert constant_time_equals(body["sha256"], hashlib.sha256(blob.encode()).hexdigest())
    assert body["number"] == 1 and body["size"] == len(blob) and body["server"] is None
    assert SealedCopy.objects.get().armored == blob
    (event,) = events("env_backup.uploaded")
    assert event.details["sha256"] == body["sha256"] and blob[40:80] not in str(event.details)


def test_versions_are_per_client_and_server(clock, client_row, server):
    actor = actor_with(clock)
    first = sealed_file()
    assert upload(actor, clock, client_row, first).json()["number"] == 1
    assert upload(actor, clock, client_row, first).json()["code"] == "already_stored"
    assert upload(actor, clock, client_row).json()["number"] == 2
    assert upload(actor, clock, client_row, first, server=str(server.pk)).json()["number"] == 1
    body = actor.get(url(client_row)).json()
    assert len(body["copies"]) == 3 and body["configured"] is True
    latest = {scope["server"]: scope["latest"]["number"] for scope in body["scopes"]}
    assert latest == {None: 2, str(server.pk): 1}
    assert "BEGIN AGE" not in actor.get(url(client_row)).content.decode()


def test_another_clients_server_is_refused(clock, client_row):
    other = Server.objects.create(client=Client.objects.create(slug="other-co", name="Other"), label="other-1")
    response = upload(actor_with(clock), clock, client_row, server=str(other.pk))
    assert response.status_code == 404 and response.json()["code"] == "server_not_found"


@pytest.mark.parametrize(
    ("blob", "refusal"),
    [
        ("DB_PASSWORD=fake-value-123\n", "plaintext"),
        (f"-----BEGIN OPENSSH PRIVATE {'KEY'}-----\n", "private_key"),
        (sealed_file(public_key(b"z" * 32)), "wrong_recipient"),
    ],
)
def test_refused_uploads_store_and_echo_nothing(clock, client_row, blob, refusal):
    response = actor_with(clock).send("post", url(client_row), {"blob": blob})
    assert response.status_code == 400 and response.json()["code"] == refusal
    assert "fake-value-123" not in response.content.decode()
    assert not SealedCopy.objects.exists()
    (event,) = events("env_backup.uploaded", "refused")
    assert event.details == {"refusal": refusal}


@pytest.mark.parametrize("key", ["", "age1notsupported"])
def test_off_without_a_recipient(clock, client_row, settings, key):
    settings.ENV_BACKUP_RECIPIENT = key
    actor = actor_with(clock)
    response = actor.send("post", url(client_row), {"blob": sealed_file()})
    assert response.status_code == 409 and response.json()["code"] == "env_backup_off"
    assert actor.get(url(client_row)).json()["configured"] is False


def test_permissions(clock, client_row):
    assert upload(actor_with(clock), clock, client_row).status_code == 201
    copy = SealedCopy.objects.get()
    viewer = actor_with(clock, {"env_backups.view": "all"}, "viewer@example.test")
    nobody = actor_with(clock, {"clients.view": "all"}, "nobody@example.test")
    assert viewer.get(url(client_row)).status_code == 200
    assert viewer.get("/api/env-backups/").status_code == 200
    assert viewer.send("post", url(client_row), {"blob": sealed_file()}).status_code == 403
    assert viewer.send("post", f"/api/env-backups/{copy.pk}/download/").json()["code"] != "step_up_required"
    assert viewer.send("post", f"/api/env-backups/{copy.pk}/drills/", {"result": "passed"}).status_code == 403
    assert nobody.get(url(client_row)).status_code == 403
    assert nobody.get("/api/env-backups/").status_code == 403


def test_download_needs_step_up_and_is_audited(clock, client_row, settings):
    actor, blob = actor_with(clock), sealed_file()
    copy_id = upload(actor, clock, client_row, blob).json()["id"]
    path = f"/api/env-backups/{copy_id}/download/"
    assert actor.get(path).status_code in (403, 405)
    assert actor.send("post", path).json()["code"] == "step_up_required"
    assert events("env_backup.downloaded") == []

    settings.ENV_BACKUP_RECIPIENT = ""  # recovery never depends on the setting
    actor.step_up(clock, DOWNLOAD)
    response = actor.send("post", path)
    assert response.status_code == 200 and response.content.decode() == blob
    assert response["Cache-Control"] == "no-store"
    assert response["Content-Disposition"] == 'attachment; filename="example-co-env-v1.age.txt"'
    assert constant_time_equals(response["X-Content-SHA256"], hashlib.sha256(blob.encode()).hexdigest())
    assert len(events("env_backup.downloaded")) == 1
    assert actor.send("post", path).status_code == 403  # one proof, one download


@pytest.mark.parametrize("table", ["envbackup_sealedcopy", "envbackup_restoredrill"])
@pytest.mark.parametrize("statement", ["UPDATE {} SET updated_at = now()", "DELETE FROM {}", "TRUNCATE {} CASCADE"])
def test_the_database_refuses_changes(clock, client_row, table, statement):
    actor = actor_with(clock)
    copy_id = upload(actor, clock, client_row).json()["id"]
    assert actor.send("post", f"/api/env-backups/{copy_id}/drills/", {"result": "passed"}).status_code == 201
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(statement.format(table))


def test_drills_and_overdue(clock, client_row):
    actor = actor_with(clock)
    copy_id = upload(actor, clock, client_row).json()["id"]
    path = f"/api/env-backups/{copy_id}/drills/"

    def scope():
        return actor.get(url(client_row)).json()["scopes"][0]

    assert scope()["drill_overdue"] is False and scope()["last_drill"] is None
    today = timezone.localdate()
    assert scope()["drill_due_on"] == (today + timedelta(days=90)).isoformat()
    for bad in (today + timedelta(days=1), today - timedelta(days=1)):
        response = actor.send("post", path, {"result": "passed", "performed_on": bad.isoformat()})
        assert response.json()["code"] == "bad_date"

    assert actor.send("post", path, {"result": "failed"}).status_code == 201
    assert scope()["drill_overdue"] is True and scope()["last_drill"]["result"] == "failed"
    assert Alert.objects.filter(kind=services.ALERT_KIND, resolved_at=None).count() == 1

    assert actor.send("post", path, {"result": "passed"}).status_code == 201
    assert scope()["drill_overdue"] is False
    assert not Alert.objects.filter(kind=services.ALERT_KIND, resolved_at=None).exists()
    assert len(events("env_backup.drill_recorded")) == 2 and RestoreDrill.objects.count() == 2


def test_the_daily_check_opens_and_closes_alerts(clock, client_row, monkeypatch):
    assert upload(actor_with(clock), clock, client_row).status_code == 201
    assert services.check_drills() == 0
    later = timezone.localdate() + timedelta(days=91)
    monkeypatch.setattr(services.timezone, "localdate", lambda value=None: later if value is None else value.date())
    assert services.check_drills() == 1 and services.check_drills() == 1
    alert = Alert.objects.get(kind=services.ALERT_KIND)
    assert alert.resolved_at is None and alert.subject_id == client_row.pk
    Client.objects.filter(pk=client_row.pk).update(status=Client.Status.ARCHIVED)
    assert services.check_drills() == 0
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_overview_lists_clients_without_a_copy(clock, client_row):
    body = actor_with(clock).get("/api/env-backups/").json()
    assert body["clients"] == [{"id": str(client_row.pk), "name": "Example Co", "slug": "example-co", "scopes": []}]


def test_a_copy_sealed_to_an_earlier_key_is_marked(clock, client_row, settings):
    actor = actor_with(clock)
    assert upload(actor, clock, client_row).status_code == 201
    assert actor.get(url(client_row)).json()["scopes"][0]["recipient_current"] is True
    settings.ENV_BACKUP_RECIPIENT = public_key(b"n" * 32)
    assert actor.get(url(client_row)).json()["scopes"][0]["recipient_current"] is False
