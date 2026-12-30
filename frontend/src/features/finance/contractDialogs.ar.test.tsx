import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { FINANCE_PAGE_AR } from "@/i18n/designBoardsFinancePage";
import { apiError, chooseDay, chooseOption, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { FINANCE_REFUSAL_TEXT } from "./codes";

const SETTINGS = { commission: "shown", commission_terms: null, version: 1 };

const handler = (request: Request, url: URL) => {
  if (url.pathname === "/api/finance/settings/") return Response.json(SETTINGS);
  if (url.pathname === "/api/clients/") return Response.json(page([{ id: "c9", name: "عميل تجريبي" }]));
  if (url.pathname === "/api/finance/contracts/" && request.method === "POST") {
    return apiError(400, "validation_error", { fields: { number: ["Ensure this field has no more than 40 characters."], first_version: ["{'plan': [ErrorDetail(string='Ensure this field has no more than 100 characters.', code='max_length')]}"] } });
  }
  if (url.pathname === "/api/finance/contracts/") return Response.json({ results: [], more: false, total: 0, plans: [], counts: { all: 0, active: 0, draft: 0, ended: 0, awaiting_first_payment: 0 } });
  return undefined;
};

/** Latin words left on the screen, but the currency codes. */
const latin = (element: HTMLElement) => (element.textContent ?? "").replace(/\b(EGP|USD|EUR|SAR|AED|GBP)\b/g, "").match(/[A-Za-z]{2,}/g) ?? [];

describe("the contract form in Arabic", () => {
  async function open() {
    const user = userEvent.setup();
    const me = { ...meWith("finance.view", "finance.manage", "clients.view"), language: "ar" as const };
    renderApp("/finance/contracts", me, handler);
    await user.click(await screen.findByRole("button", { name: "عقد جديد" }));
    const dialog = await screen.findByRole("dialog", { name: "عقد جديد" });
    return { user, dialog, form: within(dialog) };
  }

  it("has no English left: the fields, every model, and what is wrong with them", async () => {
    const { user, dialog, form } = await open();
    await chooseOption(user, form.getByRole("combobox", { name: "العملة" }), /USD/);
    await chooseOption(user, form.getByRole("combobox", { name: "شروط نسبة الإيراد" }), "حط للنسخة دي شروط خاصة بيها");
    await user.type(form.getByLabelText("الرسوم الأساسية في الشهر"), "1,2");
    await user.click(form.getByRole("button", { name: "سجّل العقد" }));
    expect(form.getByText("اكتب المبلغ بالأرقام، وبنقطة قبل الكسور.")).toBeVisible();
    expect(latin(dialog)).toEqual([]);
    for (const model of ["شرايح الطلاب", "مبلغ شهري ثابت", "حد أدنى أو نسبة", "نسبة من المبيعات", "مبلغ ثابت على كل أوردر"]) {
      await chooseOption(user, form.getByRole("combobox", { name: "نظام نسبة الإيراد" }), model);
      expect(latin(dialog)).toEqual([]);
    }
    await chooseOption(user, form.getByRole("combobox", { name: "شروط نسبة الإيراد" }), "انسخ الافتراضي من إعدادات المالية");
    expect(await form.findByText(/إعدادات المالية لسه مفيهاش/)).toBeVisible();
    expect(latin(dialog)).toEqual([]);
  });

  it("says the server's word about a field in Arabic, and never hides a refusal inside the first version", async () => {
    const { user, form } = await open();
    await chooseOption(user, await form.findByRole("combobox", { name: "العميل" }), "عميل تجريبي");
    await user.type(form.getByLabelText("رقم العقد"), "1");
    await user.click(form.getByLabelText("أول نسخة بتبدأ يوم"));
    await chooseDay(user, "2027-01-01");
    await user.type(form.getByLabelText("الباقة"), "باقة");
    await chooseOption(user, form.getByRole("combobox", { name: "شروط نسبة الإيراد" }), "من غير شروط نسبة إيراد");
    await user.click(form.getByRole("button", { name: "سجّل العقد" }));
    expect(await form.findByText("أقصى طول للخانة دي 40 حرف.")).toBeVisible();
    expect(form.getByText("السيرفر رفض حاجة في العقد ده. راجع الباقة والتواريخ والمبالغ والشروط.")).toBeVisible();
  });

  it("has Arabic for every refusal and check of the form, and no «و» against a Latin letter or digit", () => {
    const sentences = [
      ...Object.values(FINANCE_REFUSAL_TEXT),
      "Give a currency as its three-letter ISO code, in capitals.", "Write an amount in digits, with a dot before any decimals.", "This amount is too large.",
      "This field may not be blank.", "This field is required.", "Ensure this field has no more than 100 characters.", "Ensure this field has no more than 40 characters.",
    ];
    const arabic = sentences.map((en) => FINANCE_PAGE_AR[en] ?? BOARD_AR[en]);
    expect(sentences.filter((_, index) => !arabic[index])).toEqual([]);
    expect(arabic.filter((text) => /(^|\s)و\s?[A-Za-z0-9]/.test(text ?? ""))).toEqual([]);
  });
});
