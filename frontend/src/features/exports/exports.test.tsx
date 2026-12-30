import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { LIBRARY, MONEY_REPORT } from "@/test/reports";

const FINANCE = ["finance.view", "finance.revenue", "finance.export", "finance.expenses.view", "clients.business_metrics", "clients.view"];
const EVERY = ["contracts", "invoices", "payments", "revenue_share", "expenses", "vendors", "profit_and_loss"];

function serve({ datasets = EVERY, answer }: { datasets?: string[]; answer?: () => Response } = {}) {
  const asked: unknown[] = [];
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/exports/datasets/") return Response.json({ results: datasets.map((dataset) => ({ dataset, formats: ["csv", "xlsx"] })) });
    if (url.pathname === "/api/exports/") {
      asked.push(await request.json());
      return answer?.() ?? new Response("made by the server", { headers: { "Content-Disposition": 'attachment; filename="vendors-2026-12-27.xlsx"' } });
    }
    if (url.pathname === "/api/finance/vendors/") return Response.json({ results: [] });
    return undefined;
  };
  return { handler, asked };
}

describe("The Export button of the Finance pages", () => {
  let saved: { name: string; url: string }[];
  beforeEach(() => {
    saved = [];
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:made", revokeObjectURL: () => undefined }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push({ name: this.download, url: this.href }); });
  });
  afterEach(() => { vi.restoreAllMocks(); });

  async function choose(format: string) {
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByRole("button", { name: "Export" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "Export" }));
    await user.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: format }));
  }

  it("asks for the page's own list in the chosen format and the screen's language, and saves the server's file", async () => {
    const done = vi.spyOn(toast, "success");
    const { handler, asked } = serve();
    renderApp("/finance/vendors", meWith(...FINANCE), handler);
    await choose("Excel file");
    await waitFor(() => expect(saved).toEqual([{ name: "vendors-2026-12-27.xlsx", url: "blob:made" }]));
    expect(asked).toEqual([{ dataset: "vendors", format: "xlsx", language: "en", filters: {} }]);
    await waitFor(() => expect(done).toHaveBeenCalledWith("The file was saved."));
  });

  it("sends the period and filters the page shows", async () => {
    const { handler, asked } = serve();
    renderApp("/finance/expenses", meWith(...FINANCE), handler);
    await choose("CSV file");
    await waitFor(() => expect(asked).toEqual([{ dataset: "expenses", format: "csv", language: "en", filters: { period: "this_month" } }]));
  });

  it("opens from right to left in Arabic, with the headings asked for in Arabic", async () => {
    const { handler, asked } = serve();
    renderApp("/finance/vendors", { ...meWith(...FINANCE), language: "ar" } as ReturnType<typeof meWith>, handler);
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByRole("button", { name: "تصدير" })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: "تصدير" }));
    expect(await screen.findByRole("menu")).toHaveAttribute("dir", "rtl");
    await user.click(screen.getByRole("menuitem", { name: "ملف Excel" }));
    await waitFor(() => expect(asked).toEqual([{ dataset: "vendors", format: "xlsx", language: "ar", filters: {} }]));
  });

  it("says why a file was refused, and saves nothing", async () => {
    const said = vi.spyOn(toast, "error");
    const { handler } = serve({ answer: () => apiError(409, "too_many_rows") });
    renderApp("/finance/vendors", meWith(...FINANCE), handler);
    await choose("CSV file");
    await waitFor(() => expect(said).toHaveBeenCalledWith(expect.stringContaining("more than 10,000 rows")));
    expect(saved).toEqual([]);
  });

  it("is disabled for a role that may not export this page's list", async () => {
    renderApp("/finance/vendors", meWith(...FINANCE), serve({ datasets: ["expenses"] }).handler);
    expect(await screen.findByRole("button", { name: "Export" })).toBeDisabled();
  });

  it.each([
    ["en", "Export", "The file was saved."],
    ["ar", "تصدير", "الملف اتحفظ."],
  ] as const)("saves the report of a page, of its days and client, in the reader's language: %s", async (language, label, words) => {
    const done = vi.spyOn(toast, "success");
    const asked: unknown[] = [];
    const reader = { ...meWith("finance.revenue", "clients.business_metrics", "finance.expenses.view"), language } as ReturnType<typeof meWith>;
    renderApp("/reports/money?period=last_month&client=c1", reader, async (request, url) => {
      if (url.pathname === "/api/reports/money/") return Response.json({ ...MONEY_REPORT, client: { id: "c1", name: "Sample Client 01" } });
      if (url.pathname !== "/api/reports/library/") return Response.json({ results: [], count: 0, next: null, previous: null });
      if (request.method === "GET") return Response.json({ results: LIBRARY });
      asked.push(await request.json());
      return new Response("made by the server", { headers: { "Content-Disposition": 'attachment; filename="report-money-2026-12-30.xlsx"' } });
    });
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByRole("button", { name: label })).toBeEnabled());
    await user.click(screen.getByRole("button", { name: label }));
    await waitFor(() => expect(saved).toEqual([{ name: "report-money-2026-12-30.xlsx", url: "blob:made" }]));
    expect(asked).toEqual([{ report: "money", language, period: "last_month", client: "c1" }]);
    await waitFor(() => expect(done).toHaveBeenCalledWith(words));
  });

  it("shows in the library that a report was exported now, once its file is saved", async () => {
    let at: string | null = null;
    renderApp("/reports/library", meWith("clients.business_metrics"), (request, url) => {
      if (url.pathname !== "/api/reports/library/") return Response.json({ results: [], count: 0, next: null, previous: null });
      if (request.method === "GET") return Response.json({ results: LIBRARY.map((row) => (row.report === "profit" ? { ...row, last_exported_at: at } : row)) });
      at = new Date().toISOString();
      return new Response("made by the server", { headers: { "Content-Disposition": 'attachment; filename="report-profit-2026-12-30.xlsx"' } });
    });
    const row = async () => (await screen.findByRole("rowheader", { name: "Profit and loss" })).closest<HTMLElement>("[role=row]")!;
    expect(await row()).toHaveTextContent("Not once");
    await userEvent.click(within(await row()).getByRole("button", { name: "Export: Profit and loss" }));
    await waitFor(async () => expect(await row()).toHaveTextContent("Today"));
    expect(saved).toHaveLength(1);
  });
});
