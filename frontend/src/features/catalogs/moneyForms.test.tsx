import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useEffect } from "react";

import { NewContractDialog } from "@/features/finance/ContractDialogs";
import { CurrencyField } from "@/features/finance/CurrencyField";
import { RecordPaymentDialog } from "@/features/finance/Payments";
import { RecordPaymentButton } from "@/features/finance/page/RecordPayment";
import { AI_AR } from "@/features/khatwa-ai/text";
import { usePreferences } from "@/i18n";
import { BOARD_AR } from "@/i18n/designBoards";
import { FINANCE_PAGE_AR } from "@/i18n/designBoardsFinancePage";
import { api as panelApi } from "@/lib/api/api";
import { apiError, chooseOption, meWith, optionsOf, page } from "@/test/api";
import { renderApp, renderPart } from "@/test/renderApp";

// Every form that takes a currency offers the list of Settings, Lists. Made-up people, vendors and amounts.
type Language = "en" | "ar";
const BOTH = ["en", "ar"] as const;
const WORDS: Record<string, string> = { ...AI_AR, ...BOARD_AR, ...FINANCE_PAGE_AR };
/** What the screen shows for an English text in this language. */
const say = (language: Language, text: string) => {
  if (language === "en") return text.replace(/ · (control|state|rule|section)$/, "");
  if (!WORDS[text]) throw new Error(`No Arabic for "${text}"`);
  return WORDS[text];
};
const NOT_LISTED = "Choose a currency from the list in Settings, Lists.";
const SERVER_SAYS = "Choose a currency from the list in Settings, Catalogs."; // backend core/currencies.py

const row = (name: string, over: object = {}) => ({ id: name, name, order: 1, is_active: true, is_default: false, version: 1, servers: null, ...over });
const LIST = [row("EGP", { is_default: true }), row("USD"), row("GBP", { is_active: false })];
const listed = (rows: object[]) => Response.json({ results: rows });
/** The server's answer to a currency that is not on the list: the field, and each part of a dotted one. */
const refused = (field: string) => {
  const names = field.split(".").map((_, index, parts) => parts.slice(0, index + 1).join("."));
  return apiError(400, "currency_not_listed", { message: SERVER_SAYS, fields: Object.fromEntries(names.map((name) => [name, [SERVER_SAYS]])) });
};

const NAMES = {
  en: { EGP: "EGP", USD: "USD", GBP: "GBP · Hidden", XXX: "XXX · Hidden" },
  ar: { EGP: /^جنيه.*EGP/, USD: /^دولار.*USD/, GBP: /GBP.* · مخفية$/, XXX: /XXX.* · مخفية$/ },
} as const;
const currencyBox = (language: Language, name = "Currency") => new RegExp(`^${say(language, name).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);

async function offeredBy(user: ReturnType<typeof userEvent.setup>, box: HTMLElement) {
  return (await optionsOf(user, box)).filter((option) => !option.disabled).map((option) => option.name);
}
function expectNames(got: string[], language: Language, codes: (keyof typeof NAMES.en)[]) {
  expect(got).toHaveLength(codes.length);
  codes.forEach((code, index) => (typeof NAMES[language][code] === "string" ? expect(got[index]).toBe(NAMES[language][code]) : expect(got[index]).toMatch(NAMES[language][code])));
}

const CATEGORY = { id: "k1", slug: "servers", name: "Servers", name_ar: "سيرفرات", active: true, version: 1 };
const vendor = (id: string, name: string, currency: string) => ({
  id, name, purpose: `${name} purpose`, category: CATEGORY, currency, paid_from: "Visa ·· 4417", service: null, note: "", active: true, version: 2, billing: "prepaid", due_day: null, due_month: null,
  owner: null, next_due: null, cycle_starts: null, following_due: null, last_expense: null, expected_amount: null,
});
const VENDORS = [vendor("v1", "Sample Hosting", "USD"), vendor("v2", "Sample Cloud", "GBP")];
const CONTRACT = {
  id: "k1", client: { id: "c1", name: "Demo Client A", slug: "demo-a" }, number: "A-001", ends_on: null, end_reason: "", ended_at: null, version: 1, created_at: "2019-12-20T10:00:00Z", commission: "shown",
  versions: [{ id: "v1", version: 1, starts_on: "2020-01-01", ends_on: null, plan: "Standard", package: null, base_fee_minor: 150_000, currency: "GBP", billing_period: "month", payment_terms_days: null, signed_on: null, created_at: "2019-12-20T10:00:00Z", commission_terms: null }],
};
const SETTINGS = {
  commission: "shown", commission_terms: { model: "hybrid", rate_bp: 400, minimum_minor: 50_000, bands: null, currency: "GBP" }, student_count_source: null, payment_terms_days: 14, overdue_proposal_days: 30,
  company_name: null, invoice_footer: null, version: 1, updated_at: "2026-12-08T10:00:00Z",
};
const SERVER = {
  id: "s1", label: "web-1", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu", address: "198.51.100.7", os: "Debian 13", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null,
  ssh_host_key_fingerprint: "", notes: "", client: null, client_name: null, installed_release: null, installed_release_tag: null, installed_recorded_at: null, installed_attention: null, maintenance: null, archived_at: null,
  version: 5, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", cost_amount: "24.50", cost_currency: "GBP", cost_period: "month",
};
const PLAN = { id: "n1", name: "Cloud VPS 10", order: 1, is_active: true, is_default: true, version: 1, servers: 0, provider: "p1", vcpu: 4, ram_mb: 8192, disk_gb: 75, monthly_price_minor: 500, currency: "GBP" };
const RATE = { id: "r1", month: "2026-11", from_currency: "GBP", to_currency: "EGP", rate: "60", source_note: "", entered_by: { id: "u9", name: "Sample Finance" }, entered_at: "2026-12-02T09:00:00Z", current: true };

function api(refuse?: string, currencies: () => Response = () => listed(LIST)) {
  return (request: Request, url: URL) => {
    const path = url.pathname;
    if (request.method !== "GET") return path.startsWith("/api/auth/") ? new Response(null, { status: 204 }) : refuse ? refused(refuse) : undefined;
    if (path === "/api/catalogs/currencies/") return currencies();
    if (path === "/api/catalogs/") return Response.json({ providers: [row("Contabo", { id: "p1", is_default: true })], plans: [PLAN], regions: [] });
    if (path === "/api/finance/vendors/") return Response.json({ results: VENDORS, more: false });
    if (path === "/api/finance/vendors/due/") return Response.json({ today: "2026-12-24", subscriptions_due: { until: "2027-01-24", count: 0, vendors: [], expected: [], without_estimate: 0, converted: { amount_minor: 0, currency: "EGP", exponent: 2, without_rate: 0 } }, next_one: null });
    if (path === "/api/finance/vendor-owners/") return Response.json({ results: [] });
    if (path === "/api/finance/expense-categories/") return Response.json({ results: [CATEGORY], more: false });
    if (path === "/api/finance/fx-rates/") return Response.json({ results: [RATE], more: false });
    if (path === "/api/finance/settings/") return Response.json(SETTINGS);
    if (path === "/api/finance/contracts/") return Response.json({ results: [CONTRACT] });
    if (path === "/api/finance/clients/c1/payments/") return Response.json({ results: [], more: false });
    if (path === "/api/clients/c1/") return Response.json({ id: "c1", name: "Demo Client A", version: 1, contacts: [] });
    if (path === "/api/clients/") return Response.json(page([{ id: "c1", name: "Demo Client A" }]));
    if (path === "/api/servers/") return Response.json(page([SERVER]));
    if (path === "/api/servers/s1/") return Response.json(SERVER);
    if (path === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    return undefined;
  };
}
let also: string[] = []; // held beside what a form needs
afterEach(() => { also = []; });
const as = (language: Language, ...keys: string[]) => ({ ...meWith(...keys, ...also), language });

/** The shell sets the language of a page; a part alone sets its own. */
function In({ language, children }: { language: Language; children: ReactNode }) {
  const { language: now, setLanguage } = usePreferences();
  useEffect(() => setLanguage(language), [language, setLanguage]);
  return now === language ? children : null;
}

describe.each(BOTH)("a currency field (%s)", (language) => {
  const show = (currencies: () => Response | Promise<Response>, props: Partial<Parameters<typeof CurrencyField>[0]> = {}) => {
    renderPart(<In language={language}><CurrencyField label="Money" value="" onChange={() => undefined} {...props} /></In>, as(language), (_request, url) => (url.pathname === "/api/catalogs/currencies/" ? currencies() : undefined));
  };

  it("offers the shown currencies only, in the list's order", async () => {
    const user = userEvent.setup();
    show(() => listed(LIST));
    const box = await screen.findByRole("combobox", { name: /^Money/ });
    await waitFor(() => expect(box).toHaveTextContent(say(language, "Choose")));
    expectNames(await offeredBy(user, box), language, ["EGP", "USD"]);
  });

  it.each(["GBP", "XXX"] as const)("keeps the record's own currency, %s, marked as hidden, also when another is picked", async (own) => {
    const user = userEvent.setup();
    show(() => listed(LIST), { value: "USD", own });
    const box = await screen.findByRole("combobox", { name: /^Money/ });
    await waitFor(async () => expectNames(await offeredBy(user, box), language, ["EGP", "USD", own]));
  });

  it.each([[true, {}], [false, { none: "None" }]] as const)("asks again when its value is hidden meanwhile and is not the record's (required: %s)", async (required, props) => {
    const user = userEvent.setup();
    show(() => listed(LIST), { value: "GBP", own: "XXX", required, ...props });
    const box = await screen.findByRole("combobox", { name: /^Money/ });
    expect(await screen.findByText(say(language, "Choose the currency of the amount you typed."))).toBeVisible();
    expect(box).toHaveTextContent(say(language, "Choose"));
    expectNames(await offeredBy(user, box), language, ["EGP", "USD", "XXX"]);
  });

  it("says that the list is loading, and offers nothing in its place", async () => {
    const user = userEvent.setup();
    show(() => new Promise<Response>(() => undefined));
    const box = await screen.findByRole("combobox", { name: /^Money/ });
    expect(box).toHaveTextContent(say(language, "Loading"));
    expect(await offeredBy(user, box)).toEqual([]);
  });

  it("says that the list could not be read, keeps the record's own, and reads it again", async () => {
    const user = userEvent.setup();
    let fails = true;
    show(() => (fails ? apiError(500, "server_error") : listed(LIST)), { value: "GBP", own: "GBP" });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(say(language, "Could not load the currencies"));
    const box = screen.getByRole("combobox", { name: /^Money/ });
    expect(await offeredBy(user, box)).toHaveLength(1);
    expect(box).toHaveTextContent("GBP");
    fails = false;
    await user.click(screen.getByRole("button", { name: say(language, "Try again") }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expectNames(await offeredBy(user, box), language, ["EGP", "USD", "GBP"]);
  });
});

type User = ReturnType<typeof userEvent.setup>;
type Handler = ReturnType<typeof api>;
interface Form {
  /** Opens the form and gives it back. */
  open: (user: User, language: Language, handler: Handler) => Promise<HTMLElement>;
  /** Fills what the form needs before it can be sent. */
  ready?: (user: User, form: HTMLElement, language: Language) => Promise<void>;
  save: string;
  label?: string;
  starts: "EGP" | "GBP";
  offers: ("EGP" | "USD" | "GBP")[];
  /** The names the server gives a refusal, and the field each lands on. */
  refusals: [name: string, label: string][];
}
const button = (language: Language, name: string) => ({ name: say(language, name) });
const field = (language: Language, form: HTMLElement, label: string) => within(form).queryByRole("combobox", { name: currencyBox(language, label) }) ?? within(form).getByRole("textbox", { name: currencyBox(language, label) });
/** Whether the refusal is said under this very field: as its description, or in the field's own box. */
const saysNotListed = (control: HTMLElement, language: Language) => {
  const described = (control.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id));
  return [...described, ...(control.closest("div")?.querySelectorAll(":scope > [role=alert]") ?? []), ...(control.closest("label, div")?.parentElement?.querySelectorAll(":scope > [role=alert]") ?? [])]
    .some((node) => node?.textContent?.includes(say(language, NOT_LISTED)));
};
const press = async (user: User, language: Language, name: string) => user.click(await screen.findByRole("button", button(language, name)));
const pickDay = async (user: User, day: string) => user.click(document.querySelector<HTMLElement>(`button[data-day="${day}"]`)!);

const FORMS: Record<string, Form> = {
  "a new expense": {
    save: "Save expense", starts: "EGP", offers: ["EGP", "USD"], refusals: [["currency", "Currency"], ["fx_currency", "Exchange rate"]],
    open: async (user, language, handler) => {
      renderApp("/finance/expenses", as(language, "finance.expenses.manage"), handler);
      await press(user, language, "Add expense");
      return screen.findByRole("dialog", button(language, "Add expense"));
    },
    ready: async (user, form, language) => {
      await user.click(field(language, form, "Vendor"));
      await user.click(within(await screen.findByRole("option", { name: /Sample Hosting/ })).getByRole("button"));
      await user.type(field(language, form, "Amount"), "100");
    },
  },
  "a vendor": {
    save: "Save vendor", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["currency", "Currency"]],
    open: async (user, language, handler) => {
      renderApp("/finance/vendors", as(language, "finance.expenses.manage"), handler);
      const line = (await screen.findAllByText("Sample Cloud purpose"))[0]!.closest("[role=row]") as HTMLElement;
      await user.click(within(line).getByRole("button", { name: new RegExp(say(language, "Actions")) }));
      await user.click(await screen.findByRole("menuitem", button(language, "Edit vendor")));
      return screen.findByRole("region", { name: /Sample Cloud/ });
    },
  },
  "a new version of a contract": {
    save: "Record version", starts: "GBP", offers: ["EGP", "USD", "GBP"],
    refusals: [["currency", "Currency"], ["first_version.currency", "Currency"], ["commission_terms.currency", "Currency"], ["commission_from_settings", "Commission terms"]],
    open: async (user, language, handler) => {
      renderApp("/finance/contracts/c1", as(language, "finance.manage"), handler);
      await press(user, language, "New version");
      return screen.findByRole("dialog", { name: /A-001/ });
    },
    ready: async (user, form, language) => {
      await user.click(within(form).getByLabelText(currencyBox(language, "Starts on")));
      const days = document.querySelectorAll<HTMLElement>("button[data-day]");
      await pickDay(user, days[days.length - 1]!.dataset.day!);
      await chooseOption(user, field(language, form, "Commission terms"), say(language, "Copy the default from the finance settings"));
    },
  },
  "a payment": {
    save: "Record payment", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["currency", "Currency"]],
    open: async (user, language, handler) => {
      renderApp("/finance/contracts/c1?tab=payments", as(language, "finance.view", "finance.record_payment"), handler);
      await press(user, language, "Record payment");
      return screen.findByRole("dialog", button(language, "Record payment"));
    },
    ready: async (user, form, language) => {
      await chooseOption(user, field(language, form, "What it is for"), say(language, "Upfront order"));
      await user.click(within(form).getByRole("radio", { name: say(language, "InstaPay") }));
      await user.type(field(language, form, "Amount"), "100");
      await user.type(field(language, form, "Rate to EGP"), "60");
      await user.click(within(form).getByLabelText(currencyBox(language, "Received on")));
      await pickDay(user, document.querySelector<HTMLElement>("button[data-day]:not([disabled])")!.dataset.day!);
    },
  },
  "an exchange rate": {
    save: "Save rate", label: "From currency", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["from_currency", "From currency"], ["to_currency", "To currency"]],
    open: async (user, language, handler) => {
      renderApp("/finance/rates", as(language, "finance.manage"), handler);
      await press(user, language, "Enter a rate");
      const form = await screen.findByRole("dialog", button(language, "Enter an exchange rate"));
      await waitFor(() => expect(field(language, form, "To currency")).toHaveTextContent(NAMES[language].EGP));
      await chooseOption(user, field(language, form, "From currency"), NAMES[language].GBP);
      return form;
    },
    ready: async (user, form, language) => {
      await user.click(field(language, form, "Month"));
      await user.click((await screen.findAllByRole("option"))[1]!);
      await user.type(within(form).getByRole("textbox", { name: say(language, "Rate · section") }), "60");
    },
  },
  "the default commission terms": {
    save: "Save", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["commission_terms.currency", "Currency"]],
    open: async (_user, language, handler) => {
      renderApp("/finance/settings", as(language, "finance.manage", "clients.business_metrics"), handler);
      return screen.findByRole("region", button(language, "Revenue share · section"));
    },
    ready: async (user, form, language) => chooseOption(user, field(language, form, "Currency"), NAMES[language].USD),
  },
  "a server's cost": {
    save: "Save cost", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["cost_currency", "Currency"]],
    open: async (user, language, handler) => {
      renderApp("/servers", as(language, "servers.view", "servers.costs"), handler);
      await user.click(await screen.findByRole("button", { name: "web-1" }));
      await press(user, language, "Edit cost");
      return screen.findByRole("dialog", { name: language === "ar" ? /^تكلفة/ : /^Cost of/ });
    },
    ready: async (user, form, language) => chooseOption(user, field(language, form, "Currency"), NAMES[language].USD),
  },
  "a plan's price": {
    save: "Save the plan", starts: "GBP", offers: ["EGP", "USD", "GBP"], refusals: [["currency", "Currency"]],
    open: async (user, language, handler) => {
      renderApp("/catalogs", as(language, "servers.view", "servers.manage", "servers.costs"), handler);
      await user.click(await screen.findByRole("button", { name: /Cloud VPS 10$/ }));
      await user.click(await screen.findByRole("menuitem", button(language, "Edit")));
      return screen.findByRole("dialog", button(language, "Edit plan"));
    },
    ready: async (user, form, language) => chooseOption(user, field(language, form, "Currency"), NAMES[language].USD),
  },
};
const CASES = Object.entries(FORMS);
const EACH = CASES.flatMap(([name, form]) => form.refusals.map(([refusal, label]) => [name, refusal, label, form] as const));

// The server takes a payment or a refund in any currency the client deals in (GET finance/clients/<id>/currencies/), hidden or not.
describe.each(BOTH)("the currencies a client already deals in (%s)", (language) => {
  const EGP_PAYMENT = { id: "p1", client: CONTRACT.client, kind: "payment", purpose: "upfront", method: "cash", amount_minor: 1000, currency: "EGP", exponent: 2, received_on: "2026-12-01" };
  const READER = ["finance.view", "finance.record_payment", "clients.view"];
  async function open(user: User, theirs: () => Response | Promise<Response>, form = <RecordPaymentDialog clientId="c1" currency="EGP" rows={[EGP_PAYMENT] as never} />, keys = READER) {
    const rest = api();
    renderPart(<In language={language}>{form}</In>, as(language, ...keys), (request, url) => (
      url.pathname === "/api/finance/clients/c1/currencies/" ? theirs() : rest(request, url)));
    await user.click(await screen.findByRole("button", { name: /^(Record payment|تسجيل دفعة|سجّل دفعة)$/ }));
    return screen.findByRole("dialog");
  }

  it("a payment and a refund offer a hidden one, though the newest payment is in another", async () => {
    const user = userEvent.setup();
    const at = await open(user, () => Response.json({ currencies: ["EGP", "GBP"] }));
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]));
    await user.click(within(at).getByRole("radio", { name: say(language, "Refund paid out") }));
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]);
  });

  it("someone who only records payments is offered them too", async () => {
    const user = userEvent.setup();
    const at = await open(user, () => Response.json({ currencies: ["GBP"] }), undefined, ["finance.record_payment"]);
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]));
  });

  it("the client picked in the form brings its own", async () => {
    const user = userEvent.setup();
    const at = await open(user, () => Response.json({ currencies: ["GBP"] }), <RecordPaymentButton />);
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]));
    await chooseOption(user, await within(at).findByRole("combobox", { name: currencyBox(language, "Client") }), "Demo Client A");
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]));
  });

  it("says that they are still loading, with the Settings list usable meanwhile", async () => {
    const user = userEvent.setup();
    const at = await open(user, () => new Promise<Response>(() => undefined));
    expect(await within(at).findByText(say(language, "Loading the client's other currencies"))).toBeVisible();
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]));
    await chooseOption(user, field(language, at, "Currency"), NAMES[language].USD);
    expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].USD);
  });

  it("says that they could not be read, with the Settings list usable, and reads them again", async () => {
    const user = userEvent.setup();
    let fails = true;
    const at = await open(user, () => (fails ? apiError(500, "server_error") : Response.json({ currencies: ["GBP"] })));
    expect(await within(at).findByText(say(language, "Could not load the client's other currencies"))).toBeVisible();
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]));
    fails = false;
    await user.click(within(at).getByRole("button", button(language, "Try again")));
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]));
  });
});

// The first rate of a currency that money is already in, though the list hides it (`currencies_in_use` of the rates' answer).
describe.each(BOTH)("the first exchange rate of a hidden currency in use (%s)", (language) => {
  it.each([[["EGP", "GBP"], ["EGP", "USD", "GBP"]], [undefined, ["EGP", "USD"]]] as const)("in use: %s", async (inUse, from) => {
    const user = userEvent.setup();
    const rest = api();
    renderApp("/finance/rates", as(language, "finance.manage"), (request, url) => (request.method === "GET" && url.pathname === "/api/finance/fx-rates/"
      ? Response.json({ results: [], more: false, currencies_in_use: inUse }) : rest(request, url)));
    await press(user, language, "Enter a rate");
    const at = await screen.findByRole("dialog");
    await waitFor(() => expect(field(language, at, "To currency")).toHaveTextContent(NAMES[language].EGP));
    expectNames((await offeredBy(user, field(language, at, "From currency"))).filter((name) => name !== say(language, "Choose")), language, [...from]);
  });
});

// A vendor already billed in a currency hidden since may get its next bill in it (the API's `billed_in`); no other vendor may.
describe.each(BOTH)("a vendor already billed in a currency hidden since (%s)", (language) => {
  const serve = (request: Request, url: URL) => (request.method === "GET" && url.pathname === "/api/finance/vendors/"
    ? Response.json({ results: [{ ...VENDORS[0], billed_in: ["USD", "GBP"] }, { ...VENDORS[1], billed_in: ["GBP"] }, vendor("v3", "Sample New", "")], more: false })
    : api()(request, url)) as ReturnType<Handler>;
  const pick = async (user: User, at: HTMLElement, name: RegExp) => {
    await user.click(field(language, at, "Vendor"));
    await user.clear(field(language, at, "Vendor"));
    await user.click(within(await screen.findByRole("option", { name })).getByRole("button"));
  };

  it("its form offers that currency beside its own", async () => {
    const user = userEvent.setup();
    renderApp("/finance/vendors", as(language, "finance.expenses.manage"), serve);
    const line = (await screen.findAllByText("Sample Hosting purpose"))[0]!.closest("[role=row]") as HTMLElement;
    await user.click(within(line).getByRole("button", { name: new RegExp(say(language, "Actions")) }));
    await user.click(await screen.findByRole("menuitem", button(language, "Edit vendor")));
    const at = await screen.findByRole("region", { name: /Sample Hosting/ });
    expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].USD);
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]);
  });

  it("its next expense offers it and starts on the vendor's own, and a vendor that has nothing in it gets neither", async () => {
    const user = userEvent.setup();
    const at = await FORMS["a new expense"]!.open(user, language, serve);
    await pick(user, at, /Sample Cloud/);
    expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].GBP);
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]);
    await user.type(field(language, at, "Amount"), "100");
    await pick(user, at, /Sample New/);
    expect(field(language, at, "Currency")).toHaveTextContent(say(language, "Choose"));
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]);
  });
});

// A server may be priced again in a currency it was priced in before (`cost_currencies` of one server's answer).
describe.each(BOTH)("a server priced earlier in a currency hidden since (%s)", (language) => {
  it.each([[["EGP", "GBP"], ["EGP", "USD", "GBP"]], [undefined, ["EGP", "USD"]]] as const)("its cost form, priced earlier in: %s", async (earlier, offers) => {
    const user = userEvent.setup();
    const now = { ...SERVER, cost_currency: "EGP" };
    const rest = api();
    renderApp("/servers", as(language, "servers.view", "servers.costs"), (request, url) => {
      if (request.method === "GET" && url.pathname === "/api/servers/") return Response.json(page([now]));
      if (request.method === "GET" && url.pathname === "/api/servers/s1/") return Response.json({ ...now, cost_currencies: earlier });
      return rest(request, url);
    });
    await user.click(await screen.findByRole("button", { name: "web-1" }));
    await press(user, language, "Edit cost");
    const at = await screen.findByRole("dialog", { name: language === "ar" ? /^تكلفة/ : /^Cost of/ });
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, [...offers]));
  });
});

// An edit keeps the currency the record has now: when someone else changes it meanwhile, the server takes the new one.
describe.each(BOTH)("a record whose currency someone else changed while its form was open (%s)", (language) => {
  const listXxx = () => listed([row("EGP", { is_default: true }), row("USD"), row("GBP", { is_active: false }), row("XXX", { is_active: false })]);

  it.each([["a new version of a contract", "Contracts"], ["a server's cost", "Servers"]] as const)("%s offers the currency it has now too", async (_name, tag) => {
    const user = userEvent.setup();
    let currency = "GBP";
    const rest = api(undefined, listXxx);
    let store: ReturnType<typeof renderApp>["store"] | undefined;
    const handler = (request: Request, url: URL) => {
      if (request.method === "GET" && url.pathname === "/api/finance/contracts/") return Response.json({ results: [{ ...CONTRACT, versions: [CONTRACT.versions[0], { ...CONTRACT.versions[0], id: "v2", version: 2, currency }] }] });
      if (request.method === "GET" && url.pathname === "/api/servers/") return Response.json(page([{ ...SERVER, cost_currency: currency }]));
      if (request.method === "GET" && url.pathname === "/api/servers/s1/") return Response.json({ ...SERVER, cost_currency: currency, cost_currencies: ["GBP", currency] });
      return rest(request, url);
    };
    if (tag === "Contracts") {
      store = renderApp("/finance/contracts/c1", as(language, "finance.manage"), handler).store;
      await press(user, language, "New version");
    } else {
      store = renderApp("/servers", as(language, "servers.view", "servers.costs"), handler).store;
      await user.click(await screen.findByRole("button", { name: "web-1" }));
      await press(user, language, "Edit cost");
    }
    const at = (await screen.findAllByRole("dialog")).at(-1)!;
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].GBP));
    currency = "XXX";
    store.dispatch(panelApi.util.invalidateTags([tag]));
    await waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP", "XXX"]));
  });

  it("a plan's price offers it too, after the refusal that brings it", async () => {
    const user = userEvent.setup();
    const rest = api(undefined, listXxx);
    const theirs = { ...PLAN, currency: "XXX", version: 2 };
    const at = await FORMS["a plan's price"]!.open(user, language, ((request: Request, url: URL) => (
      request.method === "PATCH" && url.pathname.startsWith("/api/catalogs/plans/") ? apiError(409, "stale_version", { version: 2, current: theirs }) : rest(request, url))) as Handler);
    await user.click(within(at).getByRole("button", button(language, "Save the plan")));
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent("XXX"));
    await chooseOption(user, field(language, at, "Currency"), NAMES[language].USD);
    // the server takes the currency saved now, and no longer the one it was opened with
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "XXX"]);
  });
});

describe.each(BOTH)("the money forms (%s)", (language) => {
  it.each(CASES)("%s offers the list, and a hidden currency only where it is its own", async (_name, form) => {
    const user = userEvent.setup();
    const at = await form.open(user, language, api());
    const box = field(language, at, form.label ?? "Currency");
    await waitFor(() => expect(box).toHaveTextContent(NAMES[language][form.starts]));
    const offered = (await offeredBy(user, box)).filter((name) => name !== say(language, "Each version's currency"));
    expectNames(offered.slice(-form.offers.length), language, form.offers);
    expect(offered.filter((name) => name !== say(language, "Choose"))).toHaveLength(form.offers.length);
  });

  it.each(CASES)("%s links to the list it offers, for whoever may open it", async (_name, form) => {
    also = ["servers.manage"];
    const at = await form.open(userEvent.setup(), language, api());
    await waitFor(() => expect(at.querySelector('a[href="/catalogs?list=currencies"][target="_blank"]')).toBeVisible());
  });

  it.each(EACH)("%s says a refused %s under \"%s\", in the person's words", async (_name, refusal, label, form) => {
    const user = userEvent.setup();
    const at = await form.open(user, language, api(refusal));
    await form.ready?.(user, at, language);
    await user.click(within(at).getByRole("button", button(language, form.save)));
    await waitFor(() => expect(saysNotListed(field(language, at, label), language)).toBe(true));
    // and under no other field
    const controls = [...within(at).queryAllByRole("combobox"), ...within(at).queryAllByRole("textbox")];
    expect(controls.filter((control) => saysNotListed(control, language))).toEqual([field(language, at, label)]);
  });

  it("starts a new expense on no currency when the default is hidden, and asks for one", async () => {
    const user = userEvent.setup();
    const form = FORMS["a new expense"]!;
    const at = await form.open(user, language, api(undefined, () => listed([row("EGP", { is_default: true, is_active: false }), row("USD"), row("SAR")])));
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(say(language, "Choose")));
    await user.click(within(at).getByRole("button", button(language, form.save)));
    expect(await within(at).findByText(say(language, "Choose a currency."))).toBeVisible();
  });

  // an amount typed before the list is there takes no currency with it: the panel does not know yet what is offered
  it.each([
    ["contract", "Base fee per month", async (user: User, handler: Handler) => {
      renderPart(<In language={language}><NewContractDialog clientId="c1" /></In>, as(language, "finance.manage"), handler);
      await press(user, language, "New contract");
      return screen.findByRole("dialog");
    }],
    ["payment", "Amount", async (user: User, handler: Handler) => {
      renderPart(<In language={language}><RecordPaymentDialog clientId="c1" currency="" rows={[]} /></In>, as(language, "finance.record_payment"), handler);
      await press(user, language, "Record payment");
      return screen.findByRole("dialog");
    }],
    ["expense", "Amount", (user: User, handler: Handler) => FORMS["a new expense"]!.open(user, language, handler)],
  ] as const)("a new %s whose amount is typed before the list arrives starts on no hidden currency", async (_name, amount, open) => {
    const user = userEvent.setup();
    let arrive = () => {};
    const late = new Promise<void>((resolve) => { arrive = resolve; });
    const rest = api();
    const at = await open(user, ((request: Request, url: URL) => (
      url.pathname === "/api/catalogs/currencies/" ? late.then(() => listed([row("EGP", { is_default: true, is_active: false }), row("USD"), row("SAR")])) : rest(request, url)
    )) as unknown as Handler);
    await user.type(field(language, at, amount), "100");
    expect(field(language, at, "Currency")).toHaveTextContent(say(language, "Loading"));
    arrive();
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(say(language, "Choose")));
    expect(field(language, at, amount)).toHaveValue("100");
  });

  it("starts a new expense on the only currency of the list", async () => {
    const at = await FORMS["a new expense"]!.open(userEvent.setup(), language, api(undefined, () => listed([row("USD"), row("GBP", { is_active: false })])));
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].USD));
  });

  it("takes a vendor's own currency for its first bill, though the list hides it", async () => {
    const user = userEvent.setup();
    const sent: Record<string, unknown>[] = [];
    const rest = api();
    const at = await FORMS["a new expense"]!.open(user, language, (async (request: Request, url: URL) => {
      if (request.method === "POST" && url.pathname === "/api/finance/expenses/") sent.push((await request.clone().json()) as Record<string, unknown>);
      return rest(request, url);
    }) as unknown as Handler);
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].EGP));
    await user.click(field(language, at, "Vendor"));
    await user.click(within(await screen.findByRole("option", { name: /Sample Cloud/ })).getByRole("button"));
    expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].GBP);
    expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]);
    await user.type(field(language, at, "Amount"), "100");
    await user.click(within(at).getByRole("button", button(language, "Save expense")));
    await waitFor(() => expect(sent[0]).toMatchObject({ vendor: "v2", amount_minor: 10_000, currency: "GBP" }));
  });

  it("says in a new expense that the list could not be read, and reads it again", async () => {
    const user = userEvent.setup();
    let fails = true;
    const at = await FORMS["a new expense"]!.open(user, language, api(undefined, () => (fails ? apiError(500, "server_error") : listed(LIST))));
    expect(await within(at).findByText(say(language, "Could not load the currencies"))).toBeVisible();
    fails = false;
    await user.click(within(at).getByRole("button", button(language, "Try again")));
    await waitFor(() => expect(field(language, at, "Currency")).toHaveTextContent(NAMES[language].EGP));
  });
});

// An amount and a rate belong to the currency they were typed in: read from what is SENT, in both orders of filling.
describe.each(BOTH)("a typed amount keeps its currency (%s)", (language) => {
  const ASK = say(language, "Choose the currency of the amount you typed.");
  const nowOn = async (at: HTMLElement, code: keyof typeof NAMES.en, label = "Currency") => waitFor(() => expect(field(language, at, label)).toHaveTextContent(NAMES[language][code]));
  const choose = (user: User, at: HTMLElement, code: keyof typeof NAMES.en, label = "Currency") => chooseOption(user, field(language, at, label), NAMES[language][code]);
  const type = async (user: User, at: HTMLElement, label: string, text: string) => {
    await user.clear(field(language, at, label));
    await user.type(field(language, at, label), text);
  };
  const save = (at: HTMLElement, name: string) => within(at).getByRole("button", button(language, name));

  /** The server with `over` in place of some answers; it keeps what is sent and takes nothing. */
  function server(over: (request: Request, url: URL) => Response | Promise<Response> | undefined = () => undefined) {
    const sent: Record<string, unknown>[] = [];
    const rest = api();
    const handler = (async (request: Request, url: URL) => {
      if (request.method !== "GET" && !url.pathname.startsWith("/api/auth/")) sent.push((await request.clone().json()) as Record<string, unknown>);
      return (await over(request, url)) ?? (request.method === "GET" || url.pathname.startsWith("/api/auth/") ? rest(request, url) : apiError(500, "server_error"));
    }) as unknown as Handler;
    return { sent, handler };
  }
  async function send(user: User, at: HTMLElement, name: string, sent: Record<string, unknown>[], body: object) {
    const before = sent.length;
    await user.click(save(at, name));
    await waitFor(() => expect(sent.length).toBeGreaterThan(before));
    expect(sent.at(-1)).toMatchObject(body);
  }
  /** The amount stands, its currency and rate are gone, and saving waits for a pick. */
  async function asks(at: HTMLElement, name: string, rate: string) {
    expect(await within(at).findByText(ASK)).toBeVisible();
    expect(field(language, at, "Amount")).toHaveValue("100");
    expect(field(language, at, "Currency")).toHaveTextContent(say(language, "Choose"));
    expect(within(at).queryByRole("textbox", { name: currencyBox(language, rate) })).toBeNull();
    expect(save(at, name)).toBeDisabled();
  }

  describe("a new expense", () => {
    const SAVE = "Save expense";
    const HELD = [{ ...vendor("v1", "Sample Hosting", ""), billed_in: ["GBP"] }, { ...vendor("v2", "Sample New", ""), billed_in: [] }, { ...vendor("v3", "Sample Cloud", "USD"), billed_in: ["USD"] }];
    const pick = async (user: User, at: HTMLElement, name: RegExp) => {
      await user.click(field(language, at, "Vendor"));
      await user.clear(field(language, at, "Vendor"));
      await user.click(within(await screen.findByRole("option", { name })).getByRole("button"));
    };
    async function open(user: User) {
      const { sent, handler } = server((request, url) => (request.method === "GET" && url.pathname === "/api/finance/vendors/" ? Response.json({ results: HELD, more: false }) : undefined));
      const at = await FORMS["a new expense"]!.open(user, language, handler);
      await nowOn(at, "EGP");
      return { sent, at };
    }

    it.each(["vendor first", "amount first"])("asks when the next vendor was never billed in it: %s", async (order) => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      if (order === "amount first") await type(user, at, "Amount", "100");
      await pick(user, at, /Sample Hosting/);
      await choose(user, at, "GBP");
      if (order === "vendor first") await type(user, at, "Amount", "100");
      await type(user, at, "Exchange rate", "65");
      await pick(user, at, /Sample New/);
      await asks(at, SAVE, "Exchange rate");
      // back to the first vendor: still the person's to pick
      await pick(user, at, /Sample Hosting/);
      await asks(at, SAVE, "Exchange rate");
      await choose(user, at, "USD");
      expect(within(at).queryByText(ASK)).toBeNull();
      expect(field(language, at, "Exchange rate")).toHaveValue("");
      await send(user, at, SAVE, sent, { vendor: "v1", amount_minor: 10_000, currency: "USD" });
      expect(sent.at(-1)).not.toHaveProperty("fx_rate");
    });

    it("keeps a currency that is still offered, though the next vendor bills in another", async () => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      await type(user, at, "Amount", "100");
      await pick(user, at, /Sample Cloud/);
      await nowOn(at, "EGP");
      expect(within(at).queryByText(say(language, "Category, currency and card were filled from this vendor."))).toBeNull();
      await send(user, at, SAVE, sent, { vendor: "v3", amount_minor: 10_000, currency: "EGP" });
      await choose(user, at, "USD");
      await type(user, at, "Exchange rate", "50");
      await pick(user, at, /Sample New/);
      await send(user, at, SAVE, sent, { vendor: "v2", amount_minor: 10_000, currency: "USD", fx_rate: "50" });
    });

    it("says what the vendor usually bills in, while the typed amount is in another currency", async () => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      const line = () => within(at).queryByText(language === "ar" ? /^المورّد ده بيحاسب عادةً بـ .*دولار.*USD/ : "This vendor usually bills in USD.");
      await pick(user, at, /Sample Cloud/);
      await choose(user, at, "EGP");
      expect(line()).toBeNull(); // no amount yet
      await type(user, at, "Amount", "100");
      expect(line()).toBeVisible();
      await nowOn(at, "EGP");
      await send(user, at, SAVE, sent, { vendor: "v3", amount_minor: 10_000, currency: "EGP" });
      await choose(user, at, "USD");
      expect(line()).toBeNull();
      await choose(user, at, "EGP");
      expect(line()).toBeVisible();
      await pick(user, at, /Sample New/); // it has no usual currency
      expect(line()).toBeNull();
    });

    it("takes the vendor's currency while no amount is typed", async () => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      await pick(user, at, /Sample Cloud/);
      await nowOn(at, "USD");
      await type(user, at, "Amount", "100");
      await send(user, at, SAVE, sent, { vendor: "v3", amount_minor: 10_000, currency: "USD" });
    });

    it("drops a typed rate when the currency is changed by hand", async () => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      await pick(user, at, /Sample Hosting/);
      await type(user, at, "Amount", "100");
      await choose(user, at, "GBP");
      await type(user, at, "Exchange rate", "65");
      await choose(user, at, "USD");
      expect(field(language, at, "Exchange rate")).toHaveValue("");
      await send(user, at, SAVE, sent, { amount_minor: 10_000, currency: "USD" });
      expect(sent.at(-1)).not.toHaveProperty("fx_rate");
    });
  });

  describe("a payment", () => {
    const SAVE = "Record payment";
    const DEALT: Record<string, string[]> = { c1: ["GBP"], c2: ["EGP"], c3: ["GBP"] };
    async function open(user: User, theirs: (id: string) => Response | Promise<Response> = (id) => Response.json({ currencies: DEALT[id] })) {
      const { sent, handler } = server((_request, url) => {
        const id = /^\/api\/finance\/clients\/(c\d)\/(currencies|payments)\/$/.exec(url.pathname);
        if (url.pathname === "/api/clients/") return Response.json(page([{ id: "c1", name: "Demo Client A" }, { id: "c2", name: "Demo Client B" }, { id: "c3", name: "Demo Client C" }]));
        if (_request.method !== "GET" || !id) return undefined;
        return id[2] === "currencies" ? theirs(id[1]!) : Response.json({ results: [], more: false });
      });
      renderPart(<In language={language}><RecordPaymentButton /></In>, as(language, "finance.view", "finance.record_payment", "clients.view"), handler);
      await user.click(await screen.findByRole("button", { name: /^(Record payment|تسجيل دفعة|سجّل دفعة)$/ }));
      const at = await screen.findByRole("dialog");
      await nowOn(at, "EGP");
      await chooseOption(user, field(language, at, "What it is for"), say(language, "Upfront order"));
      await user.click(within(at).getByRole("radio", { name: say(language, "InstaPay") }));
      await user.click(within(at).getByLabelText(currencyBox(language, "Received on")));
      await pickDay(user, document.querySelector<HTMLElement>("button[data-day]:not([disabled])")!.dataset.day!);
      return { sent, at };
    }
    const client = (user: User, at: HTMLElement, name: string) => chooseOption(user, field(language, at, "Client"), name);
    /** GBP is offered once the client's own currencies are read. */
    const pounds = async (user: User, at: HTMLElement) => {
      await waitFor(async () => expect(await offeredBy(user, field(language, at, "Currency"))).toHaveLength(3));
      await choose(user, at, "GBP");
    };

    it.each(["client first", "amount first"])("asks when the next client does not deal in it: %s", async (order) => {
      const user = userEvent.setup();
      const { sent, at } = await open(user);
      if (order === "amount first") await type(user, at, "Amount", "100");
      await client(user, at, "Demo Client A");
      await pounds(user, at);
      if (order === "client first") await type(user, at, "Amount", "100");
      await type(user, at, "Rate to EGP", "65");
      await client(user, at, "Demo Client B");
      await asks(at, SAVE, "Rate to EGP");
      await choose(user, at, "USD");
      expect(field(language, at, "Rate to EGP")).toHaveValue("");
      await type(user, at, "Rate to EGP", "50");
      await send(user, at, SAVE, sent, { amount_minor: 10_000, currency: "USD", fx_rate: "50" });
    });

    it("keeps it, with its rate, for a client who deals in it too, and saving waits until that is read", async () => {
      const user = userEvent.setup();
      let arrive = () => {};
      const late = new Promise<void>((resolve) => { arrive = resolve; });
      const { sent, at } = await open(user, (id) => (id === "c3" ? late.then(() => Response.json({ currencies: ["GBP"] })) : Response.json({ currencies: DEALT[id] })));
      await client(user, at, "Demo Client A");
      await pounds(user, at);
      await type(user, at, "Amount", "100");
      await type(user, at, "Rate to EGP", "65");
      await client(user, at, "Demo Client C");
      expect(save(at, SAVE)).toBeDisabled();
      expect(field(language, at, "Currency")).toHaveTextContent("GBP");
      arrive();
      await waitFor(() => expect(save(at, SAVE)).toBeEnabled());
      await send(user, at, SAVE, sent, { amount_minor: 10_000, currency: "GBP", fx_rate: "65" });
    });

    it("asks when the next client's currencies cannot be read", async () => {
      const user = userEvent.setup();
      const { at } = await open(user, (id) => (id === "c1" ? Response.json({ currencies: ["GBP"] }) : apiError(500, "server_error")));
      await client(user, at, "Demo Client A");
      await pounds(user, at);
      await type(user, at, "Amount", "100");
      await client(user, at, "Demo Client B");
      await asks(at, SAVE, "Rate to EGP");
    });

    it("drops a typed rate when the currency is changed by hand", async () => {
      const user = userEvent.setup();
      const { at } = await open(user);
      await client(user, at, "Demo Client A");
      await type(user, at, "Amount", "100");
      await pounds(user, at);
      await type(user, at, "Rate to EGP", "65");
      await choose(user, at, "USD");
      expect(field(language, at, "Rate to EGP")).toHaveValue("");
    });
  });

  // nothing but the person changes the currency of these: what is sent is the pair on the screen
  it.each([
    ["a server's cost", "Amount", { cost_amount: "100", cost_currency: "USD" }],
    ["a plan's price", "Cost / month", { monthly_price_minor: 10_000, currency: "USD" }],
    ["a new version of a contract", "Base fee per month", { base_fee_minor: 10_000, currency: "USD" }],
  ].flatMap(([name, amount, body]) => ["amount first", "currency first"].map((order) => [name, order, amount, body] as [string, string, string, object])))("%s sends the amount in the currency shown: %s", async (name, order, amount, body) => {
    const user = userEvent.setup();
    const { sent, handler } = server();
    const form = FORMS[name]!;
    const at = await form.open(user, language, handler);
    await nowOn(at, "GBP");
    if (name === "a new version of a contract") await form.ready!(user, at, language);
    if (order === "amount first") await type(user, at, amount, "100");
    await choose(user, at, "USD");
    if (order === "currency first") await type(user, at, amount, "100");
    await send(user, at, form.save, sent, body);
  });

  it.each(["billing first", "currency first"])("a vendor sends the currency picked: %s", async (order) => {
    const user = userEvent.setup();
    const { sent, handler } = server();
    const at = await FORMS["a vendor"]!.open(user, language, handler);
    if (order === "currency first") await choose(user, at, "USD");
    await user.click(within(at).getByRole("radio", { name: say(language, "Yearly") }));
    if (order === "billing first") await choose(user, at, "USD");
    await send(user, at, "Save vendor", sent, { currency: "USD", billing: "yearly" });
  });

  it.each([
    ["price", { monthly_price_minor: 70_000, currency: "USD" }],
    ["currency", { monthly_price_minor: 500, currency: "EGP" }],
  ] as const)("a plan whose %s this person changed never takes half of someone else's price", async (changed, body) => {
    const user = userEvent.setup();
    const theirs = { ...PLAN, monthly_price_minor: 900, currency: "GBP", version: 2 };
    const mine = { ...PLAN, currency: "USD" };
    const { sent, handler } = server((request, url) => (request.method === "PATCH" ? apiError(409, "stale_version", { version: 2, current: theirs })
      : url.pathname === "/api/catalogs/" ? Response.json({ providers: [row("Contabo", { id: "p1", is_default: true })], plans: [mine], regions: [] }) : undefined));
    const at = await FORMS["a plan's price"]!.open(user, language, handler);
    if (changed === "price") await type(user, at, "Cost / month", "700");
    else await choose(user, at, "EGP");
    await send(user, at, "Save the plan", sent, { version: 1, ...body });
    await waitFor(() => expect(save(at, "Save the plan")).toBeEnabled());
    await send(user, at, "Save the plan", sent, { version: 2, ...body });
  });

  it("a plan's price waits for a currency when the hidden one it was in is no longer the plan's", async () => {
    const user = userEvent.setup();
    const theirs = { ...PLAN, currency: "EGP", version: 2 };
    const { sent, handler } = server((request) => (request.method === "PATCH" ? apiError(409, "stale_version", { version: 2, current: theirs }) : undefined));
    const at = await FORMS["a plan's price"]!.open(user, language, handler);
    await type(user, at, "Cost / month", "700");
    await send(user, at, "Save the plan", sent, { version: 1, monthly_price_minor: 70_000, currency: "GBP" });
    expect(await within(at).findByText(ASK)).toBeVisible();
    expect(field(language, at, "Cost / month")).toHaveValue("700");
    expect(save(at, "Save the plan")).toBeDisabled();
    await choose(user, at, "USD");
    await send(user, at, "Save the plan", sent, { version: 2, monthly_price_minor: 70_000, currency: "USD" });
  });

  describe("a contract", () => {
    const FEE = "Base fee per month";
    const DEALT: Record<string, string[]> = { c1: ["GBP"], c2: [] };
    const dealt = (url: URL) => {
      const id = /^\/api\/finance\/clients\/(c\d)\/currencies\/$/.exec(url.pathname)?.[1];
      return id ? Response.json({ currencies: DEALT[id] }) : url.pathname === "/api/clients/" ? Response.json(page([{ id: "c1", name: "Demo Client A" }, { id: "c2", name: "Demo Client B" }])) : undefined;
    };
    const own = (user: User, at: HTMLElement) => waitFor(async () => expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD", "GBP"]));

    it.each(["client first", "fee first"])("a new one may be in a hidden currency its client deals in, and asks when the client changes: %s", async (order) => {
      const user = userEvent.setup();
      const { sent, handler } = server((_request, url) => dealt(url));
      renderPart(<In language={language}><NewContractDialog /></In>, as(language, "finance.view", "finance.manage", "clients.view"), handler);
      await press(user, language, "New contract");
      const at = await screen.findByRole("dialog");
      await nowOn(at, "EGP");
      expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]);
      if (order === "fee first") await type(user, at, FEE, "100");
      await chooseOption(user, field(language, at, "Client"), "Demo Client A");
      await own(user, at);
      await choose(user, at, "GBP");
      if (order === "client first") await type(user, at, FEE, "100");
      await type(user, at, "Contract number", "A-9");
      await type(user, at, "Plan", "Standard");
      await user.click(within(at).getByLabelText(currencyBox(language, "First version starts on")));
      await pickDay(user, document.querySelector<HTMLElement>("button[data-day]:not([disabled])")!.dataset.day!);
      await chooseOption(user, field(language, at, "Commission terms"), say(language, "No commission terms"));
      await send(user, at, "Record contract", sent, { client: "c1", first_version: { base_fee_minor: 10_000, currency: "GBP" } });
      await chooseOption(user, field(language, at, "Client"), "Demo Client B");
      expect(await within(at).findByText(ASK)).toBeVisible();
      expect(field(language, at, FEE)).toHaveValue("100");
      expect(save(at, "Record contract")).toBeDisabled();
      expectNames(await offeredBy(user, field(language, at, "Currency")), language, ["EGP", "USD"]);
      await choose(user, at, "USD");
      await send(user, at, "Record contract", sent, { client: "c2", first_version: { base_fee_minor: 10_000, currency: "USD" } });
    });

    it.each([
      ["an earlier version", ["GBP", "EGP"], []],
      ["the client's payments", ["EGP"], ["GBP"]],
    ] as const)("a new version may go back to a hidden currency of %s", async (_name, versions, dealtIn) => {
      const user = userEvent.setup();
      const { sent, handler } = server((_request, url) => {
        if (url.pathname === "/api/finance/clients/c1/currencies/") return Response.json({ currencies: dealtIn });
        if (url.pathname === "/api/finance/contracts/") return Response.json({ results: [{ ...CONTRACT, versions: versions.map((currency, index) => ({ ...CONTRACT.versions[0], id: `v${index}`, version: index + 1, currency })) }] });
        return undefined;
      });
      const at = await FORMS["a new version of a contract"]!.open(user, language, handler);
      await nowOn(at, "EGP");
      await own(user, at);
      await FORMS["a new version of a contract"]!.ready!(user, at, language);
      await choose(user, at, "GBP");
      await send(user, at, "Record version", sent, { currency: "GBP" });
    });
  });

  it.each(["From currency", "To currency"] as const)("an exchange rate is typed again after its \"%s\" changes", async (side) => {
    const user = userEvent.setup();
    const { sent, handler } = server();
    const form = FORMS["an exchange rate"]!;
    const at = await form.open(user, language, handler);
    await form.ready!(user, at, language);
    const rate = within(at).getByRole("textbox", { name: say(language, "Rate · section") });
    expect(rate).toHaveValue("60");
    await choose(user, at, "USD", side);
    expect(rate).toHaveValue("");
    await user.type(rate, "50");
    await send(user, at, form.save, sent, { from_currency: side === "From currency" ? "USD" : "GBP", to_currency: side === "From currency" ? "EGP" : "USD", rate: "50" });
  });
});
