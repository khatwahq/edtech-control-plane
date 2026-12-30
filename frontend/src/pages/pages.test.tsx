import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { renderApp } from "@/test/renderApp";

const base: Me = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: {} };

/** The pages the sidebar offers (the Overview link and the Settings shortcut aside), then the account link in the user menu. */
async function offeredPages() {
  const nav = within(await screen.findByRole("navigation", { name: "Main" }));
  const pages = nav.getAllByRole("link")
    .filter((link) => link.textContent !== "Settings" && !["/", "/overview"].includes(link.getAttribute("href") ?? ""))
    .map((link) => link.getAttribute("href"));
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /^User menu/ }));
  const account = (await screen.findByRole("menuitem", { name: "My account and security" })).getAttribute("href");
  await user.keyboard("{Escape}");
  return [...pages, account];
}

describe("home page", () => {
  it("shows who is signed in and links only to pages they can open, without numbers they may not read", async () => {
    renderApp("/overview", {
      ...base,
      roles: [{ id: "r1", name: "Support" }],
      permissions: { "users.view": "own", "audit.view": "all" },
      pending_permissions: [{ key: "users.manage", scope: "all", effective_at: "2026-12-04T10:00:00Z" }],
    });
    expect(await screen.findByRole("heading", { name: "Welcome, Op Erator" })).toBeVisible();
    expect(screen.getByText(/with the role Support/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Your pages" })).toBeNull(); // the sidebar does that job
    expect(await offeredPages()).toEqual(["/account"]) // Audit log, Roles and Staff are Settings pages now: the Settings shortcut leads to them;
    expect(screen.queryByRole("list", { name: "Effective permissions" })).toBeNull(); // on My account now
    expect(screen.getByText(/users.manage/).closest("li")).toHaveTextContent("takes effect 4 Dec 2026, 12:00."); // Cairo time
    expect(screen.getByRole("main").textContent).not.toMatch(/\b\d+ (clients|servers|deploys|releases|events)\b/i);
  });

  it("links a user without permissions only to their account", async () => {
    renderApp("/overview", base);
    expect(await offeredPages()).toEqual(["/account"]);
    expect(screen.queryByRole("region", { name: "Key figures" })).toBeNull();
  });

  it("ignores inherited or unknown permission values", async () => {
    renderApp("/overview", { ...base, permissions: { "audit.view": "everything" } as unknown as Me["permissions"] });
    expect(within(await screen.findByRole("navigation", { name: "Main" })).queryByRole("link", { name: "Audit log" })).toBeNull();
  });
});

describe("not found", () => {
  it("shows a 404 page inside the shell with a way back", async () => {
    renderApp("/no/such/page", base);
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Back to Today" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
  });
});
