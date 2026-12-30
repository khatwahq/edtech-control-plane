import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";

import type { Server } from "./fleetApi";

/**
 * Who may change a server's address and SSH host-key fingerprint, and how (fleet.services; design/phase-3.md §2.1).
 * UI only: the server decides again on every request.
 * - "step_up": through "Set address and host key": servers.set_host_key, and a fresh authenticator code every time
 *   (purpose servers.set_host_key), asked by the step-up dialog. Nothing of that proof is kept in the browser. This is
 *   the only way, at any status and for a new server too: the create and edit forms never send these two fields
 *   (the API refuses them there with 403 host_key_permission_required).
 * - "read_only": shown, not editable (an archived or decommissioned server, or no servers.set_host_key).
 */
export type HostAccess = "step_up" | "read_only";

export function hostAccess(me: Me, server: Server): HostAccess {
  if (server.archived_at || server.status === "decommissioned") return "read_only";
  return hasPermission(me, "servers.set_host_key") ? "step_up" : "read_only";
}

/** Whether the signed-in person holds the Owner role (the only one who may revert a held change). UI only. */
export function isOwner(me: Me | undefined): boolean {
  if (me?.dangerous_suspended_until && new Date(me.dangerous_suspended_until).getTime() > Date.now()) return false; // the server says no until then
  return Boolean(me?.roles?.some((role) => role.is_system));
}

/**
 * Whether changing the address or fingerprint starts the 1-hour hold (fleet.services._never_in_use): a server that was
 * never prepared or deployed has nothing on it yet, so its change takes effect at once.
 */
export function startsHold(server: Pick<Server, "status" | "installed_release">): boolean {
  return server.status !== "planned" || Boolean(server.installed_release);
}

/** Whether a change of the address or fingerprint is on hold at `now`: `host_hold_until` is still ahead. */
export function holdActive(server: Server, now: number = Date.now()): boolean {
  if (!server.host_hold_until) return false;
  const until = new Date(server.host_hold_until).getTime();
  return !Number.isNaN(until) && until > now;
}
