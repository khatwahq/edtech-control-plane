import { STEP_LABELS } from "./hub/hubData";

/** What the Clients list knows about one client, from data the viewer may read; an unknown field is left out (that rule is skipped). */
export interface NextStepInput {
  status: string;
  stage: string;
  /** Overdue invoices (finance readers only). */
  overdue?: number;
  /** The version running (or pinned) and the newest good release. */
  version?: string | null;
  latest?: string | null;
  /** The contract's upfront and what was paid, minor units (finance.view only); null: no upfront to collect. */
  money?: { upfront: number; paid: number } | null;
  /** The first go-live check that is not done (clients.onboard only). */
  onboarding?: { step: string; index: number; total: number } | null;
}

export type NextStep =
  | { kind: "stopped" }
  | { kind: "remind"; count: number }
  | { kind: "update"; to: string }
  | { kind: "firstPayment" }
  | { kind: "onboarding"; step: string; index: number; total: number }
  | { kind: "goLive" };

/** "v1.3.1" as numbers; null when the tag is not a dotted number. */
export function versionParts(tag: string | null | undefined): number[] | null {
  const parts = /^v?(\d+(?:\.\d+)*)/.exec((tag ?? "").trim())?.[1]?.split(".").map(Number);
  return parts ?? null;
}

/** True when `version` is older than `latest`. */
export function isBehind(version: string | null | undefined, latest: string | null | undefined): boolean {
  const a = versionParts(version);
  const b = versionParts(latest);
  if (!a || !b) return false;
  for (let i = 0; i < Math.max(a.length, b.length); i += 1) {
    const x = a[i] ?? 0;
    const y = b[i] ?? 0;
    if (x !== y) return x < y;
  }
  return false;
}

/**
 * The one next step of a client, in this order: stopped; overdue invoices; behind the latest release; no first payment;
 * an unfinished go-live check of a UAT client (the same check the hub's "Next step" button names); paid but not live.
 * Null when nothing is due.
 */
export function nextStepOf(input: NextStepInput): NextStep | null {
  if (input.status === "archived") return null;
  if (input.status === "suspended") return { kind: "stopped" };
  if (input.overdue && input.overdue > 0) return { kind: "remind", count: input.overdue };
  if (input.latest && isBehind(input.version, input.latest)) return { kind: "update", to: input.latest };
  const money = input.money;
  if (money && money.upfront > 0 && money.paid <= 0) return { kind: "firstPayment" };
  if (input.stage === "uat" && input.onboarding) return { kind: "onboarding", ...input.onboarding };
  if (input.stage === "uat" && money && money.upfront > 0 && money.paid >= money.upfront) return { kind: "goLive" };
  return null;
}

/** The sentence for a step, through the board's text function (Arabic included). */
export function nextStepText(step: NextStep, tx: (en: string) => string): string {
  switch (step.kind) {
    case "stopped": return tx("Resume after payment");
    case "remind": return `${tx("Send reminder")} · ${step.count} ${tx(step.count === 1 ? "late invoice · rule" : "late invoices · rule")}`;
    case "update": return `${tx("Update to · rule")} ${step.to}`;
    case "firstPayment": return tx("Collect the first payment");
    case "goLive": return tx("Go live after payment");
    case "onboarding": return `${tx(STEP_LABELS[step.step] ?? step.step)} · ${tx("step · rule")} ${step.index + 1} ${tx("of · rule")} ${step.total}`;
  }
}
