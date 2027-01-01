import { type LibraryAction, type LibraryConnection, type LibraryJob, type LibraryServer, type LibraryStep, type LibraryStepName, type VideoLibrary, connectedAt } from "./videoApi";

/** What each request is called once it is made. */
export const ACTION_TEXT: Record<LibraryAction, string> = {
  setup: "Set up the library", rotate: "Make a new key", create: "Create the library", check: "Check the settings", apply: "Apply the settings", connect: "Connect the library",
};

export const STATE_TEXT: Record<LibraryJob["state"], string> = {
  queued: "Waiting · state", running: "Running · state", done: "Done · state", failed: "Failed", unknown: "Not sure",
};

/**
 * Why a job ended without doing what was asked (backend video/library_jobs.py, remote/vstream.py):
 * only what happened. What can be pressed next is NEXT_TEXT's, for the person who has that button.
 */
export const FAILURE_TEXT: Record<string, string> = {
  library_exists: "VStream already has a library with this client's name, so no second one was made.",
  library_of_another: "VStream has a library with this client's name, but it is linked to another client in the panel. No second one was made. Look at both clients before going on.",
  created_not_set_up: "The library was made and linked, but its player settings are not confirmed.",
  created_not_linked: "The library that was made belongs to another client in the panel. Look at both clients before going on.",
  test_not_sent: "The settings are in place, but the test message was not sent.",
  test_refused: "The settings are in place, but VStream refused the panel's account when asked for the test message. Connecting again cannot help until the account is fixed on the panel's server.",
  test_unsure: "The settings are in place. VStream's answer about the test message could not be read, so it may have been sent. Check it on the client's platform.",
  not_applied: "VStream answered, but some settings are still different: look at the list.",
  drm_changed: "The DRM settings changed at VStream without the panel asking. DRM costs money: check them in VStream.",
  not_configured: "The panel has no VStream account set up yet. Nothing was sent.",
  unauthorized: "VStream refused the panel's account. It has to be fixed on the panel's server.",
  not_found: "VStream does not know this library. Look for it in VStream.",
  rejected: "VStream refused the request.",
  too_soon: "VStream asked us to slow down.",
  network: "The panel could not reach VStream.",
  bad_response: "VStream's answer could not be read.",
  worker_error: "The work stopped because of an error in the panel.",
  worker_lost: "The work stopped before its end.",
  not_started: "It waited for an hour and never started.",
  switched_off: "Video libraries were switched off before it started. Nothing was sent.",
  requester_not_allowed: "The person who asked no longer has the permission. Nothing was sent.",
  client_archived: "The client was archived before it started. Nothing was sent.",
  client_changed: "The client's domain changed before it started. Nothing was sent.",
  link_changed: "The client's library changed before it started. Nothing was sent.",
  // the client's server (Platform's `video-install set`, v1.1): each says only what the script makes sure of. It looks at the site's health after it checked the request, so before that the panel can say that it changed nothing, not that the site works
  library_differs: "The server is set to another library, so the panel left it. The panel changed nothing on the client's site. Check first which library is this client's.",
  other_domain: "The client's sites do not belong to this server's domain. The panel changed nothing on the client's site. Check the client's domain in the panel.",
  new_secrets_needed: "The server still has values of the old library, and the panel did not have all the new ones. The panel changed nothing on the client's site. Tell a technical person.",
  wrong_client: "This server says that it belongs to another client. The panel changed nothing on the client's site. Check the server's client and address in the panel.",
  deploy_running: "A deploy is running on the server. The panel changed nothing on the client's site. Try again when it ends.",
  config: "The server is not ready for this: something it needs is missing, or cannot be read. The panel changed nothing on the client's site. Tell a technical person.",
  unfinished_deploy: "An earlier deploy on this server did not finish. The panel changed nothing on the client's site. Finish that deploy first.",
  not_healthy_before: "The client's site already had a problem, so the panel changed nothing on it. Look at the server's status first.",
  write_failed: "The server could not save the new values. The panel changed nothing on the client's site. Try again. If it happens again, tell a technical person.",
  rolled_back: "The site did not start well with the new values, so the server put the last working ones back, and the site runs with them. Try again. If it happens again, tell a technical person.",
  rollback_failed: "The new values did not work, and the server could not put the old ones back.",
  lost: "The server's answer was lost, so it is not known what the server has now. Check that the client's site opens. The panel then needs the library's key again, even if the server already has it.",
  // no session with the server, or nothing readable from it, before any value was sent
  unreachable: "The panel could not reach the client's server, or could not read its answer. The panel changed nothing on the client's site. Try again. If it happens again, tell a technical person.",
  // the pasted key (backend remote/video_setup_jobs.py): judged before any server is given it
  key_unreadable: "The panel could not open the pasted key, so no server got it. It has to be pasted again.",
  key_refused: "VStream says that this key does not open this library, so no server got it. It has to be a key of this library.",
  key_of_account: "This key opens more than this client's library, so no server got it. It has to be a key made for this library alone.",
};
/** What a code of the job as a whole means when one of the client's servers ended with it. */
const SERVER_FAILURE_TEXT: Record<string, string> = {
  client_changed: "This server was moved to another client meanwhile, so the panel stopped there. The panel changed nothing on the client's site. Check the client's servers in the panel, then try again.",
};
/** The one end that may leave the client's site down: said first, and as strongly as the panel can. */
export const SITE_MAY_BE_DOWN = "The client's site may be down. Call a technical person now.";
export const leavesSiteDown = (code: string) => code === "rollback_failed";
/** Asking again changes nothing until a person put something right. */
const FIX_FIRST = [
  "library_differs", "other_domain", "new_secrets_needed", "wrong_client", "config", "unfinished_deploy", "not_healthy_before", "rollback_failed",
  "library_of_another", "created_not_linked", "test_refused", "unauthorized", "not_configured",
];
/** Only "Apply settings" puts the settings right after such a connect, and only the setup asks for a test message. */
const CONNECT_AFTER = "Once the settings are right, press {button}: only that asks for a test message.";
/**
 * What to press after such a failure: told only to a person who has the button. `{button}` is the name of the setup's
 * button at that moment.
 */
const NEXT_TEXT: Record<string, string> = {
  created_not_set_up: "Press Apply settings.",
  test_not_sent: "Press {button}.",
  test_unsure: "If it is not there, press {button}.",
  not_applied: "Press Apply settings.",
  too_soon: "Try again in a few minutes.",
  worker_lost: "Press Check settings to try again.",
  not_started: "Try again.",
  client_changed: "Ask again.",
  link_changed: "Ask again.",
};
const OTHER_FAILURE = "It did not work.";
/** The panel's own worker stopped in the middle of a step: no answer was lost, but the step may be done. */
const STOPPED_UNSURE = "The work stopped before its end, so this may have been done. The panel looks first, before it repeats anything.";
/** The library may be there without the panel knowing it: a create looks for it by its name first. */
const UNSURE_CREATE = "The library may have been made.";
const UNSURE_CREATE_NEXT = "Press {button}: it finds a library that is already there and never makes a second one.";
const UNSURE_CHANGE = "The change may have been made.";
const UNSURE_CHANGE_NEXT = "Look in VStream first, or press Check settings.";

const TEST_NOT_SENT_EITHER = "The test message was not sent either.";
const TEST_UNSURE_EITHER = "The test message may have been sent: VStream's answer about it could not be read.";
/** Beside a connect that changed something else than it should: what became of its test message (alone, that is the failure `test_…`). */
function testText(job: LibraryJob): string[] {
  if (job.action !== "connect" || !["not_applied", "drm_changed"].includes(job.failure_code)) return [];
  return job.test_sent === false ? [TEST_NOT_SENT_EITHER] : job.test_sent === null ? [TEST_UNSURE_EITHER] : [];
}

/** What the newest job has to say, and what to press next; nothing while it runs or when it ended well. */
export function outcomeOf(job: LibraryJob): { said: string[]; next: string[] } {
  if (job.state === "unknown" && (job.action === "setup" || job.action === "rotate")) return { said: [unsureText(job.failure_code)], next: [] };
  if (job.state === "unknown") return job.action === "create" ? { said: [UNSURE_CREATE], next: [UNSURE_CREATE_NEXT] } : { said: [UNSURE_CHANGE], next: [UNSURE_CHANGE_NEXT] };
  if (job.state !== "failed") return { said: [], next: [] };
  const code = job.failure_code;
  // two of that name, or one to link: the card tells it beside the number
  const next = [...(NEXT_TEXT[code] ? [NEXT_TEXT[code]] : []), ...(code === "not_applied" && job.action === "connect" ? [CONNECT_AFTER] : [])];
  return { said: [FAILURE_TEXT[code] ?? OTHER_FAILURE, ...testText(job)], next };
}

/** In place of what to press, for a person who has no button. */
export const NO_BUTTON_TEXT = {
  archived: "The client is archived, so nothing more can be done here.",
  permission: "The next step is for someone who may manage clients' video.",
};

/** A request that was refused at once: nothing was queued. */
export const REFUSAL_TEXT: Record<string, string> = {
  no_domain: "Record the client's main domain first.",
  domain_not_apex: "The client's domain must be the main one, without www., api. or dashboard.",
  job_active: "A request about this library is already under way.",
  already_linked: "This client already has a library.",
  not_linked: "This client has no library.",
  library_taken: "This library is linked to another client.",
  stale_version: "Someone else changed this meanwhile. Look at it again, then try.",
  client_archived: "The client is archived. Nothing was sent.",
  owner_required: "Only an Owner may add the library's key. Nothing was sent.",
  invalid_library_key: "This does not look like a key from VStream. Nothing was sent.",
  worker_not_ready: "The panel cannot take a key yet. Nothing was sent. Try again in about a minute.",
  no_old_key: "There is no old key left to delete.",
};
/** The same for a pasted key, where the read after it may take the field away: what became of the key, whatever the page shows by then. */
export const KEY_NOT_SENT: Record<string, string> = {
  job_active: "The key was not sent on: a request about this library was already under way.",
  stale_version: "The key was not sent on: someone else changed this library meanwhile.",
  client_archived: "The key was not sent on: the client is archived.",
  not_linked: "The key was not sent on: this client has no library.",
};
export const KEY_UNSURE = "It is not known whether the key was sent: the answer was lost.";
/** Beside the field, and where there is none now: only the panel knows whether it still needs a key. */
export const KEY_AGAIN = "The field was emptied. Paste the key again.";
export const KEY_ASKED_AGAIN = "When the panel asks for the key, paste it again.";

/** The four steps: what each is called and what it does. */
export const STEP_TEXT: Record<LibraryStepName, [title: string, text: string]> = {
  create: ["Create the library", "The panel makes it at VStream with this client's name, protected and open only to the client's own sites."],
  settings: ["Write its settings", "The protection, the player and the watermark."],
  server: ["Connect the server", "The panel writes the library's values on the client's server by itself. The site's API then restarts, for about a minute."],
  test: ["Test message", "VStream sends its messages to the client's platform, and the panel asks for a test one."],
};
/** What a step waits for (never a failure): the badge, and what happens next. Nothing in the API starts a setup again by itself once the wait is over. */
export const WAITING_TEXT: Record<string, [badge: string, text: string]> = {
  not_deployed: ["Waiting for the first deploy", "The client's platform has to be deployed on the server first. After that, the setup still has to be finished: it does not go on by itself."],
  no_server: ["Waiting for the client's server", "The client has no server in service yet. Once there is one, the setup still has to be finished: it does not go on by itself."],
  no_domain: ["Waiting for the client's domain", "Record the client's main domain first."],
  // the first client of all meets this one: nobody's mistake, and nothing failed
  key_unproven: ["Waiting for a second library in VStream", "Nobody did anything wrong, and no server got the key. The panel has to see that the key opens this library alone, and there is no other library in the VStream account to try it on. Make one empty library in VStream, once, and do not give it a client's name. Then the key has to be pasted again."],
  server_scripts_too_old: ["Waiting for the server's update", "The files on the server are older than this step needs. A technical person updates them once. The panel changed nothing on the client's site."],
};
export const WAITS_OTHERWISE: [badge: string, text: string] = ["Waiting · state", "It waits for something outside this step."];
/** A lost answer: the setup looks for what was done before it does it again. */
const LOST_ANSWER = "The answer was lost, so this may have been done. The panel looks first, before it repeats anything.";
/** Of a step, or a job, whose end nobody knows. */
export const unsureText = (code: string): string => (code === "lost" ? FAILURE_TEXT.lost! : ["worker_lost", "worker_error"].includes(code) ? STOPPED_UNSURE : LOST_ANSWER);
export const NEEDS_TEXT: Record<string, string> = { library_key: "The setup waits for the library's own key." };
/** In place of the key's field, for somebody who may do the rest. */
export const OWNER_ADDS_KEY = "An Owner adds the library's key here.";
/** A pasted key waits sealed for ten minutes at most, so that a job which ended later and asks for one may have lost it. `key_expired` says it where the API has it. */
const LATE_KEY = "This request took more than ten minutes, and a pasted key is kept for ten at most. If one was pasted, the panel erased it, and no server got it.";
const KEY_EXPIRED = "The pasted key waited for more than ten minutes, so the panel erased it, and no server got it. It has to be pasted again.";
const KEY_TIME_MS = 10 * 60_000;
export const lateKeyText = (job: LibraryJob): string | null => {
  if (job.needs !== "library_key") return null;
  if (job.key_expired !== undefined) return job.key_expired ? KEY_EXPIRED : null;
  return job.state === "done" && job.finished_at !== null && Date.parse(job.finished_at) - Date.parse(job.created_at) >= KEY_TIME_MS ? LATE_KEY : null;
};
export const NEEDS_OTHERWISE = "Something is not ready yet, so the panel cannot go on.";

export type ShownStep = Omit<LibraryStep, "state"> & { state: LibraryStep["state"] | "none" };

const waits = (code: string) => Object.hasOwn(WAITING_TEXT, code);
const isOver = (job: LibraryJob) => job.state !== "queued" && job.state !== "running";
/** A wait is never shown as a failure, whatever the state beside its code; one for its turn alone has not started, nor has one still in line when its job is over. */
const shownState = ({ state, failure_code }: LibraryStep | ShownStep, over: boolean): ShownStep["state"] =>
  (state === "failed" && waits(failure_code) ? "waiting" : (state === "waiting" && !failure_code) || (state === "queued" && over) ? "none" : state);

/** Each server in service, as the newest answer tells it. One whose values are older than the newest key's first arrival still has the key before it. */
const serversNow = (connection: LibraryConnection): LibraryServer[] => connection.servers.map((row) => {
  if (row.unsure) return { server: row.server, label: row.label, state: "unknown", failure_code: "lost", at: null };
  const has = row.current ?? (row.set_at !== null && (connection.key_set_at === null || Date.parse(row.set_at) >= Date.parse(connection.key_set_at)));
  return { server: row.server, label: row.label, state: has ? "done" : "waiting", failure_code: "", at: has ? row.set_at : null };
});
/** Whether every server holds the library's values now; null: an older API, which does not say. */
const allHold = (connection: VideoLibrary["connection"]): boolean | null => (connection === undefined ? null : connection !== null && serversNow(connection).every((row) => row.state === "done"));

/**
 * The four steps as the newest job tells them. A job without steps (an older API, or only a check) leaves what the rest
 * of the answer proves: a library that is linked, settings read as right, servers that hold the values, a test asked for.
 */
export function stepsOf(library: VideoLibrary): ShownStep[] {
  const { job, connection, library_id } = library;
  const names = Object.keys(STEP_TEXT) as LibraryStepName[];
  const hold = allHold(connection);
  const servers = connection ? serversNow(connection) : [];
  const unsure = servers.some((row) => row.state === "unknown");
  if (job?.steps) return names.map((name): ShownStep => job.steps!.find((step) => step.name === name) ?? { name, state: "none", failure_code: "", at: null })
    // a library linked by hand after a failed create is there, whatever the old job says
    .map((step): ShownStep => (step.name === "create" && library_id !== null && (step.state === "failed" || step.state === "unknown") ? { ...step, state: "done", failure_code: "", at: null }
      // since that job the client got another server
      : step.name === "server" && step.state === "done" && hold === false && !unsure ? { ...step, state: "none", at: null, servers }
      // nobody knows what a server has, whatever this job found
      : step.name === "server" && unsure && isOver(job) && ["done", "none"].includes(shownState(step, true)) ? { ...step, state: "unknown", failure_code: "lost", at: null, servers }
      : { ...step, state: shownState(step, isOver(job)), servers: step.servers?.map((row) => (row.state === "failed" && waits(row.failure_code) ? { ...row, state: "waiting" } : row)) }));
  const connected = connectedAt(library);
  const read = job && library_id && job.library_id === library_id ? job.settings : [];
  const done: Record<LibraryStepName, [boolean, string | null]> = {
    create: [library_id !== null, null],
    settings: [connected !== null || (protectionOf(job, library_id) === "right" && read.every((row) => row.state === "same")), null],
    server: [hold ?? connected !== null, connection?.key_set_at ?? null],
    test: [connected !== null, connected],
  };
  return names.map((name) => (name === "server" && unsure ? { name, state: "unknown", failure_code: "lost", at: null, servers } : { name, state: done[name][0] ? "done" : "none", failure_code: "", at: done[name][0] ? done[name][1] : null, ...(name === "server" && connection && { servers }) }));
}

/** What went wrong in a step, in words. */
export const failureText = (code: string, atServer = false): string => (atServer ? SERVER_FAILURE_TEXT[code] : undefined) ?? FAILURE_TEXT[code] ?? OTHER_FAILURE;
/** A code without words here: shown as it is beside "It did not work.", to be told to a technician. */
export const unknownFailure = (code: string): string => (Object.hasOwn(FAILURE_TEXT, code) ? "" : code);

/** Every reason that stopped the setup, the servers' own included. */
const stoppedBy = (steps: ShownStep[], job: LibraryJob | null): string[] => [
  ...steps.flatMap((step) => [step, ...(step.servers ?? [])]).filter((one) => one.state === "failed").map((one) => one.failure_code), ...(job?.state === "failed" ? [job.failure_code] : []),
];
/** Whether a person has to put something right before asking again can help. */
export const fixFirst = (steps: ShownStep[], job: LibraryJob | null): boolean => stoppedBy(steps, job).some((code) => FIX_FIRST.includes(code));

/** The setup waits for a deploy or a server: asking again helps only after it. The page does not know when that is, so the button stays, as the quiet one. */
export const waitsOutside = (steps: ShownStep[]): boolean => steps.some((step) => step.state === "waiting" && ["not_deployed", "no_server"].includes(step.failure_code));

/** What the page's main button asks for. A new key that no server has yet is asked for again as such: a plain setup would find the old one in place and call it done. */
export const nextAction = (steps: ShownStep[], job: LibraryJob | null): "setup" | "rotate" => {
  const server = steps.find((step) => step.name === "server");
  return job?.action === "rotate" && job.steps && server?.state !== "done" && !job.steps.some((step) => step.servers?.some((row) => row.state === "done")) ? "rotate" : "setup";
};

/** A server whose site may be down, or that nobody knows the end of: the job touched no server after it. */
const endangers = (row: { state: string; failure_code: string }) => leavesSiteDown(row.failure_code) || (row.state === "unknown" && row.failure_code === "lost");
export const stoppedAtOne = (rows: LibraryServer[]): boolean => rows.some(endangers);
/** A site may be down: first a person looks at it, and only then is a key asked for. */
export const siteAtRisk = (steps: ShownStep[]): boolean => steps.some((step) => [step, ...(step.servers ?? [])].some((one) => leavesSiteDown(one.failure_code)));

/** Whether the last change of the servers ended clearly; else nobody knows which key one of them has. */
export const keyIsKnown = (step: ShownStep): boolean =>
  ![step, ...(step.servers ?? [])].some((one) => one.state === "unknown" || (one.state === "failed" && ["rollback_failed", "worker_error"].includes(one.failure_code)));

export const SETTING_TEXT: Record<string, string> = {
  require_signed_urls: "Signed links only",
  allowed_domains_enabled: "Only the client's sites",
  allowed_domains: "The sites · state",
  drm_policy: "DRM type",
  basic_drm_enabled: "Basic DRM",
  player_settings_source: "Source of the player settings",
  player_settings: "Player options",
  watermark_enabled: "Watermark on the video",
  watermark_settings: "Look of the watermark",
  webhook_url: "Address that gets the messages",
  webhook_enabled: "Messages to the platform",
  webhook_events: "Kinds of messages",
};

/** The player's options, as backend video/library_jobs.py sends them (`player`). One that is not here shows its own name. */
export const OPTION_TEXT: Record<string, string> = {
  primary_color: "Colour of the buttons", controls: "Buttons on the bar", preset: "Player style", logo_enabled: "Logo", logo_position: "Place of the logo",
  timeline: "Timeline", skipButtons: "Skip buttons", speedControl: "Speed · control", qualitySelector: "Quality · control", airplay: "AirPlay", fullscreen: "Full screen",
  volumeControl: "Volume · control", repeat: "Repeat · control", notes: "Notes · control", transcripts: "Transcript", transcriptDownload: "Download the transcript",
  transcriptCopy: "Copy the transcript", subtitles: "Subtitles", subtitleCustomization: "Look of the subtitles", watermark: "Watermark", panZoom: "Zoom and move",
  quizOnTop: "Questions over the video", progressTracking: "Follow the student's progress", resumePlayback: "Go on from where it stopped", shortcuts: "Keyboard shortcuts",
  featuresModal: "Features window", contextMenuBlock: "Block the right-click menu", tokenRefresh: "Renew the viewing link", download: "Download the video",
  screenshot: "Take a picture", screenshotEditor: "Edit the picture", pip: "Picture in picture",
  opacity: "Opacity", font_size: "Letter size", color: "Colour of the watermark", move_interval_seconds: "Moves every (seconds)", show_ip: "Student's IP address",
  show_session_code: "Session code",
};
export const CONTROL_TEXT: Record<string, string> = {
  play: "Play · control", volume: "Volume · control", fullscreen: "Full screen", speed: "Speed · control", captions: "Subtitles", quality: "Quality · control", seek: "Timeline",
  airplay: "AirPlay", pip: "Picture in picture",
};

/** What the panel knows of a linked library's protection. */
export const PROTECTION_TEXT = {
  right: "VStream showed it protected and open only to the client's own sites.",
  wrong: "VStream showed different protection settings: look at the list below.",
  unchecked: "Its settings were not checked yet, so the panel does not say that it is protected.",
};
export const PROTECTION_NEXT = "Check settings reads them from VStream.";
const PROTECTION = ["require_signed_urls", "allowed_domains_enabled", "allowed_domains"];

/** Told only from what the newest job read of the library that is linked now. */
export function protectionOf(job: LibraryJob | null, libraryId: string | null): keyof typeof PROTECTION_TEXT {
  const read = job && job.library_id === libraryId ? job.settings.filter((row) => PROTECTION.includes(row.name)) : [];
  if (read.some((row) => row.state === "differs")) return "wrong";
  return read.length === PROTECTION.length && read.every((row) => row.state === "same") ? "right" : "unchecked";
}

export const ALL_TEXTS = [ACTION_TEXT, STATE_TEXT, FAILURE_TEXT, SERVER_FAILURE_TEXT, REFUSAL_TEXT, KEY_NOT_SENT, SETTING_TEXT, OPTION_TEXT, CONTROL_TEXT, PROTECTION_TEXT, NEXT_TEXT, NO_BUTTON_TEXT, NEEDS_TEXT].flatMap((texts) => Object.values(texts))
  .concat(KEY_UNSURE, KEY_AGAIN, KEY_ASKED_AGAIN, ...Object.values(STEP_TEXT), ...Object.values(WAITING_TEXT), WAITS_OTHERWISE, LOST_ANSWER, STOPPED_UNSURE, LATE_KEY, KEY_EXPIRED, SITE_MAY_BE_DOWN, NEEDS_OTHERWISE, OWNER_ADDS_KEY, OTHER_FAILURE, TEST_NOT_SENT_EITHER, TEST_UNSURE_EITHER, CONNECT_AFTER, UNSURE_CREATE, UNSURE_CREATE_NEXT, UNSURE_CHANGE, UNSURE_CHANGE_NEXT, PROTECTION_NEXT);

/** The main domain, as the API takes it: recorded, and without www., api. or dashboard. */
export const domainProblem = (domain: string): string | null =>
  !domain ? "no_domain" : /^(www|api|dashboard)\./.test(domain) ? "domain_not_apex" : null;

export interface DifferentOption { name: string; wanted: unknown; found: unknown }
/** The options of an object setting that differ from the ones wanted, each with both values. */
export function differingOptions(wanted: unknown, found: unknown, at = ""): DifferentOption[] {
  if (wanted !== null && typeof wanted === "object" && !Array.isArray(wanted)) {
    const holds = found !== null && typeof found === "object" && !Array.isArray(found) ? found as Record<string, unknown> : null;
    return Object.entries(wanted).flatMap(([name, value]) => differingOptions(value, holds?.[name], name));
  }
  return comparable(wanted) === comparable(found) ? [] : [{ name: at, wanted, found }];
}
const comparable = (value: unknown): string => JSON.stringify(Array.isArray(value) ? value.map((item) => String(item).toLowerCase()).sort() : typeof value === "string" ? value.toLowerCase() : value ?? null);
