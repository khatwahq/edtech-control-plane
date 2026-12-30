import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { readSources } from "@/test/files";
import { cairoToday } from "@/lib/datetime";
import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { amountDigits, dayWords, minutes, parseAmount, parseMinutes, usedPercent } from "./format";
import type { AiClient, AiRequest, AiMoneyReport, AiProviders } from "./khatwaAiApi";
import { AI_AR } from "./text";

// Made-up clients, minutes and amounts.
const MIN = 60_000;
const usd = (dollars: number) => ({ amount_micro: dollars * 1_000_000, currency: "USD", exponent: 6 });
const ref = (id: string, name: string) => ({ id, name, slug: id });
const client = (over: Partial<AiClient> = {}): AiClient => ({
  client: ref("c1", "Bluebird Tutors"), plan: { kind: "standard", price: usd(400), pool_ms: 20_000 * MIN }, status: "active",
  used_ms: 7_420 * MIN, limit_ms: 20_000 * MIN, used_bp: 3710, renews_on: "2027-01-14", pending_requests: 1, ...over,
});
const OTHER = client({ client: ref("c3", "Sample Client 03"), used_ms: 1_980 * MIN, pending_requests: 0 });
const REQUEST = { id: "r1", client: ref("c1", "Bluebird Tutors"), duration_ms: 5_000 * MIN, price: { amount_micro: 30_000_000, currency: "USD", exponent: 6 }, created_at: "2026-12-20T10:00:00Z", used_ms: 7_420 * MIN, limit_ms: 20_000 * MIN };
const PACK = { id: "p1", duration_ms: 1_000 * MIN, price: usd(30) };
const KEYS = [
  { id: "k0", label: "", prefix: "aisr_old", revoked_at: "2026-12-10T10:00:00Z", last_used_at: null, created_at: "2026-12-01T10:00:00Z" },
  { id: "k1", label: "live server", prefix: "aisr_new", revoked_at: null, last_used_at: "2026-12-20T10:00:00Z", created_at: "2026-12-09T10:00:00Z" },
];
const TOTALS = { active_clients: 2, used_ms: 9_400 * MIN, pool_ms: 40_000 * MIN, pending_requests: 1 };
const row = (revenue: number, azure: number, llm: number, server: number, margin: number) => ({
  revenue_micro: revenue * 1e6, azure_micro: azure * 1e6, llm_micro: llm * 1e6, server_micro: server * 1e6, cost_micro: (azure + llm + server) * 1e6,
  profit_micro: (revenue - azure - llm - server) * 1e6, margin_bp: margin, used_ms: 9_840 * MIN, assessments: 59_040,
});
const MONEY: AiMoneyReport = {
  enabled: true, period: { name: "this_month", from: "2026-12-01", to: "2026-12-24" }, currency: "USD", exponent: 6, costs_available: true,
  clients: [{ client: ref("c1", "Bluebird Tutors"), ...row(400, 161, 14, 12, 5325) }], totals: row(950, 214, 19, 24, 7295),
  cost_per_assessment_micro: 4353, seconds_per_assessment: 10, incomplete: [], unlinked: null, gpu: { used_ms: 9_840 * MIN, break_even_ms: 15_000 * MIN, break_even_month_ms: 15_000 * MIN, reached: false },
};
const PROVIDERS: AiProviders = {
  enabled: true, details_available: true,
  providers: [
    { id: "deepseek", role: "fallback", status: "connected", region: null, model: "deepseek-chat", prosody: false, key: { configured: false, last4: null }, budget_micro: 60e6, month_cost_micro: 4e6, month_cost_reason: null, over_budget: false, version: 1 },
    { id: "azure_speech", role: null, status: "connected", region: "southafricanorth", model: null, prosody: false, key: { configured: true, last4: "3f9a" }, budget_micro: 300e6, month_cost_micro: 214e6, month_cost_reason: null, over_budget: false, version: 2 },
    { id: "anthropic", role: "primary", status: "connected", region: null, model: "claude-haiku-5-5", prosody: false, key: { configured: true, last4: null }, budget_micro: null, month_cost_micro: null, month_cost_reason: "unsplit", over_budget: false, version: 1 },
  ],
  server: { status: "healthy", month_cost_micro: 24e6 },
};

function serve(over: Record<string, () => Response> = {}, approved: AiRequest[] = []) {
  const writes: { method: string; path: string; body: unknown }[] = [];
  const handler = async (request: Request, url: URL) => {
    const path = url.pathname.replace("/api/ai-reviewer/", "");
    if (over[path]) return over[path]();
    if (request.method !== "GET") {
      writes.push({ method: request.method, path, body: await request.json() });
      return Response.json(path.endsWith("/approve/") ? { invoice_item: "added" } : path.endsWith("/test/") ? { status: "failing", code: null } : {});
    }
    if (path === "overview/") return Response.json({ enabled: true, clients: [client(), OTHER], totals: TOTALS });
    if (path === "extra-requests/") return Response.json({ enabled: true, results: url.searchParams.get("status") === "pending" ? [REQUEST] : approved });
    if (path.endsWith("/keys/")) return Response.json({ results: KEYS });
    if (path.endsWith("/packs/")) return Response.json({ version: 4, results: [PACK, { ...PACK, id: "p2", duration_ms: 5_000 * MIN, price: usd(150) }] });
    if (path === "money/") return Response.json(MONEY);
    if (path === "providers/") return Response.json(PROVIDERS);
    if (path === "/api/clients/") return Response.json(page([{ id: "c1", name: "Bluebird Tutors" }, { id: "c9", name: "New School" }]));
    return undefined;
  };
  return { handler, writes };
}
const MANAGER = ["aireviewer.view", "aireviewer.manage", "aireviewer.costs", "clients.view"];
const rowOf = (name: string, table: string) => within(within(screen.getByRole("table", { name: table })).getByText(name).closest("[role=row]") as HTMLElement);
const CLIENTS = "Clients: subscription, pool and usage";

describe("Khatwa AI: access", () => {
  it("is refused without aireviewer.view, and asks the API nothing", async () => {
    const { fetch } = renderApp("/khatwa-ai", meWith("clients.view"), serve().handler);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("ai-reviewer"))).toEqual([]);
  });

  it("a reader sees the clients but cannot decide, add or change", async () => {
    renderApp("/khatwa-ai", meWith("aireviewer.view"), serve().handler);
    expect(await screen.findByRole("button", { name: "Approve" })).toBeDisabled();
    for (const name of ["Decline", "Add client", "Add pack"]) expect(screen.getByRole("button", { name })).toBeDisabled();
    expect((await screen.findAllByRole("button", { name: "Edit" }))[0]).toBeDisabled();
  });

  it("a reader without aireviewer.costs is not shown amounts, and they are not asked for", async () => {
    const { fetch } = renderApp("/khatwa-ai?tab=money", meWith("aireviewer.view"), serve().handler);
    expect(await screen.findByText("Amounts need the AI costs permission.")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/money/"))).toBe(false);
  });
});

describe("Khatwa AI: clients", () => {
  it("shows each client's plan, pool, usage, renewal day and status", async () => {
    renderApp("/khatwa-ai", meWith(...MANAGER), serve().handler);
    await screen.findByRole("table", { name: CLIENTS });
    const first = rowOf("Bluebird Tutors", CLIENTS);
    for (const text of ["Teacher", "$400 / mo", "20,000", "7,420", "day 14", "Request pending"]) expect(first.getByText(text)).toBeVisible();
    expect(rowOf("Sample Client 03", CLIENTS).getByText("Healthy")).toBeVisible();
    expect(screen.getByText("9,400")).toBeVisible(); // the API's total
  });

  it("shows unknown usage as a dash, never as zero, in the row and in the total", async () => {
    const over = { "overview/": () => Response.json({ enabled: true, clients: [client(), client({ client: ref("c5", "Lost Client"), used_ms: null, limit_ms: null, pending_requests: 0 })], totals: { ...TOTALS, used_ms: null, pool_ms: null } }) };
    renderApp("/khatwa-ai", meWith(...MANAGER), serve(over).handler);
    await screen.findByRole("table", { name: CLIENTS });
    expect(rowOf("Lost Client", CLIENTS).getByText("Unknown")).toBeVisible();
    expect(screen.getByText("of — in pools this month")).toBeVisible();
  });

  it("approves a request, and says what became of its price", async () => {
    const user = userEvent.setup();
    const shown = vi.spyOn(toast, "success");
    const good = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), good.handler);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(good.writes).toEqual([{ method: "POST", path: "extra-requests/r1/approve/", body: {} }]));
    await waitFor(() => expect(shown).toHaveBeenCalledWith("Request approved. The minutes are in the pool and the price is on the next invoice."));
  });

  it("shows the client, the minutes and the price before it approves, and Cancel sends nothing", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    const approve = await screen.findByRole("button", { name: "Approve" });
    expect(within(approve.closest("[role=row]") as HTMLElement).getByText("$30")).toBeVisible();
    await user.click(approve);
    const dialog = within(await screen.findByRole("dialog"));
    for (const text of ["Bluebird Tutors", "5,000", "$30"]) expect(dialog.getByText(text)).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(writes).toEqual([]);
  });

  it.each([["no price", MANAGER], ["price hidden for your role", ["aireviewer.view"]]])("says why a request shows no amount: %s", async (words, permissions) => {
    const free = () => Response.json({ enabled: true, results: [{ ...REQUEST, price: null }] });
    renderApp("/khatwa-ai", meWith(...permissions), serve({ "extra-requests/": free }).handler);
    expect((await screen.findAllByText(words, { exact: false }))[0]).toBeVisible();
  });

  it("does not promise the next invoice to a client without a contract", async () => {
    const shown = vi.spyOn(toast, "success");
    const user = userEvent.setup();
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "extra-requests/r1/approve/": () => Response.json({ invoice_item: "waiting_contract" }) }).handler);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(shown).toHaveBeenCalledWith("The minutes are in the pool. The price will be invoiced once the client has a contract."));
  });

  it("offers no second charge while a price waits for a contract, nor after finance cancelled it", async () => {
    const row = (id: string, name: string, invoice_item: AiRequest["invoice_item"]): AiRequest => ({ ...REQUEST, id, client: { id, name, slug: id }, invoice_item });
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({}, [row("r7", "Waiting School", "waiting_contract"), row("r8", "Cancelled School", "reversed")]).handler);
    expect(await screen.findByText("Approved, waiting for a contract")).toBeVisible();
    expect(screen.queryByText("Cancelled School")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add to the invoice" })).toBeNull();
  });

  it.each([
    ["added", "success", "The price is on the client's next invoice."],
    ["waiting_contract", "success", "The price will be invoiced once the client has a contract."],
    ["reversed", "error", "Finance cancelled this charge, so it is not invoiced again."],
    ["failed", "error", "The price did not reach the invoice. Try again."],
    ["something_new", "error", "We could not tell whether the price is on an invoice, so check before you bill it."],
  ] as const)("says what came of adding a missing price: %s", async (invoice_item, kind, text) => {
    const shown = vi.spyOn(toast, kind);
    const user = userEvent.setup();
    const answer = () => Response.json({ invoice_item });
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "extra-requests/r7/approve/": answer }, [{ ...REQUEST, id: "r7", invoice_item: "missing" }]).handler);
    await user.click(await screen.findByRole("button", { name: "Add to the invoice" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Add to the invoice" }));
    await waitFor(() => expect(shown).toHaveBeenCalledWith(text));
  });

  it("does not claim an invoice line while the API reports none", async () => {
    const shown = vi.spyOn(toast, "success");
    const user = userEvent.setup();
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "extra-requests/r1/approve/": () => Response.json({ invoice_item: null }) }).handler);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(shown).toHaveBeenCalledWith("The minutes are in the pool. We could not tell whether the price is on an invoice, so check before you bill it."));
  });

  it("shows a client the service gave no status for as unknown", async () => {
    const lost = client({ client: ref("c5", "Lost Client"), status: null, pending_requests: null, plan: { kind: "custom", price: null, pool_ms: null } });
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "overview/": () => Response.json({ enabled: true, clients: [lost], totals: TOTALS }) }).handler);
    await screen.findByRole("table", { name: CLIENTS });
    expect(rowOf("Lost Client", CLIENTS).getByText("Unknown")).toBeVisible();
    expect(rowOf("Lost Client", CLIENTS).getByText("—")).toBeVisible();
  });

  it("says when the minutes were added but the price missed the invoice", async () => {
    const shown = vi.spyOn(toast, "error");
    const user = userEvent.setup();
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "extra-requests/r1/approve/": () => Response.json({ invoice_item: "failed" }) }).handler);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(shown).toHaveBeenCalledWith("The minutes are in the pool, but the price did not reach the invoice. Use “Add to the invoice” in this list."));
  });

  it("offers to add the price of an approved request that is not on the invoice, and shows no other approved one", async () => {
    const user = userEvent.setup();
    const old = (id: string, name: string, invoice_item: AiRequest["invoice_item"]): AiRequest => ({ ...REQUEST, id, client: { id, name, slug: id }, invoice_item });
    const { handler, writes } = serve({}, [old("r7", "Unbilled School", "missing"), old("r8", "Billed School", "added"), old("r9", "Free School", "no_price")]);
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await user.click(await screen.findByRole("button", { name: "Add to the invoice" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("$30")).toBeVisible();
    expect(dialog.getByText(/they would pay twice/)).toBeVisible();
    expect(writes).toEqual([]);
    await user.click(dialog.getByRole("button", { name: "Add to the invoice" }));
    await waitFor(() => expect(writes).toEqual([{ method: "POST", path: "extra-requests/r7/approve/", body: {} }]));
    expect(screen.getByText("Approved, not on the invoice")).toBeVisible();
    expect(screen.queryByText("Billed School")).toBeNull();
    expect(screen.queryByText("Free School")).toBeNull();
  });

  it("reads the list again when the request was already decided", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "extra-requests/r1/reject/": () => apiError(409, "already_decided") }).handler);
    const reads = () => requestsOf(fetch).filter((line) => line.startsWith("GET /api/ai-reviewer/extra-requests/?status=pending")).length;
    await user.click(await screen.findByRole("button", { name: "Decline" }));
    await waitFor(() => expect(reads()).toBe(2));
  });

  it("sets up a client that is not there yet, then records its subscription", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await user.click(await screen.findByRole("button", { name: "Add client" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(await dialog.findByRole("combobox", { name: "Client" }));
    expect(screen.queryByRole("option", { name: "Bluebird Tutors" })).toBeNull();
    await user.click(await screen.findByRole("option", { name: "New School" }));
    await user.click(dialog.getByRole("button", { name: "Add client" }));
    await waitFor(() => expect(writes).toEqual([
      { method: "POST", path: "clients/c9/", body: { pool_minutes: 20000, cycle_day: 1 } },
      { method: "POST", path: "clients/c9/plan/", body: { kind: "standard", starts_on: cairoToday() } },
    ]));
  });

  it("says the panel is not connected instead of showing an empty list", async () => {
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "overview/": () => Response.json({ enabled: false, clients: [], totals: { active_clients: 0, used_ms: null, pool_ms: null, pending_requests: 0 } }) }).handler);
    expect(await screen.findByText("The panel is not connected to the AI service.")).toBeVisible();
  });

  it("offers Try again when the read fails", async () => {
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "overview/": () => apiError(502, "ai_reviewer_network") }).handler);
    expect(await screen.findByText("The AI service could not be reached.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

describe("Khatwa AI: editing a client", () => {
  const MONTHLY = client({ client: ref("c5", "Maple Academy"), plan: { kind: "custom", price: usd(250), pool_ms: 9_000 * MIN }, cycle_day: 31, renews_on: "2027-02-28", pending_requests: 0 });
  async function open(row: AiClient, over: Record<string, () => Response> = {}) {
    const user = userEvent.setup();
    const { handler, writes } = serve({ "overview/": () => Response.json({ enabled: true, clients: [row], totals: TOTALS }), ...over });
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await user.click(await screen.findByRole("button", { name: `Edit: ${row.client.name}` }));
    return { user, writes, dialog: within(await screen.findByRole("dialog")) };
  }
  const retype = async (user: ReturnType<typeof userEvent.setup>, box: HTMLElement, text: string) => { await user.clear(box); await user.type(box, text); };

  it("opens on what the client has, and sends the plan and the renewal day in one request", async () => {
    const { user, writes, dialog } = await open(MONTHLY);
    const [price, pool, day] = ["Price every month", "Minutes every month", "Renewal day"].map((name) => dialog.getByRole("textbox", { name }));
    expect([price, pool, day].map((box) => (box as HTMLInputElement).value)).toEqual(["250", "9,000", "31"]);
    expect(dialog.queryByRole("status")).toBeNull();
    await retype(user, price!, "300.50");
    await retype(user, day!, "14");
    expect(dialog.getByRole("status")).toHaveTextContent("the used minutes go back to 0");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes).toEqual([
      { method: "POST", path: "clients/c5/plan/", body: { kind: "custom", starts_on: cairoToday(), minutes: 9000, price_micro: 300_500_000, cycle_day: 14 } },
    ]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps a day after the 28th that nobody touched, and does not send it", async () => {
    const { user, writes, dialog } = await open(MONTHLY);
    await retype(user, dialog.getByRole("textbox", { name: "Minutes every month" }), "12000");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes.map((write) => write.body)).toEqual([{ kind: "custom", starts_on: cairoToday(), minutes: 12000, price_micro: 250_000_000 }]));
  });

  it("changes the renewal day alone without recording a new plan", async () => {
    const { user, writes, dialog } = await open(MONTHLY);
    await retype(user, dialog.getByRole("textbox", { name: "Renewal day" }), "3");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes).toEqual([{ method: "PATCH", path: "clients/c5/", body: { cycle_day: 3 } }]));
  });

  it("sends nothing when nothing changed or a value is wrong", async () => {
    const { user, writes, dialog } = await open(MONTHLY);
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByRole("alert")).toHaveTextContent("Nothing was changed.");
    await retype(user, dialog.getByRole("textbox", { name: "Renewal day" }), "30");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(dialog.getByRole("alert")).toHaveTextContent("From 1 to 28.");
    expect(writes).toEqual([]);
  });

  it("stays open with the reason when the change is refused", async () => {
    const { user, dialog } = await open(MONTHLY, { "clients/c5/plan/": () => apiError(502, "ai_reviewer_network") });
    await retype(user, dialog.getByRole("textbox", { name: "Minutes every month" }), "100");
    await user.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("The AI service could not be reached.");
  });
});

describe("Khatwa AI: the client platforms' keys", () => {
  const KEEPER = [...MANAGER, "aireviewer.keys"];
  const TABLE = "Client platform keys";

  it("lists the first characters of each key, the working one first", async () => {
    renderApp("/khatwa-ai", meWith(...KEEPER), serve().handler);
    const rows = within(await screen.findByRole("table", { name: TABLE })).getAllByRole("row").slice(1);
    expect(rows.map((item) => item.textContent)).toEqual(["aisr_new…live server9 Dec20 DecWorkingRevoke", "aisr_old…—1 DecNeverRevoked"]);
  });

  it("shows a new key once, holds the dialog open until it is confirmed, then forgets the key", async () => {
    const user = userEvent.setup();
    const whole = "sample value shown once"; // not the shape of a key
    renderApp("/khatwa-ai", meWith(...KEEPER), async (request, url) => (request.method === "POST"
      ? Response.json({ ...KEYS[1], id: "k2", key: whole }, { status: 201 }) : serve().handler(request, url)));
    await user.click(await screen.findByRole("button", { name: "New key" }));
    await user.click(await screen.findByRole("button", { name: "Make the key" }));
    expect(await screen.findByText(whole)).toBeVisible();
    await user.keyboard("{Escape}");
    expect(screen.getByText(whole)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "I have put it on the server" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: "New key" }));
    expect(await screen.findByRole("button", { name: "Make the key" })).toBeVisible();
    expect(screen.queryByText(whole)).toBeNull();
  });

  it("warns about the only working key, and revokes it only after a confirmation", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...KEEPER), handler);
    await user.click(await screen.findByRole("button", { name: "Revoke" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("This is the only working key of Bluebird Tutors.");
    expect(writes).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Revoke key" }));
    await waitFor(() => expect(writes).toEqual([{ method: "POST", path: "clients/c1/keys/k1/revoke/", body: {} }]));
  });

  it("lets nobody without aireviewer.keys make or revoke one", async () => {
    renderApp("/khatwa-ai", meWith(...MANAGER), serve().handler);
    expect(await screen.findByRole("button", { name: "Revoke" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "New key" })).toBeDisabled();
  });
});

const LIST = [{ id: "p1", minutes: 1000, price_micro: 30_000_000 }, { id: "p2", minutes: 5000, price_micro: 150_000_000 }];

describe("Khatwa AI: packs", () => {
  it("changes one pack and sends the others back as they are", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await user.click((await screen.findAllByRole("button", { name: "Edit" }))[0]!);
    const price = screen.getByRole("textbox", { name: "Price in USD" });
    await user.clear(price);
    await user.type(price, "35");
    await user.click(screen.getByRole("button", { name: "Save pack" }));
    await waitFor(() => expect(writes).toEqual([{ method: "PUT", path: "clients/c1/packs/", body: { version: 4, packs: [{ ...LIST[0], price_micro: 35_000_000 }, LIST[1]] } }]));
  });

  it("does not let the list be changed while a price is hidden, since saving would lose it", async () => {
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "clients/c1/packs/": () => Response.json({ version: 4, results: [{ ...PACK, price: null }] }) }).handler);
    expect(await screen.findByRole("button", { name: "Edit" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add pack" })).toBeDisabled();
  });

  it("adds a pack in whole minutes and exact millionths, after checking both", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await screen.findAllByRole("button", { name: "Edit" });
    await user.click(screen.getByRole("button", { name: "Add pack" }));
    await user.type(screen.getByRole("textbox", { name: "Minutes" }), "2,500");
    await user.click(screen.getByRole("button", { name: "Save pack" }));
    expect(await screen.findByText("Write a price, like 30 or 30.50.")).toBeVisible();
    expect(writes).toEqual([]);
    await user.type(screen.getByRole("textbox", { name: "Price in USD" }), "75.10");
    await user.click(screen.getByRole("button", { name: "Save pack" }));
    await waitFor(() => expect(writes).toEqual([{ method: "PUT", path: "clients/c1/packs/", body: { version: 4, packs: [...LIST, { minutes: 2500, price_micro: 75_100_000 }] } }]));
  });

  it("removes a pack only after a confirmation, by saving the list without it", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    await user.click((await screen.findAllByRole("button", { name: "Remove" }))[0]!);
    expect(writes).toEqual([]);
    await user.click(await screen.findByRole("button", { name: "Remove pack" }));
    await waitFor(() => expect(writes).toEqual([{ method: "PUT", path: "clients/c1/packs/", body: { version: 4, packs: [LIST[1]] } }]));
  });
});

describe("Khatwa AI: money", () => {
  it("asks for this month, shows the API's own totals, and follows the period in the URL", async () => {
    const { fetch } = renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve().handler);
    expect((await screen.findAllByText("$950")).length).toBe(2);
    expect(screen.getAllByText("$257").length).toBe(1);
    expect(screen.getByText("$0.0044")).toBeVisible();
    expect(screen.getByText("Below break-even")).toBeVisible();
    expect(screen.getByText("$257 of cost over 59,040 assessments (9,840 min at about 10 s each).")).toBeVisible();
    expect(requestsOf(fetch)).toContain("GET /api/ai-reviewer/money/?period=this_month");
  });

  it("takes the teachers' recordings off the average's sentence, as the API does, and names them", async () => {
    const report = { ...MONEY, teacher_recordings: { count: 7, used_ms: 840 * 60_000, cost_micro: 28_000_000 } };
    renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve({ "money/": () => Response.json(report) }).handler);
    expect(await screen.findByText("$229 of cost over 59,040 assessments (9,000 min at about 10 s each).")).toBeVisible();
    expect(screen.getByText("Not in this average: 7 recordings by teachers, 840 min, $28.")).toBeVisible();
    expect(screen.getAllByText("$257").length).toBe(1); // the total still has them
  });

  it("says nothing about recordings while there are none", async () => {
    renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve({ "money/": () => Response.json({ ...MONEY, teacher_recordings: { count: 0, used_ms: 0, cost_micro: 0 } }) }).handler);
    expect(await screen.findByText(/^\$257 of cost over/)).toBeVisible();
    expect(screen.queryByText(/Not in this average/)).toBeNull();
  });

  it("shows unknown costs as dashes, with the reason, while the AI service reports none", async () => {
    const none = { azure_micro: null, llm_micro: null, server_micro: null, cost_micro: null, profit_micro: null, margin_bp: null };
    const report = { ...MONEY, costs_available: false, cost_per_assessment_micro: null, clients: [{ ...MONEY.clients[0], ...none }], totals: { ...MONEY.totals, ...none } };
    renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve({ "money/": () => Response.json(report) }).handler);
    expect(await screen.findByText(/does not report costs yet/)).toBeVisible();
    expect(screen.queryByText("$0")).toBeNull();
    expect(screen.getAllByText("—").length).toBeGreaterThan(10);
  });

  it("shows a dash only in the split columns when just the total cost is known", async () => {
    const report = { ...MONEY, clients: [{ ...MONEY.clients[0], azure_micro: null, llm_micro: null }] };
    renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve({ "money/": () => Response.json(report) }).handler);
    const table = "Cost vs revenue, per client";
    await screen.findByRole("table", { name: table });
    const cells = rowOf("Bluebird Tutors", table).getAllByRole("cell").map((cell) => cell.textContent);
    expect(cells).toEqual(["Bluebird Tutors", "$400", "—", "—", "$12", "$213", "53%"]);
  });

  it("says why the totals are incomplete, and shows the usage linked to no client", async () => {
    const report: AiMoneyReport = { ...MONEY, incomplete: ["no_plan", "unlinked_usage"], unlinked: { ...MONEY.clients[0]!, revenue_micro: null, profit_micro: null, margin_bp: null }, totals: { ...MONEY.totals, profit_micro: null, margin_bp: null } };
    renderApp("/khatwa-ai?tab=money", meWith(...MANAGER), serve({ "money/": () => Response.json(report) }).handler);
    expect(await screen.findByText(/^A client that used minutes has no subscription recorded.*not linked to a client here\.$/)).toBeVisible();
    expect(screen.getByText("Not linked to a client")).toBeVisible();
    expect((screen.getByText("Total").closest("[role=row]") as HTMLElement).textContent).toMatch(/——$/);
  });

  it("shows the monthly break-even, and compares with the one scaled to the period", async () => {
    const report: AiMoneyReport = { ...MONEY, gpu: { used_ms: 1_750 * MIN, break_even_ms: 3_500 * MIN, break_even_month_ms: 15_000 * MIN, reached: false } };
    renderApp("/khatwa-ai?tab=money&period=7d", meWith(...MANAGER), serve({ "money/": () => Response.json(report) }).handler);
    expect(await screen.findByText("min in this period; break-even is about 15,000 min a month")).toBeVisible();
    expect(screen.getByRole("progressbar", { name: "GPU readiness" })).toHaveAttribute("aria-valuenow", "50");
  });

  it("sends the period a shared link holds", async () => {
    const { fetch } = renderApp("/khatwa-ai?tab=money&period=lifetime", meWith(...MANAGER), serve().handler);
    await screen.findAllByText("$950");
    expect(requestsOf(fetch)).toContain("GET /api/ai-reviewer/money/?period=lifetime");
  });
});

describe("Khatwa AI: providers", () => {
  it("lists Azure, then Claude as primary and DeepSeek as fallback, with no way to type a key", async () => {
    renderApp("/khatwa-ai?tab=providers", meWith(...MANAGER), serve().handler);
    const azure = within(await screen.findByRole("region", { name: "Azure Speech" }));
    expect(azure.getByText("South Africa North")).toBeVisible();
    expect(azure.getByText("Speech to Text")).toBeVisible(); // no prosody
    const claude = within(screen.getByRole("region", { name: "Claude (Anthropic)" }));
    expect(claude.getByText("Haiku 5.5")).toBeVisible();
    expect(claude.getByText("Primary")).toBeVisible();
    const deepseek = within(screen.getByRole("region", { name: "DeepSeek" }));
    expect(deepseek.getByText("Fallback")).toBeVisible();
    expect(deepseek.getByText("Not set on the AI server")).toBeVisible();
    // the only field of a card is its budget
    expect(screen.getAllByRole("textbox").map((field) => (field as HTMLInputElement).labels?.[0]?.textContent)).toEqual(Array(3).fill("Monthly budget alert"));
    expect(screen.queryByRole("button", { name: /key/i })).toBeNull();
  });

  it("saves a budget with the version it was read at", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve();
    renderApp("/khatwa-ai?tab=providers", meWith(...MANAGER), handler);
    const azure = within(await screen.findByRole("region", { name: "Azure Speech" }));
    const field = azure.getByRole("textbox", { name: "Monthly budget alert" });
    await user.clear(field);
    await user.type(field, "250");
    await user.click(azure.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes).toEqual([{ method: "PATCH", path: "providers/azure_speech/", body: { budget_micro: 250_000_000, version: 2 } }]));
  });

  it("shows the month's cost, why it is missing, and a budget passed by the known part alone", async () => {
    const providers = PROVIDERS.providers.map((row) => (row.id === "anthropic" ? { ...row, role: null, over_budget: true } : row));
    renderApp("/khatwa-ai?tab=providers", meWith(...MANAGER), serve({ "providers/": () => Response.json({ ...PROVIDERS, providers }) }).handler);
    expect(await screen.findByText("(some attempts have no split by provider)")).toBeVisible();
    expect(screen.getByText("$214")).toBeVisible();
    expect(screen.getAllByText("Over budget")).toHaveLength(1);
    expect(screen.queryByText("Primary")).toBeNull(); // the service did not say: no role is claimed
    expect(screen.getAllByText("Fallback")).toHaveLength(1);
  });

  it("hides the budget from a reader without aireviewer.costs", async () => {
    renderApp("/khatwa-ai?tab=providers", meWith("aireviewer.view"), serve().handler);
    expect(await screen.findAllByText("Hidden for your role")).toHaveLength(3);
    expect(screen.queryByRole("textbox")).toBeNull();
  });
});

describe("Khatwa AI: a provider that is off", () => {
  it("is marked as not in use and does not count against the providers' health", async () => {
    const providers = PROVIDERS.providers.map((row) => (row.id === "deepseek" ? { ...row, role: "off", status: "not_configured" } : row));
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ "providers/": () => Response.json({ ...PROVIDERS, providers }) }).handler);
    expect((await screen.findAllByText("Healthy")).length).toBe(2); // the strip and one client
    await userEvent.setup().click(screen.getByRole("tab", { name: "Providers" }));
    expect(within(await screen.findByRole("region", { name: "DeepSeek" })).getByText("Not in use")).toBeVisible();
  });
});

describe("Khatwa AI: numbers and words", () => {
  it("formats and reads amounts and minutes without a float", () => {
    expect([amountDigits(400e6), amountDigits(12_345_678), amountDigits(-2_500_000), amountDigits(4353, 4), amountDigits(1_234_000_000)]).toEqual(["400", "12.35", "−2.50", "0.0044", "1,234"]);
    expect([parseAmount("0.29"), parseAmount("75"), parseAmount("1.234"), parseAmount("-3"), parseAmount("")]).toEqual([290_000, 75_000_000, null, null, null]);
    expect([parseMinutes("2,500"), parseMinutes("0"), parseMinutes("1.5")]).toEqual([2500, null, null]);
    // a comma typed as a decimal point is refused, never dropped
    expect([parseAmount("30,50"), parseAmount("0,29"), parseMinutes("2,5"), parseAmount("1,250.50")]).toEqual([null, null, null, 1_250_500_000]);
    expect([minutes(119_999), usedPercent(1, 0), usedPercent(null, 5), usedPercent(37, 100)]).toEqual(["1", null, null, 37]);
    expect([dayWords("20 Dec", "ar"), dayWords("20 Dec", "en"), dayWords("—", "ar")]).toEqual(["20 ديسمبر", "20 Dec", "—"]);
  });

  it("has Arabic for every fixed text the screens pass to tx", () => {
    const texts = readSources([".tsx"]).filter(([file]) => /features\/khatwa-ai\/(?!.*\.test)/.test(file))
      .flatMap(([, source]) => [...source.matchAll(/(?:tx\(|label: |text: |setProblem\(|return )"([^"]+)"/g)].map((match) => match[1]!));
    expect(texts.length).toBeGreaterThan(60);
    expect(texts.filter((text) => !(text in AI_AR))).toEqual([]);
  });
});

describe("Khatwa AI: prosody", () => {
  const overview = (...clients: AiClient[]) => ({ "overview/": () => Response.json({ enabled: true, clients, totals: TOTALS }) });
  const azure = { "providers/": () => Response.json({ ...PROVIDERS, providers: PROVIDERS.providers.map((row) => (row.id === "azure_speech" ? { ...row, prosody_extra_micro_per_hour: 300_000, prosody_locales: ["en-US"] } : row)) }) };
  const NAME = "Pronunciation + rhythm and intonation (Prosody): Bluebird Tutors";

  it("switches it for one client and sends nothing else, with its cost and its limits beside it", async () => {
    const user = userEvent.setup();
    const { handler, writes } = serve({ ...overview(client({ prosody_enabled: false })), ...azure });
    renderApp("/khatwa-ai", meWith(...MANAGER), handler);
    const toggle = await screen.findByRole("switch", { name: NAME });
    expect(await screen.findByText(/not comparable.*It adds \$0\.30 to our cost for each hour of audio\. Azure scores it only for: American English\./)).toBeVisible();
    await user.click(toggle);
    await waitFor(() => expect(writes).toEqual([{ method: "PATCH", path: "clients/c1/", body: { prosody_enabled: true } }]));
  });

  it("is off limits on an older AI server and for a reader", async () => {
    renderApp("/khatwa-ai", meWith("aireviewer.view"), serve({ ...overview(client({ prosody_enabled: null }), { ...OTHER, prosody_enabled: true }), ...azure }).handler);
    expect(await screen.findByRole("switch", { name: NAME })).toBeDisabled();
    expect(screen.getByText("Not on this AI server yet")).toBeVisible();
    expect(screen.getByRole("switch", { name: /Sample Client 03/ })).toBeDisabled();
    expect(screen.getByRole("switch", { name: /Sample Client 03/ })).toBeChecked();
  });

  it("says that nothing was changed when the AI server does not have it", async () => {
    const user = userEvent.setup();
    const error = vi.spyOn(toast, "error");
    renderApp("/khatwa-ai", meWith(...MANAGER), serve({ ...overview(client({ prosody_enabled: false })), "clients/c1/": () => apiError(409, "prosody_not_supported") }).handler);
    await user.click(await screen.findByRole("switch", { name: NAME }));
    await waitFor(() => expect(error).toHaveBeenCalledWith("The AI server does not have prosody yet, so nothing was changed. Update it first."));
    expect(screen.getByRole("switch", { name: NAME })).not.toBeChecked();
  });
});

// ---- the providers' balances (GET ai-reviewer/wallets/) ----
const WALLET = {
  id: "anthropic", prepaid: true, spend_today_micro: 1_350_000, spend_month_micro: 31_600_000, remaining_micro: 18_420_000, reason: null, average_day_micro: 1_400_000, days_left: 13, days_left_reason: null, level: "ok",
  last_topup: { id: "t1", version: 2, recorded_at: "2026-12-18T10:00:00Z", recorded_by_name: "Moataz", credit_micro: 25_000_000, paid_on: "2026-12-18", expense: { id: "e1", number: 41 } }, last_reconcile: null,
  vendor: "v1", provider_balance_micro: null, provider_balance_read_at: null, version: 3,
};
const walletsOf = (over: object = {}, top: object = {}) => ({ enabled: true, as_of: "2026-12-25T09:40:00Z", stale: false, stale_reason: null, providers: [{ id: "azure_speech", prepaid: false, spend_today_micro: 6_200_000, spend_month_micro: 210_000_000 }, { ...WALLET, ...over }], ...top });
const VENDORS = [{ id: "v1", name: "Anthropic", paid_from: "Visa 4417", active: true }, { id: "v2", name: "Other", paid_from: "", active: true }];
const CASH = { converted: { currency: "EGP", total: { rates_missing: false, services: { khatwa_ai: { revenue_minor: 2_000_000, expenses_minor: 612_500, profit_minor: 1_387_500 } } } } };
const BUYER = [...MANAGER, "finance.expenses.manage"];

function walletApp(keys: string[], answer: object, refuse?: (path: string, body: Record<string, unknown>) => Response | undefined, vendors: () => unknown[] = () => VENDORS) {
  const base = serve({ "wallets/": () => Response.json(answer), "/api/finance/vendors/": () => Response.json({ results: vendors() }), "/api/finance/profit-and-loss/": () => Response.json(CASH), "/api/finance/fx-rates/": () => Response.json({ results: [], more: false }) });
  const sent: { path: string; body: Record<string, unknown> }[] = [];
  const app = renderApp("/khatwa-ai?tab=providers", meWith(...keys), async (request, url) => {
    if (request.method === "POST" && url.pathname.includes("/wallets/")) {
      const body = (await request.json()) as Record<string, unknown>;
      sent.push({ path: url.pathname, body });
      return refuse?.(url.pathname, body) ?? Response.json({ ...WALLET.last_topup, balance_micro: 12_400_000, expected_micro: 18_420_000, difference_micro: -6_020_000 }, { status: 201 });
    }
    return base.handler(request, url);
  });
  return { ...app, sent };
}
const azureTier = (over: object, setting = "auto") => { const answer = walletsOf(); Object.assign(answer.providers[0]!, { azure_tier: { tier: "F0", setting, free: { used_ms: 96 * MIN, guard_ms: 280 * MIN, cap_ms: 300 * MIN, used_percent: 34, near: false, waiting: false, throttled_24h: 0, ...over } } }); return answer; };
const card = async (name: string) => within(await screen.findByRole("region", { name }));

describe("Khatwa AI: the providers' balances", () => {
  it("shows what is left, how long it lasts and the last top-up; a postpaid provider has spend only", async () => {
    walletApp(BUYER, walletsOf());
    const claude = await card("Claude (Anthropic)");
    expect(await claude.findByText("$18.42")).toBeVisible();
    expect(claude.getByText("Lasts about 13 days at this week's spend.")).toBeVisible();
    for (const words of ["Enough for now", "$1.35", "$31.60", "$25", "18 Dec"]) expect(claude.getByText(words)).toBeVisible();
    // the strip at the top says it too, before any card
    expect(screen.getByText("Claude (Anthropic): left").nextElementSibling).toHaveTextContent("$18.42");
    expect(screen.getByText("about 13 days")).toBeVisible();
    const azure = await card("Azure Speech");
    expect(azure.getByText("$6.20")).toBeVisible();
    expect(azure.queryByRole("button", { name: "Record a top-up" })).not.toBeInTheDocument();
  });

  it("an unknown balance is a dash with its reason, never zero", async () => {
    walletApp(BUYER, walletsOf({ remaining_micro: null, reason: "reconcile_first", days_left: null, level: null }));
    const claude = await card("Claude (Anthropic)");
    expect(await claude.findByText(/More was spent than the top-ups recorded here/)).toBeVisible();
    expect(claude.queryByText("$0")).not.toBeInTheDocument();
    expect(claude.queryByText(/Lasts about/)).not.toBeInTheDocument();
  });

  it("says when the figures are old, and when nothing is left", async () => {
    walletApp(BUYER, walletsOf({ remaining_micro: -200_000, days_left: 0, level: "urgent" }, { stale: true }));
    const claude = await card("Claude (Anthropic)");
    expect(await claude.findByText("Top up now")).toBeVisible();
    expect(claude.getByText("Nothing is left by our count.")).toBeVisible();
    expect(claude.getByText("The AI service does not answer now. These figures are from 25 Dec, 11:40.")).toBeVisible();
  });

  it("records a top-up with its vendor, rate and version", async () => {
    const user = userEvent.setup();
    const { sent } = walletApp(BUYER, walletsOf());
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    await user.type(await box.findByLabelText("Amount paid"), "1,025.50");
    await user.type(box.getByLabelText("Pounds for one dollar"), "48.5");
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ path: "/api/ai-reviewer/wallets/anthropic/topups/", body: { version: 3, paid_on: cairoToday(), vendor: "v1", amount_minor: 102_550, currency: "USD", credit_micro: 1_025_500_000, fx_rate: "48.5", fx_currency: "EGP", paid_from: "Visa 4417" } });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("a top-up links to the vendors and to the currencies it offers, for whoever may open them", async () => {
    walletApp([...BUYER, "servers.manage"], walletsOf());
    await userEvent.setup().click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    expect(await box.findByRole("link", { name: "Manage this list: Currencies" })).toHaveAttribute("href", "/catalogs?list=currencies");
    expect(box.getByRole("link", { name: "Manage this list: Vendors" })).toBeVisible();
  });

  it("with no vendor yet, links to the vendors, and offers the one added there", async () => {
    const user = userEvent.setup();
    let vendors: unknown[] = [];
    walletApp(BUYER, walletsOf(), undefined, () => vendors);
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    expect(await box.findByText(/Add this provider in Finance, Vendors first/)).toBeVisible();
    const link = box.getByRole("link", { name: "Manage this list: Vendors" });
    expect(link).toHaveAttribute("href", "/finance/vendors");
    expect(link).toHaveAttribute("target", "_blank");
    link.addEventListener("click", (event) => event.preventDefault()); // jsdom opens no tab
    fireEvent.click(link);
    vendors = [{ id: "v9", name: "Just added", paid_from: "" }];
    fireEvent.focus(window);
    expect(await box.findByLabelText("Amount paid")).toBeVisible();
  });

  it("a dollar payment can add less than was paid, when a tax or a fee was taken", async () => {
    const user = userEvent.setup();
    const { sent } = walletApp(BUYER, walletsOf());
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    await user.type(await box.findByLabelText("Amount paid"), "28.50");
    const added = box.getByLabelText("Dollars the provider added");
    expect(added).toHaveValue("28.50");
    await user.clear(added);
    await user.type(added, "25");
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await waitFor(() => expect(sent[0]?.body).toMatchObject({ amount_minor: 2_850, currency: "USD", credit_micro: 25_000_000 }));
  });

  it("shows Azure's free minutes against the limit the service stops at, and what comes after them", async () => {
    walletApp(BUYER, azureTier({}));
    const azure = await card("Azure Speech");
    expect(await azure.findByText("96 of 280 min")).toBeVisible();
    expect(azure.getByText(/After them, the paid tier is used\. Azure gives 300;/)).toBeVisible();
    expect(azure.queryByText("Almost used up")).not.toBeInTheDocument();
  });

  it("says that recordings wait once the free minutes are used up", async () => {
    walletApp(BUYER, azureTier({ used_ms: 281 * MIN, used_percent: 100, near: true, waiting: true, throttled_24h: 6 }, "F0"));
    const azure = await card("Azure Speech");
    expect(await azure.findByText("Recordings are waiting")).toBeVisible();
    expect(azure.getByText(/recordings wait for the next month's free minutes/)).toBeVisible();
    expect(azure.getByText(/too many requests.*Times: 6\./)).toBeVisible();
  });

  it("the strip's button opens the top-up of that very provider", async () => {
    const user = userEvent.setup();
    const { sent } = walletApp(BUYER, walletsOf());
    await user.click(await screen.findByRole("button", { name: "Record a top-up · Claude (Anthropic)" }));
    const box = within(await screen.findByRole("dialog", { name: "Record a top-up · Claude (Anthropic)" }));
    await user.type(await box.findByLabelText("Amount paid"), "25");
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await waitFor(() => expect(sent[0]?.path).toBe("/api/ai-reviewer/wallets/anthropic/topups/"));
  });

  it("shows the order of the text providers, which cannot be changed yet", async () => {
    walletApp(BUYER, walletsOf());
    const order = await card("Primary provider");
    expect(order.getAllByRole("listitem").map((row) => row.textContent)).toEqual(["1Claude (Anthropic)Primary", "2DeepSeekFallback", "3Ready-made textWhen both fail"]);
    expect(order.getByRole("button", { name: "Change" })).toBeDisabled();
  });

  it("says when Azure's free key does not work", async () => {
    walletApp(BUYER, azureTier({ error_code: "unauthorized" }));
    expect(await (await card("Azure Speech")).findByText("Azure's free key does not work, so everything goes to the paid tier.")).toBeVisible();
  });

  it("says how many recordings wait for Azure, also without a free tier", async () => {
    const answer = walletsOf();
    Object.assign(answer.providers[0]!, { azure_tier: { tier: "S0", setting: "S0", waiting_count: 4, waiting_since: "2026-12-25T08:10:00Z", free: null } });
    walletApp(BUYER, answer);
    expect(await (await card("Azure Speech")).findByText(/^Recordings waiting for Azure: 4\. The oldest has waited since /)).toBeVisible();
    expect(screen.getByText("recordings waiting: 4")).toBeVisible();
  });

  it("shows a fourth provider once the service names it", async () => {
    const answer = walletsOf();
    const claude = answer.providers.find((row) => row.id === "anthropic")!;
    walletApp(BUYER, { ...answer, providers: [...answer.providers, { ...claude, id: "openai" }] });
    expect(await screen.findByRole("button", { name: "Record a top-up · OpenAI" })).toBeVisible();
  });

  it("a payment in pounds needs the dollars that were credited", async () => {
    const user = userEvent.setup();
    const { sent } = walletApp(BUYER, walletsOf());
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    await chooseOption(user, await box.findByRole("combobox", { name: "Currency" }), "EGP");
    await user.type(box.getByLabelText("Amount paid"), "1200");
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    expect(await box.findByRole("alert")).toHaveTextContent("Write how many dollars the provider added.");
    expect(sent).toEqual([]);
    await user.type(box.getByLabelText("Dollars the provider added"), "24");
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await waitFor(() => expect(sent[0]?.body).toMatchObject({ amount_minor: 120_000, currency: "EGP", credit_micro: 24_000_000 }));
    expect(sent[0]!.body).not.toHaveProperty("fx_rate");
  });

  describe.each(["en", "ar"] as const)("a top-up's currency (%s)", (language) => {
    const say = (text: string) => (language === "ar" ? AI_AR[text]! : text);
    const row = (name: string, is_active = true) => ({ id: name, name, order: 1, is_active, is_default: name === "EGP", version: 1 });
    async function open(currencies: () => Response, refuse?: string, vendors = Response.json({ results: VENDORS }), sent: Record<string, unknown>[] = []) {
      const user = userEvent.setup();
      const base = serve({ "wallets/": () => Response.json(walletsOf()), "/api/finance/vendors/": () => vendors.clone(), "/api/finance/profit-and-loss/": () => Response.json(CASH), "/api/finance/fx-rates/": () => Response.json({ results: [] }) });
      renderApp("/khatwa-ai?tab=providers", { ...meWith(...BUYER), language }, async (request, url) => {
        if (url.pathname === "/api/catalogs/currencies/") return currencies();
        if (request.method === "POST" && url.pathname.includes("/wallets/")) sent.push((await request.clone().json()) as Record<string, unknown>);
        if (refuse && request.method === "POST" && url.pathname.includes("/wallets/")) return apiError(400, "currency_not_listed", { fields: { [refuse]: ["Choose a currency from the list in Settings, Catalogs."] } });
        return base.handler(request, url);
      });
      await user.click((await screen.findAllByRole("button", { name: new RegExp(`^${say("Record a top-up")}`) }))[0]!);
      const box = within(await screen.findByRole("dialog"));
      return { user, box, field: await box.findByRole("combobox", { name: say("Currency") }) };
    }

    it("is picked from the list, on dollars, and never a hidden one", async () => {
      const { user, field } = await open(() => Response.json({ results: [row("EGP"), row("USD"), row("SAR"), row("GBP", false)] }));
      await waitFor(() => expect(field).toHaveTextContent("USD"));
      await user.click(field);
      expect((await screen.findAllByRole("option")).map((option) => /[A-Z]{3}/.exec(option.textContent!)![0])).toEqual(["EGP", "USD", "SAR"]);
    });

    it("starts on none when the list hides dollars, and asks for one", async () => {
      const { user, box, field } = await open(() => Response.json({ results: [row("EGP"), row("USD", false)] }));
      await user.type(box.getByLabelText(say("Amount paid")), "25");
      expect(field).toHaveTextContent(say("Choose"));
      expect(await box.findByRole("alert")).toHaveTextContent(say("Choose the currency of the amount you typed."));
      expect(box.getByRole("button", { name: say("Record a top-up") })).toBeDisabled();
    });

    it("keeps dollars for a vendor already billed in them, though the list hides them", async () => {
      const billed = Response.json({ results: [{ ...VENDORS[0], billed_in: ["USD"] }] });
      const { field } = await open(() => Response.json({ results: [row("EGP"), row("USD", false)] }), undefined, billed);
      await waitFor(() => expect(field).toHaveTextContent("USD"));
      expect(field).toHaveTextContent(language === "ar" ? "مخفية" : "Hidden");
    });

    describe("a typed amount keeps its currency", () => {
      const LIST = [row("EGP"), row("USD"), row("GBP", false)];
      const HELD = [{ ...VENDORS[0], billed_in: ["GBP"] }, { ...VENDORS[1], billed_in: [], currency: "" }, { ...VENDORS[1], id: "v3", name: "Pound biller", billed_in: ["EGP"], currency: "EGP" }, { ...VENDORS[1], id: "v4", name: "Pound sterling", billed_in: [], currency: "GBP" }];
      const RATE = (code: string) => (code === "USD" ? say("Pounds for one dollar") : say("Exchange rate ({currency} to EGP)").replace("{currency}", code));
      async function start() {
        const sent: Record<string, unknown>[] = [];
        const { user, box, field } = await open(() => Response.json({ results: LIST }), undefined, Response.json({ results: HELD }), sent);
        await waitFor(() => expect(field).toHaveTextContent("USD"));
        const choose = async (label: string, name: RegExp) => { await user.click(box.getByRole("combobox", { name: say(label) })); await user.click(await screen.findByRole("option", { name })); };
        return { user, box, field, sent, choose, amount: box.getByLabelText(say("Amount paid")), save: box.getByRole("button", { name: say("Record a top-up") }) };
      }

      it.each(["vendor first", "amount first"])("asks when the next vendor was never billed in it: %s", async (order) => {
        const { user, box, field, sent, choose, amount, save } = await start();
        if (order === "amount first") await user.type(amount, "100");
        await choose("Vendor", /Anthropic/);
        await choose("Currency", /GBP/);
        if (order === "vendor first") await user.type(amount, "100");
        await user.type(box.getByLabelText(RATE("GBP")), "65");
        await user.type(box.getByLabelText(say("Dollars the provider added")), "130");
        await choose("Vendor", /Other/);
        expect(await box.findByText(say("Choose the currency of the amount you typed."))).toBeVisible();
        expect(amount).toHaveValue("100");
        expect(field).toHaveTextContent(say("Choose"));
        expect(save).toBeDisabled();
        await choose("Currency", /USD/);
        expect(box.getByLabelText(RATE("USD"))).toHaveValue("");
        await user.click(save);
        await waitFor(() => expect(sent).toHaveLength(1));
        expect(sent[0]).toMatchObject({ vendor: "v2", amount_minor: 10_000, currency: "USD", credit_micro: 130_000_000 });
        expect(sent[0]).not.toHaveProperty("fx_rate");
      });

      it("says what the vendor usually bills in, while the typed amount is in another currency", async () => {
        const { user, box, field, sent, choose, amount, save } = await start();
        const line = () => box.queryByText(language === "ar" ? /^المورّد ده بيحاسب عادةً بـ .*جنيه مصري.*EGP/ : "This vendor usually bills in EGP.");
        await choose("Vendor", /Pound biller/);
        expect(line()).toBeNull(); // no amount yet
        await user.type(amount, "100");
        expect(line()).toBeVisible();
        expect(field).toHaveTextContent("USD");
        await choose("Currency", /EGP/);
        expect(line()).toBeNull();
        await choose("Currency", /USD/);
        expect(line()).toBeVisible();
        await choose("Vendor", /Other/); // it has no usual currency
        expect(line()).toBeNull();
        await choose("Vendor", /Pound biller/);
        expect(line()).toBeVisible();
        await user.click(save);
        await waitFor(() => expect(sent).toHaveLength(1));
        expect(sent[0]).toMatchObject({ vendor: "v3", amount_minor: 10_000, currency: "USD" });
      });

      it("offers a vendor's own currency before its first bill, though the list hides it", async () => {
        const { user, box, sent, choose, amount, save } = await start();
        await choose("Vendor", /Pound sterling/);
        await choose("Currency", /GBP/);
        await user.type(amount, "100");
        await user.type(box.getByLabelText(say("Dollars the provider added")), "130");
        await user.click(save);
        await waitFor(() => expect(sent).toHaveLength(1));
        expect(sent[0]).toMatchObject({ vendor: "v4", amount_minor: 10_000, currency: "GBP" });
      });

      it("keeps a currency that is still offered, and its rate", async () => {
        const { user, box, sent, choose, amount, save } = await start();
        await user.type(amount, "100");
        await user.type(box.getByLabelText(RATE("USD")), "50");
        await choose("Vendor", /Other/);
        await user.click(save);
        await waitFor(() => expect(sent).toHaveLength(1));
        expect(sent[0]).toMatchObject({ vendor: "v2", amount_minor: 10_000, currency: "USD", fx_rate: "50" });
      });

      it("drops a typed rate when the currency is changed by hand", async () => {
        const { user, box, sent, choose, amount, save } = await start();
        await user.type(amount, "100");
        await user.type(box.getByLabelText(RATE("USD")), "50");
        await choose("Currency", /GBP/);
        expect(box.getByLabelText(RATE("GBP"))).toHaveValue("");
        await user.type(box.getByLabelText(say("Dollars the provider added")), "130");
        await user.click(save);
        await waitFor(() => expect(sent).toHaveLength(1));
        expect(sent[0]).toMatchObject({ amount_minor: 10_000, currency: "GBP" });
        expect(sent[0]).not.toHaveProperty("fx_rate");
      });
    });

    it("says that the list could not be read, and reads it again", async () => {
      let fails = true;
      const { user, box, field } = await open(() => (fails ? apiError(500, "server_error") : Response.json({ results: [row("EGP"), row("USD")] })));
      expect(await box.findByRole("alert")).toHaveTextContent(language === "ar" ? "ما قدرناش نحمّل العملات" : "Could not load the currencies");
      fails = false;
      await user.click(within(box.getByRole("alert")).getByRole("button"));
      await waitFor(() => expect(field).toHaveTextContent("USD"));
    });

    it.each(["currency", "fx_currency"])("says a refused %s at its field, once", async (name) => {
      const { user, box, field } = await open(() => Response.json({ results: [row("EGP"), row("USD")] }), name);
      await waitFor(() => expect(field).toHaveTextContent("USD"));
      await user.type(box.getByLabelText(say("Amount paid")), "25");
      await user.type(box.getByLabelText(say("Pounds for one dollar")), "48");
      await user.click(box.getByRole("button", { name: say("Record a top-up") }));
      expect(await box.findByText(say("Choose a currency from the list in Settings, Lists."))).toBeVisible();
      if (name === "fx_currency") expect(box.getByLabelText(say("Pounds for one dollar"))).toBeInvalid();
      else expect(field.parentElement).toContainElement(box.getByRole("alert"));
    });
  });

  it("asks whether a same-day balance already held the top-up only when the API asks", async () => {
    const user = userEvent.setup();
    const { sent } = walletApp(BUYER, walletsOf(), (_path, body) => ("in_balance" in body ? undefined : apiError(400, "in_balance_required")));
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Record a top-up" }));
    const box = within(await screen.findByRole("dialog"));
    await user.type(await box.findByLabelText("Amount paid"), "25");
    expect(box.queryByRole("radio", { name: "No, it came after" })).not.toBeInTheDocument();
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await user.click(await box.findByRole("radio", { name: "No, it came after" }));
    await user.click(box.getByRole("button", { name: "Record a top-up" }));
    await waitFor(() => expect(sent.at(-1)?.body).toMatchObject({ in_balance: false }));
    expect(sent).toHaveLength(2);
  });

  it("matches the balance, and says how far off the count was", async () => {
    const user = userEvent.setup();
    const said = vi.spyOn(toast, "success");
    const { sent } = walletApp(BUYER, walletsOf());
    await user.click(await (await card("Claude (Anthropic)")).findByRole("button", { name: "Match the balance" }));
    const box = within(await screen.findByRole("dialog"));
    await user.type(box.getByLabelText("Balance at the provider"), "12.40");
    await user.click(box.getByRole("button", { name: "Save the balance" }));
    await waitFor(() => expect(sent[0]).toEqual({ path: "/api/ai-reviewer/wallets/anthropic/reconcile/", body: { balance_micro: 12_400_000, version: 3 } }));
    await waitFor(() => expect(said).toHaveBeenCalledWith("Balance saved. The provider has $6.02 less than we counted."));
  });

  it("a top-up needs the expenses permission; without the costs one, no balance is asked for", async () => {
    walletApp(MANAGER, walletsOf());
    const claude = await card("Claude (Anthropic)");
    expect(await claude.findByRole("button", { name: "Record a top-up" })).toBeDisabled();
    expect(claude.getByRole("button", { name: "Match the balance" })).toBeEnabled();
    expect(screen.queryByText("Khatwa AI money")).not.toBeInTheDocument();
  });

  it("without aireviewer.costs nothing about the balances is asked for", async () => {
    const { fetch } = walletApp(["aireviewer.view"], walletsOf());
    await card("Azure Speech");
    expect(requestsOf(fetch).some((line) => line.includes("/wallets/") || line.includes("profit-and-loss"))).toBe(false);
  });

  it("shows this month's cash to someone who may read profit and loss", async () => {
    walletApp([...BUYER, "finance.revenue", "clients.business_metrics"], walletsOf());
    const cash = await card("Khatwa AI money");
    for (const words of ["EGP 20,000", "EGP 6,125", "EGP 13,875"]) expect(await cash.findByText(words)).toBeVisible();
  });

  it("the cards still work when the balances fail to load", async () => {
    const base = serve({ "wallets/": () => apiError(500, "server_error") });
    renderApp("/khatwa-ai?tab=providers", meWith(...BUYER), base.handler);
    expect(await screen.findByText("The balances could not be loaded.")).toBeVisible();
    expect((await card("Azure Speech")).getByText("Connected")).toBeVisible();
  });
});
