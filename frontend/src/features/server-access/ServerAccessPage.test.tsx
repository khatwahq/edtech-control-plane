import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { FAILED, KEY_ERRORS, OTHER_ERRORS, pastedProblem } from "./keyText";
import type { AccessKey, ServerAccess } from "./serverAccessApi";

const PUB = `ssh-ed25519 ${"AAAAexample".repeat(6)} someone@laptop`;
const KEEPER = meWith("servers.access.manage");
const row = (over: Partial<AccessKey>): AccessKey => ({
  id: "k1", name: "Sample Engineer", type: "ssh-ed25519", fingerprint: "SHA256:exampleexampleexample", added_by: "Sample Owner", added_at: "2030-01-05T10:00:00Z", removed_by: null, removed_at: null, servers: [], ...over,
});
const ON = [{ id: "s1", label: "sample-prod-1" }, { id: "s2", label: "sample-prod-2" }];

function open(first: ServerAccess, me = KEEPER, refuse?: Response) {
  const state = { list: first, sent: [] as [string, unknown][] };
  renderApp("/server-access", me, async (request, url) => {
    if (!url.pathname.startsWith("/api/server-access/")) return undefined;
    if (request.method === "GET") return Response.json(state.list);
    state.sent.push([url.pathname, await request.json()]);
    return refuse?.clone() ?? Response.json(row({}), { status: 201 });
  });
  return state;
}

describe("Server access", () => {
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

  it("removing names the servers that keep the key, and promises nothing more", async () => {
    const user = userEvent.setup();
    const state = open({ keys: [row({ servers: ON })], removed: [] });
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Remove the key of Sample Engineer?" }));
    expect(dialog.getByText(/STAYS on these servers until someone deletes it there by hand: sample-prod-1, sample-prod-2\.$/)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Remove the key" }));
    await waitFor(() => expect(state.sent).toEqual([["/api/server-access/k1/remove/", {}]]));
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
