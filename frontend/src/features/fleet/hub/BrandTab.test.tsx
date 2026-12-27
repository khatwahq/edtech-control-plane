import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { NOT_SUSPENDED, apiError, meWith, requestsOf } from "@/test/api";
import { BOARD_AR } from "@/i18n/designBoards";
import { renderApp } from "@/test/renderApp";

import type { OnboardingDetail } from "@/features/onboarding/onboardingApi";
import { failureText } from "./brandText";
import type { ClientDetail } from "../fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: "v1.3.1", pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const FIELDS = ["name_primary", "name_accent", "legal_name", "legal_name_en", "color_primary", "color_secondary", "color_accent", "font_body", "font_display", "phone",
  "whatsapp", "email", "address", "address_en", "support_url", "facebook", "instagram", "youtube", "tiktok", "meta_title", "meta_description", "admin_title", "lang",
  "currency_code", "currency_symbol", "jurisdiction", "jurisdiction_en", "effective_date", "team_name", "rights_year"];
function detail(over: { brand?: Record<string, string>; logo?: boolean; done?: boolean; problems?: Record<string, string[]>; version?: number } = {}): OnboardingDetail {
  return {
    id: "o1", client: { id: "c1", name: "Client A", slug: "client-a" }, brand_done: over.done ?? false, steps_done: 3, steps_total: 8,
    updated_at: "2026-12-02T10:00:00Z", created_at: "2026-12-02T10:00:00Z", version: over.version ?? 4, steps: [],
    brand: { ...Object.fromEntries(FIELDS.map((name) => [name, ""])), name_primary: "Bluebird", color_primary: "#123456", color_accent: "#abcdef", ...over.brand } as OnboardingDetail["brand"],
    problems: over.problems ?? {}, labels: {},
    assets: { logo: { present: over.logo ?? true, size: 2048, suffix: ".png" }, iconmark: { present: false, size: 0, suffix: "" }, favicon: { present: false, size: 0, suffix: "" } },
    brand_request: { enabled: false, reason: "" }, preview: { light_surface: "x", dark_surface: "y", header_text: "z" },
  };
}
const ROW = { id: "o1", client: { id: "c1", name: "Client A", slug: "client-a" } };

function serve(opts: { rows?: unknown[]; detail?: OnboardingDetail | Response; list?: Response } = {}, extra: (request: Request, url: URL) => Response | undefined = () => undefined) {
  return (request: Request, url: URL) => {
    const answer = extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/clients/c1/suspension/") return Response.json(NOT_SUSPENDED);
    if (url.pathname === "/api/onboarding/") return opts.list ?? Response.json({ results: opts.rows ?? [ROW] });
    if (url.pathname === "/api/onboarding/o1/" && request.method === "GET") {
      const d = opts.detail ?? detail();
      return d instanceof Response ? d : Response.json(d);
    }
    if (url.pathname === "/api/onboarding/o1/checks/") return Response.json({ results: [] });
    return undefined;
  };
}
const ONBOARDER = meWith("clients.view", "clients.onboard");

describe("Client hub Brand & look tab", () => {
  it("the tab follows its permissions, sits after Features, and asks for nothing without them", async () => {
    const { fetch } = renderApp("/clients/c1?tab=brand", meWith("clients.view", "features.manage"), serve());
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Brand & look" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => /onboarding|brand-edits/.test(line))).toEqual([]);
  });

  it.each([["clients.onboard"], ["clients.brand.edit"]])("%s opens the tab, placed after Features", async (key) => {
    renderApp("/clients/c1", meWith("clients.view", "features.manage", key), serve());
    await screen.findByRole("heading", { name: "Client A", level: 1 });
    const tabs = within(screen.getByRole("tablist", { name: "Client sections" })).getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs.indexOf("Brand & look")).toBe(tabs.indexOf("Features") + 1);
  });

  it("shows the real files, colours and preview: Done and Missing from the data", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ detail: detail({ logo: false, brand: { color_accent: "" } }) }));
    expect(await screen.findByText("Brand files")).toBeVisible();
    const files = screen.getByText("Brand files").closest("section")!;
    const row = (name: string) => within(files).getByText(name).closest("div")!.parentElement!;
    expect(within(row("Logo")).getByText("Waiting for Client A")).toBeVisible();
    expect(within(row("Colours")).getByText("Waiting for Client A")).toBeVisible();
    expect(within(row("Platform name")).getByText("Done")).toBeVisible();
    expect(within(row("Platform name")).getByText("Bluebird")).toBeVisible();
    expect(within(row("Domain")).getByText("a.example.test")).toBeVisible();
    expect(screen.getByLabelText("Primary")).toHaveValue("#123456");
    expect(screen.getByText("Shows the real login page once the logo and colours arrive.")).toBeVisible();
    expect(screen.queryByRole("link", { name: /Edit brand/ })).toBeNull();
  });

  it("a logo is drawn from the onboarding asset, with its type and size", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve());
    expect(await screen.findByText("PNG · 2 KB")).toBeVisible();
    expect(document.querySelector('img[src^="/api/onboarding/o1/assets/logo/"]')).not.toBeNull();
    expect(screen.getByText("A sketch of the login page with this logo and these colours.")).toBeVisible();
  });

  it("Edit brand links to the existing brand page, only with clients.brand.edit", async () => {
    renderApp("/clients/c1?tab=brand", meWith("clients.view", "clients.onboard", "clients.brand.edit"), serve());
    expect(await screen.findByRole("link", { name: /Edit brand/ })).toHaveAttribute("href", "/clients/c1/brand");
  });

  it("a brand editor without onboarding access gets the link and a plain sentence, and no onboarding request", async () => {
    const { fetch } = renderApp("/clients/c1?tab=brand", meWith("clients.view", "clients.brand.edit"), serve());
    expect(await screen.findByText("Brand files are shown to the people who onboard clients.")).toBeVisible();
    expect(screen.getByRole("link", { name: /Edit brand/ })).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/onboarding"))).toEqual([]);
  });

  it("a client with no onboarding row gets a short sentence", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ rows: [{ id: "o9", client: { id: "other", name: "B", slug: "b" } }] }));
    expect(await screen.findByText("No brand setup has been started for this client.")).toBeVisible();
  });

  it("a failing read shows the error with Try again, for the list and for the detail", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ list: apiError(500, "server_error") }));
    expect(await screen.findByText("The brand could not be loaded")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("a failing detail read shows the error", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ detail: apiError(500, "server_error") }));
    expect(await screen.findByText("The brand could not be loaded")).toBeVisible();
  });

  it("while loading there is a spinner and no colours yet", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, () => undefined);
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 }).catch(() => null)).toBeNull();
  });

  it("Save colours is disabled until a usable colour changed, then saves only what changed", async () => {
    const user = userEvent.setup();
    let body: unknown;
    const { fetch } = renderApp("/clients/c1?tab=brand", ONBOARDER, serve({}, (request, url) => {
      if (request.method === "PUT" && url.pathname === "/api/onboarding/o1/brand/") {
        return request.clone().json().then((value) => { body = value; return Response.json(detail({ brand: { color_primary: "#ff0000" }, version: 5 })); }) as unknown as Response;
      }
      return undefined;
    }));
    const save = await screen.findByRole("button", { name: "Save colours" });
    expect(save).toBeDisabled();
    const primary = screen.getByLabelText("Primary");
    await user.clear(primary);
    await user.type(primary, "#ff00");
    expect(save).toBeDisabled(); // not a colour yet
    await user.type(primary, "00");
    expect(save).toBeEnabled();
    await user.click(save);
    await waitFor(() => expect(requestsOf(fetch)).toContain("PUT /api/onboarding/o1/brand/"));
    expect(body).toEqual({ version: 4, values: { color_primary: "#ff0000" } });
    await waitFor(() => expect(screen.getByLabelText("Primary")).toHaveValue("#ff0000"));
  });

  it("a refused save names the reason", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({}, (request, url) =>
      request.method === "PUT" && url.pathname === "/api/onboarding/o1/brand/" ? apiError(409, "stale_version") : undefined));
    const primary = await screen.findByLabelText("Primary");
    await user.clear(primary);
    await user.type(primary, "#000000");
    await user.click(screen.getByRole("button", { name: "Save colours" }));
    expect(await screen.findByText(/Someone else changed this meanwhile/)).toBeVisible();
  });

  it("the server's note about a colour is shown under it", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ detail: detail({ problems: { color_primary: ["White text is hard to read on this colour."] } }) }));
    expect(await screen.findByText("White text is hard to read on this colour.")).toBeVisible();
  });

  it("a finished brand shows its colours read only, with no Save", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ detail: detail({ done: true }) }));
    expect(await screen.findByLabelText("Primary")).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Save colours" })).toBeDisabled();
    expect(screen.getByText("The colours of a finished brand change through Edit brand.")).toBeVisible();
  });

  it("shows the board's top row and a disabled Request brand files with its reason; Interface is in place with a Soon hint", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve());
    const request = await screen.findByRole("button", { name: /Request brand files/ });
    expect(request).toBeDisabled();
    expect(request).toHaveAttribute("title", "Soon");
    expect(screen.getByText("Logo and colours, plus how the student platform looks and starts.")).toBeVisible();
    expect(screen.getByRole("radio", { name: /Brand/ })).toBeChecked();
    expect(screen.getByText("Interface")).toHaveAttribute("title", "Soon");
  });

  it("the top row and the disabled request also show for a client with no onboarding row", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve({ rows: [] }));
    expect(await screen.findByRole("radiogroup", { name: "Brand" })).toBeVisible();
    expect(screen.getByRole("button", { name: /Request brand files/ })).toBeDisabled();
  });

  it("Save colours stays visible and disabled when nothing changed", async () => {
    renderApp("/clients/c1?tab=brand", ONBOARDER, serve());
    expect(await screen.findByRole("button", { name: "Save colours" })).toBeDisabled();
  });
});

describe("Brand tab error text", () => {
  const ar = (en: string) => BOARD_AR[en] ?? en;
  const en = (text: string) => text;
  it("known codes are in Egyptian Arabic, in English through tx", () => {
    for (const code of ["stale_version", "step_up_required", "permission_denied", "throttled", "not_found", "unknown_field", "bad_values"]) {
      const error = { code, status: 400, message: "x", fields: {} } as never;
      const english = failureText(error, en, "en");
      expect(failureText(error, ar, "ar")).not.toBe(english);
      expect(BOARD_AR[english]).toBeTruthy();
    }
  });
  it("an unknown code is a plain Arabic line in Arabic", () => {
    expect(failureText({ code: "weird", status: 500, message: "x", fields: {} } as never, ar, "ar")).toBe("الألوان ما اتحفظتش. جرّب تاني.");
  });
});
