import { AlertTriangle, CheckCircle2, Clock, XCircle, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

import { FOLLOWUP_STATUS_TEXT, textOf } from "./codes";
import type { FollowUpStatus, Stage, StageColor } from "./crmApi";

/** The Deal CRM's status tones (components/leads/activity/ActivityCard.tsx TONE_PILL), plus its soft blue for info. */
export type Tone = "success" | "warning" | "danger" | "neutral" | "info" | "primary";

const TONE_PILL: Record<Tone, string> = {
  success: "bg-ui-good-bg text-ui-good",
  warning: "bg-ui-warn-bg text-ui-warn",
  danger: "bg-ui-bad-bg text-ui-bad",
  neutral: "bg-ui-sunken text-ui-ink-soft",
  info: "bg-ui-tint-primary text-ui-primary-ink",
  primary: "bg-ui-tint-primary text-ui-primary-ink",
};

/** A stage's colour (one of the panel's status tones, never a free value: crm/models.py Color) as a tone. */
const STAGE_TONE: Record<StageColor, Tone> = {
  neutral: "neutral",
  info: "info",
  primary: "primary",
  warning: "warning",
  success: "success",
  danger: "danger",
};

/** The Deal CRM's pill: a rounded chip with a ring, in a tone. */
export function TonePill({ tone, icon: Icon, children, className }: {
  tone: Tone; icon?: LucideIcon; children: React.ReactNode; className?: string;
}) {
  return (
    <span className={cn("inline-flex h-6 items-center gap-1 rounded-lg px-2 text-xs font-medium leading-none whitespace-nowrap", TONE_PILL[tone], className)}>
      {Icon && <Icon className="h-3.5 w-3.5" aria-hidden="true" />}
      {children}
    </span>
  );
}

/** A prospect's stage as its coloured badge; the slug itself when the stage is unknown to the options. */
export function StageBadge({ slug, stages }: { slug: string; stages: Stage[] | undefined }) {
  const stage = stages?.find((candidate) => candidate.slug === slug);
  return <TonePill tone={stage ? STAGE_TONE[stage.color] ?? "neutral" : "neutral"}>{stage?.name ?? slug}</TonePill>;
}

const STATUS_LOOK: Record<FollowUpStatus, { tone: Tone; icon: LucideIcon }> = {
  upcoming: { tone: "info", icon: Clock },
  due: { tone: "warning", icon: Clock },
  overdue: { tone: "danger", icon: AlertTriangle },
  done: { tone: "success", icon: CheckCircle2 },
  cancelled: { tone: "neutral", icon: XCircle },
};

/** A follow-up's status in its colour (the Deal CRM's reminder status: pending, upcoming, delayed). */
export function FollowUpStatusPill({ status }: { status: FollowUpStatus }) {
  const look = STATUS_LOOK[status] ?? STATUS_LOOK.upcoming;
  return <TonePill tone={look.tone} icon={look.icon}>{textOf(FOLLOWUP_STATUS_TEXT, status)}</TonePill>;
}
