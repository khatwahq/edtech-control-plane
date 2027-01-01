import { describeApiError } from "@/lib/api/errorMessages";
import { REFUSAL_TEXT, describeCodeIn } from "@/features/deployments/codes";
import type { Language } from "@/i18n/core";
import type { ApiError } from "@/lib/api/errors";

import type { FilledText } from "@/pages/designV2/useBoardText";

import { KEY_ERRORS, OTHER_ERRORS } from "./keyText";
import type { LastChange, ServerKeys } from "./serverKeysApi";

const own = (words: Record<string, string>, code: string | null | undefined) => (code && Object.hasOwn(words, code) ? words[code]! : null);

/** Why a change failed on the server (`last_change.reason`). */
export const REASONS: Record<string, string> = {
  last_key: "Nobody could sign in to this server any more. Put another key on first.",
  not_managed: "This key is there in a line that was not put there from the panel. Only a technical person can take it off, by hand on the server.",
  panel_key: "The server did not accept it: it is one of the panel's own keys.",
  too_many: "There are too many keys on this server. Take one off first.",
  bad_key: "The server did not accept this key.",
  busy: "Another change was at work on the server. Try once more.",
  unsafe_file: "The file with the keys on the server is not as it must be. A technical person has to look at it there.",
  not_offered: "The scripts on this server are too old for this. They have to be refreshed first.",
  unreachable: "There was no connection to the server. Nothing was changed.",
  config: "Something is not set up right, so nothing was changed. A technical person has to look.",
  internal: "Something went wrong on the way. Nothing was changed.",
  not_applied: "The answer was lost. The server was read again since, and nothing was changed.",
};
/** After a removal that ended with not_managed: the line written by hand stays. */
export const STILL_OPENS = "The key still opens this server.";
/** No fault: a later change of the same key took the place of this one. */
export const REPLACED = "A later change of the same key took its place. Nothing went wrong.";
/** A reason the panel does not know: it does not say that nothing was changed. */
export const REASON_UNKNOWN = "The change did not go through. Read the server again to see what is on it now.";
export const reasonText = (code: string | null) => own(REASONS, code) ?? REASON_UNKNOWN;

/** Why the panel did not take the request: nothing was started. */
export const REFUSED: Record<string, string> = {
  permission_denied: "Your role may not change who can log in to the servers.",
  step_up_required: OTHER_ERRORS.step_up_required!,
  client_archived: "This client is archived, so nothing was changed.",
  server_state: "The panel has no way in to this server now, so nothing was changed.",
  not_listed: "This person is not on the list any more.",
  not_found: "This person is not on the list any more.",
  bad_fingerprint: "The server does not know a key by this fingerprint. Nothing was asked for.",
};
/** server_state for an adding: also a server without a client. */
export const NO_ADDING = "No key can be added here now: this server has no client, or the panel has no way in to it. Nothing was changed.";
export const REFUSED_UNKNOWN = "That did not work. Read the server again, then try once more.";
const KEY_REFUSED: Record<string, string> = { ...KEY_ERRORS, already_listed: "This key is already on the list: choose its person there." };

/** What is wrong with the pasted key itself; it stands under the key. */
export const keyRefusal = (error: unknown) => own(KEY_REFUSED, (error as Partial<ApiError> | null)?.code);
/** Any refusal in the reader's language. The checks of the server itself are a deploy's, in its words; an unknown code gets a general sentence. */
export function refusalText(error: unknown, fill: FilledText, language: Language, adding = false): string {
  const { code } = error as Partial<ApiError>;
  if (code === "throttled") return describeApiError(error);
  if (adding && code === "server_state") return fill(NO_ADDING);
  const words = own(REFUSED, code) ?? keyRefusal(error);
  return !words && code && Object.hasOwn(REFUSAL_TEXT, code) ? describeCodeIn(code, language) : fill(words ?? REFUSED_UNKNOWN);
}

export const RSA_REFUSED = "Servers do not accept an RSA key. Ask for a new one of the kind ssh-ed25519.";

const isWorkingChange = (change: LastChange | null) => change?.state === "queued" || change?.state === "running";
export const isWorking = (data: ServerKeys) => data.job !== null || isWorkingChange(data.last_change) || data.people.some((person) => person.state === "adding" || person.state === "removing");
export const isReading = (data: ServerKeys) => data.job?.action === "show";
/** How the last change of a key ended is not known: this key is not added again before a read has settled it. */
export const isUnclear = (data: ServerKeys, fingerprint: string) => (data.last_change?.state === "unclear" && data.last_change.fingerprint === fingerprint)
  || data.people.some((person) => person.state === "unclear" && person.fingerprint === fingerprint);
const hasUnclear = (data: ServerKeys) => data.last_change?.state === "unclear" || data.people.some((person) => person.state === "unclear");

/** How often the card asks: often while a job works, calmly while the panel settles an unclear change, otherwise never. */
export const paceOf = (data: ServerKeys) => (isWorking(data) ? 3_000 : hasUnclear(data) ? 15_000 : 0);

/** Names in a sentence. In Arabic each name is kept apart, so that the list runs from right to left and a name that wraps does not mix with the next. */
export const namesIn = (names: string[], language: Language) => (language === "ar" ? `\u200f${names.map((name) => `\u2068${name}\u2069`).join("، ")}` : names.join(", "));

export const READ_FIRST = "Read the server first.";
export const KEY_UNCLEAR = "It is not known yet how the last change of this key ended. Read the server again first.";
/** Why this key cannot be added now; null when it can. Changes wait for each other on the server, so a running one blocks nothing. */
export const whyNotAdd = (data: ServerKeys, fingerprint?: string) => (data.state !== "known" ? READ_FIRST : fingerprint && isUnclear(data, fingerprint) ? KEY_UNCLEAR : null);
/**
 * Why nothing can be taken off now. Removing is always possible (owner's decision): also on a server that the last read
 * did not reach, and for a key whose last change is unclear. A second removal changes nothing, and the later change counts.
 */
export const whyNotRemove = (data: ServerKeys) => (data.state === "never_read" ? READ_FIRST : data.state === "not_offered" ? REASONS.not_offered! : null);

export const LOST = {
  reading: "No answer came back, so it is not known whether the change was asked for. The panel is being asked again.",
  failed: "No answer came back, so it is not known whether the change was asked for.",
  not_taken: "No answer came back at first. The request is not recorded, so you can send it again.",
  unsure: "No answer came back, so it is not known whether the change was asked for. The last change of this key has no sure end yet.",
  other: "No answer came back, and another change came in since. Look at how it stands now, then decide.",
  same_name: "No answer came back. A key under the same name was recorded since, but it is not certain that it is the one you sent. Compare its fingerprint with the person's own, then decide.",
} as const;
export type LostRead = keyof typeof LOST;
export const READ_LOST = "No answer came back, so it is not known whether the read was started.";

/** The window could not read for itself how it stands. */
export const NOT_READ = "The list could not be read now, so it is not known on which servers the key is.";
export const CARD_NOT_READ = "The card could not be read now, so this may have changed. You can still take the key off.";
export const CARD_NOT_READ_ADD = "The card could not be read now, so no key can be added.";
/** Off the list is not off the servers. */
export const OFF_BUT_ON = "{name} is off the list, but the key is still on: {servers}.";
export const OFF_UNSURE = "No answer came back. {name} is off the list, but the key is still on: {servers}. It is not known whether taking it off has started. You can send it again, a second time changes nothing.";

/** Of a server that is archived: the panel does not connect to it. */
export const NO_WAY_IN = "archived: the panel cannot take it off there";
export const ARCHIVED_ONLY = "The panel cannot take it off an archived server: {servers}.";
export const ARCHIVED_WAY = "If the machine of an archived server still runs, restore the server in the panel and remove the key again, or delete its line on the machine.";

export const CODE_AND_MAIL = "It asks for a code from your authenticator, and every Owner gets a mail.";
/** Adding one also raises the alert server.access_added. */
export const CODE_MAIL_AND_ALERT = "It asks for a code from your authenticator. Every Owner gets a mail, and an alert stands on Today until an Owner marks it as seen.";
export const SESSION_STAYS = "Removing a key does not close a session that is open now.";
export const GIVES_SHELL = "A key opens a shell as the user deploy, for emergencies. Root still asks for deploy's own password.";
