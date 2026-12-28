import type { Deployment } from "@/features/deployments/deploymentsApi";
import type { BadgeTone } from "@/components/ui/status-badge";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";

import { amountOf } from "../serversBoardData";
import type { ServerActivityItem } from "./serverPageApi";

type Lang = "en" | "ar";

/** "3.8 GB"; the size alone, in the largest unit that keeps it above one. */
export function sizeOf(bytes: number): string {
  for (const [unit, scale] of [["TB", 2 ** 40], ["GB", 2 ** 30], ["MB", 2 ** 20], ["KB", 2 ** 10]] as const) if (bytes >= scale) return `${Number((bytes / scale).toFixed(1))} ${unit}`;
  return `${Math.round(bytes)} B`;
}

/** A length of time in its two largest units: "41 days 6 h", "3 ساعات، 12 دقيقة". */
export function lasted(seconds: number, language: Lang): string {
  const minutes = Math.max(1, Math.floor(seconds / 60));
  const parts: [number, "day" | "hour" | "minute"][] = [[Math.floor(minutes / 1440), "day"], [Math.floor(minutes / 60) % 24, "hour"], [minutes % 60, "minute"]];
  const first = parts.findIndex(([n]) => n > 0);
  return parts.slice(first, first + 2).filter(([n]) => n > 0).map(([n, unit]) => amountOf(n, unit, language)).join(language === "ar" ? "، " : " ");
}

/** The places a provider names ("EU · Nuremberg", "European Union"), longest first; a name that is not here stays as it came. */
const PLACES_AR: [RegExp, string][] = ([
  ["European Union", "أوروبا"], ["United Kingdom", "بريطانيا"], ["United States", "أمريكا"], ["Nuremberg", "نورمبرج"], ["Germany", "ألمانيا"], ["Frankfurt", "فرانكفورت"], ["Dusseldorf", "دوسلدورف"], ["Düsseldorf", "دوسلدورف"],
  ["Munich", "ميونخ"], ["Falkenstein", "فالكنشتاين"], ["Helsinki", "هلسنكي"], ["Lauterbourg", "لوتربورج"], ["Singapore", "سنغافورة"], ["Australia", "أستراليا"], ["Portsmouth", "بورتسموث"], ["St. Louis", "سانت لويس"], ["New York", "نيويورك"],
  ["Seattle", "سياتل"], ["Sydney", "سيدني"], ["London", "لندن"], ["Mumbai", "مومباي"], ["Tokyo", "طوكيو"], ["Japan", "اليابان"], ["India", "الهند"], ["Europe", "أوروبا"], ["Central", "الوسط"], ["East", "الشرق"], ["West", "الغرب"], ["Asia", "آسيا"],
  ["EU", "أوروبا"], ["UK", "بريطانيا"], ["US", "أمريكا"],
] as const).map(([en, ar]) => [new RegExp(`(?<![A-Za-z-])${en.replace(".", "\\.")}(?![A-Za-z-])`, "g"), ar]);

/** Where the server stands, in the reader's language. */
export function regionText(region: string, language: Lang): string {
  return language === "ar" ? PLACES_AR.reduce((text, [place, ar]) => text.replace(place, ar), region) : region;
}

/** Whether an outside check (one a minute) is still worth believing: three of its intervals, as the backend counts it. */
export const isRecent = (at: string | null, now: string) => at !== null && new Date(now).getTime() - new Date(at).getTime() <= 180_000;

/** "4:12", minutes and seconds; null while it runs or when it never started. */
export function clockOf(started: string | null, finished: string | null): string | null {
  if (!started || !finished) return null;
  const seconds = Math.max(0, Math.round((new Date(finished).getTime() - new Date(started).getTime()) / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

const RESULT: Record<string, [BadgeTone, string]> = {
  verified: ["ok", "Done"], verified_rolled_back: ["warn", "Rolled back"],
  dry_run_failed: ["bad", "Failed"], failed_nothing_changed: ["bad", "Failed"], failed_after_migrate: ["bad", "Failed"], blocked_by_migration_gate: ["bad", "Failed"], degraded: ["bad", "Failed"],
  unknown: ["bad", "Needs a look"], needs_human: ["bad", "Needs a look"], cancelled: ["neutral", "Cancelled"], expired: ["neutral", "Expired · state"], reconciled: ["neutral", "Settled"], closed: ["neutral", "Settled"],
  awaiting_confirmation: ["warn", "Waiting for confirmation"], approved: ["warn", "Waiting for confirmation"],
};
/** A deployment's state in one short word; anything else is still on its way. */
export const resultOf = (deployment: Pick<Deployment, "state">): [BadgeTone, string] => RESULT[deployment.state] ?? ["blue", "In progress"];

/** One line of the activity feed, in words: the backup runs, a deployed version, then the audit log's own sentence. */
export function activityLine(item: ServerActivityItem, language: Lang): string {
  const ar = language === "ar";
  const { params } = item;
  if (item.code === "backup.finished") {
    const nightly = params.kind === "nightly";
    const kind = ar ? (nightly ? "النسخة الاحتياطية الليلية" : params.kind === "offsite" ? "النسخة اللي خارج السيرفر" : "النسخة اللي قبل النشر") : nightly ? "The nightly backup" : params.kind === "offsite" ? "The off-site copy" : "The backup before a deploy";
    if (!params.ok) return ar ? `${kind} فشلت.` : `${kind} failed.`;
    const size = typeof params.size_bytes === "number" ? sizeOf(params.size_bytes) : "";
    return ar ? `${kind} خلصت${size ? `: \u2068${size}\u2069` : ""}.` : `${kind} finished${size ? `: ${size}` : ""}.`;
  }
  const tag = typeof params.tag === "string" ? params.tag : "";
  // without the audit log's words, the key's own: "Server host key changed"
  const words = item.action_label ?? item.code.replace(/[._]/g, " ");
  const said = ar ? AUDIT_ACTION_AR[item.code] ?? item.code : words.charAt(0).toUpperCase() + words.slice(1);
  return tag ? `${said} · \u2068${tag}\u2069` : said;
}
