import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";

import type { Server } from "./fleetApi";

/**
 * Who may change a server's address and SSH host-key fingerprint, and how (fleet.services; SECURITY_AND_PERMISSIONS.md
 * §6.2a). UI only: the server decides again on every request.
 * - "form": in the ordinary edit form. servers.manage, only while the server is still `planned`.
 * - "step_up": through the host-key action: servers.set_host_key, and a fresh authenticator code every time
 *   (purpose servers.set_host_key), asked by the step-up dialog. Nothing of that proof is kept in the browser.
 * - "read_only": shown, not editable (an archived or decommissioned server, or no permission).
 */
export type HostAccess = "form" | "step_up" | "read_only";

export function hostAccess(me: Me, server?: Server): HostAccess {
  if (!server) return hasPermission(me, "servers.manage") ? "form" : "read_only"; // a new server is planned
  if (server.archived_at || server.status === "decommissioned") return "read_only";
  if (server.status === "planned" && hasPermission(me, "servers.manage")) return "form";
  if (hasPermission(me, "servers.set_host_key")) return "step_up";
  return "read_only";
}
