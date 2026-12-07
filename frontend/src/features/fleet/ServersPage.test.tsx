import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, optionsOf, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { type ClientChoice, fleetApi, type Server } from "./fleetApi";
import { hostAccess } from "./hostRules";

const LIVE: ClientChoice = { id: "c1", name: "Client A", kind: "customer", stage: "live", status: "active" };
const OTHER: ClientChoice = { ...LIVE, id: "c2", name: "Client B", stage: "uat" };

const SERVER: Server = {
  id: "s1", label: "web-1", provider: "Provider X", region: "eu", address: "198.51.100.7", os: "Debian 13",
  vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "provisioned", renewal_date: null,
  ssh_host_key_fingerprint: "SHA256:AAAAbbbbCCCCddddEEEEffffGGGGhhhhIIIIjjjjKKK", notes: "", client: "c1", provider_ref: "", plan: "", maintenance: null,
  client_name: "Client A", installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, archived_at: null, version: 5, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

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

async function openServer(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "web-1" }));
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

describe("Servers page: gating", () => {
  it("without a servers permission: no link and no data on a direct URL", async () => {
    const { fetch } = renderApp("/servers", meWith("clients.view"), serve(SERVER));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Servers" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/servers"))).toEqual([]);
  });

  it.each(["servers.view", "servers.manage", "servers.set_host_key"])("opens with %s", async (key) => {
    const { fetch } = renderApp("/servers", meWith(key), serve(SERVER));
    expect(await screen.findByRole("button", { name: "web-1" })).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Operations" })).getByRole("link", { name: "Servers" })).toBeVisible();
    // the client's name comes with the server (client_name), for every server reader; the full client list is never read
    expect(screen.getByRole("row", { name: /web-1/ })).toHaveTextContent("Client A");
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/clients/choices/"));
    expect(requestsOf(fetch).filter((line) => line.startsWith("GET /api/clients/?") || line === "GET /api/clients/")).toEqual([]);
  });

  it("has the large page banner with the building image", async () => {
    renderApp("/servers", meWith("servers.view"), serve(SERVER));
    const banner = (await screen.findByRole("heading", { name: "Servers", level: 2 })).closest("section");
    expect(banner).not.toHaveAttribute("data-variant");
    expect(banner).toHaveClass("h-32");
    expect(banner!.querySelector("img")).not.toBeNull();
  });
});

describe("Servers page: wide table", () => {
  it("scrolls the table sideways inside its card with a drawn scrollbar, and marks the side that hides columns", async () => {
    renderApp("/servers", meWith("servers.view"), serve(SERVER));
    await screen.findByRole("button", { name: "web-1" });
    const table = screen.getByRole("table");
    const scroller = table.closest(".scroll-x-visible") as HTMLElement;
    expect(scroller).toHaveClass("overflow-auto");
    const frame = scroller.parentElement!;
    expect(frame).toHaveClass("scroll-x-frame");
    expect(frame).not.toHaveAttribute("data-more-right");
    Object.defineProperty(scroller, "scrollWidth", { configurable: true, value: 1176 });
    Object.defineProperty(scroller, "clientWidth", { configurable: true, value: 1150 });
    fireEvent.scroll(scroller);
    await waitFor(() => expect(frame).toHaveAttribute("data-more-right", "true"));
  });
});

describe("Servers page: filters", () => {
  it("applies status, assigned, client and search to the URL and the request", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/servers", meWith("servers.view", "clients.view"), serve(SERVER));
    await screen.findByRole("button", { name: "web-1" });
    await user.type(screen.getByRole("searchbox", { name: "Search servers" }), "web");
    await waitFor(() => expect(router.state.location.search).toBe("?search=web"), { timeout: 3000 });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    for (const section of ["Status", "Assignment", "Client"]) await user.click(drawer.getByRole("button", { name: section }));
    await chooseOption(user, drawer.getByRole("combobox", { name: "Status" }), "Ready");
    await chooseOption(user, drawer.getByRole("combobox", { name: "Assigned" }), "Assigned to a client");
    await chooseOption(user, drawer.getByRole("combobox", { name: "Client" }), "Client B");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=web&status=ready&assigned=true&client=c2"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/servers/?search=web&status=ready&assigned=true&client=c2"));
    expect(screen.getByRole("row", { name: /web-1/ })).toHaveTextContent("Client A");
  });
});

describe("Servers page: rules", () => {
  it("offers only the next statuses, and not decommissioning while the client is live", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.manage", "clients.view"), serve(SERVER));
    const panel = await openServer(user);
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
    renderApp("/servers", meWith("servers.manage", "clients.view"), serve(inventory, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return Response.json({ ...inventory, client: "c2", version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer(user);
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
    const { store } = renderApp("/servers", meWith("servers.manage", "clients.view"), serve(inventory, async (request, url) => {
      if (url.pathname === "/api/servers/s1/" && request.method === "PATCH") {
        sent.push(await request.json());
        return apiError(409, "stale_version", { version: 6, current: { ...inventory, client: "c1", version: 6 } });
      }
      return undefined;
    }));
    const panel = await openServer(user);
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
    renderApp("/servers", meWith("servers.manage", "clients.view"), serve(SERVER, (request, url) =>
      url.pathname === "/api/servers/s1/" && request.method === "PATCH" ? apiError(409, "client_live") : undefined));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "Unassign" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "Unassign" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("This client is live: suspend or archive the client");
  });
});

describe("Servers page: address and host key", () => {
  it("hostAccess: the form while planned with servers.manage, the step-up action with servers.set_host_key, else read only", () => {
    const manage = meWith("servers.manage");
    const hostKey = meWith("servers.set_host_key");
    expect(hostAccess(manage, { ...SERVER, status: "planned" })).toBe("form");
    expect(hostAccess(manage, SERVER)).toBe("read_only");
    expect(hostAccess(hostKey, SERVER)).toBe("step_up");
    expect(hostAccess(hostKey, { ...SERVER, status: "decommissioned" })).toBe("read_only");
    expect(hostAccess(hostKey, { ...SERVER, archived_at: "2026-02-01T00:00:00Z" })).toBe("read_only");
    expect(hostAccess(meWith("servers.view"), { ...SERVER, status: "planned" })).toBe("read_only");
  });

  it("servers.manage alone: a provisioned server's address and fingerprint are read only, in the panel and the form", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.manage"), serve(SERVER));
    const panel = await openServer(user);
    expect(panel.getByText(SERVER.ssh_host_key_fingerprint)).toBeVisible(); // public, shown as is
    expect(panel.getByText(/Read only: once a server is provisioned/)).toBeVisible();
    expect(panel.queryByRole("button", { name: "Change address or host key" })).toBeNull();
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    expect(form.queryByLabelText("Address")).toBeNull();
    expect(form.queryByLabelText(/fingerprint/)).toBeNull();
  });

  it("servers.manage on a planned server: the fields are in the form, with the warning", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.manage"), serve({ ...SERVER, status: "planned", client: null }));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("dialog", { name: "Edit server web-1" }));
    expect(form.getByLabelText("Address")).toHaveValue("198.51.100.7");
    expect(form.getByText("These two fields decide where deployments go.")).toBeVisible();
  });

  it("servers.set_host_key: every change asks for a fresh code, and nothing of it stays in the browser", async () => {
    const user = userEvent.setup();
    const changes: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    const { store, router, fetch } = renderApp("/servers", meWith("servers.set_host_key"), serve(SERVER, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/host-key/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "servers.set_host_key" });
        proven = false; // single use, as on the server
        changes.push(await request.json());
        return Response.json({ ...SERVER, address: "198.51.100.8", version: SERVER.version + changes.length });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    expect(panel.getByText("These two fields decide where deployments go.")).toBeVisible();

    for (const [code, address] of [["123456", "198.51.100.8"], ["654321", "198.51.100.9"]] as const) {
      await user.click(panel.getByRole("button", { name: "Change address or host key" }));
      const form = within(screen.getByRole("dialog", { name: "Change the address or host key of web-1" }));
      await user.clear(form.getByLabelText("Address"));
      await user.type(form.getByLabelText("Address"), address);
      await user.click(form.getByRole("button", { name: "Confirm and save" }));
      const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
      expect(stepUp.getByText(/Change a server's address or SSH host key/)).toBeVisible();
      await user.type(stepUp.getByLabelText("Authenticator code"), code);
      await user.click(stepUp.getByRole("button", { name: "Confirm" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: /Change the address/ })).toBeNull());
    }
    expect(proofs).toEqual([{ purpose: "servers.set_host_key", code: "123456" }, { purpose: "servers.set_host_key", code: "654321" }]);
    expect(changes).toEqual([{ version: 5, address: "198.51.100.8" }, { version: 5, address: "198.51.100.9" }]);
    // the codes are nowhere: not in the store (mutation arguments included), the URL or any request URL
    await act(async () => {});
    const everything = JSON.stringify(store.getState()) + router.state.location.search + requestsOf(fetch).join("\n");
    expect(everything).not.toContain("123456");
    expect(everything).not.toContain("654321");
  });

  it("cancelling the code: nothing is saved, and the form keeps the edit", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.set_host_key"), serve(SERVER, (_request, url) =>
      url.pathname === "/api/servers/s1/host-key/" ? apiError(403, "step_up_required", { purpose: "servers.set_host_key" }) : undefined));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "Change address or host key" }));
    const form = within(screen.getByRole("dialog", { name: "Change the address or host key of web-1" }));
    await user.clear(form.getByLabelText("Address"));
    await user.type(form.getByLabelText("Address"), "198.51.100.10");
    await user.click(form.getByRole("button", { name: "Confirm and save" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Confirm it is you" })).getByRole("button", { name: "Cancel" }));
    expect(await form.findByRole("alert")).toHaveTextContent("Confirmation with your authenticator is required");
    expect(form.getByLabelText("Address")).toHaveValue("198.51.100.10");
  });
});
