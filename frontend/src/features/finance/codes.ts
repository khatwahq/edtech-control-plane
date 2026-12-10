import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/**
 * Every code finance's contract and Settings writes refuse a request with (backend finance/services.py,
 * finance/finance_settings.py, finance/exceptions.py), in plain words. A test (codes.test.ts) reads those files and fails
 * when a code there has no sentence here. None repeats a value the person typed.
 */
export const FINANCE_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission for this.",
  not_found: "This client or contract no longer exists. Reload the page.",
  invalid_number: "Give the contract's number.",
  number_taken: "This client already has a contract with this number.",
  archived: "This client is archived. Restore it before giving it a contract.",
  contract_overlap: "The client's earlier contract is still in force on this start date. End it first.",
  support_before_contract: "The client's support ends before this contract starts. Change the support end first.",
  unknown_package: "That features package does not exist.",
  contract_ended: "This contract has ended, so it takes no new version. Record a new contract instead.",
  version_overlap: "A new version must start after the newest one: versions never overlap and are never changed.",
  already_ended: "This contract has already ended.",
  ends_before_version: "A contract ends on or after its newest version's start.",
  reason_required: "Give the reason the contract ends.",
  commission_model_retired: "The tiered model is retired. Choose student bands, a flat monthly fee, minimum or percent, or percent.",
  invalid_model: "Choose a commission model.",
  tiers_not_tiered: "Tiers belong only to the retired tiered model.",
  bands_not_student_band: "Bands are only for the student bands model.",
  invalid_bands: "Check the bands: at most 10, the first from 1 student, each from more students than the one before, and each rate at most 100 %.",
  cap_below_minimum: "The cap cannot be below the minimum.",
  no_default_terms: "The finance settings have no default commission terms yet. Set them first, or give this version its own terms.",
  invalid_currency: "Give a currency as its three-letter ISO code, in capitals.",
  invalid_count_source: "Choose which student count picks the band.",
  invalid_days: "Give a whole number of days from 1 to 365.",
  stale_version: "Someone else changed this meanwhile, so nothing was saved. It has been reloaded: review it and save again.",
  version_required: "This page is out of date. Reload it and try again.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

/** The sentence for a refused finance request: finance's own words first, then the panel's usual ones. */
export function financeErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(FINANCE_REFUSAL_TEXT, code) ? FINANCE_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function isStale(error: unknown): boolean {
  return (error as Partial<ApiError> | null)?.code === "stale_version";
}

/**
 * Every code a conflict resolution is refused with (backend finance/conflicts.py, finance/exceptions.py), in plain
 * words. A test (codes.test.ts) reads those files and fails when a code there has no sentence here.
 */
export const CONFLICT_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need both finance permissions, finance.view and finance.manage, to resolve a conflict.",
  not_found: "This report does not exist any more. Go back to the alerts.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version:
    "Someone else resolved this conflict, or another conflicting report came in, while you were deciding. Nothing was changed. The page shows it as it is now: look again before you choose.",
  conflict_closed: "This conflict is already resolved. Nothing was changed.",
  unknown_choice: "That report is not one of this conflict's open choices any more. Reload the page.",
  conflict_outdated:
    "A newer version of this month's report has already settled the numbers, so another report of this version cannot be used. Keep the first report: that closes the conflict.",
  candidate_key_revoked: "The key that signed this report has been revoked since, so it cannot be used.",
};

export function conflictErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(CONFLICT_REFUSAL_TEXT, code) ? CONFLICT_REFUSAL_TEXT[code]! : describeApiError(error);
}

/**
 * Every code a month's exchange rate is refused with (backend finance/fx.py, finance/exceptions.py), in plain words. A
 * test (codes.test.ts) reads those files and fails when a code there has no sentence here.
 */
export const FX_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission to enter a rate.",
  invalid_month: "Give the month as YYYY-MM.",
  month_in_future: "A rate is entered for this month or an earlier one.",
  invalid_currency: "Give each currency as its three-letter ISO code, in capitals.",
  same_currency: "A rate converts between two different currencies.",
  invalid_rate: "Write the rate in digits with at most one dot: above zero, at most 10 significant digits and 10 decimals.",
  note_too_long: "The source note is at most 100 characters.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version: "Someone else entered a rate for this month and pair meanwhile, so nothing was saved. The list is reloaded: check it and enter yours again if it is still needed.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

export function fxErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(FX_REFUSAL_TEXT, code) ? FX_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function errorCode(error: unknown): string | undefined {
  return (error as Partial<ApiError> | null)?.code;
}
