import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";
import type { BadgeTone } from "@/components/ui/status-badge";
import { cairoToday, formatDayShortIn, formatDayTimeIn } from "@/lib/datetime";

import { ACTIVITY_KIND_TEXT, OUTCOME_TEXT, textOf } from "../codes";
import type { LastAction, Priority, Prospect, Stage, StageColor } from "../crmApi";

export const leadPath = ({ id }: Pick<Prospect, "id">) => `/crm/leads/${encodeURIComponent(id)}`;

/** A stage's colour as one of the panel's badge tones; the ones that ask for attention carry a dot. */
const STAGE_TONE: Record<StageColor, { tone: BadgeTone; dot: boolean }> = {
  neutral: { tone: "neutral", dot: false }, info: { tone: "blue", dot: false }, primary: { tone: "blue", dot: true },
  warning: { tone: "warn", dot: true }, success: { tone: "ok", dot: true }, danger: { tone: "bad", dot: true },
};
export const stageLook = (stage: Stage | undefined) => STAGE_TONE[stage?.color ?? "neutral"] ?? STAGE_TONE.neutral;

const OUTCOME_TONE: Record<string, BadgeTone> = {
  answered: "ok", replied: "ok", held: "ok", interested: "ok", sent: "blue", rescheduled: "blue", call_back_later: "blue",
  no_answer: "warn", busy: "warn", no_reply: "warn", no_show: "warn", wrong_number: "bad", cancelled: "bad", not_interested: "bad",
};
/** The result of what was done last, as the badge says it; a note has no result, so its kind is said. */
export function actionLook(action: Pick<LastAction, "kind" | "outcome">): { text: string; tone: BadgeTone } {
  return action.outcome
    ? { text: textOf(OUTCOME_TEXT, action.outcome), tone: OUTCOME_TONE[action.outcome] ?? "neutral" }
    : { text: textOf(ACTIVITY_KIND_TEXT, action.kind), tone: "neutral" };
}

export const PRIORITY: Record<Priority, { text: string; dot: string; className: string }> = {
  high: { text: "High", dot: "bg-warning", className: "font-semibold text-warn-text" },
  medium: { text: "Med", dot: "bg-t3", className: "text-t3" },
  low: { text: "Low", dot: "bg-line-panel", className: "text-t3" },
};

type Text = (en: string) => string;

/** The next step in two lines: when (only the time for today), then where it stands and its title. */
export function nextLook(next: NonNullable<Prospect["next_follow_up"]>, language: "en" | "ar", tx: Text, today = cairoToday()) {
  const time = formatDayTimeIn(next.due_time, language);
  const isToday = next.due_on === today;
  const late = next.status === "overdue";
  const day = formatDayShortIn(next.due_on, language);
  const when = isToday ? time || tx("Any time") : time ? `${day}${language === "ar" ? "،" : ","} ${time}` : day;
  const where = late ? tx("Overdue") : isToday ? tx("Today · section") : "";
  return { when, where, title: next.title, tone: late ? "text-bad" : isToday ? "text-warn-text" : "text-t1", late };
}

/** Whether crm.manage reaches a lead: at "all" every one, at "own" only the person's own (the server checks again). */
export function managesLead(me: Me, assignee: string | null): boolean {
  return hasPermission(me, "crm.manage", "all") || (assignee === me.id && hasPermission(me, "crm.manage"));
}
