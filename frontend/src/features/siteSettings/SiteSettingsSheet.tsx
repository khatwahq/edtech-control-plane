import { type ChangeEvent, type ClipboardEvent, type DragEvent, type FormEvent, type ReactNode, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Lock, TriangleAlert } from "lucide-react";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { FormField, TextAreaControl, TextControl } from "@/components/ui/form-field";
import { SheetBody, SheetFooter, SheetFrame } from "@/components/ui/form-sheet";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Hints, JobLine, SiteValue } from "./parts";
import { type SiteServer, type SiteSettings, readSince, useChangeSiteSettingsMutation, useRefreshSiteSettingsMutation } from "./siteSettingsApi";
import {
  CONTACT_FIELDS, type Draft, type FieldKey, type Line, ONE_LINE, PAYMENT_FIELDS, REFUSED, STOPPED_CHECKING, type Second, type SiteField, WHO_FINISHES, changeOf, clean, failedReadOf, hasArabicDigits, hasBreaks, hintsOf, inOrder, isOlder, latinDigits, isWorking, linesOf, onOneLine, openExams, problemOf,
  reasonOf, sameValue, secondAgrees, serversOf, stillChecks, takesEdits, tidy, valueOf, valuesOn, verdictOf,
} from "./siteSettingsRules";
import { namesOf } from "./text";

/** Not remembered and not looked at by the browser: no autofill, no spelling service. */
const PRIVATE = { autoComplete: "off", autoCorrect: "off", autoCapitalize: "off", spellCheck: false } as const;

function Note({ tone = "plain", children }: { tone?: "plain" | "warn" | "bad"; children: ReactNode }) {
  return (
    <div role="note" className={cn("flex items-start gap-2 rounded-lg px-3.5 py-2.5 text-[12.5px] leading-[1.7]", tone === "warn" ? "bg-warn-tint text-warn-text" : tone === "bad" ? "bg-bad-tint text-bad" : "bg-soft text-t2")}>
      {tone !== "plain" && <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3.5 flex-none" />}<div className="min-w-0">{children}</div>
    </div>
  );
}

/** A tick with its sentence: something the person says yes to on purpose. */
function Tick({ checked, onChange, children }: { checked: boolean; onChange: (on: boolean) => void; children: string }) {
  const id = useId();
  return (
    <div className="flex items-start gap-2.5">
      <Checkbox id={id} checked={checked} onCheckedChange={(on) => onChange(on === true)} className="mt-0.5" />
      <label htmlFor={id} className="min-w-0 text-[13px] leading-[1.6] text-t1">{children}</label>
    </div>
  );
}

/** What was done to a typed text in its field. */
interface Tidied { digits: boolean; marks: boolean }
const AS_TYPED: Tidied = { digits: false, marks: false };
/** Tidies the text in the field itself, with the cursor where it was, so that what the eye sees is what is sent. */
function tidyField(field: SiteField, input: HTMLInputElement | HTMLTextAreaElement, before: Tidied): Tidied {
  const typed = input.value;
  const tidied = tidy(field, typed);
  if (tidied === typed) return before;
  const places = [input.selectionStart, input.selectionEnd].map((place) => tidy(field, typed.slice(0, place ?? typed.length)).length); // a mark before the cursor is gone
  input.value = tidied;
  input.setSelectionRange(places[0]!, places[1]!);
  return { digits: before.digits || (field.digits === true && latinDigits(typed) !== typed), marks: before.marks || tidied.length < typed.length };
}
function TidiedNote({ done }: { done: Tidied }) {
  const fill = useFilledBoardText();
  const said = [done.digits && fill("Arabic digits were turned into 0-9."), done.marks && fill("Hidden marks that came with the text were taken out.")].filter((text) => text !== false);
  return said.length > 0 && <span role="status" className="flex flex-col text-[12px] leading-[1.6] text-t3">{said.map((text) => <span key={text}>{text}</span>)}</span>;
}

/** One field of the edit step: what stands on the servers, what was typed, and in words what an empty field means. */
function EditField({ field, servers, typed, error, pressed, onType, onUndo }: {
  field: SiteField; servers: SiteServer[]; typed: string | undefined; error?: string; pressed: boolean; onType: (value: string | undefined) => void; onUndo: () => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const groups = valuesOn(servers, field.key);
  const base = groups[0]?.value;
  const contact = field.key.startsWith("contact.");
  const problem = typed === undefined ? undefined : problemOf(field.key, typed);
  const emptied = typed !== undefined && clean(typed, field.key) === "" && !servers.every((server) => sameValue(field.key, valueOf(server, field.key), ""));
  const builtIn = typed === undefined && contact && base === null && groups.length === 1; // with several, each says its own below
  const notSet = typed === undefined && contact && servers.some((server) => valueOf(server, field.key) === null);
  const inArabic = typed === undefined && groups.length === 1 && hasArabicDigits(field, base); // never the first server's value over another's
  const [tidied, setTidied] = useState(AS_TYPED);
  const [several, setSeveral] = useState(false);
  // the browser would take the line breaks out and make one number of two
  const oneLine = (event: ClipboardEvent | DragEvent) => {
    const stops = hasBreaks(("clipboardData" in event ? event.clipboardData : event.dataTransfer).getData("text"));
    if (stops) event.preventDefault();
    setSeveral(stops);
  };
  const change = (value: string) => {
    // back to what stands on every one of the servers, or a null typed in and wiped again: not a change
    if (servers.every((server) => (valueOf(server, field.key) ?? "") === value)) onType(undefined);
    else onType(value);
  };
  const help = several ? <span role="status" className="text-warn-text">{fill("Nothing was pasted: the text has more than one line, or a tab in it, and this field takes one line. Copy one value only.")}</span>
    : problem ? <span className="text-warn-text">{fill(problem)}</span>
    : emptied ? <span className="text-warn-text">{fill("Nothing will be shown to students here.")}</span>
    : hintsOf(field, typed ?? base).length > 0 ? <Hints field={field} value={typed ?? base} />
    : typed === undefined && base === undefined ? fill("What stands there now is not known.")
    : builtIn ? fill("Not set here: the site shows what was built into it. It stays so if you leave this field.")
    : typed === undefined && groups.length === 1 && sameValue(field.key, base, "") ? fill("Nothing is shown")
    : field.help && fill(field.help);
  const props = {
    ...PRIVATE, value: typed ?? base ?? "", dir: field.mono || field.ltr ? "ltr" : "auto",
    onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      setSeveral(false);
      setTidied(tidyField(field, event.target, tidied));
      change(event.target.value);
    },
  } as const;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <FormField label={fill(field.label)} help={help} error={error ?? (pressed && problem ? fill(problem) : undefined)}>
        {field.key === "payment.instructions" ? <TextAreaControl {...props} rows={4} /> : <TextControl {...props} value={onOneLine(props.value)} onPaste={oneLine} onDrop={oneLine} mono={field.mono} style={field.mono ? inOrder(props.value) : undefined} inputMode={field.key === "contact.phone" || field.key === "contact.whatsapp" ? "tel" : undefined} />}
      </FormField>
      {typed !== undefined && <TidiedNote done={tidied} />}
      {(typed !== undefined || notSet || inArabic) && (
        <span className="flex flex-wrap gap-2">
          {typed !== undefined && <Button type="button" variant="ghost" size="compact" className="-ms-2" onClick={() => { setTidied(AS_TYPED); onUndo(); }}>{fill("Undo this change")}</Button>}
          {inArabic && <Button type="button" variant="ghost" size="compact" className="-ms-2" onClick={() => onType(tidy(field, base!))}>{fill("Write it in 0-9 digits")}</Button>}
          {notSet && <Button type="button" variant="ghost" size="compact" className="-ms-2" onClick={() => onType("")}>{fill("Show nothing instead")}</Button>}
        </span>
      )}
      {groups.length > 1 && (
        <div role="group" aria-label={fill("{field}: the servers differ", { field: fill(field.label) })} className="flex flex-col gap-2 rounded-lg bg-warn-tint px-3 py-2.5">
          <span className="text-[12px] text-warn-text">{fill("The servers differ. What you write here will stand on all of them; untouched, each keeps its own.")}</span>
          {groups.map((group) => (
            <div key={namesOf(group.servers, language)} className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <Mono className="text-[12px] text-t2">{namesOf(group.servers, language)}</Mono>
              <span className="flex min-w-0 flex-1 basis-[160px]"><SiteValue field={field} value={group.value} /></span>
              {typeof group.value === "string" && group.value !== "" && (
                <Button type="button" variant="secondary" size="compact" onClick={() => onType(tidy(field, group.value!))}
                  aria-label={fill("{field}: use the value of {servers} on all", { field: fill(field.label), servers: namesOf(group.servers, language) })}>{fill("Use it on all")}</Button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Every value that comes into force although the person did not type it here: it stands in the server's file already. */
function InForce({ title, fields, server }: { title: string; fields: SiteField[]; server: SiteServer }) {
  const fill = useFilledBoardText();
  return (
    <section aria-label={title} className="flex flex-col gap-1">
      <h3 className="m-0 text-[13px] font-semibold text-t1">{title}</h3>
      <dl className="m-0 flex flex-col">
        {fields.map((field, index) => (
          <div key={field.key} className={cn("flex items-baseline gap-3 py-2", index > 0 && "border-t border-line")}>
            <dt className="w-[112px] flex-none text-[12px] text-t3">{fill(field.label)}</dt>
            <dd className="m-0 flex min-w-0 flex-1 flex-col items-start gap-1"><SiteValue field={field} value={valueOf(server, field.key)} className={field.money && "font-medium"} /><Hints field={field} value={valueOf(server, field.key)} /></dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The old value, then the new one; with several servers and several old values, one old line per server. */
function ChangeLine({ line, servers, inFile, children }: { line: Line; /** To how many servers the request goes. */ servers: number; /** The old value is the one in the file of a cut-off change: nobody knows whether students see it. */ inFile: boolean; children?: ReactNode }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const names = line.from.length > 1 || line.from[0]!.servers.length < servers; // which ones, unless it is all of them alike
  return (
    <li className="flex flex-col gap-2.5 border-t border-line py-3.5 first:border-t-0 first:pt-0">
      <span className="text-[13px] font-semibold text-t1">{fill(line.field.label)}</span>
      <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1.5">
        {line.from.map((group) => [
          <dt key={`t${group.servers[0]!.server}`} className="min-w-[52px] text-[12px] text-t3">{fill(inFile ? "In the file" : "Now")}</dt>,
          <dd key={`d${group.servers[0]!.server}`} className="m-0 flex min-w-0 flex-col items-start">
            {names && <Mono className="text-[12px] text-t3">{namesOf(group.servers, language)}</Mono>}
            <SiteValue field={line.field} value={group.value} className="text-t2" />
          </dd>,
        ])}
        <dt className="text-[12px] text-t3">{fill("New · section")}</dt>
        <dd className="m-0 flex min-w-0 flex-col items-start gap-1"><SiteValue field={line.field} value={line.value} className="font-medium" /><Hints field={line.field} value={line.value} /></dd>
      </dl>
      {children}
    </li>
  );
}

/** A money value's second step: typed again by hand, since a wrong digit sends students' money to a stranger. */
function SecondStep({ line, second, error, pressed, onGive }: { line: Line; second: Second; error?: string; pressed: boolean; onGive: (value: string | true | undefined) => void }) {
  const fill = useFilledBoardText();
  const [pasted, setPasted] = useState(false);
  const [tidied, setTidied] = useState(AS_TYPED);
  const money = line.field.money!;
  const given = second[money];
  if (line.value === "") return <><Tick checked={given === true} onChange={(on) => onGive(on || undefined)}>{fill(line.field.emptying!)}</Tick><FormError message={error} /></>;
  const refuse = (event: ClipboardEvent | DragEvent) => { event.preventDefault(); setPasted(true); };
  const typed = typeof given === "string" ? given : "";
  const agrees = secondAgrees(line, second);
  const differs = typed !== "" && !agrees && (pressed || !line.value.startsWith(clean(typed)));
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <FormField label={fill("Type it again: {field}", { field: fill(line.field.label) })}
        error={error ?? (differs ? fill("It is not the same as the new value above. Check both.") : pressed && !agrees ? fill("Type the new value a second time.") : undefined)}
        help={pasted && !agrees ? <span className="text-warn-text">{fill("Paste is off here: a copied mistake would pass this check. Type it by hand.")}</span>
          : agrees ? fill("The two are the same.") : fill("By hand, not pasted: students send their money to this.")}>
        <TextControl {...PRIVATE} mono style={inOrder(typed)} value={typed} onPaste={refuse} onDrop={refuse} onChange={(event) => { setTidied(tidyField(line.field, event.target, tidied)); onGive(event.target.value); }} />
      </FormField>
      {typed !== "" && <TidiedNote done={tidied} />}
    </div>
  );
}

/** What the person looked at: the stored values, the servers, and whether a change there is cut off. */
const stampOf = (data: SiteSettings, servers: SiteServer[]) => `${data.version} ${servers.map((server) => `${server.server}${server.unfinished_change === true ? "!" : ""}`).join(" ")}`;

type Jobs = Record<string, string | undefined>;
const jobsOf = (servers: SiteServer[]): Jobs => Object.fromEntries(servers.map((server) => [server.server, server.last_change?.id]));
interface Sent { servers: string[]; jobs: Jobs }
/** A press whose answer never came: the servers it was for, each with its last change before it, what was to stand there (null: a finish), and how the read after it went. */
interface Lost { before: Jobs; wanted: Line[] | null; read: "reading" | "failed" | "done" }
const isLost = (error: Partial<ApiError>) => error.status === 0 || (error.status ?? 0) >= 500;
const LOST = "No answer came back, so it is not known whether the change was sent. The card shows it if it was.";

/**
 * The one sheet that changes them: the fields, then old and new line by line with the second typing of money values, then
 * what each server did. The servers are read again when it opens. What was typed is kept here only, until it closes.
 * For the one server (`only`) whose last change was cut off it has two more ways: `finish` shows every value of the file
 * and sends no key, `correct` is the form with the file's values. Both show all that comes into force.
 */
export function SiteSettingsSheet({ clientId, clientName, data: page, start, only, close }: {
  clientId: string; clientName: string; data: SiteSettings; start: "edit" | "finish" | "correct"; only?: string; close: () => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [refresh] = useRefreshSiteSettingsMutation();
  /** The newest answer this sheet got itself. Nothing is said or sent from page data that is older than it. */
  const [answer, setAnswer] = useState<{ stood: SiteSettings; now: SiteSettings } | null>(null);
  const data = answer && isOlder(page, answer) ? answer.now : page;
  const latest = useRef(page);
  useLayoutEffect(() => { latest.current = page; });
  const take = useCallback((now: SiteSettings) => setAnswer({ stood: latest.current, now }), []); // always together with what is said about it
  const [refreshed, setRefreshed] = useState<"going" | "ok" | "failed">("going");
  const [old, setOld] = useState(false); // refused, and then the card could not be read: what is shown here is known to be old
  const [send] = useChangeSiteSettingsMutation();
  const [draft, setDraft] = useState<Draft>({});
  const [left, setLeft] = useState<string[]>([]); // servers the person took out
  const [way, setWay] = useState(start);
  const finishes = way === "finish";
  const [step, setStep] = useState<"edit" | "confirm" | "sent">(finishes ? "confirm" : "edit");
  /** The version and servers the confirm step was opened on: when they move, the person looks again. */
  const [seen, setSeen] = useState(() => stampOf(data, data.servers.filter((server) => server.server === only)));
  const [second, setSecond] = useState<Second>({});
  const [accepted, setAccepted] = useState<string | null>(null);
  const [pressed, setPressed] = useState(false);
  const [behind, setBehind] = useState(false);
  const [refused, setRefused] = useState<Partial<ApiError> | null>(null);
  const [busy, setBusy] = useState(false); // from the press until the step after it: the answer may arrive on the page first
  const under = useRef(false); // the same at once: several presses may come before `busy` is on the page
  const [sent, setSent] = useState<Sent | null>(null);
  const [lost, setLost] = useState<Lost | null>(null);
  const openedFor = useRef(clientId);
  // after a lost answer: a change came in since. Nobody can say whose it is, so each server's values are compared with what was typed
  const asked = lost ? data.servers.filter((server) => Object.hasOwn(lost.before, server.server)) : [];
  const came = lost?.read === "done" && asked.some((server) => server.last_change && server.last_change.id !== lost.before[server.server]);
  const verdicts = lost && came ? asked.map((server) => ({ server, verdict: verdictOf(server, lost.wanted, lost.before[server.server]) })) : [];
  const waits = verdicts.some(({ verdict }) => verdict.is === "waits");
  const lookAgain = !waits && verdicts.some(({ verdict }) => verdict.is === "missing");
  const notKnown = lost !== null && (lost.read !== "done" || (came && !lookAgain)); // nothing is sent until a new read has come back, and what came in has ended
  const dispatch = useAppDispatch();
  const wanted = useRef(new AbortController()); // aborted with the sheet: a code window that is still open goes too
  useEffect(() => {
    if (wanted.current.signal.aborted) wanted.current = new AbortController();
    return () => wanted.current.abort();
  }, []);

  const landed = useCallback((result: { data?: SiteSettings; error?: unknown }) => {
    if (result.data) {
      take(result.data);
      setOld(false);
    }
    setRefreshed(result.error ? "failed" : "ok");
  }, [take]);
  // read again once, when the sheet opens
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current) return;
    opened.current = true;
    void refresh(clientId).then(landed);
  }, [clientId, landed, refresh]);
  const reading = refreshed === "going" || data.servers.some((server) => isWorking(server.job) && server.job?.action === "show");
  const readAgain = refreshed === "ok";

  const known = data.servers.filter(only ? (server) => server.server === only && server.state === "known" : takesEdits);
  const others = data.servers.filter(only ? (server) => server.server === only && server.state !== "known" : (server) => !takesEdits(server)); // left out, each with its reason
  const onlyName = data.servers.find((server) => server.server === only)?.name ?? "";
  const targets = known.filter((server) => !left.includes(server.server));
  const allowed = data.can_edit;
  const lines = finishes ? [] : linesOf(draft, targets, allowed);
  const goes = lines.length > 0 ? serversOf(lines, targets) : targets; // only the servers on which something changes
  const cut = only ? targets.find((server) => server.unfinished_change === true) : undefined; // its whole file comes into force
  const nothingLeft = finishes && !cut;
  const problems = lines.filter((line) => problemOf(line.field.key, line.value));
  const now = stampOf(data, targets);
  const moved = step === "confirm" && !busy && (seen !== now || came);
  const shown = came && !lookAgain ? "check" : moved && !finishes ? "edit" : step;
  const fields = fieldErrors(refused);
  const code = refused?.code;

  const exams = goes.map((server) => ({ server, count: openExams(server, readAgain) }));
  const inside = exams.filter((entry) => entry.count !== null && entry.count > 0);
  const unknown = exams.filter((entry) => entry.count === null);
  const asksTick = inside.length > 0 || unknown.length > 0;
  const examsNow = exams.map((entry) => `${entry.server.server} ${entry.count}`).join(" "); // a tick is for these numbers only
  const agreed = accepted === examsNow;

  function type(key: FieldKey, value: string | undefined) {
    setRefused(null);
    if (!notKnown && !came) setLost(null); // what came in is said until the next confirm step
    setDraft((before) => {
      const next = { ...before };
      if (value === undefined) delete next[key];
      else next[key] = value;
      return next;
    });
  }
  function toEdit(isBehind = false) {
    setStep("edit");
    setPressed(false);
    setBehind(isBehind);
  }
  function toConfirm(version = now) {
    setSeen(version);
    setSecond({});
    setAccepted(null);
    setPressed(false);
    setBehind(false);
    setRefused(null);
    if (!notKnown) setLost(null);
    setStep("confirm");
  }
  function next(event: FormEvent) {
    event.preventDefault();
    setPressed(true);
    if (reading || busy || old || lines.length === 0 || problems.length > 0) return;
    toConfirm();
  }
  /** One at a time: a press while another is under way does nothing. */
  async function once(work: () => Promise<void>) {
    if (under.current) return;
    under.current = true;
    try { await work(); } finally { under.current = false; }
  }
  async function readFirst() {
    setRefreshed("going");
    const result = await refresh(clientId);
    landed(result);
    setRefused((result.error as Partial<ApiError> | undefined) ?? null);
  }
  /** After a refusal what is shown may be old: nobody goes on before it was read again. */
  async function catchUp() {
    setBusy(true);
    const now = await dispatch(readSince(clientId, Date.now()));
    if (now) take(now);
    setOld(!now);
    setBusy(false);
  }
  /** After a lost answer: reads what stands there now. */
  async function findOut({ before, wanted }: Omit<Lost, "read">) {
    const since = Date.now();
    setBusy(true);
    setLost({ before, wanted, read: "reading" });
    const now = await dispatch(readSince(clientId, since));
    if (now) take(now);
    setBusy(false);
    setLost({ before, wanted, read: now ? "done" : "failed" });
  }
  function confirm(event: FormEvent) {
    event.preventDefault();
    setPressed(true);
    if (busy || reading || old || notKnown || (finishes && (moved || nothingLeft)) || !lines.every((line) => secondAgrees(line, second)) || (asksTick && !agreed)) return;
    void once(press);
  }
  async function press() {
    if (openedFor.current !== clientId) return close(); // typed for another client: never sent here
    setRefused(null);
    setLost(null);
    setBusy(true);
    const before = jobsOf(goes);
    const result = await send({ clientId, change: changeOf(lines, goes, data.version, second, asksTick && agreed), wanted: wanted.current.signal });
    if (wanted.current.signal.aborted) return; // closed meanwhile
    if (result.error && isLost(result.error as Partial<ApiError>)) return findOut({ before, wanted: finishes ? null : lines });
    const jobs = jobsOf(result.data?.servers ?? []);
    // an answer that does not name a new change on each server says as little as none
    if (result.data && goes.some((server) => !jobs[server.server] || jobs[server.server] === before[server.server])) return findOut({ before, wanted: finishes ? null : lines });
    if (result.error) {
      const error = result.error as Partial<ApiError>;
      setRefused(error);
      const names = Object.keys(fieldErrors(error));
      if (error.code === "stale_version" || error.code === "unfinished_change" || error.code === "not_offered" || error.code === "never_read" || names.some((name) => !name.startsWith("confirm_payment."))) {
        setPressed(false);
        if (!finishes) setStep("edit");
      }
      return catchUp();
    }
    if (result.data) take(result.data);
    setBusy(false);
    setSent({ servers: goes.map((server) => server.server), jobs });
    setPressed(false);
    setStep("sent");
  }

  const refusedServer = data.servers.find((server) => server.server === refused?.server)?.name;
  const refusedText = came ? null : lost ? fill(lost.read === "done" ? "The change is not recorded yet. You can send it again." : LOST) : !refused ? null
    : only && code === "permission_denied" ? fill(WHO_FINISHES)
    : !finishes && Object.keys(fields).some((name) => name !== "servers") ? null
    : fields.servers ? fill(REFUSED.servers!)
    : code && Object.hasOwn(REFUSED, code) ? fill(REFUSED[code]!, { server: refusedServer ?? fill("a server") }) : describeApiError(refused);

  const refusal = (
    <>
      <FormError message={refusedText} />
      {lost?.read === "failed" && (
        <div className="flex flex-col items-start gap-2 text-[12.5px] leading-[1.7] text-t2">
          <span>{fill("The card could not be read again either. Until it is read, nothing more can be sent from here.")}</span>
          <Button type="button" variant="secondary" size="compact" onClick={() => void once(() => findOut(lost))}>{fill("Read again")}</Button>
        </div>
      )}
      {old && (
        <div className="flex flex-col items-start gap-2 text-[12.5px] leading-[1.7] text-t2">
          <span>{fill("The card could not be read again. Until it is read, nothing more can be sent from here.")}</span>
          <Button type="button" variant="secondary" size="compact" disabled={busy} onClick={() => void once(catchUp)}>{fill("Read again")}</Button>
        </div>
      )}
      {code === "never_read" && !old && <Button type="button" variant="secondary" size="compact" className="self-start" disabled={reading} onClick={() => void once(readFirst)}>{fill(reading ? "Reading…" : "Read again")}</Button>}
    </>
  );

  const title = way === "edit" ? fill("Contact and payment: {client}", { client: clientName })
    : fill(finishes ? "Finish the change: {server}" : "Correct the change: {server}", { server: onlyName });
  const frame = (children: ReactNode) => (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetFrame title={title} description={fill("Changes what this client's students see on its site.")}>{children}</SheetFrame>
    </Dialog>
  );

  const cameIn = <p className="m-0">{fill("No answer came back, and a change came in since: this one or somebody else's.")}{waits && ` ${fill("Nothing more is sent from here until it has ended.")}`}</p>;
  /** The latest change there, never in its own words: they would read as if they were about what was typed. Only a site that may be down stays an alarm. */
  const latestOf = (server: SiteServer) => {
    const change = server.last_change;
    if (isWorking(change)) return <JobLine job={change!} server={server} />;
    if (isWorking(server.job)) return <JobLine job={server.job!} server={server} />;
    if (change?.state === "unclear") return (
      <span className="flex flex-col items-start gap-1.5 text-[12.5px] leading-[1.7] text-t2">
        <StatusBadge tone="warn" dot>{fill("Not known yet")}</StatusBadge>
        <span>{fill("It is not known yet how the latest change on this server ended. It may be somebody else's.")}</span>
        <span>{fill(stillChecks(change, Date.now()) ? "The panel finds out by itself, in 40 minutes at most if it can reach the server." : STOPPED_CHECKING)}</span>
      </span>
    );
    if (change?.state !== "failed" || change.id === lost?.before[server.server]) return null;
    return reasonOf(change).site === "down" ? <JobLine job={change} server={server} /> : <span className="text-[12.5px] leading-[1.7] text-t2">{fill("The latest change on this server failed. It may be somebody else's.")}</span>;
  };
  const readButton = <Button type="button" variant="secondary" size="compact" disabled={reading} onClick={() => void once(readFirst)}>{fill(reading ? "Reading…" : "Read again")}</Button>;
  if (shown === "check") {
    return frame(
      <>
        <SheetBody>
          <Note>{cameIn}</Note>
          <ul aria-live="polite" className="m-0 flex list-none flex-col p-0">
            {verdicts.map(({ server, verdict }) => (
              <li key={server.server} className="flex flex-col items-start gap-2 border-t border-line py-3.5 first:border-t-0 first:pt-0">
                <Mono className="text-[13px] font-medium text-t1">{server.name}</Mono>
                {verdict.is === "waits" ? <>{latestOf(server)}{server.last_change?.state === "unclear" && !isWorking(server.job) && readButton}</> : (
                  <>
                    <span className="text-[13px] leading-[1.7] text-t1">{fill(
                      verdict.is === "missing" ? "It ended, and what you sent is not all there." : verdict.is === "unknown" ? "It is not known whether these values are in force on this server. Read it again."
                        : lost?.wanted === null ? "Nothing is cut off on this server any more. Its values now stand on the card: look at them." : "These values are on the server now.",
                    )}</span>
                    {latestOf(server)}
                    {verdict.is === "unknown" && readButton}
                  </>
                )}
              </li>
            ))}
          </ul>
        </SheetBody>
        <SheetFooter><FormError message={refused ? describeApiError(refused) : null} /><div className="flex justify-end"><Button type="button" size="large" onClick={close}>{fill("Close")}</Button></div></SheetFooter>
      </>,
    );
  }
  /** Back at the fields, or at the values of a finish: what does not stand there, server by server. */
  const notThere = came && lookAgain && (
    <Note tone="warn">
      <div className="flex flex-col items-start gap-1.5">
        {cameIn}
        {verdicts.map(({ server, verdict }) => (
          <div key={server.server} className="flex flex-col items-start gap-1.5">
            <span>{verdict.is === "missing" && lost?.wanted ? fill("{server}: not there now: {fields}.", { server: server.name, fields: new Intl.ListFormat(language, { type: "conjunction" }).format(verdict.fields.map((field) => fill(field.label))) })
              : fill(verdict.is === "missing" ? "{server}: the change is still cut off." : verdict.is === "there" ? "{server}: these values are there now." : "{server}: it is not known whether these values are in force there.", { server: server.name })}</span>
            {latestOf(server)}
          </div>
        ))}
        {lost?.wanted && <span>{fill("What you typed is still here. Look at what stands there now, then go on if it is still right.")}</span>}
      </div>
    </Note>
  );

  if (shown === "sent" && sent) {
    const rows = sent.servers.flatMap((id) => data.servers.find((server) => server.server === id) ?? []);
    /** How a server stands after the request: its own job, which the API keeps as `last_change` also after a later read. */
    const stateOf = (server: SiteServer): { working: boolean; again: "edit" | "confirm" | null; body: ReactNode } => {
      const change = server.last_change;
      if (!change) return { working: true, again: null, body: <span className="text-[12.5px] text-t3">…</span> };
      if (change.id !== sent.jobs[server.server]) return { working: false, again: null, body: <span className="text-[12.5px] text-t2">{fill("Another change came after yours. The card shows how it stands.")}</span> };
      return { working: isWorking(change), again: change.state !== "failed" || (!only && server.unfinished_change === true) ? null : reasonOf(change).again, body: <JobLine job={change} server={server} /> };
    };
    const states = rows.map((server) => ({ server, ...stateOf(server) }));
    const settled = states.every((row) => !row.working);
    const again = (server: SiteServer, how: "edit" | "confirm") => {
      const only = data.servers.filter((entry) => entry.server !== server.server).map((entry) => entry.server);
      setLeft(only); // the others are done, or have their own Try again
      setSent(null);
      const field = server.last_change?.reason === "bad_value" ? server.last_change.field : null;
      setRefused(field ? { code: "bad_value", fields: { [field]: ["The server did not accept the value."] } } : null); // marked until it is typed in
      setRefreshed("going");
      void refresh(clientId).then(landed); // what stands there now, and who is inside an exam
      if (how === "edit" && !finishes) toEdit();
      else toConfirm(stampOf(data, [server]));
    };
    return frame(
      <>
        <SheetBody>
          <p className="m-0 text-[13px] leading-[1.7] text-t2">{fill(only ? "You may close this: the card shows the same." : "Each server changes by itself. You may close this: the card shows the same.")}</p>
          <ul aria-live="polite" className="m-0 flex list-none flex-col p-0">
            {states.map(({ server, body, again: how }) => (
              <li key={server.server} className="flex flex-col items-start gap-2 border-t border-line py-3.5 first:border-t-0 first:pt-0">
                <Mono className="text-[13px] font-medium text-t1">{server.name}</Mono>
                {body}
                {how && <Button type="button" variant="secondary" size="compact" disabled={!settled} onClick={() => again(server, how)} aria-label={`${fill("Try again")}: ${server.name}`}>{fill("Try again")}</Button>}
              </li>
            ))}
          </ul>
        </SheetBody>
        <SheetFooter><div className="flex justify-end"><Button type="button" size="large" onClick={close}>{fill("Close")}</Button></div></SheetFooter>
      </>,
    );
  }

  const readingLine = reading && <p role="status" className="m-0 text-[12.5px] text-t3">{fill("Reading the servers again, so that you see what stands there now…")}</p>;
  // the server's own check of the second typing, in this form's words
  const secondError = (line: Line) => (line.field.money && fields[`confirm_payment.${line.field.money}`] ? fill("It is not the same as the new value above. Check both.") : undefined);
  if (shown === "confirm") {
    return frame(
      <form onSubmit={confirm} noValidate className="flex min-h-0 flex-1 flex-col">
        <SheetBody>
          {notThere}
          {readingLine}
          {finishes && moved && !reading && (
            <Note tone="warn">
              <p className="m-0">{fill(REFUSED.stale_version!)}</p>
              {cut && <Button type="button" variant="secondary" size="compact" className="mt-1.5" onClick={() => toConfirm()}>{fill("I have looked at them")}</Button>}
            </Note>
          )}
          {finishes && !reading && refreshed === "failed" && <Note tone="warn">{fill("The servers could not be read again. You see the values of the last read.")}</Note>}
          {nothingLeft && !reading && <Note>{fill(targets.length > 0 ? "No change is cut off on this server any more, so there is nothing to finish." : "The server could not be read, so it is not known what would come into force. Nothing can be sent now.")}</Note>}
          {finishes ? cut && (
            <>
              <p className="m-0 text-[13px] leading-[1.7] text-t2">{fill("The change on {server} was cut off. These are the values in its file, and all of them come into force on the site. Look at each one, the payment numbers first.", { server: cut.name })}</p>
              <InForce title={fill("Comes into force")} fields={[...PAYMENT_FIELDS, ...CONTACT_FIELDS]} server={cut} />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[12.5px] leading-[1.7] text-t2">
                <span>{fill("Is a value wrong? Then do not finish it.")}</span>
                <Button type="button" variant="secondary" size="compact" onClick={() => { setWay("correct"); setRefused(null); toEdit(); }}>{fill("Correct it")}</Button>
              </div>
            </>
          ) : cut ? <p className="m-0 text-[13px] leading-[1.7] text-t2">{fill("Goes to: {servers}. All the values below come into force on the site, also the ones you did not change.", { servers: cut.name })}</p>
          : <p className="m-0 text-[13px] leading-[1.7] text-t2">{fill("Goes to: {servers}. Every other field stays as it is on each server.", { servers: namesOf(goes, language) })}</p>}
          {lines.length > 0 && <ul className="m-0 list-none p-0">
            {lines.map((line) => (
              <ChangeLine key={line.field.key} line={line} servers={goes.length} inFile={cut !== undefined}>
                {line.field.money && <SecondStep line={line} second={second} pressed={pressed} error={secondError(line)}
                  onGive={(value) => setSecond((before) => ({ ...before, [line.field.money!]: value }))} />}
              </ChangeLine>
            ))}
          </ul>}
          {cut && !finishes && <InForce title={fill("Also comes into force")} fields={[...PAYMENT_FIELDS, ...CONTACT_FIELDS].filter((field) => !lines.some((line) => line.field === field))} server={cut} />}
          {!nothingLeft && <Note tone={asksTick ? "warn" : "plain"}>
            <p className="m-0">{fill("The site is away for under a minute on each server.")}</p>
            {inside.map(({ server, count }) => <p key={server.server} className="m-0 font-medium">{fill("Students inside a timed exam now on {server}: {n}.", { server: server.name, n: count! })}</p>)}
            {unknown.map(({ server }) => <p key={server.server} className="m-0 font-medium">{fill("Whether students are inside a timed exam now on {server} is not known.", { server: server.name })}</p>)}
            {!asksTick && <p className="m-0">{fill("No student is inside a timed exam now.")}</p>}
          </Note>}
          {asksTick && !nothingLeft && (
            <div className="flex flex-col gap-1.5">
              <Tick checked={agreed} onChange={(on) => setAccepted(on ? examsNow : null)}>{fill("I have read this. Change it now all the same.")}</Tick>
              {pressed && !agreed && <FormError message={fill("Tick this first, or wait until the exam is over.")} />}
            </div>
          )}
        </SheetBody>
        <SheetFooter>
          {refusal}
          <div className="flex items-start gap-2.5 text-meta leading-[1.6] text-t2">
            <Lock aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3 flex-none text-t3" />
            <div className="min-w-0">{fill("Asks for a fresh code from your authenticator app, and is recorded with your name.")}{finishes ? ` ${fill("Every Owner gets an email when a payment value was in that change, or when that is not known.")}` : lines.some((line) => line.field.key.startsWith("payment.")) && ` ${fill("Every Owner gets an email about a changed payment value.")}`}</div>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" size="large" disabled={!finishes && busy} onClick={() => (finishes ? close() : toEdit())}>{fill(finishes ? "Cancel" : "Back")}</Button>
            <Button type="submit" size="large" disabled={busy || reading || old || notKnown || (finishes && (moved || nothingLeft))}>{fill(finishes ? "Finish the change" : "Change it on the site")}</Button>
          </div>
        </SheetFooter>
      </form>,
    );
  }

  const group = (heading: string, list: SiteField[]) => (
    <section className="flex flex-col gap-4">
      <h3 className="m-0 text-[13.5px] font-semibold text-t1">{heading}</h3>
      {list.map((field) => (
        <EditField key={field.key} field={field} servers={targets} typed={draft[field.key]} pressed={pressed} error={fields[field.key] && (fields[field.key]!.join(" ") === ONE_LINE ? fill(ONE_LINE) : language === "ar" ? fill("The server did not accept the value.") : fields[field.key]!.join(" "))}
          onType={(value) => type(field.key, value)} onUndo={() => type(field.key, undefined)} />
      ))}
    </section>
  );
  return frame(
    <form onSubmit={next} noValidate className="flex min-h-0 flex-1 flex-col">
      <SheetBody>
        {notThere}
        {(moved || behind) && !came && <Note tone="warn">{fill(REFUSED.stale_version!)}</Note>}
        {readingLine}
        {!reading && refreshed === "failed" && <Note tone="warn">{fill("The servers could not be read again. You see the values of the last read.")}</Note>}
        {cut && <Note tone="warn">{fill("An earlier change on this server was cut off. You start from the values in its file. What you send goes to this server alone.")}</Note>}
        {(others.length > 0 || (!only && data.servers.length > 1)) && (
          <div role="group" aria-label={fill("Servers")} className="flex flex-col gap-2">
            {known.length > 0 && <span className="text-[12.5px] font-medium text-t2">{fill("Change it on")}</span>}
            {known.map((server) => (
              <Tick key={server.server} checked={!left.includes(server.server)} onChange={(on) => setLeft((before) => (on ? before.filter((id) => id !== server.server) : [...before, server.server]))}>{server.name}</Tick>
            ))}
            {others.map((server) => (
              <span key={server.server} className="text-[12.5px] leading-[1.6] text-t3">
                {fill(server.state === "known" ? server.unfinished_change !== true ? "{server}: it is not known yet how its last change ended, so it is left out, for 40 minutes at most. The new value may already be on its site." : "{server}: an earlier change there was cut off, so it is left out. Finish it or correct it on its own line." : server.state === "not_offered" ? "{server}: not on this server yet, so it is left out." : server.state === "unreachable" ? "{server}: it could not be read, so it is left out." : "{server}: not read yet, so it is left out.", { server: server.name })}{server.state === "unreachable" && failedReadOf(server) && ` ${fill(reasonOf(failedReadOf(server)!).text)}`}
              </span>
            ))}
          </div>
        )}
        {targets.length === 0 ? <Note>{fill("No server to change. Choose one, or close this and read the servers again.")}</Note> : (
          <>
            {data.can_edit.contact && group(fill("Contact details"), CONTACT_FIELDS)}
            {data.can_edit.payment && group(fill("Payment details · section"), PAYMENT_FIELDS)}
          </>
        )}
      </SheetBody>
      <SheetFooter>
        {refusedText || old ? refusal : <FormError message={pressed && problems.length > 0 ? fill("Some fields need a look before you go on.") : pressed && lines.length === 0 ? fill(cut ? "Nothing was changed. To bring these values into force as they are, close this and choose Finish the change." : "Nothing was changed.") : null} />}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" size="large" onClick={close}>{fill("Cancel")}</Button>
          <Button type="submit" size="large" disabled={reading || busy || old || targets.length === 0}>{fill("Continue · control")}</Button>
        </div>
      </SheetFooter>
    </form>,
  );
}
