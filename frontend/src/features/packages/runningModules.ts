import type { CatalogFeature } from "./packagesApi";
import type { Deliveries, FeatureFile } from "./signerApi";

/**
 * What the client's servers run now, as far as the panel knows it:
 * - `known`: the modules of the file a server confirmed;
 * - `none`: the panel never sent this client a file, and no server reports one;
 * - `unknown`: anything else (not loaded, a file sent and not confirmed, a file the panel does not have). It is never
 *   shown as "nothing runs": a set built on that would take away modules people use.
 */
export type Running = { state: "known"; modules: string[] } | { state: "none" } | { state: "unknown" };

const CONTROL = "suspended_mode"; // follows the client's status, never a module of a set

export function runningOf(deliveries: Deliveries | undefined, files: FeatureFile[] | undefined): Running {
  if (!deliveries || !files) return { state: "unknown" };
  if (deliveries.confirmed) {
    const file = files.find((one) => one.id === deliveries.confirmed!.file);
    return file ? { state: "known", modules: file.enabled.filter((key) => key !== CONTROL) } : { state: "unknown" };
  }
  const untouched = deliveries.results.length === 0 && deliveries.servers.every((server) => !server.reported && !server.on_mac_key);
  return { state: untouched ? "none" : "unknown" };
}

/**
 * The modules that only a newer file has: signed or sent after the confirmed one, still valid, and not confirmed. A
 * server may run it already or get it next, so taking such a module out of the set takes it away too.
 */
export function comingOf(deliveries: Deliveries | undefined, files: FeatureFile[] | undefined): string[] {
  if (!deliveries || !files) return [];
  const since = deliveries.confirmed?.version ?? -1;
  const confirmed = files.find((one) => one.id === deliveries.confirmed?.file)?.enabled ?? [];
  const newer = files.filter((file) => (file.state === "signed" || file.state === "delivered") && file.version > since && Date.parse(file.expires_at) > Date.now());
  return [...new Set(newer.flatMap((file) => file.enabled))].filter((key) => key !== CONTROL && !confirmed.includes(key));
}

/** The part of a running set that a person may choose; without the catalog (features.sign only) nothing is chosen here. */
export const choosableOf = (modules: string[], catalog: CatalogFeature[] | undefined) =>
  catalog ? catalog.filter((feature) => feature.choosable && modules.includes(feature.key)).map((feature) => feature.key) : modules;
