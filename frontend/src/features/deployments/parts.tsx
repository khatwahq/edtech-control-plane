import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { STATE_INFO, STEP_LABELS, STEP_STATUS_TEXT, type StateTone } from "./codes";
import type { DeploymentStep } from "./deploymentsApi";

const TONE_VARIANT: Record<StateTone, "success" | "gold" | "destructive" | "orange" | "default" | "secondary"> = {
  good: "success",
  warning: "gold",
  bad: "destructive",
  waiting: "orange",
  running: "default",
  neutral: "secondary",
};

export function DeploymentStateBadge({ state, className }: { state: string; className?: string }) {
  const tx = useBoardText();
  const info = STATE_INFO[state];
  return (
    <Badge variant={info ? TONE_VARIANT[info.tone] : "secondary"} className={cn("whitespace-nowrap", className)}>
      {info ? tx(info.label) : state.replaceAll("_", " ")}
    </Badge>
  );
}

const STATUS_TONE: Record<string, string> = {
  ok: "text-green-700",
  failed: "text-red-700",
  rejected: "text-red-700",
  warning: "text-amber-800",
  planned: "text-gray-600",
  skipped: "text-gray-600",
};

function duration(ms: number | null): string {
  if (ms === null) return "";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
}

/** deploy.sh's parsed step lines, in order: the step, its status, exit code and duration. Never any output text. */
export function StepList({ steps, label }: { steps: DeploymentStep[]; label: string }) {
  if (!steps.length) return null;
  return (
    <ol aria-label={label} className="divide-y divide-border rounded-lg border border-border bg-white text-sm">
      {steps.map((step) => (
        <li key={`${step.phase}-${step.seq}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2">
          <span className="font-medium text-gray-900">{STEP_LABELS[step.step] ?? step.step}</span>
          <span className="flex items-center gap-3 text-gray-600">
            {step.exit_status !== null && step.exit_status !== 0 && <span>exit {step.exit_status}</span>}
            {step.duration_ms !== null && <span>{duration(step.duration_ms)}</span>}
            <span className={cn("font-medium", STATUS_TONE[step.status] ?? "text-gray-700")}>
              {STEP_STATUS_TEXT[step.status] ?? step.status}
            </span>
          </span>
        </li>
      ))}
    </ol>
  );
}
