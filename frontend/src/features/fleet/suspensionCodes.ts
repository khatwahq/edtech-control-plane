import { en } from "@/i18n/en";

import type { SuspensionState } from "./suspensionApi";

/**
 * The client's suspension state in words (backend deployments/suspension.py `STATES`). A test reads that file and
 * fails when a state is missing here. "none" and "active" show the plain status badge.
 */
export const SUSPENSION_STATE_TEXT: Record<SuspensionState, string> = {
  none: "Active",
  active: "Active",
  suspended: "Suspended",
  suspension_pending: "Suspension pending",
  unsuspension_pending: "Un-suspension pending",
};

/**
 * Every code a suspend or un-suspend is refused with (backend features/suspension.py, and fleet/services.py's
 * `use_suspend_action` for a plain edit of the status), in plain words. A test reads those files and fails when a code
 * is missing here. Codes shared with every write (step_up_required, stale_version, version_required) keep the
 * panel's usual words.
 */
export const SUSPEND_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the permission to suspend clients.",
  client_reader_required: "You need to be able to see clients to suspend one.",
  not_found: "This client no longer exists. Reload the page.",
  client_archived: "An archived client cannot be suspended or un-suspended.",
  suspension_waiting: "A suspend or un-suspend of this client is still waiting for the signer. An Owner may cancel it on the Features file tab; then try again.",
  no_features_set: "This client has no features file and no chosen package, so there is nothing to sign. Choose its package first.",
  screens_not_on: en["features.code.screens_not_on"],
  use_suspend_action: "The status changes only with Suspend or Un-suspend, which sign a features file.",
  // a second Owner's early approval of a held suspension (owner, 17 Dec)
  owner_required: "Only an Owner can approve a held suspension.",
  self_approval: "You asked for this suspension. Another Owner must approve it.",
  not_approvable: "This suspension is no longer waiting in its hold: it was signed, cancelled or refused. The page has been reloaded.",
  already_approved: "Another Owner has already approved this suspension. The signer signs it now.",
};

export function suspendRefusalText(code: string | undefined): string | undefined {
  return code && Object.hasOwn(SUSPEND_REFUSAL_TEXT, code) ? SUSPEND_REFUSAL_TEXT[code] : undefined;
}
