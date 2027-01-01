import { act, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setupListeners } from "@reduxjs/toolkit/query/react";
import { Profiler, useState } from "react";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import { BOARD_AR } from "@/i18n/designBoards";
import { SITE_AR } from "@/i18n/designBoardsSite";
import { type Me, api } from "@/lib/api/api";
import { NOT_SUSPENDED, apiError, meWith, requestsOf } from "@/test/api";
import { readSources } from "@/test/files";
import { renderApp, renderPart } from "@/test/renderApp";

import { SiteSettingsSheet } from "./SiteSettingsSheet";
import { type SiteChange, type SiteJob, type SiteServer, type SiteSettings, useGetSiteSettingsQuery } from "./siteSettingsApi";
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
  server: id, name: `sample-${id}`, stage: "live", state: "known", unfinished_change: false, read_at: "2026-12-31T10:00:00Z",
  contact: { phone: null, whatsapp: "+00 000 000 0000", email: "", address: "1 Sample street", address_en: null },
  payment: { instapay: OLD_PAY, wallet: WALLET, instructions: "" }, open_timed_exams: 0, changed_at: "2026-12-30T09:00:00Z", changed_by: "Sample Owner", job: null, last_change: over.job?.action === "set" ? over.job : null, ...over,
});
const job = (over: Partial<SiteJob> = {}): SiteJob => ({ id: "j1", action: "set", state: "done", result: "updated", reason: null, field: null, at: "2026-12-31T10:05:00Z", ...over });
/** The API's answer for a server whose newest read failed: the values and their time stay, the rest is not known (its tests, "says_why_and_keeps_the_old_values"). */
const failedRead = (id: string, reason: string, over: Partial<SiteServer> = {}) => server(id, {
  state: reason === "not_offered" ? "not_offered" : "unreachable", unfinished_change: null, open_timed_exams: null,
  job: job({ id: "r1", action: "show", state: "failed", result: null, reason }), ...over,
});
const NO_VALUES = { read_at: null, contact: null, payment: null, changed_at: null, changed_by: null, unfinished_change: null, open_timed_exams: null };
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
    ["never_read", "Not read yet"], ["not_offered", "Not on this server yet"], ["unreachable", "Could not be read"],
  ] as const)("a server that is %s says so, shows no value and cannot be edited", async (state, words) => {
    open(world(settings([server("1", { ...NO_VALUES, state })])));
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
    [{ state: "unclear", result: null, reason: "no_answer" }, "Not known yet", /it is not known yet whether the change is there/],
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
    const { router } = open(world(settings([server("1", { job: { ...READ, at: new Date().toISOString() }, read_at: new Date().toISOString(), last_change: job({ state: "failed", result: null, reason: "rollback_failed", at: new Date(Date.now() - 3_660_000).toISOString() }) })])), me);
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

  /** As the API does it: the way back fails, and it reads the server by itself a second later. */
  const DOWN = () => {
    const change = job({ state: "failed", result: null, reason: "rollback_failed", at: new Date(Date.now() - 1_000).toISOString() });
    return server("1", { last_change: change, job: { ...READ, at: new Date().toISOString() }, read_at: new Date().toISOString() });
  };
  it.each(BOTH)("the API's own read right after a failed way back does not end the alarm: on the card and in the sheet (%s)", async (language) => {
    const { say } = speaks(language);
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1")]), { onSend: () => settings([{ ...DOWN(), last_change: { ...DOWN().last_change!, state: "running", reason: null } }]) });
    const { store } = open(it_, { ...EDITOR, language });
    const box = await card(say("Contact and payment: what students see"));
    await user.click(box.getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(next);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    expect(await sheet.findByText(say("Changing now"))).toBeVisible();
    it_.state.now = settings([DOWN()]);
    act(() => { store.dispatch(api.util.invalidateTags(["SiteSettings"])); });
    const WORDS = `${say("The site did not start with the new values, and the old ones did not come back either. The site may be down.")} ${say("Call whoever looks after the servers now, and open the site to check it.")}`;
    for (const place of [sheet, box]) {
      const alarm = within(await place.findByRole("alert", { hidden: true }));
      expect(alarm.getByText(say("The site may be down"))).toBeInTheDocument();
      expect(alarm.getByText(WORDS)).toBeInTheDocument();
      expect(place.queryByText(say("The change failed"))).toBeNull();
    }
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

  it("a number pasted with marks nobody sees: the field, the confirmation and the request hold the cleaned one", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")]));
    open(it_);
    const sheet = await openSheet(user);
    const paste = async (label: string, text: string) => { const field = sheet.getByLabelText(label); await user.clear(field); await user.click(field); await user.paste(text); return field; };
    expect(await paste("Mobile wallet", "\u202a\u061c\u200f٠١٠ 0000\u200b 0002\u202c\ufeff")).toHaveValue("010 0000 0002");
    expect(sheet.getByText("Arabic digits were turned into 0-9.")).toBeVisible();
    expect(await paste("WhatsApp", "\u2066+999 000\u200d 000 0001\u2069")).toHaveValue("+999 000 000 0001");
    expect(sheet.getAllByText("Hidden marks that came with the text were taken out.")).toHaveLength(2);
    expect(await paste("Email", "\u200enew@example.test\u200c")).toHaveValue("new@example.test");
    expect(await paste("Phone", "\u200e0000 0001\u2060")).toHaveValue("0000 0001");
    expect(await paste("InstaPay", `\u200e${NEW_PAY}\u200e`)).toHaveValue(NEW_PAY);
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    expect(sheet.getByText("010 0000 0002").textContent).toBe("010 0000 0002");
    expect(sheet.getByText(NEW_PAY).textContent).toBe(NEW_PAY);
    await user.type(sheet.getByLabelText("Type it again: InstaPay"), NEW_PAY);
    const again = sheet.getByLabelText("Type it again: Mobile wallet");
    await user.type(again, "\u200f010 0000 0002");
    expect(again).toHaveValue("010 0000 0002");
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({
      contact: { phone: "0000 0001", whatsapp: "+999 000 000 0001", email: "new@example.test" }, payment: { wallet: "010 0000 0002", instapay: NEW_PAY }, confirm_payment: { wallet: "010 0000 0002", instapay: NEW_PAY },
    }));
  });

  it("a hidden mark in front of the cursor does not move it", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")])));
    const wallet = (await openSheet(user)).getByLabelText<HTMLInputElement>("Mobile wallet");
    await retype(user, wallet, "0004");
    wallet.setSelectionRange(3, 3);
    await user.paste("\u200f2\u200f3");
    expect(wallet).toHaveValue("000234");
    expect(wallet.selectionStart).toBe(5);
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

  it("servers that differ: a value is chosen for all, and only then sent, to the one that has another", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1"), server("2", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: "" } }), failedRead("3", "unreachable")]));
    open(it_);
    const sheet = await openSheet(user);
    expect(sheet.getByText("sample-3: it could not be read, so it is left out. There was no connection to the server.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "InstaPay: use the value of sample-1 on all" }));
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.type(sheet.getByLabelText("Type it again: InstaPay"), OLD_PAY);
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ servers: ["2"], payment: { instapay: OLD_PAY } }));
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
    [{ state: "unclear", result: null, reason: "no_answer" }, "Not known yet", false],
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

const BOTH = ["en", "ar"] as const;
/** The sentence as the person reads it; the marks around a name in Arabic are not compared. */
const plainText = (text: string) => text.replace(/[\u2066-\u2069]/g, "").replace(/\s+/g, " ").trim();
function speaks(language: "en" | "ar") {
  const say = (text: string, values: Record<string, string> = {}) => {
    if (language === "ar") expect(Object.hasOwn(BOARD_AR, text), text).toBe(true);
    const words = language === "ar" ? BOARD_AR[text]! : text.replace(/ · (section|state|control|rule)$/, "");
    return plainText(words.replace(/\{(\w+)\}/g, (_, key: string) => values[key]!));
  };
  const is = (text: string, values?: Record<string, string>) => { const words = say(text, values); return (content: string) => plainText(content) === words; };
  const has = (text: string, values?: Record<string, string>) => { const words = say(text, values); return (_: string, element: Element | null) => element?.children.length === 0 && plainText(element.textContent).includes(words); };
  return { say, is, has };
}

describe.each(BOTH)("a change that was cut off (%s)", (language) => {
  const { say, is, has } = speaks(language);
  const me = (...keys: string[]): Me => ({ ...meWith("clients.view", ...(keys.length > 0 ? keys : ["clients.contact_edit", "clients.payment_edit"])), language });
  const CUT = "An earlier change on this server was cut off. The values here are those in its file. The site may still run with the ones before.";
  const WHO = "Only a person who may change both the contact details and the payment numbers can finish it or correct it.";
  const cutOff = (id: string, over: Partial<SiteServer> = {}) => server(id, { unfinished_change: true, ...over });
  const named = () => card(say("Contact and payment: what students see"));
  const dialog = async (title: string, name = "sample-1") => within(await screen.findByRole("dialog", { name: is(title, { server: name }) }));
  const ready = (button: HTMLElement) => waitFor(() => expect(button).toBeEnabled());

  it("says so on that server's line only, with two ways on", async () => {
    open(world(settings([cutOff("1"), server("2")])), me());
    const box = await named();
    expect(box.getAllByText(is(CUT))).toHaveLength(1);
    const line = within(box.getByRole("region", { name: "sample-1" }));
    expect(line.getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) })).toBeEnabled();
    expect(line.getByRole("button", { name: is("Correct the change: {server}", { server: "sample-1" }) })).toBeEnabled();
    expect(box.queryByText(is(WHO))).toBeNull();
  });

  it.each([false, null])("%s says nothing and closes nothing", async (unfinished_change) => {
    open(world(settings([server("1", { unfinished_change })])), me());
    const box = await named();
    expect(box.queryByText(is(CUT))).toBeNull();
    expect(box.getByRole("button", { name: say("Edit") })).toBeEnabled();
  });

  it.each([["contact", { contact: true, payment: false }], ["payment", { contact: false, payment: true }]] as const)("with the %s permission alone: no button, but who can do it", async (block, can_edit) => {
    open(world(settings([cutOff("1")], { can_edit })), me(`clients.${block}_edit`));
    const box = await named();
    expect(box.getByText(is(CUT))).toBeVisible();
    expect(box.getByText(is(WHO))).toBeVisible();
    expect(within(box.getByRole("region", { name: "sample-1" })).queryByRole("button")).toBeNull();
    expect(box.getByRole("button", { name: say("Edit") })).toBeDisabled();
  });

  it("Finish: shows every value that comes into force, then sends no key, to that server alone", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1"), server("2")]));
    const { store } = open(it_, me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    for (const field of FIELDS) expect(sheet.getByText(say(field.label), { selector: "dt" })).toBeVisible();
    for (const value of [OLD_PAY, WALLET, "+00 000 000 0000", "1 Sample street"]) expect(sheet.getByText(value)).toBeVisible();
    const send = sheet.getByRole("button", { name: say("Finish the change") });
    await ready(send);
    await user.click(send);
    await waitFor(() => expect(it_.state.sent).toEqual([{ version: 7, servers: ["1"], contact: {}, payment: {}, confirm_payment: {}, accept_open_exams: false }]));
    expect(await sheet.findByText(say("Waiting · state"))).toBeVisible();
    it_.state.now = settings([server("1", { job: job({ result: "finished" }) }), server("2")]);
    act(() => { store.dispatch(api.util.invalidateTags(["SiteSettings"])); });
    expect(await sheet.findByText(say("The change was finished"))).toBeVisible();
  });

  it("Finish that stopped: it says so, and Try again shows every value again before it sends", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1")]), { onSend: () => settings([cutOff("1", { job: job({ state: "failed", result: null, reason: "deploy_running" }) })]) });
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    const press = async () => { const send = await sheet.findByRole("button", { name: say("Finish the change") }); await ready(send); await user.click(send); };
    await press();
    expect(await sheet.findByText(`${say("A deployment or another change is at work on this server. Wait until it ends.")} ${say("This change did not touch the server.")}`)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: `${say("Try again")}: sample-1` }));
    expect(sheet.getByText(WALLET)).toBeVisible();
    await press();
    await waitFor(() => expect(it_.state.sent).toHaveLength(2));
    expect(it_.state.sent[1]).toMatchObject({ servers: ["1"], contact: {}, payment: {} });
  });

  it("an archived client: it is said, and nobody is offered a way on", async () => {
    open(world(settings([cutOff("1")]), { client: { ...CLIENT, status: "archived" } as ClientDetail }), me());
    const box = await named();
    expect(box.getByText(is(CUT))).toBeVisible();
    expect(box.queryByText(is(WHO))).toBeNull();
    expect(within(box.getByRole("region", { name: "sample-1" })).queryByRole("button")).toBeNull();
  });

  it("Finish: students in an exam are said and ticked first", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1", { open_timed_exams: 2 })]));
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    const send = sheet.getByRole("button", { name: say("Finish the change") });
    await ready(send);
    await user.click(send);
    expect(it_.state.sent).toEqual([]);
    await user.click(sheet.getByRole("checkbox"));
    await user.click(send);
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ accept_open_exams: true, contact: {}, payment: {} }));
  });

  it("Finish: a value that moved under the dialog is looked at before anything is sent", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1")]), { afterRefresh: settings([cutOff("1", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: "" } })], { version: 8 }) });
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    expect(await sheet.findByText(NEW_PAY)).toBeVisible();
    const send = sheet.getByRole("button", { name: say("Finish the change") });
    expect(sheet.getByText(has("The values or the servers changed meanwhile. The new ones are shown now: look, then go on."))).toBeVisible();
    expect(send).toBeDisabled();
    await user.click(sheet.getByRole("button", { name: say("I have looked at them") }));
    await ready(send);
    await user.click(send);
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ version: 8, payment: {} }));
  });

  it("Finish: nothing to finish any more, so nothing can be sent", async () => {
    const user = userEvent.setup();
    open(world(settings([cutOff("1")]), { afterRefresh: settings([server("1")]) }), me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    expect(await sheet.findByText(has("No change is cut off on this server any more, so there is nothing to finish."))).toBeVisible();
    expect(sheet.getByRole("button", { name: say("Finish the change") })).toBeDisabled();
  });

  it("Correct: the file's values to edit, then old and new and every other value that comes into force, to that server alone", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1"), server("2")]));
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: is("Correct the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Correct the change: {server}");
    expect(sheet.queryByRole("checkbox")).toBeNull(); // no other server to choose
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await ready(next);
    expect(sheet.getByLabelText(say("InstaPay"))).toHaveValue(OLD_PAY);
    await user.click(next);
    expect(sheet.getByText(has("Nothing was changed. To bring these values into force as they are, close this and choose Finish the change."))).toBeVisible();
    await retype(user, sheet.getByLabelText(say("InstaPay")), NEW_PAY);
    await user.click(next);
    expect(sheet.getByText(NEW_PAY)).toBeVisible();
    expect(sheet.getByText(say("In the file"), { selector: "dt" })).toBeVisible();
    const rest = within(sheet.getByRole("region", { name: say("Also comes into force") }));
    for (const field of FIELDS) expect(rest.queryByText(say(field.label), { selector: "dt" }) === null).toBe(field.key === "payment.instapay");
    expect(rest.getByText(WALLET)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    expect(it_.state.sent).toEqual([]);
    await user.type(sheet.getByLabelText(is("Type it again: {field}", { field: say("InstaPay") })), NEW_PAY);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent).toEqual([{ version: 7, servers: ["1"], contact: {}, payment: { instapay: NEW_PAY }, confirm_payment: { instapay: NEW_PAY }, accept_open_exams: false }]));
  });

  it("from Finish to Correct, when a value there is wrong", async () => {
    const user = userEvent.setup();
    open(world(settings([cutOff("1")])), me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    await user.click((await dialog("Finish the change: {server}")).getByRole("button", { name: say("Correct it") }));
    expect((await dialog("Correct the change: {server}")).getByLabelText(say("Mobile wallet"))).toHaveValue(WALLET);
  });

  it("the normal form leaves that server out and says so", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([cutOff("1"), server("2"), server("3", { unfinished_change: null })]));
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog", { name: is("Contact and payment: {client}", { client: "Client A" }) }));
    expect(sheet.getByText(is("{server}: an earlier change there was cut off, so it is left out. Finish it or correct it on its own line.", { server: "sample-1" }))).toBeVisible();
    expect(sheet.getAllByRole("checkbox").map((box) => (box as HTMLElement).id).length).toBe(2);
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await ready(next);
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(next);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent[0]!.servers).toEqual(["2", "3"]));
  });

  it("409 unfinished_change: names the server, goes back to the fields, and that server is then left out", async () => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1"), server("2")]), {
      onSend: () => { it_.state.now = settings([cutOff("1"), server("2")]); return apiError(409, "unfinished_change", { server: "1" }); },
    });
    open(it_, me());
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await ready(next);
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(next);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    expect(await sheet.findByText(has("An earlier change on {server} was cut off. Nothing was sent. Finish it or correct it on its own line first.", { server: "sample-1" }))).toBeVisible();
    expect(await sheet.findByText(is("{server}: an earlier change there was cut off, so it is left out. Finish it or correct it on its own line.", { server: "sample-1" }))).toBeVisible();
    expect(sheet.getByLabelText(say("Email"))).toHaveValue("new@example.test");
  });

  it("403 on such a server says who can", async () => {
    const user = userEvent.setup();
    open(world(settings([cutOff("1")]), { onSend: () => apiError(403, "permission_denied", { block: "contact" }) }), me());
    await user.click((await named()).getByRole("button", { name: is("Finish the change: {server}", { server: "sample-1" }) }));
    const sheet = await dialog("Finish the change: {server}");
    const send = sheet.getByRole("button", { name: say("Finish the change") });
    await ready(send);
    await user.click(send);
    expect(await sheet.findByText(has(WHO))).toBeVisible();
  });

  it("a finished change is called finished, never unchanged", async () => {
    open(world(settings([server("1", { job: job({ result: "finished" }) })])), me());
    const box = await named();
    expect(box.getByText(say("The change was finished"))).toBeVisible();
    expect(box.queryByText(say("It already had these values"))).toBeNull();
  });

  it.each([
    ["unfinished_change", "An earlier change on this server was cut off, so this one stopped. Finish that one or correct it, on this server's own line.", "This change did not touch the server."],
    ["config", "The settings file on the server is broken, or its site does not answer. Somebody has to look at the server.", "This server keeps its old values."],
  ])("the reason %s has its words", async (reason, words, site) => {
    open(world(settings([server("1", { job: job({ state: "failed", result: null, reason }) })])), me());
    expect((await named()).getByText(`${say(words)} ${say(site)}`)).toBeVisible();
  });

  it("new values in the file with the change still cut off stay unclear: the card adds nothing of its own", async () => {
    open(world(settings([cutOff("1", { job: job({ id: "r1", action: "show", result: null }), last_change: job({ state: "unclear", result: null, reason: "no_answer" }) })])), me());
    const box = await named();
    expect(box.getByText(say("Not known yet"))).toBeVisible();
    expect(box.getByText(is(CUT))).toBeVisible();
    expect(box.queryByText(say("Confirmed by the server"))).toBeNull();
  });

  it("an older release is one state for both blocks: nothing to read or change", async () => {
    open(world(settings([server("1", { state: "not_offered", contact: null, payment: null, unfinished_change: null, read_at: null })])), me());
    const box = await named();
    expect(box.getByText(say("Not on this server yet"))).toBeVisible();
    expect(box.getByRole("button", { name: say("Edit") })).toBeDisabled();
    expect(box.queryByText(say("Phone"))).toBeNull();
  });
});

describe.each(BOTH)("the read half as the API has it (%s)", (language) => {
  const { say, is } = speaks(language);
  const me = (...keys: string[]): Me => ({ ...meWith("clients.view", ...keys), language });
  const BIG = 2 ** 48 - 1; // the API's version: a large number that is no counter
  const named = () => card(say("Contact and payment: what students see"));
  const reads = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.endsWith("/refresh/"));

  it("without either edit permission: the values last read stand there, and nothing ever asks for a read", async () => {
    const { fetch } = open(world(settings([server("1", { payment: null })], { version: BIG, can_edit: { contact: false, payment: false } })), me("clients.onboard"));
    const box = await named();
    expect(box.getByText("1 Sample street")).toBeVisible();
    expect(box.getByText(/31/, { selector: "span" })).toBeVisible();
    expect(box.queryByRole("button")).toBeNull();
    expect(reads(fetch)).toEqual([]);
  });

  it("such a person is not told to press a button that is not there", async () => {
    open(world(settings([server("1", { ...NO_VALUES, state: "never_read" })], { can_edit: { contact: false, payment: false } })), me("clients.onboard"));
    const box = await named();
    expect(box.getByText(is("Nobody has read this server yet, so what students see is not known here."))).toBeVisible();
    expect(box.queryByText(is("Nobody has read this server yet, so what students see is not known here. Press Read again."))).toBeNull();
  });

  it("an archived client is not read either: the API refuses it", async () => {
    const { fetch } = open(world(settings([server("1")]), { client: { ...CLIENT, status: "archived" } as ClientDetail }), me("clients.contact_edit", "clients.payment_edit"));
    expect((await named()).queryByRole("button")).toBeNull();
    expect(reads(fetch)).toEqual([]);
  });

  it.each([["clients.contact_edit", { contact: true, payment: false }], ["clients.payment_edit", { contact: false, payment: true }]] as const)("with %s alone a read can be asked for", async (key, can_edit) => {
    const user = userEvent.setup();
    const { fetch } = open(world(settings([server("1")], { can_edit })), me(key));
    await user.click((await named()).getByRole("button", { name: say("Read again") }));
    await waitFor(() => expect(reads(fetch)).toHaveLength(1));
  });

  const NO_CONNECTION = "There was no connection to the server.";
  it.each([
    ["deploy_running", "A deployment or a change is at work there. Read it again in a minute."],
    ["config", "The settings file on the server is broken, or its site does not answer. Somebody has to look at the server."],
    ["unreachable", NO_CONNECTION],
    ["no_answer", "The server did not give a whole answer."],
    ["internal", "The server could not be read."],
    ["something_new", "The server could not be read."],
  ])("a read that failed with %s says just that, beside the values of the last read", async (reason, words) => {
    open(world(settings([failedRead("1", reason)])), me("clients.contact_edit", "clients.payment_edit"));
    const box = await named();
    expect(box.getByText(say(words))).toBeVisible();
    expect(box.getAllByText(say("Could not be read · state"))).toHaveLength(1);
    expect(box.queryByText(say(NO_CONNECTION)) !== null).toBe(reason === "unreachable");
    expect(box.getByText(OLD_PAY)).toBeVisible();
    expect(box.getByText(is("These are the values of the last read. They may have changed since."))).toBeVisible();
    expect(box.getByRole("button", { name: say("Edit") })).toBeDisabled();
  });

  it("the sheet's own read fails: it says why, and there is nothing to send", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")]), { afterRefresh: settings([failedRead("1", "deploy_running")]) }), me("clients.contact_edit", "clients.payment_edit"));
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const words = `${say("{server}: it could not be read, so it is left out.", { server: "sample-1" })} ${say("A deployment or a change is at work there. Read it again in a minute.")}`;
    expect(await sheet.findByText((content) => plainText(content) === words)).toBeVisible();
    expect(sheet.getByRole("button", { name: say("Continue · control") })).toBeDisabled();
  });

  it("any other version is another one, also a smaller one", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1")], { version: BIG }));
    const { store } = open(it_, me("clients.contact_edit", "clients.payment_edit"));
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(next);
    it_.state.now = settings([server("1", { payment: { instapay: NEW_PAY, wallet: WALLET, instructions: "" } })], { version: 12 });
    act(() => { store.dispatch(api.util.invalidateTags(["SiteSettings"])); });
    expect(await sheet.findByText(is("The values or the servers changed meanwhile. The new ones are shown now: look, then go on."))).toBeVisible();
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent[0]?.version).toBe(12));
  });

  it("no server is set up yet: one clear sentence, no button", async () => {
    const { fetch } = open(world(settings([])), me("clients.contact_edit", "clients.payment_edit"));
    const box = await named();
    expect(box.getByText(is("No server of this client is set up yet, so there is nothing to show. Its values appear here once one is."))).toBeVisible();
    expect(box.queryByRole("button")).toBeNull();
    expect(reads(fetch)).toEqual([]);
  });
});

describe.each(BOTH)("the write half as the API has it (%s)", (language) => {
  const { say, is, has } = speaks(language);
  const me: Me = { ...EDITOR, language };
  const named = () => card(say("Contact and payment: what students see"));
  const openForm = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(sheet.getByRole("button", { name: say("Continue · control") })).toBeEnabled());
    return sheet;
  };
  const sendEmail = async (user: ReturnType<typeof userEvent.setup>, sheet: Awaited<ReturnType<typeof openForm>>) => {
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
  };

  it("409 never_read: names the server, offers to read it, and what was typed stays", async () => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1")]), {
      onSend: () => { it_.state.now = settings([server("1", { ...NO_VALUES, state: "never_read" })]); return apiError(409, "never_read", { server: "1" }); },
    });
    const { fetch } = open(it_, me);
    const sheet = await openForm(user);
    await sendEmail(user, sheet);
    expect(await sheet.findByText(has("{server} was never read, so nothing was sent. Read it first: what you typed stays here.", { server: "sample-1" }))).toBeVisible();
    it_.state.now = settings([server("1")]);
    const before = requestsOf(fetch).filter((line) => line.endsWith("/refresh/")).length;
    await user.click(sheet.getByRole("button", { name: say("Read again") }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line.endsWith("/refresh/"))).toHaveLength(before + 1));
    expect(await sheet.findByLabelText(say("Email"))).toHaveValue("new@example.test");
    expect(sheet.queryByText(has("{server} was never read, so nothing was sent. Read it first: what you typed stays here.", { server: "sample-1" }))).toBeNull();
  });

  it("400 servers: one is no longer this client's; the list is read again and what was typed stays", async () => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1"), server("2")]), {
      onSend: () => { it_.state.now = settings([server("1")], { version: 3 }); return apiError(400, "invalid_input", { fields: { servers: ["Choose servers of this client."] } }); },
    });
    open(it_, me);
    const sheet = await openForm(user);
    await sendEmail(user, sheet);
    expect(await sheet.findByText(has("One of these servers is no longer this client's. Nothing was sent. The list is a new one now: look, then go on."))).toBeVisible();
    await waitFor(() => expect(sheet.queryByText("sample-2")).toBeNull());
    expect(sheet.getByLabelText(say("Email"))).toHaveValue("new@example.test");
  });

  it.each([
    ["not_allowed", "The right to change this was taken away before the change ran. Nothing was sent.", false],
    ["write_failed", "The server could not write its settings file, perhaps because its disk is full.", true],
    ["deploy_running", "A deployment or another change is at work on this server. Wait until it ends.", true],
  ] as const)("the reason %s of a change has its words, and the site is unchanged", async (reason, words, again) => {
    const user = userEvent.setup();
    open(world(settings([server("1")]), { onSend: () => settings([server("1", { job: job({ state: "failed", result: null, reason }) })]) }), me);
    const sheet = await openForm(user);
    await sendEmail(user, sheet);
    expect(await sheet.findByText(`${say(words)} ${say("This server keeps its old values.")}`)).toBeVisible();
    expect(sheet.queryByRole("button", { name: `${say("Try again")}: sample-1` }) !== null).toBe(again);
  });

  it("bad_value: after Try again the field that the server named is marked, until it is typed in", async () => {
    const user = userEvent.setup();
    open(world(settings([server("1")]), { onSend: () => settings([server("1", { job: job({ state: "failed", result: null, reason: "bad_value", field: "payment.wallet" }) })]) }), me);
    const sheet = await openForm(user);
    await retype(user, sheet.getByLabelText(say("Mobile wallet")), "000 000 0002");
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    await user.type(sheet.getByLabelText(is("Type it again: {field}", { field: say("Mobile wallet") })), "000 000 0002");
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await user.click(await sheet.findByRole("button", { name: `${say("Try again")}: sample-1` }));
    const wallet = await sheet.findByLabelText(say("Mobile wallet"));
    expect(wallet).toBeInvalid();
    expect(wallet).toHaveValue("000 000 0002");
    expect(sheet.getByText(say("The server did not accept the value."))).toBeVisible();
    expect(sheet.getByLabelText(say("InstaPay"))).not.toBeInvalid();
    await user.type(wallet, "3");
    expect(wallet).not.toBeInvalid();
  });

  it("a cleared payment value is sent as \"\", reads back as null, and that is no difference and no second change", async () => {
    const user = userEvent.setup();
    const cleared = { instapay: OLD_PAY, wallet: null, instructions: null };
    const it_ = world(settings([server("1"), server("2", { payment: { ...cleared, wallet: "" } })]), {
      onSend: () => settings([server("1", { payment: cleared, job: job() }), server("2", { payment: { ...cleared, wallet: "" } })], { version: 5 }),
    });
    open(it_, me);
    const sheet = await openForm(user);
    await user.clear(sheet.getByLabelText(say("Mobile wallet")));
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    await user.click(sheet.getByRole("checkbox", { name: say("Yes, students will see no wallet number.") }));
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent[0]).toMatchObject({ payment: { wallet: "" }, confirm_payment: { wallet: "" } }));
    expect(await sheet.findByText(say("Confirmed by the server"))).toBeVisible();
    await user.click(sheet.getAllByRole("button", { name: say("Close") }).at(-1)!);
    const box = await named();
    expect(box.queryByRole("note")).toBeNull();
    await user.click(box.getByRole("button", { name: say("Edit") }));
    const second = within(await screen.findByRole("dialog"));
    const next = second.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    const wallet = second.getByLabelText(say("Mobile wallet"));
    expect(wallet).toHaveValue("");
    await user.type(wallet, "0");
    await user.clear(wallet);
    await user.click(next);
    expect(second.getByText(say("Nothing was changed."))).toBeVisible();
    expect(it_.state.sent).toHaveLength(1);
  });

  it("an unclear change says that the panel keeps checking; after its six hours it says that it stopped", async () => {
    const unclear = (minutes: number) => job({ state: "unclear", result: null, reason: "no_answer", at: new Date(Date.now() - minutes * 60_000).toISOString() });
    open(world(settings([server("1", { job: unclear(50) }), server("2", { job: unclear(400) })])), me);
    const box = await named();
    const line = (name: string) => within(box.getByRole("region", { name }));
    const WORDS = "No clear answer came back, so it is not known yet whether the change is there.";
    expect(line("sample-1").getByText(`${say(WORDS)} ${say("The panel keeps checking by itself for some hours.")}`)).toBeVisible();
    expect(line("sample-2").getByText(`${say(WORDS)} ${say("The panel does not check by itself any more. Read the server again.")}`)).toBeVisible();
  });
});

describe.each(BOTH)("a change that is not known yet (%s)", (language) => {
  const { say, has } = speaks(language);
  const me: Me = { ...EDITOR, language };
  const named = () => card(say("Contact and payment: what students see"));
  const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
  const unclear = (minutes: number) => job({ state: "unclear", result: null, reason: "no_answer", at: ago(minutes) });
  const LATER = job({ id: "r1", action: "show", result: null, at: ago(0) });
  const WAITS = "The server may still be at it, and the new value may already be on the site. The panel finds out by itself, in 40 minutes at most if it can reach the server. Until then this server takes no other change.";
  const LEFT_OUT = "{server}: it is not known yet how its last change ended, so it is left out, for 40 minutes at most. The new value may already be on its site.";

  it("for 40 minutes: not known yet, never failed, what may be so, how long, and no other change", async () => {
    open(world(settings([server("1", { job: LATER, last_change: unclear(5) })])), me);
    const box = await named();
    expect(box.getByText(say("Not known yet"))).toBeVisible();
    expect(box.getByText(`${say("No clear answer came back, so it is not known yet whether the change is there.")} ${say(WAITS)}`)).toBeVisible();
    for (const word of ["Not changed", "The change failed"]) expect(box.queryByText(say(word))).toBeNull();
    expect(box.getByRole("button", { name: say("Edit") })).toBeDisabled();
    expect(box.getByRole("button", { name: say("Read again") })).toBeEnabled();
  });

  it("after that the server takes a change again, so nobody is locked out by an answer that never comes", async () => {
    open(world(settings([server("1", { job: LATER, last_change: unclear(41) })])), me);
    const box = await named();
    expect(box.getByText(say("Not known yet"))).toBeVisible();
    expect(box.getByRole("button", { name: say("Edit") })).toBeEnabled();
  });

  it("of two servers only that one is left out, with the reason", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1", { job: LATER, last_change: unclear(5) }), server("2")]));
    open(it_, me);
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    expect(sheet.getByText(has(LEFT_OUT, { server: "sample-1" }))).toBeVisible();
    expect(sheet.queryByRole("checkbox", { name: "sample-1" })).toBeNull();
    expect(sheet.getByRole("checkbox", { name: "sample-2" })).toBeChecked();
  });

  it.each([
    ["a read since then found it cut off: it has ended", () => ({ state: "known", read_at: ago(2) } as const), true],
    ["that is from before the change", () => ({ state: "known", read_at: ago(9) } as const), false],
    ["the last read failed", () => ({ state: "unreachable", read_at: ago(2) } as const), false],
  ] as const)("a cut-off change, %s", async (_, over, on) => {
    open(world(settings([server("1", { ...over(), unfinished_change: true, job: LATER, last_change: unclear(5) })])), me);
    const finish = (await named()).getByRole("button", { name: (name) => plainText(name) === say("Finish the change: {server}", { server: "sample-1" }) });
    if (on) expect(finish).toBeEnabled(); else expect(finish).toBeDisabled();
  });

  it("409 settings_job_running says the same, also when the page shows no job, and what was typed stays", async () => {
    const user = userEvent.setup();
    const it_ = world(settings([server("1"), server("2")]), { onSend: () => apiError(409, "settings_job_running", { server: "1" }) });
    open(it_, me);
    await user.click((await named()).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    await retype(user, sheet.getByLabelText(say("Email")), "new@example.test");
    await user.click(next);
    it_.state.now = settings([server("1", { last_change: unclear(3) }), server("2")], { version: 8 });
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    expect(await sheet.findByText(has("{server} takes no change now: another one is under way, or it is not known yet how the last one ended. The server may still be at it, and the new value may already be on the site. The panel finds out by itself, in 40 minutes at most if it can reach the server. Nothing was sent.", { server: "sample-1" }))).toBeVisible();
    expect(await sheet.findByText(has(LEFT_OUT, { server: "sample-1" }))).toBeVisible();
    expect(sheet.getByLabelText(say("Email"))).toHaveValue("new@example.test");
  });
});

describe.each(BOTH)("a text of several lines in a field of one (%s)", (language) => {
  const { say } = speaks(language);
  const REFUSED_PASTE = "Nothing was pasted: the text has more than one line, or a tab in it, and this field takes one line. Copy one value only.";
  const form = async (user: ReturnType<typeof userEvent.setup>, it_ = world(settings([server("1")]))) => {
    open(it_, { ...EDITOR, language });
    await user.click((await card(say("Contact and payment: what students see"))).getByRole("button", { name: say("Edit") }));
    return within(await screen.findByRole("dialog"));
  };
  it.each(["010 0000 0000\n010 0000 0001", "010 0000 0000\t010 0000 0001", "010 0000 0000\u2028010 0000 0001"])("%j is not pasted, the field keeps its text, and it says why", async (text) => {
    const user = userEvent.setup();
    const sheet = await form(user);
    for (const label of ["Mobile wallet", "Address"]) {
      const input = sheet.getByLabelText<HTMLInputElement>(say(label));
      const before = input.value;
      await user.click(input);
      await user.paste(text);
      expect(input).toHaveValue(before);
    }
    expect(sheet.getAllByText(say(REFUSED_PASTE))).toHaveLength(2);
    await user.type(sheet.getByLabelText(say("Mobile wallet")), "1");
    expect(sheet.getAllByText(say(REFUSED_PASTE))).toHaveLength(1);
  });
  it("a break or tab at the end of a copied number is simply left off", async () => {
    const user = userEvent.setup();
    const sheet = await form(user);
    const wallet = sheet.getByLabelText(say("Mobile wallet"));
    await user.clear(wallet);
    await user.paste("\u200f010 0000 0002\t\r\n");
    expect(wallet).toHaveValue("010 0000 0002");
    expect(sheet.queryByText(say(REFUSED_PASTE))).toBeNull();
  });
  it("the instructions take several lines", async () => {
    const user = userEvent.setup();
    const sheet = await form(user);
    await user.click(sheet.getByLabelText(say("Payment instructions")));
    await user.paste("one\ntwo");
    expect(sheet.getByLabelText(say("Payment instructions"))).toHaveValue("one\ntwo");
  });
  it("a 400 of the API on that field stands at the field", async () => {
    const user = userEvent.setup();
    const words = "One line only: take out the line breaks and tabs.";
    const sheet = await form(user, world(settings([server("1")]), { onSend: () => apiError(400, "invalid_input", { fields: { "contact.address": [words] } }) }));
    await waitFor(() => expect(sheet.getByRole("button", { name: say("Continue · control") })).toBeEnabled());
    await retype(user, sheet.getByLabelText(say("Address")), "2 Sample street");
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(sheet.getByLabelText(say("Address"))).toBeInvalid());
    expect(sheet.getByText(say(words))).toBeVisible();
    expect(sheet.getByLabelText(say("Address"))).toHaveValue("2 Sample street");
  });
});

describe.each(BOTH)("no answer came back to the press (%s)", (language) => {
  const { say, has } = speaks(language);
  const LOST = "No answer came back, so it is not known whether the change was sent. The card shows it if it was.";
  const CAME = "No answer came back, and a change came in since: this one or somebody else's.";
  const TAKEN = job({ id: "j9", state: "running", result: null });
  const LOSSES: [string, () => Response][] = [["a 502 without a body", () => new Response("", { status: 502 })], ["no connection", () => { throw new TypeError("Failed to fetch"); }]];
  const stores: ReturnType<typeof open>["store"][] = [];
  /** Everything typed, the second typing too, then the press; the GETs after it can be held back or fail. */
  async function press(answer: () => Response, taken: boolean, two = false) {
    const user = userEvent.setup();
    const rows = (over: Partial<SiteServer> = {}) => (two ? ["1", "2"] : ["1"]).map((id) => server(id, { last_change: job({ id: "j0" }), ...over }));
    const reads = { mode: "ok" as "ok" | "fail" | "hold", release: () => {} };
    const it_: ReturnType<typeof world> = world(settings(rows()), { onSend: () => { if (taken) it_.state.now = settings(rows({ job: TAKEN, last_change: TAKEN })); return answer(); } });
    const handler: typeof it_.handler = async (request, url) => {
      if (request.method === "GET" && url.pathname === "/api/clients/c1/site-settings/") {
        if (reads.mode === "hold") await new Promise<void>((resolve) => { reads.release = resolve; });
        if (reads.mode === "fail") return apiError(503, "unavailable");
      }
      return it_.handler(request, url);
    };
    const { fetch, store } = open({ ...it_, handler }, { ...EDITOR, language });
    stores.push(store);
    await user.click((await card(say("Contact and payment: what students see"))).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    await retype(user, sheet.getByLabelText(say("Mobile wallet")), "010 0000 0002");
    await user.click(next);
    await user.type(sheet.getByRole("textbox"), "010 0000 0002");
    const send = () => sheet.getByRole("button", { name: say("Change it on the site") });
    return { user, sheet, it_, reads, fetch, send };
  }

  it.each(LOSSES)("%s, and a change came in since: nobody can say whose it is, nothing offers to send, and it is followed until it ends", async (_, answer) => {
    const { user, sheet, it_, reads, send } = await press(answer, true, true);
    reads.mode = "hold";
    await user.click(send());
    expect(await sheet.findByText(has(LOST))).toBeVisible();
    expect(send()).toBeDisabled();
    expect(sheet.getByRole("button", { name: say("Back") })).toBeDisabled();
    reads.mode = "ok";
    await waitFor(() => { reads.release(); expect(sheet.getAllByText(say("Changing now"))).toHaveLength(2); });
    expect(sheet.getByText(has(CAME))).toBeVisible();
    expect(sheet.getByText(has("Nothing more is sent from here until it has ended."))).toBeVisible();
    expect(sheet.queryByRole("button", { name: say("Change it on the site") })).toBeNull();
    expect(it_.state.sent).toHaveLength(1);
  });

  it.each(LOSSES)("%s, and nothing was taken: said after the new read, the second typing stays, and it can be sent again", async (_, answer) => {
    const { user, sheet, it_, send } = await press(answer, false);
    await user.click(send());
    expect(await sheet.findByText(has("The change is not recorded yet. You can send it again."))).toBeVisible();
    expect(sheet.queryByText(has(LOST))).toBeNull();
    expect(sheet.getByRole("textbox")).toHaveValue("010 0000 0002");
    await waitFor(() => expect(send()).toBeEnabled());
    await user.click(send());
    await waitFor(() => expect(it_.state.sent).toHaveLength(2));
  });

  it("the new read fails too: no sending, not by way of the fields either, until a read came back", async () => {
    const { user, sheet, it_, reads, send } = await press(LOSSES[0]![1], true);
    reads.mode = "fail";
    await user.click(send());
    const again = await sheet.findByRole("button", { name: say("Read again") });
    expect(sheet.getByText(has(LOST))).toBeVisible();
    expect(send()).toBeDisabled();
    await user.click(sheet.getByRole("button", { name: say("Back") }));
    expect(sheet.getByText(has(LOST))).toBeVisible();
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    expect(sheet.getByText(has(LOST))).toBeVisible();
    expect(send()).toBeDisabled();
    expect(it_.state.sent).toHaveLength(1);
    expect(again).toBeDefined();
    reads.mode = "ok";
    await user.click(sheet.getByRole("button", { name: say("Read again") }));
    expect(await sheet.findByText(say("Changing now"))).toBeVisible();
    expect(sheet.getByText(has(CAME))).toBeVisible();
    expect(it_.state.sent).toHaveLength(1);
  });

  /** The press is lost, and by the next read this stands on the server: a change with a new number, whose ever it is. */
  async function since(after: Partial<SiteServer>, change: Partial<SiteJob>) {
    const it__ = await press(LOSSES[1]![1], false);
    const { it_, user, send } = it__;
    it_.state.now = settings([server("1", { last_change: job({ id: "j9", ...change }), ...after })], { version: 99 });
    await user.click(send());
    return it__;
  }
  const WALLET_OF = (wallet: string | null) => ({ payment: { instapay: OLD_PAY, wallet, instructions: "" } });

  it("somebody else's change: never said to be confirmed, what is missing is named, and only a second confirm sends", async () => {
    const { user, sheet, it_ } = await since(WALLET_OF("010 0000 0999"), {});
    expect(await sheet.findByText(has("{server}: not there now: {fields}.", { server: "sample-1", fields: say("Mobile wallet") }))).toBeVisible();
    expect(sheet.getByText(has(CAME))).toBeVisible();
    for (const word of ["Confirmed by the server", "These values are on the server now."]) expect(sheet.queryByText(has(word))).toBeNull();
    expect(sheet.queryByRole("button", { name: say("Change it on the site") })).toBeNull();
    const wallet = sheet.getByLabelText(say("Mobile wallet"));
    expect(wallet).toHaveValue("010 0000 0002");
    await user.type(wallet, "3"); // typing does not jump back to a confirm step nobody asked for
    await user.type(wallet, "{Backspace}");
    await user.click(sheet.getByRole("button", { name: say("Continue · control") }));
    expect(sheet.getByText("010 0000 0999")).toBeVisible();
    const second = sheet.getByRole("textbox");
    expect(second).toHaveValue("");
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    expect(it_.state.sent).toHaveLength(1);
    await user.type(second, "010 0000 0002");
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent).toHaveLength(2));
    expect(it_.state.sent[1]).toMatchObject({ version: 99, payment: { wallet: "010 0000 0002" } });
  });

  it("the same values stand there and the change is done: true whoever sent it, and not called ours", async () => {
    const { sheet, it_ } = await since(WALLET_OF(" 010 0000 0002 "), {});
    expect(await sheet.findByText(say("These values are on the server now."))).toBeVisible();
    expect(sheet.queryByText(say("Confirmed by the server"))).toBeNull();
    expect(sheet.queryByRole("button", { name: say("Change it on the site") })).toBeNull();
    expect(it_.state.sent).toHaveLength(1);
  });

  it.each([
    ["unclear", {}, { state: "unclear", result: null, reason: "no_answer", at: new Date().toISOString() }, "Not known yet"],
    ["done, but the server cannot be read", { state: "unreachable", unfinished_change: null }, {}, "It is not known whether these values are in force on this server. Read it again."],
    ["done, but a change is cut off there", { unfinished_change: true }, {}, "It is not known whether these values are in force on this server. Read it again."],
  ] as const)("the values stand there, but %s: not known, and nothing to send", async (_, over, change, words) => {
    const { sheet } = await since({ ...WALLET_OF("010 0000 0002"), ...over }, change);
    expect(await sheet.findByText(say(words))).toBeVisible();
    expect(sheet.queryByText(has("These values are on the server now."))).toBeNull();
    expect(sheet.queryByRole("button", { name: say("Change it on the site") })).toBeNull();
    expect(sheet.queryByRole("button", { name: say("Continue · control") })).toBeNull();
  });

  it("a failed way back in between is said in the form as an alarm", async () => {
    const { sheet } = await since({}, { state: "failed", result: null, reason: "rollback_failed", at: new Date().toISOString() });
    expect(within(await sheet.findByRole("alert")).getByText(say("The site may be down"))).toBeVisible();
    expect(sheet.getByLabelText(say("Mobile wallet"))).toHaveValue("010 0000 0002");
  });

  it("an answer that names no new change is no answer: never said to be confirmed, or to be overtaken", async () => {
    const { user, sheet, it_, send } = await press(() => Response.json(settings([server("1", { last_change: job({ id: "j0" }) })])), false);
    await user.click(send());
    expect(await sheet.findByText(has("The change is not recorded yet. You can send it again."))).toBeVisible();
    for (const word of ["Confirmed by the server", "Another change came after yours. The card shows how it stands."]) expect(sheet.queryByText(say(word))).toBeNull();
    expect(it_.state.sent).toHaveLength(1);
  });

  it.each([["rolled_back", "Not changed"], ["bad_value", "Not changed"]] as const)("ours landed, then somebody else's failed (%s): the values stand there, and its words are not said of ours", async (reason, not) => {
    const { sheet } = await since({ ...WALLET_OF("010 0000 0002"), read_at: "2026-12-31T10:06:00Z" }, { state: "failed", result: null, reason });
    const there = await sheet.findByText(say("These values are on the server now."));
    const failed = sheet.getByText(say("The latest change on this server failed. It may be somebody else's."));
    expect(there.compareDocumentPosition(failed) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const words of [not, SITE_TEXT.old!, SITE_TEXT.unchanged!]) expect(sheet.queryByText(has(words))).toBeNull();
  });

  it.each([["a read from before that change", "2026-12-31T10:04:00Z", "rolled_back"], ["a site that may be down", "2026-12-31T10:06:00Z", "rollback_failed"]] as const)("the values stand there, but by %s: not known", async (_, read_at, reason) => {
    const { sheet } = await since({ ...WALLET_OF("010 0000 0002"), read_at }, { state: "failed", result: null, reason });
    expect(await sheet.findByText(say("It is not known whether these values are in force on this server. Read it again."))).toBeVisible();
    expect(sheet.queryByText(say("These values are on the server now."))).toBeNull();
  });

  it("not clear how the latest change ended: nothing is said about a new value, and the server can be read again", async () => {
    const { sheet } = await since({}, { state: "unclear", result: null, reason: "no_answer", at: new Date().toISOString() });
    expect(await sheet.findByText(has("It is not known yet how the latest change on this server ended. It may be somebody else's."))).toBeVisible();
    expect(sheet.queryByText(has(reasonOf(job({ state: "unclear", reason: "no_answer" })).text))).toBeNull();
    expect(sheet.getByRole("button", { name: say("Read again") })).toBeEnabled();
  });

  it("two servers: each is judged by itself", async () => {
    const { user, sheet, it_, send } = await press(LOSSES[1]![1], false, true);
    it_.state.now = settings([server("1", { ...WALLET_OF("010 0000 0002"), last_change: job({ id: "j9" }) }), server("2", { last_change: job({ id: "j0" }) })], { version: 99 });
    await user.click(send());
    expect(await sheet.findByText(has("{server}: these values are there now.", { server: "sample-1" }))).toBeVisible();
    expect(sheet.getByText(has("{server}: not there now: {fields}.", { server: "sample-2", fields: say("Mobile wallet") }))).toBeVisible();
  });

  it("a change that is seen only after \"not recorded yet\" counts too", async () => {
    const { user, sheet, it_, send } = await press(LOSSES[1]![1], false);
    await user.click(send());
    await sheet.findByText(has("The change is not recorded yet. You can send it again."));
    it_.state.now = settings([server("1", { ...WALLET_OF("010 0000 0002"), last_change: job({ id: "j9" }) })], { version: 99 });
    act(() => { stores.at(-1)!.dispatch(api.util.invalidateTags(["SiteSettings"])); });
    expect(await sheet.findByText(say("These values are on the server now."))).toBeVisible();
    expect(sheet.queryByText(has("The change is not recorded yet. You can send it again."))).toBeNull();
  });

  it.each([[false, "Nothing is cut off on this server any more. Its values now stand on the card: look at them."], [true, "{server}: the change is still cut off."]] as const)("Finish has no typed values: judged by whether it is still cut off (%s)", async (still, words) => {
    const user = userEvent.setup();
    const it_: ReturnType<typeof world> = world(settings([server("1", { unfinished_change: true })]), { onSend: () => {
      it_.state.now = settings([server("1", { unfinished_change: still, last_change: job({ id: "j9", ...(still ? { state: "failed", result: null, reason: "config" } : {}) }) })], { version: 99 });
      throw new TypeError("Failed to fetch");
    } });
    open(it_, { ...EDITOR, language });
    await user.click(within((await card(say("Contact and payment: what students see"))).getByRole("region", { name: "sample-1" })).getByText(say("Finish the change")));
    const sheet = within(await screen.findByRole("dialog"));
    const finish = () => sheet.getByRole("button", { name: say("Finish the change") });
    await waitFor(() => expect(finish()).toBeEnabled());
    await user.click(finish());
    expect(await sheet.findByText(has(words, { server: "sample-1" }))).toBeVisible();
    expect(sheet.queryByText(say("The change was finished"))).toBeNull();
    if (!still) return expect(sheet.queryByRole("button", { name: say("Finish the change") })).toBeNull();
    expect(finish()).toBeDisabled();
    await user.click(sheet.getByRole("button", { name: say("I have looked at them") }));
    expect(finish()).toBeEnabled();
    expect(it_.state.sent).toHaveLength(1);
  });

  it("a read that had started before the answer was lost does not count", async () => {
    const { user, sheet, it_, reads, fetch, send } = await press(LOSSES[0]![1], false);
    const gets = () => requestsOf(fetch).filter((line) => line === "GET /api/clients/c1/site-settings/").length;
    reads.mode = "hold";
    const before = gets();
    act(() => { window.dispatchEvent(new Event("focus")); });
    await user.click(send());
    await sheet.findByText(has(LOST));
    reads.mode = "ok";
    reads.release();
    await waitFor(() => expect(send()).toBeEnabled());
    expect(gets()).toBeGreaterThan(before);
    expect(it_.state.sent).toHaveLength(1);
  });
});

describe.each(BOTH)("servers that differ: a change is judged on each, never against the first (%s)", (language) => {
  const { say, has } = speaks(language);
  const contact = (email: string | null) => ({ contact: { phone: null, whatsapp: null, email, address: null, address_en: null } });
  const wallet = (value: string | null) => ({ payment: { instapay: null, wallet: value, instructions: null } });
  async function openTwo(one: Partial<SiteServer>, two: Partial<SiteServer>) {
    const user = userEvent.setup();
    const it_ = world(settings([server("1", one), server("2", two)]));
    open(it_, { ...EDITOR, language });
    await user.click((await card(say("Contact and payment: what students see"))).getByRole("button", { name: say("Edit") }));
    const sheet = within(await screen.findByRole("dialog"));
    const next = sheet.getByRole("button", { name: say("Continue · control") });
    await waitFor(() => expect(next).toBeEnabled());
    return { user, it_, sheet, next };
  }
  const MONEY = ["Mobile wallet", "010 0000 0001", "010 0000 0002"] as const, MAIL = ["Email", "one@example.test", "two@example.test"] as const;
  it.each([
    ["payment", "the first", wallet, MONEY, 1, "2"], ["payment", "the second", wallet, MONEY, 2, "1"],
    ["contact", "the first", contact, MAIL, 1, "2"], ["contact", "the second", contact, MAIL, 2, "1"],
  ] as const)("%s: the value of %s server typed for both goes to the other one, and only that one is named", async (block, _, over, values, which, other) => {
    const { user, it_, sheet, next } = await openTwo(over(values[1]), over(values[2]));
    const field = sheet.getByLabelText(say(values[0]));
    await retype(user, field, values[which]);
    expect(field).toHaveValue(values[which]);
    expect(sheet.getByRole("button", { name: say("Undo this change") })).toBeVisible();
    await user.click(next);
    expect(sheet.getByText(has("Goes to: {servers}. Every other field stays as it is on each server.", { servers: `sample-${other}` }))).toBeVisible();
    expect(sheet.getByText(values[which === 1 ? 2 : 1])).toBeVisible();
    if (block === "payment") await user.type(sheet.getByRole("textbox"), values[which]);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent).toHaveLength(1));
    expect(it_.state.sent[0]).toMatchObject({ servers: [other], [block]: { [block === "payment" ? "wallet" : "email"]: values[which] } });
  });

  it.each([
    ["payment", wallet, "Mobile wallet", "010 0000 0001", "2"], ["contact", contact, "Email", "one@example.test", "1, 2"],
  ] as const)("%s: clearing a field that only one server fills is a change, also when the first has nothing set", async (block, over, label, value, where) => {
    const { user, it_, sheet, next } = await openTwo(over(null), over(value));
    const field = sheet.getByLabelText(say(label));
    await user.type(field, "1");
    await user.clear(field);
    await user.click(next);
    if (block === "payment") await user.click(sheet.getByRole("checkbox", { name: say("Yes, students will see no wallet number.") }));
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent).toHaveLength(1));
    // for payment null and "" are the same; for contact null shows what was built in, so "" changes that server too
    expect(it_.state.sent[0]).toMatchObject({ servers: where.split(", "), [block]: { [block === "payment" ? "wallet" : "email"]: "" } });
  });

  it("\"not set here\" on one server only can be set to nothing, whichever stands first", async () => {
    const { user, it_, sheet, next } = await openTwo(contact(""), contact(null));
    const box = within(sheet.getByLabelText(say("Email")).closest(".flex.min-w-0.flex-col")!.parentElement as HTMLElement);
    await user.click(box.getAllByRole("button", { name: say("Show nothing instead") }).at(-1)!);
    await user.click(next);
    await user.click(sheet.getByRole("button", { name: say("Change it on the site") }));
    await waitFor(() => expect(it_.state.sent).toHaveLength(1));
    expect(it_.state.sent[0]).toMatchObject({ servers: ["2"] });
  });

  it("what is said of an empty or Arabic-digit field is never the first server's word for both", async () => {
    const { sheet } = await openTwo({ ...contact(null), ...wallet("٠١٠ ٠٠٠٠ ٠٠٠١") }, { ...contact(MAIL[1]), ...wallet(MONEY[2]) });
    expect(sheet.getAllByText(say("Not set here: the site shows what was built into it. It stays so if you leave this field."))).toHaveLength(4); // not the email
    expect(sheet.queryByRole("button", { name: say("Write it in 0-9 digits") })).toBeNull(); // it would put the first's number over the other's
  });

  it("typed back to what each of them has: no change", async () => {
    const { user, sheet, next } = await openTwo(contact("one@example.test"), contact("one@example.test"));
    const field = sheet.getByLabelText(say("Email"));
    await user.type(field, "x{Backspace}");
    await user.click(next);
    expect(sheet.getByText(say("Nothing was changed."))).toBeVisible();
  });

  it("two lines for different servers: each says where it changes something", async () => {
    const both = (email: string, value: string) => ({ ...contact(email), ...wallet(value) });
    const { user, sheet, next } = await openTwo(both(MAIL[1], MONEY[1]), both(MAIL[2], MONEY[2]));
    await retype(user, sheet.getByLabelText(say("Email")), MAIL[1]);
    await retype(user, sheet.getByLabelText(say("Mobile wallet")), MONEY[2]);
    await user.click(next);
    const line = (label: string) => within(sheet.getAllByRole("listitem").find((item) => item.textContent.startsWith(say(label)))!);
    expect(line("Email").getByText("sample-2")).toBeVisible();
    expect(line("Email").queryByText("sample-1")).toBeNull();
    expect(line("Mobile wallet").getByText("sample-1")).toBeVisible();
    expect(line("Mobile wallet").queryByText("sample-2")).toBeNull();
  });
});

describe("what was typed belongs to one client, one server and one person", () => {
  /** Two clients with a server each, B in the cache already; the form is open at A. */
  async function twoClients(stage: "edit" | "second" | "lost") {
    const user = userEvent.setup();
    const posts: string[] = [];
    const { router, store } = renderApp("/clients/c2?tab=brand", EDITOR, async (request, url) => {
      const id = /^\/api\/clients\/(c\d)\//.exec(url.pathname)?.[1];
      if (!id) return undefined;
      if (url.pathname === `/api/clients/${id}/`) return Response.json({ ...CLIENT, id, name: id === "c1" ? "Client A" : "Client B" });
      if (url.pathname.endsWith("/suspension/")) return Response.json(NOT_SUSPENDED);
      if (!url.pathname.includes("/site-settings/")) return undefined;
      if (request.method === "POST" && !url.pathname.endsWith("/refresh/")) { posts.push(url.pathname); return new Response("", { status: 502 }); }
      return Response.json(settings([server(id)]));
    });
    await card();
    await act(() => router.navigate("/clients/c1?tab=brand"));
    await screen.findByRole("heading", { name: "Client A" });
    await user.click((await card()).getByRole("button", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Contact and payment: Client A" }));
    await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
    await retype(user, sheet.getByLabelText("Mobile wallet"), "010 0000 0002");
    if (stage !== "edit") {
      await user.click(sheet.getByRole("button", { name: "Continue" }));
      await user.type(sheet.getByRole("textbox"), "010 0000 0002");
    }
    if (stage === "lost") {
      await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
      await sheet.findByText(/The change is not recorded yet/);
    }
    return { user, router, store, posts };
  }
  it.each(["edit", "second", "lost"] as const)("browser Back to another client that was open before, with the form at %s: no form, nothing typed, nothing sent there", async (stage) => {
    const { user, router, posts } = await twoClients(stage);
    const sent = posts.length;
    await act(() => router.navigate(-1));
    await screen.findByRole("heading", { name: "Client B" });
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click((await card()).getByRole("button", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Contact and payment: Client B" }));
    expect(sheet.getByLabelText("Mobile wallet")).toHaveValue(WALLET);
    expect(sheet.queryByText(/No answer came back|not recorded yet/)).toBeNull();
    expect(posts).toHaveLength(sent);
    expect(posts.filter((path) => path.includes("/c2/"))).toEqual([]);
  });
  it("the form by itself never sends to another client than the one it was opened for", async () => {
    const user = userEvent.setup();
    const closed = vi.fn();
    const data = settings([server("1")]);
    function Swap() {
      const [id, setId] = useState("c1");
      return <><SiteSettingsSheet clientId={id} clientName={id} data={data} start="edit" close={closed} /><input aria-label="swap" onChange={() => setId("c2")} /></>;
    }
    const { fetch } = renderPart(<Swap />, EDITOR, (request, url) => (url.pathname.endsWith("/refresh/") && request.method === "POST" ? Response.json(data) : undefined));
    const sheet = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    fireEvent.change(screen.getByLabelText("swap"), { target: { value: "x" } });
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(closed).toHaveBeenCalled();
    expect(requestsOf(fetch).filter((line) => line.endsWith("/site-settings/"))).toEqual([]);
  });
  it.each(["open", "being checked", "not open yet"] as const)("Back while the code window is %s: it goes, and the code sends nothing for the client that was left", async (when) => {
    const user = userEvent.setup();
    const posts: string[] = [];
    let checked = () => {}, answered = () => {};
    const { router } = renderApp("/clients/c2?tab=brand", EDITOR, async (request, url) => {
      const id = /^\/api\/clients\/(c\d)\//.exec(url.pathname)?.[1];
      if (url.pathname.includes("step-up")) { await new Promise<void>((resolve) => { checked = resolve; }); return Response.json({}); }
      if (!id) return undefined;
      if (url.pathname === `/api/clients/${id}/`) return Response.json({ ...CLIENT, id, name: id === "c1" ? "Client A" : "Client B" });
      if (url.pathname.endsWith("/suspension/")) return Response.json(NOT_SUSPENDED);
      if (!url.pathname.includes("/site-settings/")) return undefined;
      if (request.method === "POST" && !url.pathname.endsWith("/refresh/")) {
        posts.push(url.pathname);
        if (when === "not open yet") await new Promise<void>((resolve) => { answered = resolve; });
        return apiError(403, "step_up_required", { purpose: "clients.site_settings" });
      }
      return Response.json(settings([server(id)]));
    });
    await card();
    await act(() => router.navigate("/clients/c1?tab=brand"));
    await screen.findByRole("heading", { name: "Client A" });
    await user.click((await card()).getByRole("button", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    if (when !== "not open yet") {
      await user.type(await screen.findByLabelText("Authenticator code"), "000000");
      if (when === "being checked") await user.keyboard("{Enter}");
    }
    await act(() => router.navigate(-1));
    await screen.findByRole("heading", { name: "Client B" });
    await act(async () => { checked(); answered(); await new Promise((resolve) => setTimeout(resolve, 50)); });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(posts).toEqual(["/api/clients/c1/site-settings/"]);
  });
  it("another person signs in from another tab: the form of the one before is gone", async () => {
    const { store } = await twoClients("second");
    act(() => { void store.dispatch(api.util.upsertQueryData("getMe", undefined, { ...EDITOR, id: "another-person" })); });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("the page's data may come later than the answer the form has in hand", () => {
  const J0 = job({ id: "j0" });
  /** The sheet alone with `data` held back until `release()`, and what it says and offers at every commit, not only at the last. */
  async function held(first: SiteSettings, start: "edit" | "finish", handler: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>) {
    const user = userEvent.setup();
    const commits: { text: string; on: string[] }[] = [];
    let release = () => {};
    const look = () => {
      const box = document.querySelector("[role=dialog]");
      if (box) commits.push({ text: box.textContent, on: [...box.querySelectorAll("button")].filter((button) => !button.disabled).map((button) => button.textContent) });
    };
    function Held() {
      const { data } = useGetSiteSettingsQuery("c1");
      const [free, setFree] = useState(false);
      release = () => act(() => setFree(true));
      return <Profiler id="sheet" onRender={look}><SiteSettingsSheet clientId="c1" clientName="Client A" data={free && data ? data : first} start={start} only={start === "finish" ? "1" : undefined} close={() => {}} /></Profiler>;
    }
    renderPart(<Held />, EDITOR, async (request, url) => await handler(request, url) ?? (url.pathname.startsWith("/api/clients/c1/site-settings/") ? Response.json(first) : undefined));
    const sheet = within(await screen.findByRole("dialog"));
    const typed = async (value: string) => {
      await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
      await retype(user, sheet.getByLabelText("Email"), value);
      await user.click(sheet.getByRole("button", { name: "Continue" }));
    };
    return { user, sheet, commits, typed, release: () => release() };
  }
  const isChange = (request: Request, url: URL) => request.method === "POST" && !url.pathname.endsWith("/refresh/");
  const MAIL = (email: string) => ({ contact: { phone: null, whatsapp: null, email, address: null, address_en: null } });

  it.each([["running", "Changing now"], ["failed", "The latest change on this server failed. It may be somebody else's."]] as const)("after a lost answer, with a change that is %s in the new read: \"not recorded yet\" is never said, and nothing can be sent", async (state, words) => {
    const now = settings([server("1", { ...MAIL("old@example.test"), last_change: job({ id: "j9", state, result: null, reason: state === "failed" ? "rolled_back" : null, at: "2026-12-31T09:00:00Z" }) })], { version: 8 });
    let lost = false;
    const { user, sheet, commits, typed, release } = await held(settings([server("1", { ...MAIL("old@example.test"), last_change: J0 })]), "edit", (request, url) => {
      if (isChange(request, url)) { lost = true; throw new TypeError("Failed to fetch"); }
      return lost ? Response.json(now) : undefined;
    });
    await typed("new@example.test");
    const from = commits.length;
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await sheet.findByText(words)).toBeVisible();
    release();
    expect(sheet.getByText(words)).toBeVisible();
    const after = commits.slice(from + 1); // the first is the press itself
    expect(after.length).toBeGreaterThan(1);
    expect(after.filter((commit) => commit.text.includes("not recorded yet"))).toEqual([]);
    expect(after.filter((commit) => commit.on.includes("Change it on the site"))).toEqual([]);
  });

  it("the read at the start: who is in an exam, and what stands there, come from the answer and never from before it", async () => {
    const now = settings([server("1", { ...MAIL("late@example.test"), open_timed_exams: 3, job: job({ id: "r2", action: "show", result: null }) })], { version: 8 });
    const { sheet, commits, typed, release } = await held(settings([server("1", MAIL("old@example.test"))]), "edit", (_, url) => (url.pathname.endsWith("/refresh/") ? Response.json(now) : undefined));
    await typed("new@example.test");
    for (const look of [() => {}, release]) {
      look();
      expect(sheet.getByText("Students inside a timed exam now on sample-1: 3.")).toBeVisible();
      expect(sheet.getByText("late@example.test")).toBeVisible();
    }
    expect(commits.filter((commit) => commit.on.includes("Continue") && commit.text.includes("old@example.test"))).toEqual([]);
    expect(commits.filter((commit) => commit.text.includes("No student is inside"))).toEqual([]);
  });

  it("a change that was taken is never said to be overtaken", async () => {
    const mine = job({ id: "j5", state: "queued", result: null });
    const { user, sheet, commits, typed, release } = await held(settings([server("1", { last_change: J0 })]), "edit", (request, url) => (isChange(request, url) ? Response.json(settings([server("1", { job: mine, last_change: mine })])) : undefined));
    await typed("new@example.test");
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await sheet.findByText("Waiting")).toBeVisible();
    release();
    expect(commits.filter((commit) => commit.text.includes("Another change came after yours"))).toEqual([]);
  });

  it.each([["comes late", false], ["fails first", true]] as const)("after stale_version nobody goes on from the old values, also when the new read %s", async (_, fails) => {
    const now = settings([server("1", MAIL("late@example.test"))], { version: 8 });
    const sent: SiteChange[] = [];
    let mode: "before" | "hold" | "fail" | "ok" = "before", read = () => {};
    const { user, sheet, commits, typed } = await held(settings([server("1", MAIL("old@example.test"))]), "edit", async (request, url) => {
      if (isChange(request, url)) { sent.push(await request.json() as SiteChange); mode = fails ? "fail" : "hold"; return apiError(409, "stale_version", { version: 8 }); }
      if (mode === "before" || !url.pathname.startsWith("/api/clients/c1/site-settings/")) return undefined;
      if (mode === "hold") await new Promise<void>((resolve) => { const more = read; read = () => { more(); resolve(); }; });
      return mode === "fail" ? apiError(503, "unavailable") : Response.json(now);
    });
    await typed("new@example.test");
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    const next = await sheet.findByRole("button", { name: "Continue" });
    const from = commits.length;
    if (fails) expect(await sheet.findByText("The card could not be read again. Until it is read, nothing more can be sent from here.")).toBeVisible();
    expect(next).toBeDisabled();
    expect(commits.slice(from - 1).filter((commit) => commit.on.includes("Continue"))).toEqual([]);
    mode = "ok";
    if (fails) await user.click(sheet.getByRole("button", { name: "Read again" }));
    await waitFor(() => { read(); expect(next).toBeEnabled(); });
    await user.click(next);
    expect(sheet.getByText("late@example.test")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    await waitFor(() => expect(sent[1]?.version).toBe(8));
  });

  it("an answer that had set out before, and lands after, does not bring the older state back", async () => {
    const before = settings([server("1", { last_change: J0 })]), mine = job({ id: "j5", state: "queued", result: null });
    const user = userEvent.setup();
    let later = () => {};
    function Late() {
      const [data, setData] = useState(before);
      later = () => act(() => setData(structuredClone(before)));
      return <SiteSettingsSheet clientId="c1" clientName="Client A" data={data} start="edit" close={() => {}} />;
    }
    renderPart(<Late />, EDITOR, (request, url) => (!url.pathname.startsWith("/api/clients/c1/site-settings/") ? undefined : Response.json(isChange(request, url) ? settings([server("1", { job: mine, last_change: mine })]) : before)));
    const sheet = within(await screen.findByRole("dialog"));
    await waitFor(() => expect(sheet.getByRole("button", { name: "Continue" })).toBeEnabled());
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    expect(await sheet.findByText("Waiting")).toBeVisible();
    later();
    expect(sheet.getByText("Waiting")).toBeVisible();
  });
});

describe("one press, one request", () => {
  const CUT = { unfinished_change: true };
  const thrice = (button: HTMLElement) => act(async () => { for (let n = 0; n < 3; n += 1) button.click(); await Promise.resolve(); });
  it.each(["edit", "finish", "correct"] as const)("three submits at once in %s", async (way) => {
    const user = userEvent.setup();
    let asked = 0;
    // as the API does: the first is taken, the others find it running
    const taken = job({ state: "running", result: null });
    const it_ = world(settings([server("1", way === "edit" ? {} : CUT)]), { onSend: () => (asked++ === 0 ? settings([server("1", { job: taken, last_change: taken })]) : apiError(409, "settings_job_running", { server: "1" })) });
    open(it_);
    const box = await card();
    await user.click(box.getByRole("button", { name: { edit: "Edit", finish: "Finish the change: sample-1", correct: "Correct the change: sample-1" }[way] }));
    const sheet = within(await screen.findByRole("dialog"));
    if (way !== "finish") {
      const next = sheet.getByRole("button", { name: "Continue" });
      await waitFor(() => expect(next).toBeEnabled());
      await retype(user, sheet.getByLabelText("Email"), "new@example.test");
      await user.click(next);
    }
    const send = sheet.getByRole("button", { name: way === "finish" ? "Finish the change" : "Change it on the site" });
    await waitFor(() => expect(send).toBeEnabled());
    await thrice(send);
    expect(await sheet.findByText("Changing now")).toBeVisible();
    expect(it_.state.sent).toHaveLength(1);
  });
  it("Read again, on the card and after never_read", async () => {
    const user = userEvent.setup();
    const { fetch } = open(world(settings([server("1")]), { onSend: () => apiError(409, "never_read", { server: "1" }) }));
    const reads = () => requestsOf(fetch).filter((line) => line.endsWith("/refresh/")).length;
    const box = await card();
    await thrice(box.getByRole("button", { name: "Read again" }));
    await waitFor(() => expect(box.getByRole("button", { name: "Read again" })).toBeEnabled());
    expect(reads()).toBe(1);
    const sheet = await openSheet(user);
    await retype(user, sheet.getByLabelText("Email"), "new@example.test");
    await user.click(sheet.getByRole("button", { name: "Continue" }));
    await user.click(sheet.getByRole("button", { name: "Change it on the site" }));
    const again = await sheet.findByRole("button", { name: "Read again" });
    const before = reads();
    await thrice(again);
    await waitFor(() => expect(sheet.queryByRole("button", { name: "Read again" })).toBeNull());
    expect(reads()).toBe(before + 1);
  });
});

describe("following an unclear change", () => {
  const unclear = () => job({ state: "unclear", result: null, reason: "no_answer", at: new Date().toISOString() });
  const READ_DONE = () => job({ id: "r1", action: "show", result: null, at: new Date().toISOString() });
  it("asks at a calm pace, only with the page visible, and stops once it is settled", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const visible = vi.spyOn(document, "visibilityState", "get");
    try {
      const it_ = world(settings([server("1", { job: READ_DONE(), last_change: unclear() })]));
      const { fetch, store } = open(it_);
      onTestFinished(setupListeners(store.dispatch)); // as App does
      const gets = () => requestsOf(fetch).filter((line) => line === "GET /api/clients/c1/site-settings/").length;
      await card();
      const first = gets();
      await act(() => vi.advanceTimersByTimeAsync(40_000));
      expect(gets()).toBe(first);
      await act(() => vi.advanceTimersByTimeAsync(25_000));
      expect(gets()).toBe(first + 1);
      visible.mockReturnValue("hidden");
      act(() => { document.dispatchEvent(new Event("visibilitychange", { bubbles: true })); });
      await act(() => vi.advanceTimersByTimeAsync(300_000));
      expect(gets()).toBe(first + 1);
      visible.mockReturnValue("visible");
      act(() => { document.dispatchEvent(new Event("visibilitychange", { bubbles: true })); });
      it_.state.now = settings([server("1", { job: READ_DONE(), last_change: job({ at: new Date().toISOString() }) })]);
      await act(() => vi.advanceTimersByTimeAsync(65_000));
      expect(screen.queryByText("Not known yet")).toBeNull();
      const settled = gets();
      await act(() => vi.advanceTimersByTimeAsync(300_000));
      expect(gets()).toBe(settled);
    } finally {
      visible.mockRestore();
      vi.useRealTimers();
    }
  });
});

describe("in Arabic", () => {
  it("no Latin word is left in it, and no و stands against a Latin word, a digit or a name", () => {
    const words = Object.values(SITE_AR);
    expect(words.filter((text) => /[A-Za-z]/.test(text.replace(/\{\w+\}/g, "").replace(/name@example\.com/g, "")))).toEqual([]);
    expect(words.filter((text) => /(^|[^\u0621-\u064a])و[A-Za-z0-9{]/.test(text))).toEqual([]);
  });

  it("every sentence of the card, the sheet and the rules has its Arabic", () => {
    const source = readSources([".tsx"]).filter(([path]) => /features\/siteSettings\/(?!.*\.test)/.test(path)).map(([, text]) => text).join("\n");
    const called = [...source.matchAll(/\bfill\(((?:[^()"]|"(?:[^"\\]|\\.)*")*)/g)].flatMap(([, inside]) => [...inside!.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!))
      .filter((text) => /^[A-Z{a].*[a-z]/.test(text) && !/^(ar|a|address|again|live|edit|confirm)$/.test(text));
    expect(called.length).toBeGreaterThan(60);
    const base = { id: "j", action: "set", state: "failed", result: null, field: null, at: "" } as const;
    const reasons = ["changed_meanwhile", "open_timed_exams", "bad_value", "unfinished_change", "config", "not_offered", "deploy_running", "unfinished_deploy", "not_healthy_before", "unreachable", "rolled_back", "rollback_failed", "no_answer", "not_applied", "not_allowed", "write_failed", "internal"]
      .flatMap((reason) => [reasonOf({ ...base, reason }).text, reasonOf({ ...base, action: "show", reason }).text]);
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
