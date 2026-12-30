import { type LibraryAction, type LibraryJob, type LibraryStep, type LibraryStepName, type VideoLibrary, connectedAt } from "./videoApi";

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
  lost: "The server's answer was lost, so it is not known what the server has now. Try again: the panel asks the server first.",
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
};

/** The four steps: what each is called and what it does. */
export const STEP_TEXT: Record<LibraryStepName, [title: string, text: string]> = {
  create: ["Create the library", "The panel makes it at VStream with this client's name, protected and open only to the client's own sites."],
  settings: ["Write its settings", "The protection, the player and the watermark."],
  server: ["Connect the server", "The panel writes the library's values on the client's server by itself. The site's API then restarts, for about a minute."],
  test: ["Test message", "VStream sends its messages to the client's platform, and the panel asks for a test one."],
};
/** What a step waits for (never a failure): the badge, and what happens next. */
export const WAITING_TEXT: Record<string, [badge: string, text: string]> = {
  not_deployed: ["Waiting for the first deploy", "It goes on after the client's platform is deployed for the first time."],
  no_server: ["Waiting for the client's server", "The client has no server in service yet."],
  no_domain: ["Waiting for the client's domain", "Record the client's main domain first."],
  server_scripts_too_old: ["Waiting for the server's update", "The files on the server are older than this step needs. A technical person updates them once. The panel changed nothing on the client's site."],
};
export const WAITS_OTHERWISE: [badge: string, text: string] = ["Waiting · state", "It waits for something outside this step."];
/** A lost answer: the setup looks for what was done before it does it again. */
export const LOST_ANSWER = "The answer was lost, so this may have been done. The panel looks first, before it repeats anything.";
export const NEEDS_TEXT: Record<string, string> = { library_key: "The library's own key is not ready yet. The panel connects the server once it is." };
/** In place of the key's field, for somebody who may do the rest. */
export const OWNER_ADDS_KEY = "An Owner adds the library's key here.";
export const NEEDS_OTHERWISE = "Something is not ready yet, so the panel cannot go on.";

export type ShownStep = Omit<LibraryStep, "state"> & { state: LibraryStep["state"] | "none" };

const waits = (code: string) => Object.hasOwn(WAITING_TEXT, code);
/** A wait is never shown as a failure, whatever the state beside its code; one for its turn alone has not started. */
const shownState = ({ state, failure_code }: LibraryStep | ShownStep): ShownStep["state"] => (state === "failed" && waits(failure_code) ? "waiting" : state === "waiting" && !failure_code ? "none" : state);

/**
 * The four steps as the newest job tells them. A job without steps (an older API, or only a check) leaves what the rest
 * of the answer proves: a library that is linked, settings read as right, servers that hold the values, a test asked for.
 */
export function stepsOf(library: VideoLibrary): ShownStep[] {
  const { job, connection, library_id } = library;
  const names = Object.keys(STEP_TEXT) as LibraryStepName[];
  if (job?.steps) return names.map((name): ShownStep => job.steps!.find((step) => step.name === name) ?? { name, state: "none", failure_code: "", at: null })
    // a library linked by hand after a failed create is there, whatever the old job says
    .map((step): ShownStep => (step.name === "create" && library_id !== null && (step.state === "failed" || step.state === "unknown") ? { ...step, state: "done", failure_code: "", at: null }
      : { ...step, state: shownState(step), servers: step.servers?.map((row) => (row.state === "failed" && waits(row.failure_code) ? { ...row, state: "waiting" } : row)) }));
  const connected = connectedAt(library);
  const read = job && library_id && job.library_id === library_id ? job.settings : [];
  const done: Record<LibraryStepName, [boolean, string | null]> = {
    create: [library_id !== null, null],
    settings: [connected !== null || (protectionOf(job, library_id) === "right" && read.every((row) => row.state === "same")), null],
    server: [connected !== null || Boolean(connection?.key_set_at), connection?.key_set_at ?? null],
    test: [connected !== null, connected],
  };
  return names.map((name) => ({ name, state: done[name][0] ? "done" : "none", failure_code: "", at: done[name][1] }));
}

/** What went wrong in a step, in words. */
export const failureText = (code: string): string => FAILURE_TEXT[code] ?? OTHER_FAILURE;
/** A code without words here: shown as it is beside "It did not work.", to be told to a technician. */
export const unknownFailure = (code: string): string => (Object.hasOwn(FAILURE_TEXT, code) ? "" : code);

/** Every reason that stopped the setup, the servers' own included. */
const stoppedBy = (steps: ShownStep[], job: LibraryJob | null): string[] => [
  ...steps.flatMap((step) => [step, ...(step.servers ?? [])]).filter((one) => one.state === "failed").map((one) => one.failure_code), ...(job?.state === "failed" ? [job.failure_code] : []),
];
/** Whether a person has to put something right before asking again can help. */
export const fixFirst = (steps: ShownStep[], job: LibraryJob | null): boolean => stoppedBy(steps, job).some((code) => FIX_FIRST.includes(code));

/** Everything that is left waits for a deploy or a server: asking again can do nothing until then. */
export const onlyWaits = (steps: ShownStep[]): boolean => {
  const left = steps.filter((step) => step.state !== "done");
  return left.length > 0 && left.every((step) => step.state === "waiting" && ["not_deployed", "no_server"].includes(step.failure_code));
};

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

export const ALL_TEXTS = [ACTION_TEXT, STATE_TEXT, FAILURE_TEXT, REFUSAL_TEXT, SETTING_TEXT, OPTION_TEXT, CONTROL_TEXT, PROTECTION_TEXT, NEXT_TEXT, NO_BUTTON_TEXT, NEEDS_TEXT].flatMap((texts) => Object.values(texts))
  .concat(...Object.values(STEP_TEXT), ...Object.values(WAITING_TEXT), WAITS_OTHERWISE, LOST_ANSWER, SITE_MAY_BE_DOWN, NEEDS_OTHERWISE, OWNER_ADDS_KEY, OTHER_FAILURE, TEST_NOT_SENT_EITHER, TEST_UNSURE_EITHER, CONNECT_AFTER, UNSURE_CREATE, UNSURE_CREATE_NEXT, UNSURE_CHANGE, UNSURE_CHANGE_NEXT, PROTECTION_NEXT);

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
