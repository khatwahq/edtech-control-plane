import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, describe, expect, it, vi } from "vitest";

import { cairoToday } from "@/lib/datetime";
import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { LIBRARY } from "@/test/reports";

import type { LibraryReport } from "./reportsApi";

const PATH = "/api/reports/library/";
const daysAgo = (days: number) => `${new Date(Date.parse(cairoToday()) - days * 86_400_000).toISOString().slice(0, 10)}T10:00:00Z`;
const LAST: Record<string, string> = { overview: daysAgo(0), money: daysAgo(2), client_health: daysAgo(1), khatwa_ai: daysAgo(5), sales: "2024-12-01T10:00:00Z" };
const ROWS = LIBRARY.map((row) => ({ ...row, last_exported_at: LAST[row.report] ?? null }));

function open({ language = "en", rows = ROWS, search = "", answer, list }: { language?: "en" | "ar"; rows?: LibraryReport[]; search?: string; answer?: () => Response; list?: () => Response } = {}) {
  const asked: unknown[] = [];
  const app = renderApp(`/reports/library${search}`, { ...meWith("clients.business_metrics"), language }, async (request, url) => {
    if (url.pathname !== PATH) return Response.json({ results: [], count: 0, next: null, previous: null });
    if (request.method === "GET") return list?.() ?? Response.json({ results: rows });
    asked.push(await request.json());
    return answer?.() ?? apiError(500, "server_error");
  });
  return { ...app, asked };
}
const bare = (element: Element) => element.textContent!.replace(/[\u2066-\u2069]/g, "");
const row = async (name: string) => (await screen.findByRole("rowheader", { name })).closest<HTMLElement>("[role=row]")!;
const cells = async (name: string) => [...(await row(name)).children].map(bare);

afterEach(() => { vi.restoreAllMocks(); });

describe("Reports, the library", () => {
  it("lists every report with its question, its page and when it was last exported, in English", async () => {
    open();
    expect(await cells("Manager summary")).toEqual(["Manager summary", "How is the company doing today?", "Overview", "Today", "Excel"]);
    expect(await cells("Collections and invoices")).toEqual(["Collections and invoices", "How much came in, and what are we still owed?", "Money", "2 days ago", "Excel"]);
    expect((await cells("Client health"))[3]).toBe("Yesterday");
    expect((await cells("Khatwa AI use and margin"))[3]).toBe("5 days ago");
    expect((await cells("CRM sales"))[3]).toBe("1 Dec 2024");
    expect((await cells("Profit and loss"))[3]).toBe("Never");
    expect(screen.getAllByRole("rowheader")).toHaveLength(10);
  });

  it("lists them in Arabic, with the names the server gives", async () => {
    open({ language: "ar" });
    expect(await cells("ملخص المدير")).toEqual(["ملخص المدير", "الشركة ماشية إزاي النهارده؟", "نظرة عامة", "النهارده", "Excel"]);
    expect((await cells("التحصيل والفواتير"))[3]).toBe("من يومين");
    expect((await cells("صحة العملاء"))[3]).toBe("امبارح");
    expect((await cells("استخدام وهامش Khatwa AI"))[3]).toBe("من 5 أيام");
    expect((await cells("مبيعات CRM"))[3]).toBe("1 ديسمبر 2024");
    expect((await cells("الأرباح والخسائر"))[3]).toBe("ولا مرة");
  });

  it.each([["en", "Students and learning", "This report has no numbers yet."], ["ar", "الطلاب والتعلّم", "التقرير ده لسه مفيهوش أرقام."]] as const)("keeps a report without numbers in its place, off, with the reason: %s", async (language, name, why) => {
    open({ language });
    expect(within(await row(name)).getByRole("button")).toBeDisabled();
    expect(await row(name)).toHaveTextContent(why);
    expect(within(await row(language === "ar" ? "مبيعات CRM" : "CRM sales")).getByRole("button")).toBeEnabled();
  });

  it.each([["en", "Your role cannot export reports."], ["ar", "دورك ميسمحش بتصدير التقارير."]] as const)("says that a role may not export, and leaves every button off: %s", async (language, why) => {
    open({ language, rows: ROWS.map((one) => ({ ...one, can_export: false })) });
    expect(await screen.findByText(why)).toBeVisible();
    for (const button of within(screen.getByRole("table")).getAllByRole("button")) expect(button).toBeDisabled();
  });

  it("offers no PDF, no email, no schedule and no comparison", async () => {
    open();
    await row("Manager summary");
    expect(document.body.textContent).not.toMatch(/PDF|email|schedul/i);
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("button", { name: "Export" })).toBeNull();
  });

  it("asks for the file of the days and the client in the filters, and leaves the client out of a report about leads", async () => {
    const { asked } = open({ search: "?period=custom&from=2026-11-01&to=2026-11-15&client=c1" });
    expect(await screen.findByText(/The CRM reports are about leads/)).toBeVisible();
    await userEvent.click(within(await row("Profit and loss")).getByRole("button"));
    await waitFor(() => expect(asked).toHaveLength(1));
    await userEvent.click(within(await row("CRM follow-up")).getByRole("button"));
    await waitFor(() => expect(asked).toHaveLength(2));
    const days = { period: "custom", from: "2026-11-01", to: "2026-11-15" };
    expect(asked).toEqual([{ report: "profit", language: "en", ...days, client: "c1" }, { report: "crm_activity", language: "en", ...days }]);
  });

  it.each([
    ["en", 429, "throttled", "Too many exports this hour. Try again later."],
    ["ar", 429, "throttled", "صدّرت كتير الساعة دي. جرّب تاني بعدين."],
    ["ar", 403, "permission_denied", "دورك ميسمحش بتصدير التقرير ده."],
    ["en", 400, "invalid", "The days or the client of this page are not right, so nothing was exported."],
    ["ar", 500, "server_error", "الملف متعملش. جرّب تاني."],
    ["en", 500, "server_error", "The file could not be made. Try again."],
  ] as const)("says in words why no file was made: %s %i %s", async (language, status, code, words) => {
    const said = vi.spyOn(toast, "error");
    open({ language, answer: () => apiError(status, code) });
    await userEvent.click(within(await row(language === "ar" ? "ملخص المدير" : "Manager summary")).getByRole("button"));
    await waitFor(() => expect(said).toHaveBeenCalledWith(words));
    expect(said).toHaveBeenCalledTimes(1);
  });

  it.each([["en", "Manager summary", "Cancel", "The code was not confirmed, so nothing was exported."], ["ar", "ملخص المدير", "إلغاء", "الكود متأكدش، فمفيش حاجة اتصدّرت."]] as const)("asks for a code, and says so when it is cancelled: %s", async (language, name, cancel, words) => {
    const said = vi.spyOn(toast, "error");
    const { asked } = open({ language, answer: () => apiError(403, "step_up_required", { purpose: "exports.create" }) });
    await userEvent.click(within(await row(name)).getByRole("button"));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(language === "ar" ? "تصدير ملف بيانات" : "Export a data file");
    await userEvent.click(within(dialog).getByRole("button", { name: cancel }));
    await waitFor(() => expect(said).toHaveBeenCalledWith(words));
    expect(asked).toHaveLength(1);
  });

  it("finds a report by its name, its question or its page, in either language", async () => {
    open({ language: "ar" });
    const find = await screen.findByRole("searchbox", { name: "دوّر في التقارير" });
    await userEvent.type(find, "الفلوس");
    expect(screen.getAllByRole("rowheader").map((one) => one.textContent)).toEqual(["التحصيل والفواتير", "الأرباح والخسائر", "قيمة كل عميل"]);
    await userEvent.clear(find);
    await userEvent.type(find, "profit");
    expect(screen.getAllByRole("rowheader")).toHaveLength(1);
    await userEvent.type(find, "zzz");
    await userEvent.click(screen.getByRole("button", { name: "اعرض كل التقارير" }));
    expect(screen.getAllByRole("rowheader")).toHaveLength(10);
  });

  it("says that it is loading, that it could not load, and that nothing opens", async () => {
    const { fetch } = open({ list: () => apiError(500, "server_error") });
    expect(screen.queryByRole("table")).toBeNull();
    expect(await screen.findByText("We could not load the list of reports")).toBeVisible();
    const before = requestsOf(fetch).filter((line) => line.includes(PATH)).length;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line.includes(PATH)).length).toBeGreaterThan(before));
  });

  it("says when no report opens for the role", async () => {
    open({ language: "ar", rows: [] });
    expect(await screen.findByText("مفيش تقرير بيفتح لدورك")).toBeVisible();
  });

  it("is refused, without a request, to a person who may not open it", async () => {
    const { fetch } = renderApp("/reports/library", meWith("crm.view"), () => Response.json({ results: [] }));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });

  it("keeps the button at the top of a page off, with the reason, when the role may not export", async () => {
    renderApp("/reports/overview", { ...meWith("clients.business_metrics"), language: "ar" }, (_request, url) =>
      url.pathname === PATH ? Response.json({ results: ROWS.map((one) => ({ ...one, can_export: false })) }) : apiError(500, "server_error"));
    await waitFor(() => expect(screen.getByRole("button", { name: "تصدير" }).parentElement).toHaveAttribute("tabindex", "0"));
    const button = screen.getByRole("button", { name: "تصدير" });
    expect(button).toBeDisabled();
    await userEvent.hover(button.parentElement!);
    expect((await screen.findAllByText("دورك ميسمحش بتصدير التقرير ده."))[0]).toBeVisible();
  });
});
