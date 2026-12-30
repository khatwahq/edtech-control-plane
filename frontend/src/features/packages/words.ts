import type { Language } from "@/i18n/core";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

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

export function packageErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code ?? "";
  return Object.hasOwn(PACKAGE_REFUSALS, code) ? PACKAGE_REFUSALS[code]! : describeApiError(error);
}
