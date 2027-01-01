import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, chooseDay, meWith, page } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";

const NOW = new Date("2027-01-01T10:00:00Z");
beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const ROW = (label: string, stage: string, state = "ok") => ({ server: label, label, state, failure_code: "", checked_at: "2027-01-01T09:00:00Z", stage });
/** The body of GET /go-live/ as backend deployments.golive_views gives it (PR #524). */
const STATE = (over: object = {}) => ({
  stage: "uat", went_live_at: null, offsite_backup_waived: false, record: null, demo_purge: null, can_record_by_hand: true,
  checklist: [{ code: "golive_client_not_active", ok: true }, { code: "client_busy", ok: true }, { code: "golive_no_server", ok: true }, { code: "golive_server_unproven", ok: false }, { code: "golive_scripts_too_old", ok: true }, { code: "offsite_backup_missing", ok: false, owner_may_override: true }],
  demo_data_removed: "no",
  server_checks: [ROW("srv-a", "live")], ...over,
});
const REASON = "The panel could not reach the server; Sample Owner did it over SSH";
const RECORD = { signed_off_on: "2026-12-27", signoff_note: "ok", offsite_backup: "waived", override_reason: REASON, actor: "a@x.test", created_at: "2027-01-01T10:00:00Z", by_hand: true };
const WENT_LIVE = "2026-12-28T12:00:00+02:00";
const RECORDED = STATE({
  stage: "live", went_live_at: WENT_LIVE, offsite_backup_waived: true, checklist: [], server_checks: [], can_record_by_hand: false, record: RECORD,
});
const HOLDER = meWith("clients.view", "servers.view", "clients.go_live");
const OWNER = { ...HOLDER, roles: [{ id: "r1", name: "Owner", is_system: true }] };

type Answer = () => Response | Promise<Response>;
/** The panel's API: `read` answers GET go-live, `record` the POST; the client turns Live once the record was accepted. */
function panel(read: (gets: number, posts: number) => object, record: Answer = () => Response.json(RECORDED)) {
  const seen = { posts: [] as unknown[], gets: 0, live: false };
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/") return Response.json(seen.live ? { ...CLIENT, stage: "live", went_live_at: WENT_LIVE } : CLIENT);
    if (url.pathname === "/api/clients/c1/go-live/record/") {
      seen.posts.push(await request.json());
      const answer = await record();
      vi.setSystemTime(new Date(Date.now() + 1000)); // an answer takes time: a read from before it is older
      seen.live = answer.ok;
      return answer;
    }
    if (url.pathname === "/api/clients/c1/go-live/") {
      if (seen.live) return Response.json(RECORDED);
      const answer = read(++seen.gets, seen.posts.length);
      return answer instanceof Response ? answer : Response.json(answer);
    }
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    return undefined;
  };
  return { handler, seen };
}

const AR = { open: BOARD_AR["Go live"]!, submit: BOARD_AR["Record the go-live"]! };
async function open(language: "en" | "ar" = "en") {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: language === "ar" ? AR.open : "Go live" }));
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByText("srv-a");
  return { user, dialog, submit: () => dialog.getByRole("button", { name: language === "ar" ? AR.submit : "Record the go-live" }) };
}
/** Fills every field but those left out; the texts are typed by their place, so it works in both languages. */
async function fill({ user, dialog }: Awaited<ReturnType<typeof open>>, language: "en" | "ar" = "en", went = "2026-12-28", signed = "2026-12-27") {
  const t = (en: string) => (language === "ar" ? BOARD_AR[en]! : en);
  const [note, reason, slug] = dialog.getAllByRole("textbox") as [HTMLElement, HTMLElement, HTMLElement];
  fireEvent.change(note, { target: { value: "Head teacher, by phone" } });
  fireEvent.change(reason, { target: { value: REASON } });
  fireEvent.change(slug, { target: { value: "client-a" } });
  await user.click(dialog.getByRole("button", { name: t("Go-live date") }));
  await chooseDay(user, went);
  await user.click(dialog.getByRole("button", { name: t("UAT sign-off date") }));
  await chooseDay(user, signed);
  await user.click(dialog.getByRole("checkbox"));
}

describe("a go-live done by hand: who is offered the record", () => {
  it("an Owner, in place of Go live, and the window says first that nothing runs", async () => {
    renderApp("/clients/c1", OWNER, panel(() => STATE()).handler);
    const { dialog, submit } = await open();
    expect(screen.getByRole("dialog")).toHaveAccessibleName("Record a go-live done by hand · Client A");
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription("This only writes down what already happened. Nothing runs on the server.");
    expect(dialog.getByText("The client's servers say they are live, but the client is still in UAT here.")).toBeVisible();
    expect(dialog.getByText("Marked live")).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Go live" })).toBeNull();
    expect(dialog.getByRole("checkbox")).not.toBeChecked();
    expect(submit()).toBeDisabled();
  });

  it.each([[false, 1], [true, 0]])("says beforehand that the client gets the mark for a missing off-site backup, only when one is missing (backup there: %s)", async (ok, times) => {
    renderApp("/clients/c1", OWNER, panel(() => STATE({ checklist: [{ code: "offsite_backup_missing", ok, owner_may_override: true }] })).handler);
    expect((await open()).dialog.queryAllByText(/No recent off-site backup on every server.*“Live without off-site backup”/)).toHaveLength(times);
  });

  it("not another person who may take clients live: the window says that an Owner can", async () => {
    renderApp("/clients/c1", HOLDER, panel(() => STATE()).handler);
    const { dialog } = await open();
    expect(dialog.getByText(/These servers say they are live, but the client is still in UAT: .*srv.*an Owner can record it here/)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Go live" })).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Record the go-live" })).toBeNull();
  });

  it("not while one server of two says it is in UAT", async () => {
    renderApp("/clients/c1", OWNER, panel(() => STATE({ can_record_by_hand: false, server_checks: [ROW("srv-a", "live"), ROW("srv-b", "uat")] })).handler);
    const { dialog } = await open();
    expect(dialog.getByText(/still in UAT: .*srv.*once every server says it is live/)).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Record the go-live" })).toBeNull();
  });

  it("when it is not known, the window points to Check the servers, and their answer brings the record", async () => {
    let asked = false;
    const { handler } = panel(() => (asked ? STATE() : STATE({ can_record_by_hand: false, server_checks: [ROW("srv-a", "", "none")] })));
    renderApp("/clients/c1", OWNER, async (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/check/") { asked = true; return Response.json({}, { status: 202 }); }
      return handler(request, url);
    });
    const { user, dialog } = await open();
    expect(dialog.getByText(/Was the go-live already done by hand\? Press “Check the servers” first/)).toBeVisible();
    fireEvent.change(dialog.getByLabelText(/Sign-off note/), { target: { value: "By phone" } });
    await user.click(dialog.getByRole("button", { name: "Check the servers" }));
    expect(await dialog.findByRole("button", { name: "Record the go-live" })).toBeVisible();
    expect(dialog.getByLabelText(/Sign-off note/)).toHaveValue("By phone"); // typed before
  });

  it("an older panel without the new fields: the go-live window as it was", async () => {
    renderApp("/clients/c1", OWNER, panel(() => STATE({ can_record_by_hand: undefined, server_checks: [{ ...ROW("srv-a", ""), stage: undefined }] })).handler);
    const { dialog } = await open();
    expect(dialog.getByText("Ready")).toBeVisible();
    expect(dialog.getByRole("button", { name: "Go live" })).toBeVisible();
    expect(dialog.queryByText(/by hand/)).toBeNull();
  });

  it("the panel's own go-live that stopped half way keeps Continue, with the record beside it", async () => {
    const demo_purge = { state: "failed", failure_code: "timeout", created_at: "2026-12-28T10:00:00Z", finished_at: "2026-12-28T10:09:00Z", servers: [{ server: "srv-a", label: "srv-a", state: "failed", failure_code: "timeout", marked_live: "yes" }] };
    renderApp("/clients/c1", OWNER, panel(() => STATE({ demo_purge })).handler);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    expect(await screen.findByRole("button", { name: "Continue" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "It was done by hand: record it" }));
    expect(screen.getByRole("button", { name: "Record the go-live" })).toBeVisible();
  });
});

describe("a go-live done by hand: the form", () => {
  it("sends the six fields once, also for two presses in one tick; then the page says Live, the real day, by hand and why", async () => {
    const told = vi.spyOn(toast, "success");
    const { handler, seen } = panel(() => STATE());
    renderApp("/clients/c1", OWNER, handler);
    const form = await open();
    await fill(form);
    const button = form.submit();
    expect(button).toBeEnabled();
    act(() => { button.click(); button.click(); });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen.posts).toEqual([{ confirm: "client-a", went_live_on: "2026-12-28", signed_off_on: "2026-12-27", signoff_note: "Head teacher, by phone", reason: REASON, demo_data_removed: true }]);
    expect(told.mock.calls.map(([text]) => text)).toEqual(["Go-live recorded"]);
    expect(await screen.findByText("Live since")).toBeVisible();
    expect(screen.getByText("28 Dec 2026")).toBeVisible();
    expect(screen.getByText("Recorded by hand")).toBeVisible();
    expect(await screen.findByText(REASON)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  }, 15000);

  it.each([
    ["after today in Cairo", "2027-01-02", "2026-12-27", "The go-live date cannot be in the future."],
    ["before the client was added", "2026-12-01", "2026-11-30", "The go-live date cannot be before the client was added to the panel: 2 Dec 2026."],
    ["before the sign-off", "2026-12-28", "2026-12-29", "The sign-off date cannot be after the go-live date."],
  ])("a go-live day %s is refused at its field", async (_case, went, signed, text) => {
    renderApp("/clients/c1", OWNER, panel(() => STATE()).handler);
    const form = await open();
    await fill(form, "en", went, signed);
    expect(form.dialog.getByText(text)).toBeVisible();
    expect(form.submit()).toBeDisabled();
  }, 15000);

  it("today counts from Cairo's midnight", async () => {
    vi.setSystemTime(new Date("2027-01-01T22:30:00Z")); // 00:30 on 2 January in Cairo
    renderApp("/clients/c1", OWNER, panel(() => STATE()).handler);
    const form = await open();
    await fill(form, "en", "2027-01-02");
    expect(form.submit()).toBeEnabled();
  }, 15000);
});

const invalid = (field: string) => () => apiError(400, "invalid", { fields: { [field]: ["Server words."] } });
const refuse = (status: number, code: string) => () => apiError(status, code);
const ERRORS: [string, Answer, string][] = [
  ["confirm", invalid("confirm"), "Type the client's slug exactly to confirm."],
  ["confirmation_mismatch", refuse(400, "confirmation_mismatch"), "Type the client's slug exactly to confirm."],
  ["went_live_on", invalid("went_live_on"), "Choose a day from the day the client was added to the panel until today."],
  ["signed_off_on", invalid("signed_off_on"), "The sign-off date cannot be after the go-live date."],
  ["signoff_note", invalid("signoff_note"), "Write who signed off and how, in 500 characters at most."],
  ["reason", invalid("reason"), "Write why it was done by hand and by whom, in 500 characters at most."],
  ["demo_data_removed", invalid("demo_data_removed"), "Without this the go-live cannot be recorded."],
  ["a field this screen does not know", invalid("other"), "The go-live was not recorded. Reload the page and try again."],
  ["permission_denied", refuse(403, "permission_denied"), "You do not hold the permission to record a go-live."],
  ["owner_required", refuse(403, "owner_required"), "Only an Owner can record a go-live that was done by hand."],
  ["reader_required", refuse(403, "reader_required"), "You also need to be able to see clients and servers to record a go-live."],
  ["already_live", refuse(409, "already_live"), "This client is already live."],
  ["golive_running", refuse(409, "golive_running"), "Go live is running for this client now, so nothing was recorded. Wait for it to end."],
  ["golive_client_not_active", refuse(409, "golive_client_not_active"), "Only the go-live of an active client can be recorded."],
  ["client_busy", refuse(409, "client_busy"), "A deployment of this client is unfinished or unclear. Settle it before you record the go-live."],
  ["golive_no_server", refuse(409, "golive_no_server"), "The client has no server in service, so there is no go-live to record."],
  ["golive_server_not_live", refuse(409, "golive_server_not_live"), "A server has not said in the last 24 hours that it is live. Press “Check the servers”, then try again."],
  ["a code from later", refuse(409, "a_code_from_later"), "The go-live was not recorded. Reload the page and try again."],
];

describe.each(["en", "ar"] as const)("a go-live done by hand: refusals, in %s", (language) => {
  it.each(ERRORS)("%s has words of its own, and what was typed stays", async (_case, answer, text) => {
    const { handler, seen } = panel(() => STATE(), answer);
    renderApp("/clients/c1", { ...OWNER, language }, handler);
    const form = await open(language);
    await fill(form, language);
    await form.user.click(form.submit());
    const words = language === "ar" ? BOARD_AR[text]! : text;
    expect(words).toBeTruthy();
    expect(await form.dialog.findByRole("alert")).toHaveTextContent(words);
    expect(seen.posts).toHaveLength(1);
    expect(form.dialog.getAllByRole<HTMLInputElement>("textbox").map((box) => box.value)).toEqual(["Head teacher, by phone", REASON, "client-a"]);
    expect(form.dialog.getByRole("checkbox")).toBeChecked();
    expect(form.dialog.queryByText(/Server words|from the server/)).toBeNull();
  }, 15000);
});

describe("a go-live done by hand: the code and a lost answer", () => {
  it("asks for a fresh code (clients.go_live), then sends the same request again", async () => {
    let proven = false;
    const { handler, seen } = panel(() => STATE(), () => (proven ? Response.json(RECORDED) : apiError(403, "step_up_required", { purpose: "clients.go_live" })));
    renderApp("/clients/c1", OWNER, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
      return handler(request, url);
    });
    const form = await open();
    await fill(form);
    await form.user.click(form.submit());
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await form.user.type(stepUp.getByLabelText("Authenticator code"), "246810");
    await form.user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen.posts).toHaveLength(2); // the refused one and its one repeat
  }, 15000);

  it.each<[string, Answer]>([["no network", () => { throw new TypeError("Failed to fetch"); }], ["a 502", () => new Response("<html>", { status: 502 })]])(
    "%s: the state is read again before the button comes back", async (_case, lost) => {
      let answerRead: (answer: Response) => void = () => undefined;
      const { handler, seen } = panel((_gets, posts) => (posts ? new Response() : STATE()), () => { vi.setSystemTime(new Date(NOW.getTime() + 1000)); return lost(); });
      renderApp("/clients/c1", OWNER, async (request, url) => {
        if (url.pathname === "/api/clients/c1/go-live/" && seen.posts.length) return new Promise<Response>((resolve) => { answerRead = resolve; });
        return handler(request, url);
      });
      const form = await open();
      await fill(form);
      await form.user.click(form.submit());
      expect(await form.dialog.findByText("No answer came back, so it is not known whether the go-live was recorded.")).toBeVisible();
      expect(form.submit()).toBeDisabled();
      answerRead(Response.json(STATE()));
      expect(await form.dialog.findByText("The go-live is not recorded yet. You can send it again.")).toBeVisible();
      expect(form.submit()).toBeEnabled();
      expect(seen.posts).toHaveLength(1);
      expect(form.dialog.getByLabelText(/Reason/)).toHaveValue(REASON);
    }, 15000);

  it("a lost answer to a record that was made: the new read finds it and the window closes", async () => {
    const told = vi.spyOn(toast, "success");
    const { handler, seen } = panel((_gets, posts) => (posts ? RECORDED : STATE()), () => new Response("", { status: 504 }));
    renderApp("/clients/c1", OWNER, handler);
    const form = await open();
    await fill(form);
    await form.user.click(form.submit());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(told).toHaveBeenCalledWith("Go-live recorded");
    expect(seen.posts).toHaveLength(1);
  }, 15000);

  it("the new read fails too: the button stays off until a read works", async () => {
    let down = true;
    const { handler } = panel((_gets, posts) => (posts && down ? apiError(500, "server_error") : STATE()), () => new Response("", { status: 504 }));
    renderApp("/clients/c1", { ...OWNER, language: "ar" }, handler);
    const form = await open("ar");
    await fill(form, "ar");
    await form.user.click(form.submit());
    expect(await form.dialog.findByText(BOARD_AR["The checks could not be loaded"]!)).toBeVisible();
    expect(form.submit()).toBeDisabled();
    expect(form.dialog.queryByText(/from the server/)).toBeNull();
    down = false;
    await form.user.click(form.dialog.getByRole("button", { name: BOARD_AR["Try again"]! }));
    await waitFor(() => expect(form.submit()).toBeEnabled());
  }, 15000);
});

describe("a live client's Details", () => {
  const show = (record: object | null, language: "en" | "ar" = "en") => renderApp("/clients/c1", { ...OWNER, language }, async (_request, url) => {
    if (url.pathname === "/api/clients/c1/") return Response.json({ ...CLIENT, stage: "live", went_live_at: WENT_LIVE });
    if (url.pathname === "/api/clients/c1/go-live/") return Response.json({ ...RECORDED, record });
    return url.pathname === "/api/servers/" ? Response.json(page([])) : undefined;
  });

  it("in Arabic: the day, by hand, and the reason", async () => {
    show(RECORD, "ar");
    expect(await screen.findByText(REASON)).toBeVisible();
    expect(screen.getByText("لايف من")).toBeVisible();
    expect(screen.getByText("28 ديسمبر 2026")).toBeVisible();
    expect(screen.getByText("اتسجّل بالإيد")).toBeVisible();
  });

  it("the panel's own go-live, or an older panel's answer, says nothing of by hand", async () => {
    const { fetch } = show({ ...RECORD, by_hand: undefined });
    expect(await screen.findByText("28 Dec 2026")).toBeVisible();
    await waitFor(() => expect(fetch.mock.calls.some(([request]) => request.url.endsWith("/go-live/"))).toBe(true));
    expect(screen.queryByText("Recorded by hand")).toBeNull();
    expect(screen.queryByText(REASON)).toBeNull();
  });
});

describe("the Arabic of this screen", () => {
  const source = readFrontendFile("src/features/fleet/hub/RecordGoLive.tsx");
  const texts = [...source.matchAll(/(?:tx\(|: )"([A-Z][^"]{3,})"/g)].map((match) => match[1]!);

  it("is there for every text, fills the same values, and never puts و right before a Latin letter or a digit", () => {
    expect(texts.length).toBeGreaterThan(25);
    for (const text of texts) {
      expect(BOARD_AR[text], text).toMatch(/[؀-ۿ]/);
      expect(BOARD_AR[text]!.match(/\{\w+\}/g), text).toEqual(text.match(/\{\w+\}/g));
      expect(BOARD_AR[text], text).not.toMatch(/(^|[^\u0621-\u064a])و[A-Za-z0-9{]/);
    }
  });
});
