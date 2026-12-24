import type { AuditEvent } from "@/features/audit/auditApi";
import type { Payment } from "@/features/finance/financeApi";
import { formatMinorUnits } from "@/features/finance/format";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";

type Lang = "en" | "ar";

/** What a line may know besides the event: the client's payments (only when the viewer may read them). */
export interface ActivityContext {
  payments?: readonly Payment[] | null;
  /** True when the payments list is cut short, so "first payment" cannot be told. */
  paymentsMore?: boolean;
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
    const values = { number: detail(event, "number"), name: detail(event, "label") || detail(event, "name"), tag: detail(event, "tag") };
    const needed = [...line[0].matchAll(/\{(\w+)\}/g)].map((m) => m[1]!);
    if (needed.every((key) => values[key as keyof typeof values])) return fill(line[language === "ar" ? 1 : 0], values);
    if (action === "servers.created" || action === "crm.prospect_converted") return fill(line[language === "ar" ? 1 : 0].replace(/ · \{name\}$/, ""), values);
  }
  if (language === "ar" && Object.hasOwn(AUDIT_ACTION_AR, action)) return AUDIT_ACTION_AR[action]!;
  return event.action_label ?? action;
}
