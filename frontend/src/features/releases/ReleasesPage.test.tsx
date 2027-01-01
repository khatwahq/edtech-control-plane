import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { PollState, Release, ReleaseRebuild } from "./releasesApi";

const OK: Release = {
  id: "r1", tag: "v1.4.0", commit_sha: "a".repeat(40), published_at: "2026-11-01T10:00:00Z", prerelease: false,
  html_url: "https://example.test/releases/tag/v1.4.0", withdrawn: false, integrity_alert: false,
  first_seen_at: "2026-11-01T10:05:00Z", ready: true, not_ready_reason: null, version: 1,
};
const MOVED: Release = { ...OK, id: "r2", tag: "v1.5.0", commit_sha: "b".repeat(40), integrity_alert: true };
const STATE: PollState = {
  last_attempt_at: "2026-12-01T09:00:00Z", last_success_at: "2026-11-30T09:00:00Z", last_error_code: "unauthorized",
  consecutive_failures: 3, releases_seen: 2,
};

const OWNER_ROLE = { roles: [{ id: "r0", name: "Owner", is_system: true }] };
const D = (n: string) => `sha256:${n.repeat(64)}`;
const PENDING: ReleaseRebuild = {
  id: "rb1", slug: "client-a", number: 1, tag: "v1.4.0-r1", state: "pending",
  old_frontend_digest: D("1"), old_dashboard_digest: D("2"), new_frontend_digest: D("3"), new_dashboard_digest: D("4"),
  created_at: "2026-12-01T08:00:00Z", accepted_by: null, accepted_at: null, superseded_at: null, version: 1,
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/releases/" && request.method === "GET") return Response.json(page([OK, MOVED]));
    if (url.pathname === "/api/releases/poll/" && request.method === "GET") return Response.json(STATE);
    if (url.pathname === "/api/releases/r1/") return Response.json(OK);
    if (url.pathname === "/api/releases/r2/") return Response.json(MOVED);
    if (/^\/api\/releases\/r[12]\/rebuilds\/$/.test(url.pathname)) return Response.json([]);
    return undefined;
  };
}

describe("Releases page", () => {
  it("is closed without a releases permission, even on a direct URL", async () => {
    const { fetch } = renderApp("/releases", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Releases" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/releases"))).toEqual([]);
  });

  it("lists each release with its state, who is on it, and a deploy button only for a ready one", async () => {
    const withdrawn: Release = { ...OK, id: "r3", tag: "v1.3.0", withdrawn: true, ready: false, clients_count: 1 };
    const unsigned: Release = { ...OK, id: "r4", tag: "v1.4.1", ready: false, not_ready_reason: "release_not_signed", clients_count: 0 };
    renderApp("/releases", meWith("releases.view", "deploy.uat", "clients.view", "servers.view"), serve((_request, url) =>
      url.pathname === "/api/releases/" ? Response.json(page([unsigned, { ...OK, clients_count: 6 }, withdrawn])) : undefined));
    const ready = await screen.findByRole("row", { name: /v1\.4\.0/ });
    expect(ready).toHaveTextContent("Ready");
    expect(ready).toHaveTextContent("6 clients");
    expect(within(ready).getByRole("button", { name: "Deploy v1.4.0" })).toBeEnabled();
    const old = screen.getByRole("row", { name: /v1\.3\.0/ });
    expect(old).toHaveTextContent("Withdrawn");
    expect(old).toHaveTextContent("1 client · needs an update");
    expect(within(old).getAllByText(/needs an update/)).toHaveLength(2); // the wide column, and the phone line under the version
    const waiting = screen.getByRole("row", { name: /v1\.4\.1/ });
    expect(waiting).toHaveTextContent("Not ready");
    expect(waiting).toHaveTextContent("No client yet");
    expect(screen.getAllByRole("button", { name: /^Deploy v/ })).toHaveLength(1);
  });

  it("gives a reader without a deploy permission no deploy button", async () => {
    renderApp("/releases", meWith("releases.view"), serve());
    await screen.findByRole("row", { name: /v1\.4\.0/ });
    expect(screen.queryByRole("button", { name: /^Deploy v/ })).toBeNull();
  });

  it("opens the technical details by itself while the check fails, in words, and gives viewers no check button", async () => {
    renderApp("/releases", meWith("releases.view"), serve());
    const checks = within(await screen.findByRole("region", { name: "Release checks" }));
    expect(await checks.findByText("GitHub refused the panel's read token. Someone with access to the host has to replace it.")).toBeVisible();
    expect(checks.getByText("3")).toBeVisible();
    // the last success and the last attempt, Cairo time
    expect(checks.getByText("30 Nov 2026, 11:00")).toBeVisible();
    expect(checks.getByText("1 Dec 2026, 11:00")).toBeVisible();
    expect(checks.queryByRole("button", { name: /Check/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Withdraw" })).toBeNull();
  });

  it("keeps the technical details closed while the check works", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.manage"), serve((request, url) =>
      url.pathname === "/api/releases/poll/" && request.method === "GET" ? Response.json({ ...STATE, last_error_code: "", consecutive_failures: 0 }) : undefined));
    const toggle = await screen.findByRole("button", { name: /Technical details/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Check now" })).toBeNull();
    await user.click(toggle);
    expect(await screen.findByRole("button", { name: "Check now" })).toBeEnabled();
  });

  it("shows a moved tag as not safe, explains it, and never calls the release safe", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.view", "deploy.uat", "clients.view", "servers.view"), serve((_request, url) =>
      url.pathname === "/api/releases/" ? Response.json(page([OK, { ...MOVED, ready: false }])) : undefined));
    const row = await screen.findByRole("row", { name: /v1\.5\.0/ });
    expect(row).toHaveTextContent("Not safe: its tag moved");
    expect(screen.getByRole("row", { name: /v1\.4\.0/ })).not.toHaveTextContent(/safe/i);
    expect(within(row).queryByRole("button", { name: /^Deploy v/ })).toBeNull();
    await user.click(within(row).getByRole("button", { name: "v1.5.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.5.0" }));
    expect(await panel.findByRole("alert")).toHaveTextContent("Do not deploy this release");
    expect(panel.getByRole("alert")).toHaveTextContent("Its tag points to another commit than the first one the panel saw");
    expect(panel.getByText(MOVED.commit_sha)).toBeVisible();
    expect(panel.queryByRole("link")).toBeNull(); // no way to another site
  });

  it("filters in the URL and the request; Not safe is offered while there is such a release", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/releases", meWith("releases.view"), serve((_request, url) =>
      url.searchParams.get("integrity_alert") ? Response.json(page([MOVED])) : undefined));
    await screen.findByRole("row", { name: /v1\.4\.0/ });
    const which = within(screen.getByRole("radiogroup", { name: "Which releases" }));
    await user.click(which.getByRole("radio", { name: "Withdrawn" }));
    await waitFor(() => expect(router.state.location.search).toBe("?withdrawn=true"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/releases/?withdrawn=true&page_size=50"));
    await user.click(which.getByRole("radio", { name: "Ready" }));
    await waitFor(() => expect(router.state.location.search).toBe("?ready=true"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/releases/?ready=true&page_size=50"));
    await user.click(await which.findByRole("radio", { name: "Not safe" }));
    await waitFor(() => expect(router.state.location.search).toBe("?integrity_alert=true"));
    await waitFor(() => expect(screen.queryByRole("row", { name: /v1\.4\.0/ })).toBeNull());
  });

  it("says so when there is no release, and when none has the chosen state", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.view"), serve((_request, url) => (url.pathname === "/api/releases/" ? Response.json(page([])) : undefined)));
    expect(await screen.findByText("No release yet")).toBeVisible();
    expect(screen.queryByRole("radio", { name: "Not safe" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Withdrawn" }));
    expect(await screen.findByText("No release here")).toBeVisible();
  });

  it("Check now: on 429 the button waits out retry_after with a countdown, and is never sent again meanwhile", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"], now: new Date("2026-12-03T12:00:00Z") });
    try {
      const user = userEvent.setup();
      const { fetch } = renderApp("/releases", meWith("releases.manage"), serve((request, url) =>
        url.pathname === "/api/releases/poll/" && request.method === "POST"
          ? apiError(429, "throttled", { reason: "cooldown", retry_after: 30 })
          : undefined));
      const button = await screen.findByRole("button", { name: "Check now" });
      await user.click(button);
      expect(await screen.findByRole("button", { name: "Check again in 30 s" })).toBeDisabled();
      act(() => vi.advanceTimersByTime(10_000));
      expect(screen.getByRole("button", { name: "Check again in 20 s" })).toBeDisabled();
      await user.click(screen.getByRole("button", { name: "Check again in 20 s" }));
      act(() => vi.advanceTimersByTime(20_000));
      expect(screen.getByRole("button", { name: "Check now" })).toBeEnabled();
      expect(requestsOf(fetch).filter((line) => line === "POST /api/releases/poll/")).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("Check now: a failed poll is explained in words", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.manage"), serve((request, url) =>
      url.pathname === "/api/releases/poll/" && request.method === "POST" ? apiError(503, "not_configured") : undefined));
    await user.click(await screen.findByRole("button", { name: "Check now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Release checks are not set up on this installation");
  });

  it("withdraws on the version seen; a stale answer shows the release as it is now", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    renderApp("/releases", meWith("releases.manage"), serve(async (request, url) => {
      if (url.pathname === "/api/releases/r1/withdraw/") {
        sent.push(await request.json());
        return sent.length === 1
          ? apiError(409, "stale_version", { version: 2, current: { ...OK, version: 2, prerelease: true } })
          : Response.json({ ...OK, version: 3, withdrawn: true });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "v1.4.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.4.0" }));
    await user.click(panel.getByRole("button", { name: "Withdraw" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Withdraw v1.4.0?" }));
    await user.click(confirm.getByRole("button", { name: "Withdraw release" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile");
    expect(await panel.findAllByText("Trial release")).not.toHaveLength(0); // the current state, from the 409, no second read
    await user.click(confirm.getByRole("button", { name: "Withdraw release" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1 }, { version: 2 }]));
  });
  it("shows a client's pending rebuild; an Owner accepts it on the version seen, after the step-up", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    const purposes: string[] = [];
    let proven = false;
    let rows = [PENDING];
    const { fetch } = renderApp("/releases", { ...meWith("releases.view"), ...OWNER_ROLE }, serve(async (request, url) => {
      if (url.pathname === "/api/releases/r1/rebuilds/") return Response.json(rows);
      if (url.pathname === "/api/auth/step-up/") {
        purposes.push(((await request.json()) as { purpose: string }).purpose);
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/releases/r1/rebuilds/rb1/accept/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "releases.accept_rebuild" });
        sent.push(await request.json());
        rows = [{ ...PENDING, state: "accepted", version: 2, accepted_by: "owner@example.test", accepted_at: "2026-12-02T08:00:00Z" }];
        return Response.json(rows[0]);
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "v1.4.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.4.0" }));
    const item = within(await panel.findByRole("listitem", { name: "Rebuild v1.4.0-r1 of client-a" }));
    expect(item.getByText("Waiting for an Owner")).toBeVisible();
    expect(item.getByText("111111111111")).toBeVisible(); // the old and new digests, short
    expect(item.getByText("333333333333")).toBeVisible();
    await user.click(item.getByRole("button", { name: "Accept rebuild" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Accept client client-a's rebuild?" }));
    for (const digest of [D("1"), D("2"), D("3"), D("4")]) expect(confirm.getByText(digest)).toBeVisible(); // both, whole
    expect(confirm.getByText("v1.4.0-r1")).toBeVisible();
    await user.click(confirm.getByRole("button", { name: "Accept rebuild" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Accept a client's rebuilt images for a release/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1 }]));
    expect(purposes).toEqual(["releases.accept_rebuild"]);
    expect(await item.findByText("Accepted")).toBeVisible();
    expect(item.queryByRole("button", { name: "Accept rebuild" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/accept/"))).toHaveLength(2); // refused once, then sent
  });

  it("gives a reader who is not an Owner no Accept action", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.manage"), serve((_request, url) =>
      url.pathname === "/api/releases/r1/rebuilds/" ? Response.json([PENDING, { ...PENDING, id: "rb0", number: 0, tag: "v1.4.0-r0", state: "superseded", superseded_at: "2026-12-01T09:00:00Z" }]) : undefined));
    await user.click(await screen.findByRole("button", { name: "v1.4.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.4.0" }));
    const item = within(await panel.findByRole("listitem", { name: "Rebuild v1.4.0-r1 of client-a" }));
    expect(item.getByText("Only an Owner can accept it.")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Accept rebuild" })).toBeNull();
    expect(panel.getByText("Superseded")).toBeVisible();
  });

  it("says why an acceptance was refused, in words", async () => {
    const user = userEvent.setup();
    renderApp("/releases", { ...meWith("releases.view"), ...OWNER_ROLE }, serve((_request, url) => {
      if (url.pathname === "/api/releases/r1/rebuilds/") return Response.json([PENDING]);
      if (url.pathname === "/api/releases/r1/rebuilds/rb1/accept/") return apiError(409, "superseded");
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "v1.4.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.4.0" }));
    await user.click(await panel.findByRole("button", { name: "Accept rebuild" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Accept client client-a's rebuild?" }));
    await user.click(confirm.getByRole("button", { name: "Accept rebuild" }));
    expect(await confirm.findByRole("alert")).toHaveTextContent("A newer rebuild of this client replaced this one.");
  });
});
