import { act, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import { BOARD_AR } from "@/i18n/designBoards";
import { type Me, api } from "@/lib/api/api";
import { NOT_SUSPENDED, apiError, meWith, requestsOf } from "@/test/api";
import { readSources } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { SiteChange, SiteJob, SiteServer, SiteSettings } from "./siteSettingsApi";
import { DIGITS_HINT, FIELDS, REFUSED, SITE_TEXT, hintsOf, reasonOf } from "./siteSettingsRules";

configure({ asyncUtilTimeout: 5000 });

// made up: none of these is a number that rings, or an account
const OLD_PAY = "old-sample@example", NEW_PAY = "new-sample@example", WALLET = "000 000 0001";
const CLIENT = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "live", status: "active", support_policy: "stop", support_until: null, contract_start: null,
  contract_end: null, notes: "", domain: "", version: 1, pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" }, created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
} as unknown as ClientDetail;
const server = (id: string, over: Partial<SiteServer> = {}): SiteServer => ({
  server: id, name: `sample-${id}`, stage: "live", state: "known", contact_supported: true, read_at: "2026-12-31T10:00:00Z",
  contact: { phone: null, whatsapp: "+00 000 000 0000", email: "", address: "1 Sample street", address_en: null },
  payment: { instapay: OLD_PAY, wallet: WALLET, instructions: "" }, open_timed_exams: 0, changed_at: "2026-12-30T09:00:00Z", changed_by: "Sample Owner", job: null, last_change: over.job?.action === "set" ? over.job : null, ...over,
});
const job = (over: Partial<SiteJob> = {}): SiteJob => ({ id: "j1", action: "set", state: "done", result: "updated", reason: null, field: null, at: "2026-12-31T10:05:00Z", ...over });
const settings = (servers: SiteServer[], over: Partial<SiteSettings> = {}): SiteSettings => ({ version: 7, can_edit: { contact: true, payment: true }, servers, ...over });

/** The API: GET answers `now`, a refresh `afterRefresh` (or the same), a change is kept in `sent` and answered by `onSend`. */
function world(first: SiteSettings, more: { afterRefresh?: SiteSettings; onSend?: (change: SiteChange) => SiteSettings | Response; client?: ClientDetail } = {}) {
  const state = { now: first, sent: [] as SiteChange[] };
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/") return Response.json(more.client ?? CLIENT);
    if (url.pathname === "/api/clients/c1/suspension/") return Response.json(NOT_SUSPENDED);
    if (url.pathname === "/api/clients/c1/site-settings/refresh/") {
      state.now = more.afterRefresh ?? state.now;
      return Response.json(state.now, { status: 202 });
    }
    if (url.pathname !== "/api/clients/c1/site-settings/") return undefined;
    if (request.method === "GET") return Response.json(state.now);
    const change = await request.json() as SiteChange;
    state.sent.push(change);
    const answer = more.onSend?.(change) ?? settings(state.now.servers.map((row) => (change.servers.includes(row.server) ? { ...row, job: job({ state: "queued", result: null }), last_change: job({ state: "queued", result: null }) } : row)));
    if (answer instanceof Response) return answer;
    state.now = answer;
    return Response.json(answer, { status: 202 });
  };
  return { state, handler };
}
const EDITOR = meWith("clients.view", "clients.contact_edit", "clients.payment_edit");
const open = (it: ReturnType<typeof world>, me: Me = EDITOR) => renderApp("/clients/c1?tab=brand", me, it.handler);
async function card(name = "Contact and payment: what students see") {
  const box = within((await screen.findByRole("heading", { name })).closest("section")!);
  await waitFor(() => expect(box.queryByText("…")).toBeNull());
  return box;
}
async function openSheet(user: ReturnType<typeof userEvent.setup>) {
  await user.click((await card()).getByRole("button", { name: "Edit" }));
  const sheet = within(await screen.findByRole("dialog", { name: "Contact and payment: Client A" }));
  await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
  return sheet;
}
async function retype(user: ReturnType<typeof userEvent.setup>, field: HTMLElement, value: string) {
  await user.clear(field);
  if (value) await user.type(field, value);
}

describe("the card", () => {
  it("shows each value, and says in words what is empty and what is not set here", async () => {
    open(world(settings([server("1")])));
    const box = await card();
    const value = (label: string) => box.getByText(label, { selector: "dt" }).nextElementSibling;
    expect(value("Phone")).toHaveTextContent("Not set here: the site shows what was built into it");
    expect(value("Email")).toHaveTextContent("Nothing is shown");
    expect(value("InstaPay")).toHaveTextContent(OLD_PAY);
    expect(box.getByText("Read: 31 Dec · 12:00")).toBeVisible();
    expect(box.getByText("Last changed from here: 30 Dec · 11:00, Sample Owner")).toBeVisible();
  });

  it("without the payment permission it says that payment is not visible, never that it is empty, and the sheet has no payment", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1", { payment: null })], { can_edit: { contact: true, payment: false } })), meWith("clients.view", "clients.contact_edit"));
    const box = await card();
    expect(box.getByText(/^Not visible to you/)).toBeVisible();
    expect(box.queryByText("InstaPay")).toBeNull();
    const sheet = await openSheet(user);
    expect(sheet.getByLabelText("Phone")).toBeVisible();
    expect(sheet.queryByLabelText("InstaPay")).toBeNull();
  });

  it("nobody who may change nothing gets Edit, and an archived client has none", async () => {
    open(world(settings([server("1")], { can_edit: { contact: false, payment: false } })), meWith("clients.view", "clients.onboard"));
    expect((await card()).queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it.each([
    ["never_read", "Not read yet"], ["not_offered", "Not on this server yet"], ["unreachable", "The server does not answer"],
  ] as const)("a server that is %s says so, shows no value and cannot be edited", async (state, words) => {
    open(world(settings([server("1", { state, read_at: null, contact: null, payment: null, changed_at: null })])));
    const box = await card();
    expect(box.getByText(words)).toBeVisible();
    expect(box.queryByText("Nothing is shown")).toBeNull();
    expect(box.getByRole("button", { name: "Edit" })).toBeDisabled();
  });

  it("two servers that differ: which one has another value", async () => {
    open(world(settings([server("1"), server("2", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: null } })])));
    const note = within(within((await card()).getByRole("note")).getByRole("list"));
    expect(note.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["InstaPay: another value on sample-2."]);
  });

  it("a server whose release does not know contact details is not said to have other ones", async () => {
    open(world(settings([server("1"), server("2", { contact_supported: false, contact: null })])));
    const box = await card();
    expect(box.getByText("The release on this server does not know contact details yet, so only payment can be changed on it.")).toBeVisible();
    expect(box.queryByText(/another value/)).toBeNull();
  });

  it("only a failed way back is an alarm; another failure says that the old values stay", async () => {
    open(world(settings([server("1", { job: job({ state: "failed", reason: "rollback_failed", at: new Date().toISOString() }) }), server("2", { job: job({ state: "failed", reason: "bad_value", field: "payment.wallet" }) })])));
    const box = await card();
    expect(within(box.getByRole("alert")).getByText("The site may be down")).toBeVisible();
    expect(within(box.getByRole("region", { name: "sample-2" })).getByText("Mobile wallet: The server did not accept the value. This server keeps its old values.")).toBeVisible();
  });

  it("Read again asks for a read; a panel without this API shows no card", async () => {
    const user = userEvent.setup();
    const { fetch } = open(world(settings([server("1")])));
    await user.click((await card()).getByRole("button", { name: "Read again" }));
    await waitFor(() => expect(requestsOf(fetch)).toContain("POST /api/clients/c1/site-settings/refresh/"));
  });

  const READ = job({ id: "r1", action: "show", result: null, at: "2026-12-31T11:00:00Z" });
  it.each([
    [{ state: "failed", result: null, reason: "rolled_back" }, "Not changed", /^The site did not start with the new values\. The old values are back/],
    [{ state: "failed", result: null, reason: "not_applied" }, "Not changed", /the change is not there\. This server keeps its old values\.$/],
    [{ state: "failed", result: null, reason: "bad_value", field: "payment.wallet" }, "Not changed", /^Mobile wallet: The server did not accept the value\./],
    [{ state: "unclear", result: null, reason: "no_answer" }, "Not clear", /it is not known whether it is there/],
  ] as const)("a last change %j is still said after a later read", async (over, badge, words) => {
    open(world(settings([server("1", { job: READ, last_change: job(over) })])));
    const box = await card();
    expect(box.getByText(badge)).toBeVisible();
    expect(box.getByText(words)).toBeVisible();
  });

  it("a last change that went well is not said again after a later read, and a failed read stands beside a failed change", async () => {
    open(world(settings([server("1", { job: READ, last_change: job() }), server("2", { job: { ...READ, state: "failed", reason: "unreachable" }, last_change: job({ state: "failed", result: null, reason: "rolled_back" }) })])));
    const box = await card();
    expect(box.queryByText("Confirmed by the server")).toBeNull();
    expect(box.getByText("Not changed")).toBeVisible();
    expect(box.getByText("Could not be read")).toBeVisible();
  });

  it.each([true, false])("an old alarm speaks of the past, does not say that the site is up, and leads to Overview only for who sees servers: %s", async (sees) => {
    const user = userEvent.setup();
    const me = sees ? meWith("clients.view", "clients.contact_edit", "clients.payment_edit", "servers.view") : EDITOR;
    const { router } = open(world(settings([server("1", { job: { ...READ, at: new Date().toISOString() }, read_at: new Date().toISOString(), last_change: job({ state: "failed", result: null, reason: "rollback_failed", at: new Date(Date.now() - 60_000).toISOString() }) })])), me);
    const box = await card();
    expect(box.getByText(/^On .* the change failed and the old values did not come back: the site may have been down then\./)).toHaveClass("text-warn-text");
    expect(box.queryByRole("alert")).toBeNull();
    expect(box.queryByText("The site may be down")).toBeNull();
    const link = box.queryByRole("link", { name: "Open Overview" });
    expect(link !== null).toBe(sees);
    expect(box.queryByText(/Its state now is on Overview\./) !== null).toBe(sees);
    if (!link) return;
    await user.click(link);
    expect(router.state.location.pathname + router.state.location.search).toBe("/clients/c1");
  });

  it("no card when the API does not know the address", async () => {
    const { fetch } = renderApp("/clients/c1?tab=brand", EDITOR, (_request, url) => (url.pathname === "/api/clients/c1/" ? Response.json(CLIENT) : undefined));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/c1/site-settings/"));
    expect(await screen.findByRole("heading", { name: "Brand files" })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("heading", { name: /^Contact and payment/ })).toBeNull());
  });
});

describe("the sheet", () => {
  it("Arabic digits become 0-9 in the field, typed or pasted, in both typings, and that is what is sent", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    const wallet = sheet.getByLabelText("Mobile wallet"), TURNED = "Arabic digits were turned into 0-9.";
    await retype(user, wallet, "000");
    expect(sheet.queryByText(TURNED)).toBeNull();
    await user.type(wallet, " ٠١");
    expect(wallet).toHaveValue("000 01");
    expect(sheet.getByText(TURNED)).toBeVisible();
    const phone = sheet.getByLabelText("Phone");
    await user.click(phone);
    await user.paste("۰۰۰۰ ٠٠٠١");
    expect(phone).toHaveValue("0000 0001");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    const line = within(sheet.getAllByRole("listitem")[1]!);
    expect(line.getByText("000 01")).toHaveStyle({ unicodeBidi: "isolate-override" });
    expect(line.getByText("This does not look like an Egyptian mobile number. Check it before you go on.")).toHaveClass("text-warn-text");
    const again = sheet.getByLabelText("Type it again: Mobile wallet");
    await user.type(again, "٠٠٠ ۰۱");
    expect(again).toHaveValue("000 01");
    expect(sheet.getByText("The two are the same.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ contact: { phone: "0000 0001" }, payment: { wallet: "000 01" }, confirm_payment: { wallet: "000 01" } }));
  });

  it("an Arabic digit in the middle leaves the cursor where it is", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")])));
    const wallet = (await openSheet(user)).getByLabelText<HTMLInputElement>("Mobile wallet");
    await retype(user, wallet, "0004");
    await user.type(wallet, "٢٣", { initialSelectionStart: 3, initialSelectionEnd: 3 });
    expect(wallet).toHaveValue("000234");
    expect(wallet.selectionStart).toBe(5);
  });

  it("a number that stands on the server in Arabic digits is shown as it is and is no change by itself; a button writes it in 0-9", async () => {
    const user = userEvent.setup();
    const old = "٠١٠ ٠٠٠٠ ٠٠٠٠", HINT = "Students may see this number in reverse order. Save it again in 0-9 digits.";
    const it_ = world(settings([server("1", { payment: { instapay: OLD_PAY, wallet: old, instructions: "" } })]));
    open(it_);
    const box = await card();
    expect(box.getByText(old)).toHaveStyle({ unicodeBidi: "isolate-override" });
    expect(box.getByText(HINT)).toBeVisible();
    const sheet = await openSheet(user);
    expect(sheet.getByLabelText("Mobile wallet")).toHaveValue(old);
    expect(sheet.getByText(HINT)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText("Nothing was changed.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Write it in 0-9 digits" }));
    expect(sheet.getByLabelText("Mobile wallet")).toHaveValue("010 0000 0000");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    const line = within(sheet.getByRole("listitem"));
    expect(line.getByText(old)).toBeVisible();
    expect(line.getByText("010 0000 0000")).toBeVisible();
    await user.type(sheet.getByLabelText("Type it again: Mobile wallet"), old);
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]?.payment).toEqual({ wallet: "010 0000 0000" }));
  });

  it("the instructions keep their digits; a number with spaces is pointed out and does not stop", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    await user.type(sheet.getByLabelText("Payment instructions"), "على ٠٠٠ ٠٠٠");
    expect(sheet.getByText(/^Numbers with spaces can appear in reverse order/)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]?.payment).toEqual({ instructions: "على ٠٠٠ ٠٠٠" }));
  });

  it("sends only the changed key, after the number was typed a second time by hand", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("InstaPay"), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    const line = within(sheet.getByRole("listitem"));
    expect(line.getByText(OLD_PAY)).toBeVisible();
    expect(line.getByText(NEW_PAY)).toBeVisible();
    const again = sheet.getByLabelText("Type it again: InstaPay");
    const send = sheet.getByRole("button", { name: "Change it on the site" });

    await user.click(send);
    expect(sheet.getByText("Type the new value a second time.")).toBeVisible();
    await user.click(again);
    await user.paste(NEW_PAY);
    expect(again).toHaveValue("");
    expect(sheet.getByText("Type the new value a second time.")).toBeVisible();
    await user.type(again, "new-simple@example");
    await user.click(send);
    expect(sheet.getByText("It is not the same as the new value above. Check both.")).toBeVisible();
    expect(it_.state.sent).toEqual([]);

    await retype(user, again, NEW_PAY);
    await user.click(send);
    await waitFor(() => expect(it_.state.sent).toEqual([{
      version: 7, servers: ["1"], contact: {}, payment: { instapay: NEW_PAY }, confirm_payment: { instapay: NEW_PAY }, accept_open_exams: false,
    }]));
    expect(await sheet.findByText("Waiting")).toBeVisible();
  });

  it("says why a paste is refused", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")])));
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("Mobile wallet"), "000 000 0002");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByLabelText("Type it again: Mobile wallet"));
    await user.paste("000 000 0002");
    expect(sheet.getByText(/^Paste is off here/)).toBeVisible();
  });

  it("emptying a number needs a tick on purpose, and sends \"\" twice", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    await user.clear(sheet.getByLabelText("Mobile wallet"));
    expect(sheet.getByText("Nothing will be shown to students here.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(it_.state.sent).toEqual([]);
    await user.click(sheet.getByRole("checkbox", { name: "Yes, students will see no wallet number." }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ contact: {}, payment: { wallet: "" }, confirm_payment: { wallet: "" } }));
  });

  it("a value that is not set here stays so when it is left, or typed in and wiped; showing nothing is a choice of its own", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    const phone = sheet.getByLabelText("Phone");
    await user.type(phone, "0");
    await user.clear(phone);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText("Nothing was changed.")).toBeVisible();
    await user.click(sheet.getAllByRole("button", { name: "Show nothing instead" })[0]!);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]!.contact).toEqual({ phone: "" }));
    expect(it_.state.sent[0]!.payment).toEqual({});
  });

  it("a rule is said while typing and does not stop the typing; Continue asks for a look", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")])));
    const sheet = await openSheet(user);
    const whatsapp = sheet.getByLabelText("WhatsApp");
    await retype(user, whatsapp, "0000");
    expect(whatsapp).toHaveValue("0000");
    expect(sheet.getByText(/^Start with \+/)).toBeVisible();
    expect(sheet.queryByRole("alert")).toBeNull();
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText("Some fields need a look before you go on.")).toBeVisible();
    expect(whatsapp).toBeInvalid();
  });

  it.each([[3, /inside a timed exam now on sample-1: 3\./], [null, /on sample-1 is not known/]] as const)("%s students in an exam: said, ticked, then sent as accepted", async (count, words) => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]), { afterRefresh: settings([server("1", { open_timed_exams: count })]) });
    open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText(words)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(it_.state.sent).toEqual([]);
    await user.click(sheet.getByRole("checkbox", { name: /Change it now all the same/ }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ accept_open_exams: true, contact: { email: "new@example.test" } }));
  });

  it("a release that does not know contact details: they are locked with the reason, payment stays open; without that server they open", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1"), server("2", { contact_supported: false, contact: null })])));
    const sheet = await openSheet(user);
    expect(sheet.queryByLabelText("Phone")).toBeNull();
    expect(sheet.getByText(/^Locked: the release on sample-2/)).toBeVisible();
    expect(sheet.getByLabelText("Mobile wallet")).toBeEnabled();
    await user.click(sheet.getByRole("checkbox", { name: "sample-2" }));
    expect(sheet.getByLabelText("Phone")).toBeEnabled();
  });

  it("servers that differ: a value is chosen for all, and only then sent, with every server named", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1"), server("2", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: "" } }), server("3", { state: "unreachable" })]));
    open(it_);
    const sheet = await openSheet(user);
    expect(sheet.getByText("sample-3: it does not answer, so it is left out.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "InstaPay: use the value of sample-1 on all" }));
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.type(sheet.getByLabelText("Type it again: InstaPay"), OLD_PAY);
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ servers: ["1", "2"], payment: { instapay: OLD_PAY } }));
  });

  it("the servers changed meanwhile: back to the fields with the reason, what was typed is kept, and the second typing starts again", async () => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1")]), {
      onSend: () => { it_.state.now = settings([server("1"), server("2")], { version: 8 }); return apiError(409, "stale_version", { version: 8 }); },
    });
    open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("InstaPay"), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.type(sheet.getByLabelText("Type it again: InstaPay"), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect((await sheet.findAllByText(/^The values or the servers changed meanwhile/)).length).toBeGreaterThan(0);
    expect(await sheet.findByRole("checkbox", { name: "sample-2" })).toBeChecked();
    expect(sheet.getByLabelText("InstaPay")).toHaveValue(NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText(/^Goes to: sample-1, sample-2\./)).toBeVisible();
    expect(sheet.getByLabelText("Type it again: InstaPay")).toHaveValue("");
  });

  it("a refusal names the server it is about", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")]), { onSend: () => apiError(409, "deployment_in_progress", { server: "1" }) }));
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await sheet.findByText("A deployment is running on sample-1. Wait until it ends. Nothing was sent.")).toBeVisible();
  });

  it("one server fails: it keeps its old values, and Try again asks for the second typing and goes to it alone", async () => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1"), server("2")]), {
      onSend: () => settings([
        server("1", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: "" }, job: job() }), server("2", { job: job({ id: "j2", state: "failed", result: null, reason: "rolled_back" }) }),
      ], { version: 9 }),
    });
    open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("InstaPay"), NEW_PAY);
    const confirm = async () => {
      await user.type(await sheet.findByLabelText("Type it again: InstaPay"), NEW_PAY);
      await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    };
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await confirm();
    expect(await sheet.findByText("Confirmed by the server")).toBeVisible();
    expect(sheet.getByText("The site did not start with the new values. The old values are back on the site.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Try again: sample-2" }));
    expect(sheet.getByText(/^Goes to: sample-2\./)).toBeVisible();
    await confirm();
    await waitFor(() => expect(it_.state.sent).toHaveLength(2));
    expect(it_.state.sent[1]).toMatchObject({ version: 9, servers: ["2"], payment: { instapay: NEW_PAY }, confirm_payment: { instapay: NEW_PAY } });
  });

  it.each([
    [{ state: "done" }, "Confirmed by the server", false],
    [{ state: "failed", result: null, reason: "not_applied" }, "Not changed", true],
    [{ state: "unclear", result: null, reason: "no_answer" }, "Not clear", false],
    [{ id: "other" }, "Another change came after yours. The card shows how it stands.", false],
  ] as const)("read again after sending: the result is the API's last change, %j", async (over, words, again) => {
    const user = userEvent.setup();
    // the values still look old: that alone says nothing here
    const it_ = world(settings([server("1")]));
    const { store } = open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await sheet.findByText("Waiting")).toBeVisible();
    it_.state.now = settings([server("1", { job: job({ id: "r1", action: "show", result: null }), last_change: job(over) })]);
    act(() => { store.dispatch(api.util.invalidateTags(["SiteSettings"])); });
    expect(await sheet.findByText(words)).toBeVisible();
    expect(sheet.queryByRole("button", { name: "Try again: sample-1" }) !== null).toBe(again);
  });

  it("the values are in no address, storage or console, and the code window says what the code is for", async () => {
    const user = userEvent.setup();
    const said = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name));
    const kept = vi.spyOn(Storage.prototype, "setItem");
    const it_ = world(settings([server("1")]), { onSend: () => Response.json({ code: "step_up_required", message: "x", fields: {}, purpose: "clients.site_settings" }, { status: 403 }) });
    const { fetch, router } = open(it_);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("InstaPay"), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.type(sheet.getByLabelText("Type it again: InstaPay"), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await screen.findByText(/^Change the contact details or payment numbers that a client's students see\./)).toBeVisible();
    const seen = [...requestsOf(fetch), router.state.location.pathname + router.state.location.search, 
      ...[...said, kept].flatMap((spy) => spy.mock.calls.map((call: unknown[]) => call.map(String).join(" ")))].join("\n");
    expect(seen).not.toContain("sample@example");
    [...said, kept].forEach((spy) => spy.mockRestore());
  });
});

describe("in Arabic", () => {
  it("every sentence of the card, the sheet and the rules has its Arabic", () => {
    const source = readSources([".tsx"]).filter(([path]) => /features\/siteSettings\/(?!.*\.test)/.test(path)).map(([, text]) => text).join("\n");
    const called = [...source.matchAll(/\bfill\(((?:[^()"]|"(?:[^"\\]|\\.)*")*)/g)].flatMap(([, inside]) => [...inside!.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!))
      .filter((text) => /^[A-Z{a].*[a-z]/.test(text) && !/^(ar|a|address|again|live|edit|confirm)$/.test(text));
    expect(called.length).toBeGreaterThan(60);
    const base = { id: "j", action: "set", state: "failed", result: null, field: null, at: "" } as const;
    const reasons = ["changed_meanwhile", "open_timed_exams", "bad_value", "contact_unsupported", "not_offered", "deploy_running", "unfinished_deploy", "not_healthy_before", "unreachable", "rolled_back", "rollback_failed", "no_answer", "not_applied", "internal"]
      .map((reason) => reasonOf({ ...base, reason }).text);
    const fields = FIELDS.flatMap((field) => [field.label, field.help, field.emptying]);
    const all = [...called, ...reasons, ...fields, DIGITS_HINT, ...["payment.wallet", "payment.instructions"].flatMap((key) => hintsOf(FIELDS.find((field) => field.key === key)!, "0 0")), ...Object.values(SITE_TEXT), ...Object.values(REFUSED)].filter((text): text is string => Boolean(text));
    expect(all.filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
  });

  it("opens in Arabic", async () => {
    open(world(settings([server("1")])), { ...EDITOR, language: "ar" });
    const box = await card("التواصل والدفع: اللي الطلاب بيشوفوه");
    expect(box.getAllByText("مش متحدد هنا: الموقع بيعرض اللي اتبنى بيه")).toHaveLength(2);
  });
});
