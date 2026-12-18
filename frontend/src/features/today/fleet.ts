import type { FleetStatus, HealthState } from "@/features/status/statusApi";

/**
 * The Today page's fleet figures, from the fleet read the Servers status page already makes (`GET /api/monitoring/fleet/`,
 * no new field). A server's state is the monitoring state (design/observability.md §4): "ok" is Up, "unknown" is a server
 * the panel has no probe for yet (no public address, no client, no first probe), which is the "not monitored" of the design.
 *
 * Only "ok" counts as responding. Down, silent, degraded and maintenance count as needing attention.
 */
export interface FleetFigures {
  total: number;
  up: number;
  probed: number;
  unmonitored: number;
  attention: number;
  /** The worst tone of the strip: danger when a server is down or silent, warning for degraded or maintenance. */
  tone: "success" | "warning" | "danger" | "neutral";
}

export function fleetFigures(fleet: FleetStatus): FleetFigures {
  const by = fleet.summary.by_state;
  const count = (state: HealthState) => by[state] ?? 0;
  const total = fleet.summary.servers;
  const unmonitored = count("unknown");
  const up = count("ok");
  const probed = total - unmonitored;
  const attention = probed - up;
  const tone = count("down") + count("silent") > 0 ? "danger" : attention > 0 ? "warning" : unmonitored > 0 ? "neutral" : "success";
  return { total, up, probed, unmonitored, attention, tone };
}

/** The dot of one server: its state as a status colour, and `grey` for a server that is not monitored. */
export const DOT: Record<HealthState, "success" | "warning" | "danger" | "grey"> = {
  ok: "success", unknown: "grey", degraded: "warning", maintenance: "warning", down: "danger", silent: "danger",
};

/** The servers for the strip: the worst first (the server's own order), the ones not monitored last, as the artboard. */
export function stripOf(fleet: FleetStatus) {
  const rows = fleet.results;
  return [...rows.filter((row) => row.state !== "unknown"), ...rows.filter((row) => row.state === "unknown")];
}
