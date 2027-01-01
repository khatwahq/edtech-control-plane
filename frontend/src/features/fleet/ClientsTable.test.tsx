import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientSummary } from "./fleetApi";

function client(id: string, name: string, extra: Partial<ClientSummary> = {}): ClientSummary {
  return {
    id, name, slug: name.toLowerCase().replace(/\s+/g, "-"), kind: "customer", stage: "uat", status: "active", support_policy: "stop",
    support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1, pinned_release: null, pinned_release_tag: null,
    pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
    health: { hidden: true }, version_running: { hidden: true }, share: { hidden: true }, package: { hidden: true }, ...extra,
  };
}

const ROWS = [client("c1", "Beta"), client("c2", "Alpha", { version: 4 }), client("c3", "Gamma", { version: 7 })];

function serve(override: (request: Request, url: URL) => Promise<Response | undefined> | Response | undefined = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await override(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/counts/") return Response.json({ all: 3, uat: 3, live: 0, stopped: 0, archived: 3 });
    if (url.pathname === "/api/clients/summary/" && request.method === "GET") {
      return Response.json(url.searchParams.get("status") === "archived" ? page(ROWS.map((row) => ({ ...row, status: "archived" }))) : page(ROWS));
    }
    return undefined;
  };
}

const names = () => within(screen.getByRole("table", { name: "Clients" })).getAllByRole("link", { name: /^(Alpha|Beta|Gamma)$/ }).map((b) => b.textContent);

describe("Clients table", () => {
  it("sorts by the Client column (name), both ways, and says so to assistive technology", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("link", { name: "Alpha" });
    expect(names()).toEqual(["Beta", "Alpha", "Gamma"]); // the server's order
    await user.click(screen.getByRole("button", { name: "Sort by Client" }));
    expect(names()).toEqual(["Alpha", "Beta", "Gamma"]);
    expect(screen.getByRole("columnheader", { name: /Client/ })).toHaveAttribute("aria-sort", "ascending");
    await user.click(screen.getByRole("button", { name: "Sort by Client" }));
    expect(names()).toEqual(["Gamma", "Beta", "Alpha"]);
  });

  it("goes back to the first page when the asked one does not exist any more", async () => {
    const { router } = renderApp("/clients?page=9", meWith("clients.view"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" && url.searchParams.get("page") === "9" ? Response.json({ code: "not_found", message: "", fields: {} }, { status: 404 }) : undefined));
    expect(await screen.findByRole("link", { name: "Alpha" })).toHaveAttribute("title", "Alpha");
    expect(router.state.location.search).toBe("");
  });

  it("offers no sort when there are more clients than this page shows", async () => {
    renderApp("/clients", meWith("clients.view"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" ? Response.json({ ...page(ROWS, { next: "x" }), count: 60 }) : undefined));
    await screen.findByRole("link", { name: "Alpha" });
    expect(screen.getByRole("columnheader", { name: "Client" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sort by Client" })).toBeNull();
  });

  it("hides, shows and reorders columns from the Columns menu, in memory only; Client is locked", async () => {
    const user = userEvent.setup();
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("link", { name: "Alpha" });
    expect(screen.getByRole("columnheader", { name: /Support/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Columns" }));
    const menu = within(await screen.findByRole("dialog", { name: "Columns" }));
    expect(menu.getByText("7 of 11 shown")).toBeInTheDocument();
    expect(menu.getByRole("checkbox", { name: "Client" })).toBeDisabled();
    for (const name of ["Next step", "Balance due"]) expect(menu.getByRole("checkbox", { name })).toBeDisabled(); // wait for the owner's rules
    await user.click(menu.getByRole("checkbox", { name: "Support policy" }));
    expect(screen.queryByRole("columnheader", { name: /Support/ })).toBeNull();
    expect(screen.getByRole("columnheader", { name: /Stage/ })).toBeInTheDocument(); // the others stay
    await user.click(menu.getByRole("checkbox", { name: "Domain" }));
    expect(screen.getByRole("columnheader", { name: /Domain/ })).toBeInTheDocument();
    await user.click(menu.getByRole("button", { name: "Reset" }));
    expect(screen.getByRole("columnheader", { name: /Support/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Domain/ })).toBeNull();
    expect(setItem).not.toHaveBeenCalled();
  });

  it("says in Arabic how to move a column by the keyboard, and where it went", async () => {
    const user = userEvent.setup();
    renderApp("/clients", { ...meWith("clients.view"), language: "ar" } as ReturnType<typeof meWith>, serve());
    await user.click(await screen.findByRole("button", { name: "الأعمدة" }));
    const grip = within(await screen.findByRole("dialog", { name: "الأعمدة" })).getAllByRole("button", { name: /^(?!رجّع|تم)/ })[0]!;
    expect(document.getElementById(grip.getAttribute("aria-describedby")!)).toHaveTextContent(/^دوس مسافة عشان تشيل العمود/);
    grip.focus();
    await user.keyboard(" ");
    await waitFor(() => expect([...document.querySelectorAll("[aria-live]")].map((one) => one.textContent).join(" ")).toMatch(/شلت|في المكان رقم/));
  });

  it("clients.view: no selection and no bulk action", async () => {
    renderApp("/clients", meWith("clients.view"), serve());
    await screen.findByRole("link", { name: "Alpha" });
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("region", { name: "Selected rows" })).toBeNull();
  });

  it("archives the selected clients one request each, on the version shown, after confirming; a refusal is reported, not retried", async () => {
    const user = userEvent.setup();
    const archived: [string, unknown][] = [];
    const { fetch } = renderApp("/clients", meWith("clients.manage"), serve(async (request, url) => {
      const match = /^\/api\/clients\/(c\d)\/archive\/$/.exec(url.pathname);
      if (!match) return undefined;
      archived.push([match[1]!, await request.json()]);
      return match[1] === "c3" ? apiError(409, "stale_version", { version: 8, current: { ...ROWS[2], version: 8 } }) : Response.json({});
    }));
    await screen.findByRole("link", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select Alpha" }));
    await user.click(screen.getByRole("checkbox", { name: "Select Gamma" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(screen.getByRole("region", { name: "Selected rows" })).toHaveTextContent(/2\s*selected/);
    await user.click(bar.getByRole("button", { name: "Archive 2" }));
    const confirm = within(await screen.findByRole("alertdialog", { name: "Archive 2 clients?" }));
    expect(requestsOf(fetch).some((line) => line.includes("/archive/"))).toBe(false);
    await user.click(confirm.getByRole("button", { name: "Archive clients" }));
    await waitFor(() => expect(archived).toEqual([["c2", { version: 4 }], ["c3", { version: 7 }]]));
    expect(await confirm.findByRole("alert")).toHaveTextContent("Gamma");
    expect(archived).toHaveLength(2); // the refused one is not sent again on the newer version
  });

  it("asks in Arabic, and says in Arabic which client was not archived and why", async () => {
    const user = userEvent.setup();
    renderApp("/clients", { ...meWith("clients.manage"), language: "ar" }, serve((_request, url) =>
      url.pathname.endsWith("/archive/") ? apiError(409, "stale_version", { version: 8 }) : undefined));
    await screen.findByRole("link", { name: "Alpha" });
    for (const box of screen.getAllByRole("checkbox").slice(1, 3)) await user.click(box);
    await user.click(screen.getByRole("button", { name: /^أرشف / }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "أرشف العملاء" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/متأرشفوش:.*فاتساب زي ما هو/);
    expect((dialog.textContent ?? "").match(/[A-Za-z']{2,} [A-Za-z']{2,}/g)).toBeNull();
  });

  it("in Arabic a client's stage is «تجربة» or «لايف», on the tabs and in the rows", async () => {
    renderApp("/clients", { ...meWith("clients.manage"), language: "ar" }, serve());
    const alpha = (await screen.findByRole("link", { name: "Alpha" })).closest("tr, [role=row]") as HTMLElement;
    expect(within(alpha).getByText(/^(تجربة|لايف)$/)).toBeVisible();
    expect(screen.getByRole("button", { name: /تجربة/ })).toBeVisible();
    expect(screen.getByRole("button", { name: /لايف/ })).toBeVisible();
    expect(document.body.textContent).not.toMatch(/\b(UAT|Live)\b/);
  });

  it("selects all rows on the page, and the archived tab offers Restore instead", async () => {
    const user = userEvent.setup();
    renderApp("/clients?status=archived", meWith("clients.manage"), serve());
    await screen.findByRole("link", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    expect(screen.getByRole("region", { name: "Selected rows" })).toHaveTextContent(/3\s*selected/);
    expect(bar.getByRole("button", { name: "Restore 3" })).toBeInTheDocument();
    expect(bar.queryByRole("button", { name: /Archive/ })).toBeNull();
    await user.click(bar.getByRole("button", { name: /^Clear selection/ }));
    expect(screen.queryByRole("region", { name: "Selected rows" })).toBeNull();
  });

  it("Export and Send reminder have no backend: in place, disabled, never doing anything (decision 29)", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.manage"), serve());
    await screen.findByRole("link", { name: "Alpha" });
    await user.click(screen.getByRole("checkbox", { name: "Select all rows on this page" }));
    const bar = within(screen.getByRole("region", { name: "Selected rows" }));
    for (const button of [bar.getByRole("button", { name: "Export" }), bar.getByRole("button", { name: "Send reminder" }), screen.getAllByRole("button", { name: "Export" })[0]!]) {
      expect(button).toHaveAttribute("aria-disabled", "true");
      await user.click(button);
    }
    expect(document.body.textContent).not.toMatch(/download|excel|csv|copy all/i);
  });

  it("shows each client's health, version, share and package from the one summary request, and asks nothing per row", async () => {
    const full = client("c1", "Beta", {
      health: { hidden: false, status: "warn" }, version_running: { hidden: false, running: "v1.3.0", source: "reported", versions: ["v1.3.0"] },
      share: { hidden: false, model: "percent", rate_bp: 800, rates_bp: [800] },
      package: { hidden: false, package: { id: "p1", name: "Growth" }, custom: false, outdated: true, matches_package: false },
    });
    const bare = client("c2", "Alpha", {
      health: { hidden: false, status: null }, version_running: { hidden: false, running: null, source: null, versions: [] },
      share: { hidden: false, model: null, rate_bp: null, rates_bp: [] }, package: { hidden: false, package: null, custom: true, outdated: false, matches_package: false },
    });
    const { fetch } = renderApp("/clients", meWith("clients.view", "servers.view", "finance.view", "clients.onboard"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" ? Response.json(page([full, bare])) : undefined));
    const row = within(((await screen.findByRole("link", { name: "Beta" })).closest("[role=row]")) as HTMLElement);
    expect(row.getAllByText("Warning").length).toBeGreaterThan(0);
    expect(row.getAllByText("v1.3.0").length).toBeGreaterThan(0);
    for (const text of ["Growth", "Older version of the package"]) expect(row.getAllByText(text).length).toBeGreaterThan(0); // also under the name, for a narrow window
    for (const text of ["Share 8%", "Allowed"]) expect(row.getByText(text)).toBeInTheDocument();
    const other = within(screen.getByRole("link", { name: "Alpha" }).closest("[role=row]") as HTMLElement);
    expect(other.getByText("None")).toBeInTheDocument();
    expect(other.getAllByText("Custom features").length).toBeGreaterThan(0);
    expect(requestsOf(fetch).filter((line) => /hub-money|finance\/invoices|onboarding|monitoring\/fleet/.test(line))).toEqual([]);
  });

  it("says a client whose servers run several versions has several, not none", async () => {
    const mixed = client("c1", "Beta", {
      health: { hidden: false, status: null }, version_running: { hidden: false, running: null, source: null, versions: ["v1.2.9", "v1.3.0"] },
      share: { hidden: true }, package: { hidden: true },
    });
    renderApp("/clients", meWith("clients.view", "servers.view"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" ? Response.json(page([mixed])) : undefined));
    const row = within((await screen.findByRole("link", { name: "Beta" })).closest<HTMLElement>("[role=row]")!);
    for (const cell of row.getAllByText("Several versions")) expect(cell).toHaveAttribute("title", "v1.2.9, v1.3.0");
  });

  it("says a part is not allowed for the role, instead of showing it as empty", async () => {
    renderApp("/clients", meWith("clients.view"), serve());
    const row = within(((await screen.findByRole("link", { name: "Beta" })).closest("[role=row]")) as HTMLElement);
    expect(row.getAllByLabelText("Not allowed for your role").length).toBeGreaterThanOrEqual(4);
  });

  it("an empty list says so in place, with the way to the first client; a search that matches nothing offers Clear filters", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/clients?search=zzz", meWith("clients.manage", "crm.view"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" ? Response.json(page([])) : undefined));
    expect(await screen.findByText("No client matches")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
    expect(await screen.findByText("No clients yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open leads" })).toHaveAttribute("href", "/crm/leads");
  });

  it("a failing list shows the board's error card with Try again", async () => {
    renderApp("/clients", meWith("clients.view"), serve((_request, url) =>
      url.pathname === "/api/clients/summary/" ? apiError(500, "server_error") : undefined));
    expect(await screen.findByText("We could not load clients")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
