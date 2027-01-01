import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { mirrorPhase, mirrorReason } from "./mirrorState";
import type { PollState, Release } from "./releasesApi";

const NOW = new Date().toISOString();
const OK: Release = {
  id: "r1", tag: "v1.4.0", commit_sha: "a".repeat(40), published_at: "2026-11-01T10:00:00Z", prerelease: false,
  html_url: "https://example.test/releases/tag/v1.4.0", withdrawn: false, integrity_alert: false,
  first_seen_at: "2026-11-01T10:05:00Z", version: 1,
  mirror_state: "", mirrored_at: null, release_signature: "", mirror_queued_at: null, mirror_started_at: null,
  mirror_images_done: 0, mirror_images_total: 0, mirror_error: "",
};
const QUEUED: Release = { ...OK, mirror_queued_at: NOW };
const RUNNING: Release = { ...OK, mirror_started_at: NOW, mirror_images_done: 2, mirror_images_total: 5 };
const MIRRORED: Release = {
  ...OK, mirror_state: "mirrored", mirrored_at: "2026-12-17T10:00:00Z", release_signature: "verified",
  mirror_images_done: 5, mirror_images_total: 5,
};
const UNSIGNED: Release = { ...OK, mirror_state: "refused", mirror_error: "signature_not_verified", release_signature: "unsigned" };
const STATE: PollState = {
  last_attempt_at: "2026-12-17T09:00:00Z", last_success_at: "2026-12-17T09:00:00Z", last_error_code: "",
  consecutive_failures: 0, releases_seen: 1,
};

/** The API: the list, the poll state, and release r1 as ``detail()`` says it is now (each read asks again). */
function serve(detail: () => Release, extra: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/releases/" && request.method === "GET") return Response.json(page([detail()]));
    if (url.pathname === "/api/releases/poll/" && request.method === "GET") return Response.json(STATE);
    if (url.pathname === "/api/releases/r1/") return Response.json(detail());
    if (url.pathname === "/api/releases/r1/rebuilds/") return Response.json([]);
    return undefined;
  };
}

async function openSheet(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "v1.4.0" }));
  const sheet = within(await screen.findByRole("dialog", { name: "v1.4.0" }));
  return within(await sheet.findByRole("region", { name: "Registry copy" }));
}

describe("Mirror now (R2)", () => {
  it("queues the run, then follows it live: queued, images done of the total, mirrored", async () => {
    const user = userEvent.setup();
    // after the request, each read of the release shows the run one step further: queued, running 2 of 5, mirrored
    const steps = [QUEUED, RUNNING, MIRRORED];
    let posted = false;
    let reads = 0;
    const { fetch } = renderApp("/releases", meWith("releases.manage"), serve(() => OK, (request, url) => {
      if (url.pathname === "/api/releases/r1/mirror/" && request.method === "POST") {
        posted = true;
        return Response.json({ queued: true, release: QUEUED }, { status: 202 });
      }
      if (url.pathname === "/api/releases/r1/" && posted) return Response.json(steps[Math.min(reads++, steps.length - 1)]);
      return undefined;
    }));
    const copy = await openSheet(user);
    expect(copy.getByText(/Not mirrored yet\. The panel mirrors each new signed stable release on its own/)).toBeVisible();
    await user.click(copy.getByRole("button", { name: "Mirror now" }));
    expect(await copy.findByText(/Queued: waiting for the worker/)).toBeVisible();
    expect(copy.getByRole("button", { name: "Mirror now" })).toBeDisabled();
    expect(await copy.findByText("Mirroring: 2 of 5 images done.", {}, { timeout: 5000 })).toBeVisible();
    expect(copy.getByRole("progressbar", { name: "Images mirrored" })).toHaveAttribute("aria-valuenow", "2");
    expect(await copy.findByText(/^Mirrored on/, {}, { timeout: 5000 })).toBeVisible();
    expect(copy.getByText("Signed with the platform's release key, checked by the panel.")).toBeVisible();
    expect(copy.getByRole("button", { name: "Mirror now" })).toBeEnabled();
    expect(requestsOf(fetch).filter((line) => line === "POST /api/releases/r1/mirror/")).toHaveLength(1);
  }, 15_000);

  it("says in words why an unsigned release was refused, and lets a manager try again once it is signed", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/releases", meWith("releases.manage"), serve(() => UNSIGNED, (request, url) =>
      url.pathname === "/api/releases/r1/mirror/" && request.method === "POST"
        ? Response.json({ queued: true, release: { ...UNSIGNED, mirror_queued_at: NOW } }, { status: 202 })
        : undefined));
    const copy = await openSheet(user);
    expect(copy.getByText(/Signature not verified: this release is not signed with the panel's release key/)).toBeVisible();
    expect(copy.getByText("Not signed.")).toBeVisible();
    // the run decides on what GitHub serves now (the release may have been signed since): no refusal before it
    await user.click(copy.getByRole("button", { name: "Mirror now" }));
    await waitFor(() => expect(requestsOf(fetch)).toContain("POST /api/releases/r1/mirror/"));
  });

  it("keeps a mirrored release mirrored when a later run did not finish, and says why", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.view"), serve(() => ({ ...MIRRORED, mirror_error: "copy_failed" })));
    const copy = await openSheet(user);
    expect(copy.getByText(/^Mirrored on/)).toHaveTextContent("The last run did not finish: An image could not be copied");
    expect(copy.getByText(/^Mirrored on/)).toHaveTextContent("The images mirrored before are kept.");
  });

  it("gives a reader the state but no Mirror now, and a manager none for a withdrawn release", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.view"), serve(() => RUNNING));
    expect(await screen.findByRole("row", { name: /v1\.4\.0/ })).toHaveTextContent("Mirroring 2/5");
    const copy = await openSheet(user);
    expect(copy.getByText("Mirroring: 2 of 5 images done.")).toBeVisible();
    expect(copy.queryByRole("button", { name: "Mirror now" })).toBeNull();
  });

  it("does not offer Mirror now on a withdrawn release", async () => {
    const user = userEvent.setup();
    renderApp("/releases", meWith("releases.manage"), serve(() => ({ ...OK, withdrawn: true })));
    const copy = await openSheet(user);
    expect(copy.getByText("A withdrawn release is not mirrored.")).toBeVisible();
    expect(copy.queryByRole("button", { name: "Mirror now" })).toBeNull();
  });

  it("opens the release from an alert's link", async () => {
    const { router } = renderApp("/releases/r1", meWith("releases.view"), serve(() => MIRRORED));
    await waitFor(() => expect(router.state.location.search).toBe("?release=r1"));
    expect(await screen.findByRole("dialog", { name: "v1.4.0" })).toBeVisible();
  });
});

describe("mirror state", () => {
  it("stops waiting for a queued or running mark older than the server's limit", () => {
    const old = new Date(Date.now() - 40 * 60 * 1000).toISOString();
    expect(mirrorPhase({ ...OK, mirror_queued_at: old })).toBe("none");
    expect(mirrorPhase({ ...MIRRORED, mirror_started_at: old })).toBe("mirrored");
    expect(mirrorPhase(QUEUED)).toBe("queued");
    expect(mirrorPhase(RUNNING)).toBe("running");
    expect(mirrorPhase(UNSIGNED)).toBe("failed");
  });

  it("names a refusal it does not know as a mirror rule's, with its code", () => {
    expect(mirrorReason("tag_exists")).toBe("A mirror rule refused this release (tag_exists). Do not deploy it: the alert says what to check.");
    expect(mirrorReason("copy_failed")).toMatch(/could not be copied/);
  });
});
