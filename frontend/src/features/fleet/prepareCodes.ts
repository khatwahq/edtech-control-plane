/**
 * Why a prepare failed, in plain words (backend deployments/provisioning.py `FAILURE_CODES`). A test reads that file
 * and fails when a code is missing here. Refusals of a request come with the server's own sentence.
 */
export const PREPARE_FAILURE_TEXT: Record<string, string> = {
  cancelled: "An Owner stopped it before the setup ran.",
  timeout: "A step took longer than its limit. Nothing more runs for this attempt.",
  lost: "The connection dropped during the setup. Its outcome is unknown: check the server, then run it again.",
  no_result_line: "The setup's last line was not a valid result line, so the panel cannot tell whether it worked.",
  setup_failed: "The setup reported a failure. Its reason and log are below.",
  host_key_mismatch: "The server presented another host key than the pinned one. Nothing was sent to it.",
  host_key_changed: "The server's pinned host key changed after it was confirmed. Start again.",
  requester_not_owner: "The person who asked for it is no longer an Owner.",
  server_state: "The server is no longer planned or provisioned.",
  worker_error: "The worker stopped with an error. Nothing more runs for this attempt.",
  baseline_missing: "This release has no server-baseline.sh. Prepare needs v1.3.0 or later.",
  baseline_failed: "The server baseline reported a failure, so the setup did not run. Its reason and log are below.",
  baseline_no_result: "The server baseline's last line was not a valid result line, so the setup did not run.",
  baseline_lost: "The connection dropped during the server baseline. The setup did not run: check the server, then run it again.",
  release_not_deployable: "The release cannot be deployed (it was withdrawn or is a pre-release).",
  invalid_version: "The release's tag is not a plain version like v1.3.0.",
  release_not_verified: "The release's release.json is not verified by its signature.",
  no_server_scripts: "The release lists no server scripts. Use v1.3.0 or later.",
  bad_server_scripts: "The release's list of server scripts is malformed.",
  server_scripts_incomplete: "The release's list of server scripts lacks the setup or one of its parts.",
  git_sha_mismatch: "The release.json names another commit than the release.",
  script_not_listed: "A fetched script is not in the release's list.",
  script_too_large: "A fetched script is larger than allowed.",
  script_sha256_mismatch: "A script's sha256 differs from the signed list. Nothing was sent to the server.",
  script_set_mismatch: "The fetched scripts are not exactly the listed ones.",
  fetch_network: "The scripts could not be fetched from GitHub (network).",
  fetch_rate_limited: "GitHub refused for now (rate limit). Try again later.",
  fetch_unauthorized: "GitHub refused the panel's credential.",
  fetch_bad_response: "GitHub answered something unexpected.",
  fetch_not_configured: "The panel has no GitHub repository set for releases.",
  not_ssh_worker: "The step ran outside the SSH worker and was refused.",
  server_not_found: "The server no longer exists.",
  server_archived: "The server was archived.",
  address_not_public: "The server's address is not a public one.",
  host_hold: "The 1-hour hold after pinning the host key was still running.",
  no_key: "The provisioning key is missing.",
  bootstrap_key_expired: "The provisioning key expired. Generate a new one and add it again.",
  key_unreadable: "The provisioning key could not be read by the SSH worker.",
  host_key_unknown: "The server has no pinned host key.",
  auth_refused: "Root refused the provisioning key. Check the line in /root/.ssh/authorized_keys.",
  unreachable: "The server could not be reached on port 22.",
  bad_key: "The provisioning key is not usable.",
  not_configured: "The panel's address for the server key (REMOTE_PREPARE_FROM) is not set.",
  invalid_slug: "The client's slug cannot name a folder.",
  invalid_from: "The panel's address for the server key is not a valid address or network.",
  invalid_command: "The command did not have its one fixed form and was not sent.",
  invalid_scripts: "The scripts did not pass the last check and were not sent.",
  invalid_key: "A key line did not have the expected form.",
};

export function prepareFailureText(code: string | undefined): string {
  return code && Object.hasOwn(PREPARE_FAILURE_TEXT, code) ? PREPARE_FAILURE_TEXT[code]! : "It failed.";
}

/**
 * Why "Abandon this prepare" cannot be used now (backend deployments/provisioning.py `_check_abandon`), in plain words.
 * `wrong_state` is never shown: the button is offered on a failed prepare only.
 */
export const ABANDON_REFUSAL_TEXT: Record<string, string> = {
  not_latest: "A newer prepare of this server exists, so this one has nothing left to close.",
  prepare_in_progress: "Another prepare of this server is under way.",
  server_busy: "A deployment or another job of this server is under way. Try again when it has finished.",
  server_state: "The server is archived or no longer planned or provisioned.",
  host_key_changed: "The server's host key is not the one confirmed for this prepare, so the panel will not log in.",
  host_hold: "The 1-hour hold after pinning the host key is still running.",
  no_provisioning_key: "The provisioning key is already destroyed, so a line left on the server opens nothing.",
  key_replaced:
    "This prepare's provisioning key is already destroyed, so a line it left on the server opens nothing. The server's " +
    "key now is a newer one, for the next prepare: Run again uses it.",
};

export function abandonRefusalText(code: string): string {
  return Object.hasOwn(ABANDON_REFUSAL_TEXT, code) ? ABANDON_REFUSAL_TEXT[code]! : "It cannot be abandoned now.";
}
