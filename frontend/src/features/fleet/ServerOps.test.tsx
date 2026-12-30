import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Server } from "./fleetApi";

const READY: Server = {
  id: "s1", label: "web-1", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Debian 13", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "",
  notes: "", client: null, client_name: null, installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, maintenance: null, archived_at: null, version: 5,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

function serve(server: Server, overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(server);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    return undefined;
  };
}

async function openServer(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "web-1" }));
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

describe("Maintenance", () => {
  it("starts on a ready server with a reason and an end, on the version seen", async () => {
    const user = userEvent.setup();
    const sent: Record<string, unknown>[] = [];
    renderApp("/servers", meWith("servers.manage"), serve(READY, async (request, url) => {
      if (url.pathname === "/api/servers/s1/maintenance/start/") {
        sent.push(await request.json());
        return Response.json({ ...READY, status: "maintenance", version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    expect(panel.queryByRole("button", { name: "End maintenance" })).toBeNull();
    await user.click(panel.getByRole("button", { name: "Start maintenance" }));
    const form = within(await screen.findByRole("dialog", { name: "Start maintenance on web-1" }));
    await user.type(form.getByRole("textbox", { name: "Reason" }), "disk resize");
    await user.click(form.getByRole("button", { name: "Start maintenance" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ version: 5, reason: "disk resize" });
    const hours = (Date.parse(String(sent[0]?.until)) - Date.now()) / 3_600_000;
    expect(hours).toBeGreaterThan(1.9);
    expect(hours).toBeLessThan(2.1);
  });

  it("shows the server's refusal: re-entry within the hour is for an Owner", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.manage"), serve(READY, (_request, url) =>
      url.pathname === "/api/servers/s1/maintenance/start/" ? apiError(403, "owner_required") : undefined));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "Start maintenance" }));
    const form = within(await screen.findByRole("dialog", { name: "Start maintenance on web-1" }));
    await user.type(form.getByRole("textbox", { name: "Reason" }), "again");
    await user.click(form.getByRole("button", { name: "Start maintenance" }));
    expect(await form.findByText(/only an Owner can start it again/)).toBeVisible();
  });

  it("ends from the server panel, and Edit never offers the maintenance status", async () => {
    const user = userEvent.setup();
    const inMaintenance: Server = {
      ...READY, status: "maintenance",
      maintenance: { id: "w1", started_at: "2026-12-06T10:00:00Z", planned_end: "2026-12-06T12:00:00Z", ended_at: null, reason: "disk resize" },
    };
    const sent: unknown[] = [];
    renderApp("/servers", meWith("servers.manage"), serve(inMaintenance, async (request, url) => {
      if (url.pathname === "/api/servers/s1/maintenance/end/") {
        sent.push(await request.json());
        return Response.json({ ...READY, version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    expect(panel.getByText(/disk resize/)).toBeVisible();
    expect(panel.getByText(/disk resize/)).toHaveTextContent(/until 6 Dec 2026, 14:00$/); // Cairo time
    expect(panel.queryByRole("button", { name: "Start maintenance" })).toBeNull();
    await user.click(panel.getByRole("button", { name: "End maintenance" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "End maintenance" }));
    await waitFor(() => expect(sent).toEqual([{ version: 5 }]));
  });

  it("is not offered to a reader", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view"), serve(READY));
    const panel = await openServer(user);
    expect(panel.queryByRole("button", { name: "Start maintenance" })).toBeNull();
    expect(panel.queryByText("Cost")).toBeNull();
  });
});

describe("Cost", () => {
  it("is shown and edited only with servers.costs, all three fields together", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const priced = { ...READY, cost_amount: null, cost_currency: "", cost_period: "" as const };
    renderApp("/servers", meWith("servers.view", "servers.costs"), serve(priced, async (request, url) => {
      if (url.pathname === "/api/servers/s1/cost/") {
        sent.push(await request.json());
        return Response.json({ ...priced, cost_amount: "24.50", cost_currency: "EUR", cost_period: "month", version: 6 });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    expect(panel.getByText("Cost")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Start maintenance" })).toBeNull(); // servers.costs is not servers.manage
    await user.click(panel.getByRole("button", { name: "Edit cost" }));
    const form = within(await screen.findByRole("dialog", { name: "Cost of web-1" }));
    await user.type(form.getByRole("textbox", { name: "Amount" }), "24.50");
    await user.type(form.getByRole("textbox", { name: /Currency/ }), "eur");
    await chooseOption(user, form.getByRole("combobox", { name: "Period" }), "Per month");
    await user.click(form.getByRole("button", { name: "Save cost" }));
    await waitFor(() => expect(sent).toEqual([{ version: 5, cost_amount: "24.50", cost_currency: "EUR", cost_period: "month" }]));
  });

  it("says a wrong amount or currency under its field, in Arabic, and sends nothing", async () => {
    const user = userEvent.setup();
    const priced = { ...READY, cost_amount: "24.50", cost_currency: "EUR", cost_period: "month" as const };
    const { fetch } = renderApp("/servers", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve(priced));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "عدّل التكلفة" }));
    const dialog = await screen.findByRole("dialog", { name: /^تكلفة/ });
    const form = within(dialog);
    await user.clear(form.getByRole("textbox", { name: /المبلغ/ }));
    await user.type(form.getByRole("textbox", { name: /المبلغ/ }), "24.505");
    await user.clear(form.getByRole("textbox", { name: /العملة/ }));
    await user.type(form.getByRole("textbox", { name: /العملة/ }), "E1");
    await user.click(form.getByRole("button", { name: "احفظ التكلفة" }));
    expect(await form.findByText("اكتب مبلغ، بالكتير رقمين بعد العلامة.")).toBeVisible();
    expect((dialog.textContent ?? "").replace(/web-1|EUR|USD/g, "").match(/[A-Za-z]{2,}/g)).toBeNull();
    expect(fetch.mock.calls.some(([request]) => (request as Request).url.includes("/cost/"))).toBe(false);
  });

  it("takes an amount typed in Arabic digits as the plain number", async () => {
    const user = userEvent.setup();
    renderApp("/servers", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve({ ...READY, cost_amount: null, cost_currency: "", cost_period: "" }));
    const panel = await openServer(user);
    await user.click(panel.getByRole("button", { name: "عدّل التكلفة" }));
    const amount = within(await screen.findByRole("dialog", { name: /^تكلفة/ })).getByRole("textbox", { name: /المبلغ/ });
    await user.type(amount, "٢٤٫٥٠");
    expect(amount).toHaveValue("24.50");
  });

  it("is not offered to a server manager without servers.costs", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.manage"), serve(READY));
    const panel = await openServer(user);
    expect(panel.queryByRole("button", { name: "Edit cost" })).toBeNull();
    expect(panel.queryByText("Cost")).toBeNull();
  });
});
