import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { toast } from "sonner";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith } from "@/test/api";
import { renderApp, renderPart } from "@/test/renderApp";

import { FAILED, KEY_ERRORS, OTHER_ERRORS, pastedProblem } from "./keyText";
import { RemovePerson } from "./RemovePerson";
import { type AccessKey, type ServerAccess, serverAccessApi } from "./serverAccessApi";
import { ARCHIVED_WAY, LOST, REFUSED_UNKNOWN, SESSION_STAYS, namesIn } from "./serverKeysText";

const PUB = `ssh-ed25519 ${"AAAAexample".repeat(6)} someone@laptop`;
const KEEPER = meWith("servers.access.manage");
const row = (over: Partial<AccessKey>): AccessKey => ({
  id: "k1", name: "Sample Engineer", type: "ssh-ed25519", fingerprint: "SHA256:exampleexampleexample", added_by: "Sample Owner", added_at: "2030-01-05T10:00:00Z", removed_by: null, removed_at: null, servers: [], ...over,
});
const ON = [{ id: "s1", label: "sample-prod-1", archived: false }, { id: "s2", label: "sample-prod-2", archived: false }];
const OLD = { id: "s3", label: "sample-old-1", archived: true };

function open(first: ServerAccess, me = KEEPER, refuse?: Response) {
  const state = { list: first, sent: [] as [string, unknown][], /** The reads fail. */ down: false, /** How the list stands after the next request. */ after: null as ServerAccess | null };
  const { store } = renderApp("/server-access", me, async (request, url) => {
    if (!url.pathname.startsWith("/api/server-access/")) return undefined;
    if (request.method === "GET") return state.down ? new Response("", { status: 502 }) : Response.json(state.list);
    state.sent.push([url.pathname, await request.json()]);
    if (state.after) state.list = state.after;
    return refuse?.clone() ?? Response.json(row({}), { status: 201 });
  });
  return Object.assign(state, { store });
}

describe("Server access", () => {
  it("says nothing of a key that comes back: a server keeps what was taken off it", async () => {
    open({ keys: [row({})], removed: [] });
    expect(await screen.findByText(/^Each server prepared from now on lets these people in\. At least/)).toBeVisible();
  });

  it("the remove window of one person never becomes another's", async () => {
    const user = userEvent.setup();
    function Two() {
      const [id, setId] = useState("k1");
      return <><button onClick={() => setId("k2")}>Other person</button><RemovePerson row={row({ id, name: id === "k1" ? "Sample Engineer" : "Sample Helper", servers: ON })} onLeaving={() => {}} /></>;
    }
    const sent: string[] = [];
    renderPart(<Two />, KEEPER, (request, url) => { if (request.method === "POST") sent.push(url.pathname); return apiError(409, "brand_new_code"); });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Remove the key of Sample Engineer?" }));
    await user.click(dialog.getByRole("radio", { name: "Only off the list" }));
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(REFUSED_UNKNOWN)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Other person", hidden: true }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(sent).toHaveLength(1);
  });

  it("in an Arabic sentence each server's name is kept apart, and the list runs from the right", () => {
    expect(namesIn(["sample-prod-1", "sample-prod-2"], "en")).toBe("sample-prod-1, sample-prod-2");
    expect(namesIn(["sample-prod-1", "sample-prod-2"], "ar")).toBe("\u200f\u2068sample-prod-1\u2069، \u2068sample-prod-2\u2069");
  });

  it("an empty list says why one key is needed, and adds the first", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [], removed: [] });
    expect(await screen.findByText("No one is on the list yet")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Add a key" }));
    const sheet = within(screen.getByRole("dialog", { name: "Add a person's key" }));
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(sheet.getByText("Write the person's name.")).toBeVisible();
    expect(sheet.getByText("Paste the key.")).toBeVisible();
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Engineer");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(`${PUB}\n`);
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(state.sent).toEqual([["/api/server-access/", { name: "Sample Engineer", public_key: PUB }]]);
  });

  it("a private key is refused in the browser and never sent", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [], removed: [] });
    await user.click(await screen.findByRole("button", { name: "Add a key" }));
    const sheet = within(screen.getByRole("dialog"));
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Engineer");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(["-----BEGIN OPENSSH", "PRIVATE KEY-----\nexample"].join(" "));
    expect(sheet.getByText(KEY_ERRORS.private_key!)).toBeVisible(); // at once, before any press
    expect(sheet.getByLabelText(/^The public key/)).toHaveValue("");
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(state.sent).toEqual([]);
  });

  it("the server's refusal of a key stands under the key", async () => {
    const user = userEvent.setup();
    open({ keys: [row({})], removed: [] }, KEEPER, apiError(409, "already_listed"));
    await user.click(await screen.findByRole("button", { name: "Add a key" }));
    const sheet = within(screen.getByRole("dialog"));
    await user.type(sheet.getByLabelText(/^Whose key is it/), "Sample Engineer");
    await user.click(sheet.getByLabelText(/^The public key/));
    await user.paste(PUB);
    await user.click(sheet.getByRole("button", { name: "Add the key" }));
    expect(await sheet.findByText(KEY_ERRORS.already_listed!)).toBeVisible();
  });

  it("a person who leaves goes off the list and off all servers, and the window says what stays open", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON })], removed: [] });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Remove the key of Sample Engineer?" }));
    expect(dialog.getByRole("radio", { name: "Off the list and off all servers" })).toBeChecked();
    expect(dialog.getByText("For somebody who leaves. The key also comes off: sample-prod-1, sample-prod-2.")).toBeVisible();
    expect(dialog.getByText(SESSION_STAYS)).toBeVisible();
    await user.dblClick(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(state.sent).toEqual([["/api/server-access/k1/remove-everywhere/", {}]]); // two presses, one request
  });

  it("only off the list: sends what it always sent, and says that the person can still log in", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON })], removed: [] });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    await user.click(dialog.getByRole("radio", { name: "Only off the list" }));
    expect(dialog.getByText("The key stays on these servers, and the person can still log in there: sample-prod-1, sample-prod-2.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["/api/server-access/k1/remove/", {}]]));
  });

  it("a person on no server is asked nothing more", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({})], removed: [] });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    expect(dialog.queryByRole("radio")).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["/api/server-access/k1/remove/", {}]]));
  });

  it("a refusal stays in the window in words; an unknown code is never shown raw", async () => {
    const user = userEvent.setup();
    open({ keys: [row({ servers: ON })], removed: [] }, KEEPER, apiError(409, "brand_new_code"));
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(REFUSED_UNKNOWN);
    expect(screen.queryByText(/brand_new_code/)).toBeNull();
  });

  it("a lost answer: the list is read again first, and only then it can be sent again", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON })], removed: [] }, KEEPER, new Response("", { status: 502 }));
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    state.down = true;
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText("The list could not be read again either. Until it is read, nothing more can be sent from here.")).toBeVisible();
    expect(dialog.getByRole("button", { name: "Remove the key" })).toBeDisabled();
    state.down = false;
    await user.click(dialog.getByRole("button", { name: "Read again" }));
    expect(await dialog.findByText(LOST.not_taken)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Remove the key" })).toBeEnabled();
    expect(state.sent).toHaveLength(1);
  });

  it("a lost answer of a request that was taken: the person is off the list, and nothing is sent again", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON })], removed: [] }, KEEPER, new Response("", { status: 502 }));
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    state.after = { keys: [], removed: [row({ servers: ON, removed_by: "Sample Owner", removed_at: "2030-02-01T10:00:00Z" })] };
    await user.click(screen.getByRole("button", { name: "Remove the key" }));
    expect(await screen.findByRole("region", { name: "Removed, but still on a server" })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(state.sent).toHaveLength(1);
  });

  it("somebody off the list already leaves all servers from here; it says started, never done", async () => {
    const user = userEvent.setup();
    const LEFT = row({ id: "k2", name: "Sample Leaver", servers: ON, removed_by: "Sample Owner", removed_at: "2030-02-01T10:00:00Z" });
    const state = open({ keys: [], removed: [LEFT] }, KEEPER, Response.json({ id: "k2", servers: ON }, { status: 202 }));
    await user.click(await screen.findByRole("button", { name: "Take off all servers" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Take the key of Sample Leaver off all servers?" }));
    expect(dialog.queryByRole("radio")).toBeNull();
    expect(dialog.getByText("The key comes off: sample-prod-1, sample-prod-2.")).toBeVisible();
    await user.dblClick(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await screen.findByText("Taking the key off has started on: sample-prod-1, sample-prod-2. Each server's page shows how it ends.")).toBeVisible();
    expect(state.sent).toEqual([["/api/server-access/k2/remove-everywhere/", {}]]);
  });

  it("a lost answer for somebody off the list: the list cannot tell, and it says so", async () => {
    const user = userEvent.setup();
    open({ keys: [], removed: [row({ servers: ON, removed_at: "2030-02-01T10:00:00Z" })] }, KEEPER, new Response("", { status: 502 }));
    await user.click(await screen.findByRole("button", { name: "Take off all servers" }));
    const dialog = within(screen.getByRole("alertdialog"));
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(LOST.unsaid)).toBeVisible();
    expect(screen.queryByText(/^Taking the key off has started/)).toBeNull();
  });

  it("not taken by the read after it, and off the list by a later one: the window goes with the row", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON }), row({ id: "k5", name: "Sample Other" })], removed: [] }, KEEPER, new Response("", { status: 502 }));
    await user.click((await screen.findAllByRole("button", { name: "Remove" }))[0]!);
    const dialog = within(screen.getByRole("alertdialog"));
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await dialog.findByText(LOST.not_taken)).toBeVisible();
    state.list = { keys: [row({ id: "k5", name: "Sample Other" })], removed: [row({ servers: ON, ...LEFT_AT })] };
    act(() => { state.store.dispatch(serverAccessApi.util.invalidateTags(["ServerAccess"])); });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(await screen.findByRole("region", { name: "Removed, but still on a server" })).toBeVisible();
    expect(state.sent).toHaveLength(1);
  });

  const NO_WAY_IN = "archived: the panel cannot take it off there";
  const LEFT_AT = { removed_by: "Sample Owner", removed_at: "2030-02-01T10:00:00Z" };

  it("an archived server in the list and among those still on a server: said so, with the way out", async () => {
    open({ keys: [row({ servers: [OLD] })], removed: [row({ id: "k2", name: "Sample Leaver", servers: [ON[0]!, OLD], ...LEFT_AT }), row({ id: "k3", name: "Sample Veteran", servers: [OLD], ...LEFT_AT })] });
    const table = within(await screen.findByRole("table"));
    expect(table.getAllByText(NO_WAY_IN).length).toBeGreaterThan(0);
    expect(table.queryByText("On no server yet")).toBeNull();
    const part = within(screen.getByRole("region", { name: "Removed, but still on a server" }));
    expect(part.getAllByText(NO_WAY_IN)).toHaveLength(2);
    expect(part.getByText(ARCHIVED_WAY)).toBeVisible();
    expect(part.getAllByRole("button", { name: "Take off all servers" })).toHaveLength(1); // nothing to start for the one on an archived server only
  });

  it("somebody who leaves, and is on a running and an archived server: started on the one, never on the other", async () => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "success");
    const state = open({ keys: [row({ servers: [ON[0]!, OLD] })], removed: [] }, KEEPER, Response.json({ id: "k1", servers: [ON[0], OLD] }, { status: 202 }));
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    expect(dialog.getByText("For somebody who leaves. The key also comes off: sample-prod-1.")).toBeVisible();
    expect(dialog.getByText("The key stays on these servers, and the person can still log in there: sample-prod-1, sample-old-1.")).toBeVisible();
    expect(dialog.getByText("The panel cannot take it off an archived server: sample-old-1.")).toBeVisible();
    expect(dialog.getByText(ARCHIVED_WAY)).toBeVisible();
    state.after = { keys: [], removed: [row({ servers: [ON[0]!, OLD], ...LEFT_AT })] };
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    expect(await screen.findByText("Taking the key off has started on: sample-prod-1. Each server's page shows how it ends.")).toBeVisible();
    await waitFor(() => expect(said).toHaveBeenLastCalledWith("Sample Engineer is off the list. Taking the key off has started on: sample-prod-1. The panel cannot take it off an archived server: sample-old-1."));
    expect(state.sent).toEqual([["/api/server-access/k1/remove-everywhere/", {}]]);
  });

  it("somebody who is on an archived server only still leaves the list, and nothing is called started or gone", async () => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "success");
    const state = open({ keys: [row({ servers: [OLD] })], removed: [] }, KEEPER, Response.json({ id: "k1", servers: [OLD] }, { status: 202 }));
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog"));
    expect(dialog.queryByRole("radio")).toBeNull();
    expect(dialog.getByText("The panel cannot take it off an archived server: sample-old-1.")).toBeVisible();
    expect(dialog.queryByText(/It is on no server/)).toBeNull();
    state.after = { keys: [], removed: [row({ servers: [OLD], ...LEFT_AT })] };
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(said).toHaveBeenLastCalledWith("Sample Engineer is off the list. The panel cannot take it off an archived server: sample-old-1."));
    expect(screen.queryByText(/has started|on no server/)).toBeNull();
    expect(state.sent).toEqual([["/api/server-access/k1/remove-everywhere/", {}]]);
  });

  it("no sentence says any more that the panel cannot take a key off a running server", async () => {
    open({ keys: [row({ servers: ON })], removed: [row({ id: "k2", name: "Sample Leaver", servers: ON })] }, meWith("servers.access.manage", "servers.view"));
    expect(await screen.findByText(/Take the key off all of them here, or off one on its own page\.$/)).toBeVisible();
    expect(screen.getByRole("link", { name: "sample-prod-1" })).toHaveAttribute("href", "/servers?server=s1");
    expect(document.body.textContent).not.toMatch(/cannot take a key off|by hand/);
  });

  it("a removed key that is still on a server is shown with where it is", async () => {
    open({ keys: [row({})], removed: [row({ id: "k2", name: "Sample Leaver", servers: ON, removed_by: "Sample Owner", removed_at: "2030-02-01T10:00:00Z" })] });
    const part = within(await screen.findByRole("region", { name: "Removed, but still on a server" }));
    expect(part.getByText("Sample Leaver")).toBeVisible();
    expect(part.getByText("sample-prod-2")).toBeVisible();
  });

  it("is closed without its permission", async () => {
    open({ keys: [row({})], removed: [] }, meWith("servers.view", "servers.manage"));
    await screen.findByRole("main");
    expect(screen.queryByText("Server access (SSH)")).toBeNull();
  });

  it("knows a public key from what is not one", () => {
    expect([PUB, "", "ssh-ed25519 short", "ssh-dss AAAAB3", "sk-ssh-ed25519@openssh.com AAAA", "hello", `${PUB}\n${PUB}`].map(pastedProblem)).toEqual([
      null, null, KEY_ERRORS.not_a_public_key, KEY_ERRORS.key_type, KEY_ERRORS.key_type, KEY_ERRORS.not_a_public_key, KEY_ERRORS.not_a_public_key,
    ]);
  });

  it("every refusal has its Arabic", () => {
    expect([...Object.values(KEY_ERRORS), ...Object.values(OTHER_ERRORS), FAILED].filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
  });
});
