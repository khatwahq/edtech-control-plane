import type { Deliveries, Delivery, DeliveryServer, FeatureFile } from "./signerApi";

/** The deliveries of a file to a server, newest first. */
export function deliveriesOf(deliveries: Deliveries | undefined, fileId: string, serverId: string): Delivery[] {
  return (deliveries?.results ?? [])
    .filter((row) => row.file === fileId && row.server === serverId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}

/** The client is known to have no server in service: a signed file has nowhere to go. Not read yet is not "none". */
export const hasNoServer = (deliveries: Deliveries | undefined) => deliveries !== undefined && deliveries.servers.length === 0;

/**
 * The newest file the Deliver button may send: signed or delivered, not a rotation's, not yet confirmed everywhere. A
 * Mac rotation's file (GAP 7) goes with its rotation, and only an Owner sends it by hand.
 */
export function deliverable(files: FeatureFile[], deliveries: Deliveries | undefined, owner: boolean): { file: FeatureFile; servers: DeliveryServer[] } | undefined {
  const newest = [...files].sort((a, b) => b.version - a.version)[0];
  if (!newest || newest.rotation || !["signed", "delivered"].includes(newest.state) || !deliveries) return undefined;
  if (newest.mac_rotation && !owner) return undefined;
  // GAP 7: a server still on the Mac key gets only a new Mac rotation (the backend's delivery.targets)
  const stranded = deliveries.servers.filter((server) => server.on_mac_key);
  const servers = newest.mac_rotation
    ? (stranded.length ? stranded : deliveries.servers)
    : deliveries.servers.filter((server) => !server.on_mac_key);
  const open = servers.filter((server) => deliveriesOf(deliveries, newest.id, server.id)[0]?.state !== "confirmed");
  const busy = servers.some((server) => ["queued", "running"].includes(deliveriesOf(deliveries, newest.id, server.id)[0]?.state ?? ""));
  return open.length > 0 && !busy ? { file: newest, servers: open } : undefined;
}

