import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { chooseDay, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { alertTarget } from "../clientPath";
import type { ClientDetail } from "../fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const CHECKS = (backup: boolean) => [
  { code: "golive_client_not_active", ok: true }, { code: "client_busy", ok: true }, { code: "golive_no_server", ok: true },
  { code: "golive_server_unproven", ok: true }, { code: "offsite_backup_missing", ok: backup, owner_may_override: true },
];
const STATE = (backup: boolean) => ({ stage: "uat", went_live_at: null, offsite_backup_waived: false, checklist: CHECKS(backup), record: null });
const ME = (...keys: string[]) => meWith("clients.view", "servers.view", ...keys);

function serve(backup: boolean, client: Partial<ClientDetail> = {}, posted?: (body: unknown) => void) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/" ) return Response.json({ ...CLIENT, ...client });
    if (url.pathname === "/api/clients/c1/go-live/") {
      if (request.method === "POST") { posted?.(await request.json()); return Response.json({ ...STATE(backup), stage: "live" }); }
      return Response.json(STATE(backup));
    }
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    if (url.pathname === "/api/audit/") return Response.json({ next: null, previous: null, results: [] });
    return undefined;
  };
}

describe("Go live", () => {
  it("no Go live button without clients.go_live", async () => {
    renderApp("/clients/c1", ME(), serve(true));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  });

  it("the slug, the sign-off and a passing check list send the request", async () => {
    let body: unknown;
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), serve(true, {}, (sent) => { body = sent; }));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("The client is active")).toBeVisible();
    const go = dialog.getByRole("button", { name: "Go live" });
    expect(go).toBeDisabled();
    await user.type(dialog.getByLabelText(/Sign-off note/), "Head teacher signed it off");
    await user.type(dialog.getByLabelText(/Type the client's slug/), "client-a");
    await user.click(dialog.getByRole("button", { name: "UAT sign-off date" }));
    await chooseDay(user, "2026-12-15");
    expect(go).toBeEnabled();
    await user.click(go);
    await vi.waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ confirm: "client-a", signed_off_on: "2026-12-15", signoff_note: "Head teacher signed it off" });
    expect(body).not.toHaveProperty("override_reason");
  });

  it("a missing off-site backup: a non-Owner cannot waive it", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), serve(false));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText(/Only an Owner may go live without one/)).toBeVisible();
    expect(dialog.queryByRole("checkbox")).toBeNull();
  });

  it("a client that went live without a backup carries the warning badge", async () => {
    renderApp("/clients/c1", ME(), serve(true, { stage: "live", offsite_backup_waived: true }));
    expect(await screen.findByText("Live without off-site backup")).toBeVisible();
  });
});

describe("alert links", () => {
  it("a client alert's link goes to the sheet that holds its action; others stay", () => {
    expect(alertTarget("/clients/abc-1")).toBe("/clients?client=abc-1");
    expect(alertTarget("/fleet/servers/s1/status")).toBe("/fleet/servers/s1/status");
    expect(alertTarget("/clients/abc-1/business")).toBe("/clients/abc-1/business");
  });
});

describe("hub error state", () => {
  it("a failing servers query shows an error, not 'No server yet'", async () => {
    const { fetch } = renderApp("/clients/c1", ME(), async (request, url) => (url.pathname === "/api/servers/" ? Response.json({ detail: "x" }, { status: 500 }) : serve(true)(request, url)));
    expect(await screen.findByText("The servers could not be loaded")).toBeVisible();
    expect(screen.queryByText("No server yet")).toBeNull();
    expect(requestsOf(fetch).length).toBeGreaterThan(0);
  });
});
