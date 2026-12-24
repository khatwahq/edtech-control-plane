import type { AuditEvent } from "@/features/audit/auditApi";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";

type Words = Record<string, { en: string; ar: string }>;

/** The field names the catalog allows in `details.fields` of a client edit and a contact edit (backend fleet/services.py), in words. */
const FIELD_WORDS: Words = {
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
function changedFields(event: Pick<AuditEvent, "action"> & Partial<Pick<AuditEvent, "details">>, language: "en" | "ar"): string[] {
  if (!WITH_FIELDS.has(event.action)) return [];
  const fields = (event.details as { fields?: unknown } | null | undefined)?.fields;
  if (!Array.isArray(fields)) return [];
  return fields.flatMap((name) => (typeof name === "string" && Object.hasOwn(FIELD_WORDS, name) ? [FIELD_WORDS[name]![language]] : []));
}

/**
 * A feed line: the action in words (Egyptian Arabic by key; the catalog's label otherwise; never the raw `area.event` key
 * unless nothing else is known), and for a client or contact edit WHAT changed: the field names, never the values.
 */
export function activityText(event: Pick<AuditEvent, "action" | "action_label"> & Partial<Pick<AuditEvent, "details">>, language: "en" | "ar"): string {
  const base = language === "ar" && Object.hasOwn(AUDIT_ACTION_AR, event.action) ? AUDIT_ACTION_AR[event.action]! : event.action_label ?? event.action;
  const fields = changedFields(event, language);
  return fields.length === 0 ? base : `${base}: ${fields.join(language === "ar" ? "، " : ", ")}`;
}
