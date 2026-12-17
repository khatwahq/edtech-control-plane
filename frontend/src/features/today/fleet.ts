import type { Status } from "@/components/ds/Dot";
import type { FleetStatus, HealthState } from "@/features/status/statusApi";

/**
 * The Today page's fleet figures, from the fleet read the Servers status page already makes (`GET /api/monitoring/fleet/`,
 * no new field). A server's state is the monitoring state (design/observability.md §4): "ok" is Up, "unknown" is a server
 * the panel has no probe for yet (no public address, no client, no first probe), which is the "not monitored" of the design.
 *
 * - up: every server that is not down, silent, degraded or in maintenance (Up, plus the ones not monitored: nothing says
 *   they are down), so "7 / 7" holds with one server not monitored, as in the artboard;
 * - unmonitored: the servers in state "unknown";
 * - attention: the servers that are not up (down, silent, degraded, maintenance).
 */
export interface FleetFigures {
  total: number;
  up: number;
  unmonitored: number;
  attention: number;
  /** The worst tone of the strip: danger when a server is down or silent, warning for degraded or maintenance. */
  tone: "success" | "warning" | "danger";
}

export function fleetFigures(fleet: FleetStatus): FleetFigures {
  const by = fleet.summary.by_state;
  const count = (state: HealthState) => by[state] ?? 0;
  const total = fleet.summary.servers;
  const unmonitored = count("unknown");
  const up = count("ok") + unmonitored;
  const tone = count("down") + count("silent") > 0 ? "danger" : up < total ? "warning" : "success";
  return { total, up, unmonitored, attention: total - up, tone };
}

/** The dot of one server: its state as a status colour, and `grey` for a server that is not monitored. */
export const DOT: Record<HealthState, Status | "grey"> = {
  ok: "success", unknown: "grey", degraded: "warning", maintenance: "warning", down: "danger", silent: "danger",
};

/** The servers for the strip: the worst first (the server's own order), the ones not monitored last, as the artboard. */
export function stripOf(fleet: FleetStatus) {
  const rows = fleet.results;
  return [...rows.filter((row) => row.state !== "unknown"), ...rows.filter((row) => row.state === "unknown")];
}
