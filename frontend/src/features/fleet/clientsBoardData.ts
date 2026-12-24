import { serverReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { releaseReaders } from "@/components/layout/navigation";
import { useGetReleasesQuery } from "@/features/releases/releasesApi";
import { useGetFleetStatusQuery, type FleetRow } from "@/features/status/statusApi";

export type ColumnId = "client" | "stage" | "health" | "version" | "next" | "balance" | "support" | "updates" | "package" | "domain" | "created";

interface ColumnSpec { id: ColumnId; menu: string; head: string; width: string; align?: "end"; locked?: boolean; soon?: boolean }

/** The columns in the board's order: the Columns menu lists them in this order and the grid uses these widths. */
export const COLUMNS: ColumnSpec[] = [
  { id: "client", menu: "Client", head: "Client", width: "minmax(0,1.3fr)", locked: true },
  { id: "stage", menu: "Stage", head: "Stage", width: "62px" },
  { id: "health", menu: "Health", head: "Health", width: "92px" },
  { id: "version", menu: "Version", head: "Version", width: "64px" },
  { id: "next", menu: "Next step", head: "Next step", width: "minmax(0,1.5fr)" },
  { id: "balance", menu: "Balance due", head: "Balance due", width: "108px", align: "end" },
  { id: "support", menu: "Support policy", head: "Support", width: "90px" },
  { id: "updates", menu: "Updates allowed", head: "Updates", width: "84px" },
  { id: "package", menu: "Package", head: "Package", width: "90px", soon: true },
  { id: "domain", menu: "Domain", head: "Domain", width: "minmax(0,1fr)" },
  { id: "created", menu: "Created", head: "Created", width: "96px" },
];
export const DEFAULT_COLUMNS: ColumnId[] = ["client", "stage", "health", "version", "next", "balance", "support", "updates"];
export const ALL_IDS = COLUMNS.map((column) => column.id);
export const byId = (id: ColumnId) => COLUMNS.find((column) => column.id === id)!;

/** The table's grid: a checkbox (only for a person who may select), the shown columns in the chosen order, the row menu. */
export function gridOf(order: ColumnId[], shown: ColumnId[], selectable: boolean, skeleton = false): string {
  const cells = order.filter((id) => shown.includes(id)).map((id) => byId(id).width);
  return [selectable ? "22px" : null, ...cells, skeleton ? null : "30px"].filter(Boolean).join(" ");
}


export interface FilterDraft { stage: string; status: string; support_policy: string; kind: string }

/** How many of the menu's filters are on: the same four the URL keeps. */
export const activeFilters = (values: FilterDraft) => [values.stage, values.status, values.support_policy, values.kind].filter(Boolean).length;


/** Every server's monitoring state in one request, as each client's health and version. Without a server reader nothing is asked. */
export function useFleetByClient() {
  const me = useMe();
  const allowed = serverReaders.some((key) => hasPermission(me, key));
  const query = useGetFleetStatusQuery({ state: "", client: "", provider: "" }, { skip: !allowed });
  const rows = query.currentData?.results;
  const byClient = new Map<string, FleetRow[]>();
  for (const row of rows ?? []) if (row.client_id) byClient.set(row.client_id, [...(byClient.get(row.client_id) ?? []), row]);
  return { allowed, loaded: Boolean(rows), byClient };
}
export type Fleet = ReturnType<typeof useFleetByClient>;


/** The newest published, not withdrawn, not pre-release tag (releases readers); null when unknown. */
export function useLatestRelease(): string | null {
  const me = useMe();
  const allowed = releaseReaders.some((key) => hasPermission(me, key));
  const rows = useGetReleasesQuery({ search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1 }, { skip: !allowed }).currentData?.results;
  const good = (rows ?? []).filter((release) => !release.withdrawn && !release.prerelease);
  good.sort((a, b) => (b.published_at ?? b.first_seen_at).localeCompare(a.published_at ?? a.first_seen_at));
  return good[0]?.tag ?? null;
}
