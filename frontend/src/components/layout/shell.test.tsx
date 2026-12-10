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
    // Each collapsed link keeps its own row styling (a tooltip trigger once turned the class function into text).
    for (const link of within(nav).getAllByRole("link")) {
      expect(link.className).toMatch(/\bpy-3\b/);
      expect(link.className).not.toContain("=>");
    }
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

  it.each([
    ["roles.manage", "/roles"],
    ["users.view", "/roles"],
    ["audit.view", "/audit"],
  ])("links Settings to the first available Admin page for %s", async (permission, target) => {
    renderApp("/account", meWith(permission));
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    expect(nav.getByRole("link", { name: "Settings" })).toHaveAttribute("href", target);
    expect(nav.getByRole("region", { name: "Admin" })).toBeVisible();
  });

  it.each([
    // finance.view alone also opens Alerts (Operations): its finance alerts (#86)
    [["finance.view"], "/finance/settings", ["Operations", "Finance"]],
    [["finance.manage", "users.view", "clients.business_metrics"], "/roles", ["Business", "Finance", "Admin"]],
  ])("shows the Finance group to finance readers (%j); Settings opens the first Settings page", async (keys, target, groups) => {
    renderApp("/account", meWith(...keys));
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    const finance = within(nav.getByRole("region", { name: "Finance" }));
    // no Revenue without finance.revenue AND clients.business_metrics (PR F8)
    expect(finance.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/finance/contracts", "/finance/settings", "/finance/rates"]);
    expect(nav.getByRole("link", { name: "Settings" })).toHaveAttribute("href", target);
    // Finance sits between Business and Admin
    expect(nav.getAllByRole("region").map((region) => within(region).getAllByRole("button")[0]!.getAttribute("aria-label"))).toEqual(groups);
  });

  it.each([
    [["finance.revenue", "clients.business_metrics"], ["/finance/revenue"]],
    [["finance.revenue", "clients.business_metrics", "servers.costs", "finance.view"], ["/finance/contracts", "/finance/revenue", "/finance/settings", "/finance/rates"]],
  ])("shows Revenue only with finance.revenue AND clients.business_metrics (%j)", async (keys, links) => {
    renderApp("/account", meWith(...keys));
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    const finance = within(nav.getByRole("region", { name: "Finance" }));
    expect(finance.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(links);
  });

  it.each([["finance.revenue"], ["finance.revenue", "servers.costs"], ["clients.business_metrics", "servers.costs"]])(
    "shows no Revenue item with only %j", async (...keys) => {
      renderApp("/account", meWith(...keys));
      const nav = within(await screen.findByRole("navigation", { name: "Main" }));
      expect(nav.queryByRole("link", { name: "Revenue" })).toBeNull();
    });

  it("hides the Finance group from everyone without a finance permission", async () => {
    renderApp("/account", meWith("clients.view", "clients.business_metrics", "servers.costs"));
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    expect(nav.queryByRole("region", { name: "Finance" })).toBeNull();
    expect(nav.getByRole("region", { name: "Business" })).toBeVisible();
  });

  it("hides Settings when the user cannot open any Admin page", async () => {
    renderApp("/account", meWith("clients.view"));
    const nav = within(await screen.findByRole("navigation", { name: "Main" }));
    expect(nav.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(nav.queryByRole("region", { name: "Admin" })).toBeNull();
  });

  it("the user menu names who is signed in and links to their account", async () => {
    const user = userEvent.setup();
    renderApp("/", meWith());
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    expect(await screen.findByRole("menuitem", { name: "My account and security" })).toHaveAttribute("href", "/account");
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });
});
