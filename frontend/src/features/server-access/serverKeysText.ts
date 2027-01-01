import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { KEY_ERRORS, OTHER_ERRORS } from "./keyText";
import type { LastChange, ServerKeys } from "./serverKeysApi";

const own = (words: Record<string, string>, code: string | null | undefined) => (code && Object.hasOwn(words, code) ? words[code]! : null);

/** Why a change failed on the server (`last_change.reason`). */
export const REASONS: Record<string, string> = {
  last_key: "Nobody could sign in to this server any more. Put another key on first.",
  not_managed: "This key was not put there from the panel. Only a technical person can take it off, by hand on the server.",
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
/** A reason the panel does not know: it does not say that nothing was changed. */
export const REASON_UNKNOWN = "The change did not go through. Read the server again to see what is on it now.";
export const reasonText = (code: string | null) => own(REASONS, code) ?? REASON_UNKNOWN;

/** Why the panel did not take the request: nothing was started. */
export const REFUSED: Record<string, string> = {
  permission_denied: "Your role may not change who can log in to the servers.",
  step_up_required: OTHER_ERRORS.step_up_required!,
  client_archived: "This client is archived, so nothing was changed.",
  server_state: "The panel has no way in to this server now, so nothing was changed.",
  change_running: "Another change is at work on the server. Wait until it ends.",
  not_settled: "It is not known yet how the last change on the server ended. Read the server again first.",
  not_found: "This person is not on the list any more.",
};
export const REFUSED_UNKNOWN = "That did not work. Read the server again, then try once more.";
const KEY_REFUSED: Record<string, string> = { ...KEY_ERRORS, already_listed: "This key is already on the list: choose its person there." };

/** What is wrong with the pasted key itself; it stands under the key. */
export const keyRefusal = (error: unknown) => own(KEY_REFUSED, (error as Partial<ApiError> | null)?.code);
/** Any refusal in words (a key to fill); an unknown code gets a general sentence. */
export function refusalText(error: unknown): string {
  const { code } = error as Partial<ApiError>;
  return code === "throttled" ? describeApiError(error) : own(REFUSED, code) ?? keyRefusal(error) ?? REFUSED_UNKNOWN;
}

export const RSA_REFUSED = "Servers do not accept an RSA key. Ask for a new one of the kind ssh-ed25519.";

const isWorkingChange = (change: LastChange | null) => change?.state === "queued" || change?.state === "running";
export const isWorking = (data: ServerKeys) => data.job !== null || isWorkingChange(data.last_change) || data.people.some((person) => person.state === "adding" || person.state === "removing");
/** How a change ended is not known: nothing more is sent before a read has settled it. */
export const isUnsettled = (data: ServerKeys) => data.last_change?.state === "unclear" || data.people.some((person) => person.state === "unclear");

/** How often the card asks: often while a job works, calmly while the panel settles an unclear change, otherwise never. */
export const paceOf = (data: ServerKeys) => (isWorking(data) ? 3_000 : isUnsettled(data) ? 15_000 : 0);

export const WORKING = "The server is being read or changed now. Wait until it ends.";
export const READ_FIRST = "Read the server first.";
/** Why nothing can be changed now; null when it can. */
export const whyNot = (data: ServerKeys) => (isWorking(data) ? WORKING : isUnsettled(data) ? REFUSED.not_settled! : data.state !== "known" ? READ_FIRST : null);

export const LOST = {
  reading: "No answer came back, so it is not known whether the change was asked for. The panel is being asked again.",
  failed: "No answer came back, so it is not known whether the change was asked for.",
  not_taken: "No answer came back at first. The request is not recorded, so you can send it again.",
  other: "No answer came back, and another change came in since. Look at how it stands now, then decide.",
} as const;
export type LostRead = keyof typeof LOST;
export const READ_LOST = "No answer came back, so it is not known whether the read was started.";

export const CODE_AND_MAIL = "It asks for a code from your authenticator, and every Owner gets a mail.";
/** Adding one also raises the alert server.access_key_added. */
export const CODE_MAIL_AND_ALERT = "It asks for a code from your authenticator. Every Owner gets a mail, and an alert stands on Today until an Owner marks it as seen.";
export const SESSION_STAYS = "Removing a key does not close a session that is open now.";
export const GIVES_SHELL = "A key opens a shell as the user deploy, for emergencies. Root still asks for deploy's own password.";
