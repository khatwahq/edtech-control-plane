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
  decommissioned: "Decommissioned",
};

/** A label for a value the server sent, or the value itself if this build does not know it. */
export function labelOf<K extends string>(labels: Record<K, string>, value: string): string {
  return Object.hasOwn(labels, value) ? labels[value as K] : value || "—";
}

export const options = <K extends string>(labels: Record<K, string>): [string, string][] => Object.entries(labels) as [string, string][];
