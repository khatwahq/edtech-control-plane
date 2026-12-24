import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Release } from "@/features/releases/releasesApi";
import { apiError, chooseOption, meWith, optionsOf, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { type ClientDetail, fleetApi, type Server } from "./fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: "2026-06-30", contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const GOOD: Release = {
  id: "r1", tag: "v1.4.0", commit_sha: "a".repeat(40), published_at: "2026-11-01T10:00:00Z", prerelease: false,
  html_url: "https://example.test/releases/tag/v1.4.0", withdrawn: false, integrity_alert: false,
  first_seen_at: "2026-11-01T10:05:00Z", version: 1,
  mirror_state: "", mirrored_at: null, release_signature: "", mirror_queued_at: null, mirror_started_at: null,
  mirror_images_done: 0, mirror_images_total: 0, mirror_error: "",
};
const NEWER: Release = { ...GOOD, id: "r2", tag: "v1.5.0" };
const WITHDRAWN: Release = { ...GOOD, id: "r3", tag: "v1.3.0", withdrawn: true };
const SERVER: Server = {
  id: "s1", label: "web-1", provider: "", region: "", address: "", os: "", vcpu: null, ram_mb: null, disk_gb: null,
  status: "ready", renewal_date: null, ssh_host_key_fingerprint: "", notes: "", client: "c1", provider_ref: "", plan: "", maintenance: null, client_name: "Client A",
  installed_release: null, installed_release_tag: null, installed_recorded_at: null, installed_attention: null,
  archived_at: null, version: 5, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

type Override = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(client: ClientDetail, server: Server, override: Override = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await override(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([client]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(client);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [{ id: "c1", name: "Client A", kind: "customer", stage: "uat", status: "active" }], truncated: false });
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(server);
    if (url.pathname === "/api/releases/") {
      // the server filters; the fake answers as the server would
      const good = url.searchParams.get("withdrawn") === "false";
      return Response.json(page(good ? [NEWER, GOOD] : [NEWER, GOOD, WITHDRAWN]));
    }
    return undefined;
  };
}

async function openClient(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Client A" }));
  return within(await screen.findByRole("dialog", { name: "Client A" }));
}

async function openServer(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "web-1" }));
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

/** The pinned-release section, on the client sheet's Releases tab. */
async function pinSection(panel: ReturnType<typeof within>, user: ReturnType<typeof userEvent.setup>) {
  await user.click(panel.getByRole("tab", { name: "Releases" }));
  return within(panel.getByRole("region", { name: "Pinned release" }));
}

describe("Client panel: pinned release", () => {
  it("lists only good releases in the picker, for clients.manage with a release reader", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith("clients.manage", "releases.view"), serve(CLIENT, SERVER));
    const pin = await pinSection(await openClient(user), user);
    expect(pin.getByText("No pin.")).toBeVisible();
    const picker = await pin.findByRole("combobox", { name: "Pin to a release" });
    await waitFor(async () => expect((await optionsOf(user, picker)).map((option) => option.name)).toEqual(["Choose a release", "v1.5.0", "v1.4.0"]));
    expect(requestsOf(fetch)).toContain("GET /api/releases/?withdrawn=false&integrity_alert=false&page_size=200");
  });

  it("without a release reader: the pin is shown read-only, no picker and no release request", async () => {
    const user = userEvent.setup();
    const pinned = { ...CLIENT, pinned_release: "r1", pinned_release_tag: "v1.4.0" };
    const { fetch } = renderApp("/clients", meWith("clients.manage"), serve(pinned, SERVER));
    const pin = await pinSection(await openClient(user), user);
    expect(pin.getByText("v1.4.0")).toBeVisible();
    expect(pin.queryByLabelText(/^Pin to a release/)).toBeNull();
    expect(pin.getByText("You need releases.view to choose a release.")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/releases"))).toEqual([]);
  });

  it("for a viewer: the pin and its warning, no picker and no clear", async () => {
    const user = userEvent.setup();
    const bad = { ...CLIENT, pinned_release: "r3", pinned_release_tag: "v1.3.0", pin_attention: "withdrawn" as const };
    renderApp("/clients", meWith("clients.view", "releases.view"), serve(bad, SERVER));
    const pin = await pinSection(await openClient(user), user);
    expect(pin.getByRole("alert")).toHaveTextContent("This release was withdrawn after it was linked here.");
    expect(pin.queryByLabelText(/^Pin to a release/)).toBeNull();
    expect(pin.queryByRole("button", { name: "Clear pin" })).toBeNull();
  });

  it("shows an integrity alert on the pin prominently", async () => {
    const user = userEvent.setup();
    const bad = { ...CLIENT, pinned_release: "r1", pinned_release_tag: "v1.4.0", pin_attention: "integrity_alert" as const };
    renderApp("/clients", meWith("clients.view"), serve(bad, SERVER));
    const pin = await pinSection(await openClient(user), user);
    expect(pin.getByRole("alert")).toHaveTextContent("tag moved to a different commit after it was first recorded");
    expect(pin.getByRole("alert")).toHaveTextContent("Do not treat it as safe");
  });

  it("pins on the version seen when the release was chosen; on 409 the choice is kept and saving again is a new decision", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const { store } = renderApp("/clients", meWith("clients.manage", "releases.view"), serve(CLIENT, SERVER, async (request, url) => {
      if (url.pathname === "/api/clients/c1/pin/") {
        sent.push(await request.json());
        return sent.length === 1
          ? apiError(409, "stale_version", { version: 2, current: { ...CLIENT, version: 2, notes: "changed by someone else" } })
          : Response.json({ ...CLIENT, version: 3, pinned_release: "r2", pinned_release_tag: "v1.5.0" });
      }
      return undefined;
    }));
    const panel = await openClient(user);
    const pin = await pinSection(panel, user);
    const picker = await pin.findByRole("combobox", { name: "Pin to a release" });
    await waitFor(async () => expect(await optionsOf(user, picker)).toHaveLength(3));
    await chooseOption(user, picker, "v1.5.0");
    // someone else edits the client; a refresh brings version 2 while the choice is open
    act(() => { store.dispatch(fleetApi.util.upsertQueryData("getClient", "c1", { ...CLIENT, version: 2 })); });
    await user.click(pin.getByRole("button", { name: "Pin" }));
    expect(await pin.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(pin.getByRole("combobox", { name: "Pin to a release" })).toHaveTextContent("v1.5.0"); // the person's choice is kept
    await user.click(panel.getByRole("tab", { name: "Details" }));
    expect(await panel.findByText("changed by someone else")).toBeVisible(); // the current state, from the 409
    await user.click(panel.getByRole("tab", { name: "Releases" }));
    expect(pin.getByRole("combobox", { name: "Pin to a release" })).toHaveTextContent("v1.5.0"); // still the person's choice after the tab switch
    await user.click(pin.getByRole("button", { name: "Pin" }));
    await waitFor(() => expect(sent).toEqual([{ release: "r2", version: 1 }, { release: "r2", version: 2 }]));
  });

  it("shows the server's refusal of a bad release in words", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.manage", "releases.view"), serve(CLIENT, SERVER, (_request, url) =>
      url.pathname === "/api/clients/c1/pin/" ? apiError(400, "release_integrity_alert") : undefined));
    const pin = await pinSection(await openClient(user), user);
    const picker = await pin.findByRole("combobox", { name: "Pin to a release" });
    await waitFor(async () => expect(await optionsOf(user, picker)).toHaveLength(3));
    await chooseOption(user, picker, "v1.4.0");
    await user.click(pin.getByRole("button", { name: "Pin" }));
    expect(await pin.findByRole("alert")).toHaveTextContent("tag moved to a different commit");
  });
});

describe("Client panel: update eligibility", () => {
  it.each([
    [true, "support_active", "Updates allowed", "Support is active: this client may receive updates."],
    [true, "policy_continue", "Updates allowed", "the contract says to keep updating"],
    [false, "support_ended_policy_stop", "No updates", "the contract says to stop updates"],
    [false, "client_suspended", "No updates", "The client is suspended: no updates."],
    [false, "client_archived", "No updates", "The client is archived: no updates."],
  ] as const)("allowed=%s, %s: badge and sentence", async (allowed, reason, badge, sentence) => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve({ ...CLIENT, update_eligibility: { allowed, reason } }, SERVER));
    const panel = await openClient(user);
    expect(panel.getByText(badge)).toBeVisible();
    expect(panel.getByText(new RegExp(sentence.replace(/[.:]/g, "\\$&")))).toBeVisible();
    expect(panel.getByText("Enforced by the deploy engine: a client that may not receive updates gets no deployment.")).toBeVisible();
  });
});

describe("Server panel: installed release and client names", () => {
  it("records any release, a withdrawn one included, on the server's version", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/servers", meWith("servers.manage", "releases.view"), serve(CLIENT, SERVER, async (request, url) => {
      if (url.pathname === "/api/servers/s1/installed/") {
        sent.push(await request.json());
        return Response.json({ ...SERVER, version: 6, installed_release: "r3", installed_release_tag: "v1.3.0", installed_recorded_at: "2026-12-04T08:00:00Z", installed_attention: "withdrawn" });
      }
      return undefined;
    }));
    const panel = await openServer(user);
    const installed = within(panel.getByRole("region", { name: "Installed release" }));
    const picker = await installed.findByRole("combobox", { name: "Record the installed release" });
    await waitFor(async () => expect((await optionsOf(user, picker)).map((option) => option.name)).toEqual(["Choose a release", "v1.5.0", "v1.4.0", "v1.3.0 (withdrawn)"]));
    await chooseOption(user, picker, "v1.3.0 (withdrawn)");
    await user.click(installed.getByRole("button", { name: "Record" }));
    await waitFor(() => expect(sent).toEqual([{ release: "r3", version: 5 }]));
  });

  it("warns when the installed release is under an integrity alert, and shows the client's name from the server", async () => {
    const user = userEvent.setup();
    const bad = { ...SERVER, installed_release: "r1", installed_release_tag: "v1.4.0", installed_recorded_at: "2026-12-01T08:00:00Z", installed_attention: "integrity_alert" as const };
    renderApp("/servers", meWith("servers.view"), serve(CLIENT, bad));
    const panel = await openServer(user);
    const installed = within(panel.getByRole("region", { name: "Installed release" }));
    expect(installed.getByText("v1.4.0")).toBeVisible();
    expect(installed.getByText(/· recorded/)).toHaveTextContent("· recorded 1 Dec 2026, 10:00"); // Cairo time
    expect(installed.getByRole("alert")).toHaveTextContent("tag moved to a different commit");
    expect(installed.queryByLabelText("Record the installed release")).toBeNull();
    expect(panel.getByText("Client A")).toBeVisible();
  });

  it("says when the client choices were cut short", async () => {
    renderApp("/servers", meWith("servers.view"), serve(CLIENT, SERVER, (_request, url) =>
      url.pathname === "/api/clients/choices/" ? Response.json({ results: [], truncated: true }) : undefined));
    expect(await screen.findByText(/Only the first 500 clients are listed/)).toBeVisible();
  });
});
