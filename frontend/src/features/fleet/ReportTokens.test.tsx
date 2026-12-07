import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Server } from "./fleetApi";
import type { ReportToken } from "./reportTokensApi";

const READY: Server = {
  id: "s1", label: "web-1", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Debian 13", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "",
  notes: "", client: null, client_name: null, installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, maintenance: null, archived_at: null, version: 5,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};
const LIVE: ReportToken = {
  key_id: "AbCdEf123456", created_at: "2026-01-02T00:00:00Z", first_used_at: null, last_used_at: null, revoked_at: null,
  ended: "", replaces: null,
};
// a made-up value in the token's shape: never a real token
const SHOWN = `XyZ987654321.${"q".repeat(43)}`;

function serve(tokens: ReportToken[], overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([READY]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(READY);
    if (url.pathname === "/api/servers/s1/report-tokens/") return Response.json({ results: tokens });
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    return undefined;
  };
}

async function openServer(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "web-1" }));
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

describe("Report tokens", () => {
  it("shows key ids and dates to a server reader, with no actions", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view"), serve([LIVE]));
    const panel = await openServer(user);
    expect(await panel.findByText("AbCdEf123456")).toBeInTheDocument();
    expect(panel.getByText(/Issued 2 Jan 2026, 02:00 · last report never/)).toBeInTheDocument(); // Cairo time
    expect(panel.queryByRole("button", { name: "Issue token" })).toBeNull();
    expect(panel.queryByRole("button", { name: "Revoke" })).toBeNull();
  });

  it("shows a new token once and drops it when the dialog closes", async () => {
    const user = userEvent.setup();
    let issued = 0;
    renderApp("/servers", meWith("servers.view", "servers.secrets"), serve([], (request, url) => {
      if (url.pathname === "/api/servers/s1/report-tokens/issue/" && request.method === "POST") {
        issued += 1;
        return Response.json({ token: SHOWN, key_id: "XyZ987654321", results: [] }, { status: 201 });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    await user.click(await panel.findByRole("button", { name: "Issue token" }));
    const shown = within(await screen.findByRole("dialog", { name: "New report token for web-1" }));
    expect(shown.getByLabelText("New report token")).toHaveTextContent(SHOWN);
    await user.click(shown.getByRole("button", { name: "I have installed it" }));
    await waitFor(() => expect(screen.queryByText(SHOWN)).toBeNull());
    expect(issued).toBe(1);
  });

  it("explains the server's refusal for a holder who is not an Owner", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view", "servers.secrets"), serve([], (_request, url) =>
      url.pathname === "/api/servers/s1/report-tokens/issue/" ? apiError(403, "token_owner_required") : undefined));
    const panel = await openServer(user);
    await user.click(await panel.findByRole("button", { name: "Issue token" }));
    expect(await panel.findByText(/only an Owner can issue or rotate/)).toBeInTheDocument();
  });

  it("rotates a live token and revokes after a confirmation", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    renderApp("/servers", meWith("servers.view", "servers.secrets"), serve([LIVE], (request, url) => {
      if (request.method !== "POST") return undefined;
      calls.push(url.pathname);
      if (url.pathname.endsWith("/rotate/")) return Response.json({ token: SHOWN, key_id: "XyZ987654321", results: [] }, { status: 201 });
      if (url.pathname.endsWith("/revoke/")) return Response.json({ results: [] });
      return undefined;
    }));
    const panel = await openServer(user);
    await user.click(await panel.findByRole("button", { name: "Rotate token" }));
    await user.click(within(await screen.findByRole("dialog", { name: "New report token for web-1" })).getByRole("button", { name: "I have installed it" }));
    await user.click(panel.getByRole("button", { name: "Revoke" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Revoke the report tokens of web-1?" })).getByRole("button", { name: "Revoke tokens" }));
    await waitFor(() => expect(calls).toEqual(["/api/servers/s1/report-tokens/rotate/", "/api/servers/s1/report-tokens/revoke/"]));
  });
});
