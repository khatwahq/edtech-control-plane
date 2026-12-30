import { Calendar, MessageCircle, Pencil, Phone, SquareCheckBig, Users } from "lucide-react";
import { type FormEvent, type KeyboardEvent, type ReactNode, useId, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DatePicker } from "@/components/ui/date-picker";
import { FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabelRow } from "@/components/ui/label";
import { SelectField } from "@/components/ui/select-field";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cairoToday, formatClock, formatDayIn, formatDayShortIn, formatDayTimeIn, formatInstantDayIn, formatLongDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ACTIVITY_KIND_TEXT, FOLLOWUP_KIND_TEXT, LOGGED_KINDS, OUTCOMES, OUTCOME_TEXT, crmErrorText, isStale } from "../codes";
import { type ContactField, type ProspectDetail, crmApi, useGetCrmOptionsQuery, useGetProspectFollowUpsQuery, useGetTimelineQuery, useLogActivityMutation } from "../crmApi";
import { actionLook, leadPath, stageLook } from "./leadLook";
import { EMPTY_LOG, KINDS, LOST, type LogDraft, WON, logInput } from "./logDraft";
import { NEXT_STEPS, type NextStep, dueOf } from "./nextStep";
import { useShownContacts } from "./useShownContacts";

const KIND_ICON = { call: Phone, whatsapp: MessageCircle, meeting: Users, note: Pencil } as const;
const HEAD = "text-[12.5px] font-semibold text-t1";
const KEY = "rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] font-normal text-t3";

function Chip({ on, onClick, tall, children }: { on: boolean; onClick: () => void; tall?: boolean; children: ReactNode }) {
  return (
    <Button type="button" variant="bare" size="bare" role="radio" aria-checked={on} onClick={onClick}
      className={cn("gap-[7px] whitespace-nowrap rounded-full px-[11px] text-[12.5px]", tall ? "h-[34px]" : "h-[30px]", on ? "border-primary bg-blue-tint font-semibold text-primary-text" : "border-line-panel bg-surface font-medium text-t2 hover:bg-soft")}>
      {children}
    </Button>
  );
}

function Choices({ label, manage, children }: { label: string; /** The link to the list the choices are kept in. */ manage?: ReactNode; children: ReactNode }) {
  const id = useId();
  return <div className="flex flex-col gap-2"><LabelRow end={manage}><span id={id} className={HEAD}>{label}</span></LabelRow><div role="radiogroup" aria-labelledby={id} className="flex flex-wrap gap-1.5">{children}</div></div>;
}

/** What a person did the last time, from the lead's timeline; nothing for a lead no one worked yet. */
function LastTime({ prospectId }: { prospectId: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const last = useGetTimelineQuery({ prospectId }).currentData?.results.find((row) => (LOGGED_KINDS as readonly string[]).includes(row.kind));
  if (!last) return null;
  const { text, tone } = actionLook(last);
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-line px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-t3">
        <span className="font-semibold">{tx("Last time")}</span><StatusBadge tone={tone}>{tx(text === "Held" ? "Held · control" : text)}</StatusBadge>
        <span>{formatInstantDayIn(last.occurred_at, language)}{language === "ar" ? "،" : ","} {formatDayTimeIn(formatClock(last.occurred_at), language)}</span>
      </div>
      {last.body && <p dir="auto" className="m-0 w-fit max-w-full line-clamp-3 whitespace-pre-line text-start text-[13px] leading-[1.65] text-t1">{last.body}</p>}
    </div>
  );
}

/** What is written so far, held by whoever shows the form, so that the sheet can ask before it closes on it. */
function useLogDraft() {
  const [draft, setDraft] = useState<LogDraft>(EMPTY_LOG);
  const [leaving, setLeaving] = useState(false);
  const touched = Boolean(draft.body.trim() || draft.outcome || draft.stage || draft.step);
  return { draft, setDraft, leaving, setLeaving, touched };
}

/**
 * The action's form (boards 71 and 72): what was done and its result, what was said, the stage and the next step, saved
 * in one request. A follow-up that is due is closed by it, unless the person says no. What was logged is never edited.
 */
const HEAD_STAYS_WIDE = "sm:sticky sm:-top-[22px] sm:z-10 sm:-mb-3 sm:-mt-[22px] sm:bg-raised sm:pb-3 sm:pe-[60px] sm:pt-[22px]";
const HEAD_STAYS_PHONE = "max-sm:sticky max-sm:-top-[22px] max-sm:z-10 max-sm:-mb-3 max-sm:-mt-[22px] max-sm:bg-raised max-sm:pb-3 max-sm:pe-[60px] max-sm:pt-[22px]";

function LogForm({ prospect, completes, card = false, state, leave, onClose, onNext }: {
  prospect: ProspectDetail;
  /** The follow-up this action answers ("Done and log"). */
  completes?: string;
  /** On the lead's own page: the page already says who the lead is and what was done last. */
  card?: boolean;
  state: ReturnType<typeof useLogDraft>;
  leave: () => void;
  onClose: () => void;
  /** Set while there is another lead after this one: saves, then opens it. */
  onNext?: () => void;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const options = useGetCrmOptionsQuery().currentData;
  const followUps = useGetProspectFollowUpsQuery(prospect.id).currentData?.results;
  const [log, saving] = useLogActivityMutation();
  const { shown, show } = useShownContacts();
  const { draft, setDraft, leaving, setLeaving, touched } = state;
  const [earlier, setEarlier] = useState(false);
  const [editTime, setEditTime] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const set = (change: Partial<LogDraft>) => setDraft((current) => ({ ...current, ...change }));

  const stage = options?.stages.find((one) => one.slug === prospect.stage);
  const open = !["converted", "lost"].includes(prospect.stage);
  const stages = (options?.stages ?? []).filter((one) => one.kind === "open" && (one.is_active || one.slug === prospect.stage));
  const lostStage = options?.stages.find((one) => one.kind === "lost");
  const wonStage = hasPermission(me, "clients.manage") ? options?.stages.find((one) => one.kind === "won") : undefined;
  const reasons = (options?.lost_reasons ?? []).filter((one) => one.is_active);
  const lost = draft.stage === LOST;

  const waiting = (followUps ?? []).filter((row) => !row.done_at && !row.cancelled_at).sort((a, b) => `${a.due_on}${a.due_time ?? ""}`.localeCompare(`${b.due_on}${b.due_time ?? ""}`));
  const due = completes ? waiting.find((row) => row.id === completes) : waiting.find((row) => row.status !== "upcoming" || row.due_on <= cairoToday());
  const closes = draft.closes ?? (Boolean(completes) || draft.kind !== "note");
  const planned = waiting.some((row) => row.id !== due?.id || !closes);
  // a lead being worked always says its next step; a note, or a lead with one planned, may leave it as it is
  const step: NextStep | "" = draft.step || (!open || planned || draft.kind === "note" ? "none" : "");
  const results = OUTCOMES[draft.kind] ?? [];
  const missing = !followUps ? "" : results.length > 0 && !draft.outcome ? "Choose the result." : draft.kind === "note" && !draft.body.trim() ? "Write the note."
    : lost && !draft.reason ? "Choose why the lead was lost." : lost && reasons.find((one) => one.slug === draft.reason)?.requires_description && !draft.description.trim() ? "Say why the lead was lost."
      : !lost && !step ? "Choose the next step." : !lost && step === "date" && !draft.dueDay ? "Choose the next step." : "";
  const ready = Boolean(followUps) && !missing && !saving.isLoading;

  const choose = (next: NextStep) => {
    if (next === "none") { set({ step: next }); setEditTime(false); return; }
    const { day, time } = dueOf(next);
    set({ step: next, dueDay: day, dueTime: time });
    setEditTime(next === "date");
  };
  const chooseKind = (kind: LogDraft["kind"]) => set({ kind, outcome: "", nextKind: kind === "whatsapp" ? "whatsapp" : "call" });

  async function save(next: boolean) {
    if (!ready) return;
    setError(null);
    const result = await log(logInput({ ...draft, step }, prospect, closes ? due : undefined, draft.title.trim() || tx(draft.nextKind === "call" ? "Call · state" : FOLLOWUP_KIND_TEXT[draft.nextKind]!)));
    if (result.error) { setError(result.error); return; }
    toast.success(tx("The action is logged."));
    if (draft.stage === WON) { onClose(); if (!card) void navigate(leadPath(prospect)); } else if (next && onNext) onNext();
    else onClose();
  }
  const submit = (event: FormEvent) => { event.preventDefault(); void save(Boolean(onNext)); };
  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); void save(Boolean(onNext)); return; }
    const kind = KINDS[Number(event.code.replace(/^(Digit|Numpad)/, "")) - 1];
    const typing = event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement;
    if (kind && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) { event.preventDefault(); chooseKind(kind); }
  }

  const fields = fieldErrors(error);
  const said = [...new Set(Object.values(fields).flat())];
  const contact = shown[prospect.id];
  const reveal = (field: ContactField, kind: "call" | "whatsapp", name: string) => {
    if (!prospect.contacts[field]) return null;
    const Icon = KIND_ICON[kind];
    return <Button type="button" variant="secondary" title={tx(field === "phone" ? "Show the phone number" : "Show the WhatsApp number")} onClick={() => { if (draft.kind !== kind) chooseKind(kind); void show({ id: prospect.id, has_whatsapp: false }, field); }}><Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx(name)}</Button>;
  };

  return (
    <form onSubmit={submit} onKeyDown={onKeyDown} tabIndex={-1} className="flex min-h-0 flex-1 flex-col outline-none">
      <div data-testid="log-body" className={card ? "flex flex-col gap-3.5" : "flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-6 py-[22px] max-sm:px-4"}>
        {!card && <>
        {/* whose log it is stays at the top while the form scrolls: nothing slides under the close button. On a phone the two buttons scroll away */}
        <div className={cn("flex flex-wrap items-start gap-3 max-sm:contents sm:-mx-6 sm:px-6", HEAD_STAYS_WIDE)}>
          <div className={cn("flex min-w-0 flex-1 flex-col gap-[3px] max-sm:-mx-4 max-sm:flex-none max-sm:px-4", HEAD_STAYS_PHONE)}>
            <span className="text-[12px] font-medium text-t3">{tx("Log action")}</span>
            <SheetTitle className="m-0 flex text-[17px] font-semibold leading-[1.4] text-t1"><span className="sr-only">{tx("Log action")}: </span><span dir="auto" className="min-w-0 truncate">{prospect.name}</span></SheetTitle>
            <span className="flex min-w-0 flex-wrap items-center gap-2 text-[12.5px] text-t3">{prospect.brand_name && <span dir="auto" className="truncate">{prospect.brand_name}</span>}{stage && <StatusBadge {...stageLook(stage)}>{tx(stage.name)}</StatusBadge>}</span>
          </div>
          <div className="flex gap-2">{reveal("phone", "call", "Call · control")}{reveal("whatsapp", "whatsapp", "WhatsApp")}</div>
        </div>
        <SheetDescription className="sr-only">{tx("What is logged is never edited later: a correction is a new note.")}</SheetDescription>
        {contact && (contact.value
          ? <p role="status" className="m-0 flex items-center gap-2 rounded-lg bg-soft px-3 py-2"><Num className="select-all font-mono text-[13px] text-t1">{contact.value}</Num><span className="text-[11.5px] text-t3">{tx("Logged")}</span></p>
          : <FormError message={contact.error && tx(contact.error)} />)}
        <LastTime prospectId={prospect.id} />
        </>}

        <Choices label={tx("What did you do?")}>
          {KINDS.map((kind, index) => {
            const Icon = KIND_ICON[kind];
            return <Chip key={kind} tall on={draft.kind === kind} onClick={() => chooseKind(kind)}><Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx(kind === "call" ? "Call · state" : ACTIVITY_KIND_TEXT[kind]!)}{!card && <kbd aria-hidden="true" className={cn(KEY, "max-sm:hidden")}>{index + 1}</kbd>}</Chip>;
          })}
        </Choices>
        {results.length > 0 && <Choices label={tx("Result")}>{results.map((code) => <Chip key={code} on={draft.outcome === code} onClick={() => set({ outcome: code })}>{tx(code === "held" ? "Held · control" : OUTCOME_TEXT[code]!)}</Chip>)}</Choices>}

        <label className="flex flex-col gap-2"><span className={HEAD}>{tx(draft.kind === "note" ? "The note" : "What was said?")}</span>
          <Textarea rows={3} maxLength={2000} dir={draft.body ? "auto" : undefined} value={draft.body} onChange={(event) => set({ body: event.target.value })} className="min-h-[88px] rounded-lg px-3 py-2.5 leading-[1.7]" />
        </label>

        {earlier ? (
          <div role="group" aria-label={tx("When it happened")} className="flex flex-col gap-2 rounded-lg border border-line p-3">
            <span className="text-[12px] text-t3">{tx("When it happened, up to 30 days back")}</span>
            <div className="flex flex-wrap gap-2">
              <DatePicker value={draft.day} onChange={(day) => set({ day, time: day ? draft.time || "12:00" : "" })} placeholder={tx("Now")} aria-label={tx("Day")} display={(day) => formatDayIn(day, language)} className="w-[170px]" />
              <Input type="time" aria-label={tx("Time · control")} value={draft.time} disabled={!draft.day} onChange={(event) => set({ time: event.target.value })} className="w-[120px]" />
              {(draft.kind === "call" || draft.kind === "meeting") && <Input type="number" min={1} max={1440} inputMode="numeric" aria-label={tx("Minutes · control")} placeholder={tx("Minutes · control")} value={draft.duration} onChange={(event) => set({ duration: event.target.value })} className="w-[110px]" />}
            </div>
          </div>
        ) : <Button type="button" variant="ghost" className="h-auto self-start p-0 text-[12px] text-primary-text hover:bg-transparent hover:underline" onClick={() => setEarlier(true)}>{tx("It happened earlier, or add how long it took")}</Button>}

        {due && (
          <label className="flex items-center gap-2.5 text-[12.5px] text-t2">
            <Checkbox checked={closes} onCheckedChange={(on) => set({ closes: on === true })} />
            <span>{fill("Close the follow-up: {title}, {day}", { title: due.title, day: formatDayShortIn(due.due_on, language) })}</span>
          </label>
        )}

        {open && (
          <div className="flex flex-col gap-2">
            <Choices label={tx("Stage")} manage={<ManageListLink list="stages" />}>
              {stages.map((one) => <Chip key={one.slug} on={(draft.stage || prospect.stage) === one.slug} onClick={() => set({ stage: one.slug })}>{tx(one.name)}</Chip>)}
              {wonStage && <Chip on={draft.stage === WON} onClick={() => set({ stage: WON })}>{tx(wonStage.name)}</Chip>}
              {lostStage && <Chip on={lost} onClick={() => set({ stage: LOST })}>{tx(lostStage.name)}</Chip>}
            </Choices>
            {draft.stage && draft.stage !== prospect.stage && stage && <span className="text-[12px] text-t3">{fill("Was: {stage}", { stage: tx(stage.name) })}</span>}
            {draft.stage === WON && <span role="note" className="text-[12.5px] text-t2">{tx(card ? "After you save, press “Convert to client” above." : "After you save, the lead's page opens. Press “Convert to client” there.")}</span>}
          </div>
        )}
        {lost && (
          <div className="flex flex-col gap-2">
            <Choices label={tx("Why was the lead lost?")} manage={<ManageListLink list="lost_reasons" />}>{reasons.map((one) => <Chip key={one.slug} on={draft.reason === one.slug} onClick={() => set({ reason: one.slug })}>{tx(one.name)}</Chip>)}</Choices>
            <Input aria-label={tx("More about the reason")} placeholder={tx("More about the reason")} maxLength={500} value={draft.description} onChange={(event) => set({ description: event.target.value })} />
            <span className="text-[12px] text-t3">{tx("The lead's open follow-ups are cancelled.")}</span>
          </div>
        )}

        {!lost && draft.stage !== WON && (
          <div className="flex flex-col gap-2">
            <Choices label={tx("Next step")}>
              {NEXT_STEPS.map(({ value, name }) => <Chip key={value} on={step === value} onClick={() => choose(value)}>{value === "date" && <Calendar aria-hidden="true" strokeWidth={1.75} className="size-3.5" />}{tx(value === "date" ? "Pick a date · control" : name)}</Chip>)}
              <Chip on={step === "none"} onClick={() => choose("none")}>{tx(planned ? "Keep the one planned" : "No follow-up")}</Chip>
            </Choices>
            {step && step !== "none" && (
              <>
                {editTime ? (
                  <div className="flex flex-wrap gap-2 rounded-lg bg-soft p-2">
                    <DatePicker value={draft.dueDay} onChange={(dueDay) => set({ dueDay })} placeholder={tx("Pick a date")} aria-label={tx("Follow-up day")} display={(day) => formatDayIn(day, language)} className="w-[190px]" />
                    <Input type="time" aria-label={tx("Follow-up time")} value={draft.dueTime} onChange={(event) => set({ dueTime: event.target.value })} className="w-[130px]" />
                  </div>
                ) : (
                  <div className="flex h-[38px] items-center gap-2 rounded-lg bg-soft px-3 text-[13px] font-semibold text-t1">
                    <Calendar aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3" /><span>{formatLongDay(draft.dueDay, language)}{language === "ar" ? "،" : ","} {formatDayTimeIn(draft.dueTime, language)}</span>
                    <Button type="button" variant="ghost" className="ms-auto h-auto p-0 text-[12.5px] font-medium text-primary-text hover:bg-transparent hover:underline" onClick={() => setEditTime(true)}>{tx("Change time")}</Button>
                  </div>
                )}
                <div className="flex gap-2">
                  <Input aria-label={tx("What for?")} placeholder={tx("What for? For example: demo for him and his partner")} maxLength={200} dir={draft.title ? "auto" : undefined} value={draft.title} onChange={(event) => set({ title: event.target.value })} className="min-w-0 flex-1" />
                  <SelectField aria-label={tx("How")} value={draft.nextKind} onValueChange={(nextKind) => set({ nextKind })} className="h-8 w-[120px] flex-none" options={Object.entries(FOLLOWUP_KIND_TEXT).map(([value, name]) => ({ value, label: tx(value === "call" ? "Call · state" : name) }))} />
                </div>
              </>
            )}
          </div>
        )}
      </div>

      <div data-testid="log-footer" className={card ? "flex flex-col gap-2 pt-3.5" : "flex shrink-0 flex-col gap-2 border-t border-line px-6 py-3.5 max-sm:px-4"}>
        {isStale(error) ? (
          <div role="alert" className="flex flex-wrap items-center gap-2 text-[12.5px] text-bad"><span>{tx(crmErrorText(error))}</span>
            <Button type="button" variant="secondary" size="compact" onClick={() => { setError(null); dispatch(crmApi.util.invalidateTags(["Prospects"])); }}>{tx("Reload")}</Button></div>
        ) : <FormError message={error ? (said.length ? said.map(tx).join(" ") : tx(crmErrorText(error))) : null} />}
        {card ? (
          <>
            {missing && touched && <span className="text-[12px] text-t3">{tx(missing)}</span>}
            <Button type="submit" disabled={!ready} className="h-[34px] w-full">{tx("Save")}<kbd aria-hidden="true" className={cn(KEY, "max-sm:hidden")} dir="ltr">Ctrl ↵</kbd></Button>
          </>
        ) : leaving ? (
          <div role="alert" className="flex flex-wrap items-center gap-2 text-[13px] text-t1"><span>{tx("Close without saving what you wrote?")}</span>
            <Button type="button" variant="secondary" className="ms-auto" onClick={() => setLeaving(false)}>{tx("Go on")}</Button><Button type="button" variant="danger" onClick={onClose}>{tx("Close without saving")}</Button></div>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            {onNext && draft.stage !== WON && <Button type="submit" disabled={!ready} className="h-[34px]">{tx("Save and next")}<kbd aria-hidden="true" className={cn(KEY, "max-sm:hidden")} dir="ltr">Ctrl ↵</kbd></Button>}
            <Button type={onNext && draft.stage !== WON ? "button" : "submit"} variant={onNext && draft.stage !== WON ? "secondary" : "default"} disabled={!ready} className="h-[34px]" onClick={onNext && draft.stage !== WON ? () => void save(false) : undefined}>{tx("Save")}</Button>
            {missing && touched && <span className="text-[12px] text-t3">{tx(missing)}</span>}
            <Button type="button" variant="ghost" className="ms-auto h-[34px]" onClick={leave}>{tx("Cancel")}<kbd aria-hidden="true" className={cn(KEY, "max-sm:hidden")}>Esc</kbd></Button>
          </div>
        )}
      </div>
    </form>
  );
}

/** Log action over the page it was opened from (board 72). */
export function LogSheet({ prospect, completes, onClose, onNext }: { prospect: ProspectDetail; completes?: string; onClose: () => void; onNext?: () => void }) {
  const state = useLogDraft();
  const leave = () => { if (state.touched && !state.leaving) state.setLeaving(true); else onClose(); };
  return (
    <Sheet open onOpenChange={(next) => { if (!next) leave(); }}>
      <SheetContent onOpenAutoFocus={(event) => { event.preventDefault(); (event.currentTarget as HTMLElement).querySelector<HTMLElement>("[role=radio]")?.focus(); }}
        className="flex w-full flex-col gap-0 p-0 sm:max-w-[540px]">
        <LogForm prospect={prospect} completes={completes} state={state} leave={leave} onClose={onClose} onNext={onNext} />
      </SheetContent>
    </Sheet>
  );
}

/** Log action beside the lead's story (board 71). `onSaved` gives it a clean form. */
export function LogCard({ prospect, onSaved }: { prospect: ProspectDetail; onSaved: () => void }) {
  const tx = useBoardText();
  const state = useLogDraft();
  return (
    <section aria-labelledby="log-card" className="flex flex-col gap-3.5 rounded-xl border border-primary bg-surface p-4 shadow-field-focus">
      <h2 id="log-card" className="m-0 text-[14.5px] font-semibold text-t1">{tx("Log action")}</h2>
      <LogForm card prospect={prospect} state={state} leave={onSaved} onClose={onSaved} />
    </section>
  );
}

/** The button that opens the sheet on a lead's own page. */
export function LogButton({ prospect, className }: { prospect: ProspectDetail; className?: string }) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button type="button" className={className} onClick={() => setOpen(true)}><SquareCheckBig aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Log action")}</Button>
      {open && <LogSheet prospect={prospect} onClose={() => setOpen(false)} />}
    </>
  );
}
