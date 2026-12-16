"""W-2: editing an EXISTING client's brand, auto-merged under the platform's guard (owner 16 Dec 17:11; platform
#220, INBOX_CP 18:23 and 18:41). Everything runs against the FAKE GitHub (tests/onboarding/fake_github.py): no test
reaches the network, and the flag is switched on only inside the tests that need it."""

from __future__ import annotations

import http.client
import json

import pytest
from django.test import Client as DjangoClient

from audit.models import AuditEvent
from core.security import constant_time_equals
from onboarding import brand_edit, brand_edits, brand_form
from onboarding.models import BrandEdit
from rbac import catalog
from rbac.models import RolePermission
from releases import github, tasks

from .conftest import good_values, ico_bytes, make_client, png_bytes, sign_in
from .fake_github import ACTIONS, SOMEONE, FakeGitHub

pytestmark = pytest.mark.django_db

EDITOR = {"clients.brand.edit": "all"}
URL = "/api/brand-edits/"
SLUG = "example-co"
ORIGIN = "https://api.example.test"


def generated_folder(slug=SLUG, values=None, *, origin=ORIGIN) -> dict[str, bytes]:
    """clients/<slug>/ as the platform's generator writes it (new_client.py), made-up content."""
    brand = brand_form.build(slug, values or good_values(), {"logo": "logo.png", "favicon": "favicon.ico"})
    brand["apiOrigin"] = origin
    folder = {
        "brand.json": brand_edit.dump(brand),
        "brand.ts": brand_edit.brand_ts(brand),
        "build.json": brand_edit.dump({"apiOrigin": origin, "errorReportingDsn": None}),
        "Landing.tsx": b"export default function Landing() { return null; }\n",
        "GENERATED": brand_edit.dump({"by": "scripts/new_client.py", "brand": "edtech-brand/1", "landing": None}),
        "i18n/ar.json": b"{}\n",
        "public/student/logo.png": png_bytes(),
        "public/student/favicon.ico": ico_bytes(),
        "public/dashboard/favicon.ico": ico_bytes(),
    }
    return {f"clients/{slug}/{rel}": data for rel, data in folder.items()}


@pytest.fixture
def fake(settings):
    settings.CLIENT_BRAND_EDIT = True
    repo = FakeGitHub()
    repo.refs["main"] = repo.commit({"README.md": b"platform\n", **generated_folder()})
    return repo


@pytest.fixture
def no_network(monkeypatch):
    """Any connection, or any real GitHub client, fails the test."""
    opened = []

    def refuse(*args, **kwargs):
        opened.append(args)
        raise AssertionError("no network in these tests")

    monkeypatch.setattr(http.client, "HTTPSConnection", refuse)
    monkeypatch.setattr(http.client, "HTTPConnection", refuse)
    monkeypatch.setattr(github, "PlatformRepo", refuse)
    return opened


@pytest.fixture
def queued(monkeypatch):
    """Records the bot's wake-ups (send_task by name) instead of sending them to a broker."""
    sent = []
    monkeypatch.setattr(brand_edits, "_kick", lambda: sent.append(brand_edits.TICK_TASK))
    return sent


def edit_of(data) -> BrandEdit:
    return BrandEdit.objects.get(pk=data["id"])  # guard: unscoped-ok: test


def start(actor, client):
    response = actor.send("post", URL, {"client": str(client.pk)})
    assert response.status_code == 201, response.content
    return response.json()


def detail(actor, data):
    response = actor.get(f"{URL}{data['id']}/")
    assert response.status_code == 200, response.content
    return response.json()


def ready_draft(clock, fake, queued, *, actor=None):
    """An editor, a client, its edit read from the fake's main and opened as a draft."""
    actor = actor or sign_in(clock, "editor@example.test", EDITOR)
    client = make_client(SLUG)
    data = start(actor, client)
    brand_edits.tick(fake)
    data = detail(actor, data)
    assert data["state"] == "draft", data
    return actor, client, data


def change(actor, data, values):
    response = actor.send("put", f"{URL}{data['id']}/brand/", {"version": data["version"], "values": values})
    assert response.status_code == 200, response.content
    return response.json()


def preview(actor, data):
    response = actor.send("post", f"{URL}{data['id']}/preview/", {"version": data["version"]})
    assert response.status_code == 200, response.content
    return response.json()


def confirm(actor, clock, data, *, step_up=True):
    if step_up:
        actor.step_up(clock, brand_edits.PURPOSE)
    return actor.send("post", f"{URL}{data['id']}/confirm/", {"version": data["version"]})


def confirmed(clock, fake, queued, values=None):
    """A draft edited, previewed and confirmed (with step-up), then pushed by the bot."""
    actor, client, data = ready_draft(clock, fake, queued)
    data = change(actor, data, values or {"phone": "+20 100 000 0009", "color_accent": "#ffcc00"})
    data = preview(actor, data)
    response = confirm(actor, clock, data)
    assert response.status_code == 200, response.content
    brand_edits.tick(fake)  # the push
    row = edit_of(data)
    assert row.state == BrandEdit.State.WAITING, (row.state, row.reason_code)
    return actor, client, row


def green(fake, row, **kwargs):
    fake.guard_passes(row.pr_number, **kwargs)


# --- the prefilled edit -------------------------------------------------------------------------------------------


def test_the_edit_opens_prefilled_from_the_clients_current_brand_at_the_recorded_tip(
    clock, fake, monkeypatch, django_capture_on_commit_callbacks
):
    sent = []
    monkeypatch.setattr(brand_edits, "_kick", lambda: sent.append(brand_edits.TICK_TASK))
    with django_capture_on_commit_callbacks(execute=True):
        _, _, data = ready_draft(clock, fake, sent)
    assert (
        data["brand"]
        == data["before"]
        == brand_edit.draft_of(json.loads(generated_folder()[f"clients/{SLUG}/brand.json"]))
    )
    assert data["brand"]["phone"] == good_values()["phone"]
    assert edit_of(data).base_sha == fake.refs["main"]
    assert data["assets"]["logo"]["before"] == {"present": True, "suffix": ".png"}
    assert sent == [brand_edits.TICK_TASK]  # the bot was woken at once
    assert fake.writes == []  # reading writes nothing


def test_a_hand_made_client_folder_is_refused_when_read(clock, fake, queued):
    fake.advance_main({f"clients/{SLUG}/GENERATED": None})
    actor = sign_in(clock, "editor@example.test", EDITOR)
    data = start(actor, make_client(SLUG))
    brand_edits.tick(fake)
    data = detail(actor, data)
    assert (data["state"], data["reason_code"]) == ("refused", "hand_made")
    assert fake.writes == []


# --- MUST: a slug or apiOrigin edit is refused before push --------------------------------------------------------


@pytest.mark.parametrize(("key", "code"), [("slug", "slug_locked"), ("apiOrigin", "api_origin_locked")])
def test_a_slug_or_api_origin_edit_is_refused_by_the_api(clock, fake, queued, key, code):
    actor, _, data = ready_draft(clock, fake, queued)
    response = actor.send("put", f"{URL}{data['id']}/brand/", {"version": data["version"], "values": {key: "other"}})
    assert response.status_code == 400 and constant_time_equals(response.json()["code"], code)
    assert fake.writes == []


@pytest.mark.parametrize(
    ("tamper", "code"),
    [
        (lambda brand: brand.update(slug="other-co"), "slug_locked"),
        (lambda brand: brand.update(apiOrigin="https://elsewhere.example.test"), "api_origin_locked"),
    ],
)
def test_a_changed_slug_or_api_origin_is_refused_before_any_push(clock, fake, queued, monkeypatch, tamper, code):
    """Even if the new brand.json came out with another slug or apiOrigin, nothing is pushed."""
    actor, _, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    assert confirm(actor, clock, data).status_code == 200
    edited = brand_edit.edited_brand

    def tampered(*args, **kwargs):
        brand = edited(*args, **kwargs)
        tamper(brand)
        return brand

    monkeypatch.setattr(brand_edit, "edited_brand", tampered)
    brand_edits.tick(fake)
    row = edit_of(data)
    assert row.state == BrandEdit.State.REFUSED and constant_time_equals(row.reason_code, code)
    assert fake.writes == [] and fake.pulls == {}


def test_a_file_outside_the_folder_or_a_protected_one_is_refused_before_push():
    base = brand_edit.Base(SLUG, "a" * 40, "t", {}, {})
    brand = {"slug": SLUG, "apiOrigin": None}
    for rel, code in (
        ("../other/brand.json", "outside_folder"),
        ("landing.json", "protected_file"),
        ("i18n/ar.json", "protected_file"),
        ("scripts/x.py", "outside_folder"),
    ):
        base.texts["brand.json"] = brand_edit.dump(brand)
        with pytest.raises(brand_edit.Refused) as refused:
            brand_edit.refusal(base, brand_edit.Plan(SLUG, brand, {rel: b"x"}))
        assert constant_time_equals(refused.value.code, code)


# --- MUST: clients.brand.edit, no default grant; step-up ----------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "?client={client}"),
        ("post", ""),
        ("get", "{id}/"),
        ("put", "{id}/brand/"),
        ("post", "{id}/assets/logo/"),
        ("get", "{id}/assets/logo/"),
        ("delete", "{id}/assets/logo/"),
        ("post", "{id}/preview/"),
        ("post", "{id}/confirm/"),
        ("post", "{id}/cancel/"),
    ],
)
@pytest.mark.parametrize(
    ("perms", "status"),
    [
        pytest.param(None, 401, id="anonymous"),
        pytest.param({}, 403, id="no-permissions"),
        pytest.param({"clients.onboard": "all", "clients.manage": "all"}, 403, id="onboard-and-manage"),
    ],
)
def test_every_route_needs_clients_brand_edit(clock, settings, method, path, perms, status):
    settings.CLIENT_BRAND_EDIT = True
    client = make_client(SLUG)
    row = BrandEdit.objects.create(client=client, state=BrandEdit.State.DRAFT)
    http = DjangoClient() if perms is None else sign_in(clock, "reader@example.test", perms).client
    response = getattr(http, method)(URL + path.format(id=row.pk, client=client.pk))
    assert response.status_code == status, response.content


def test_brand_edit_permission_has_no_default_grant():
    permission = catalog.get("clients.brand.edit")
    assert permission.scopes == ("all",)
    assert permission.dangerous is True
    assert not RolePermission.objects.filter(permission="clients.brand.edit").exists()


def test_confirm_needs_a_fresh_step_up_every_time(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    response = confirm(actor, clock, data, step_up=False)
    assert response.status_code == 403
    assert (response.json()["code"], response.json()["purpose"]) == ("step_up_required", "clients.brand_edit")
    assert edit_of(data).state == BrandEdit.State.DRAFT
    actor.step_up(clock, "step_up.test")  # a proof for another purpose does not count
    assert confirm(actor, clock, data, step_up=False).status_code == 403
    assert confirm(actor, clock, data).status_code == 200
    assert edit_of(data).state == BrandEdit.State.QUEUED


def test_confirm_needs_the_preview_of_the_current_version(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = change(actor, data, {"phone": "+20 100 000 0009"})
    response = confirm(actor, clock, data)
    assert (response.status_code, response.json()["code"]) == (409, "preview_required")
    data = change(actor, preview(actor, data), {"phone": "+20 100 000 0008"})  # changed after the preview
    assert confirm(actor, clock, data).json()["code"] == "preview_required"


# --- the push -----------------------------------------------------------------------------------------------------


def test_the_push_is_one_commit_on_the_recorded_base_inside_the_folder_from_the_repository_itself(clock, fake, queued):
    base = fake.refs["main"]
    _, _, row = confirmed(clock, fake, queued)
    pull = fake.pulls[row.pr_number]
    head = fake.commits[row.head_sha]
    assert head["parents"] == [base]
    assert pull["head"] == {"ref": f"panel/brand-{SLUG}-1", "sha": row.head_sha, "repo": {"full_name": fake.name}}
    changed = {f["filename"] for f in fake.pull_files(row.pr_number)}
    assert changed == {f"clients/{SLUG}/brand.json", f"clients/{SLUG}/brand.ts"}
    new_brand = json.loads(fake.blobs[head["tree"][f"clients/{SLUG}/brand.json"][1]])
    assert new_brand["contact"]["phone"] == "+20 100 000 0009"
    assert (new_brand["slug"], new_brand["apiOrigin"]) == (SLUG, ORIGIN)
    old = json.loads(generated_folder()[f"clients/{SLUG}/brand.json"])
    assert {k: v for k, v in new_brand.items() if k not in ("contact", "colors")} == {
        k: v for k, v in old.items() if k not in ("contact", "colors")
    }  # nothing but the changed fields
    assert brand_edit.brand_ts(new_brand) == fake.blobs[head["tree"][f"clients/{SLUG}/brand.ts"][1]]


def upload(actor, data, role, name, content):
    from django.core.files.uploadedfile import SimpleUploadedFile

    response = actor.client.post(
        f"{URL}{data['id']}/assets/{role}/?version={data['version']}", {"file": SimpleUploadedFile(name, content)}
    )
    assert response.status_code == 201, response.content
    return response.json()


def test_a_replaced_picture_gets_its_own_file_and_a_file_nobody_names_goes(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = upload(actor, data, "favicon", "new.png", png_bytes())
    data = preview(actor, data)
    assert {(f["path"], f["change"]) for f in data["files"]} == {
        (f"clients/{SLUG}/brand.json", "changed"),
        (f"clients/{SLUG}/brand.ts", "changed"),
        (f"clients/{SLUG}/public/student/favicon.png", "added"),
        (f"clients/{SLUG}/public/dashboard/favicon.png", "added"),
        (f"clients/{SLUG}/public/student/favicon.ico", "removed"),
        (f"clients/{SLUG}/public/dashboard/favicon.ico", "removed"),
    }


def test_a_replaced_logo_keeps_the_file_the_small_mark_still_uses(clock, fake, queued):
    """The generator's brand names the logo for the small mark too: the new logo gets another name, the old file
    stays."""
    actor, _, data = ready_draft(clock, fake, queued)
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
    data = preview(actor, upload(actor, data, "logo", "new.svg", svg))
    assert {(f["path"], f["change"]) for f in data["files"]} == {
        (f"clients/{SLUG}/brand.json", "changed"),
        (f"clients/{SLUG}/brand.ts", "changed"),
        (f"clients/{SLUG}/public/student/logo.svg", "added"),
    }
    brand = brand_edits.plan_of(edit_of(data)).brand
    assert (brand["assets"]["logoDark"], brand["assets"]["iconmark"]) == ("/logo.svg", "/logo.png")


# --- MUST: the guard's status: its creator, its wording, its base -------------------------------------------------


def test_a_status_from_another_creator_is_ignored(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row, creator=SOMEONE)  # the right context and words, posted by a person with write access
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.WAITING
    assert "merge" not in fake.calls
    green(fake, row, creator=ACTIONS)
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.MERGED


@pytest.mark.parametrize(
    "description",
    [
        "not an onboarding PR (nothing enforced); pr #{pr} base {base}",
        "enforced: new client: one new client folder, as generated; pr #{pr} base {base}",
        "enforced: edit of one generated client folder, as generated; pr #{other} base {base}",
    ],
)
def test_only_the_edit_wording_for_this_pull_request_is_trusted(clock, fake, queued, description):
    _, _, row = confirmed(clock, fake, queued)
    text = description.format(pr=row.pr_number, other=row.pr_number + 7, base=fake.refs["main"][:12])
    fake.post_status(row.head_sha, "success", text)
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "guard_not_enforced")
    assert "merge" not in fake.calls


def test_a_stale_base_is_not_merged_but_rebuilt_on_the_new_tip(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    old_pr, old_base = row.pr_number, fake.refs["main"]
    green(fake, row)  # checked against the old base
    new_tip = fake.advance_main({"docs/other.md": b"someone else's change\n"})
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert "merge" not in fake.calls
    assert fake.pulls[old_pr]["state"] == "closed" and not fake.pulls[old_pr]["merged"]
    assert row.state == BrandEdit.State.WAITING and row.pr_number != old_pr and row.rebuilds == 1
    assert row.base_sha == new_tip != old_base
    assert row.branch == f"panel/brand-{SLUG}-2"  # a new branch: the old one is never moved
    assert fake.refs[f"panel/brand-{SLUG}-1"] != fake.refs[f"panel/brand-{SLUG}-2"]
    assert fake.commits[row.head_sha]["parents"] == [new_tip]
    green(fake, row)
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.MERGED


def test_a_rebuild_stops_when_the_clients_folder_moved_meanwhile(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    fake.advance_main({f"clients/{SLUG}/i18n/ar.json": b'{"x": "y"}\n'})
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "base_moved")
    assert "merge" not in fake.calls and len(fake.pulls) == 1


def test_rebuilds_stop_after_a_few(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    for n in range(brand_edits.MAX_REBUILDS + 1):
        green(fake, row)
        fake.advance_main({f"docs/other-{n}.md": b"x\n"})
        brand_edits.tick(fake)
        row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "too_many_rebuilds")
    assert "merge" not in fake.calls


# --- MUST: the merge names the head the status is on --------------------------------------------------------------


def test_the_merge_names_the_head_sha_and_never_rebases(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    brand_edits.tick(fake)
    row.refresh_from_db()
    merges = [w for w in fake.writes if w[0] == "merge"]
    assert merges == [("merge", row.pr_number, row.head_sha, "squash")]
    assert row.state == BrandEdit.State.MERGED and row.merge_sha == fake.refs["main"]


def test_a_merge_with_the_wrong_head_sha_is_refused(clock, fake, queued):
    """Someone pushes to the branch after the guard's status was read: GitHub refuses the merge, the PR stays open."""
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)

    def push_meanwhile(repo):
        pull = repo.pulls[row.pr_number]
        pull["head"]["sha"] = repo.commit({f"clients/{SLUG}/brand.json": b"{}\n"}, pull["head"]["sha"])

    fake.on_merge = push_meanwhile
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "merge_refused")
    assert fake.pulls[row.pr_number]["state"] == "open" and not fake.pulls[row.pr_number]["merged"]


def test_a_head_that_moved_before_the_merge_is_never_merged(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    pull = fake.pulls[row.pr_number]
    pull["head"]["sha"] = fake.commit({f"clients/{SLUG}/brand.json": b"{}\n"}, pull["head"]["sha"])
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "pr_changed")
    assert "merge" not in fake.calls


def test_a_failed_check_or_a_refusing_guard_waits_for_a_person(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    fake.runs_by_sha[row.head_sha] = [{"status": "completed", "conclusion": "failure"}]
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "check_failed")
    assert fake.pulls[row.pr_number]["state"] == "open" and "merge" not in fake.calls


def test_waiting_has_a_deadline(clock, fake, queued, settings):
    _, _, row = confirmed(clock, fake, queued)
    brand_edits.tick(fake)  # no status yet: waits
    row.refresh_from_db()
    assert row.state == BrandEdit.State.WAITING
    BrandEdit.objects.filter(pk=row.pk).update(wait_until=row.created_at)  # the deadline passed
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "timed_out")


# --- MUST: the audit trail is complete and holds no brand value ---------------------------------------------------


def test_the_audit_trail_is_complete_and_has_no_brand_values(clock, fake, queued):
    new_phone, new_colour = "+20 155 555 0123", "#ffcc00"
    actor, _, row = confirmed(clock, fake, queued, {"phone": new_phone, "color_accent": new_colour})
    green(fake, row)
    brand_edits.tick(fake)
    row.refresh_from_db()
    events = list(AuditEvent.objects.filter(target_type="brand_edit", target_id=str(row.pk)).order_by("seq"))
    assert [e.action for e in events] == [
        "brand_edit.requested",
        "brand_edit.base_read",
        "brand_edit.saved",
        "brand_edit.previewed",
        "brand_edit.confirmed",
        "brand_edit.pushed",
        "brand_edit.pr_opened",
        "brand_edit.status_seen",
        "brand_edit.merged",
    ]
    confirm_event = next(e for e in events if e.action == "brand_edit.confirmed")
    assert confirm_event.actor_id == actor.user.pk  # by whom
    assert next(e for e in events if e.action == "brand_edit.pr_opened").details == {"pr": row.pr_number}
    assert next(e for e in events if e.action == "brand_edit.merged").details["merge"] == row.merge_sha
    assert next(e for e in events if e.action == "brand_edit.saved").details["fields"] == ["color_accent", "phone"]
    text = json.dumps([e.details for e in events])
    values = [new_phone, new_colour, *(v for v in good_values().values() if len(v) > 3)]
    assert not [value for value in values if value in text]


def test_a_refusal_is_audited_with_its_reason(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    fake.post_status(row.head_sha, "failure", f"enforced: refused (see the run); pr #{row.pr_number} base x")
    brand_edits.tick(fake)
    event = AuditEvent.objects.filter(action="brand_edit.refused", target_id=str(row.pk)).get()
    assert event.details == {"reason": "guard_refused", "stage": "waiting"}


# --- MUST: the flag OFF means no network call ---------------------------------------------------------------------


def test_with_the_flag_off_nothing_reaches_github(clock, settings, no_network, queued):
    settings.CLIENT_BRAND_EDIT = False
    actor = sign_in(clock, "editor@example.test", EDITOR)
    client = make_client(SLUG)
    response = actor.send("post", URL, {"client": str(client.pk)})
    assert (response.status_code, response.json()["code"]) == (409, "brand_edit_off")
    BrandEdit.objects.create(client=client, state=BrandEdit.State.QUEUED)  # even with an edit waiting
    tasks.brand_edit_tick()
    assert no_network == [] and queued == []
    listing = actor.get(f"{URL}?client={client.pk}").json()
    assert listing["switch"] == {"enabled": False, "reason": brand_edits.OFF_REASON}


def test_with_the_flag_on_but_no_token_the_task_makes_no_connection(clock, settings, monkeypatch):
    settings.CLIENT_BRAND_EDIT = True
    opened = []
    monkeypatch.setattr(http.client, "HTTPSConnection", lambda *a, **k: opened.append(a))
    monkeypatch.delenv(github.BRAND_TOKEN_ENV, raising=False)
    monkeypatch.setenv(github.REPO_ENV, "example-owner/example-platform")
    tasks.brand_edit_tick()
    assert opened == []


def test_an_early_refusal_at_preview_is_audited_and_nothing_is_pushed(clock, fake, queued, monkeypatch):
    actor, _, data = ready_draft(clock, fake, queued)
    data = change(actor, data, {"phone": "+20 100 000 0009"})
    edited = brand_edit.edited_brand
    monkeypatch.setattr(brand_edit, "edited_brand", lambda *a, **k: {**edited(*a, **k), "apiOrigin": None})
    response = actor.send("post", f"{URL}{data['id']}/preview/", {"version": data["version"]})
    assert (response.status_code, response.json()["code"]) == (400, "api_origin_locked")
    event = AuditEvent.objects.filter(action="brand_edit.refused", target_id=data["id"]).get()
    assert event.details == {"reason": "api_origin_locked", "stage": "preview"}
    assert fake.writes == []


def test_the_push_stops_when_the_clients_folder_changed_after_the_preview(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    assert confirm(actor, clock, data).status_code == 200
    fake.advance_main({f"clients/{SLUG}/i18n/ar.json": b'{"x": "y"}\n'})
    brand_edits.tick(fake)
    row = edit_of(data)
    assert row.state == BrandEdit.State.REFUSED and constant_time_equals(row.reason_code, "base_moved")
    assert fake.writes == []


def test_the_push_goes_on_mains_current_tip_when_only_other_folders_moved(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    assert confirm(actor, clock, data).status_code == 200
    tip = fake.advance_main({"docs/other.md": b"x\n"})
    brand_edits.tick(fake)
    row = edit_of(data)
    assert row.state == BrandEdit.State.WAITING and row.base_sha == tip
    assert fake.commits[row.head_sha]["parents"] == [tip]


# --- review #134: a rebuild that fails part way is counted, stopped and tidied up; never retried --------------------


def test_a_rebuild_failing_after_github_made_the_pr_is_counted_stopped_and_never_retried(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    old_pr = row.pr_number
    green(fake, row)
    fake.advance_main({"docs/other.md": b"someone else's change\n"})
    fake.fail["open_pull_after"] = "network"  # the branch is made, GitHub opens the PR, the answer is lost
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "rebuild_failed")
    assert row.rebuilds == 1 and row.attempt == 2 and row.branch == f"panel/brand-{SLUG}-2"
    orphan = max(fake.pulls)
    assert orphan != old_pr and fake.pulls[orphan]["head"]["ref"] == f"panel/brand-{SLUG}-2"
    assert fake.pulls[orphan]["state"] == "closed"  # the panel's own PR (its branch and commit), closed
    assert fake.pulls[old_pr]["state"] == "open"  # the old PR is left for the person
    assert f"panel/brand-{SLUG}-2" in fake.refs  # no branch is ever deleted
    event = AuditEvent.objects.filter(action="brand_edit.refused", target_id=str(row.pk)).get()
    assert event.details == {
        "reason": "rebuild_failed", "stage": "waiting", "pr": old_pr, "branch": f"panel/brand-{SLUG}-2",
        "error": "network", "closed": [orphan],
    }  # fmt: skip
    del fake.fail["open_pull_after"]
    writes, pulls = len(fake.writes), len(fake.pulls)
    for n in range(3):  # later runs: nothing more is pushed or opened
        fake.advance_main({f"docs/more-{n}.md": b"x\n"})
        brand_edits.tick(fake)
    assert len(fake.writes) == writes and len(fake.pulls) == pulls and "merge" not in fake.calls


def test_a_rebuild_failing_before_its_branch_leaves_nothing_to_close_and_stops(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    fake.advance_main({"docs/other.md": b"x\n"})
    fake.fail["create_branch"] = "network"
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "rebuild_failed")
    assert row.rebuilds == 1 and "open_pulls_for" not in fake.calls and "close_pull" not in fake.calls


def test_a_push_failing_after_github_made_the_pr_stops_and_closes_only_its_own_pr(clock, fake, queued):
    actor, _, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    assert confirm(actor, clock, data).status_code == 200
    fake.fail["open_pull_after"] = "network"
    brand_edits.tick(fake)
    row = edit_of(data)
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "push_failed")
    assert [p["state"] for p in fake.pulls.values()] == ["closed"]
    del fake.fail["open_pull_after"]
    brand_edits.tick(fake)
    assert len(fake.pulls) == 1


def test_a_success_followed_by_a_newer_failure_is_never_merged(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    fake.post_status(row.head_sha, "failure", "refused: something the guard found", ACTIONS)  # newer, same workflow
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert "merge" not in fake.calls
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "guard_refused")


def test_a_success_seen_while_checks_ran_then_a_newer_failure_is_never_merged(clock, fake, queued):
    _, _, row = confirmed(clock, fake, queued)
    green(fake, row)
    fake.runs_by_sha[row.head_sha] = [{"status": "in_progress", "conclusion": None}]
    brand_edits.tick(fake)  # the success is seen, the other checks still run: it waits
    row.refresh_from_db()
    assert row.state == BrandEdit.State.WAITING and "merge" not in fake.calls
    fake.post_status(row.head_sha, "failure", "refused: re-run", ACTIONS)
    fake.runs_by_sha[row.head_sha] = [{"status": "completed", "conclusion": "success"}]
    brand_edits.tick(fake)
    row.refresh_from_db()
    assert "merge" not in fake.calls
    assert row.state == BrandEdit.State.NEEDS_PERSON and constant_time_equals(row.reason_code, "guard_refused")


def test_two_confirms_back_to_back_and_a_second_worker_push_exactly_once(clock, fake, queued):
    actor, client, data = ready_draft(clock, fake, queued)
    data = preview(actor, change(actor, data, {"phone": "+20 100 000 0009"}))
    assert confirm(actor, clock, data).status_code == 200
    second = confirm(actor, clock, data)  # the same version again (a double click, another tab)
    assert second.status_code in (409, 428), second.content
    again = actor.send("post", URL, {"client": str(client.pk)})  # a second edit of the same client cannot start
    assert again.status_code == 409 and constant_time_equals(again.json()["code"], "already_editing")
    assert BrandEdit.objects.filter(client=client).count() == 1  # guard: unscoped-ok: test
    row = edit_of(data)
    assert brand_edits._claim(row.pk)  # another worker holds the edit right now
    brand_edits.tick(fake)
    assert fake.writes == []
    brand_edits._release(row.pk)
    brand_edits.tick(fake)
    brand_edits.tick(fake)
    assert [w for w in fake.writes if w[0] in ("commit", "branch", "pull")] == [
        ("commit", fake.commits[edit_of(data).head_sha]["parents"][0]),
        ("branch", f"panel/brand-{SLUG}-1"),
        ("pull", edit_of(data).pr_number),
    ]
