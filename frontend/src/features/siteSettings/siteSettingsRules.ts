import type { SiteChange, SiteContact, SiteJob, SitePayment, SiteServer, SiteSettings } from "./siteSettingsApi";

type Block = "contact" | "payment";
export type FieldKey = `contact.${keyof SiteContact}` | `payment.${keyof SitePayment}`;
/** What the person typed, by field. A field that is not in it was not touched: it is never sent. */
export type Draft = Partial<Record<FieldKey, string>>;

export interface SiteField {
  key: FieldKey;
  label: string;
  help?: string;
  /** Numbers and addresses of the web: left to right, in the mono font. */
  mono?: boolean;
  /** Written left to right, in the text font. */
  ltr?: boolean;
  /** The server takes only 0-9 here: Arabic digits are turned into them in the field itself. */
  digits?: boolean;
  /** Students send money to it: a change is typed a second time. */
  money?: "instapay" | "wallet";
  /** For `money`: what the person ticks to empty it. */
  emptying?: string;
}

export const CONTACT_FIELDS: SiteField[] = [
  { key: "contact.phone", label: "Phone", mono: true, digits: true },
  { key: "contact.whatsapp", label: "WhatsApp", help: "The international form, with + and the country code.", mono: true, digits: true },
  { key: "contact.email", label: "Email", mono: true },
  { key: "contact.address", label: "Address" },
  { key: "contact.address_en", label: "Address in English", ltr: true },
];
export const PAYMENT_FIELDS: SiteField[] = [
  { key: "payment.instapay", label: "InstaPay", mono: true, digits: true, money: "instapay", emptying: "Yes, students will see no InstaPay number." },
  { key: "payment.wallet", label: "Mobile wallet", mono: true, digits: true, money: "wallet", emptying: "Yes, students will see no wallet number." },
  { key: "payment.instructions", label: "Payment instructions", help: "Shown beside the numbers, on the page of an order that is not paid yet." },
];
export const FIELDS = [...CONTACT_FIELDS, ...PAYMENT_FIELDS];
const blockOf = (key: FieldKey) => key.split(".")[0] as Block;

/** What the server has: text, "" (nothing is shown), null (not set there), undefined (not known, or not for this person). */
export function valueOf(server: SiteServer, key: FieldKey): string | null | undefined {
  const [block, name] = key.split(".") as [Block, string];
  return (server[block] as Record<string, string | null> | null)?.[name];
}

/** For payment, null and "" are the same: nothing is shown. For contact they are not. */
const plain = (key: FieldKey, value: string | null | undefined) => (blockOf(key) === "payment" && value === null ? "" : value?.trim()); // spaces around a value that somebody wrote by hand do not count
export const sameValue = (key: FieldKey, a: string | null | undefined, b: string | null | undefined) => plain(key, a) === plain(key, b);

/** What a paste may bring along and nobody can see (writing direction, zero width, byte order, blank letters): the API takes the same out (`clean` in site_changes.py). */
const HIDDEN = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}\u034f\u115f\u1160\u3164\uffa0]/gu;
/** The API says the same about such a value. */
export const ONE_LINE = "One line only: take out the line breaks and tabs.";
/** Line breaks and the tab. In a field of one line they are never dropped in silence: two numbers would become one. */
const BREAKS = "\t\n\v\f\r\x1c\x1d\x1e\x85\u2028\u2029";
const isBreak = (mark: string | undefined) => mark !== undefined && BREAKS.includes(mark);
/** The instructions have lines, and may hold the two joiners: these are part of how Arabic and emoji are written. */
function withoutMarks(value: string, key?: FieldKey): string {
  if (key === "payment.instructions") {
    return [...value.replace(/\r\n/g, "\n")].map((mark) => (mark === "\t" ? " " : isBreak(mark) ? "\n" : mark)).join("").replace(HIDDEN, (mark) => ("\n\u200c\u200d".includes(mark) ? mark : ""));
  }
  const kept = value.replace(HIDDEN, (mark) => (isBreak(mark) ? mark : ""));
  let [from, to] = [0, kept.length];
  while (from < to && isBreak(kept[from])) from += 1;
  while (to > from && isBreak(kept[to - 1])) to -= 1;
  return kept.slice(from, to).replace(/\p{Zs}/gu, " "); // a space that does not break looks like any other
}
export const clean = (value: string, key?: FieldKey) => withoutMarks(value, key).trim();
/** Whether a text has a line break or a tab inside, which a field of one line cannot take. */
export const hasBreaks = (value: string) => [...clean(value)].some(isBreak);
/** A value of several lines that somebody wrote into the file by hand, in a field of one: the browser would join its lines. */
export const onOneLine = (value: string) => [...value].map((mark) => (isBreak(mark) ? " " : mark)).join("");

/** ٠-٩ and ۰-۹ as 0-9, one for one; everything else stays as typed. */
export const latinDigits = (value: string) => value.replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf));

/** What a field makes of a typed or pasted text at once, so that the eye sees what is sent: no hidden marks, and 0-9 where the server takes only these. */
export const tidy = (field: SiteField, value: string) => { const text = withoutMarks(value, field.key); return field.digits ? latinDigits(text) : text; };

/** What the contract does not accept in this field (CLIENT_CONFIG_CONTRACT.md, "Fields"). An empty field is always good. */
export function problemOf(key: FieldKey, raw: string): string | undefined {
  const value = clean(raw, key);
  if (!value) return undefined;
  const length = [...value].length;
  if (key !== "payment.instructions" && hasBreaks(value)) return ONE_LINE;
  switch (key) {
    case "contact.phone":
      if (!/^\+?[0-9 ]+$/.test(value)) return "Digits 0 to 9 and spaces only, with + at the start if there is one.";
      return length < 8 || length > 24 ? "8 to 24 characters." : undefined;
    case "contact.whatsapp":
      return /^\+[1-9][0-9 ]{6,21}[0-9]$/.test(value) ? undefined : "Start with + and the country code, then digits 0 to 9 and spaces only.";
    case "contact.email":
      return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(value) ? undefined : "A full address, such as name@example.com.";
    case "contact.address":
    case "contact.address_en":
      if (/[<>]/.test(value)) return "One line, without < or >.";
      return length > 200 ? "Up to 200 characters." : undefined;
    case "payment.instructions":
      return length > 1000 ? "Up to 1000 characters." : undefined;
    default:
      if (/\p{Nd}/u.test(latinDigits(value).replace(/[0-9]/g, ""))) return "Use the digits 0 to 9.";
      return length > 200 ? "Up to 200 characters." : undefined;
  }
}

/**
 * A number stands in the order it was typed. Without this a browser swaps the groups of a number in Arabic digits
 * (first group last), and the person compares another number than the one that is sent.
 */
export const inOrder = (value: string): { direction: "ltr"; unicodeBidi: "isolate-override" } | undefined =>
  /^[0-9٠-٩۰-۹+ ]+$/.test(clean(value)) ? { direction: "ltr", unicodeBidi: "isolate-override" } : undefined;

export const DIGITS_HINT = "Students may see this number in reverse order. Save it again in 0-9 digits.";
export const hasArabicDigits = (field: SiteField, value: string | null | undefined) => Boolean(field.digits && value && /[٠-٩۰-۹]/.test(value));

/** What to look at again in a value that the contract takes. Only a hint, it never stops anyone. */
export function hintsOf(field: SiteField, raw: string | null | undefined): string[] {
  const value = clean(raw ?? "", field.key);
  if (field.key === "payment.instructions") return /[0-9٠-٩۰-۹][ \u00a0]+[0-9٠-٩۰-۹]/.test(value) ? ["Numbers with spaces can appear in reverse order in Arabic text. Write them without spaces."] : [];
  const digits = latinDigits(value);
  const hints: string[] = [];
  // the second typing catches a slip, this a number that was wrong on the paper; free text and other countries are allowed
  if (field.money && /^\+?[0-9 ]*[0-9][0-9 ]*$/.test(digits) && !/^(?:0|\+20|0020)1[0125][0-9]{8}$/.test(digits.replace(/ /g, ""))) hints.push("This does not look like an Egyptian mobile number. Check it before you go on.");
  if (hasArabicDigits(field, value)) hints.push(DIGITS_HINT);
  return hints;
}

export interface Line { field: SiteField; value: string; /** The old values that change, each with the servers that have it. A server that has the new one already is not in it. */ from: { value: string | null | undefined; servers: SiteServer[] }[] }

/** The different values of a field on these servers, in their order. */
export function valuesOn(servers: SiteServer[], key: FieldKey): Line["from"] {
  const groups: Line["from"] = [];
  for (const server of servers) {
    const value = valueOf(server, key);
    const group = groups.find((entry) => sameValue(key, entry.value, value));
    if (group) group.servers.push(server);
    else groups.push({ value, servers: [server] });
  }
  return groups;
}

/** What would really change: a field that was typed in, and whose value at least one of the servers does not have. */
export function linesOf(draft: Draft, servers: SiteServer[], allowed: Record<Block, boolean>): Line[] {
  return FIELDS.flatMap((field) => {
    const raw = draft[field.key];
    if (raw === undefined || !allowed[blockOf(field.key)]) return [];
    const value = clean(tidy(field, raw), field.key);
    const others = servers.filter((server) => !sameValue(field.key, valueOf(server, field.key), value));
    return others.length > 0 ? [{ field, value, from: valuesOn(others, field.key) }] : [];
  });
}
/** The servers on which the lines change something: only to these a request goes. */
export const serversOf = (lines: Line[], servers: SiteServer[]) => servers.filter((server) => lines.some((line) => line.from.some((group) => group.servers.includes(server))));

/**
 * Whether the page's `data` is older than an answer the sheet has in hand: the store hands it on a moment later, and a
 * read that had set out before may still land after it. `stood`: the page's data when the answer came.
 */
export function isOlder(data: SiteSettings, { stood, now }: { stood: SiteSettings; now: SiteSettings }): boolean {
  if (data === stood) return true;
  const find = (from: SiteSettings, id: string) => from.servers.find((server) => server.server === id);
  return now.servers.some((server) => {
    const page = find(data, server.server), old = find(stood, server.server);
    return page !== undefined && old !== undefined && (["last_change", "job"] as const).some((key) => server[key]?.id !== old[key]?.id && page[key]?.id === old[key]?.id);
  });
}

/** What a look at one server says after a press whose answer never came. */
export type Verdict = { is: "waits" } | { is: "there" } | { is: "missing"; fields: SiteField[] } | { is: "unknown" };
/**
 * A lost answer, and a change came in since. No job says whose it is, so it is never taken for the person's own: once it
 * has ended, the values of the server are compared with what was typed. `wanted` null: a cut-off change was to be
 * finished, which has no typed values. `before`: the id of the server's last change before the press.
 */
export function verdictOf(server: SiteServer, wanted: Line[] | null, before: string | undefined): Verdict {
  const change = server.last_change;
  if (isWorking(change) || isWorking(server.job) || change?.state === "unclear") return { is: "waits" };
  if (server.state !== "known") return { is: "unknown" };
  if (wanted === null) return server.unfinished_change === false ? { is: "there" } : { is: "missing", fields: [] };
  if (wanted.some((line) => valueOf(server, line.field.key) === undefined)) return { is: "unknown" };
  const missing = wanted.filter((line) => !sameValue(line.field.key, valueOf(server, line.field.key), line.value));
  if (missing.length > 0) return { is: "missing", fields: missing.map((line) => line.field) };
  // the values stand in the file: the site runs with them when nothing is cut off and the last change went well, or failed without taking the site down and was read since
  const settled = !change || change.id === before || change.state === "done" || (reasonOf(change).site !== "down" && server.read_at !== null && Date.parse(server.read_at) > Date.parse(change.at));
  return server.unfinished_change === false && settled ? { is: "there" } : { is: "unknown" };
}

/** What the person did in the confirm step: the second typing of a number, or the tick that empties it. */
export type Second = Partial<Record<"instapay" | "wallet", string | true>>;
const secondValue = ({ field }: Line, given: string) => clean(tidy(field, given), field.key);
/** Whether the second step agrees with the first, letter by letter. */
export const secondAgrees = (line: Line, second: Second) => {
  const { money } = line.field;
  if (!money) return true;
  const given = second[money];
  return line.value === "" ? given === true : typeof given === "string" && secondValue(line, given) === line.value;
};

/** The request: the changed keys and nothing else, so each server keeps its own value of every other field, null included. */
export function changeOf(lines: Line[], servers: SiteServer[], version: number, second: Second, acceptOpenExams: boolean): SiteChange {
  const change: SiteChange = { version, servers: servers.map((server) => server.server), contact: {}, payment: {}, confirm_payment: {}, accept_open_exams: acceptOpenExams };
  for (const line of lines) {
    const { field, value } = line;
    const [block, name] = field.key.split(".") as [Block, string];
    (change[block] as Record<string, string>)[name] = value;
    if (field.money) {
      const given = second[field.money];
      change.confirm_payment[field.money] = typeof given === "string" ? secondValue(line, given) : "";
    }
  }
  return change;
}

export const isWorking = (job: SiteJob | null) => job?.state === "queued" || job?.state === "running";

/**
 * How many students are inside a timed exam, as the person is told; null is "not known". A change that stopped because
 * students came in is not answered with the 0 that was read before it.
 */
export function openExams(server: SiteServer, readAgain: boolean): number | null {
  if (!readAgain) return null;
  if (server.open_timed_exams === 0 && server.job?.action === "set" && server.job.reason === "open_timed_exams") return null;
  return server.open_timed_exams;
}

interface ReasonText {
  /** What it means for the site. */
  site: "unchanged" | "untouched" | "old" | "down" | "unknown" | "read";
  text: string;
  /** What "Try again" opens: the fields, the confirm step, or nothing (there is no point in asking again). */
  again: "edit" | "confirm" | null;
}
const REASONS: Record<string, ReasonText> = {
  changed_meanwhile: { site: "unchanged", again: "edit", text: "Somebody changed a value on the server since it was read. The new one is shown now: look, then send it again." },
  open_timed_exams: { site: "unchanged", again: "confirm", text: "Students came into a timed exam, so the change stopped." },
  bad_value: { site: "unchanged", again: "edit", text: "The server did not accept the value." },
  unfinished_change: { site: "untouched", again: null, text: "An earlier change on this server was cut off, so this one stopped. Finish that one or correct it, on this server's own line." },
  config: { site: "unchanged", again: null, text: "The settings file on the server is broken, or its site does not answer. Somebody has to look at the server." },
  not_offered: { site: "unchanged", again: null, text: "This server runs an older release or older scripts. It needs a newer release, and its scripts refreshed once after it." },
  deploy_running: { site: "unchanged", again: "confirm", text: "A deployment or another change is at work on this server. Wait until it ends." },
  unfinished_deploy: { site: "unchanged", again: null, text: "The last deployment on this server did not finish. It has to be settled first." },
  not_healthy_before: { site: "unchanged", again: "confirm", text: "The site was not healthy before the change, so nothing was touched." },
  unreachable: { site: "unchanged", again: "confirm", text: "No connection to the server. Nothing was sent." },
  rolled_back: { site: "old", again: "confirm", text: "The site did not start with the new values." },
  rollback_failed: { site: "down", again: null, text: "The site did not start with the new values, and the old ones did not come back either. The site may be down." },
  no_answer: { site: "unknown", again: null, text: "No clear answer came back, so it is not known yet whether the change is there." },
  not_applied: { site: "unchanged", again: "confirm", text: "No clear answer came back at first. The server was read again since, and the change is not there." },
  not_allowed: { site: "unchanged", again: null, text: "The right to change this was taken away before the change ran. Nothing was sent." },
  write_failed: { site: "unchanged", again: "confirm", text: "The server could not write its settings file, perhaps because its disk is full." },
};
export const SITE_TEXT: Record<ReasonText["site"], string | null> = {
  unchanged: "This server keeps its old values.",
  untouched: "This change did not touch the server.",
  old: "The old values are back on the site.",
  down: "Call whoever looks after the servers now, and open the site to check it.",
  unknown: "The panel keeps checking by itself for some hours.",
  read: null,
};
/** Why a read failed. It changed nothing, so nothing is said about the site. The server's `state` is the same for all of these. */
const READ_FAILED: Record<string, string> = {
  not_offered: REASONS.not_offered!.text,
  config: REASONS.config!.text,
  deploy_running: "A deployment or a change is at work there. Read it again in a minute.",
  unreachable: "There was no connection to the server.",
  no_answer: "The server did not give a whole answer.",
};
export function reasonOf(job: SiteJob): ReasonText {
  if (job.action === "show") return { site: "read", again: null, text: job.reason && Object.hasOwn(READ_FAILED, job.reason) ? READ_FAILED[job.reason]! : "The server could not be read." };
  if (job.reason && Object.hasOwn(REASONS, job.reason)) return REASONS[job.reason]!;
  return job.state === "unclear" ? REASONS.no_answer! : { site: "unchanged", again: "confirm", text: "It stopped before the change." };
}

/** Whether the normal form may write to it. A cut-off change is finished or corrected first, alone; "not known" closes nothing. */
export const takesEdits = (server: SiteServer) => server.state === "known" && server.unfinished_change !== true && !mayStillRun(server, Date.now());

/** The read that failed last, when it is what ran last: then it says why the server's values are old. */
export const failedReadOf = (server: SiteServer) => (server.job?.action === "show" && server.job.state === "failed" ? server.job : null);

/** What a job says about the site. On a server with a cut-off change nobody can say that it "keeps its old values". */
export const siteOf = (job: SiteJob, server: SiteServer) => {
  const { site } = reasonOf(job);
  return site === "unchanged" && job.action === "set" && server.unfinished_change === true ? "untouched" : site;
};

/** Who may finish or correct a cut-off change: either block may be in it. */
export const WHO_FINISHES = "Only a person who may change both the contact details and the payment numbers can finish it or correct it.";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
/** The panel reads the server of an unclear change again at once, then every ten minutes for six hours (READ_AGAIN_FOR in site_changes.py). */
export const stillChecks = (change: SiteJob | null, now: number) => change?.state === "unclear" && now - Date.parse(change.at) < 6 * HOUR;
/**
 * Whether an unclear change may still be at work on the server, which takes no other change until then (`_may_still_run` in
 * site_changes.py: half an hour, and the next read after it). One that a later read found cut off has ended.
 */
export function mayStillRun(server: SiteServer, now: number): boolean {
  const change = server.last_change;
  if (change?.state !== "unclear" || now - Date.parse(change.at) >= 40 * MINUTE) return false;
  return !(server.unfinished_change === true && server.state === "known" && server.read_at !== null && Date.parse(server.read_at) > Date.parse(change.at) + MINUTE);
}
export const STILL_AT_IT = "The server may still be at it, and the new value may already be on the site. The panel finds out by itself, in 40 minutes at most if it can reach the server. Until then this server takes no other change.";
export const STOPPED_CHECKING = "The panel does not check by itself any more. Read the server again.";
/** How often the page asks: while a job works often, while an unclear change waits for the panel's next read calmly, otherwise never. */
export const paceOf = (servers: SiteServer[], now: number) =>
  servers.some((server) => isWorking(server.job) || isWorking(server.last_change)) ? 5_000 : servers.some((server) => stillChecks(server.last_change, now)) ? 60_000 : 0;
/**
 * Whether a failed way back speaks of the past: only once it is over an hour old. A read never ends the alarm: the API
 * reads the server by itself right after it, and a read of the file says nothing about whether the site is up.
 */
export const isPastAlarm = (change: SiteJob, now: number) => reasonOf(change).site === "down"
  && now - Date.parse(change.at) > HOUR;

/** The refusals of this API that need words of their own; the others have the panel's. */
export const REFUSED: Record<string, string> = {
  servers: "One of these servers is no longer this client's. Nothing was sent. The list is a new one now: look, then go on.",
  never_read: "{server} was never read, so nothing was sent. Read it first: what you typed stays here.",
  nothing_changed: "Nothing was changed.",
  permission_denied: "You may not change this.",
  stale_version: "The values or the servers changed meanwhile. The new ones are shown now: look, then go on.",
  unfinished_change: "An earlier change on {server} was cut off. Nothing was sent. Finish it or correct it on its own line first.",
  not_offered: "{server} runs an older release or older scripts. Nothing was sent.",
  deployment_in_progress: "A deployment is running on {server}. Wait until it ends. Nothing was sent.",
  settings_job_running: "{server} takes no change now: another one is under way, or it is not known yet how the last one ended. The server may still be at it, and the new value may already be on the site. The panel finds out by itself, in 40 minutes at most if it can reach the server. Nothing was sent.",
  client_archived: "This client is archived. Nothing was sent.",
};
