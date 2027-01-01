import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseOption, meWith, optionsOf, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { type ClientChoice, fleetApi, type Server } from "./fleetApi";
import { holdActive, hostAccess, isOwner, startsHold } from "./hostRules";

const LIVE: ClientChoice = { id: "c1", name: "Client A", kind: "customer", stage: "live", status: "active" };
const OTHER: ClientChoice = { ...LIVE, id: "c2", name: "Client B", stage: "uat" };

const SERVER: Server = {
  id: "s1", label: "web-1", provider: "Provider X", region: "eu", address: "198.51.100.7", os: "Debian 13",
  vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "provisioned", renewal_date: null,
  ssh_host_key_fingerprint: "SHA256:AAAAbbbbCCCCddddEEEEffffGGGGhhhhIIIIjjjjKKK", notes: "", client: "c1", provider_ref: "", plan: "", maintenance: null,
  client_name: "Client A", installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, archived_at: null, version: 5, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

// A held change: the new address and fingerprint are in force from the hold's end; the prior ones are what a revert restores.
const HELD: Server = {
  ...SERVER, address: "198.51.100.8", ssh_host_key_fingerprint: "SHA256:ZZZZyyyyXXXXwwwwVVVVuuuuTTTTssssRRRRqqqqPPP",
  host_hold_until: "2030-01-07T13:55:00Z", host_prior_address: SERVER.address, host_prior_fingerprint: SERVER.ssh_host_key_fingerprint,
  version: 6,
};
const OWNER = { ...meWith("servers.view", "servers.manage", "servers.set_host_key"), roles: [{ id: "r0", name: "Owner", is_system: true }] };

function serve(server: Server, overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(server);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [LIVE, OTHER], truncated: false });
    return undefined;
  };
}

async function openServer() {
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

describe("Server sheet: rules", () => {
  it("offers only the next statuses, and not decommissioning while the client is live", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.manage", "clients.view"), serve(SERVER));
    const panel = await openServer();
    expect(panel.getByText("Client A is live: suspend or archive the client before unassigning this server.")).toBeVisible();
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    const status = await optionsOf(user, form.getByRole("combobox", { name: "Status" }));
    expect(status.map((option) => option.name))
      .toEqual(["Provisioned", "Ready", "Decommissioned (not while its client is live)"]);
    expect(status.find((option) => option.name.startsWith("Decommissioned"))?.disabled).toBe(true);
  });

  it("assigns only to a client that is not archived, naming the version", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const inventory = { ...SERVER, client: null };
    renderApp("/servers?server=s1", meWith("servers.manage", "clients.view"), serve(inventory, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return Response.json({ ...inventory, client: "c2", version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer();
    const choice = panel.getByRole("combobox", { name: "Assign to a client" });
    expect((await optionsOf(user, choice)).map((option) => option.name)).toEqual(["Choose a client", "Client A", "Client B"]);
    await chooseOption(user, choice, "Client B");
    await user.click(panel.getByRole("button", { name: "Assign" }));
    await waitFor(() => expect(sent).toEqual([{ version: 5, client: "c2" }]));
  });

  it("assigns on the version seen when the client was chosen, not one that arrived meanwhile", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const inventory = { ...SERVER, client: null };
    const { store } = renderApp("/servers?server=s1", meWith("servers.manage", "clients.view"), serve(inventory, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return apiError(409, "stale_version", { version: 6, current: { ...inventory, client: "c1", version: 6 } });
      }
      return undefined;
    }));
    const panel = await openServer();
    await chooseOption(user, panel.getByRole("combobox", { name: "Assign to a client" }), "Client B");
    // another operator assigned the server meanwhile; a refresh brings version 6
    act(() => {
      store.dispatch(fleetApi.util.upsertQueryData("getServer", "s1", { ...inventory, client: "c1", version: 6 }));
    });
    await user.click(panel.getByRole("button", { name: "Assign" }));
    expect(await panel.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(sent).toEqual([{ version: 5, client: "c2" }]);
  });

  it("shows the server's refusal when a live client's server is unassigned", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.manage", "clients.view"), serve(SERVER, (request, url) =>
      url.pathname === "/api/servers/s1/" && request.method === "PATCH" ? apiError(409, "client_live") : undefined));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Unassign" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "Unassign" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("This client is live: suspend or archive the client");
  });
});

describe("a sheet opened from the server's panel", () => {
  it.each([["Edit", /^Edit server/], ["Set address and host key", /^Set the address/], ["Edit cost", /^Cost of/]])("covers it whole, with no strip of the panel beside it: %s", async (opens, name) => {
    renderApp("/servers?server=s1", meWith("servers.manage", "servers.costs", "servers.set_host_key"), serve(SERVER));
    const panel = await screen.findByRole("dialog", { name: "web-1" });
    await userEvent.setup().click(within(panel).getByRole("button", { name: opens }));
    const sheet = await screen.findByRole("dialog", { name });
    const place = (node: HTMLElement) => [...node.classList].filter((part) => /^(fixed|(inset|top|bottom|start|end|left|right|w|max-w)-)/.test(part)).sort();
    expect(place(sheet)).toContain("w-[540px]");
    expect(place(sheet)).toEqual(place(panel));
  });
});

describe("Servers page: address and host key", () => {
  it("hostAccess: the step-up action with servers.set_host_key at any status, else read only", () => {
    const manage = meWith("servers.manage");
    const hostKey = meWith("servers.set_host_key");
    expect(hostAccess(manage, { ...SERVER, status: "planned" })).toBe("read_only");
    expect(hostAccess(manage, SERVER)).toBe("read_only");
    expect(hostAccess(hostKey, SERVER)).toBe("step_up");
    expect(hostAccess(hostKey, { ...SERVER, status: "planned" })).toBe("step_up");
    expect(hostAccess(hostKey, { ...SERVER, status: "decommissioned" })).toBe("read_only");
    expect(hostAccess(hostKey, { ...SERVER, archived_at: "2026-02-01T00:00:00Z" })).toBe("read_only");
    expect(hostAccess(meWith("servers.view"), { ...SERVER, status: "planned" })).toBe("read_only");
  });

  it("isOwner and holdActive", () => {
    expect(isOwner(meWith("servers.set_host_key"))).toBe(false);
    expect(isOwner({ ...meWith(), roles: [{ id: "r1", name: "Ops", is_system: false }] })).toBe(false);
    expect(isOwner(OWNER)).toBe(true);
    expect(holdActive(SERVER)).toBe(false);
    expect(holdActive(HELD)).toBe(true);
    expect(holdActive({ ...HELD, host_hold_until: "2020-01-01T00:00:00Z" })).toBe(false);
    expect(holdActive({ ...HELD, host_hold_until: "not a date" })).toBe(false);
  });

  it.each(["planned", "provisioned"] as const)("servers.manage alone, %s server: read only in the panel and the edit form", async (status) => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.manage"), serve({ ...SERVER, status, client: null }));
    const panel = await openServer();
    expect(panel.getByText(SERVER.ssh_host_key_fingerprint)).toBeVisible(); // public, shown in full
    expect(panel.getByText(/Read only: only someone with servers.set_host_key/)).toBeVisible();
    expect(panel.queryByRole("button", { name: "Set address and host key" })).toBeNull();
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    expect(form.queryByRole("textbox", { name: "Address" })).toBeNull();
    expect(form.queryByRole("textbox", { name: /fingerprint/ })).toBeNull();
    expect(form.getByText(SERVER.ssh_host_key_fingerprint)).toBeVisible();
    expect(form.getByText("198.51.100.7")).toBeVisible();
    expect(form.getByText(/Read only. Only someone with servers.set_host_key can change them/)).toBeVisible();
  });

  it("a servers.set_host_key holder: read only in the edit form too, pointed at the separate action", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.manage", "servers.set_host_key"), serve({ ...SERVER, status: "planned", client: null }));
    const panel = await openServer();
    expect(panel.getByRole("button", { name: "Set address and host key" })).toBeVisible();
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    expect(form.queryByRole("textbox", { name: "Address" })).toBeNull();
    expect(form.getByText(/Change them with “Set address and host key” on the server's page/)).toBeVisible();
  });

  it("the edit form never sends the address or fingerprint", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/servers?server=s1", meWith("servers.manage", "servers.set_host_key"), serve({ ...SERVER, client: null }, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return Response.json({ ...SERVER, client: null, notes: "racked", version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    await user.type(form.getByRole("textbox", { name: /Notes/ }), "racked");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent).toEqual([{ version: 5, notes: "racked" }]));
  });

  it("the create form has no address or fingerprint field and never sends them", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/servers", meWith("servers.manage"), serve(SERVER, async (request, url) => {
      if (url.pathname === "/api/servers/" && request.method === "POST") {
        sent.push(await request.json());
        return Response.json({ ...SERVER, id: "s2", label: "web-2", status: "planned" }, { status: 201 });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "New server" }));
    const form = within(await screen.findByRole("dialog", { name: "Create server" }));
    expect(form.queryByRole("textbox", { name: "Address" })).toBeNull();
    expect(form.queryByRole("textbox", { name: /fingerprint/ })).toBeNull();
    expect(form.getByText(/Not set here: someone with servers.set_host_key sets them/)).toBeVisible();
    await user.type(form.getByRole("textbox", { name: "Label" }), "web-2");
    await user.click(form.getByRole("button", { name: "Create server" }));
    await waitFor(() => expect(sent).toEqual([{ label: "web-2" }]));
  });

  it("servers.set_host_key: every change asks for a fresh code, then saves; nothing of it stays in the browser", async () => {
    const user = userEvent.setup();
    const changes: unknown[] = [];
    const proofs: unknown[] = [];
    const order: string[] = [];
    let proven = false;
    const { store, router, fetch } = renderApp("/servers?server=s1", meWith("servers.set_host_key"), serve(SERVER, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        order.push("step-up");
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/host-key/") {
        order.push(proven ? "host-key" : "host-key refused");
        if (!proven) return apiError(403, "step_up_required", { purpose: "servers.set_host_key" });
        proven = false; // single use, as on the server
        changes.push(await request.json());
        return Response.json({ ...SERVER, address: "198.51.100.8", version: SERVER.version + changes.length });
      }
      return undefined;
    }));
    const panel = await openServer();
    expect(panel.getByText("These two fields decide where deployments go.")).toBeVisible();

    for (const [code, address] of [["123456", "198.51.100.8"], ["654321", "198.51.100.9"]] as const) {
      await user.click(panel.getByRole("button", { name: "Set address and host key" }));
      const form = within(screen.getByRole("dialog", { name: "Set the address and host key of web-1" }));
      expect(form.getByText("Saving starts a 1-hour hold.")).toBeVisible();
      await user.clear(form.getByLabelText("Address"));
      await user.type(form.getByLabelText("Address"), address);
      await user.click(form.getByRole("button", { name: "Confirm and start the hold" }));
      const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
      expect(stepUp.getByText(/Change a server's address or SSH host key/)).toBeVisible();
      await user.type(stepUp.getByLabelText("Authenticator code"), code);
      await user.click(stepUp.getByRole("button", { name: "Confirm" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: /Set the address/ })).toBeNull());
    }
    expect(order).toEqual(["host-key refused", "step-up", "host-key", "host-key refused", "step-up", "host-key"]);
    expect(proofs).toEqual([{ purpose: "servers.set_host_key", code: "123456" }, { purpose: "servers.set_host_key", code: "654321" }]);
    expect(changes).toEqual([{ version: 5, address: "198.51.100.8" }, { version: 5, address: "198.51.100.9" }]);
    // the codes are nowhere: not in the store (mutation arguments included), the URL or any request URL
    await act(async () => {});
    const everything = JSON.stringify(store.getState()) + router.state.location.search + requestsOf(fetch).join("\n");
    expect(everything).not.toContain("123456");
    expect(everything).not.toContain("654321");
  });

  it.each([
    ["a new server's change takes effect at once, and nothing promises a hold", null, "Saved. It takes effect now."],
    ["the message follows the server's answer when it does hold the change", HELD.host_hold_until, "Saved. The 1-hour hold has started."],
  ])("%s", async (_name, until, message) => {
    const user = userEvent.setup();
    const success = vi.spyOn(toast, "success");
    const fresh: Server = { ...SERVER, status: "planned", address: "", ssh_host_key_fingerprint: "" };
    renderApp("/servers?server=s1", meWith("servers.set_host_key"), serve(fresh, (_request, url) =>
      url.pathname === "/api/servers/s1/host-key/" ? Response.json({ ...fresh, address: "198.51.100.8", host_hold_until: until, version: 6 }) : undefined));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Set address and host key" }));
    const form = within(screen.getByRole("dialog", { name: "Set the address and host key of web-1" }));
    expect(form.getByText("It takes effect at once: this server is new.")).toBeVisible();
    expect(form.queryByText(/1-hour hold/)).toBeNull();
    const save = form.getByRole("button", { name: "Save the address and key" });
    expect(save).toBeDisabled();
    await user.type(form.getByLabelText("Address"), "198.51.100.8");
    await user.click(save);
    await waitFor(() => expect(success).toHaveBeenCalledWith(message));
    success.mockRestore();
  });

  it("a planned server that already has a release keeps the hold", () => {
    expect(startsHold({ status: "planned", installed_release: null })).toBe(false);
    expect(startsHold({ status: "planned", installed_release: "r1" })).toBe(true);
    expect(startsHold({ status: "provisioned", installed_release: null })).toBe(true);
  });

  it("is in Arabic, with no English left", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", { ...OWNER, language: "ar" }, serve(HELD));
    const panel = within(await screen.findByRole("dialog", { name: /web-1/ }));
    expect(await panel.findByRole("region", { name: "تغيير العنوان أو البصمة مستني" })).not.toHaveTextContent(/hold|revert|Address/i);
    await user.click(panel.getByRole("button", { name: "حدّد العنوان والبصمة" }));
    const form = within(await screen.findByRole("dialog", { name: /حدّد عنوان وبصمة/ }));
    expect(form.getByText("الحفظ بيبدأ ساعة انتظار.")).toBeVisible();
    expect(form.getByRole("button", { name: "أكّد وابدأ ساعة الانتظار" })).toBeDisabled();
  });

  it("during a hold the dialog says a new change starts a new hour", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.set_host_key"), serve(HELD));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Set address and host key" }));
    const form = within(screen.getByRole("dialog", { name: "Set the address and host key of web-1" }));
    expect(form.getByText(/A hold is already running: this change starts a new hour/)).toBeVisible();
  });

  it.each([
    ["permission_denied", "You don't have permission to do this."],
    ["host_key_permission_required", "change only through “Set address and host key”"],
  ])("a 403 %s is shown in the dialog, which keeps the edit", async (code, text) => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.set_host_key"), serve(SERVER, (_request, url) =>
      url.pathname === "/api/servers/s1/host-key/" ? apiError(403, code) : undefined));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Set address and host key" }));
    const form = within(screen.getByRole("dialog", { name: "Set the address and host key of web-1" }));
    await user.clear(form.getByLabelText("Address"));
    await user.type(form.getByLabelText("Address"), "198.51.100.11");
    await user.click(form.getByRole("button", { name: "Confirm and start the hold" }));
    expect(await form.findByRole("alert")).toHaveTextContent(text);
    expect(screen.queryByRole("dialog", { name: "Confirm it is you" })).toBeNull();
    expect(form.getByLabelText("Address")).toHaveValue("198.51.100.11");
  });

  it("cancelling the code: nothing is saved, and the form keeps the edit", async () => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", meWith("servers.set_host_key"), serve(SERVER, (_request, url) =>
      url.pathname === "/api/servers/s1/host-key/" ? apiError(403, "step_up_required", { purpose: "servers.set_host_key" }) : undefined));
    const panel = await openServer();
    await user.click(panel.getByRole("button", { name: "Set address and host key" }));
    const form = within(screen.getByRole("dialog", { name: "Set the address and host key of web-1" }));
    await user.clear(form.getByLabelText("Address"));
    await user.type(form.getByLabelText("Address"), "198.51.100.10");
    await user.click(form.getByRole("button", { name: "Confirm and start the hold" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Confirm it is you" })).getByRole("button", { name: "Cancel" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Confirmation with your authenticator is required");
    expect(form.getByLabelText("Address")).toHaveValue("198.51.100.10");
  });

  it("shows the fingerprint in full and monospace, selectable in one click; no clipboard call, no export", async () => {
    renderApp("/servers?server=s1", meWith("servers.view"), serve(SERVER));
    const panel = await openServer();
    const value = panel.getByText(SERVER.ssh_host_key_fingerprint);
    expect(value.tagName).toBe("CODE");
    expect(value).toHaveClass("select-all", "font-mono", "break-all");
    expect(panel.queryByRole("button", { name: /copy/i })).toBeNull();
  });
});

describe("Servers page: the host-key hold", () => {
  it("no banner without a hold, or after it ended", async () => {
    renderApp("/servers?server=s1", OWNER, serve({ ...HELD, host_hold_until: "2020-01-01T00:00:00Z" }));
    const panel = await openServer();
    expect(panel.queryByRole("region", { name: "Address or host key change on hold" })).toBeNull();
    expect(panel.queryByRole("button", { name: "Revert" })).toBeNull();
  });

  it("a non-Owner sees the banner: until when in Cairo time, new values against prior ones, and no Revert", async () => {
    renderApp("/servers?server=s1", meWith("servers.view", "servers.set_host_key"), serve(HELD));
    const panel = await openServer();
    const banner = within(panel.getByRole("region", { name: "Address or host key change on hold" }));
    expect(banner.getByText(/until 7 Jan 2030, 15:55\./)).toBeVisible(); // 13:55 UTC is 15:55 in Cairo
    expect(banner.getByText(/An Owner can revert/)).toBeVisible();
    const values = (name: string) => within(banner.getByRole("group", { name })).getAllByRole("definition").map((value) => value.textContent);
    const labels = (name: string) => within(banner.getByRole("group", { name })).getAllByRole("term").map((term) => term.textContent);
    expect(labels("Address")).toEqual(["New (on hold)", "Before the hold (a revert restores)"]);
    expect(values("Address")).toEqual(["198.51.100.8", "198.51.100.7"]);
    expect(values("Fingerprint")).toEqual([HELD.ssh_host_key_fingerprint, SERVER.ssh_host_key_fingerprint]);
    expect(banner.queryByRole("button", { name: "Revert" })).toBeNull();
  });

  it("an Owner reverts with a fresh code, on the version seen", async () => {
    const user = userEvent.setup();
    const order: string[] = [];
    const sent: unknown[] = [];
    let proven = false;
    let current: Server = HELD;
    renderApp("/servers?server=s1", OWNER, serve(HELD, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(current);
      if (url.pathname === "/api/auth/step-up/") {
        order.push("step-up");
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/host-key/revert/") {
        order.push(proven ? "revert" : "revert refused");
        if (!proven) return apiError(403, "step_up_required", { purpose: "servers.set_host_key" });
        sent.push(await request.json());
        current = { ...SERVER, host_hold_until: null, version: 7 };
        return Response.json(current);
      }
      return undefined;
    }));
    const panel = await openServer();
    const banner = within(panel.getByRole("region", { name: "Address or host key change on hold" }));
    expect(banner.getByText(/As an Owner you can revert/)).toBeVisible();
    await user.click(banner.getByRole("button", { name: "Revert" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Revert now" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(sent).toEqual([{ version: 6 }]));
    expect(order).toEqual(["revert refused", "step-up", "revert"]);
    await waitFor(() => expect(panel.queryByRole("region", { name: "Address or host key change on hold" })).toBeNull());
  });

  it.each([
    ["owner_required", "Only an Owner can revert a change of a server's address or host key."],
    ["no_host_hold", "No change of this server's address or host key is on hold any more."],
  ])("a refused revert (%s) is explained in the dialog", async (code, text) => {
    const user = userEvent.setup();
    renderApp("/servers?server=s1", OWNER, serve(HELD, (_request, url) =>
      url.pathname === "/api/servers/s1/host-key/revert/" ? apiError(code === "owner_required" ? 403 : 409, code) : undefined));
    const panel = await openServer();
    await user.click(within(panel.getByRole("region", { name: "Address or host key change on hold" })).getByRole("button", { name: "Revert" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "Revert now" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent(text);
  });
});
