import { useCallback, useEffect, useRef, useState } from "react";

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

/** Whether a confirmed deployment still waits for its second person: nobody can start its run before. */
export function awaitsApproval(row: Deployment): boolean {
  return row.state === "approved" && row.approval_rule === "second_person" && !row.approved_by;
}

/**
 * One request for each press: a second press before the page has drawn the first one sends nothing. After an accepted
 * one it stays shut until the deployment moves on (the form is drawn anew then), and a refused one can be sent again.
 */
export function useSendOnce(): [busy: boolean, send: <T extends { error?: unknown }>(request: () => PromiseLike<T>) => Promise<T | null>] {
  const sent = useRef(false);
  const [busy, setBusy] = useState(false);
  const send = useCallback(async <T extends { error?: unknown }>(request: () => PromiseLike<T>) => {
    if (sent.current) return null;
    sent.current = true;
    setBusy(true);
    const result = await request();
    if (result.error) {
      sent.current = false;
      setBusy(false);
    }
    return result;
  }, []);
  return [busy, send];
}

/** The step of a live deployment that was refused: one code can mean another thing at another step. */
export type LiveStep = "confirm" | "approve" | "run" | "run_alone";

const LIVE_ERRORS: Record<LiveStep, Record<string, string>> = {
  confirm: {
    approver_required: "Nobody else can approve this now, and only an Owner may deploy to a live client alone. Ask an Owner to request it.",
    owner_required: "Only an Owner may deploy to a live client without a second person.",
  },
  approve: {
    permission_denied: "You do not hold the permission to approve live deployments, or the requester lost the permission to deploy.",
    approver_not_eligible:
      "You cannot approve this person's deployment: one of you invited the other, or they gave you the approval permission, in the last 30 days.",
  },
  run: {
    approval_missing: "Nobody has approved this deployment yet.",
    approver_required: "You are no longer an Owner, so you cannot deploy alone. Cancel this one and request it again.",
    approver_not_eligible: "The approval no longer counts: the approver signed out or may no longer approve. Cancel this one and request it again.",
  },
  run_alone: {
    approver_required: "Somebody else can approve now, or you are no longer an Owner, so it cannot go alone. Cancel this one and request it again.",
  },
};

/** The refusals that only mean the approval stopped counting before the run: ask again. */
const ASK_AGAIN = new Set(["approver_required", "approver_not_eligible"]);

export function asksAgain(code: string | undefined): boolean {
  return ASK_AGAIN.has(code ?? "");
}

/** The same, found by the SSH worker when it picked the run up: the deployment has ended and nothing ran. */
export const ENDED_ASK_AGAIN = "The approval stopped counting before the run started, so nothing ran. Request it again.";

export const LIVE_ERROR_SENTENCES = Object.values(LIVE_ERRORS).flatMap((byCode) => Object.values(byCode));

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

/** The same for a step of a live client's deployment (LIVE_DEPLOY_AR has the Arabic of the step's own sentences). */
export function useLiveErrorText(step: LiveStep): (error: unknown) => string {
  const errorText = useDeployErrorText();
  const tx = useBoardText();
  return useCallback((error) => {
    const own = LIVE_ERRORS[step][(error as Partial<ApiError> | null)?.code ?? ""];
    return own ? tx(own) : errorText(error);
  }, [step, errorText, tx]);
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
