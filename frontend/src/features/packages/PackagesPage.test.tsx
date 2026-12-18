import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Catalog, Package } from "./packagesApi";

const CATALOG: Catalog = {
  platform_source: "backend/core/features.py",
  platform_commit: "a".repeat(40),
  features: [
    { key: "interactive_questions", label: "Interactive questions", description: "Questions in videos.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
    { key: "ai_speaking", label: "AI speaking review", description: "AI review.", requires: ["exams"], released: false, control: false, core: false, gated_since: "", choosable: false },
    { key: "suspended_mode", label: "Suspended mode", description: "Suspended.", requires: [], released: false, control: true, core: false, gated_since: "", choosable: false },
    { key: "exams", label: "Exams and quizzes", description: "Exams.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
    { key: "reports", label: "Reports", description: "Reports.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
  ],
};

const COURSES: Package = {
  id: "p1", name: "Courses only", description: "Small teachers", features: ["interactive_questions"], archived: false,
  archived_at: null, version: 2, updated_at: "2026-12-07T10:00:00Z", clients: 2, outdated: 1,
};
const DETAIL: Package = {
  ...COURSES, clients_visible: true,
  outdated_clients: [{ client: "c2", name: "Client B", slug: "client-b", status: "active", package_version: 1, chosen_at: "2026-12-06T10:00:00Z", version: 1 }],
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/features/catalog/") return Response.json(CATALOG);
    if (url.pathname === "/api/features/packages/" && request.method === "GET") {
      return Response.json({ results: url.searchParams.get("archived") === "true" ? [] : [COURSES] });
    }
    if (url.pathname === "/api/features/packages/p1/" && request.method === "GET") return Response.json(DETAIL);
    return undefined;
  };
}

const MANAGER = meWith("features.manage", "clients.view");

describe("Feature packages page", () => {
  it("is closed without features.manage, even on a direct URL, and asks nothing", async () => {
    const { fetch } = renderApp("/packages", meWith("clients.manage", "servers.manage", "clients.business_metrics"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Feature packages" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/features"))).toEqual([]);
  });

  it("features.manage: the link sits under Business, the list shows, and the page says it is a record only", async () => {
    renderApp("/packages", MANAGER, serve());
    const business = within(await screen.findByRole("region", { name: "Business" }));
    expect(business.getByRole("link", { name: "Feature packages" })).toHaveAttribute("href", "/packages");
    expect(await screen.findByRole("heading", { name: "Feature packages", level: 2 })).toBeVisible();
    const row = await screen.findByRole("row", { name: /Courses only/ });
    expect(row).toHaveTextContent("Interactive questions");
    expect(row).toHaveTextContent("1 client(s)");
    expect(screen.getByText(/Packages are records\./)).toHaveTextContent("nothing reaches its servers until you sign and send the features file");
    // no export of any kind (decision 22)
    expect(screen.queryByRole("button", { name: /export|download|copy|print/i })).toBeNull();
  });

  it("puts each value in its own column, the short ones centred under their centred headers", async () => {
    renderApp("/packages", MANAGER, serve());
    const row = await screen.findByRole("row", { name: /Courses only/ });
    const headers = within(screen.getByRole("table")).getAllByRole("columnheader");
    const cells = within(row).getAllByRole("cell");
    expect(headers.map((header) => header.textContent?.trim())).toEqual(
      ["Name", "Features", "Clients", "On an older version", "Version", "Last change", "Actions"]);
    expect(cells).toHaveLength(headers.length);
    const byHeader = Object.fromEntries(headers.map((header, index) => [header.textContent?.trim(), cells[index]]));
    expect(byHeader.Clients).toHaveTextContent(/^2$/);
    expect(byHeader["On an older version"]).toHaveTextContent("1 client(s)");
    expect(byHeader.Version).toHaveTextContent(/^2$/);
    for (const name of ["Clients", "Version"]) expect(byHeader[name]).toHaveClass("text-center", "tabular-nums");
    for (const name of ["On an older version", "Last change", "Actions"]) expect(byHeader[name]).toHaveClass("text-center");
    // the long text columns read from the left
    for (const name of ["Name", "Features"]) expect(byHeader[name]).not.toHaveClass("text-center");
  });

  it("scrolls the table sideways inside its card with a drawn scrollbar, and marks the side that hides columns", async () => {
    renderApp("/packages", MANAGER, serve());
    await screen.findByRole("row", { name: /Courses only/ });
    const scroller = screen.getByRole("table").closest(".scroll-x-visible") as HTMLElement;
    expect(scroller).toHaveClass("overflow-auto");
    const frame = scroller.parentElement!;
    expect(frame).toHaveClass("scroll-x-frame");
    expect(frame).not.toHaveAttribute("data-more-right");
    Object.defineProperty(scroller, "scrollWidth", { configurable: true, value: 1300 });
    Object.defineProperty(scroller, "clientWidth", { configurable: true, value: 1150 });
    fireEvent.scroll(scroller);
    await waitFor(() => expect(frame).toHaveAttribute("data-more-right", "true"));
    Object.defineProperty(scroller, "scrollLeft", { configurable: true, value: 150 });
    fireEvent.scroll(scroller);
    await waitFor(() => expect(frame).toHaveAttribute("data-more-left", "true"));
    expect(frame).not.toHaveAttribute("data-more-right");
  });

  it("creates a package with a fresh code, which stays nowhere in the browser", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    let proven = false;
    const { store, router, fetch } = renderApp("/packages", MANAGER, serve(async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/features/packages/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "features.manage" });
        proven = false;
        bodies.push(await request.json());
        return Response.json({ ...COURSES, id: "p9", name: "Everything" }, { status: 201 });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "New package" }));
    const form = within(await screen.findByRole("dialog", { name: "New package" }));
    await user.type(form.getByLabelText("Name"), "Everything");
    await user.click(await form.findByRole("checkbox", { name: "Reports" }));
    await user.click(form.getByRole("checkbox", { name: "Exams and quizzes" }));
    // a control switch and an unreleased key are not offered
    expect(form.queryByRole("checkbox", { name: "Suspended mode" })).toBeNull();
    expect(form.queryByRole("checkbox", { name: "AI speaking review" })).toBeNull();
    expect(form.getByText(/Suspended mode \(follows the client's status\)/)).toBeVisible();
    await user.click(form.getByRole("button", { name: "Confirm and save" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Change a feature package/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "New package" })).toBeNull());
    expect(bodies).toEqual([{ name: "Everything", description: "", features: ["exams", "reports"] }]);
    await act(async () => {});
    const everything = JSON.stringify(store.getState()) + router.state.location.search + requestsOf(fetch).join("\n");
    expect(everything).not.toContain("246810");
  });

  it("shows the clients on an older version, and an edit names the version it was opened on", async () => {
    const user = userEvent.setup();
    const edits: unknown[] = [];
    renderApp("/packages", MANAGER, serve(async (request, url) => {
      if (url.pathname === "/api/features/packages/p1/" && request.method === "PATCH") {
        edits.push(await request.json());
        return apiError(409, "stale_version", { version: 3, current: { ...DETAIL, version: 3, description: "Changed by someone else" } });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Courses only" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Courses only" }));
    const outdated = within(await sheet.findByRole("region", { name: "Clients on an older version" }));
    expect(outdated.getByRole("row", { name: /Client B/ })).toHaveTextContent("version 1 of 2");
    await user.click(sheet.getByRole("button", { name: "Edit" }));
    const form = within(await screen.findByRole("dialog", { name: "Edit Courses only" }));
    expect(form.getByText(/Saving makes version 3\. No client changes/)).toBeVisible();
    await user.click(await form.findByRole("checkbox", { name: "Reports" }));
    await user.click(form.getByRole("button", { name: "Confirm and save" }));
    expect(await form.findByRole("alert")).toBeVisible();
    expect(edits).toEqual([{ version: 2, features: ["interactive_questions", "reports"] }]);
    // someone else's description is shown, this person's feature choice is kept
    expect(form.getByLabelText("Description")).toHaveValue("Changed by someone else");
    expect(form.getByRole("checkbox", { name: "Reports" })).toBeChecked();
  });
});
