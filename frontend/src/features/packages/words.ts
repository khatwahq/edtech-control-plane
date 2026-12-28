import type { Language } from "@/i18n/core";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";

import { DELIVERY_TEXT } from "./refusals";

/** How many clients need a package's newest version, as a sentence of the list. */
export function needText(n: number, language: Language): string {
  if (language === "en") return `${n} ${n === 1 ? "client needs" : "clients need"} the update`;
  if (n === 1) return "عميل محتاج التحديث";
  if (n === 2) return "عميلين محتاجين التحديث";
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "عملاء محتاجين" : "عميل محتاجين"} التحديث`;
}

/** A number of modules, as Arabic counts them. */
export function modulesText(n: number, language: Language): string {
  if (language === "en") return `${n} ${n === 1 ? "module" : "modules"}`;
  return n === 1 ? "ميزة واحدة" : n === 2 ? "ميزتين" : `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "مزايا" : "ميزة"}`;
}

/**
 * A features file's version, as people read it. The signer numbers a file with the second it was signed
 * (`next_version`, backend features.signer), so the number is shown as that Cairo date and time.
 */
export function fileVersionText(version: number, language: Language): string {
  return version > 1_000_000_000 ? formatExactIn(new Date(version * 1000).toISOString(), language) : String(version);
}

/** Days left on a features file, as Arabic counts them. */
export function daysLeftText(n: number, language: Language): string {
  if (language === "en") return `${n} ${n === 1 ? "day" : "days"} left`;
  return `فاضل ${n === 1 ? "يوم" : n === 2 ? "يومين" : `${n} ${n >= 3 && n <= 10 ? "أيام" : "يوم"}`}`;
}

/** Why the server refused a package or a client's move to its newest version (backend features.services). */
export const PACKAGE_REFUSALS: Record<string, string> = {
  name_taken: "Another package has this name.",
  no_features: "Choose at least one module.",
  unreleased_feature: "One of these modules is not released yet.",
  missing_requirement: "Some of these modules need others that are off.",
  core_missing: "Every package includes the core modules.",
  package_in_use: "Some clients are meant to have this package, so it cannot be archived. Choose another one for them first.",
  already_archived: "It is archived already.",
  not_archived: "It is not archived any more.",
  package_archived: "This package is archived.",
  archived: "It is archived, so it cannot change. Restore it first.",
  no_package: "This client has no package any more.",
  not_outdated: "This client already has the newest version.",
  client_reader_required: "You need to be able to see clients to do this.",
  stale_version: "Someone else changed this meanwhile. Look at it again, then save.",
};

/** Why the server refused to sign or to deliver a client's features file (backend features.signing and deployments.delivery). */
export const SIGN_REFUSALS: Record<string, string> = {
  stale_version: "The client's choice changed meanwhile. Look at it again, then send it.",
  archived: "This client is archived: nothing is signed or sent for it.",
  client_archived: "This client is archived: nothing is signed or sent for it.",
  suspension_waiting: "A suspension of this client, or its end, is still waiting for the signer and goes first. Ask for the file after it.",
  end_suspension_first: "This client is suspended. End the suspension first, then ask for the file.",
  no_chosen_package: "Choose a package for this client first.",
  file_not_current: "A newer file was signed since. Send that one.",
  file_expired: "This file has expired. Ask the signer for a new one.",
  reader_required: "You need to be able to see clients and servers to send the file.",
  no_server: "This client has no server in service to send the file to.",
  nothing_to_deliver: "Every server already has this file, or is receiving it now.",
  server_busy: "Another job is running on the server. Try again when it ends.",
};

const say = (map: Record<string, string>) => (error: unknown): string => {
  const code = (error as Partial<ApiError> | null)?.code ?? "";
  return Object.hasOwn(map, code) ? map[code]! : describeApiError(error);
};

export const packageErrorText = say(PACKAGE_REFUSALS);
export const signErrorText = say(SIGN_REFUSALS);

/** A refused delivery: the server's pre-checks answer with the codes a delivery also ends with, so their words are shared. */
export function deliverErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code ?? "";
  // DELIVERY_TEXT speaks of "the person who asked" here; in the dialog that person is the reader
  return !Object.hasOwn(SIGN_REFUSALS, code) && code !== "permission_denied" && Object.hasOwn(DELIVERY_TEXT, code) ? DELIVERY_TEXT[code]! : signErrorText(error);
}
