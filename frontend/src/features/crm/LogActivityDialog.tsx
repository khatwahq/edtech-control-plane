import { SquareCheckBig } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { LabeledSelect } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { useAppDispatch } from "@/app/hooks";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { formatDay } from "@/lib/datetime";
import { fieldErrors } from "@/lib/api/errorMessages";

import {
  ACTIVITY_KIND_TEXT, FOLLOWUP_KIND_TEXT, LOGGED_KINDS, OUTCOMES, OUTCOME_TEXT, TIMED_KINDS, crmErrorText, isStale,
} from "./codes";
import {
  type ActivityInput, crmApi, type FollowUp, type ProspectDetail, useGetCrmOptionsQuery, useGetProspectFollowUpsQuery,
  useLogActivityMutation,
} from "./crmApi";
import { shortTime } from "./format";

interface Draft {
  kind: string;
  outcome: string;
  day: string;
  time: string;
  duration: string;
  body: string;
  stage: string;
  completes: string;
  next: boolean;
  nextKind: string;
  nextDay: string;
  nextTime: string;
  nextTitle: string;
}

const EMPTY: Draft = {
  kind: "call", outcome: "", day: "", time: "", duration: "", body: "", stage: "", completes: "", next: false,
  nextKind: "call", nextDay: "", nextTime: "", nextTitle: "",
};

/** "Call back · 9 Dec 2026, 14:00": a follow-up as the "completes" picker names it (its own title, never a contact). */
function followUpLabel(followUp: FollowUp): string {
  return `${followUp.title} · ${formatDay(followUp.due_on)}${followUp.due_time ? `, ${shortTime(followUp.due_time)}` : ""}`;
}

/**
 * Log activity (the Deal CRM's AddAction, components/leads/AddAction.tsx): what was done (kind, outcome, when,
 * duration, text) and, in the same request, the optional move to a stage, the follow-up it completes and the next
 * follow-up. "When" is Cairo time; left empty, it is now. On a 409 version conflict nothing was saved: the dialog says
 * why and offers a reload, keeping what was typed.
 */
export function LogActivityDialog({ prospect, completes, open: shown, onOpenChange }: {
  prospect: ProspectDetail;
  /** A follow-up the dialog opens set to complete ("My follow-ups": Done and log). */
  completes?: string;
  /** Controlled from outside, with no trigger of its own (My follow-ups opens it from a follow-up's row). */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const start: Draft = { ...EMPTY, completes: completes ?? "" };
  const [ownOpen, setOwnOpen] = useState(false);
  const controlled = shown !== undefined;
  const open = controlled ? shown : ownOpen;
  const setOpen = (next: boolean) => { if (!controlled) setOwnOpen(next); onOpenChange?.(next); };
  const [draft, setDraft] = useState<Draft>(start);
  const [error, setError] = useState<unknown>(null);
  const options = useGetCrmOptionsQuery().currentData;
  const followUps = useGetProspectFollowUpsQuery(prospect.id, { skip: !open });
  const [log, state] = useLogActivityMutation();
  const dispatch = useAppDispatch();
  const fields = fieldErrors(error);
  const isOpen = !["converted", "lost"].includes(prospect.stage);
  const notLost = prospect.stage !== "lost";
  const openFollowUps = (followUps.currentData?.results ?? []).filter((row) => !row.done_at && !row.cancelled_at);
  const stages = (options?.stages ?? []).filter((stage) => stage.kind === "open" && stage.is_active && stage.slug !== prospect.stage);
  const set = <K extends keyof Draft>(name: K) => (value: Draft[K]) => setDraft((current) => ({ ...current, [name]: value }));
  const outcomes = OUTCOMES[draft.kind] ?? [];

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const body: ActivityInput & { prospectId: string } = { prospectId: prospect.id, kind: draft.kind };
    if (draft.outcome) body.outcome = draft.outcome;
    if (draft.day) body.occurred_at = `${draft.day}T${draft.time || "00:00"}`; // Cairo wall time: the server's zone
    if (draft.duration && TIMED_KINDS.includes(draft.kind)) body.duration_minutes = Number(draft.duration);
    if (draft.body.trim()) body.body = draft.body.trim();
    if (draft.stage) { body.stage = draft.stage; body.version = prospect.version; }
    const done = openFollowUps.find((row) => row.id === draft.completes);
    if (done) body.completes = { id: done.id, version: done.version };
    if (draft.next) {
      body.next_follow_up = { kind: draft.nextKind, title: draft.nextTitle.trim(), due_on: draft.nextDay, due_time: draft.nextTime || null };
    }
    const result = await log(body);
    if (result.error) { setError(result.error); return; }
    setOpen(false);
    toast.success("Activity logged.");
  }

  const fieldError = (name: string) => <FormError message={fields[name]?.join(" ")} />;
  const nextError = fields.next_follow_up?.join(" ");
  const incomplete = !draft.kind || (outcomes.length > 0 && !draft.outcome) || (draft.kind === "note" && !draft.body.trim())
    || (draft.next && (!draft.nextDay || !draft.nextTitle.trim()))
    || (Boolean(draft.completes) && !followUps.currentData); // the follow-up to complete is still loading
  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); if (next) setDraft(start); setOpen(next); }}>
      {!controlled && (
        <DialogTrigger asChild>
          <Button className="space-x-2"><SquareCheckBig className="w-4 h-4" aria-hidden="true" /><span>Log activity</span></Button>
        </DialogTrigger>
      )}
      {/* The body scrolls and the footer stays in view: with a stage, a completed follow-up and the next one, the form is
          taller than a 1440x900 screen. Header and footer sit outside the scrolling region. */}
      {open && (
        <DialogContent size="form" className="max-h-[90vh] flex flex-col overflow-hidden">
          <DialogHeader><DialogTitle>Log activity</DialogTitle></DialogHeader>
          <DialogDescription>
            What was done with {prospect.name}. Logged activities are never edited: a correction is a new note.
          </DialogDescription>
          <form className="flex min-h-0 flex-1 flex-col gap-4" onSubmit={submit}>
            <div data-testid="log-activity-body" className="grid min-h-0 flex-1 gap-2 space-y-2 overflow-y-auto -mx-1 px-1 py-2">
              <LabeledSelect label="Kind" value={draft.kind} onValueChange={(kind) => setDraft((current) => ({ ...current, kind, outcome: "" }))}
                options={LOGGED_KINDS.map((kind) => ({ value: kind, label: ACTIVITY_KIND_TEXT[kind]! }))} />
              {outcomes.length > 0 && (
                <LabeledSelect label="Outcome" value={draft.outcome} onValueChange={set("outcome")}
                  options={[{ value: "", label: "Choose an outcome", disabled: true }, ...outcomes.map((code) => ({ value: code, label: OUTCOME_TEXT[code]! }))]} />
              )}
              {fieldError("outcome")}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <Field label="When (day)" hint="Empty: now. Up to 30 days back.">
                  <DatePicker value={draft.day} onChange={set("day")} placeholder="Now" />
                </Field>
                <Field label="When (time)" hint="Cairo time.">
                  <Input type="time" value={draft.time} disabled={!draft.day} onChange={(event) => set("time")(event.target.value)} />
                </Field>
              </div>
              {fieldError("occurred_at")}
              {TIMED_KINDS.includes(draft.kind) && (
                <Field label="Duration (minutes)">
                  <Input type="number" min={1} max={1440} inputMode="numeric" value={draft.duration} onChange={(event) => set("duration")(event.target.value)} />
                </Field>
              )}
              {fieldError("duration_minutes")}
              <Field label={draft.kind === "note" ? "Note" : "What was said"} hint="Plain text. No passwords or other secrets.">
                <Textarea rows={4} maxLength={2000} required={draft.kind === "note"} value={draft.body} onChange={(event) => set("body")(event.target.value)} />
              </Field>
              {fieldError("body")}
              {isOpen && (
                <LabeledSelect label="Move to stage" manage={<ManageListLink list="stages" />} value={draft.stage} onValueChange={set("stage")}
                  options={[{ value: "", label: "Keep the current stage" }, ...stages.map((stage) => ({ value: stage.slug, label: stage.name }))]} />
              )}
              {fieldError("stage")}
              {openFollowUps.length > 0 && (
                <LabeledSelect label="Completes follow-up" value={draft.completes} onValueChange={set("completes")}
                  options={[{ value: "", label: "None" }, ...openFollowUps.map((row) => ({ value: row.id, label: followUpLabel(row) }))]} />
              )}
              {notLost && (
                <div className="flex items-center gap-2 pt-2">
                  <Checkbox id="crm-next-follow-up" checked={draft.next} onCheckedChange={(checked) => set("next")(checked === true)} />
                  <Label htmlFor="crm-next-follow-up">Set the next follow-up</Label>
                </div>
              )}
              {draft.next && (
                <fieldset className="grid gap-2 rounded-lg border border-gray-200 bg-gray-50 p-3">
                  <legend className="sr-only">Next follow-up</legend>
                  <LabeledSelect label="Follow-up kind" value={draft.nextKind} onValueChange={set("nextKind")}
                    options={Object.entries(FOLLOWUP_KIND_TEXT).map(([value, label]) => ({ value, label }))} />
                  <Field label="Follow-up title"><Input maxLength={200} value={draft.nextTitle} onChange={(event) => set("nextTitle")(event.target.value)} /></Field>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    <Field label="Due day"><DatePicker value={draft.nextDay} onChange={set("nextDay")} /></Field>
                    <Field label="Due time" hint="Optional, Cairo time.">
                      <Input type="time" value={draft.nextTime} onChange={(event) => set("nextTime")(event.target.value)} />
                    </Field>
                  </div>
                  <FormError message={nextError} />
                </fieldset>
              )}
              {isStale(error) ? (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-100 bg-red-50/60 px-3 py-2.5 text-sm text-red-700">
                  <span>{crmErrorText(error)}</span>
                  <Button type="button" variant="outline" size="sm" onClick={() => { setError(null); dispatch(crmApi.util.invalidateTags(["Prospects"])); }}>Reload</Button>
                </div>
              ) : <FormError message={error && !Object.keys(fields).length ? crmErrorText(error) : null} />}
            </div>
            <DialogFooter data-testid="log-activity-footer" className="shrink-0 border-t border-gray-100 pt-4">
              <Button type="submit" disabled={state.isLoading || incomplete}>Log activity</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
