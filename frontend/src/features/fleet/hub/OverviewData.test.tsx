import { configure, screen, waitFor, within } from "@testing-library/react";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";
import { paidMinor } from "./hubData";

// the first render of a file pays the module transform: give the waits room on a busy machine
configure({ asyncUtilTimeout: 5000 });

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: "v1.3.1", pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const SERVER = { id: "s1", label: "client-a-staging-1", status: "ready", plan: "Cloud VPS 10", region: "EU", client: "c1", client_name: "Client A" };

const version = (extra: Record<string, unknown> = {}) => ({
  id: "v1", version: 1, starts_on: "2026-12-01", ends_on: null, plan: "Lifetime", package: "Lifetime deal", base_fee_minor: 3_000_000, currency: "EGP",
  billing_period: "month", payment_terms_days: null, signed_on: null, created_at: "2026-12-01T10:00:00Z", in_force: true,
  contract: { id: "k1", number: "K-1", ends_on: null },
  commission_terms: { model: "percent", rate_bp: 500, tiers: null, bands: null, minimum_minor: null, cap_minor: null, base: "paid_orders", currency: "EGP", has_rate: true },
  ...extra,
});
const plan = (versions: unknown[] = [version()]) => ({ commission: "shown", default_payment_terms_days: 14, results: versions });
const payment = (id: string, kind: string, amount: number, extra: Record<string, unknown> = {}) => ({
  id, client: { id: "c1", name: "Client A", slug: "client-a" }, kind, method: "bank_transfer", amount_minor: amount, currency: "EGP", exponent: 2,
  received_on: "2026-12-04", reference: null, note: "", reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false,
  duplicate_reason: null, recorded_by: "x", recorded_at: "2026-12-04T10:00:00Z", ...extra,
});
const business = (students: number | null) => ({
  client: { id: "c1", name: "Client A", status: "active" }, source_set: true, today: "2026-12-20",
  latest: { day: "2026-12-19", students_total: students, sampled_at: "2026-12-20T01:00:00Z" }, days: [], months: [],
});

interface World { plan?: unknown; payments?: unknown; business?: unknown; checks?: { step: string; status: string }[]; fleet?: unknown[] }
const FAIL = Symbol("fail");
function serve(world: World = {}) {
  return (_request: Request, url: URL) => {
    const answer = (value: unknown, fallback: unknown) => (value === FAIL ? apiError(500, "boom") : Response.json(value ?? fallback));
    switch (url.pathname) {
      case "/api/clients/c1/": return Response.json(CLIENT);
      case "/api/servers/": return Response.json(page([SERVER]));
      case "/api/audit/": return Response.json({ next: null, previous: null, results: [] });
      case "/api/clients/c1/running/": return Response.json({ results: [] });
      case "/api/finance/clients/c1/plan/": return answer(world.plan, plan());
      case "/api/finance/clients/c1/payments/": return answer(world.payments, { results: [payment("p1", "payment", 1_000_000)], more: false });
      case "/api/clients/c1/business/": return answer(world.business, business(120));
      case "/api/monitoring/fleet/": return Response.json({ results: world.fleet ?? [{ id: "s1", label: "x", client_id: "c1", state: "ok" }] });
      case "/api/onboarding/": return Response.json({ results: [{ id: "o1", client: { id: "c1", name: "Client A", slug: "client-a" } }] });
      case "/api/onboarding/o1/checks/": return Response.json({ results: (world.checks ?? []).map((check) => ({ ...check, code: check.step })) });
      default: return undefined;
    }
  };
}
const ALL = ["clients.view", "servers.view", "clients.onboard", "finance.view", "clients.business_metrics"];
/** A KPI card of the strip, by its label (the Details card has a row with some of the same words). */
const stat = (label: string) => screen.getAllByText(label, { selector: "span" }).map((el) => el.parentElement as HTMLElement).find((el) => el.className.includes("flex-auto")) as HTMLElement;

describe("paidMinor", () => {
  it("adds payments, takes refunds off, and ignores a reversed row and the reversal itself", () => {
    const rows = [payment("a", "payment", 100), payment("b", "payment", 50, { reversed_by: "r" }), payment("r", "reversal", 50, { reverses: "b" }), payment("c", "refund", 30)] as never[];
    expect(paidMinor(rows, false, "EGP")).toBe(70);
  });
  it("is unknown past one page and mixed across currencies", () => {
    expect(paidMinor([], true, "EGP")).toBeNull();
    expect(paidMinor([payment("a", "payment", 1, { currency: "USD" })] as never[], false, "EGP")).toBe("mixed");
  });
});

describe("Overview KPIs on real data", () => {
  it("Balance is the upfront less the payments, and Revenue share is its own card", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve());
    const balance = await waitFor(() => {
      const el = stat("Balance");
      expect(within(el).getByText("EGP 20,000")).toBeVisible();
      return el;
    });
    expect(within(balance).getByText("Upfront EGP 30,000")).toBeVisible();
    const share = stat("Revenue share");
    expect(await within(share).findByText("5%")).toBeVisible();
    expect(within(share).getByText("Percent of sales")).toBeVisible();
    expect(stat("Support")).toHaveTextContent("Not available yet");
  });

  it("a fully paid contract says Paid in full", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ payments: { results: [payment("p1", "payment", 3_000_000)], more: false } }));
    await waitFor(() => expect(stat("Balance")).toHaveTextContent("Paid in full"));
  });

  it("overpaid", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ payments: { results: [payment("p1", "payment", 3_050_000)], more: false } }));
    await waitFor(() => expect(stat("Balance")).toHaveTextContent("Overpaid EGP 500"));
    expect(stat("Balance")).toHaveTextContent("EGP 0");
  });

  it("a reversed payment does not count", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ payments: { results: [payment("p1", "payment", 1_000_000, { reversed_by: "r" }), payment("r", "reversal", 1_000_000, { reverses: "p1" })], more: false } }));
    await waitFor(() => expect(stat("Balance")).toHaveTextContent("EGP 30,000"));
  });

  it("no upfront fee, and no contract in force", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: plan([version({ base_fee_minor: null })]) }));
    await waitFor(() => expect(stat("Balance")).toHaveTextContent("No upfront fee"));
  });

  it("no contract in force", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: plan([version({ in_force: false })]) }));
    await waitFor(() => expect(stat("Balance")).toHaveTextContent("No contract in force"));
    expect(stat("Revenue share")).toHaveTextContent("No contract in force");
  });

  it("the commission numbers stay hidden as the API hides them: the model only", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: plan([version({ commission_terms: { model: "student_band", base: "paid_orders", currency: "EGP", has_rate: true } })]) }));
    await waitFor(() => expect(stat("Revenue share")).toHaveTextContent("Student bands"));
    expect(stat("Revenue share")).toHaveTextContent("—");
  });

  it("student bands show their rate range; a flat model its monthly fee", async () => {
    const bands = { model: "student_band", rate_bp: null, bands: [{ from_students: 0, rate_bp: 700 }, { from_students: 100, rate_bp: 450 }], minimum_minor: null, currency: "EGP" };
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: plan([version({ commission_terms: bands })]) }));
    await waitFor(() => expect(stat("Revenue share")).toHaveTextContent("4.5–7%"));
  });

  it("a flat model shows its monthly fee", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: plan([version({ commission_terms: { model: "flat", rate_bp: null, bands: null, minimum_minor: 250_000, currency: "EGP" } })]) }));
    await waitFor(() => expect(stat("Revenue share")).toHaveTextContent("EGP 2,500"));
  });

  it("only a finance reader sees the money cards; a payments-only reader sees neither, and nothing is asked", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("clients.view", "finance.record_payment"), serve());
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByText("Balance")).toBeNull();
    expect(screen.queryByText("Revenue share")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/finance/"))).toEqual([]);
  });

  it("finance.manage reads contracts but not payments: Revenue share only", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("clients.view", "finance.manage"), serve());
    expect(await screen.findByText("Revenue share")).toBeVisible();
    expect(screen.queryByText("Balance")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/payments/"))).toEqual([]);
  });

  it("a failing contract or payments read is said in the card, with Try again", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ plan: FAIL }));
    await waitFor(() => expect(within(stat("Balance")).getByText("Could not load")).toBeVisible());
    expect(within(stat("Revenue share")).getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("while loading a card shows a bar, not a number or a dash", async () => {
    renderApp("/clients/c1", meWith(...ALL), (request, url) => (url.pathname.startsWith("/api/finance/") ? new Promise<Response>(() => undefined) : serve()(request, url)));
    await waitFor(() => expect(within(stat("Balance")).getByLabelText("…")).toBeVisible());
    expect(within(stat("Revenue share")).getByLabelText("…")).toBeVisible();
    expect(stat("Balance")).not.toHaveTextContent("—");
  });

  it("Students is the latest total of the business numbers; hidden without clients.business_metrics", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve());
    await waitFor(() => expect(stat("Students")).toHaveTextContent("120"));
    expect(stat("Students")).toHaveTextContent("as of 19 Dec");
  });

  it("Students without numbers says so", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ business: business(null) }));
    await waitFor(() => expect(stat("Students")).toHaveTextContent("No numbers yet"));
  });

  it("Students: a failing read", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ business: FAIL }));
    await waitFor(() => expect(within(stat("Students")).getByText("Could not load")).toBeVisible());
  });

  it("Students: hidden and never asked without clients.business_metrics", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("clients.view", "servers.view"), serve());
    expect(await screen.findByText("Platform", { selector: "span" })).toBeVisible();
    expect(screen.queryByText("Students")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/business/"))).toEqual([]);
  });

  it("each server of the Platform card says its monitoring state", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ fleet: [{ id: "s1", label: "x", client_id: "c1", state: "degraded" }] }));
    expect((await screen.findAllByText("Warning")).length).toBeGreaterThan(0);
  });
});

describe("Overview step card", () => {
  const CHECKS = [{ step: "client", status: "ok" }, { step: "contract", status: "ok" }, { step: "server", status: "warn" }, { step: "brand", status: "blocked" }];

  it("says Step N of M, draws one bar for each check and links to where it is done", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ checks: CHECKS }));
    const bar = await screen.findByRole("progressbar", { name: "Step 3 of 4 · Server" });
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar.children).toHaveLength(4);
    expect(screen.getAllByRole("link", { name: "Open Platform tab" })[0]).toHaveAttribute("href", "/clients/c1?tab=platform");
  });

  it("says in words what it waits on and which steps are done; Request brand files is drawn but disabled with the reason", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ checks: CHECKS }));
    expect(await screen.findByText("Waiting on Server. Client details, Contract are done.")).toBeVisible();
    const request = screen.getByRole("button", { name: /Request brand files/ });
    expect(request).toBeDisabled();
    expect(request).toHaveAccessibleName(/Not available yet/);
  });

  it("a blocked step is said as blocked", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ checks: [{ step: "client", status: "ok" }, { step: "brand", status: "blocked" }] }));
    expect(await screen.findByText("Blocked on Brand. Client details are done.")).toBeVisible();
  });

  it("is hidden without onboarding access and when every step is done", async () => {
    const { fetch } = renderApp("/clients/c1", meWith("clients.view", "servers.view"), serve({ checks: CHECKS }));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/onboarding"))).toEqual([]);
  });

  it("is hidden when nothing is left to do", async () => {
    renderApp("/clients/c1", meWith(...ALL), serve({ checks: [{ step: "client", status: "ok" }] }));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("progressbar")).toBeNull();
  });
});
