import type { SiteChange, SiteContact, SiteJob, SitePayment, SiteServer } from "./siteSettingsApi";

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
  /** Students send money to it: a change is typed a second time. */
  money?: "instapay" | "wallet";
  /** For `money`: what the person ticks to empty it. */
  emptying?: string;
}

export const CONTACT_FIELDS: SiteField[] = [
  { key: "contact.phone", label: "Phone", mono: true },
  { key: "contact.whatsapp", label: "WhatsApp", help: "The international form, with + and the country code.", mono: true },
  { key: "contact.email", label: "Email", mono: true },
  { key: "contact.address", label: "Address" },
  { key: "contact.address_en", label: "Address in English", ltr: true },
];
export const PAYMENT_FIELDS: SiteField[] = [
  { key: "payment.instapay", label: "InstaPay", mono: true, money: "instapay", emptying: "Yes, students will see no InstaPay number." },
  { key: "payment.wallet", label: "Mobile wallet", mono: true, money: "wallet", emptying: "Yes, students will see no wallet number." },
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
const plain = (key: FieldKey, value: string | null | undefined) => (blockOf(key) === "payment" && value === null ? "" : value);
export const sameValue = (key: FieldKey, a: string | null | undefined, b: string | null | undefined) => plain(key, a) === plain(key, b);

/** Marks that a paste may bring along and nobody can see: writing direction, zero width, byte order. */
const HIDDEN = /[\u200b\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g;
export const clean = (value: string) => value.replace(HIDDEN, "").replace(/\r\n?/g, "\n").trim();

/** What the contract does not accept in this field (CLIENT_CONFIG_CONTRACT.md, "Fields"). An empty field is always good. */
export function problemOf(key: FieldKey, raw: string): string | undefined {
  const value = clean(raw);
  if (!value) return undefined;
  const length = [...value].length;
  switch (key) {
    case "contact.phone":
      if (!/^\+?[0-9 ]+$/.test(value)) return "Digits 0 to 9 and spaces only, with + at the start if there is one.";
      return length < 8 || length > 24 ? "8 to 24 characters." : undefined;
    case "contact.whatsapp":
      return /^\+[0-9 ]*[0-9][0-9 ]*$/.test(value) ? undefined : "Start with + and the country code, then digits 0 to 9 and spaces only.";
    case "contact.email":
      return /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(value) ? undefined : "A full address, such as name@example.com.";
    case "contact.address":
    case "contact.address_en":
      if (/[<>\n]/.test(value)) return "One line, without < or >.";
      return length > 200 ? "Up to 200 characters." : undefined;
    case "payment.instructions":
      return length > 1000 ? "Up to 1000 characters." : undefined;
    default:
      if (value.includes("\n")) return "One line only.";
      return length > 200 ? "Up to 200 characters." : undefined;
  }
}

/**
 * A number stands in the order it was typed. Without this a browser swaps the groups of a number in Arabic digits
 * (first group last), and the person compares another number than the one that is sent.
 */
export const inOrder = (value: string): { direction: "ltr"; unicodeBidi: "isolate-override" } | undefined =>
  /^[0-9٠-٩+ ]+$/.test(clean(value)) ? { direction: "ltr", unicodeBidi: "isolate-override" } : undefined;

/**
 * What to look at again in a number that students send money to. Only a hint, it never stops anyone: the contract takes
 * free text and other countries. The second typing catches a slip; this catches a number that was wrong on the paper.
 */
export function hintsOf(key: FieldKey, raw: string | null | undefined): string[] {
  const value = clean(raw ?? "");
  if (key !== "payment.wallet" && key !== "payment.instapay") return [];
  const digits = value.replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 0x660));
  const hints: string[] = [];
  if (/^\+?[0-9 ]*[0-9][0-9 ]*$/.test(digits) && !/^(?:0|\+20|0020)1[0125][0-9]{8}$/.test(digits.replace(/ /g, ""))) hints.push("This does not look like an Egyptian mobile number. Check it before you go on.");
  if (digits !== value) hints.push("Write it in 0-9 digits, so that students can copy it.");
  return hints;
}

export interface Line { field: SiteField; value: string; /** The old values, each with the servers that have it. */ from: { value: string | null | undefined; servers: SiteServer[] }[] }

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
    const value = clean(raw);
    if (servers.every((server) => sameValue(field.key, valueOf(server, field.key), value))) return [];
    return [{ field, value, from: valuesOn(servers, field.key) }];
  });
}

/** What the person did in the confirm step: the second typing of a number, or the tick that empties it. */
export type Second = Partial<Record<"instapay" | "wallet", string | true>>;
/** Whether the second step agrees with the first, letter by letter. */
export const secondAgrees = (line: Line, second: Second) => {
  const { money } = line.field;
  if (!money) return true;
  const given = second[money];
  return line.value === "" ? given === true : typeof given === "string" && clean(given) === line.value;
};

/** The request: the changed keys and nothing else, so each server keeps its own value of every other field, null included. */
export function changeOf(lines: Line[], servers: SiteServer[], version: number, second: Second, acceptOpenExams: boolean): SiteChange {
  const change: SiteChange = { version, servers: servers.map((server) => server.server), contact: {}, payment: {}, confirm_payment: {}, accept_open_exams: acceptOpenExams };
  for (const { field, value } of lines) {
    const [block, name] = field.key.split(".") as [Block, string];
    (change[block] as Record<string, string>)[name] = value;
    if (field.money) {
      const given = second[field.money];
      change.confirm_payment[field.money] = typeof given === "string" ? clean(given) : "";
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
  site: "unchanged" | "old" | "down" | "unknown";
  text: string;
  /** What "Try again" opens: the fields, the confirm step, or nothing (there is no point in asking again). */
  again: "edit" | "confirm" | null;
}
const REASONS: Record<string, ReasonText> = {
  changed_meanwhile: { site: "unchanged", again: "edit", text: "Somebody changed this value on the server since it was read. The new value is shown now: look, then save again." },
  open_timed_exams: { site: "unchanged", again: "confirm", text: "Students came into a timed exam, so the change stopped." },
  bad_value: { site: "unchanged", again: "edit", text: "The server did not accept the value." },
  contact_unsupported: { site: "unchanged", again: "edit", text: "The release on this server does not know contact details yet. Its payment numbers can be changed." },
  not_offered: { site: "unchanged", again: null, text: "This server's scripts are older. They are refreshed once, after a release that has this function." },
  deploy_running: { site: "unchanged", again: "confirm", text: "A deployment is running on this server. Wait until it ends." },
  unfinished_deploy: { site: "unchanged", again: null, text: "The last deployment on this server did not finish. It has to be settled first." },
  not_healthy_before: { site: "unchanged", again: "confirm", text: "The site was not healthy before the change, so nothing was touched." },
  unreachable: { site: "unchanged", again: "confirm", text: "No connection to the server. Nothing was sent." },
  rolled_back: { site: "old", again: "confirm", text: "The site did not start with the new values." },
  rollback_failed: { site: "down", again: null, text: "The site did not start with the new values, and the old ones did not come back either. The site may be down." },
  no_answer: { site: "unknown", again: null, text: "The connection broke during the change, so it is not known whether it is there. The panel reads the server again by itself." },
};
export const SITE_TEXT: Record<ReasonText["site"], string | null> = {
  unchanged: "This server keeps its old values.",
  old: "The old values are back on the site.",
  down: "Call whoever looks after the servers now, and open the site to check it.",
  unknown: null,
};
export function reasonOf(job: SiteJob): ReasonText {
  if (job.action === "show") return { site: "unchanged", again: null, text: job.reason === "not_offered" ? REASONS.not_offered!.text : "The server could not be read." };
  if (job.reason && Object.hasOwn(REASONS, job.reason)) return REASONS[job.reason]!;
  return job.state === "unclear" ? REASONS.no_answer! : { site: "unchanged", again: "confirm", text: "It stopped before the change." };
}

/** The refusals of this API that need words of their own; the others have the panel's. */
export const REFUSED: Record<string, string> = {
  nothing_changed: "Nothing was changed.",
  permission_denied: "You may not change this.",
  stale_version: "The values or the servers changed meanwhile. The new ones are shown now: look, then go on.",
  contact_unsupported: "The release on {server} does not know contact details yet. Nothing was sent.",
  not_offered: "The scripts on {server} are older. Nothing was sent.",
  deployment_in_progress: "A deployment is running on {server}. Wait until it ends. Nothing was sent.",
  settings_job_running: "Another change or read is running on {server}. Wait until it ends. Nothing was sent.",
  client_archived: "This client is archived. Nothing was sent.",
};
