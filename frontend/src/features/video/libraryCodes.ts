import type { LibraryAction, LibraryJob } from "./videoApi";

/** What each request is called once it is made. */
export const ACTION_TEXT: Record<LibraryAction, string> = {
  create: "Create the library", check: "Check the settings", apply: "Apply the settings", connect: "Connect the library",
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
};
/** Only "Apply settings" puts the settings right after such a connect, and only a connect asks for a test message. */
const CONNECT_AFTER = "Once the settings are right, press {button}: only that asks for a test message.";
/**
 * What to press after such a failure: told only to a person who has the button. `{button}` is the name of step 4's button
 * at that moment: "Connect", or "Connect again" once a connect went right.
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
const UNSURE_CREATE_NEXT = "Look in VStream first, then press Create library: it finds a library that is already there and never makes a second one.";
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

export const ALL_TEXTS = [ACTION_TEXT, STATE_TEXT, FAILURE_TEXT, REFUSAL_TEXT, SETTING_TEXT, OPTION_TEXT, CONTROL_TEXT, PROTECTION_TEXT, NEXT_TEXT, NO_BUTTON_TEXT].flatMap((texts) => Object.values(texts)).concat(OTHER_FAILURE, TEST_NOT_SENT_EITHER, TEST_UNSURE_EITHER, CONNECT_AFTER, UNSURE_CREATE, UNSURE_CREATE_NEXT, UNSURE_CHANGE, UNSURE_CHANGE_NEXT, PROTECTION_NEXT);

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
