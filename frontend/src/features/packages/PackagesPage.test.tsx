import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Catalog, Package } from "./packagesApi";
import { modulesText, needText } from "./words";

const CATALOG: Catalog = {
  platform_source: "backend/core/features.py",
  platform_commit: "a".repeat(40),
  groups: [{ key: "learning", label: "Learning", label_ar: "التعليم" }, { key: "follow_up", label: "Student follow-up", label_ar: "متابعة الطلاب" }],
  features: [
    { key: "interactive_questions", group: "learning", label: "Interactive questions", description: "Questions in videos.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
    { key: "ai_speaking", label: "AI speaking review", description: "AI review.", requires: ["exams"], released: false, control: false, core: false, gated_since: "", choosable: false },
    { key: "suspended_mode", label: "Suspended mode", description: "Suspended.", requires: [], released: false, control: true, core: false, gated_since: "", choosable: false },
    { key: "exams", group: "learning", label: "Exams and quizzes", description: "Exams.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
    { key: "reports", group: "follow_up", label: "Reports", description: "Reports.", requires: [], released: true, control: false, core: false, gated_since: "", choosable: true },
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

it.each([[1, "1 client needs the update", "عميل محتاج التحديث", "ميزة واحدة"], [2, "2 clients need the update", "عميلين محتاجين التحديث", "ميزتين"], [5, "5 clients need the update", "5 عملاء محتاجين التحديث", "5 مزايا"], [14, "14 clients need the update", "14 عميل محتاجين التحديث", "14 ميزة"]])("counts %i in both languages", (n, en, ar, modules) => {
  expect([needText(n, "en"), needText(n, "ar"), modulesText(n, "ar")]).toEqual([en, ar, modules]);
});

describe("Feature packages page", () => {
  it("is closed without features.manage, even on a direct URL, and asks nothing", async () => {
    const { fetch } = renderApp("/packages", meWith("clients.manage", "servers.manage", "clients.business_metrics"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Lists" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/features"))).toEqual([]);
  });

  it("lists the packages inside Settings, with who needs the update", async () => {
    renderApp("/packages", MANAGER, serve());
    expect(await screen.findByRole("heading", { name: "Packages", level: 1 })).toBeVisible();
    expect(screen.getByRole("link", { name: "Lists" })).toHaveAttribute("aria-current", "page");
    const row = await screen.findByRole("row", { name: /Courses only/ });
    expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual(["Package", "Modules", "Clients", "Status", "Last change", ""]);
    expect(row).toHaveTextContent("1 client needs the update");
    // a heading and its values both start at the column's start edge
    for (const cell of [...screen.getAllByRole("columnheader"), ...within(row).getAllByRole("cell")]) expect(cell.className).not.toMatch(/text-(center|right|end)/);
    expect(within(row).getByRole("button", { name: "Update all: Courses only" })).toBeEnabled();
    expect(within(row).getByRole("link", { name: "Courses only" })).toHaveAttribute("href", "/packages/p1");
    // no export of any kind (decision 22)
    expect(screen.queryByRole("button", { name: /export|download|copy|print/i })).toBeNull();
  });

  it("shows only the tabs with a page this person may open", async () => {
    renderApp("/packages", MANAGER, serve());
    const tabs = within(await screen.findByRole("navigation", { name: "Settings" }));
    expect(tabs.getAllByRole("link").map((link) => link.textContent)).toEqual(["General", "Lists", "Security"]);
  });

  it("updates each client on an older version by its own button, with the reason", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/packages", MANAGER, serve(async (request, url) => {
      if (url.pathname === "/api/clients/c2/package/reapply/") {
        bodies.push(await request.json());
        return bodies.length === 1 ? apiError(409, "package_archived") : Response.json({});
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "Update all: Courses only" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Update the clients of Courses only" }));
    const update = await dialog.findByRole("button", { name: "Update Client B" });
    expect(dialog.getByText("Has version 1, the newest is 2")).toBeVisible();
    expect(dialog.getByText(/Its platform changes after you sign and send its features file/)).toBeVisible();
    expect(update).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "new modules");
    await user.click(update);
    expect(await dialog.findByText("This package is archived.")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Update Client B" }));
    expect(await dialog.findByText("Updated")).toBeVisible();
    expect(bodies).toEqual([{ version: 1, reason: "new modules" }, { version: 1, reason: "new modules" }]);
    expect(dialog.queryByRole("button", { name: "Update Client B" })).toBeNull();
  });

  it("names no client to someone who cannot see clients", async () => {
    const user = userEvent.setup();
    renderApp("/packages", meWith("features.manage"), serve((_request, url) => (url.pathname === "/api/features/packages/p1/" ? Response.json({ ...DETAIL, clients_visible: false, outdated_clients: [] }) : undefined)));
    await user.click(await screen.findByRole("button", { name: "Update all: Courses only" }));
    expect(await screen.findByText(/1 client needs the update\. Only someone who can also see clients/)).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Reason" })).toBeNull();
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
        return Response.json({ ...COURSES, id: "p1", name: "Everything" }, { status: 201 });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("link", { name: "New package" }));
    await user.type(await screen.findByLabelText("Name"), "Everything");
    expect(screen.getByRole("button", { name: "Create the package" })).toBeDisabled();
    await user.click(within(screen.getByRole("region", { name: "Student follow-up" })).getByRole("switch", { name: "Reports" }));
    await user.click(within(screen.getByRole("region", { name: "Learning" })).getByRole("switch", { name: "Exams and quizzes" }));
    // a control switch and an unreleased key are not offered
    expect(screen.queryByRole("switch", { name: "Suspended mode" })).toBeNull();
    expect(screen.queryByRole("switch", { name: "AI speaking review" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Create the package" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Change a feature package/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/packages/p1"));
    expect(bodies).toEqual([{ name: "Everything", description: "", features: ["exams", "reports"] }]);
    await act(async () => {});
    const everything = JSON.stringify(store.getState()) + router.state.location.search + requestsOf(fetch).join("\n");
    expect(everything).not.toContain("246810");
  });

  it("an edit names the version it was opened on, and keeps this person's choice when someone else saved first", async () => {
    const user = userEvent.setup();
    const edits: unknown[] = [];
    renderApp("/packages/p1", MANAGER, serve(async (request, url) => {
      if (url.pathname === "/api/features/packages/p1/" && request.method === "PATCH") {
        edits.push(await request.json());
        return edits.length === 1 ? apiError(409, "stale_version", { version: 3, current: { ...DETAIL, version: 3, description: "Changed by someone else" } })
          : Response.json({ ...DETAIL, version: 4, description: "Changed by someone else", features: ["interactive_questions", "reports"] });
      }
      return undefined;
    }));
    const save = await screen.findByRole("button", { name: "Save and choose clients" });
    expect(save).toBeDisabled();
    await user.click(screen.getByRole("switch", { name: "Reports" }));
    expect(screen.getByRole("region", { name: "Who gets this" })).toHaveTextContent("1 → 2");
    await user.click(save);
    expect(await screen.findByText("Someone else changed this meanwhile. Look at it again, then save.")).toBeVisible();
    expect(screen.getByLabelText("Description")).toHaveValue("Changed by someone else");
    expect(screen.getByRole("switch", { name: "Reports" })).toBeChecked();
    await user.click(save);
    // "Clients now too": the clients on an older version come next
    expect(await screen.findByRole("dialog", { name: "Update the clients of Courses only" })).toBeVisible();
    expect(edits).toEqual([{ version: 2, features: ["interactive_questions", "reports"] }, { version: 3, features: ["interactive_questions", "reports"] }]);
  });

  it("keeps a module someone else turned on when this person changed another one", async () => {
    const user = userEvent.setup();
    const edits: { features?: string[] }[] = [];
    renderApp("/packages/p1", MANAGER, serve(async (request, url) => {
      if (url.pathname === "/api/features/packages/p1/" && request.method === "PATCH") {
        edits.push((await request.json()) as { features?: string[] });
        // opened on [interactive_questions]; the other person added reports
        return edits.length === 1 ? apiError(409, "stale_version", { version: 3, current: { ...DETAIL, version: 3, features: ["interactive_questions", "reports"] } })
          : Response.json({ ...DETAIL, version: 4, features: edits[1]!.features });
      }
      return undefined;
    }));
    await user.click(await screen.findByRole("switch", { name: "Exams and quizzes" }));
    await user.click(screen.getByRole("switch", { name: "Interactive questions" }));
    const side = screen.getByRole("region", { name: "Who gets this" });
    expect(side).toHaveTextContent("Added: Exams and quizzes");
    expect(side).toHaveTextContent("Removed: Interactive questions");
    await user.click(screen.getByRole("button", { name: "Save and choose clients" }));
    await screen.findByText(/Someone else changed this meanwhile/);
    expect(side).not.toHaveTextContent("Added: Reports");
    await user.click(screen.getByRole("button", { name: "Save and choose clients" }));
    await waitFor(() => expect(edits.map((edit) => edit.features)).toEqual([["exams"], ["exams", "reports"]]));
  });

  it("says why a package with no module cannot be created", async () => {
    renderApp("/packages/new", MANAGER, serve());
    expect(await screen.findByText("Choose at least one module.")).toBeVisible();
  });

  it("for new clients only, saving asks about no client", async () => {
    const user = userEvent.setup();
    renderApp("/packages/p1", MANAGER, serve((request, url) => (url.pathname === "/api/features/packages/p1/" && request.method === "PATCH" ? Response.json({ ...DETAIL, version: 3, description: "Small" }) : undefined)));
    await user.click(await screen.findByRole("radio", { name: "New clients only" }));
    await user.clear(screen.getByLabelText("Description"));
    await user.type(screen.getByLabelText("Description"), "Small");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each([["en", "Name", "Description"], ["ar", "الاسم", "الوصف"]] as const)("in %s, the name and the description follow the page, so a Latin one starts where the labels do", async (language, name, description) => {
    renderApp("/packages/p1", { ...MANAGER, language }, serve());
    expect(await screen.findByLabelText(name)).not.toHaveAttribute("dir");
    expect(screen.getByLabelText(description)).not.toHaveAttribute("dir");
  });

  it("an archived package can only be restored", async () => {
    renderApp("/packages/p1", MANAGER, serve((_request, url) => (url.pathname === "/api/features/packages/p1/" ? Response.json({ ...DETAIL, archived: true, clients: 0, outdated: 0, outdated_clients: [] }) : undefined)));
    expect(await screen.findByRole("button", { name: "Restore the package" })).toBeEnabled();
    expect(screen.getByRole("switch", { name: "Reports" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});
