import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Mono } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { STATE_INFO, type StateTone, stepIn, stepStatusIn } from "./codes";
import type { Deployment, DeploymentStep } from "./deploymentsApi";
import { awaitsApproval } from "./logic";

const TONE: Record<StateTone, BadgeTone> = { good: "ok", warning: "warn", bad: "bad", waiting: "warn", running: "blue", neutral: "neutral" };

export function DeploymentStateBadge({ row, className }: { row: Deployment; className?: string }) {
  const fill = useFilledBoardText();
  const { state } = row;
  const info = STATE_INFO[state];
  return <StatusBadge dot tone={info ? TONE[info.tone] : "neutral"} className={className}>{awaitsApproval(row) ? fill("Waiting for approval") : info ? fill(info.label) : state.replaceAll("_", " ")}</StatusBadge>;
}

const STATUS_TONE: Record<string, string> = { ok: "text-ok-text", failed: "text-bad", rejected: "text-bad", warning: "text-warn-text" };

function duration(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** deploy.sh's parsed step lines, in order: the step, its status, exit code and duration. Never any output text. */
export function StepList({ steps, label }: { steps: DeploymentStep[]; label: string }) {
  const { language } = useT();
  if (!steps.length) return null;
  return (
    <ol aria-label={label} className="m-0 list-none divide-y divide-line rounded-lg border border-line p-0 text-[13px]">
      {steps.map((step) => (
        <li key={`${step.phase}-${step.seq}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-3.5 py-2">
          <span className="text-t1">{stepIn(step.step, language)}</span>
          <span className="flex items-center gap-3 text-[12px] text-t3">
            {step.exit_status !== null && step.exit_status !== 0 && <Mono>exit {step.exit_status}</Mono>}
            {step.duration_ms !== null && <Mono>{duration(step.duration_ms)}</Mono>}
            <span className={cn("font-medium", STATUS_TONE[step.status] ?? "text-t3")}>{stepStatusIn(step.status, language)}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

const NOTE = { warn: "bg-warn-tint text-warn-text", plain: "bg-soft text-t2" };

/** A line that needs attention, with its icon. */
export function Note({ id, icon: Icon, tone = "warn", role = "note", children }: {
  id?: string; icon: LucideIcon; tone?: keyof typeof NOTE;
  /** "status" for one that shows up after something the person did. */
  role?: "note" | "status";
  children: ReactNode;
}) {
  return (
    <div id={id} role={role} className={cn("flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.65]", NOTE[tone])}>
      <Icon aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
