import { Archive, Clock, FileKey, type LucideIcon, PackageCheck, Receipt, Server, TriangleAlert } from "lucide-react";

import { DeploymentsIcon } from "@/components/layout/boardIcons";
import type { BadgeTone } from "@/components/ui/status-badge";
import type { Severity } from "@/features/alerts/alertsApi";
import { ALERT_KIND_TITLES } from "@/i18n/alertKinds";
import type { Language } from "@/i18n";

import type { InboxItem } from "./inboxApi";

export const TONE: Record<Severity, BadgeTone> = { critical: "bad", warning: "warn", info: "neutral" };
export const TILE: Record<Severity, string> = { critical: "bg-bad-tint text-bad", warning: "bg-warn-tint text-warn-text", info: "bg-track text-t2" };

/** What happened, in the reader's language. A kind this page does not know yet shows the server's own sentence. */
export function titleOf(item: InboxItem, language: Language): string {
  if (item.kind === "finance.invoice_overdue" && item.invoice) {
    return language === "ar" ? `الفاتورة ${item.invoice.number} متأخرة` : `Invoice ${item.invoice.number} is overdue`;
  }
  return Object.hasOwn(ALERT_KIND_TITLES, item.kind) ? ALERT_KIND_TITLES[item.kind]![language] : item.text;
}

/** To whom it happened: the client, else the server, else the vendor; "" when it is the panel's own or not this person's to read. */
export function subjectOf(item: InboxItem): string {
  return item.client?.name ?? item.server?.name ?? item.vendor?.name ?? item.subject_name ?? "";
}

const ICONS: [RegExp, LucideIcon][] = [
  [/^(finance\.(invoice_overdue|suspension_proposal)|health\.down|rule\.db_down)$/, TriangleAlert],
  [/^(renewal\.due|finance\.vendor_due|finance\.report_missing)$/, Clock],
  [/^(finance|aireviewer)\./, Receipt],
  [/^(backup|env_backup)\.|^rule\.backup/, Archive],
  [/^deploy(ment)?\./, DeploymentsIcon],
  [/^features\./, FileKey],
  [/^(release|panel)\./, PackageCheck],
  [/^(clients|notifications|ingest)\./, TriangleAlert],
];

export function iconOf(item: InboxItem): LucideIcon {
  return ICONS.find(([kinds]) => kinds.test(item.kind))?.[1] ?? Server;
}
