import type { AuditEvent } from "@/features/audit/auditApi";
import type { Payment } from "@/features/finance/financeApi";
import { formatMinorUnits } from "@/features/finance/format";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";

type Lang = "en" | "ar";

type Words = Record<string, { en: string; ar: string }>;

/** The field names the catalog allows in `details.fields` of a client edit and a contact edit (backend fleet/services.py), in words. */
export const FIELD_WORDS: Words = {
  name: { en: "Name", ar: "الاسم" },
  kind: { en: "Type", ar: "النوع" },
  status: { en: "Status", ar: "الحالة" },
  support_policy: { en: "Support policy", ar: "سياسة الدعم" },
  support_until: { en: "Support until", ar: "الدعم لحد" },
  contract_start: { en: "Contract start", ar: "بداية العقد" },
  contract_end: { en: "Contract end", ar: "نهاية العقد" },
  notes: { en: "Notes", ar: "الملاحظات" },
  domain: { en: "Domain", ar: "الدومين" },
  support_whatsapp_url: { en: "Support WhatsApp group", ar: "جروب واتساب الدعم" },
  email: { en: "Email", ar: "الإيميل" },
  phone: { en: "Phone", ar: "التليفون" },
  role_label: { en: "Role", ar: "الدور" },
};
const WITH_FIELDS = new Set(["clients.updated", "clients.contact_updated"]);

/** The changed field names of an edit event, as words; empty when the event names none (an older event, or an unknown name is skipped). */
function changedFields(event: Pick<AuditEvent, "action"> & Partial<Pick<AuditEvent, "details">>, language: Lang): string[] {
  if (!WITH_FIELDS.has(event.action)) return [];
  const fields = (event.details as { fields?: unknown } | null | undefined)?.fields;
  if (!Array.isArray(fields)) return [];
  return fields.flatMap((name) => (typeof name === "string" && Object.hasOwn(FIELD_WORDS, name) ? [FIELD_WORDS[name]![language]] : []));
}

/** What a line may know besides the event: the client's payments (only when the viewer may read them). */
export interface ActivityContext {
  payments?: readonly Payment[] | null;
  /** True when the payments list is cut short, so "first payment" cannot be told. */
  paymentsMore?: boolean;
  /** The client's servers (id and label), to name the server a deploy line is about. */
  servers?: readonly { id: string; label: string }[] | null;
}

const AREAS = {
  money: (action: string) => action.startsWith("finance.") || action.includes("payment"),
  platform: (action: string) => /^(servers?|deployment|releases?|features|domain)\./.test(action),
  people: (action: string) => /^(users|roles|grants)\./.test(action) || action.startsWith("clients.contact"),
} as const;
export type Area = keyof typeof AREAS;

/** The board's chip an action belongs to, by the part of its key before the dot; null when it is in none (only "All" shows it). */
export function areaOf(action: string): Area | null {
  return (Object.keys(AREAS) as Area[]).find((area) => AREAS[area](action)) ?? null;
}

const str = (value: unknown): string => (typeof value === "string" ? value.trim() : "");
const detail = (event: { details?: unknown }, key: string): string => {
  const details = event.details;
  return typeof details === "object" && details !== null && !Array.isArray(details) ? str((details as Record<string, unknown>)[key]) : "";
};

/** "30,000" for EGP 30,000.00; the Arabic board writes the pound as «ج.م». */
function amountOf(payment: Payment, language: Lang): string {
  const whole = formatMinorUnits(payment.amount_minor, payment.exponent).replace(/\.0+$/, "");
  return language === "ar" && payment.currency === "EGP" ? `${whole} ج.م` : `${payment.currency} ${whole}`;
}

const fill = (template: string, values: Record<string, string>) => template.replace(/\{(\w+)\}/g, (_, key: string) => values[key] ?? "");

/** The board's own wording for the actions it draws (English / Egyptian Arabic), with `{placeholders}` for what the event carries. */
const BOARD_LINES: Record<string, [string, string]> = {
  "finance.invoice_overdue": ["Invoice {number} became overdue", "الفاتورة {number} بقت متأخرة"],
  "crm.prospect_converted": ["Lead converted to client", "العميل المحتمل بقى عميل"],
  "servers.created": ["Server created · {name}", "اتعمل سيرفر · {name}"],
  "deployment.verified": ["Deployed {tag}", "اتنشر {tag}"],
};
/** The board's deploy line names the server: "bluebird-staging-1 deployed v1.3.1". Used when the server is known. */
const DEPLOY_ON: [string, string] = ["{name} deployed {tag}", "{name} اتنشر عليه {tag}"];

/**
 * A feed line: the action in words, never the raw `area.event` key unless nothing else is known. The board's wording for
 * the actions it draws (with the invoice number, a payment's amount, a release tag when the event carries them), then the
 * catalog's Egyptian sentence by key in Arabic, then the catalog's English label.
 */
export function activityText(event: Pick<AuditEvent, "action" | "action_label"> & { details?: unknown }, language: Lang, context: ActivityContext = {}): string {
  const { action } = event;
  if (action === "finance.payment_recorded") {
    const id = detail(event, "payment_id");
    const payment = id ? context.payments?.find((row) => row.id === id) : undefined;
    if (payment) {
      const paid = context.payments!.filter((row) => row.kind === "payment");
      const first = !context.paymentsMore && paid.every((row) => row.recorded_at >= payment.recorded_at);
      const amount = amountOf(payment, language);
      return language === "ar" ? `${first ? "اتسجلت أول دفعة" : "اتسجلت دفعة"} · ${amount}` : `${first ? "First payment recorded" : "Payment recorded"} · ${amount}`;
    }
  }
  const line = Object.hasOwn(BOARD_LINES, action) ? BOARD_LINES[action] : undefined;
  if (line) {
    const serverId = detail(event, "server_id");
    const known = serverId ? context.servers?.find((row) => row.id === serverId)?.label : undefined;
    const values = { number: detail(event, "number"), name: detail(event, "label") || detail(event, "name") || known || "", tag: detail(event, "tag") };
    if (action === "deployment.verified" && values.name && values.tag) return fill(DEPLOY_ON[language === "ar" ? 1 : 0], values);
    const needed = [...line[0].matchAll(/\{(\w+)\}/g)].map((m) => m[1]!);
    if (needed.every((key) => values[key as keyof typeof values])) return fill(line[language === "ar" ? 1 : 0], values);
    if (action === "servers.created" || action === "crm.prospect_converted") return fill(line[language === "ar" ? 1 : 0].replace(/ · \{name\}$/, ""), values);
  }
  const base = language === "ar" && Object.hasOwn(AUDIT_ACTION_AR, action) ? AUDIT_ACTION_AR[action]! : event.action_label ?? action;
  const fields = changedFields(event, language); // a client or contact edit also says WHAT changed: the field names, never the values
  return fields.length === 0 ? base : `${base}: ${fields.join(language === "ar" ? "، " : ", ")}`;
}
