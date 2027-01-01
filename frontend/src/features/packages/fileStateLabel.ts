import type { FilledText } from "@/pages/designV2/useBoardText";

import type { Deliveries, Delivery, FeatureFile } from "./signerApi";

const FILE_STATE_LABELS: Record<string, string> = {
  signed: "Signed, not delivered",
  delivered: "Delivered",
  confirmed: "Confirmed by the server",
  superseded: "Superseded",
  failed: "Failed",
};

function newestOf(deliveries: Deliveries, fileId: string, serverId: string): Delivery | undefined {
  return deliveries.results
    .filter((row) => row.file === fileId && row.server === serverId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
}

/**
 * The file's own label. "Delivered" only when every in-service server's newest delivery of it is confirmed; when the
 * servers are mixed, "Partly delivered" with counts, e.g. "Partly delivered · 1 refused · 1 unknown · 1 not sent"
 * (Supervisor, #64 approval). Other states keep their labels.
 */
export function fileStateLabel(file: Pick<FeatureFile, "id" | "state">, deliveries: Deliveries | undefined, fill: FilledText = (en) => en): string {
  const base = fill(FILE_STATE_LABELS[file.state] ?? file.state);
  if (file.state !== "delivered" || !deliveries || deliveries.servers.length === 0) return base;
  const counts = { confirmed: 0, delivering: 0, refused: 0, cannot: 0, unknown: 0, failed: 0, notSent: 0 };
  for (const server of deliveries.servers) {
    const row = newestOf(deliveries, file.id, server.id);
    if (!row) counts.notSent += 1;
    else if (row.state === "confirmed") counts.confirmed += 1;
    else if (row.state === "queued" || row.state === "running") counts.delivering += 1;
    else if (row.state === "refused" && row.result === "server_cannot_receive_features") counts.cannot += 1;
    else if (row.state === "refused") counts.refused += 1;
    else if (row.state === "unknown") counts.unknown += 1;
    else counts.failed += 1;
  }
  if (counts.confirmed === deliveries.servers.length) return base;
  const parts = [
    [counts.confirmed, "confirmed"],
    [counts.delivering, "delivering"],
    [counts.refused, "refused"],
    [counts.cannot, "cannot receive yet"],
    [counts.unknown, "unknown"],
    [counts.failed, "failed"],
    [counts.notSent, "not sent"],
  ] as const;
  return [fill("Partly delivered"), ...parts.filter(([n]) => n > 0).map(([n, word]) => `${n} ${fill(word)}`)].join(" · ");
}

