import { en } from "@/i18n/en";

/**
 * GAP 7: why an uploaded Mac rotation is refused, one plain sentence per code (backend features/signing.py
 * MAC_ROTATION_MESSAGES: a test checks both say the same).
 */
export const MAC_ROTATION_TEXT: Record<string, string> = {
  too_large: "The file is larger than 65 536 bytes: it is not a rotation file.",
  bad_json: "The file is not readable JSON: upload the rotation.json the Mac wrote, unchanged.",
  bad_format: "This is not a key rotation file (edtech-features-rotation/1).",
  unsigned: "The file has no signature.",
  bad_encoding: "The file's payload or signature is damaged.",
  no_envelope_end: "The file was reformatted: upload the rotation.json the Mac wrote, byte for byte.",
  no_mac_key: "The panel has no copy of the Mac's public key yet (features_key add-external).",
  mac_key_retired: "The Mac key is recorded as destroyed: the panel accepts nothing it signs.",
  bad_signature: "The signature does not verify with the Mac's public key: this file was not signed by the Mac key, or it was changed.",
  bad_payload: "The rotation's content is malformed.",
  wrong_client: "This rotation was signed for another client.",
  stale_rotation: "The rotation names another old key than the Mac key that signed it.",
  bad_new_key: "The rotation's new key is malformed, or its fingerprint does not match it.",
  same_key: "The rotation moves to the key it was signed with.",
  not_yet_valid: "The rotation is dated in the future: check the Mac's clock and sign it again.",
  expired: "The rotation has expired: sign a new one on the Mac.",
  lifetime_too_long: "The rotation is valid for more than 7 days, which the servers refuse.",
  no_active_key: "The panel has no active signing key yet.",
  not_panel_key: "The rotation's new key is not the panel's active signing key: sign it again on the Mac with the panel's public key.",
  expires_too_soon: "The rotation expires before its hold ends and it can be delivered: sign a new one on the Mac.",
  already_uploaded: "This exact rotation file was already uploaded: it cannot be used twice.",
  rotation_pending: "A key move for this client is already under way.",
  already_on_panel_key: "This client's servers already trust the panel's key.",
  client_suspended: "This client is suspended: move it to the panel's key after the suspension ends.",
  file_pending: "A features file for this client is still waiting for its delivery.",
  request_pending: "A signing request for this client is still waiting.",
  no_server: "This client has no server in service to move.",
  archived: "An archived client cannot be moved.",
  base_not_genuine: "The client's current features file does not verify with a known key. Nothing was stored.",
};

/** The verifier's codes the signer may also refuse with after the hold (it checks the stored bytes again). */
function MAC_ROTATION_TEXT_FOR_SIGNER(): Record<string, string> {
  const codes = ["bad_json", "bad_format", "unsigned", "bad_encoding", "no_envelope_end", "no_mac_key", "mac_key_retired",
    "bad_signature", "bad_payload", "wrong_client", "stale_rotation", "not_yet_valid", "expired", "not_panel_key"];
  // "expired" is said without its own code word (every sentence here is plain words, never the code)
  return { ...Object.fromEntries(codes.map((code) => [code, MAC_ROTATION_TEXT[code]!])), expired: "The rotation is past its end date: sign a new one on the Mac." };
}

/** An upload's refusal code in plain words, or the code itself when the map does not know it. */
export function macRotationText(code: string): string {
  return Object.hasOwn(MAC_ROTATION_TEXT, code) ? MAC_ROTATION_TEXT[code]! : code;
}

/**
 * Why a server's installer refused a delivered file, in plain words (its codes are listed in the platform's
 * docs/FEATURES_INSTALL.md). A code the map does not know is shown as itself.
 */
export const INSTALLER_TEXT: Record<string, string> = {
  busy: "Another deployment or install was running on the server.",
  config: "The server's own setup files are missing or not safe to use.",
  bad_public_key: "The features key the server holds is not a valid key.",
  install_failed: "The server could not write the file.",
  no_input: "No file reached the server.",
  too_large: "The file is larger than the server accepts.",
  bad_json: "The file is not readable.",
  bad_format: "The file is not in the expected format.",
  unsigned: "The file has no signature.",
  bad_encoding: "The file's content or signature is damaged.",
  bad_signature: "The signature does not verify with the key the server trusts.",
  bad_payload: "The file's content is malformed.",
  wrong_client: "The file was signed for another client.",
  not_yet_valid: "The file is dated in the future.",
  expired: "The file has expired.",
  older_version: "The server already accepted a newer version.",
  equal_version_differs: "The server already holds a different file with the same version number.",
  floor_missing: "The server's record of the newest accepted version is missing. It is restored by hand on the server.",
  floor_unreadable: "The server's record of the newest accepted version cannot be read. It is restored by hand on the server.",
  marker_unreadable: "The server's suspended mark cannot be read.",
  unsafe_path: "The features folder on the server is not safe to write to.",
  no_verifier_image: "The server has no finished deployment to check the file with.",
  verifier_unavailable: "The server could not start the check of the file, or its release is too old to have it.",
  verifier_failed: "The check of the file on the server did not finish properly.",
  trust_inconsistent: "The server's records of the key it trusts do not agree. They are repaired by hand on the server.",
};

/**
 * Every code the features signer refuses with (backend features/signer.py, `Refusal`), in plain words. One map: a
 * test reads signer.py and fails when a code is missing here. A code the map does not know is shown as itself.
 */
export const REFUSAL_TEXT: Record<string, string> = {
  suspension_waiting: "A suspend or un-suspend of this client is waiting: it goes first. Ask for the file again once the client is active.",
  // the requester and their step-up, re-checked by the signer
  requester_inactive: "The person who asked is no longer active.",
  requester_not_enrolled: "The person who asked has no authenticator set up any more.",
  requester_lacks_permission: "The person who asked no longer holds the permission this request needs (to sign features files, or to suspend clients for a suspend or un-suspend).",
  step_up_not_fresh: "The authenticator code was not fresh when the request was made.",
  no_reason: "No reason was given.",
  // a held suspension's early approval by a second Owner, re-checked by the signer (dropped: the hold runs to its end)
  approval_not_suspend: "Only a suspension can be approved early. The approval was dropped; the hold runs to its end.",
  approval_other_hold: "The approval was given for an earlier hold of this request. It was dropped; the hold runs to its end.",
  approver_inactive: "The Owner who approved is no longer active. The approval was dropped; the hold runs to its end.",
  approver_not_enrolled: "The Owner who approved has no authenticator set up any more. The approval was dropped; the hold runs to its end.",
  approver_not_owner: "The person who approved is not an Owner. The approval was dropped; the hold runs to its end.",
  approver_lacks_permission: "The Owner who approved no longer holds the permission to suspend clients. The approval was dropped; the hold runs to its end.",
  approver_is_requester: "The approval was made by the person who asked for the suspension. It was dropped; the hold runs to its end.",
  approval_step_up_not_fresh: "The approver's authenticator code was not fresh when they approved. The approval was dropped; the hold runs to its end.",
  approval_outside_hold: "The approval was not given during this hold. It was dropped; the hold runs to its end.",
  approval_step_up_not_recorded: "The audit log holds no confirmation with the approver's authenticator for this approval. It was dropped; the hold runs to its end.",
  approval_not_recorded: "The audit log holds no record of this approval. It was dropped; the hold runs to its end.",
  // the client
  client_archived: "The client is archived.",
  client_on_hold: "The client is on hold: only a suspend or un-suspend can be signed for it now.",
  client_suspended: "The client is suspended, so it cannot be un-suspended by this request.",
  end_suspension_first: "The client is suspended. End the suspension first, then ask for the file.",
  client_not_suspended: "The client is not suspended, so its file cannot switch suspended mode on.",
  suspended_mode_mismatch: "Suspended mode in the file would not match the client's status. Only a suspend or un-suspend may change it.",
  file_pending: "A newer file is still waiting to be delivered and confirmed on the client's server.",
  nothing_to_renew: "There is no file on the client's server to renew.",
  newer_file_removed: "A newer file left out a feature the client's current file has, and that newer file failed. A renewal would bring the feature back, so nothing was renewed: sign the set the client should have. An alert was raised.",
  base_not_genuine: "The client's current file does not verify with a known key. Nothing was signed; an alert was raised.",
  // key rotation (run on the host; shown here when a rotation request is refused)
  bad_new_key: "The new key is not a valid public key.",
  same_key: "The new key is the same as the key in use.",
  bad_times: "The rotation's times are out of order.",
  lifetime_too_long: "The rotation file would be valid for more than 7 days.",
  no_next_key: "There is no next key to rotate to.",
  rotation_not_from_host: "This rotation was not asked for by the host command (or its next key changed). Nothing was signed; an alert was raised.",
  rotation_request_too_old: "The rotation request is more than a day old. Ask again on the host.",
  next_key_was_retired: "The next key was retired before, and a retired key is never trusted again.",
  nothing_to_rotate: "The client's server has no panel file yet, so there is nothing to rotate.",
  server_trusts_another_key: "The client's server still trusts another key (for example the owner's old key), so a rotation from the panel's key would be refused there.",
  rotation_in_progress: "A key rotation is under way for this client: no other file is signed until it is finished or failed.",
  next_key_outside_rotation: "The next key signs only the file that goes with a rotation.",
  unknown_purpose: "The signer was asked for a key for an unknown purpose.",
  file_does_not_verify: "The signed file did not verify with its own key, so it was not kept.",
  rotation_keys_changed: "The keys changed while the rotation was being signed. Nothing was kept.",
  rotation_does_not_verify: "The rotation file did not verify with its own key, so it was not kept.",
  unknown_rotation: "This rotation is not known.",
  not_deliverable: "This rotation cannot be marked delivered in its present state.",
  not_confirmable: "This rotation cannot be confirmed in its present state.",
  fingerprint_mismatch: "The server reported trusting a different key than the rotation installs. An alert was raised.",
  not_failable: "This rotation cannot be marked failed in its present state.",
  rotation_unconfirmed: "Not every server has confirmed the rotation yet.",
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
  // a feature that needs screens its client's servers do not have on (backend features/screens.py)
  screens_not_on: en["features.code.screens_not_on"],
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
  // the host commands of PR 3h (features_renew, features_key mac-retired)
  unknown_client: "There is no client with that slug.",
  request_pending: "A request for this client is already waiting for the signer.",
  bad_fingerprint: "That is not a key fingerprint.",
  panel_key: "That fingerprint is one of the panel's own keys, not the old key.",
  clients_on_mac_key: "Some clients may still trust only the Mac key: move each to the panel's key first.",
  // GAP 7: the move from the Mac key, checked again by the signer after the hold
  requester_not_owner: "The person who asked is not an Owner, and only an Owner may move a client to the panel's key.",
  rotation_missing: "The uploaded rotation of this request is missing. Nothing was signed; an alert was raised.",
  rotation_not_held: "The uploaded rotation is no longer waiting for its hold. Nothing was signed; an alert was raised.",
  rotation_changed: "The stored rotation changed after it was uploaded. Nothing was signed; an alert was raised.",
  modules_changed: "The modules released changed after the Owner confirmed the move. Nothing was signed: upload the rotation again to confirm the new list.",
  already_on_panel_key: "This client's servers already trust the panel's key.",
  ...MAC_ROTATION_TEXT_FOR_SIGNER(),
};

/** A refusal code in plain words, or the code itself when the map does not know it. */
export function refusalText(code: string): string {
  return Object.hasOwn(REFUSAL_TEXT, code) ? REFUSAL_TEXT[code]! : code;
}

/**
 * Every code a features delivery ends with or is refused with (backend deployments/delivery.py, the pre-checks of
 * deployments/prechecks.py, remote/services.py and remote/transport.py), in plain words. A test reads those files and
 * fails when a code is missing here. The installer's own refusal reason is shown as it sent it, next to its words.
 */
export const DELIVERY_TEXT: Record<string, string> = {
  // what the server answered
  installed: "Installed by the server.",
  unchanged: "The server already had this exact file.",
  server_cannot_receive_features: "This server cannot receive features files yet: the platform's installer is not on it.",
  installer_refused: "The server's installer refused the file.",
  mismatch: "The server reported another version or checksum than the file sent. An alert was raised.",
  lost: "The connection ended before the server answered. It is not retried automatically, except for a renewal.",
  no_result: "The server gave no result line.",
  result_disagrees: "The server's result line and its exit status disagree.",
  worker_error: "The panel's SSH worker stopped during the delivery.",
  no_result_in_time: "No result came back within 10 minutes.",
  never_started: "The delivery was never picked up by the panel's SSH worker. Nothing was sent.",
  // the pre-checks (also checked again just before connecting)
  client_archived: "The client is archived.",
  server_not_of_client: "The server is not this client's.",
  server_archived: "The server is archived or decommissioned.",
  server_state: "The server is not in service.",
  host_key_not_pinned: "The server's SSH host key is not pinned yet.",
  host_hold: "The server is in its 1-hour hold after a change of address or host key.",
  no_ssh_key: "The server has no SSH key for the panel yet.",
  server_busy: "Another deployment or delivery is running on this server.",
  file_not_current: "Only the client's newest signed file can be delivered, and not one that failed.",
  file_expired: "This file has expired, so the server would refuse it. A renewal signs a new one.",
  rotation_pair_not_deliverable: "This file goes with a key rotation, and delivering a rotation is not built yet.",
  nothing_to_deliver: "Every server of this client in service has confirmed this file already.",
  no_server: "This client has no server in service.",
  server_has_no_release:
    "This server has never run a release, so its installer cannot check a features file. Its first deploy ships the file.",
  // the person who asked, checked again before connecting
  requester_inactive: "The person who asked is no longer active.",
  requester_not_enrolled: "The person who asked has no authenticator set up any more.",
  permission_denied: "The person who asked no longer holds the permission to deliver features files.",
  requester_session_ended: "The session the delivery was asked in has ended.",
  // the SSH channel
  not_ssh_worker: "The delivery did not run in the panel's SSH worker.",
  server_not_found: "The server no longer exists.",
  address_not_public: "The server's address is not a public address.",
  no_key: "The server has no SSH key for the panel.",
  bootstrap_key_expired: "The server's one-time bootstrap key has expired.",
  host_key_unknown: "The server's SSH host key is not pinned. An alert was raised.",
  host_key_mismatch: "The server presented another SSH host key than the pinned one. An alert was raised.",
  key_unreadable: "The panel's SSH key for this server could not be read.",
  unreachable: "The server could not be reached.",
  timeout: "The connection to the server timed out.",
  auth_refused: "The server refused the panel's SSH key.",
  bad_key: "The panel's SSH key for this server is not usable.",
  file_not_found: "The file no longer exists.",
  file_not_for_server: "The file is for another client than this server's.",
  file_too_large: "The file is larger than the platform accepts.",
  // GAP 7: the move to the panel's key (features rotate)
  rotated: "The server now trusts the panel's key and installed the file.",
  server_cannot_rotate: "This server cannot take a key move yet: its installer has no features rotate.",
  rotation_pair_needs_rotate: "This file goes with the move to the panel's key: it is sent only together with its rotation file.",
  rotation_not_deliverable: "This key move is not waiting for its delivery: it was confirmed, failed or cancelled.",
  rotation_expired: "The Mac-signed rotation has expired: sign a new one on the Mac and upload it.",
  file_not_the_pair: "The file is not the one that goes with this rotation.",
  rotation_framing: "The rotation file was reformatted, so the server could not split it from its file. Nothing was sent.",
  job_not_found: "The SSH worker could not find the job it was asked to run.",
  values_changed: "The panel's own values changed after the update was confirmed.",
};

/** A delivery code in plain words, or the code itself when the map does not know it. */
export function deliveryText(code: string): string {
  return Object.hasOwn(DELIVERY_TEXT, code) ? DELIVERY_TEXT[code]! : code;
}
