import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ClientDeployments, Deployment } from "@/features/deployments/deploymentsApi";
import { fleetRow, fleetStatus } from "@/test/fixtures/status";
import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientPlan, Contract, Invoice, Payment, PlanVersion } from "./financeApi";

// PR F7b: the read-only tabs Plan, Servers, Releases and Transactions. Made-up client and amounts, in XXX; whole minor units.
const CLIENT = { id: "c1", name: "Demo Client A", slug: "demo-a" };
const CONTRACT = { id: "k1", number: "A-001", ends_on: null };

const VERSION = (patch: Partial<PlanVersion>): PlanVersion => ({
  id: "v", version: 1, starts_on: "2025-01-01", ends_on: null, plan: "Standard", package: null, base_fee_minor: 150_000,
  currency: "XXX", billing_period: "month", payment_terms_days: null, signed_on: "2024-12-20", created_at: "2024-12-20T10:00:00Z",
  commission_terms: null, contract: CONTRACT, in_force: false, ...patch,
});
const TERMS = { model: "hybrid" as const, base: "paid_orders", currency: "XXX", has_rate: true };
/** The plan as the API sends it: with clients.business_metrics the numbers, without it the model only. */
function plan(shown: boolean): ClientPlan {
  return {
    commission: shown ? "shown" : "hidden",
    default_payment_terms_days: 14,
    results: [
      VERSION({
        id: "v2", version: 2, starts_on: "2026-06-01", plan: "Standard plus", in_force: true, payment_terms_days: 21,
        commission_terms: shown ? { ...TERMS, rate_bp: 750, tiers: null, bands: null, minimum_minor: 40_000, cap_minor: null } : TERMS,
      }),
      VERSION({ id: "v1", starts_on: "2025-01-01", ends_on: "2026-05-31" }),
    ],
  };
}

const INVOICE = (patch: Partial<Invoice>): Invoice => ({
  id: "i", client: CLIENT, contract_version: "v2", period: "2026-10", period_start: "2026-10-01", period_end: "2026-10-31", number: null,
  status: "draft", currency: "XXX", exponent: 2, subtotal_minor: 150_000, total_minor: 150_000, commission: "none", commission_notes: [],
  report: null, newer_data: false, edited_at: null, built_at: "2026-11-03T04:00:00Z", issued_on: null, due_on: null,
  payment_terms_days: null, days_overdue: 0, snapshot_sha256: null, voided_at: null, void_reason: null, void_reason_code: null,
  version: 1, credit_notes: [], lines: [], ...patch,
});
const INVOICES: Invoice[] = [
  INVOICE({ id: "i-draft" }),
  INVOICE({
    id: "i-commission", number: "INV-2026-0009", status: "issued", issued_on: "2026-11-03", total_minor: 175_050, commission: "shown",
    credit_notes: [{ id: "cn1", number: "CN-2026-0001", issued_on: "2026-11-10", amount_minor: 5_000, currency: "XXX", reason: "Made-up.", snapshot_sha256: "b".repeat(64) }],
  }),
  INVOICE({ id: "i-void", number: "INV-2026-0004", status: "void", issued_on: "2026-08-03", voided_at: "2026-08-05T09:00:00Z" }),
];
/** Without clients.business_metrics: the total and credit note that would reveal the commission come as null. */
const HIDDEN = (invoice: Invoice): Invoice => (invoice.commission === "shown"
  ? { ...invoice, commission: "hidden", subtotal_minor: null, total_minor: null, credit_notes: invoice.credit_notes.map((note) => ({ ...note, amount_minor: null })) }
  : invoice);
const PAYMENT = (patch: Partial<Payment>): Payment => ({
  id: "p", client: CLIENT, kind: "payment", purpose: "upfront", purpose_from: "row", purpose_version: 0, service: "lms", service_from: "purpose", service_version: 0, method: "bank_transfer", amount_minor: 150_000, currency: "XXX", exponent: 2,
  received_on: "2026-11-20", reference: "TRX-1", note: "", reverses: null, reversed_by: null, reason: "", duplicate_confirmed: false,
  duplicate_reason: null, recorded_by: "u9", recorded_at: "2026-11-20T10:00:00Z", ...patch,
});
const PAYMENTS = [
  PAYMENT({ id: "p-rev", kind: "reversal", received_on: "2026-11-25", reverses: "p-1", reference: null }),
  PAYMENT({ id: "p-refund", kind: "refund", amount_minor: 6_500, received_on: "2026-11-12", reference: "RF-1" }),
  PAYMENT({ id: "p-1", received_on: "2026-11-01", reversed_by: "p-rev" }),
];

const DEPLOYMENT = {
  id: "d1", job: "j1", client: "c1", client_name: "Demo Client A", client_slug: "demo-a", server: "s1", server_label: "web-1",
  release: "r2", tag: "v1.9.0", kind: "update", reconciles: null, stage: "live", state: "verified", requested_by: "op@example.test", requested_by_name: "",
  reason: "monthly update", approval_rule: "", from_version: "v1.8.0", expected_version: "v1.9.0", dry_run_at: "2026-12-01T09:55:00Z",
  dry_run_result: "dry_run_ok", confirm_until: null, confirmed_at: "2026-12-01T10:00:00Z", exit_status: 0, lost: false, result: "verified",
  running_version: "v1.9.0", refusal: "", started_at: "2026-12-01T10:01:00Z", finished_at: "2026-12-01T10:08:00Z", verify_until: null,
  settled_at: "2026-12-01T10:08:00Z", pull_access_revoked: null, backup_unverified_no_agent: false, first_gated_file: null,
  created_at: "2026-12-01T09:54:00Z",
} satisfies Deployment;
const DEPLOYMENTS: ClientDeployments = {
  results: [{ id: "j1", client: "c1", release: "r2", tag: "v1.9.0", requested_by: "op@example.test", reason: "monthly update", state: "done", created_at: DEPLOYMENT.created_at, deployments: [DEPLOYMENT] }],
  eligible_releases: [],
  server_warnings: {},
};

/** The API's answers, each deciding what to send by the reader's permissions as the server does. */
function serve(keys: string[]) {
  const has = (key: string) => keys.includes(key);
  const business = has("clients.business_metrics");
  return async (request: Request, url: URL) => {
    if (request.method !== "GET") return undefined;
    if (url.pathname === "/api/finance/contracts/") {
      const { results } = plan(business);
      const versions = [...results].reverse().map((version) => {
        const copy: Partial<PlanVersion> = { ...version };
        delete copy.contract;
        delete copy.in_force;
        return copy as Contract["versions"][number];
      });
      return Response.json({ results: [{
        id: "k1", client: CLIENT, number: "A-001", ends_on: null, end_reason: "", ended_at: null, version: 2,
        created_at: "2024-12-20T10:00:00Z", commission: business ? "shown" : "hidden", versions,
      } satisfies Contract] });
    }
    if (url.pathname === "/api/clients/c1/running/") {
      return Response.json({ results: [
        { server: { id: "s1", label: "web-1" }, release: { id: "r2", tag: "v1.9.0" }, recorded_at: "2026-12-01T10:08:00Z", attention: null },
        { server: { id: "s2", label: "web-2" }, release: null, recorded_at: null, attention: null },
      ] });
    }
    if (url.pathname === "/api/finance/clients/c1/plan/") return Response.json(plan(business));
    if (url.pathname === "/api/finance/invoices/") return Response.json({ results: business ? INVOICES : INVOICES.map(HIDDEN), more: false });
    if (url.pathname === "/api/finance/clients/c1/payments/") return Response.json({ results: PAYMENTS, more: false });
    if (url.pathname === "/api/monitoring/fleet/") {
      const rows = [
        fleetRow({ id: "s1", label: "web-1", stage: "live", status: "ready", state: "ok", version: "v1.9.0" }),
        fleetRow({ id: "s2", label: "web-2", stage: "live", status: "provisioned", state: "unknown", version: null, last_report_at: null }),
      ];
      // the server leaves the cost out without servers.costs
      const status = fleetStatus(rows);
      if (has("servers.costs")) {
        status.results = status.results.map((row, index) => ({
          ...row, monthly_cost: index ? null : { amount: "21.00", currency: "EUR", period: "month", billed: "21.00" },
        }));
      }
      return Response.json(status);
    }
    if (url.pathname === "/api/clients/c1/deployments/") return Response.json(DEPLOYMENTS);
    if (url.pathname === "/api/clients/c1/") return Response.json({ id: "c1", name: "Demo Client A" });
    return undefined;
  };
}

function open(path: string, ...keys: string[]) {
  return renderApp(`/finance/contracts/c1${path}`, meWith(...keys), serve(keys));
}

function tabNames() {
  return within(screen.getByRole("tablist", { name: "Finance sections" })).getAllByRole("tab").map((tab) => tab.textContent);
}

function rowsOf(name: string) {
  return within(screen.getByRole("table", { name })).getAllByRole("row").slice(1).map((row) => row.textContent);
}

function headersOf(name: string) {
  return within(screen.getByRole("table", { name })).getAllByRole("columnheader").map((cell) => cell.textContent);
}

const ALL = ["finance.view", "finance.record_payment", "clients.business_metrics", "servers.view", "servers.costs", "clients.view", "deploy.live"];

describe("A client's finance page: the read-only tabs (PR F7b)", () => {
  it("shows the seven tabs in the note's order to a reader of every API, and keeps the tab in the address", async () => {
    const user = userEvent.setup();
    const { router, fetch } = open("?tab=contract", ...ALL);
    await screen.findByRole("heading", { name: "Demo Client A: finance" });
    expect(tabNames()).toEqual(["Contract", "Plan", "Servers", "Releases", "Transactions", "Invoices", "Payments"]);
    for (const [tab, search] of [["Plan", "?tab=plan"], ["Servers", "?tab=servers"], ["Releases", "?tab=releases"], ["Transactions", "?tab=transactions"]]) {
      await user.click(screen.getByRole("tab", { name: tab }));
      expect(router.state.location.search).toBe(search);
    }
    // read only: no button but the tabs' own, and no write request
    expect(screen.queryByRole("button", { name: /Record|Reverse|Deploy|Issue|Void|Export|Copy|Print/ })).toBeNull();
    expect(requestsOf(fetch).filter((line) => !line.startsWith("GET"))).toEqual([]);
  });

  it("finance.view alone has no Servers or Releases tab, and never asks for them", async () => {
    const { fetch } = open("", "finance.view");
    await screen.findByRole("heading", { name: "Demo Client A: finance" });
    expect(tabNames()).toEqual(["Contract", "Plan", "Transactions", "Invoices", "Payments"]);
    expect(requestsOf(fetch).filter((line) => line.includes("/monitoring/") || line.includes("/deployments/"))).toEqual([]);
  });

  it("finance.record_payment alone has Transactions (its payments only) and Payments", async () => {
    const { fetch } = open("?tab=transactions", "finance.record_payment");
    expect(await screen.findByRole("table", { name: "Transactions" })).toBeVisible();
    expect(tabNames()).toEqual(["Transactions", "Payments"]);
    expect(rowsOf("Transactions").length).toBe(3);
    expect(requestsOf(fetch).filter((line) => line.includes("/invoices/") || line.includes("/plan/"))).toEqual([]);
  });
});

describe("The Plan tab", () => {
  it("lists the versions, the one in force first, with payment terms, currency and the commission's numbers", async () => {
    open("?tab=plan", "finance.view", "clients.business_metrics");
    const current = await screen.findByRole("region", { name: "Standard plus · contract A-001, v2" });
    expect(within(current).getByText("In force")).toBeVisible();
    expect(within(current).getByText("21 days")).toBeVisible();
    expect(within(current).getByText("XXX 1,500.00")).toBeVisible();
    expect(within(current).getByText("7.5 %")).toBeVisible();
    expect(within(current).getByText("XXX 400.00")).toBeVisible();
    const older = screen.getByRole("region", { name: "Standard · contract A-001, v1" });
    expect(within(older).getByText("14 days (the Settings' default)")).toBeVisible();
    expect(within(older).getByText("None: this version gives no commission line.")).toBeVisible();
    const order = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent).filter((text) => text?.includes("contract A-001"));
    expect(order).toEqual(["Standard plus · contract A-001, v2", "Standard · contract A-001, v1"]);
  });

  it("without clients.business_metrics shows the model and 'commission: hidden', from an answer without the numbers", async () => {
    open("?tab=plan", "finance.view");
    const current = await screen.findByRole("region", { name: "Standard plus · contract A-001, v2" });
    expect(within(current).getByText("Minimum or percent")).toBeVisible();
    expect(within(current).getByText("commission: hidden")).toBeVisible();
    expect(within(current).queryByText("7.5 %")).toBeNull();
    expect(within(current).queryByText("XXX 400.00")).toBeNull();
  });
});

describe("The Servers tab", () => {
  it("shows each server's stage, status, release, health and last report, and the monthly cost to servers.costs", async () => {
    open("?tab=servers", "finance.view", "servers.view", "servers.costs");
    expect(await screen.findByRole("table", { name: "Servers" })).toBeVisible();
    expect(headersOf("Servers")).toEqual(["Server", "Stage", "Status", "Release", "Health", "Last report", "Monthly cost"]);
    const [first, second] = rowsOf("Servers");
    expect(first).toContain("web-1");
    expect(first).toContain("Live");
    expect(first).toContain("v1.9.0");
    expect(first).toContain("EUR 21.00");
    expect(second).toContain("Not recorded");
    expect(second).toContain("never");
    expect(screen.getByRole("link", { name: "web-1" })).toHaveAttribute("href", "/fleet/servers/s1/status");
  });

  it("has no cost column without servers.costs (the API sends no cost)", async () => {
    open("?tab=servers", "finance.view", "servers.view");
    expect(await screen.findByRole("table", { name: "Servers" })).toBeVisible();
    expect(headersOf("Servers")).not.toContain("Monthly cost");
    expect(screen.queryByText(/EUR/)).toBeNull();
  });
});

describe("The Contract tab's commission terms (Supervisor, 15 Dec 21:55)", () => {
  it("shows the rates with clients.business_metrics", async () => {
    open("", "finance.view", "clients.business_metrics");
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
    expect(rowsOf("Versions of contract A-001")[0]).toContain("Minimum or percent · 7.5 %");
  });

  it("without it says 'commission: hidden' beside the model, from an answer without the numbers", async () => {
    open("", "finance.view");
    expect(await screen.findByRole("table", { name: "Versions of contract A-001" })).toBeVisible();
    expect(rowsOf("Versions of contract A-001")[0]).toContain("Minimum or percent · commission: hidden");
    expect(screen.queryByText(/7\.5 %/)).toBeNull();
    expect(screen.getByText(/its rates and amounts need clients.business_metrics/)).toBeVisible();
  });
});

describe("The Releases tab", () => {
  it("releases.view alone (with a finance reader to open the page) sees what each server runs, and nothing else", async () => {
    const { fetch } = open("?tab=releases", "finance.view", "releases.view");
    expect(await screen.findByRole("table", { name: "What each server runs" })).toBeVisible();
    expect(tabNames()).toEqual(["Contract", "Plan", "Releases", "Transactions", "Invoices", "Payments"]);
    expect(rowsOf("What each server runs")).toEqual(["web-1v1.9.01 Dec 2026", "web-2Not recorded—"]);
    expect(screen.queryByRole("link", { name: "web-1" })).toBeNull(); // the status page needs a server reader
    expect(screen.queryByRole("heading", { name: "Deployment history" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/monitoring/") || line.includes("/deployments/"))).toEqual([]);
  });

  it("shows what each server runs and the deploy history, linking to each deployment's page", async () => {
    open("?tab=releases", "finance.view", "servers.view", "clients.view", "deploy.live");
    expect(await screen.findByRole("table", { name: "What each server runs" })).toBeVisible();
    expect(rowsOf("What each server runs")[0]).toContain("v1.9.0");
    expect(screen.getByRole("link", { name: "web-1" })).toHaveAttribute("href", "/fleet/servers/s1/status");
    expect(await screen.findByRole("heading", { name: "Deployment history" })).toBeVisible();
    expect(await screen.findByRole("link", { name: "v1.9.0" })).toHaveAttribute("href", "/deployments/d1");
  });

  it("says the deploy history's columns in Arabic to a screen reader too, on the sort and move controls", async () => {
    const keys = ["finance.view", "servers.view", "clients.view", "deploy.live"];
    renderApp("/finance/contracts/c1?tab=releases", { ...meWith(...keys), language: "ar" } as ReturnType<typeof meWith>, serve(keys));
    const table = (await screen.findByRole("link", { name: "v1.9.0" })).closest("table")!;
    const labels = [...table.querySelectorAll("thead [aria-label]")].map((one) => one.getAttribute("aria-label"));
    expect(labels).toEqual(["حرّك عمود الإصدار والسيرفر", "رتّب حسب الإصدار والسيرفر", "حرّك عمود الحالة", "رتّب حسب الحالة"]);
    // how to move a column by the keyboard, and never the library's own English words
    const grip = table.querySelector("thead [aria-describedby]")!;
    expect(document.getElementById(grip.getAttribute("aria-describedby")!)).toHaveTextContent(/^دوس مسافة عشان تشيل العمود/);
  });

  it("has no deploy history without a deployments reader, and never asks for it", async () => {
    const { fetch } = open("?tab=releases", "finance.view", "servers.view");
    expect(await screen.findByRole("table", { name: "What each server runs" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Deployment history" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/deployments/"))).toEqual([]);
  });
});

describe("The Transactions tab", () => {
  it("merges issued invoices, credit notes, voids, payments, refunds and reversals, newest first, with links", async () => {
    open("?tab=transactions", "finance.view", "clients.business_metrics");
    expect(await screen.findByRole("table", { name: "Transactions" })).toBeVisible();
    expect(rowsOf("Transactions")).toEqual([
      "25 Nov 2026Reversal—XXX 1,500.00Open payment",
      "12 Nov 2026RefundRF-1XXX 65.00Open payment",
      "10 Nov 2026Credit noteCN-2026-0001 (on INV-2026-0009)XXX 50.00Open invoice",
      "3 Nov 2026Invoice issuedINV-2026-0009XXX 1,750.50Open invoice",
      "1 Nov 2026PaymentTRX-1XXX 1,500.00Open payment",
      "5 Aug 2026Invoice voidedINV-2026-0004—Open invoice",
      "3 Aug 2026Invoice issuedINV-2026-0004XXX 1,500.00Open invoice",
    ]);
    const links = screen.getAllByRole("link", { name: "Open invoice" });
    expect(links[0]).toHaveAttribute("href", "/finance/contracts/c1?tab=invoices&invoice=i-commission");
    expect(screen.getAllByRole("link", { name: "Open payment" })[0]).toHaveAttribute("href", "/finance/contracts/c1?tab=payments#payment-p-rev");
    expect(headersOf("Transactions")).toEqual(["Date", "Kind", "Reference", "Amount", "Open"]); // no running balance
  });

  it("without clients.business_metrics says 'commission: hidden' where the API sends no amount", async () => {
    open("?tab=transactions", "finance.view");
    expect(await screen.findByRole("table", { name: "Transactions" })).toBeVisible();
    const rows = rowsOf("Transactions");
    expect(rows.find((row) => row.includes("CN-2026-0001"))).toContain("commission: hidden");
    expect(rows.find((row) => row.startsWith("3 Nov 2026"))).toContain("commission: hidden");
    expect(rows.join(" ")).not.toContain("1,750.50");
    expect(rows.find((row) => row.startsWith("3 Aug 2026"))).toContain("XXX 1,500.00"); // no commission line: shown
  });
});
