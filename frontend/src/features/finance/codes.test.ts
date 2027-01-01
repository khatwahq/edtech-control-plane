import { crmErrorText } from "@/features/crm/codes";
import { AI_AR, refusal } from "@/features/khatwa-ai/text";
import { BOARD_AR } from "@/i18n/designBoards";
import { readFrontendFile, readSources } from "@/test/files";

import {
  CONFLICT_REFUSAL_TEXT, DUPLICATE_REASON_TEXT, SEND_REFUSAL_TEXT, sendErrorText, FINANCE_REFUSAL_TEXT, FX_REFUSAL_TEXT, fxErrorText, INVOICE_REFUSAL_TEXT, INVOICE_STATUS_TEXT, LINE_KIND_TEXT,
  METHOD_TEXT, PAYMENT_KIND_TEXT, PAYMENT_REFUSAL_TEXT, VOID_REASON_TEXT, conflictErrorText, financeErrorText, invoiceErrorText,
  isDuplicateWarning, labelOf, paymentErrorText,
} from "./codes";
import { expenseErrorKey } from "./expenses/codes";
import { COUNT_SOURCE_TEXT, MODEL_TEXT, CONTRACT_MODELS, NEW_MODELS } from "./format";

/** finance's codes, read from the backend (CI checks out the whole repository; npm test runs in frontend/). */
const SERVICES = readFrontendFile("../backend/finance/services.py");
const SETTINGS = readFrontendFile("../backend/finance/finance_settings.py");
const EXCEPTIONS = readFrontendFile("../backend/finance/exceptions.py");
const MODELS = readFrontendFile("../backend/finance/models.py");
const CORRECTIONS = readFrontendFile("../backend/finance/corrections.py");

function refusalCodes(text: string): string[] {
  return [...text.matchAll(/\b(?:AuditedConflict|Conflict|Forbidden|Invalid|NotFound|VersionRequired)\([\s\S]*?,\s*"([a-z_]+)",?\s*\)/g)].map((match) => match[1]!);
}

function choices(text: string, start: RegExp): string[] {
  const from = text.search(start);
  expect(from).toBeGreaterThanOrEqual(0);
  const rest = text.slice(from);
  const block = rest.slice(0, rest.search(/\n\n/));
  return [...block.matchAll(/^\s+[A-Z_0-9]+ = "([a-z_0-9]+)"/gm)].map((match) => match[1]!);
}

describe("finance codes in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(SERVICES)).toEqual(expect.arrayContaining(["commission_model_retired", "version_overlap", "no_default_terms", "invalid_bands"]));
    expect(refusalCodes(SETTINGS)).toEqual(expect.arrayContaining(["invalid_days", "invalid_currency", "version_required"]));
    expect(EXCEPTIONS).toContain('"stale_version"');
  });

  it("covers every refusal of the contract and Settings writes", () => {
    const codes = [...refusalCodes(SERVICES), ...refusalCodes(SETTINGS), ...refusalCodes(EXCEPTIONS), "stale_version", "version_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(FINANCE_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("names every commission model and student count, and offers no retired model for new terms, a fixed amount per order only on a contract", () => {
    const models = choices(MODELS, /class Model\(models\.TextChoices\):\n\s+PERCENT/);
    expect(models).toEqual(expect.arrayContaining(["percent", "flat", "tiered", "hybrid", "student_band", "per_order"]));
    expect(models.filter((model) => !Object.hasOwn(MODEL_TEXT, model))).toEqual([]);
    expect([...NEW_MODELS].sort()).toEqual(models.filter((model) => !["tiered", "per_order"].includes(model)).sort());
    expect([...CONTRACT_MODELS].sort()).toEqual(models.filter((model) => model !== "tiered").sort());
    const sources = choices(MODELS, /class CountSource\(/);
    expect(sources).toEqual(["active_30d", "students_total"]);
    expect(sources.filter((source) => !Object.hasOwn(COUNT_SOURCE_TEXT, source))).toEqual([]);
  });

  it("writes each refusal in words, never the code", () => {
    for (const [code, text] of Object.entries(FINANCE_REFUSAL_TEXT)) {
      if (code.includes("_")) expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
    expect(financeErrorText({ status: 400, code: "something_new", message: "Server words.", fields: {} })).toBe("Server words.");
    expect(financeErrorText({ status: 400, code: "constructor", message: "Server words.", fields: {} })).toBe("Server words.");
  });
});

/**
 * No default rate (design/finance.md §3.3, backend tests/finance/test_no_default_rate.py): the panel never writes a
 * rate, a fee, a minimum or a band rate of its own. A rate-named value is never set from a number written in the code.
 */
const RATE_DEFAULT = /\b(rate|rate_bp|minimum|minimum_minor|fee|base_fee_minor|cap_minor|bp)\s*[:=]\s*["'`]?\d/;

export function rateDefaults(text: string): number[] {
  return text.split("\n").flatMap((line, index) => (RATE_DEFAULT.test(line) ? [index + 1] : []));
}

describe("no default rate in the finance screens", () => {
  const shipped = readSources([".ts", ".tsx"]).filter(([file]) => file.startsWith("src/features/finance/") && !/\.test\.tsx?$/.test(file));

  it("scans the finance sources, and the scan bites", () => {
    expect(shipped.length).toBeGreaterThanOrEqual(6);
    expect(rateDefaults('const draft = { rate: "7.5" };\nminimum_minor: 100,\nconst ok = { from: "1", rate: "" };')).toEqual([1, 2]);
  });

  it("finds none", () => {
    expect(shipped.flatMap(([file, text]) => rateDefaults(text).map((line) => `${file}:${line}`))).toEqual([]);
  });
});

/** (FQ12) The conflict resolution's codes, read from the backend (CI checks out the whole repository). */
const SERVICE = readFrontendFile("../backend/finance/conflicts.py");


describe("conflict refusals in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(SERVICE)).toEqual(expect.arrayContaining(["conflict_outdated", "conflict_closed", "unknown_choice"]));
    expect(EXCEPTIONS).toContain('"stale_version"');
  });

  it("covers every refusal of the resolution", () => {
    const codes = [...refusalCodes(SERVICE), "stale_version"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(CONFLICT_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("says conflict_outdated and stale_version each in their own words, and falls back for the rest", () => {
    expect(conflictErrorText({ status: 409, code: "conflict_outdated" })).toMatch(/newer version/);
    expect(conflictErrorText({ status: 409, code: "stale_version" })).toMatch(/while you were deciding/);
    expect(conflictErrorText({ status: 500, code: "server_error" })).not.toBe("");
  });
});

/** (PR F8) A month's exchange rate's codes, read from the backend. */
const FX = readFrontendFile("../backend/finance/fx.py");

describe("exchange rate refusals in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(FX)).toEqual(expect.arrayContaining(["invalid_rate", "same_currency", "month_in_future", "version_required"]));
  });

  it("covers every refusal of a rate", () => {
    const codes = [...refusalCodes(FX), "stale_version", "step_up_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(FX_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("writes each in words, and falls back for the rest", () => {
    for (const [code, text] of Object.entries(FX_REFUSAL_TEXT)) {
      if (code.includes("_")) expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
    expect(fxErrorText({ status: 400, code: "something_new", message: "Server words.", fields: {} })).toBe("Server words.");
  });
});

/** (F7a) The invoice and payment writes' codes, and the fixed lists the screens name, read from the backend. */
const INVOICES = readFrontendFile("../backend/finance/invoices.py");
const PAYMENTS = ["finance/payments", "finance/allocations", "finance/payment_fx", "finance/payment_receipts", "finance/payment_receipt_views", "core/receipt_files"].map((name) => readFrontendFile(`../backend/${name}.py`)).join("");

/** A TextChoices class's values, after its docstring if it has one: `start` matches the class line. */
function choiceValues(text: string, start: RegExp): string[] {
  const from = text.search(start);
  expect(from).toBeGreaterThanOrEqual(0);
  const lines = text.slice(from).split("\n").slice(1);
  const values: string[] = [];
  let inDoc = false;
  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith('"""')) {
      inDoc = !(trimmed.length > 3 && trimmed.endsWith('"""')) && !inDoc;
      continue;
    }
    if (inDoc) {
      if (trimmed.endsWith('"""')) inDoc = false;
      continue;
    }
    if (!trimmed) {
      if (values.length) break;
      continue;
    }
    const match = /^[A-Z_0-9]+ = "([a-z_0-9]+)"/.exec(trimmed);
    if (!match) break;
    values.push(match[1]!);
  }
  return values;
}

/** Codes a service picks at run time (`code = "a" if ... else "b"`), which the call pattern above cannot see. */
function pickedCodes(text: string): string[] {
  return [...text.matchAll(/\bcode = "([a-z_]+)" if [^\n]* else "([a-z_]+)"/g)].flatMap((match) => [match[1]!, match[2]!]);
}

describe("invoice and payment refusals in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(INVOICES)).toEqual(expect.arrayContaining(["credit_exceeds_total", "has_credit_notes", "business_numbers_hidden", "issuing_disabled"]));
    expect(pickedCodes(INVOICES)).toEqual(["draft_exists", "already_issued"]);
    expect(refusalCodes(PAYMENTS)).toEqual(expect.arrayContaining(["duplicate_reference", "possible_duplicate", "already_reversed", "note_required", "exceeds_open", "already_cancelled"]));
  });

  it("covers every refusal of the invoice writes", () => {
    const codes = [...refusalCodes(INVOICES), ...refusalCodes(CORRECTIONS), ...pickedCodes(INVOICES), ...refusalCodes(EXCEPTIONS), "stale_version", "step_up_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(INVOICE_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("covers every refusal of the payment writes", () => {
    const codes = [...refusalCodes(PAYMENTS), "step_up_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(PAYMENT_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("writes each in words, never the code, and falls back to the server's words for a new code", () => {
    for (const map of [INVOICE_REFUSAL_TEXT, PAYMENT_REFUSAL_TEXT]) {
      for (const [code, text] of Object.entries(map)) {
        if (code.includes("_")) expect(text).not.toContain(code);
        expect(text).toMatch(/^[A-Z].*\.$/);
      }
    }
    expect(invoiceErrorText({ status: 409, code: "has_credit_notes" })).toMatch(/Credit the rest/);
    expect(paymentErrorText({ status: 409, code: "already_reversed" })).toMatch(/already been reversed/);
    expect(invoiceErrorText({ status: 400, code: "something_new", message: "Server words.", fields: {} })).toBe("Server words.");
    expect(paymentErrorText({ status: 400, code: "toString", message: "Server words.", fields: {} })).toBe("Server words.");
  });

  it("tells the two duplicate warnings from a refusal", () => {
    expect(isDuplicateWarning({ status: 409, code: "duplicate_reference" })).toBe(true);
    expect(isDuplicateWarning({ status: 409, code: "possible_duplicate" })).toBe(true);
    expect(isDuplicateWarning({ status: 409, code: "already_reversed" })).toBe(false);
    expect(isDuplicateWarning(null)).toBe(false);
  });

  it("names every value of finance's fixed lists the screens show", () => {
    const lists: [RegExp, Record<string, string>, string[]][] = [
      [/class Status\(models\.TextChoices\):\n\s+DRAFT = "draft"\n\s+ISSUED/, INVOICE_STATUS_TEXT, ["draft", "issued", "overdue", "void"]],
      [/class VoidReason\(models\.TextChoices\):/, VOID_REASON_TEXT, ["issued_in_error", "wrong_client", "wrong_amount", "other"]],
      [/class Kind\(models\.TextChoices\):\n\s+BASE_FEE/, LINE_KIND_TEXT, ["base_fee", "commission", "adjustment", "charge", "order_credit"]],
      [/class Kind\(models\.TextChoices\):\n\s+PAYMENT/, PAYMENT_KIND_TEXT, ["payment", "refund", "reversal"]],
      [/class Method\(models\.TextChoices\):\n\s+BANK_TRANSFER/, METHOD_TEXT, ["bank_transfer", "instapay", "wallet", "cash", "other"]],
      [/class DuplicateReason\(models\.TextChoices\):/, DUPLICATE_REASON_TEXT, ["separate_payment", "other"]],
    ];
    for (const [start, labels, expected] of lists) {
      const values = choiceValues(MODELS, start);
      expect(values).toEqual(expected);
      expect(Object.keys(labels).sort()).toEqual([...values].sort());
    }
    expect(labelOf(METHOD_TEXT, "carrier_pigeon")).toBe("carrier_pigeon");
    expect(labelOf(METHOD_TEXT, null)).toBe("—");
  });
});

/** (PR F9) An invoice's email: its codes, read from the backend. */
const DELIVERY = readFrontendFile("../backend/finance/delivery.py");

describe("invoice email refusals in plain words", () => {
  it("reads the backend's codes (the scan bites)", () => {
    expect(refusalCodes(DELIVERY)).toEqual(
      expect.arrayContaining(["contacts_hidden", "invalid_contact", "company_name_missing", "invoice_void", "not_issued"]),
    );
  });

  it("covers every refusal of a send, and those of the invoice lookups it shares", () => {
    const codes = [...refusalCodes(DELIVERY), "business_numbers_hidden", "not_found", "step_up_required"];
    expect([...new Set(codes)].filter((code) => !Object.hasOwn(SEND_REFUSAL_TEXT, code))).toEqual([]);
  });

  it("writes each in words, never the code, never an address, and falls back for the rest", () => {
    for (const [code, text] of Object.entries(SEND_REFUSAL_TEXT)) {
      if (code.includes("_")) expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
      expect(text).not.toContain("@");
    }
    expect(sendErrorText({ status: 403, code: "contacts_hidden" })).toMatch(/clients\.view/);
    expect(sendErrorText({ status: 400, code: "something_new", message: "Server words.", fields: {} })).toBe("Server words.");
  });
});

/** The one refusal of a currency that is not on the list (backend core/currencies.py), the same for every form of money. */
const CURRENCIES = readFrontendFile("../backend/core/currencies.py");

describe("a currency that is not on the list", () => {
  it("is said by every form in the same words, in English and Arabic", () => {
    const code = /^CODE = "([a-z_]+)"$/m.exec(CURRENCIES)![1]!;
    // the server may still call the tab by its old name; the panel says the name in its menu
    const sentence = /^MESSAGE = "(.+)"$/m.exec(CURRENCIES)![1]!.replace("Settings, Catalogs", "Settings, Lists");
    for (const say of [financeErrorText, fxErrorText, invoiceErrorText, paymentErrorText, expenseErrorKey, crmErrorText, refusal]) {
      expect(say({ status: 400, code })).toBe(sentence);
    }
    for (const arabic of [BOARD_AR, AI_AR]) expect(arabic[sentence]).toMatch(/[\u0600-\u06ff]/);
  });
});
