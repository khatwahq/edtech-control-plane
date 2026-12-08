import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { PollState, Release } from "./releasesApi";

const OK: Release = {
  id: "r1", tag: "v1.4.0", commit_sha: "a".repeat(40), published_at: "2026-11-01T10:00:00Z", prerelease: false,
  html_url: "https://example.test/releases/tag/v1.4.0", withdrawn: false, integrity_alert: false,
  first_seen_at: "2026-11-01T10:05:00Z", version: 1,
};
const MOVED: Release = { ...OK, id: "r2", tag: "v1.5.0", commit_sha: "b".repeat(40), integrity_alert: true };
const STATE: PollState = {
  last_attempt_at: "2026-12-01T09:00:00Z", last_success_at: "2026-11-30T09:00:00Z", last_error_code: "unauthorized",
  consecutive_failures: 3, releases_seen: 2,
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/releases/" && request.method === "GET") return Response.json(page([OK, MOVED]));
    if (url.pathname === "/api/releases/poll/" && request.method === "GET") return Response.json(STATE);
    if (url.pathname === "/api/releases/r1/") return Response.json(OK);
    if (url.pathname === "/api/releases/r2/") return Response.json(MOVED);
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

  it("says releases are records only, shows the poll state in words, and gives viewers no check button", async () => {
    renderApp("/releases", meWith("releases.view"), serve());
    expect(await screen.findByText(/Releases are recorded only\. Nothing on this page is trusted for deployment yet/)).toBeVisible();
    const banner = within(await screen.findByRole("region", { name: "Release checks" }));
    expect(banner.getByText("GitHub refused the panel's read token. Someone with access to the host has to replace it.")).toBeVisible();
    expect(banner.getByText("3")).toBeVisible();
    // the last success and the last attempt, Cairo time
    expect(banner.getByText("30 Nov 2026, 11:00")).toBeVisible();
    expect(banner.getByText("1 Dec 2026, 11:00")).toBeVisible();
    expect(banner.queryByRole("button", { name: /Check/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Withdraw" })).toBeNull();
  });

  it("shows an integrity alert prominently, explains it, and never calls the release safe", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.view"), serve());
    const row = await screen.findByRole("row", { name: /v1\.5\.0/ });
    expect(row).toHaveTextContent("Integrity alert: tag moved");
    expect(screen.getByRole("row", { name: /v1\.4\.0/ })).not.toHaveTextContent(/alert/i);
    await user.click(within(row).getByRole("button", { name: "v1.5.0" }));
    const panel = within(await screen.findByRole("dialog", { name: "v1.5.0" }));
    expect(panel.getByRole("alert")).toHaveTextContent("This tag moved to a different commit after it was first recorded");
    expect(panel.getByRole("alert")).toHaveTextContent("do not deploy it");
    // the one mention of safety is the page's own "not a statement that it is safe to deploy"
    const note = screen.getByText(/Releases are recorded only/).textContent ?? "";
    expect(note).toContain("not a statement that it is safe to deploy");
    expect((document.body.textContent ?? "").replace(note, "")).not.toMatch(/\bdeployable\b|\bverified\b|\btrusted release\b|\bsafe\b/i);
    expect(panel.getByText(MOVED.commit_sha)).toBeVisible();
  });

  it("filters in the URL and the request", async () => {
    const user = userEvent.setup();
    const { router, fetch } = renderApp("/releases", meWith("releases.view"), serve());
    await screen.findByRole("row", { name: /v1\.5\.0/ });
    await user.type(screen.getByRole("searchbox", { name: "Search releases" }), "v1.5");
    await waitFor(() => expect(router.state.location.search).toBe("?search=v1.5"), { timeout: 3000 });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const drawer = within(await screen.findByRole("dialog", { name: "Filter" }));
    await user.click(drawer.getByRole("button", { name: "Integrity alert" }));
    await user.click(drawer.getByRole("button", { name: "Withdrawn" }));
    await chooseOption(user, drawer.getByRole("combobox", { name: "Integrity alert" }), "With an integrity alert");
    await chooseOption(user, drawer.getByRole("combobox", { name: "Withdrawn" }), "Not withdrawn");
    await user.click(drawer.getByRole("button", { name: "Apply Filters" }));
    await waitFor(() => expect(router.state.location.search).toBe("?search=v1.5&withdrawn=false&integrity_alert=true"));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/releases/?search=v1.5&withdrawn=false&integrity_alert=true"));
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
    expect(await panel.findByText("Pre-release")).toBeInTheDocument(); // the current state, from the 409, no second read
    await user.click(confirm.getByRole("button", { name: "Withdraw release" }));
    await waitFor(() => expect(sent).toEqual([{ version: 1 }, { version: 2 }]));
  });
});
