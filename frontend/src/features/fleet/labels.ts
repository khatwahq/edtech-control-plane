import type { ClientKind, ClientStage, ClientStatus, ServerStatus, SupportPolicy } from "./fleetApi";

export const KIND_LABELS: Record<ClientKind, string> = { customer: "Customer", internal: "Internal" };
export const STAGE_LABELS: Record<ClientStage, string> = { uat: "UAT", live: "Live" };
export const CLIENT_STATUS_LABELS: Record<ClientStatus, string> = { active: "Active", suspended: "Suspended", archived: "Archived" };
export const POLICY_LABELS: Record<SupportPolicy, string> = {
  stop: "Stop updates when support ends",
  continue: "Keep updating when support ends",
};
export const SERVER_STATUS_LABELS: Record<ServerStatus, string> = {
  planned: "Planned",
  provisioned: "Provisioned",
  ready: "Ready",
  maintenance: "Maintenance",
  decommissioned: "Decommissioned",
};

/** A label for a value the server sent, or the value itself if this build does not know it. */
export function labelOf<K extends string>(labels: Record<K, string>, value: string): string {
  return Object.hasOwn(labels, value) ? labels[value as K] : value || "—";
}

export const options = <K extends string>(labels: Record<K, string>): [string, string][] => Object.entries(labels) as [string, string][];

/** Why a pinned or installed release needs a look (the server's `pin_attention` / `installed_attention`). */
export const ATTENTION_TEXT: Record<"integrity_alert" | "withdrawn", string> = {
  integrity_alert: "Integrity alert: this release's tag moved to a different commit after it was first recorded. Do not treat it as safe.",
  withdrawn: "This release was withdrawn after it was linked here.",
};

/** The server's update-eligibility reason, as a sentence. Display only: nothing enforces it before Phase 3. */
export const ELIGIBILITY_TEXT: Record<string, string> = {
  support_active: "Support is active: this client may receive updates.",
  policy_continue: "Support has ended, and the contract says to keep updating: this client may receive updates.",
  support_ended_policy_stop: "Support has ended, and the contract says to stop updates: this client gets no updates.",
  client_suspended: "The client is suspended: no updates.",
  client_archived: "The client is archived: no updates.",
};
