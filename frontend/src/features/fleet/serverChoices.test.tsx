import { setupListeners } from "@reduxjs/toolkit/query/react";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { onTestFinished } from "vitest";

import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const entry = (id: string, name: string, extra = {}) => ({ id, name, order: 1, is_active: true, is_default: false, version: 1, servers: 0, ...extra });
const CATALOGS = {
  providers: [entry("p1", "Contabo", { is_default: true }), entry("p2", "Hetzner")],
  plans: [
    entry("n1", "Cloud VPS 10", { provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75, is_default: true }),
    entry("n2", "CX22", { provider: "p2", vcpu: 2, ram_mb: 4096, disk_gb: 40 }),
  ],
  regions: [entry("r1", "Nuremberg", { provider: "p1", is_default: true }), entry("r2", "Helsinki", { provider: "p2" })],
};

function serve(sent: unknown[], catalogs: object = CATALOGS) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/catalogs/") return Response.json(catalogs);
    if (request.method === "POST" && url.pathname === "/api/servers/") {
      sent.push(await request.json());
      return Response.json({ id: "new", version: 1 }, { status: 201 });
    }
    return url.pathname === "/api/clients/" || url.pathname === "/api/servers/" ? Response.json(page([])) : undefined;
  };
}

async function openCreate(catalogs?: object) {
  const user = userEvent.setup();
  const sent: unknown[] = [];
  const { store } = renderApp("/servers", meWith("servers.view", "servers.manage"), serve(sent, catalogs));
  await user.click((await screen.findAllByRole("button", { name: /^(Create|New) server$/ }))[0]!);
  const form = within(await screen.findByRole("dialog", { name: "Create server" }));
  await user.type(form.getByLabelText(/^Label/), "demo-1");
  const create = () => user.click(form.getByRole("button", { name: "Create server" }));
  return { user, sent, form, create, store };
}

describe("the server form picks from the catalogs", () => {
  it("starts on the defaults and sends the chosen names with the plan's sizes", async () => {
    const { sent, form, create } = await openCreate();
    await waitFor(() => expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Cloud VPS 10"));
    expect(form.queryByRole("textbox", { name: "Provider" })).toBeNull();
    expect(form.queryByLabelText("RAM (MB)")).toBeNull(); // the plan says it
    expect(form.getByText("8 GB")).toBeVisible();
    expect(form.getByText("Ubuntu 24.04 LTS")).toBeVisible();
    await create();
    await waitFor(() => expect(sent).toEqual([{
      label: "demo-1", provider: "Contabo", plan: "Cloud VPS 10", region: "Nuremberg", os: "Ubuntu 24.04 LTS", vcpu: 4, ram_mb: 8192, disk_gb: 75,
    }]));
  });

  it("another provider drops the old plan, region and sizes", async () => {
    const { user, sent, form, create } = await openCreate();
    await waitFor(() => expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Cloud VPS 10"));
    await user.click(form.getByRole("combobox", { name: "Provider" }));
    await user.click(await screen.findByRole("option", { name: "Hetzner" }));
    expect(form.getByRole("combobox", { name: "Plan" })).toHaveTextContent("Not set");
    await create();
    await waitFor(() => expect(sent).toEqual([{ label: "demo-1", provider: "Hetzner", os: "Ubuntu 24.04 LTS" }]));
  });

  it("offers a provider added in Settings meanwhile, and keeps what was typed", async () => {
    const lists = { providers: [] as object[], plans: [], regions: [] };
    const { user, form, store } = await openCreate(lists);
    onTestFinished(setupListeners(store.dispatch)); // as App does
    await form.findByRole("link", { name: "Add providers in Settings" });
    lists.providers.push(entry("p9", "New host"));
    fireEvent.focus(window);
    await waitFor(() => expect(form.queryByRole("link", { name: "Add providers in Settings" })).toBeNull());
    await user.click(form.getByRole("combobox", { name: "Provider" }));
    expect(await screen.findByRole("option", { name: "New host" })).toBeVisible();
    expect(screen.getByLabelText(/^Label/)).toHaveValue("demo-1");
  });

  it("offers a list of OS images once Settings keeps one", async () => {
    const { sent, form, create } = await openCreate({ ...CATALOGS, os_images: [entry("o1", "Debian 13", { is_default: true })] });
    await waitFor(() => expect(form.getByRole("combobox", { name: "Operating system" })).toHaveTextContent("Debian 13"));
    await create();
    await waitFor(() => expect(sent).toEqual([expect.objectContaining({ os: "Debian 13" })]));
  });

  it("with no entries yet, sizes can still be typed and the lists are added in Settings", async () => {
    const { form } = await openCreate({ providers: [], plans: [], regions: [] });
    expect(await form.findByRole("link", { name: "Add providers in Settings" })).toHaveAttribute("href", "/catalogs?list=providers");
    expect(form.getByRole("link", { name: "Add providers in Settings" })).toHaveAttribute("target", "_blank"); // the typed form stays
    expect(form.getByLabelText("RAM (MB)")).toBeVisible();
  });
});

describe("editing a server", () => {
  async function openEdit(server: object, stale?: object) {
    const user = userEvent.setup();
    const sent: Record<string, unknown>[] = [];
    const row = {
      id: "s1", version: 1, label: "demo-1", client: null, status: "planned", provider: "Contabo", provider_ref: "", plan: "Cloud VPS 10", region: "Nuremberg", os: "",
      vcpu: 4, ram_mb: 8192, disk_gb: 75, renewal_date: null, address: "", ssh_host_key_fingerprint: "", host_hold_until: null, installed_release_tag: null, archived_at: null,
      created_at: "2026-12-01T08:00:00Z", updated_at: "2026-12-01T08:00:00Z", ...server,
    };
    renderApp("/servers?server=s1", meWith("servers.view", "servers.manage"), async (request, url) => {
      if (url.pathname === "/api/catalogs/") return Response.json(CATALOGS);
      if (url.pathname === "/api/servers/") return Response.json(page([row]));
      if (url.pathname === "/api/servers/s1/") {
        if (request.method === "PATCH") {
          sent.push(await request.json() as Record<string, unknown>);
          if (stale) return apiError(409, "stale_version", { version: 2, current: { ...row, ...stale, version: 2 } });
        }
        return Response.json(row);
      }
      return url.pathname === "/api/clients/" ? Response.json(page([])) : undefined;
    });
    await user.click(await screen.findByRole("button", { name: /^Edit( server)?$/ }));
    const form = within(await screen.findByRole("dialog", { name: /Edit/ }));
    return { user, sent, form };
  }

  it("does not claim a system the server was not recorded with, and lets it be set", async () => {
    const { user, sent, form } = await openEdit({ os: "" });
    const os = await form.findByRole("combobox", { name: "Operating system" });
    expect(os).toHaveTextContent("Not set");
    await user.click(os);
    await user.click(await screen.findByRole("option", { name: "Ubuntu 24.04 LTS" }));
    await user.click(form.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1, os: "Ubuntu 24.04 LTS" }]));
  });

  it("does not call another system the only supported one", async () => {
    const { form } = await openEdit({ os: "Debian 12" });
    expect(await form.findByRole("combobox", { name: "Operating system" })).toHaveTextContent("Debian 12");
    expect(form.queryByText("The only supported system.")).toBeNull();
  });

  it("after someone else set another system, offers it as recorded and never as the only supported one", async () => {
    const { user, form } = await openEdit({ os: "Ubuntu 24.04 LTS" }, { os: "Debian 12" });
    expect(await form.findByText("The only supported system.")).toBeVisible();
    await user.type(form.getByLabelText(/^Label/), "x");
    await user.click(form.getByRole("button", { name: "Save changes" }));
    expect(await form.findByRole("combobox", { name: "Operating system" })).toHaveTextContent("Debian 12");
    expect(form.queryByText("The only supported system.")).toBeNull();
  });

  it("says once why a provider outside Settings has no plans or regions", async () => {
    const { form } = await openEdit({ provider: "Old host", plan: "", region: "" });
    expect(await form.findAllByText(/^This provider is not in Settings/)).toHaveLength(1);
    expect(form.queryByText("Choose a provider first.")).toBeNull();
  });
});
