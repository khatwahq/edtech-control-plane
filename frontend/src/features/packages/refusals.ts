/**
 * Every code the features signer refuses with (backend features/signer.py, `Refusal`), in plain words. One map: a
 * test reads signer.py and fails when a code is missing here. A code the map does not know is shown as itself.
 */
export const REFUSAL_TEXT: Record<string, string> = {
  // the requester and their step-up, re-checked by the signer
  requester_inactive: "The person who asked is no longer active.",
  requester_not_enrolled: "The person who asked has no authenticator set up any more.",
  requester_lacks_permission: "The person who asked no longer holds the permission to sign features files.",
  step_up_not_fresh: "The authenticator code was not fresh when the request was made.",
  no_reason: "No reason was given.",
  // the client
  client_archived: "The client is archived.",
  client_on_hold: "The client is on hold: only a suspend or un-suspend can be signed for it now.",
  client_suspended: "The client is suspended, so it cannot be un-suspended by this request.",
  client_not_suspended: "The client is not suspended, so its file cannot switch suspended mode on.",
  suspended_mode_mismatch: "Suspended mode in the file would not match the client's status. Only a suspend or un-suspend may change it.",
  file_pending: "A newer file is still waiting to be delivered and confirmed on the client's server.",
  nothing_to_renew: "There is no file on the client's server to renew.",
  base_not_genuine: "The client's current file does not verify with a known key. Nothing was signed; an alert was raised.",
  rotation_not_built: "Key rotation files are not built yet.",
  too_large: "The file would be larger than the platform accepts.",
  // the set asked for, checked against the catalog
  set_invalid_features: "The set asked for is not a list of catalog features.",
  set_duplicate_feature: "The set asked for names a feature twice.",
  set_no_features: "The set asked for is empty.",
  set_unknown_feature: "The set asked for names a feature the catalog does not have.",
  set_control_feature: "The set asked for names a control switch, which follows the client's status, never a package.",
  set_unreleased_feature: "The set asked for names a feature that is not released yet.",
  set_missing_requirement: "The set asked for leaves out a feature another one needs.",
  set_core_missing: "The set asked for leaves out a core feature every package includes.",
  // the signer's key and its secret
  sign_kek_missing: "The signer is not set up: its key-encryption secret is missing. An alert was raised.",
  no_active_key: "The signer has no active signing key. An alert was raised.",
  key_does_not_decrypt: "The signing key could not be unlocked. An alert was raised.",
  // the key host commands (an Owner on the panel's server)
  active_key_exists: "An active signing key already exists.",
  next_key_exists: "A next signing key already exists.",
  unknown_key: "There is no such signing key.",
  not_retirable: "This signing key cannot be retired.",
  bad_public_key: "That is not a valid public key.",
  key_known: "That public key is already known.",
};

/** A refusal code in plain words, or the code itself when the map does not know it. */
export function refusalText(code: string): string {
  return Object.hasOwn(REFUSAL_TEXT, code) ? REFUSAL_TEXT[code]! : code;
}
