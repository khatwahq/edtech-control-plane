import type { LibraryAction, LibraryJob } from "./videoApi";

/** What each request is called once it is made. */
export const ACTION_TEXT: Record<LibraryAction, string> = {
  create: "Create the library", check: "Check the settings", apply: "Apply the settings", connect: "Connect the library",
};

export const STATE_TEXT: Record<LibraryJob["state"], string> = {
  queued: "Waiting · state", running: "Running · state", done: "Done · state", failed: "Failed", unknown: "Not sure",
};

/** Why a job ended without doing what was asked (backend video/library_jobs.py, remote/vstream.py). */
export const FAILURE_TEXT: Record<string, string> = {
  library_exists: "VStream already has a library with this client's name, so no second one was made.",
  created_not_set_up: "The library was made and linked, but its player settings are not confirmed. Press Apply settings.",
  created_not_linked: "The library that was made belongs to another client in the panel. Look at both clients before going on.",
  test_not_sent: "The settings are in place, but the test message was not sent. Press Connect again.",
  not_applied: "VStream answered, but some settings are still different. Look at the list, then press Apply settings again.",
  drm_changed: "The DRM settings changed at VStream without the panel asking. DRM costs money: check them in VStream.",
  not_configured: "The panel has no VStream account set up yet. Nothing was sent.",
  unauthorized: "VStream refused the panel's account. It has to be fixed on the panel's server.",
  not_found: "VStream does not know this library. Look for it in VStream.",
  rejected: "VStream refused the request.",
  too_soon: "VStream asked us to slow down. Try again in a few minutes.",
  network: "The panel could not reach VStream.",
  bad_response: "VStream's answer could not be read.",
  worker_error: "The work stopped because of an error in the panel.",
  worker_lost: "The work stopped before its end.",
  not_started: "It waited for an hour and never started. Try again.",
  switched_off: "Video libraries were switched off before it started. Nothing was sent.",
  requester_not_allowed: "The person who asked no longer has the permission. Nothing was sent.",
  client_archived: "The client is archived.",
  client_changed: "The client's domain changed before it started. Nothing was sent: ask again.",
  link_changed: "The client's library changed before it started. Nothing was sent: ask again.",
};
const OTHER_FAILURE = "It did not work.";
/** The library may be there without the panel knowing it: a create looks for it by its name first. */
const UNSURE_CREATE = "The library may have been made. Look in VStream first, then press Create library: it finds a library that is already there and never makes a second one.";
const UNSURE_CHANGE = "The change may have been made. Look in VStream first, or press Check settings.";

/** What the newest job has to say; null while it runs or when it ended well. */
export function outcomeText(job: LibraryJob): string | null {
  if (job.state === "unknown") return job.action === "create" ? UNSURE_CREATE : UNSURE_CHANGE;
  return job.state === "failed" ? FAILURE_TEXT[job.failure_code] ?? OTHER_FAILURE : null;
}

const TEST_NOT_SENT_EITHER = "The test message was not sent either.";
/** Beside another failure: the test message did not go out either (alone, that is the failure `test_not_sent`). */
export const testText = (job: LibraryJob): string | null => job.test_sent === false && job.failure_code !== "test_not_sent" ? TEST_NOT_SENT_EITHER : null;

/** A request that was refused at once: nothing was queued. */
export const REFUSAL_TEXT: Record<string, string> = {
  no_domain: "Record the client's main domain first.",
  domain_not_apex: "The client's domain must be the main one, without www., api. or dashboard.",
  job_active: "A request about this library is already under way.",
  already_linked: "This client already has a library.",
  not_linked: "This client has no library.",
  library_taken: "This library is linked to another client.",
  stale_version: "Someone else changed this meanwhile. Look at it again, then try.",
  client_archived: "The client is archived.",
};

export const SETTING_TEXT: Record<string, string> = {
  require_signed_urls: "Signed links only",
  allowed_domains_enabled: "Only the client's sites",
  allowed_domains: "The sites · state",
  drm_policy: "DRM type",
  basic_drm_enabled: "Basic DRM",
  player_settings_source: "Player settings from",
  player_settings: "Player options",
  webhook_url: "Messages go to",
  webhook_enabled: "Messages to the platform",
  webhook_events: "Which messages",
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
};
export const CONTROL_TEXT: Record<string, string> = {
  play: "Play · control", volume: "Volume · control", fullscreen: "Full screen", speed: "Speed · control", captions: "Subtitles", quality: "Quality · control", seek: "Timeline",
};

/** What the panel knows of a linked library's protection. */
export const PROTECTION_TEXT = {
  right: "VStream showed it protected and open only to the client's own sites.",
  wrong: "VStream showed different protection settings: look at the list below.",
  unchecked: "Its settings were not checked yet, so the panel does not say that it is protected. Check settings reads them from VStream.",
};
const PROTECTION = ["require_signed_urls", "allowed_domains_enabled", "allowed_domains"];

/** Told only from what the newest job read of the library that is linked now. */
export function protectionOf(job: LibraryJob | null, libraryId: string | null): keyof typeof PROTECTION_TEXT {
  const read = job && job.library_id === libraryId ? job.settings.filter((row) => PROTECTION.includes(row.name)) : [];
  if (read.some((row) => row.state === "differs")) return "wrong";
  return read.length === PROTECTION.length && read.every((row) => row.state === "same") ? "right" : "unchecked";
}

export const ALL_TEXTS = [ACTION_TEXT, STATE_TEXT, FAILURE_TEXT, REFUSAL_TEXT, SETTING_TEXT, OPTION_TEXT, CONTROL_TEXT, PROTECTION_TEXT].flatMap((texts) => Object.values(texts)).concat(OTHER_FAILURE, TEST_NOT_SENT_EITHER, UNSURE_CREATE, UNSURE_CHANGE);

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
