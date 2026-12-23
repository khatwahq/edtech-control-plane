import type { AuditEvent } from "@/features/audit/auditApi";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";

/** A feed line: the action in words (the catalog's label; Egyptian Arabic by key), never the raw `area.event` key unless nothing else is known. */
export function activityText(event: Pick<AuditEvent, "action" | "action_label">, language: "en" | "ar"): string {
  if (language === "ar" && Object.hasOwn(AUDIT_ACTION_AR, event.action)) return AUDIT_ACTION_AR[event.action]!;
  return event.action_label ?? event.action;
}
