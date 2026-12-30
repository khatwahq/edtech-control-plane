import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { NOT_SUSPENDED, apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { cairoToday } from "@/lib/datetime";

import type { ClientBusiness } from "@/features/business/businessApi";
import type { ClientDetail } from "../fleetApi";
import { niceMax, orderCount } from "./activityMath";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const NOW = Date.now();
const ev = (seq: number, created_at: string, action: string, label: string, actor = "pat@example.test", outcome = "success") =>
  ({ seq, created_at, actor_id: "u1", actor_label: actor, action, action_label: label, target_type: "client", target_id: "c1", outcome, request_id: "r", ip: "", details: {}, hash: "h" });
const EVENTS = [
  ev(3, new Date(NOW - 60_000).toISOString(), "clients.updated", "Client details changed"),
  ev(2, new Date(NOW - 36 * 3_600_000).toISOString(), "finance.invoice_overdue", "Invoice became overdue", "system"),
  ev(1, "2026-01-05T10:00:00Z", "server.created", "Server created", "pat@example.test", "refused"),
];
const day = (offset: number) => new Date(Date.parse(`${cairoToday()}T12:00:00Z`) + offset * 86_400_000).toISOString().slice(0, 10);
const BUSINESS: ClientBusiness = {
  client: { id: "c1", name: "Client A", status: "active" }, source_set: true, today: cairoToday(),
  latest: {
    day: day(-1), sampled_at: new Date(NOW).toISOString(), students_total: 2290, active_7d: 735, active_30d: 1260, registrations: 3,
    orders: [{ currency: "EGP", count: 3, amount: 1108.58 }, { currency: "USD", count: 1, amount: 18.75 }],
    watch_hours: 74.8, exam_attempts: 27, interactive_answers: 5, daily_actions: 9,
  },
  days: [{ day: day(-2), students_total: 1, active_7d: 1, active_30d: 1, registrations: 2, orders: [], watch_hours: null, exam_attempts: null, interactive_answers: 1, daily_actions: 1 },
    { day: day(-1), students_total: 1, active_7d: 1, active_30d: 1, registrations: 4, orders: [], watch_hours: null, exam_attempts: null, interactive_answers: 1, daily_actions: 1 }],
  months: [],
};

type Opts = { audit?: (url: URL) => Response; business?: ClientBusiness | Response };
function serve({ audit, business }: Opts = {}) {
  return (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(CLIENT);
    if (url.pathname === "/api/clients/c1/suspension/") return Response.json(NOT_SUSPENDED);
    if (url.pathname === "/api/audit/") return audit ? audit(url) : Response.json({ next: null, previous: null, results: EVENTS });
    if (url.pathname === "/api/clients/c1/business/") return business instanceof Response ? business : Response.json(business ?? BUSINESS);
    return undefined;
  };
}
const AUDITOR = meWith("clients.view", "audit.view");
const BOTH = meWith("clients.view", "audit.view", "clients.business_metrics");
const tabNames = () => within(screen.getByRole("tablist", { name: "Client sections" })).getAllByRole("tab").map((tab) => tab.textContent);

describe("Client hub Activity tab", () => {
  it("is a tab only for an audit or business reader, and asks for nothing otherwise", async () => {
    const { fetch } = renderApp("/clients/c1?tab=activity", meWith("clients.view"), serve());
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(tabNames()).not.toContain("Activity");
    expect(requestsOf(fetch).filter((line) => line.includes("/api/audit") || line.includes("/business"))).toEqual([]);
  });

  it("an audit reader sees the Changes view in words, grouped by day, asked for by this client", async () => {
    const { fetch } = renderApp("/clients/c1?tab=activity", AUDITOR, serve());
    expect(await screen.findByText("Client details changed")).toBeVisible();
    expect(tabNames()).toContain("Activity");
    expect(screen.getAllByText("Today").length).toBeGreaterThan(0);
    expect(screen.getByText("Earlier")).toBeVisible();
    expect(screen.getByText("System")).toBeVisible(); // the "system" actor
    expect(screen.getAllByText("pat@example.test")).toHaveLength(2);
    expect(screen.getByText("5 Jan")).toBeVisible();
    expect(screen.queryByRole("radiogroup", { name: "Activity view" })).toBeNull(); // no business permission: no switch
    expect(requestsOf(fetch).some((line) => line.includes("/api/audit/?") && line.includes("target_id=c1"))).toBe(true);
    expect(requestsOf(fetch).filter((line) => line.includes("/business"))).toEqual([]);
  });

  it("Load more follows the API cursor and appends the next page", async () => {
    const user = userEvent.setup();
    const seen: string[] = [];
    renderApp("/clients/c1?tab=activity", AUDITOR, serve({
      audit: (url) => {
        seen.push(url.search);
        return url.searchParams.get("cursor") === "abc"
          ? Response.json({ next: null, previous: null, results: [ev(0, "2026-01-01T10:00:00Z", "server.created", "Older event")] })
          : Response.json({ next: "http://testserver/api/audit/?cursor=abc", previous: null, results: [EVENTS[0]!] });
      },
    }));
    await user.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("Older event")).toBeVisible();
    expect(screen.getByText("Client details changed")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
    expect(seen.some((search) => search.includes("cursor=abc"))).toBe(true);
  });

  it("empty and failing states", async () => {
    renderApp("/clients/c1?tab=activity", AUDITOR, serve({ audit: () => Response.json({ next: null, previous: null, results: [] }) }));
    expect(await screen.findByText("Nothing has changed for this client yet.")).toBeVisible();
  });

  it("the area chips and the search filter the loaded events, client-side", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients/c1?tab=activity", AUDITOR, serve());
    expect(await screen.findByText("Client details changed")).toBeVisible();
    const chips = screen.getByRole("radiogroup", { name: "Filter" });
    expect(within(chips).getAllByRole("radio").map((chip) => chip.textContent)).toEqual(["All", "Money", "Platform", "People"]);
    expect(chips.closest("fieldset")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Search activity" })).toBeEnabled();
    await user.click(within(chips).getByRole("radio", { name: "Money" }));
    expect(screen.getByText("Invoice became overdue")).toBeVisible();
    expect(screen.queryByText("Client details changed")).toBeNull();
    await user.click(within(chips).getByRole("radio", { name: "Platform" }));
    expect(screen.getByText("Server created")).toBeVisible();
    expect(screen.queryByText("Invoice became overdue")).toBeNull();
    await user.click(within(chips).getByRole("radio", { name: "People" }));
    expect(await screen.findByText("No loaded change matches.")).toBeVisible();
    await user.click(within(chips).getByRole("radio", { name: "All" }));
    await user.type(screen.getByRole("textbox", { name: "Search activity" }), "DETAILS");
    expect(screen.getByText("Client details changed")).toBeVisible();
    expect(screen.queryByText("Server created")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/audit/?")).every((line) => !line.includes("action="))).toBe(true);
  });

  it("names the invoice on an overdue line, and the payment amount only for a finance reader", async () => {
    const withDetails = [
      { ...EVENTS[1]!, details: { number: "INV-0021" } },
      { ...ev(5, "2026-12-04T10:00:00Z", "finance.payment_recorded", "Payment recorded for a client"), details: { payment_id: "p1" } },
    ];
    const payments = { more: false, results: [{ id: "p1", client: { id: "c1", name: "Client A", slug: "client-a" }, kind: "payment", method: "bank_transfer", amount_minor: 3_000_000, currency: "EGP", exponent: 2, received_on: "2026-12-04", reference: null, note: "", reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false, duplicate_reason: null, recorded_by: "x", recorded_at: "2026-12-04T10:00:00Z" }] };
    const handler = (request: Request, url: URL) =>
      url.pathname === "/api/finance/clients/c1/payments/" ? Response.json(payments) : serve({ audit: () => Response.json({ next: null, previous: null, results: withDetails }) })(request, url);
    renderApp("/clients/c1?tab=activity", meWith("clients.view", "audit.view", "finance.view"), handler);
    expect(await screen.findByText("Invoice INV-0021 became overdue")).toBeVisible();
    expect(await screen.findByText("First payment recorded · EGP 30,000")).toBeVisible();
    cleanup();
    const plain = renderApp("/clients/c1?tab=activity", AUDITOR, handler);
    expect(await screen.findByText("Payment recorded for a client")).toBeVisible();
    expect(requestsOf(plain.fetch).some((line) => line.includes("/payments/"))).toBe(false);
  });

  it("an own-scope audit reader is told they see only their own changes", async () => {
    renderApp("/clients/c1?tab=activity", { ...meWith("clients.view"), permissions: { "clients.view": "all", "audit.view": "own" } }, serve());
    expect(await screen.findByText("You see only the changes you made.")).toBeVisible();
    cleanup();
    renderApp("/clients/c1?tab=activity", AUDITOR, serve());
    expect(await screen.findByText("Client details changed")).toBeVisible();
    expect(screen.queryByText("You see only the changes you made.")).toBeNull();
  });

  it("the filter row is there while loading and when nothing changed", async () => {
    renderApp("/clients/c1?tab=activity", AUDITOR, serve({ audit: () => Response.json({ next: null, previous: null, results: [] }) }));
    expect(await screen.findByText("Nothing has changed for this client yet.")).toBeVisible();
    expect(screen.getByRole("radiogroup", { name: "Filter" })).toBeVisible();
  });

  it("shows the person's name, with the email on hover; the email when the server gives no name", async () => {
    const named = [{ ...EVENTS[0]!, actor_name: "Pat Doe" }, { ...EVENTS[0]!, seq: 2, actor_label: "gone@example.test", actor_name: null }];
    renderApp("/clients/c1?tab=activity", AUDITOR, serve({ audit: () => Response.json({ next: null, previous: null, results: named }) }));
    expect(await screen.findByText("Pat Doe")).toHaveAttribute("title", "pat@example.test");
    expect(screen.queryByText("pat@example.test")).toBeNull();
    expect(screen.getByText("gone@example.test")).toBeVisible();
  });

  it("a failed read shows the error with Try again", async () => {
    renderApp("/clients/c1?tab=activity", AUDITOR, serve({ audit: () => apiError(500, "server_error") }));
    expect(await screen.findByText("Activity could not be loaded")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("a business reader sees the numbers: counts, each currency as its own amount, and the history", async () => {
    renderApp("/clients/c1?tab=activity", meWith("clients.view", "clients.business_metrics"), serve());
    expect(await screen.findByText("Reporting normally")).toBeVisible();
    expect(screen.getByText(/^Yesterday/)).toBeVisible();
    expect(screen.getByText("735")).toBeVisible();
    expect(screen.getByText("1,260 in the last 30 days")).toBeVisible();
    expect(screen.getByText("2,290")).toBeVisible();
    expect(screen.getByText("74.8")).toBeVisible();
    expect(screen.getByText("EGP 1,108.58")).toBeVisible();
    expect(screen.getByText("USD 18.75")).toBeVisible();
    expect(screen.getByText(/No exchange rate is applied/)).toBeVisible();
    expect(screen.getByRole("heading", { name: "Orders" })).toBeVisible();
    expect(screen.getByRole("radio", { name: "12 months" })).toBeVisible();
    expect(screen.queryByRole("radiogroup", { name: "Activity view" })).toBeNull();
  });

  it("with both permissions the switch moves between Changes and Business; More numbers opens", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1?tab=activity", BOTH, serve());
    expect(await screen.findByText("Client details changed")).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Business" }));
    expect(await screen.findByText("Reporting normally")).toBeVisible();
    expect(screen.queryByText("Student actions")).toBeNull();
    await user.click(screen.getByRole("button", { name: /More numbers/ }));
    expect(screen.getAllByText("Student actions").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("radio", { name: "Changes" }));
    await waitFor(() => expect(screen.getByText("Client details changed")).toBeVisible());
  });

  it("no numbers yet, a missing business source and a failed read", async () => {
    renderApp("/clients/c1?tab=activity&view=business", BOTH, serve({ business: { ...BUSINESS, latest: null, source_set: false, source_missing: true } }));
    expect(await screen.findByText("No business numbers yet")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("No business source");
    cleanup();
    renderApp("/clients/c1?tab=activity&view=business", BOTH, serve({ business: apiError(500, "server_error") }));
    expect(await screen.findByText("This client's business numbers could not be loaded")).toBeVisible();
  });

  it("a late report says so", async () => {
    renderApp("/clients/c1?tab=activity", meWith("clients.view", "clients.business_metrics"),
      serve({ business: { ...BUSINESS, latest: { ...BUSINESS.latest!, day: day(-10) } } }));
    expect(await screen.findByText("Report is late")).toBeVisible();
    expect(screen.queryByText("Reporting normally")).toBeNull();
  });
});

describe("activity helpers", () => {
  it("niceMax rounds a chart's top to a round number", () => {
    expect([niceMax(9), niceMax(1260), niceMax(188), niceMax(0), niceMax(3)]).toEqual([10, 1400, 200, 2, 4]);
  });
  it("orderCount sums the currencies and is null when none was measured", () => {
    expect(orderCount([{ currency: "EGP", count: 3, amount: 1 }, { currency: "USD", count: 1, amount: 1 }])).toBe(4);
    expect(orderCount([{ currency: "EGP", count: null, amount: null }])).toBeNull();
    expect(orderCount([])).toBeNull();
    expect(orderCount([], false)).toBeNull();
    expect(orderCount([], true)).toBe(0);
  });
});