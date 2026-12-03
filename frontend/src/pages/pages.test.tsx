import { screen, within } from "@testing-library/react";

import type { Me } from "@/lib/api/api";
import { renderApp } from "@/test/renderApp";

const base: Me = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: {} };

describe("home page", () => {
  it("shows who is signed in, their permissions and links only to pages they can open, without numbers", async () => {
    renderApp("/", {
      ...base,
      roles: [{ id: "r1", name: "Support" }],
      permissions: { "users.view": "own", "audit.view": "all" },
      pending_permissions: [{ key: "users.manage", scope: "all", effective_at: "2026-12-04T10:00:00Z" }],
    });
    expect(await screen.findByRole("heading", { name: "Welcome, Op Erator" })).toBeVisible();
    expect(screen.getByText(/with the role Support/)).toBeInTheDocument();
    const pages = within(screen.getByRole("region", { name: "Your pages" }));
    expect(pages.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/roles", "/staff", "/audit", "/account"]);
    const permissions = within(screen.getByRole("list", { name: "Effective permissions" }));
    expect(permissions.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["audit.viewall", "users.viewown"]);
    expect(screen.getByText(/users.manage/).closest("li")).toHaveTextContent("takes effect");
    expect(screen.getByRole("main").textContent).not.toMatch(/\b\d+ (clients|servers|deploys|releases|events)\b/i);
  });

  it("links a user without permissions only to their account", async () => {
    renderApp("/", base);
    const pages = within(await screen.findByRole("region", { name: "Your pages" }));
    expect(pages.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/account"]);
    expect(screen.getByText("You have no permissions yet. Ask an Owner for a role.")).toBeVisible();
  });

  it("ignores inherited or unknown permission values", async () => {
    renderApp("/", { ...base, permissions: { "audit.view": "everything" } as unknown as Me["permissions"] });
    const pages = within(await screen.findByRole("region", { name: "Your pages" }));
    expect(pages.queryByRole("link", { name: "Audit log" })).toBeNull();
  });
});

describe("not found", () => {
  it("shows a 404 page inside the shell with a way back", async () => {
    renderApp("/no/such/page", base);
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Back to overview" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
  });
});
