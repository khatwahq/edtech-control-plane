import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { renderApp } from "@/test/renderApp";

const base: Me = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: {} };

/** The pages the sidebar offers (Today and the Settings shortcut aside), then the account link in the user menu. */
async function offeredPages() {
  const nav = within(await screen.findByRole("navigation", { name: "Main" }));
  const pages = nav.getAllByRole("link")
    .filter((link) => link.textContent !== "Settings" && link.getAttribute("href") !== "/")
    .map((link) => link.getAttribute("href"));
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /^User menu/ }));
  const account = (await screen.findByRole("menuitem", { name: "My account and security" })).getAttribute("href");
  await user.keyboard("{Escape}");
  return [...pages, account];
}

describe("the pages offered", () => {
  it("offers a user without permissions only their account", async () => {
    renderApp("/account", base);
    expect(await offeredPages()).toEqual(["/account"]);
  });

  it("ignores inherited or unknown permission values", async () => {
    renderApp("/account", { ...base, permissions: { "audit.view": "everything" } as unknown as Me["permissions"] });
    expect(within(await screen.findByRole("navigation", { name: "Main" })).queryByRole("link", { name: "Audit log" })).toBeNull();
  });

  it("opens Today for the old Overview address", async () => {
    const { router } = renderApp("/overview", base);
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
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
