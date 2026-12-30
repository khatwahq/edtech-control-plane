import { useCallback, useEffect, useState } from "react";

import type { Severity } from "@/components/ui/severity";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { QUIET_REFUSALS, REFUSAL_TEXT, RESULT_TEXT, describeCode, describeCodeIn } from "./codes";
import type { Deployment } from "./deploymentsApi";

/** How often the page asks again while something can still change (WORKFLOWS.md §2.4). */
export const POLL_MS = 5000;
/** An unclear end (unknown, needs human) may never move by itself: refreshed slowly, and only while the tab is in front. */
export const UNCLEAR_POLL_MS = 30000;

/** The permission a client's stage needs (deployments.prechecks.permission_for). */
export function permissionFor(stage: string): string {
  return stage === "live" ? "deploy.live" : "deploy.uat";
}

/** A deploy API error in plain words: the engine's own codes first, then the panel's shared messages. */
export function deployErrorText(error: unknown): string {
  const apiError = error as Partial<ApiError> | null;
  const code = apiError?.code;
  if (code && (Object.hasOwn(REFUSAL_TEXT, code) || code.startsWith("registry_"))) return describeCode(code);
  return describeApiError(error);
}

/** `deployErrorText` in the reader's language. */
export function useDeployErrorText(): (error: unknown) => string {
  const { language } = useT();
  const tx = useBoardText();
  return useCallback((error) => {
    const code = (error as Partial<ApiError> | null)?.code;
    if (code && (Object.hasOwn(REFUSAL_TEXT, code) || code.startsWith("registry_"))) return describeCodeIn(code, language);
    return tx(describeApiError(error));
  }, [language, tx]);
}

/**
 * The alert the end of this deployment raised, as the engine opens it: warning or critical results of the exit map
 * (a `deployed` result with a warning step is succeeded_with_warning), a failed verify (warning), an unknown that
 * became needs_human (critical), and a refusal by the SSH channel or the registry (critical). The worker's own
 * re-check refuses without an alert; an info result opens none.
 */
export function raisedAlert(row: Deployment): Severity | null {
  if (row.state === "degraded") return "warning";
  if (row.state === "needs_human") return "critical";
  if (row.refusal) return QUIET_REFUSALS.has(row.refusal) ? null : "critical";
  if (!row.result) return null;
  if (row.result === "deployed" && (row.steps ?? []).some((step) => step.phase === "run" && step.status === "warning")) return "warning";
  const severity = Object.hasOwn(RESULT_TEXT, row.result) ? RESULT_TEXT[row.result]!.severity : "critical";
  return severity === "info" ? null : severity;
}

/** The current time, ticking every second while `active`: for the confirmation countdown. */
export function useNow(active: boolean): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    if (!active) return undefined;
    setNow(new Date());
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

/** "12:05" minutes and seconds left, or null once the moment has passed. */
export function timeLeft(until: string | null, now: Date): string | null {
  if (!until) return null;
  const ms = new Date(until).getTime() - now.getTime();
  if (Number.isNaN(ms) || ms <= 0) return null;
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
