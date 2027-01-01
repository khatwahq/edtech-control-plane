import { OUTCOMES } from "../codes";
import type { ActivityInput, FollowUp, ProspectDetail } from "../crmApi";
import type { NextStep } from "./nextStep";

export const KINDS = ["call", "whatsapp", "meeting", "note"] as const;
/** What the stage choice holds for the two ends of the pipeline; an open stage is its own slug. */
export const LOST = "lost", WON = "converted";

export interface LogDraft {
  kind: (typeof KINDS)[number]; outcome: string; body: string;
  /** Done earlier: a Cairo day and time; empty is now. */
  day: string; time: string; duration: string;
  stage: string; reason: string; description: string;
  /** Null until the person says: then the due follow-up is closed, but not by a note. */
  closes: boolean | null;
  step: NextStep | ""; dueDay: string; dueTime: string; nextKind: string; title: string;
}
export const EMPTY_LOG: LogDraft = {
  kind: "call", outcome: "", body: "", day: "", time: "", duration: "", stage: "", reason: "", description: "", closes: null,
  step: "", dueDay: "", dueTime: "", nextKind: "call", title: "",
};

/** The one request of the sheet: what was done and, with it, the stage or the loss, the follow-up it closes and the next one. */
export function logInput(draft: LogDraft, prospect: ProspectDetail, closing: FollowUp | undefined, title: string): ActivityInput & { prospectId: string } {
  const input: ActivityInput & { prospectId: string } = { prospectId: prospect.id, kind: draft.kind };
  if (OUTCOMES[draft.kind]) input.outcome = draft.outcome;
  if (draft.day) input.occurred_at = `${draft.day}T${draft.time || "00:00"}`; // Cairo wall time: the server's zone
  if (draft.duration && (draft.kind === "call" || draft.kind === "meeting")) input.duration_minutes = Number(draft.duration);
  if (draft.body.trim()) input.body = draft.body.trim();
  if (closing) input.completes = { id: closing.id, version: closing.version };
  if (draft.stage === LOST) {
    input.version = prospect.version;
    input.lost = { reason: draft.reason, description: draft.description.trim() };
    return input; // a lost lead has no stage to move to and no next step
  }
  if (draft.stage && draft.stage !== WON && draft.stage !== prospect.stage) { input.stage = draft.stage; input.version = prospect.version; }
  if (draft.step && draft.step !== "none") input.next_follow_up = { kind: draft.nextKind, title, due_on: draft.dueDay, due_time: draft.dueTime || null };
  return input;
}
