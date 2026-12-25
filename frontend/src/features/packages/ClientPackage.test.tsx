import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "@/features/fleet/fleetApi";
import type { Catalog, ClientPackage, Package } from "./packagesApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: "2026-01-01", contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const CATALOG: Catalog = {
  platform_source: "backend/core/features.py",
  platform_commit: "a".repeat(40),
  features: [
    { key: "interactive_questions", label: "Interactive questions", description: "Questions in videos.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
    { key: "exams", label: "Exams and quizzes", description: "Exams.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
  ],
};
const COURSES: Package = {
  id: "p1", name: "Courses only", description: "", features: ["interactive_questions"], archived: false, archived_at: null,
  version: 2, updated_at: "2026-12-07T10:00:00Z", clients: 1, outdated: 1,
};
const NOTE = "Chosen package: what this client is meant to have. Not delivered yet.";
const NONE: ClientPackage = { client: "c1", version: 0, chosen_package: null, delivered: false, note: NOTE };
const OLDER: ClientPackage = {
  ...NONE, version: 1,
  chosen_package: {
    package: { id: "p1", name: "Courses only", version: 2, archived: false }, package_version: 1, custom: false, outdated: true, matches_package: false,
    features: ["interactive_questions"], reason: "Signed the small plan", chosen_at: "2026-12-06T10:00:00Z",
  },
};

function serve(chosen: ClientPackage, overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([CLIENT]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/clients/c1/package/" && request.method === "GET") return Response.json(chosen);
    if (url.pathname === "/api/features/catalog/") return Response.json(CATALOG);
    if (url.pathname === "/api/features/packages/") return Response.json({ results: [COURSES] });
    return undefined;
  };
}

async function openPackageTab(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
  const panel = within(await screen.findByRole("dialog", { name: "Client A" }));
  await user.click(panel.getByRole("tab", { name: "Package" }));
  return panel;
}

describe("A client's chosen package", () => {
  it("a client reader without features.manage sees no Package tab and asks nothing about packages", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith("clients.manage"), serve(NONE));
    await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
    const panel = within(await screen.findByRole("dialog", { name: "Client A" }));
    expect(panel.queryByRole("tab", { name: "Package" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/package") || line.includes("/api/features"))).toEqual([]);
  });

  it("says plainly that the chosen package is not delivered, and records a choice with a reason and a fresh code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    renderApp("/clients", meWith("clients.view", "features.manage"), serve(NONE, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/package/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.manage" });
        bodies.push(await request.json());
        return Response.json(OLDER);
      }
      return undefined;
    }));
    const panel = await openPackageTab(user);
    expect(await panel.findByRole("heading", { name: "Chosen package" })).toBeVisible();
    expect(panel.getByText("Not delivered")).toBeVisible();
    expect(panel.getByRole("note")).toHaveTextContent(
      "Chosen package (not delivered yet: signing and delivery come in 3d/3h). This is what the client is meant to have; the client's server does not run it.",
    );
    expect(panel.getByText("No package has been chosen for this client yet.")).toBeVisible();
    // nothing about an installed set, days left or a file version
    expect(panel.queryByText(/days left|installed|file version/i)).toBeNull();

    await user.click(panel.getByRole("button", { name: "Choose package" }));
    const form = within(await screen.findByRole("dialog", { name: "Choose the package for Client A" }));
    await chooseOption(user, form.getByRole("combobox", { name: "Package" }), "Courses only (version 2)");
    await user.type(form.getByLabelText("Reason"), "Signed the small plan");
    await user.click(form.getByRole("button", { name: "Confirm and record" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    await user.type(stepUp.getByLabelText("Authenticator code"), "135791");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /Choose the package/ })).toBeNull());
    expect(bodies).toEqual([{ version: 0, reason: "Signed the small plan", package: "p1" }]);
  });

  it("shows a client on an older version and offers the re-apply, still as a record", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/clients", meWith("clients.view", "features.manage"), serve(OLDER, async (request, url) => {
      if (url.pathname === "/api/clients/c1/package/reapply/") {
        bodies.push(await request.json());
        return Response.json({ ...OLDER, version: 2 });
      }
      return undefined;
    }));
    const panel = await openPackageTab(user);
    expect(await panel.findByText("Older version: the package is now at version 2")).toBeVisible();
    expect(panel.getByText("Signed the small plan")).toBeVisible();
    await user.click(panel.getByRole("button", { name: "Re-apply version 2" }));
    const form = within(await screen.findByRole("dialog", { name: "Re-apply Courses only for Client A" }));
    expect(form.getByText(/nothing is signed or sent to the client's server/)).toBeVisible();
    await user.type(form.getByLabelText("Reason"), "Moved to the new version");
    await user.click(form.getByRole("button", { name: "Confirm and record" }));
    await waitFor(() => expect(bodies).toEqual([{ version: 1, reason: "Moved to the new version" }]));
  });
});
