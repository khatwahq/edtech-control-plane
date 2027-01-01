import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { REFUSAL_TEXT } from "@/features/deployments/codes";
import type { Server } from "@/features/fleet/fleetApi";
import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, chooseOption, meWith, optionsOf, page } from "@/test/api";
import { renderApp, renderPart } from "@/test/renderApp";

import { KEY_ERRORS, isPrivateKey } from "./keyText";
import { ServerKeysCard } from "./ServerKeysCard";
import type { LastChange, ServerKeys, ServerPerson } from "./serverKeysApi";
import * as text from "./serverKeysText";

const PUB = `ssh-ed25519 ${"AAAAexample".repeat(6)} someone@laptop`;
const PRIVATE = ["-----BEGIN OPENSSH", "PRIVATE KEY-----\nexample"].join(" "); // not a key: the words alone
const KEEPER = meWith("servers.access.manage", "servers.view");

const person = (over: Partial<ServerPerson>): ServerPerson => ({ id: "p1", name: "Sample Engineer", type: "ssh-ed25519", fingerprint: "SHA256:exampleengineer", on_list: true, can_remove: true, can_add: true, state: "on", added_on: "2030-01-05", ...over });
const change = (over: Partial<LastChange>): LastChange => ({ action: "add", name: "Sample Helper", fingerprint: "SHA256:examplehelper", state: "done", reason: null, by: "Sample Owner", at: "2030-01-07T10:00:00Z", ...over });
const OFF = person({ id: "p2", name: "Sample Helper", fingerprint: "SHA256:examplehelper", state: "off", added_on: null });
const RSA = person({ id: "p3", name: "Sample Veteran", type: "ssh-rsa", fingerprint: "SHA256:exampleveteran", state: "off", can_add: false, added_on: null });
const keys = (over: Partial<ServerKeys> = {}): ServerKeys => ({ state: "known", read_at: "2030-01-06T10:00:00Z", people: [person({}), OFF, RSA], other_keys: [], job: null, last_change: null, ...over });

const LOST_ANSWER = () => new Response("", { status: 502 });
type Answer = () => Response | Promise<Response>;

/** The card alone on a stand-in of the API. `answer` is what the next POSTs get; otherwise 202 with the body of the GET. */
function open(first: ServerKeys, me = KEEPER, answer?: Answer) {
  const state = { keys: first, sent: [] as [string, unknown][], reads: 0, down: false, answer };
  renderPart(<ServerKeysCard server={{ id: "s1", label: "sample-prod-1" }} />, me, async (request, url) => {
    if (!url.pathname.startsWith("/api/servers/s1/access/")) return undefined;
    if (request.method === "GET") {
      state.reads += 1;
      return state.down ? LOST_ANSWER() : Response.json(state.keys);
    }
    state.sent.push([url.pathname.replace("/api/servers/s1/access/", ""), await request.json()]);
    return state.answer ? state.answer() : Response.json(state.keys, { status: 202 });
  });
  return state;
}
const row = async (name: string) => within((await screen.findByText(name)).closest("li")!);
const addButton = () => screen.findByRole("button", { name: "Add a key" });
async function openAdd(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await addButton());
  return within(screen.getByRole("dialog", { name: "Put a key on sample-prod-1" }));
}
async function openRemove(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Take the key of Sample Engineer off" }));
  return within(screen.getByRole("alertdialog", { name: "Take the key of Sample Engineer off sample-prod-1?" }));
}

describe("Who can log in to a server: the card", () => {
  it("shows every person with the key, the day and the state", async () => {
    open(keys({ people: [
      person({}), person({ id: "a", name: "Sample B", state: "off", added_on: null }), person({ id: "b", name: "Sample C", state: "adding" }), person({ id: "c", name: "Sample D", state: "removing" }),
      person({ id: "d", name: "Sample E", state: "unclear" }), person({ id: "e", name: "Sample F", state: "unknown" }), person({ id: "f", name: "Sample G", on_list: false }), person({ id: "g", name: "Sample H", on_list: false, state: "removing" }),
    ] }));
    const first = await row("Sample Engineer");
    expect(first.getByText("SHA256:exampleengineer")).toBeVisible();
    expect(first.getByText("ssh-ed25519")).toBeVisible();
    expect(first.getByText("Added 5 Jan 2030")).toBeVisible();
    for (const [name, state] of [["Sample Engineer", "On this server"], ["Sample B", "Not on this server"], ["Sample C", "Being added"], ["Sample D", "Being removed"], ["Sample E", "Not known yet"], ["Sample F", "Not read yet"], ["Sample G", "Off the list, still on this server"], ["Sample H", "Off the list"]] as const) {
      expect((await row(name)).getByText(state)).toBeVisible();
    }
    expect(screen.getByText("Read: 6 Jan 2030, 12:00")).toBeVisible();
    expect(screen.getByText(text.GIVES_SHELL)).toBeVisible();
  });

  it("a key that waits for a second Owner says so: it cannot be added again, and it can be taken off", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [person({ state: "waiting", added_on: null }), OFF] }));
    expect((await row("Sample Engineer")).getByText("Waits for a second Owner")).toBeVisible();
    const sheet = await openAdd(user);
    expect((await optionsOf(user, sheet.getByRole("combobox", { name: "Person" }))).map((option) => option.name)).toEqual(["Choose a person", "Sample Helper"]);
    await user.keyboard("{Escape}");
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:exampleengineer" }]]));
  });

  it("other keys: only one the panel put there has a button", async () => {
    const user = userEvent.setup();
    const state = open(keys({ other_keys: [
      { fingerprint: "SHA256:examplelost", type: "ssh-ed25519", label: "sample-old-laptop", can_remove: true }, { fingerprint: "SHA256:exampleforeign", type: "ssh-rsa", label: null, can_remove: false },
      { fingerprint: null, type: null, label: "sample-unreadable", can_remove: true },
    ] }));
    const foreign = await row("Key without a name");
    expect(foreign.getByText("Not put there from the panel")).toBeVisible();
    expect(foreign.queryByRole("button")).toBeNull();
    expect((await row("sample-unreadable")).queryByRole("button")).toBeNull(); // no fingerprint, nothing to send
    await user.click((await row("sample-old-laptop")).getByRole("button"));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:examplelost" }]]));
  });

  it.each([
    ["never_read", null, /^Nobody has read this server yet/], ["not_offered", null, /^The scripts on this server are too old for this/],
    ["unreachable", "2030-01-06T10:00:00Z", /^This is how it stood at the last read/], ["unreachable", null, /^So it is not known who can log in/],
  ] as const)("%s (read %s) is said, and only reading is offered", async (state, read_at, said) => {
    open(keys({ state, read_at, people: [person({ state: state === "unreachable" ? "on" : "unknown" })] }));
    expect(await screen.findByText(said)).toBeVisible();
    expect(screen.getByRole("button", { name: "Add a key" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Read again" })).toBeEnabled();
  });

  it("loading, then an empty server", async () => {
    let answer: (response: Response) => void = () => {};
    renderPart(<ServerKeysCard server={{ id: "s1", label: "sample-prod-1" }} />, KEEPER, (_request, url) => (url.pathname === "/api/servers/s1/access/" ? new Promise<Response>((resolve) => { answer = resolve; }) : undefined));
    expect(await screen.findByText("Loading")).toBeVisible();
    await waitFor(() => { answer(Response.json(keys({ people: [] }))); expect(screen.getByText("No one is on the list, and there is no other key on this server.")).toBeVisible(); });
  });

  it("an error says so without the raw code, and can be tried again", async () => {
    const user = userEvent.setup();
    let broken = true;
    renderPart(<ServerKeysCard server={{ id: "s1", label: "sample-prod-1" }} />, KEEPER, (_request, url) => (url.pathname === "/api/servers/s1/access/" ? (broken ? apiError(418, "brand_new_code") : Response.json(keys())) : undefined));
    expect(await screen.findByText("Could not load who can log in")).toBeVisible();
    expect(document.body.textContent).not.toContain("brand_new_code");
    broken = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Sample Engineer")).toBeVisible();
  });

  it("a panel whose API does not have it yet shows no card", async () => {
    const { fetch } = renderPart(<ServerKeysCard server={{ id: "s1", label: "sample-prod-1" }} />, KEEPER);
    await waitFor(() => expect(fetch.mock.calls.some(([request]) => (request as Request).url.endsWith("/access/"))).toBe(true));
    await waitFor(() => expect(screen.queryByText("Who can log in (SSH)")).toBeNull());
  });

  it("Read again sends one read for several presses, and no code is asked", async () => {
    const user = userEvent.setup();
    let release = () => {};
    const state = open(keys(), KEEPER, () => new Promise<Response>((resolve) => { release = () => resolve(Response.json(keys({ job: { id: "j1", action: "show", state: "queued", at: "2030-01-07T10:00:00Z" } }), { status: 202 })); }));
    await user.dblClick(await screen.findByRole("button", { name: "Read again" }));
    await waitFor(() => expect(state.sent).toEqual([["refresh/", {}]]));
    release();
    expect(await screen.findByText("Reading the server")).toBeVisible();
    expect(screen.getByRole("button", { name: "Read again" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add a key" })).toBeEnabled(); // changes wait for each other on the server
  });

  it("follows a change until it has ended", async () => {
    const state = open(keys({ people: [person({ state: "removing" })], last_change: change({ action: "remove", name: "Sample Engineer", state: "running" }) }));
    expect(await screen.findByText("The key of Sample Engineer is being taken off…")).toBeVisible();
    state.keys = keys({ people: [person({ state: "off" })], last_change: change({ action: "remove", name: "Sample Engineer" }) });
    expect(await screen.findByText("The key of Sample Engineer was taken off this server.", {}, { timeout: 6_000 })).toBeVisible();
    expect(screen.getByText(text.SESSION_STAYS)).toBeVisible();
  });

  it("asks often while a job works, calmly while a change is unclear, and never otherwise", () => {
    expect([keys({ last_change: change({ state: "queued" }) }), keys({ last_change: change({ state: "unclear" }) }), keys({ last_change: change({ state: "failed" }) }), keys()].map(text.paceOf)).toEqual([3_000, 15_000, 0, 0]);
  });

  it("a running change of one key blocks no other, and a key that is being added can be taken off again", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [person({}), { ...OFF, state: "adding" }], job: { id: "j1", action: "add", state: "running", at: "2030-01-07T10:00:00Z" }, last_change: change({ state: "running" }) }));
    expect(await screen.findByRole("button", { name: "Take the key of Sample Helper off" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Add a key" })).toBeEnabled();
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:exampleengineer" }]]));
  });

  it("a key put there by hand has no button, and says who takes it off", async () => {
    open(keys({ people: [person({ can_remove: false })] }));
    const mine = await row("Sample Engineer");
    expect(mine.getByText(/Put there by hand: a technical person takes it off, on the server$/)).toBeVisible();
    expect(mine.queryByRole("button")).toBeNull();
  });

  it("a replaced change is no fault", async () => {
    open(keys({ last_change: change({ state: "failed", reason: "replaced" }) }));
    expect(await screen.findByText(text.REPLACED)).toBeVisible();
    expect(screen.getByText("Adding the key of Sample Helper was replaced.")).toBeVisible();
    expect(document.body.textContent).not.toMatch(/was not added/);
  });

  // what the alert server.access_not_removed tells the person to do
  it.each(["failed", "unclear"] as const)("after a removal that ended %s: read the keys again, then remove once more", async (ended) => {
    const user = userEvent.setup();
    const last_change = change({ action: "remove", name: "Sample Engineer", fingerprint: "SHA256:exampleengineer", state: ended, reason: ended === "failed" ? "unreachable" : null });
    const state = open(keys({ last_change, people: [person({ state: ended === "failed" ? "on" : "unclear" })] }));
    await user.click(await screen.findByRole("button", { name: "Read again" }));
    state.keys = keys({ last_change: { ...last_change, state: "failed", reason: "not_applied" }, people: [person({})] });
    await user.click(screen.getByRole("button", { name: "Read again" }));
    expect(await screen.findByText(text.REASONS.not_applied!)).toBeVisible();
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent.at(-1)).toEqual(["remove/", { fingerprint: "SHA256:exampleengineer" }]));
  });

  it("an unclear change is neither done nor failed, and its key is not added again before a new read; it can be taken off, and the others are free", async () => {
    const user = userEvent.setup();
    const state = open(keys({ last_change: change({ state: "unclear" }), people: [person({ state: "unclear" }), { ...OFF, state: "unclear" }, person({ id: "x", name: "Sample Other", fingerprint: "SHA256:exampleother" })] }));
    expect(await screen.findByText("It is not known yet whether the key of Sample Helper was added.")).toBeVisible();
    expect(document.body.textContent).not.toMatch(/was put on|was not added/);
    expect(screen.getByText(/^The server's answer was lost\..* Until then this key cannot be added again\. You can still take it off\.$/)).toBeVisible();
    for (const name of ["Engineer", "Helper", "Other"]) expect(screen.getByRole("button", { name: `Take the key of Sample ${name} off` })).toBeEnabled();
    state.keys = keys({ last_change: change({ state: "failed", reason: "not_applied" }) });
    await user.click(screen.getByRole("button", { name: "Read again" }));
    expect(await screen.findByText(text.REASONS.not_applied!)).toBeVisible();
    expect(screen.getByRole("button", { name: "Add a key" })).toBeEnabled();
    expect(state.sent).toEqual([["refresh/", {}]]);
  });

  it.each([...Object.entries(text.REASONS), ["brand_new_code", text.REASON_UNKNOWN] as const])("a failed change says why: %s", async (reason, said) => {
    open(keys({ last_change: change({ state: "failed", reason }) }));
    expect(await screen.findByText(said)).toBeVisible();
    expect(document.body.textContent).not.toContain("brand_new_code");
  });
});

describe("Who can log in to a server: adding", () => {
  it("puts somebody of the list on it: an RSA key cannot be chosen, and it says why", async () => {
    const user = userEvent.setup();
    const state = open(keys());
    const sheet = await openAdd(user);
    expect(sheet.getByText(text.CODE_MAIL_AND_ALERT)).toBeVisible();
    expect(sheet.getByText(text.GIVES_SHELL)).toBeVisible();
    expect(sheet.getByText(/^Servers take ed25519 and ecdsa keys only\..*: Sample Veteran\.$/)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(sheet.getByText("Choose a person first.")).toBeVisible();
    const choice = sheet.getByRole("combobox", { name: "Person" });
    expect(await optionsOf(user, choice)).toEqual([{ name: "Choose a person", disabled: true }, { name: "Sample Helper", disabled: false }, { name: "Sample Veteran (RSA key, not accepted)", disabled: true }]);
    await chooseOption(user, choice, "Sample Helper");
    expect(sheet.getByText("SHA256:examplehelper")).toBeVisible();
    state.answer = () => Response.json(keys({ last_change: change({ state: "queued" }), people: [person({}), { ...OFF, state: "adding" }] }), { status: 202 });
    await user.dblClick(sheet.getByRole("button", { name: "Add the key" }));
    expect(await screen.findByText("The key of Sample Helper is being added…")).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(state.sent).toEqual([["add/", { key_id: "p2" }]]); // two presses, one request
  });

  it("a window closed and opened again does not send a second one while the first is under way", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, () => new Promise<Response>(() => {}));
    const sheet = await openRemove(user);
    await user.click(sheet.getByRole("button", { name: "Remove the key" }));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.getByRole("button", { name: "Take the key of Sample Engineer off" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add a key" })).toBeDisabled();
    expect(state.sent).toHaveLength(1);
  });

  it("asks for a fresh code through the panel's own window: Cancel sends nothing more, a code sends it again", async () => {
    const user = userEvent.setup();
    let proven = false;
    const state = { sent: 0 };
    renderPart(<ServerKeysCard server={{ id: "s1", label: "sample-prod-1" }} />, KEEPER, (request, url) => {
      if (url.pathname === "/api/auth/step-up/") { proven = true; return Response.json({ purpose: "servers.access" }); }
      if (!url.pathname.startsWith("/api/servers/s1/access/")) return undefined;
      if (request.method === "GET") return Response.json(keys());
      state.sent += 1;
      return proven ? Response.json(keys({ last_change: change({ action: "remove", name: "Sample Engineer", state: "queued" }) }), { status: 202 }) : apiError(403, "step_up_required", { purpose: "servers.access" });
    });
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await screen.findByText(/change who can log in to the servers/i)).toBeVisible();
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(await dialog.findByText(text.REFUSED.step_up_required!)).toBeVisible();
    expect(state.sent).toBe(1);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await user.type(await screen.findByLabelText("Authenticator code"), "135790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("The key of Sample Engineer is being taken off…")).toBeVisible();
    expect(state.sent).toBe(3);
  });

  it("a new key: name and key, cleaned", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [person({})] })); // nobody is off: it opens on the new key
    const sheet = await openAdd(user);
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(sheet.getByText("Write the person's name.")).toBeVisible();
    expect(sheet.getByText("Paste the key.")).toBeVisible();
    await user.type(sheet.getByLabelText(/^Whose key is it/), " Sample Newcomer ");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(`${PUB}\n`);
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    await waitFor(() => expect(state.sent).toEqual([["add/", { name: "Sample Newcomer", public_key: PUB }]]));
  });

  it("a private key is refused here, its field is emptied, and nothing is sent", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [] }));
    const sheet = await openAdd(user);
    const field = sheet.getByLabelText(/^The public key/);
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Newcomer");
    await user.click(field);
    await user.paste(PRIVATE);
    expect(field).toHaveValue("");
    expect(sheet.getByText(KEY_ERRORS.private_key!)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(state.sent).toEqual([]);
    expect(document.body.textContent).not.toContain("BEGIN OPENSSH");
  });

  it("knows a private key without its first line, and PuTTY's", () => {
    expect([PRIVATE, `${"b3BlbnNzaC1r"}ZXktdjEAAAAA`, "PuTTY-User-Key-File-3: ssh-ed25519", PUB].map(isPrivateKey)).toEqual([true, true, true, false]);
  });

  it("an RSA key is refused before it is sent", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [] }));
    const sheet = await openAdd(user);
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Newcomer");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(PUB.replace("ssh-ed25519", "ssh-rsa"));
    expect(sheet.getByText(text.RSA_REFUSED)).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(state.sent).toEqual([]);
  });

  it("the server's refusal of the key stands under the key", async () => {
    const user = userEvent.setup();
    open(keys({ people: [] }), KEEPER, () => apiError(409, "already_listed"));
    const sheet = await openAdd(user);
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Newcomer");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(PUB);
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(await sheet.findAllByText("This key is already on the list: choose its person there.")).toHaveLength(1);
  });
});

describe("Who can log in to a server: removing", () => {
  it("says what it does and what it does not, and sends the fingerprint", async () => {
    const user = userEvent.setup();
    const state = open(keys());
    const dialog = await openRemove(user);
    expect(dialog.getByText(text.SESSION_STAYS)).toBeVisible();
    expect(dialog.getByText(text.CODE_AND_MAIL)).toBeVisible();
    expect(dialog.getByText(/^The person stays on the list/)).toBeVisible();
    await user.dblClick(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:exampleengineer" }]]);
  });

  it.each([...Object.entries(text.REFUSED), ["brand_new_code", text.REFUSED_UNKNOWN] as const])("a refusal in words: %s", async (code, said) => {
    const user = userEvent.setup();
    open(keys(), KEEPER, () => apiError(409, code));
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(said)).toBeVisible();
    expect(document.body.textContent).not.toContain("from the server"); // the API's own message
  });

  it("a lost answer: nothing can be sent until a read has come back, then it says that it was not taken", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, LOST_ANSWER);
    const dialog = await openRemove(user);
    state.down = true;
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(/^The card could not be read again either/)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Remove the key" })).toBeDisabled();
    state.down = false;
    await user.click(dialog.getByRole("button", { name: "Read again" }));
    expect(await dialog.findByText(text.LOST.not_taken)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Remove the key" })).toBeEnabled();
    expect(state.sent).toHaveLength(1);
  });

  it("a lost answer of a request that was taken: the card shows it, and nothing is sent again", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, () => {
      state.keys = keys({ people: [person({ state: "removing" })], last_change: change({ action: "remove", name: "Sample Engineer", fingerprint: "SHA256:exampleengineer", state: "running" }) });
      return LOST_ANSWER();
    });
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await screen.findByText("The key of Sample Engineer is being taken off…")).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(state.sent).toHaveLength(1);
  });

  it("a lost answer behind somebody else's change: the key's own state says that it was taken", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, () => { state.keys = keys({ people: [person({ state: "removing" }), OFF], last_change: change({ state: "running" }) }); return LOST_ANSWER(); });
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect((await row("Sample Engineer")).getByText("Being removed")).toBeVisible();
    expect(state.sent).toHaveLength(1);
  });

  it.each(["host_hold", "no_ssh_key", "host_key_not_pinned"])("a check of the server itself is said in the deploy screens' words: %s", async (code) => {
    const user = userEvent.setup();
    open(keys(), KEEPER, () => apiError(409, code));
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(REFUSAL_TEXT[code]!)).toBeVisible();
  });

  it.each(["add", "remove"] as const)("removal is always possible: of a key whose last %s is unclear", async (action) => {
    const user = userEvent.setup();
    const state = open(keys({ people: [person({ state: "unclear" })], last_change: change({ action, name: "Sample Engineer", fingerprint: "SHA256:exampleengineer", state: "unclear" }) }));
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:exampleengineer" }]]));
  });

  it("removal is always possible: on a server that the last read did not reach, for a person and for another key", async () => {
    const user = userEvent.setup();
    const state = open(keys({ state: "unreachable", other_keys: [{ fingerprint: "SHA256:examplelost", type: "ssh-ed25519", label: "sample-old-laptop", can_remove: true }] }));
    expect(await addButton()).toBeDisabled();
    expect((await row("sample-old-laptop")).getByRole("button")).toBeEnabled();
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["remove/", { fingerprint: "SHA256:exampleengineer" }]]));
  });

  it.each(["never_read", "not_offered"] as const)("there is no removal on a server that is %s", async (state) => {
    open(keys({ state }));
    expect(await screen.findByText("Sample Engineer")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Take the key/ })).toBeNull();
  });

  it("a key that was unclear before a lost answer and still is: not taken, and a second press sends", async () => {
    const user = userEvent.setup();
    const state = open(keys({ people: [person({ state: "unclear" })], last_change: change({ name: "Sample Engineer", fingerprint: "SHA256:exampleengineer", state: "unclear" }) }), KEEPER, LOST_ANSWER);
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(text.LOST.not_taken)).toBeVisible();
    state.answer = undefined;
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(state.sent).toHaveLength(2);
  });

  it("a key that somebody else was already taking off says nothing about this request", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, LOST_ANSWER);
    const dialog = await openRemove(user);
    state.keys = keys({ people: [person({ state: "removing" })], last_change: change({ action: "remove", name: "Sample Engineer", fingerprint: "SHA256:exampleengineer", state: "running" }) });
    fireEvent.click(screen.getByRole("button", { name: "Read again", hidden: true })); // the card behind the window follows
    expect(await screen.findByText("Being removed")).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(text.LOST.not_taken)).toBeVisible();
  });

  it("a lost answer, and somebody else's change since: it leaves the decision to the person", async () => {
    const user = userEvent.setup();
    const state = open(keys(), KEEPER, () => { state.keys = keys({ last_change: change({}) }); return LOST_ANSWER(); });
    const dialog = await openRemove(user);
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(text.LOST.other)).toBeVisible();
  });
});

describe("Who can log in to a server: who sees it, and in which language", () => {
  const SERVER: Server = {
    id: "s1", label: "sample-prod-1", provider: "Provider X", region: "eu", address: "198.51.100.7", os: "Debian 13", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null,
    ssh_host_key_fingerprint: "SHA256:examplehost", notes: "", client: null, provider_ref: "", plan: "", maintenance: null, client_name: null, installed_release: null, installed_release_tag: null,
    installed_recorded_at: null, installed_attention: null, archived_at: null, version: 5, created_at: "2030-01-01T00:00:00Z", updated_at: "2030-01-01T00:00:00Z",
  };
  function openSheet(me: typeof KEEPER, server = SERVER) {
    return renderApp("/servers?server=s1", me, (_request, url) => {
      if (url.pathname === "/api/servers/") return Response.json(page([server]));
      if (url.pathname === "/api/servers/s1/") return Response.json(server);
      return url.pathname === "/api/servers/s1/access/" ? Response.json(keys()) : undefined;
    });
  }
  const asked = (fetch: { mock: { calls: unknown[][] } }) => fetch.mock.calls.some(([request]) => (request as Request).url.includes("/access/"));

  it("stands on a running server's page for somebody with the permission", async () => {
    openSheet(KEEPER);
    expect(await screen.findByRole("region", { name: "Who can log in (SSH)" })).toBeVisible();
  });

  it.each([["without the permission", meWith("servers.view", "servers.manage"), SERVER], ["on a planned server", KEEPER, { ...SERVER, status: "planned" }]] as const)("is not there, and not asked for, %s", async (_name, me, server) => {
    const { fetch } = openSheet(me, server as Server);
    await screen.findByText("Address and SSH host key");
    expect(screen.queryByText("Who can log in (SSH)")).toBeNull();
    expect(asked(fetch)).toBe(false);
  });

  it("speaks Arabic: the card, both windows and a failed change, with no English sentence left", async () => {
    const languages = vi.spyOn(navigator, "languages", "get").mockReturnValue(["ar-EG"]); // the card alone follows the browser
    onTestFinished(() => languages.mockRestore());
    const user = userEvent.setup();
    open(keys({ last_change: change({ state: "failed", reason: "last_key" }), other_keys: [{ fingerprint: "SHA256:exampleforeign", type: "ssh-rsa", label: null, can_remove: false }] }));
    expect(await screen.findByText("مين يقدر يدخل (SSH)")).toBeVisible();
    expect(await screen.findByText(BOARD_AR[text.REASONS.last_key!]!)).toBeVisible();
    const english = () => (document.body.textContent!.replace(/Sample \w+|SHA256:\w+/g, "").match(/[A-Za-z]{2,} [A-Za-z]{2,} [A-Za-z]{2,}/g) ?? []);
    expect(english()).toEqual([]);
    await user.click(screen.getByRole("button", { name: "ضيف مفتاح" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(BOARD_AR[text.CODE_MAIL_AND_ALERT]!);
    expect(english()).toEqual([]);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /^شيل مفتاح/ }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent(BOARD_AR[text.SESSION_STAYS]!);
    expect(english()).toEqual([]);
  });

  it("every sentence of the card and its windows has its Arabic", () => {
    const sources = import.meta.glob<string>(["./*.tsx", "!./*.test.tsx"], { eager: true, query: "?raw", import: "default" });
    const written = Object.values(sources).flatMap((source) => [...source.matchAll(/fill\("((?:[^"\\]|\\.)+)"/g), ...source.matchAll(/[?:[] "([A-Z][^"]+)"/g), ...source.matchAll(/stuck="([^"]+)"/g)].map((match) => match[1]!));
    const spoken = [...Object.values(text.REASONS), ...Object.values(text.REFUSED), ...Object.values(text.LOST), ...Object.values(text).filter((value) => typeof value === "string")];
    expect(written.length).toBeGreaterThan(60);
    expect([...written, ...spoken].filter((phrase) => !Object.hasOwn(BOARD_AR, phrase))).toEqual([]);
  });
});
