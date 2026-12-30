import type { FilledText } from "@/pages/designV2/useBoardText";

import type { LineFill } from "../kit/tones";

/** The colours of up to six parts, in the boards' order. */
const FILLS: LineFill[] = ["blue", "blue2", "blue3", "grey", "ink", "pale"];
const SHOWN = 5;

export interface Part { key: string; name: string; count: number }

/** The largest parts with a colour each; when there are more than six, the rest are one part. */
export function parts<T extends Part>(rows: T[], rest: string): (Part & { fill: LineFill; members: T[] })[] {
  const sorted = [...rows].sort((a, b) => b.count - a.count);
  const shown = sorted.length > FILLS.length ? sorted.slice(0, SHOWN) : sorted;
  const others = sorted.slice(shown.length);
  return [
    ...shown.map((row, index) => ({ key: row.key, name: row.name, count: row.count, fill: FILLS[index]!, members: [row] })),
    ...(others.length > 0 ? [{ key: "rest", name: rest, count: others.reduce((sum, row) => sum + row.count, 0), fill: FILLS[SHOWN]!, members: others }] : []),
  ];
}

/** Our own kinds of plan, in the words of the finance pages. A lead's package comes as its name only. */
const PLAN_KINDS: Record<string, string> = { lifetime: "Lifetime", "lifetime deal": "Lifetime deal", monthly: "Monthly", yearly: "Yearly" };

/** A package's name: a kind of plan is said in the reader's language, a name the team gave stays as it was typed. */
export function planName(name: string, fill: FilledText): string {
  const key = name.trim().toLowerCase();
  return Object.hasOwn(PLAN_KINDS, key) ? fill(PLAN_KINDS[key]!) : name;
}

/** A source's name when the answer gives only its slug: "social_media" as "Social media". */
export const nameOfSlug = (slug: string) => (slug === "whatsapp" ? "WhatsApp" : slug.charAt(0).toUpperCase() + slug.slice(1).replaceAll("_", " "));

/** The board's questions that no lead has a field for (docs/design/reports.md §7). */
export const UNKNOWN: Record<string, string> = {
  student_count: "What size of teacher should we go after?",
  source_spend: "What does a lead, and a client, cost us from each source?",
};
