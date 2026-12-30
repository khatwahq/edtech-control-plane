/**
 * Why a panel-endpoints job failed, in plain words (backend deployments/endpoints.py `FAILURE_CODES`). A test reads
 * that file and fails when a code is missing here. "scripts_too_old" names the release from the API (`upgrade_from`).
 */
export const ENDPOINTS_FAILURE_TEXT: Record<string, string> = {
  timeout: "It took longer than its limit. If it was an update, check the server again to see what it holds now.",
  lost: "The connection dropped. The outcome is unknown: check the server again.",
  worker_error: "The worker stopped with an error. Nothing more runs for this attempt.",
  requester_not_owner: "The person who asked for this job is no longer an Owner.",
  no_result_line: "The server's last line was not a valid result line, so the panel cannot tell what happened.",
  result_mismatch: "The server's result line did not agree with how the session ended.",
  scripts_too_old: "This server's ops scripts are too old.",
  refused_by_server: "The server refused the values. Nothing changed.",
  deploy_lock_busy: "A deployment held the server's deploy lock for 2 minutes. Nothing changed: try again later.",
  config_problem: "The server's own configuration is incomplete, or a deployment there is unfinished. Nothing changed.",
  write_failed: "The server could not write its files. Nothing changed.",
  agent_restart_failed: "The values were written, but the reporting agent did not restart. Send the same update again.",
  retag_failed: "The server could not re-tag its images under the new registry. Nothing changed.",
  unexpected_result: "The server answered with a result the panel does not expect.",
  client_archived: "The client was archived.",
  server_not_of_client: "The server is no longer this client's.",
  server_archived: "The server was archived or decommissioned.",
  server_state: "The server is not in service.",
  host_key_not_pinned: "The server has no pinned host key.",
  host_hold: "The 1-hour hold after a change of the address or host key was still running.",
  no_ssh_key: "The server has no edtech-ops key.",
  server_busy: "Another job of this server was under way.",
  not_configured: "The panel's own registry host and hooks address are not set on the panel host.",
  invalid_registry_host: "The panel's own registry host is not a value a server accepts.",
  invalid_hooks_base_url: "The panel's own hooks address is not a value a server accepts.",
  values_changed: "The panel's own values changed after the update was confirmed. Confirm it again.",
  registry_missing_images: "The panel's registry does not hold every image of the release this server runs.",
  registry_no_pull_account: "The panel's registry has no pull account for this client.",
  not_ssh_worker: "The job ran outside the SSH worker and was refused.",
  job_not_found: "The SSH worker could not find this job.",
  server_not_found: "The server no longer exists.",
  address_not_public: "The server's address is not a public one.",
  no_key: "The server's edtech-ops key is missing.",
  key_unreadable: "The server's key could not be read by the SSH worker.",
  host_key_unknown: "The server has no pinned host key.",
  host_key_mismatch: "The server presented another host key than the pinned one. Nothing was sent to it.",
  auth_refused: "The server refused the edtech-ops key.",
  unreachable: "The server could not be reached on port 22.",
  bad_key: "The server's key is not usable.",
  invalid_command: "The command did not have its one fixed form and was not sent.",
  invalid_endpoints: "The values did not pass the last check and were not sent.",
};

export function endpointsFailureText(code: string | undefined, upgradeFrom: string): string {
  if (code === "scripts_too_old") {
    return `This server's ops scripts are too old for this. Re-run the setup from release ${upgradeFrom} first.`;
  }
  return code && Object.hasOwn(ENDPOINTS_FAILURE_TEXT, code) ? ENDPOINTS_FAILURE_TEXT[code]! : "It failed.";
}
