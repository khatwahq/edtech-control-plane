import { AlertTriangle, CheckCircle2, Clock, XCircle, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

import { FOLLOWUP_STATUS_TEXT, textOf } from "./codes";
import type { FollowUpStatus, Stage, StageColor } from "./crmApi";

/** The Deal CRM's status tones (components/leads/activity/ActivityCard.tsx TONE_PILL), plus its soft blue for info. */
export type Tone = "success" | "warning" | "danger" | "neutral" | "info" | "primary";

const TONE_PILL: Record<Tone, string> = {
  success: "bg-green-50 text-green-700 ring-green-600/20",
  warning: "bg-amber-50 text-amber-800 ring-amber-600/20",
  danger: "bg-red-50 text-red-700 ring-red-600/20",
  neutral: "bg-gray-100 text-gray-700 ring-gray-500/20",
  info: "bg-blue-50 text-blue-700 ring-blue-600/20",
  primary: "bg-primary/10 text-primary-text ring-primary/20",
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
    <span className={cn("inline-flex h-6 items-center gap-1 rounded-full px-2 text-xs font-medium leading-none whitespace-nowrap ring-1 ring-inset", TONE_PILL[tone], className)}>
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
