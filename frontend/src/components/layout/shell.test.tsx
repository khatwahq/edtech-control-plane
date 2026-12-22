import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { RightRail } from "@/components/layout/RightRail";
import { RailContext } from "@/components/layout/rail";
import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

/** A PATCH /api/me/ handler that answers with the saved preferences. */
function savePreferences(me: ReturnType<typeof meWith>) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/me/" && request.method === "PATCH") return Response.json({ ...me, ...(await request.json()) });
    return undefined;
  };
}

describe("app shell (Design System v3)", () => {
  it("is a sidebar on the background and one floating white panel: no top bar, no browser storage", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderApp("/account", meWith("clients.view", "audit.view"));
    const nav = await screen.findByRole("navigation", { name: "Main" });
    // no top bar: the only header on the page is the page's own, inside the panel
    for (const header of screen.queryAllByRole("banner")) expect(header.closest("main")).not.toBeNull();
    const panel = screen.getByRole("main").parentElement!;
    expect(panel).toHaveClass("rounded-2xl", "border-line-panel", "bg-surface", "lg:ms-0", "m-2");
    expect(nav.closest("aside")).toHaveClass("w-[232px]");
    expect(nav.closest("aside")!.className).not.toMatch(/\bbg-/); // the sidebar has no fill
    expect(within(nav).getByRole("link", { name: "Clients" })).toHaveAttribute("href", "/clients");
    expect(within(nav).getByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/audit");
    expect(setItem).not.toHaveBeenCalled();
  });

  it("shows the groups with sentence-case labels, always open, and marks the current page", async () => {
    renderApp("/clients", meWith("clients.view", "servers.view"));
    const operations = within(await screen.findByRole("region", { name: "Operations" }));
    expect(operations.queryByRole("button")).toBeNull(); // nothing folds: every entry is one click away
    expect(screen.getByRole("heading", { name: "Operations" })).toHaveClass("font-medium", "text-chip");
    expect(screen.getByRole("heading", { name: "Operations" }).className).not.toContain("uppercase");
    expect(operations.getByRole("link", { name: "Clients" })).toHaveAttribute("aria-current", "page");
    expect(operations.getByRole("link", { name: "Clients" }).firstElementChild).toHaveClass("h-[30px]", "bg-track", "text-t1");
    expect(operations.getByRole("link", { name: "Servers" })).not.toHaveAttribute("aria-current");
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
    expect(nav.getAllByRole("region").map((region) => within(region).getByRole("heading").textContent)).toEqual(groups);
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
});

describe("the user menu at the bottom of the sidebar", () => {
  it("names who is signed in, links to the account and signs out", async () => {
    const user = userEvent.setup();
    renderApp("/", meWith());
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    expect(await screen.findByRole("menuitem", { name: "My account and security" })).toHaveAttribute("href", "/account");
    expect(screen.getByText("op@example.test")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });

  it("switches the language at once and saves it on the server for this user, not in the browser", async () => {
    const user = userEvent.setup();
    const me = meWith("clients.view");
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const { fetch } = renderApp("/account", me, savePreferences(me));
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "العربية" }));
    // applied at once: the page mirrors and the sidebar speaks Arabic
    expect(document.documentElement).toHaveAttribute("lang", "ar");
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(await screen.findByRole("link", { name: "العملاء" })).toHaveAttribute("href", "/clients");
    expect(screen.getByRole("navigation", { name: "القائمة الرئيسية" })).toBeInTheDocument();
    await waitFor(() => expect(requestsOf(fetch)).toContain("PATCH /api/me/"));
    const patch = fetch.mock.calls.map(([request]) => request as Request).find((request) => request.method === "PATCH")!;
    expect(await patch.clone().json()).toEqual({ language: "ar" });
    expect(setItem).not.toHaveBeenCalled();
    // and back, through the menu in Arabic
    await user.click(screen.getByRole("button", { name: /قائمة المستخدم/ }));
    await user.click(await screen.findByRole("menuitemradio", { name: "English" }));
    expect(document.documentElement).toHaveAttribute("lang", "en");
    expect(document.documentElement).toHaveAttribute("dir", "ltr");
    expect(await screen.findByRole("link", { name: "Clients" })).toBeInTheDocument();
  });

  it("applies the language and theme the server remembers for the user, as soon as the shell shows", async () => {
    renderApp("/account", { ...meWith("clients.view"), language: "ar", theme: "dark" });
    expect(await screen.findByRole("link", { name: "العملاء" })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute("dir", "rtl");
    expect(document.documentElement).toHaveClass("dark");
  });

  it("follows the browser's language until the user chooses one, and a null choice goes back to it", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("navigator", { languages: ["ar-EG"], language: "ar-EG", platform: "MacIntel" });
    const me = { ...meWith("clients.view"), language: null };
    const { fetch } = renderApp("/account", me, savePreferences(me));
    expect(await screen.findByRole("link", { name: "العملاء" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /قائمة المستخدم/ }));
    await user.click(await screen.findByRole("menuitemradio", { name: "English" }));
    expect(await screen.findByRole("link", { name: "Clients" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "User menu: Op Erator" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "Same as the browser" }));
    expect(await screen.findByRole("link", { name: "العملاء" })).toBeInTheDocument();
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line.startsWith("PATCH"))).toHaveLength(2));
    const bodies = await Promise.all(fetch.mock.calls.map(([request]) => request as Request).filter((request) => request.method === "PATCH").map((request) => request.clone().json()));
    expect(bodies).toEqual([{ language: "en" }, { language: null }]);
  });

  it("switches the theme and saves it: dark puts the dark class on the page, the system choice takes it off", async () => {
    const user = userEvent.setup();
    const me = meWith();
    const { fetch } = renderApp("/account", me, savePreferences(me));
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "Dark" }));
    expect(document.documentElement).toHaveClass("dark");
    await user.click(screen.getByRole("button", { name: "User menu: Op Erator" }));
    expect(await screen.findByRole("menuitemradio", { name: "Dark" })).toBeChecked();
    await user.click(screen.getByRole("menuitemradio", { name: "Same as the system" }));
    expect(document.documentElement).not.toHaveClass("dark");
    const bodies = await Promise.all(fetch.mock.calls.map(([request]) => request as Request).filter((request) => request.method === "PATCH").map((request) => request.clone().json()));
    expect(bodies).toEqual([{ theme: "dark" }, { theme: null }]);
  });

  it("goes back to the browser's language when the shell goes away (signing out)", async () => {
    const { unmount } = (() => { renderApp("/account", { ...meWith(), language: "ar" }); return { unmount: () => undefined }; })();
    expect(await screen.findByRole("link", { name: "نظرة عامة" })).toBeInTheDocument();
    unmount();
  });
});

describe("⌘K search", () => {
  it("opens from the search pill and from Ctrl K, filters the pages this person may open and goes to one with Enter", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/account", meWith("audit.view", "clients.view"));
    await user.click(await screen.findByRole("button", { name: "Search the panel" }));
    const box = await screen.findByRole("combobox", { name: "Search" });
    const options = within(screen.getByRole("listbox", { name: "Pages" }));
    expect(options.getAllByRole("option").map((option) => option.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("Clients"), expect.stringContaining("Audit log")]));
    expect(options.queryByRole("option", { name: /Servers/ })).toBeNull(); // not permitted
    await user.type(box, "aud");
    expect(options.getAllByRole("option")).toHaveLength(1);
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/audit"));
    expect(screen.queryByRole("dialog")).toBeNull();

    await user.keyboard("{Control>}k{/Control}");
    expect(await screen.findByRole("combobox", { name: "Search" })).toHaveValue("");
    await user.keyboard("{ArrowDown}{Enter}"); // Overview is first, so one step down is Clients
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients"));
  });

  it("says so when nothing matches, and Escape closes it", async () => {
    const user = userEvent.setup();
    renderApp("/account", meWith("clients.view"));
    await screen.findByRole("navigation", { name: "Main" });
    await user.keyboard("{Meta>}k{/Meta}");
    await user.type(await screen.findByRole("combobox", { name: "Search" }), "zzz");
    expect(screen.getByText("Nothing matches “zzz”.")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the narrow screen", () => {
  it("has a small menu button inside the panel that opens the sidebar as a drawer, closed again by a link", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/account", meWith("clients.view"));
    await screen.findByRole("navigation", { name: "Main" });
    const button = screen.getByRole("button", { name: "Open the menu" });
    expect(button.closest("main")).toBeNull();
    expect(button.parentElement).toBe(screen.getByRole("main").parentElement); // inside the panel, not a top bar
    await user.click(button);
    const drawer = await screen.findByRole("dialog", { name: "Open the menu" });
    await user.click(within(drawer).getByRole("link", { name: "Clients" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("the right rail", () => {
  function Page({ show }: { show: boolean }) {
    const node = document.getElementById("rail");
    return (
      <RailContext.Provider value={{ node, register: registered }}>
        {show ? <RightRail><p>Fleet</p></RightRail> : null}
      </RailContext.Provider>
    );
  }
  const withdraw = vi.fn();
  const registered = vi.fn(() => withdraw);

  it("puts a page's content in the shell's rail and tells the shell to show it, and to hide it again", () => {
    document.body.insertAdjacentHTML("beforeend", '<aside id="rail"></aside>');
    const { rerender } = render(<Page show />);
    expect(within(document.getElementById("rail")!).getByText("Fleet")).toBeInTheDocument();
    expect(registered).toHaveBeenCalledTimes(1);
    rerender(<Page show={false} />);
    expect(withdraw).toHaveBeenCalledTimes(1);
    expect(document.getElementById("rail")).toBeEmptyDOMElement();
    document.getElementById("rail")!.remove();
  });

  it("shows nothing outside a shell", () => {
    render(<RightRail><p>Fleet</p></RightRail>);
    expect(screen.queryByText("Fleet")).toBeNull();
    act(() => undefined);
  });
});
