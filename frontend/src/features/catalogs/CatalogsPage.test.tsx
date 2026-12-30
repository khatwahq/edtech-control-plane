import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { CatalogEntry, Catalogs } from "./catalogsApi";

const entry = (id: string, name: string, extra: Partial<CatalogEntry> = {}): CatalogEntry => ({
  id, name, order: 1, is_active: true, is_default: false, version: 1, servers: 0, ...extra,
});
const CATALOGS: Catalogs = {
  providers: [entry("p1", "Contabo", { is_default: true, servers: 3 })],
  plans: [entry("n1", "Cloud VPS 10", { provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75, monthly_price_minor: 500, currency: "EUR", is_default: true })],
  regions: [],
};

function serve(write: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined, data = CATALOGS) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/catalogs/" && request.method === "GET") return Response.json(data);
    return write(request, url);
  };
}

const OWNER = meWith("servers.view", "servers.manage", "servers.costs");

describe("Settings, Catalogs", () => {
  it("is for those who manage servers: a viewer is turned away, and nothing is asked", async () => {
    const { fetch } = renderApp("/catalogs", meWith("servers.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Catalogs and packages" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/catalogs"))).toEqual([]);
  });

  it("shows the default provider's plans with their specs and price", async () => {
    renderApp("/catalogs", OWNER, serve());
    const row = await screen.findByRole("row", { name: /Cloud VPS 10/ });
    expect(row).toHaveTextContent("Default");
    expect(row).toHaveTextContent("8 GB");
    expect(row).toHaveTextContent("EUR 5.00");
    expect(screen.getByRole("link", { name: "Catalogs and packages" })).toHaveAttribute("aria-current", "page");
  });

  it("shows no price without servers.costs", async () => {
    renderApp("/catalogs", meWith("servers.manage"), serve());
    expect(await screen.findByRole("row", { name: /Cloud VPS 10/ })).not.toHaveTextContent("EUR");
  });

  it("adds a plan: the RAM goes in MB and the price in minor units, under the shown provider", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/catalogs", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/plans/") return undefined;
      bodies.push(await request.json());
      return Response.json(CATALOGS.plans[0], { status: 201 });
    }));
    await user.click(await screen.findByRole("button", { name: "Add plan" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add plan" }));
    expect(sheet.getByRole("button", { name: "Save the plan" })).toBeDisabled();
    await user.type(sheet.getByLabelText(/Plan name/), "Cloud VPS 20");
    await user.type(sheet.getByLabelText(/vCPU/), "6");
    await user.type(sheet.getByLabelText(/RAM \(GB\)/), "12");
    await user.type(sheet.getByLabelText(/Disk \(GB\)/), "100");
    await user.type(sheet.getByLabelText("Cost / month"), "8.50");
    await user.click(sheet.getByRole("button", { name: "Save the plan" }));
    await waitFor(() => expect(bodies).toEqual([{
      provider: "p1", name: "Cloud VPS 20", is_active: true, is_default: false, vcpu: 6, ram_mb: 12288, disk_gb: 100,
      monthly_price_minor: 850, currency: "EGP",
    }]));
  });

  it.each([
    ["a field's error", apiError(400, "validation_error", { fields: { name: ["Ensure this field has no more than 200 characters."] } }), "الاسم من حرف لـ 100 حرف."],
    ["a refusal", apiError(409, "list_full"), "القايمة دي اتملت: مينفعش تضيف فيها تاني."],
  ])("in Arabic, %s from the server is said in Arabic", async (_, refused, said) => {
    const user = userEvent.setup();
    renderApp("/catalogs?list=providers", { ...OWNER, language: "ar" }, serve((request) => request.method === "POST" ? refused : undefined));
    await user.click(await screen.findByRole("button", { name: "ضيف مزوّد" }));
    const sheet = within(await screen.findByRole("dialog"));
    await user.type(sheet.getByRole("textbox"), "Example Hosting");
    await user.click(sheet.getByRole("button", { name: "احفظ المزوّد" }));
    expect(await sheet.findByText(said)).toBeVisible();
  });

  it("after someone else's change, keeps what was typed and saves on the new version", async () => {
    const user = userEvent.setup();
    const versions: number[] = [];
    renderApp("/catalogs?list=providers", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/providers/p1/") return undefined;
      versions.push(((await request.json()) as { version: number }).version);
      return versions.length === 1 ? apiError(409, "stale_version", { version: 2, current: { ...CATALOGS.providers[0], version: 2 } }) : Response.json(CATALOGS.providers[0]);
    }));
    await user.click(await screen.findByRole("button", { name: "Actions Contabo" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Edit provider" }));
    await user.clear(sheet.getByLabelText(/Provider name/));
    await user.type(sheet.getByLabelText(/Provider name/), "Contabo GmbH");
    await user.click(sheet.getByRole("button", { name: "Save the provider" }));
    expect(await sheet.findByText("Someone else changed this meanwhile. Look at it again, then save.")).toBeVisible();
    expect(sheet.getByLabelText(/Provider name/)).toHaveValue("Contabo GmbH");
    await user.click(sheet.getByRole("button", { name: "Save the provider" }));
    await waitFor(() => expect(versions).toEqual([1, 2]));
  });

  it("a second save after someone else's change never puts the old price and specs back", async () => {
    const user = userEvent.setup();
    const bodies: Record<string, unknown>[] = [];
    const theirs = { ...CATALOGS.plans[0]!, name: "VPS Ten", monthly_price_minor: 900, vcpu: 8, version: 2 };
    renderApp("/catalogs", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/plans/n1/") return undefined;
      bodies.push(await request.json() as Record<string, unknown>);
      return bodies.length === 1 ? apiError(409, "stale_version", { version: 2, current: theirs }) : Response.json(theirs);
    }));
    await user.click(await screen.findByRole("button", { name: "Actions Cloud VPS 10" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Edit plan" }));
    await user.clear(sheet.getByLabelText(/Plan name/));
    await user.type(sheet.getByLabelText(/Plan name/), "Cloud VPS 10 NVMe");
    await user.click(sheet.getByRole("button", { name: "Save the plan" }));
    expect(await sheet.findByText("Saved now: VPS Ten")).toBeVisible();
    expect(sheet.getByLabelText(/vCPU/)).toHaveValue(8);
    expect(sheet.getByLabelText("Cost / month")).toHaveValue("9.00");
    await user.click(sheet.getByRole("button", { name: "Save the plan" }));
    await waitFor(() => expect(bodies[1]).toMatchObject({ version: 2, name: "Cloud VPS 10 NVMe", vcpu: 8, monthly_price_minor: 900, currency: "EUR" }));
  });

  it("hiding the default and showing it again leaves it the default", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/catalogs?list=providers", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/providers/p1/") return undefined;
      bodies.push(await request.json());
      return Response.json(CATALOGS.providers[0]);
    }));
    await user.click(await screen.findByRole("button", { name: "Actions Contabo" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Edit provider" }));
    await user.click(sheet.getByLabelText("Active (shown in forms)"));
    expect(sheet.getByLabelText("The default")).toBeChecked();
    await user.click(sheet.getByLabelText("Active (shown in forms)"));
    await user.click(sheet.getByRole("button", { name: "Save the provider" }));
    await waitFor(() => expect(bodies).toEqual([expect.objectContaining({ is_active: true, is_default: true })]));
  });

  it("hiding an entry someone else just made the default is refused, not turned into removing their default", async () => {
    const user = userEvent.setup();
    const bodies: Record<string, unknown>[] = [];
    const mine = entry("p2", "Hetzner");
    renderApp("/catalogs?list=providers", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/providers/p2/") return undefined;
      bodies.push(await request.json() as Record<string, unknown>);
      return bodies.length === 1 ? apiError(409, "stale_version", { version: 2, current: { ...mine, is_default: true, version: 2 } }) : apiError(409, "default_hidden");
    }, { ...CATALOGS, providers: [...CATALOGS.providers, mine] }));
    await user.click(await screen.findByRole("button", { name: "Actions Hetzner" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Edit provider" }));
    await user.click(sheet.getByLabelText("Active (shown in forms)"));
    await user.click(sheet.getByRole("button", { name: "Save the provider" }));
    await waitFor(() => expect(sheet.getByLabelText("The default")).toBeChecked());
    await user.click(sheet.getByRole("button", { name: "Save the provider" }));
    expect(await sheet.findByText("The default cannot be hidden: choose another default first.")).toBeVisible();
    expect(bodies[1]).toMatchObject({ version: 2, is_active: false, is_default: true });
  });

  it("has a tab for OS images once the server keeps that list", async () => {
    const user = userEvent.setup();
    renderApp("/catalogs", OWNER, serve(undefined, { ...CATALOGS, os_images: [entry("o1", "Ubuntu 24.04 LTS", { servers: 3 })] }));
    await user.click(await screen.findByRole("radio", { name: /OS images/ }));
    expect(await screen.findByRole("row", { name: /Ubuntu 24.04 LTS/ })).toHaveTextContent("3");
    expect(screen.getByRole("button", { name: "Add OS image" })).toBeEnabled();
  });

  it("asks for a provider before a plan can be added", async () => {
    renderApp("/catalogs", OWNER, serve(undefined, { providers: [], plans: [], regions: [] }));
    expect(await screen.findByRole("heading", { name: "Add a provider first" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Add plan" })).toBeNull();
  });

  it("has a tab for currencies: adds one picked by name, never one already listed, and shows no server count", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const currencies = [entry("e", "EGP", { is_default: true, servers: null }), entry("k", "KES", { is_active: false, servers: null })];
    renderApp("/catalogs?list=currencies", OWNER, serve(async (request, url) => {
      if (url.pathname !== "/api/catalogs/currencies/" || request.method !== "POST") return undefined;
      bodies.push(await request.json());
      return Response.json(entry("t", "TRY", { servers: null }), { status: 201 });
    }, { ...CATALOGS, currencies }));
    expect(await screen.findByRole("row", { name: /Kenyan Shilling \(KES\)/ })).toHaveTextContent("Hidden");
    expect(screen.queryByRole("columnheader", { name: "Servers" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Add currency" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Add currency" }));
    expect(sheet.getByRole("button", { name: "Save the currency" })).toBeDisabled();
    await user.click(sheet.getByRole("combobox", { name: /Currency/ }));
    await user.type(await screen.findByRole("searchbox", { name: "Search currencies" }), "kes");
    expect(screen.getByText("No currency matches.")).toBeVisible();
    await user.clear(screen.getByRole("searchbox", { name: "Search currencies" }));
    await user.type(screen.getByRole("searchbox", { name: "Search currencies" }), "turk");
    await user.click(await screen.findByRole("option", { name: /Turkish Lira \(TRY\)/ }));
    await user.click(sheet.getByRole("button", { name: "Save the currency" }));
    await waitFor(() => expect(bodies).toEqual([{ name: "TRY", is_active: true, is_default: false }]));
  });

  it.each(["en", "ar"] as const)("does not offer to hide the currency of the panel's own totals, only the others (%s)", async (language) => {
    const user = userEvent.setup();
    const words = language === "ar" ? { edit: BOARD_AR["Edit · section"]!, why: BOARD_AR["The panel's own totals are in this currency."]! } : { edit: "Edit", why: "The panel's own totals are in this currency." };
    renderApp("/catalogs?list=currencies", { ...OWNER, language }, serve(undefined, { ...CATALOGS, currencies: [entry("e", "EGP", { is_default: true, servers: null }), entry("u", "USD", { servers: null })] }));
    for (const [code, hides] of [["EGP", false], ["USD", true]] as const) {
      const line = await screen.findByRole("row", { name: new RegExp(code) });
      await user.click(within(line).getByRole("button"));
      await user.click(await screen.findByRole("menuitem", { name: words.edit }));
      const sheet = within(await screen.findByRole("dialog"));
      expect(sheet.queryAllByRole("checkbox")).toHaveLength(hides ? 2 : 1);
      expect(Boolean(sheet.queryByText(words.why))).toBe(!hides);
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
  });

  it("a money form offers the shown currencies and starts on the default; the record's own stays, hidden or not", async () => {
    const user = userEvent.setup();
    const listed = [entry("e", "EGP", { servers: null }), entry("s", "SAR", { is_default: true, servers: null }), entry("u", "EUR", { is_active: false, servers: null })];
    renderApp("/catalogs", OWNER, serve((_request, url) => (url.pathname === "/api/catalogs/currencies/" ? Response.json({ results: listed }) : undefined)));
    await user.click(await screen.findByRole("button", { name: "Add plan" }));
    const add = within(await screen.findByRole("dialog", { name: "Add plan" }));
    await waitFor(() => expect(add.getByRole("combobox", { name: "Currency" })).toHaveTextContent("SAR"));
    await user.click(add.getByRole("combobox", { name: "Currency" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual(["EGP", "SAR"]);
    await user.keyboard("{Escape}{Escape}");
    await user.click(await screen.findByRole("button", { name: "Actions Cloud VPS 10" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const edit = within(await screen.findByRole("dialog", { name: "Edit plan" }));
    expect(edit.getByRole("combobox", { name: "Currency" })).toHaveTextContent("EUR");
  });

  const BOTH = [entry("a", "First", { is_default: true, provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75, monthly_price_minor: 500, currency: "EUR" }), entry("b", "Second", { is_active: false, provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75 })];
  const ALL: Catalogs = { providers: [entry("p1", "First", { is_default: true }), entry("p2", "Second", { is_active: false })], plans: BOTH, regions: BOTH, os_images: BOTH };

  it.each([
    ["providers", "شغّال", "مخفي", "شغّال (بيظهر في الفورمات)"], ["os_images", "شغّال", "مخفي", "شغّال (بيظهر في الفورمات)"],
    ["plans", "شغّالة", "مخفية", "شغّالة (بتظهر في الفورمات)"], ["regions", "شغّالة", "مخفية", "شغّالة (بتظهر في الفورمات)"],
  ])("in Arabic, the state of an entry of %s agrees with its noun", async (list, shown, hidden, box) => {
    const user = userEvent.setup();
    renderApp(`/catalogs?list=${list}`, { ...OWNER, language: "ar" }, serve(undefined, ALL));
    expect(within(await screen.findByRole("row", { name: /First/ })).getAllByText(shown, { exact: true })).not.toHaveLength(0);
    expect(within(screen.getByRole("row", { name: /Second/ })).getAllByText(hidden, { exact: true })).not.toHaveLength(0);
    await user.click(screen.getByRole("row", { name: /First/ }));
    expect(within(await screen.findByRole("dialog")).getByRole("checkbox", { name: box })).toBeChecked();
  });

  it("in English every list says Shown and Hidden", async () => {
    renderApp("/catalogs?list=providers", OWNER, serve(undefined, ALL));
    expect(await screen.findByRole("row", { name: /First/ })).toHaveTextContent("Shown");
    expect(screen.getByRole("row", { name: /Second/ })).toHaveTextContent("Hidden");
  });

  it.each(["en", "ar"] as const)("the plan form in %s: a name follows the page, a number reads left to right and stands at the page's start", async (language) => {
    const user = userEvent.setup();
    renderApp("/catalogs", { ...OWNER, language }, serve());
    await user.click(await screen.findByRole("row", { name: /Cloud VPS 10/ }));
    const sheet = within(await screen.findByRole("dialog"));
    expect(sheet.getByDisplayValue("Cloud VPS 10")).not.toHaveAttribute("dir");
    for (const value of ["4", "8", "75", "5.00"]) {
      expect(sheet.getByDisplayValue(value)).toHaveAttribute("dir", "ltr");
      expect(sheet.getByDisplayValue(value)).toHaveClass("rtl:text-end");
    }
  });
});
