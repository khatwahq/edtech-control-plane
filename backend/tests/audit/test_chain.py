"""The hash-chained audit log (PR 4): concurrent appends, transactions, append-only enforcement, verification, key
rotation, the details whitelist and the lock order. Races run on real database connections (threads)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, transaction

from accounts.models import StaffUser
from audit import catalog
from audit import services as audit
from audit.models import GENESIS_HASH, AppendOnlyError, AuditChainHead, AuditEvent
from tests.accounts.conftest import make_user

RACE = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _seqs() -> list[int]:
    return list(AuditEvent.objects.order_by("seq").values_list("seq", flat=True))


def _append(count: int, *, actor=audit.SYSTEM) -> None:
    for index in range(count):
        audit.record("auth.step_up", actor=actor, details={"purpose": f"p{index}"})


# --- (a) concurrent appends form one gapless, linked chain ---------------------------------------------------------


@RACE
def test_concurrent_appends_from_many_threads_form_one_gapless_linked_chain(monkeypatch):
    original, threads, errors = audit.compute_hash, [], []
    start = threading.Barrier(6, timeout=10)

    def slow_hash(event):  # widen the window between reading the head and moving it
        time.sleep(0.01)
        return original(event)

    monkeypatch.setattr(audit, "compute_hash", slow_hash)

    def work():
        try:
            start.wait()
            for index in range(5):
                with transaction.atomic():
                    audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": f"t{index}"})
        except Exception as exc:  # recorded for the assertion
            errors.append(exc)
        finally:
            connection.close()

    for number in range(6):
        threads.append(threading.Thread(target=work, name=f"append-{number}"))
        threads[-1].start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive()
    assert errors == []
    assert _seqs() == list(range(1, 31))
    report = audit.verify_chain()
    assert report.ok and report.checked == 30, report
    head = AuditChainHead.objects.get()
    assert head.seq == 30 and head.hash == AuditEvent.objects.get(seq=30).hash


# --- (b) no action without a record, no record without an action ---------------------------------------------------


@RACE
def test_a_rolled_back_change_leaves_no_event_and_a_committed_one_exactly_one():
    with pytest.raises(RuntimeError), transaction.atomic():
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "rolled back"})
        raise RuntimeError
    assert _seqs() == []
    with transaction.atomic(), audit.batch():
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "rolled back too"})
        transaction.set_rollback(True)  # as confirm_enrolment does when its session was revoked meanwhile
    assert _seqs() == []
    with transaction.atomic():
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "committed"})
    assert _seqs() == [1]
    assert AuditChainHead.objects.get().seq == 1


@pytest.mark.django_db
def test_a_refused_privileged_action_records_one_refused_event_and_no_success():
    from rbac import services as rbac
    from rbac.exceptions import Forbidden
    from tests.rbac.conftest import as_request, give, make_role

    manager, _ = make_user("manager@example.test")
    give(manager, make_role({"roles.manage": "all"}))
    with pytest.raises(Forbidden):  # escalation: users.manage is not held
        rbac.create_role(manager, name="Too much", permissions={"users.manage": "all"}, request=as_request(manager))
    [event] = AuditEvent.objects.all()
    assert (event.action, event.outcome, event.actor_id) == ("roles.created", "refused", manager.pk)
    assert event.details == {"refusal": "escalation"} and event.target_type == "role"


# --- (c) append-only in the database and in the model --------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_auditevent SET outcome = 'success'",
        "DELETE FROM audit_auditevent",
        "TRUNCATE audit_auditevent",
        "DELETE FROM audit_auditchainhead",
        "TRUNCATE audit_auditchainhead",
        "UPDATE audit_auditchainhead SET seq = 0",
        "UPDATE audit_auditchainhead SET seq = seq + 1",
    ],
)
def test_raw_sql_cannot_change_or_remove_audit_rows(sql):
    _append(2)
    before = list(AuditEvent.objects.order_by("seq").values_list("seq", "hash"))
    with (
        pytest.raises(DatabaseError, match=r"append-only|only moves forward"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # fire the deferred FK checks of the inserts first
        cursor.execute(sql)
    assert list(AuditEvent.objects.order_by("seq").values_list("seq", "hash")) == before
    assert AuditChainHead.objects.get().seq == 2


@pytest.mark.django_db
def test_the_model_refuses_every_change_and_any_write_outside_record():
    _append(1)
    event = AuditEvent.objects.get()
    event.outcome = "refused"
    for attempt in (
        event.save,
        event.delete,
        lambda: AuditEvent.objects.filter(pk=event.pk).update(outcome="refused"),
        lambda: AuditEvent.objects.filter(pk=event.pk).delete(),
        lambda: AuditEvent.objects.bulk_update([event], ["outcome"]),
        lambda: AuditEvent.objects.bulk_create([AuditEvent(seq=9)]),
        lambda: AuditEvent(seq=9, action="auth.step_up", hash="x", prev_hash="y", key_id=1).save(),
        lambda: AuditEvent.objects.create(seq=9, action="auth.step_up", hash="x", prev_hash="y", key_id=1),
        lambda: AuditChainHead.objects.get().delete(),
    ):
        with pytest.raises(AppendOnlyError):
            attempt()
    assert AuditEvent.objects.get().outcome == "success"


# --- (d) verify_audit_chain finds each kind of tampering ----------------------------------------------------------


def _tamper(*statements: str) -> None:
    """Host-level tampering, simulated: the table owner disables the triggers, changes rows, enables them again."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")  # an ALTER TABLE waits for no pending FK check
        cursor.execute("ALTER TABLE audit_auditevent DISABLE TRIGGER USER")
        for statement in statements:
            cursor.execute(statement)
        cursor.execute("ALTER TABLE audit_auditevent ENABLE TRIGGER USER")


def _first_break() -> tuple[int, str]:
    report = audit.verify_chain()
    assert not report.ok
    return report.breaks[0].seq, report.breaks[0].problem


@pytest.mark.django_db
def test_verify_passes_an_untouched_chain_and_the_command_says_so():
    _append(5)
    out = StringIO()
    call_command("verify_audit_chain", stdout=out)
    assert "audit chain OK: 5 events checked, last seq 5" in out.getvalue()
    call_command("verify_audit_chain", "--from-seq", "3", stdout=out)
    assert AuditEvent.objects.get(seq=1).prev_hash == GENESIS_HASH


@pytest.mark.django_db
def test_verify_finds_an_edited_field():
    _append(5)
    _tamper("UPDATE audit_auditevent SET outcome = 'refused' WHERE seq = 3")
    assert _first_break() == (3, "wrong hash")
    with pytest.raises(CommandError, match="BROKEN at seq 3: wrong hash"):
        call_command("verify_audit_chain", stdout=StringIO())


@pytest.mark.django_db
def test_verify_finds_a_deleted_middle_row():
    _append(5)
    _tamper("DELETE FROM audit_auditevent WHERE seq = 3")
    assert _first_break() == (3, "gap: next row is seq 4")


@pytest.mark.django_db
def test_verify_finds_reordered_rows():
    _append(5)
    _tamper(
        "UPDATE audit_auditevent SET seq = -2 WHERE seq = 2",
        "UPDATE audit_auditevent SET seq = 2 WHERE seq = 3",
        "UPDATE audit_auditevent SET seq = 3 WHERE seq = -2",
    )
    assert _first_break() == (2, "wrong prev_hash")


@pytest.mark.django_db
def test_verify_finds_a_duplicated_seq():
    _append(5)
    columns = (
        "seq, created_at, actor_id, actor_label, action, target_type, target_id, outcome, request_id, ip, details, "
        "prev_hash, hash, key_id"
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'audit_auditevent'::regclass AND contype = 'u'"
        )
        [(unique,)] = cursor.fetchall()
    _tamper(
        f"ALTER TABLE audit_auditevent DROP CONSTRAINT {unique}",
        f"INSERT INTO audit_auditevent ({columns}) SELECT {columns} FROM audit_auditevent WHERE seq = 3",  # noqa: S608
    )
    assert _first_break() == (3, "duplicate seq")


@pytest.mark.django_db
def test_verify_finds_a_hash_forged_with_another_key_and_an_unknown_key_id():
    _append(5)
    row = AuditEvent.objects.get(seq=3)
    forged = audit._row_event(row) | {"outcome": "refused"}
    wrong_key = secrets.token_bytes(32)  # a key not in the ring: whoever does not hold DATA_KEK
    fake = hmac.new(wrong_key, audit.canonical(forged), hashlib.sha256).hexdigest()
    _tamper(f"UPDATE audit_auditevent SET outcome = 'refused', hash = '{fake}' WHERE seq = 3")  # noqa: S608
    assert _first_break() == (3, "wrong hash")
    _tamper("UPDATE audit_auditevent SET key_id = 999 WHERE seq = 2")
    assert _first_break() == (2, "unknown key id 999")


@pytest.mark.django_db
def test_verify_finds_a_cut_tail_through_the_head():
    _append(5)
    _tamper("DELETE FROM audit_auditevent WHERE seq = 5")
    assert _first_break() == (5, "the head names seq 5, the log ends at 4")


@pytest.mark.django_db
def test_audit_anchor_prints_the_head_on_one_line():
    _append(3)
    out = StringIO()
    call_command("audit_anchor", stdout=out)
    [line] = out.getvalue().splitlines()
    head = AuditChainHead.objects.get()
    assert line.startswith("seq=3 at=") and line.endswith(f" head={head.hash}") and line.count("Z") == 1


@pytest.mark.django_db
def test_a_full_rewrite_with_the_key_passes_alone_but_not_against_an_anchor_stored_off_the_server():
    """The documented limit: root on the host plus DATA_KEK can recompute the chain; an anchor line kept elsewhere
    still shows it."""
    _append(5)
    anchor = AuditChainHead.objects.get()  # the owner stored "seq=5 ... head=<hash>" off the server
    _append(2)
    prev = AuditEvent.objects.get(seq=1).hash
    statements = []
    for row in AuditEvent.objects.filter(seq__gte=2).order_by("seq"):
        event = audit._row_event(row) | {"prev_hash": prev}
        if row.seq == 3:
            event["outcome"] = "refused"  # the change the attacker wants
        prev = audit.compute_hash(event)  # recomputed with the real key
        statements.append(
            f"UPDATE audit_auditevent SET outcome = '{event['outcome']}', prev_hash = '{event['prev_hash']}', "  # noqa: S608
            f"hash = '{prev}' WHERE seq = {row.seq}"
        )
    statements += [
        "ALTER TABLE audit_auditchainhead DISABLE TRIGGER USER",
        f"UPDATE audit_auditchainhead SET hash = '{prev}'",  # noqa: S608
        "ALTER TABLE audit_auditchainhead ENABLE TRIGGER USER",
    ]
    _tamper(*statements)
    assert audit.verify_chain().ok  # the chain alone cannot tell
    report = audit.verify_chain(anchor.seq + 1, anchor.hash)
    assert not report.ok and report.breaks[0] == audit.Break(6, "wrong prev_hash")
    with pytest.raises(CommandError, match="BROKEN at seq 6"):
        call_command("verify_audit_chain", "--from-seq", "6", "--prev-hash", anchor.hash, stdout=StringIO())


@RACE
def test_an_append_committed_during_verification_is_not_a_false_break(monkeypatch):
    _append(3)
    original, appended, errors = audit.compute_hash, [], []

    def append_elsewhere():
        try:
            with transaction.atomic():
                audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "meanwhile"})
        except Exception as exc:  # recorded for the assertion
            errors.append(exc)
        finally:
            connection.close()

    def hash_then_append(event):  # the first row is being checked: another connection appends and commits now
        if not appended and threading.current_thread() is threading.main_thread():
            appended.append(True)
            thread = threading.Thread(target=append_elsewhere, name="append-during-verify")
            thread.start()
            thread.join(timeout=30)
        return original(event)

    monkeypatch.setattr(audit, "compute_hash", hash_then_append)
    report = audit.verify_chain()
    assert errors == []
    assert appended == [True]
    # One snapshot: the log and the head both end at seq 3; the append (seq 4) is seen by the next run.
    assert report.ok and report.checked == 3, report
    assert _seqs() == [1, 2, 3, 4]
    later = audit.verify_chain()
    assert later.ok and later.checked == 4, later


# --- (e) key rotation keeps old rows verifiable -------------------------------------------------------------------


@pytest.mark.django_db
def test_rows_signed_with_a_retired_key_still_verify_after_a_rotation(settings):
    old = settings.DATA_KEK
    _append(2)
    settings.DATA_KEK_ID, settings.DATA_KEK = 2, base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    settings.DATA_KEK_RETIRED = f"1:{old}"
    _append(2)
    assert list(AuditEvent.objects.order_by("seq").values_list("key_id", flat=True)) == [1, 1, 2, 2]
    assert audit.verify_chain().ok
    settings.DATA_KEK_RETIRED = ""  # the old key dropped from the ring: its rows can no longer be checked
    assert _first_break() == (1, "unknown key id 1")


# --- (f) the details whitelist ------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field",
    [
        "password",
        "new_password",
        "token",
        "link_token",
        "secret",
        "totp_secret",
        "code",
        "recovery_codes",
        "cookie",
        "session",
        "session_id",
        "email",
        "url",
    ],
)
def test_a_forbidden_detail_field_is_refused_and_nothing_is_written(field):
    with pytest.raises(ValueError, match="must not carry"):
        audit.record("auth.step_up", actor=audit.SYSTEM, details={field: "x"})
    assert not AuditEvent.objects.exists()


@pytest.mark.django_db
def test_an_undeclared_detail_field_or_a_nested_value_is_refused():
    with pytest.raises(ValueError, match="does not declare"):
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"note": "harmless but not declared"})
    with pytest.raises(TypeError):
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": {"nested": "x"}})
    with pytest.raises(ValueError, match="does not declare"):  # refusal codes only on refused events
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"refusal": "x"})
    assert not AuditEvent.objects.exists()


def test_no_catalog_action_declares_a_forbidden_field():
    for action in catalog.actions():
        assert not [field for field in action.details if catalog.forbidden_field(field)], action.key
    for word in ("password", "token", "secret", "code", "cookie", "session_id", "otp", "link", "email"):
        assert catalog.forbidden_field(word), word


@pytest.mark.django_db
def test_a_nested_batch_that_fails_and_is_caught_records_nothing():
    def step(purpose: str) -> None:
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": purpose})

    with transaction.atomic(), audit.batch():
        step("before")
        with pytest.raises(RuntimeError), transaction.atomic(), audit.batch():
            step("undone")
            raise RuntimeError
        step("after")
    # guard: unscoped-ok: test
    assert [row.details["purpose"] for row in AuditEvent.objects.order_by("seq")] == ["before", "after"]


# --- (g) the head lock is the last lock -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_no_row_lock_or_row_change_after_the_head_lock_in_the_same_transaction():
    user, _ = make_user("locker@example.test")
    for late in (
        lambda: StaffUser.objects.select_for_update().get(pk=user.pk),
        lambda: StaffUser.objects.select_for_update(no_key=True).get(pk=user.pk),
        lambda: StaffUser.objects.filter(pk=user.pk).update(name="late"),
    ):
        with pytest.raises(audit.LockOrderViolation), transaction.atomic():
            audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "first"})
            late()
    with transaction.atomic():  # reads, inserts and more events are fine; so is a lock in a later transaction
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "first"})
        assert StaffUser.objects.filter(pk=user.pk).exists()
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "second"})
    with transaction.atomic():
        StaffUser.objects.select_for_update().get(pk=user.pk)
    with transaction.atomic(), audit.batch():  # in a batch, the events wait for the end: a lock in between is fine
        audit.record("auth.step_up", actor=audit.SYSTEM, details={"purpose": "batched"})
        StaffUser.objects.select_for_update().get(pk=user.pk)
    assert StaffUser.objects.get(pk=user.pk).name != "late"
    assert audit.verify_chain().ok and audit.verify_chain().checked == 3


# --- review blockers of PR 4: nothing a person or a client typed reaches the table ---------------------------------


@pytest.mark.django_db
def test_a_client_chosen_request_id_is_never_stored_only_the_server_one():
    from django.http import HttpResponse
    from django.test import RequestFactory

    from core.middleware import RequestIdMiddleware

    session_like = "0123456789abcdef0123456789abcdef"  # the shape of a session id
    seen = {}

    def view(request):
        seen["request"] = request
        return HttpResponse()

    response = RequestIdMiddleware(view)(RequestFactory().get("/", HTTP_X_REQUEST_ID=session_like))
    request = seen["request"]
    assert response["X-Request-ID"] == request.request_id == session_like  # still echoed for correlation
    audit.record("auth.step_up", actor=audit.SYSTEM, request=request, details={"purpose": "x"})
    event = AuditEvent.objects.get()
    assert event.request_id == request.server_request_id and len(event.request_id) == 32
    assert session_like not in str(list(AuditEvent.objects.values_list()))


@pytest.mark.django_db
def test_an_anonymous_lockout_is_not_attributed_to_the_target_account():
    from accounts import services as accounts
    from tests.rbac.conftest import as_request

    staff, _ = make_user("victim@example.test")
    request = as_request(staff)
    for _ in range(10):
        accounts.register_failure(staff, request)
    [event] = AuditEvent.objects.filter(action="auth.lockout")[:1]
    assert (event.actor_id, event.actor_label, event.target_id) == (None, "anonymous", str(staff.pk))
    assert not AuditEvent.objects.filter(action="auth.lockout", actor=staff).exists()


@pytest.mark.django_db
def test_free_text_reasons_and_role_names_are_not_stored():
    for action in ("users.totp_reset", "users.dangerous_wait_cancelled", "grants.dangerous_wait_started"):
        assert "reason" not in catalog.get(action).details and "reason_given" in catalog.get(action).details
    for action in ("roles.created", "roles.updated", "roles.deleted", "host.make_owner"):
        assert not {"name", "name_before", "name_after", "roles_replaced"} & catalog.get(action).details


@pytest.mark.django_db
def test_verify_with_an_anchor_at_the_tip_checks_the_anchor_hash():
    _append(3)
    head = AuditChainHead.objects.get()
    assert audit.verify_chain(head.seq + 1, head.hash).ok
    report = audit.verify_chain(head.seq + 1, "f" * 64)  # a wrong stored anchor, no rows after it
    assert not report.ok
