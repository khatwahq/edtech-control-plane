import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

describe("app shell", () => {
  it("collapses the sidebar to icons, keeping every link's name, without browser storage", async () => {
    const user = userEvent.setup();
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderApp("/account", meWith("clients.view", "audit.view"));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    await user.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).getByRole("link", { name: "Clients" })).toHaveAttribute("href", "/clients");
    expect(within(nav).getByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/audit");
    expect(setItem).not.toHaveBeenCalled();
  });

  it("folds a group and marks the current page", async () => {
    const user = userEvent.setup();
    renderApp("/account", meWith("clients.view", "servers.view"));
    const operations = within(await screen.findByRole("region", { name: "Operations" }));
    await user.click(operations.getByRole("button", { name: "Operations" }));
    expect(operations.getByRole("button", { name: "Operations" })).toHaveAttribute("aria-expanded", "false");
    expect(operations.queryByRole("link", { name: "Clients" })).toBeNull();
    await user.click(operations.getByRole("button", { name: "Operations" }));
    await user.click(operations.getByRole("link", { name: "Clients" }));
    expect(operations.getByRole("link", { name: "Clients" })).toHaveAttribute("aria-current", "page");
  });

  it("the user menu names who is signed in and links to their account", async () => {
    const user = userEvent.setup();
    renderApp("/", meWith());
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    expect(await screen.findByRole("menuitem", { name: "My account and security" })).toHaveAttribute("href", "/account");
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });
});
