import { Boxes } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable, PlusMark, RowMenu } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { formatFeedTimeIn } from "@/lib/datetime";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel } from "./featureRules";
import { PackageArchive } from "./PackageArchive";
import { type Package, type PackageScope, useGetCatalogQuery, useGetPackagesQuery } from "./packagesApi";
import { UpdateClientsDialog } from "./UpdateClients";
import { modulesText, needText } from "./words";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_100px_100px_240px_130px_110px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const MID = "max-[760px]:hidden";

const packagePagePath = (id: string) => `/packages/${encodeURIComponent(id)}`;

function PackageBadge({ item }: { item: Package }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (item.archived) return <StatusBadge>{fill("Archived · section")}</StatusBadge>;
  if (!item.clients) return <StatusBadge>{fill("No clients")}</StatusBadge>;
  return item.outdated ? <StatusBadge dot tone="warn">{needText(item.outdated, language)}</StatusBadge> : <StatusBadge dot tone="ok">{fill("All up to date")}</StatusBadge>;
}

/**
 * Feature packages (Screen 33; design/phase-3.md §3.4): named sets of modules, for holders of features.manage. A package
 * opens in its editor; one with clients on an older version offers to move them.
 */
export function PackagesPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const [scope, setScope] = useUrlFilter("archived", "false");
  const tab: PackageScope = scope === "true" ? "true" : "false";
  const list = useGetPackagesQuery(tab);
  const catalog = useGetCatalogQuery().currentData?.features;
  const [updating, setUpdating] = useState<string | null>(null);
  const [archiving, setArchiving] = useState<Package | null>(null);
  const rows = list.currentData?.results ?? [];
  const open = (item: Package) => navigate(packagePagePath(item.id));
  const keys = useListKeys({ count: rows.length, onOpen: (index) => { const item = rows[index]; if (item) void open(item); } });
  const now = new Date();
  return (
    <SettingsFrame at="/packages" list="packages" title={fill("Packages")} sub={list.currentData && <Mono>{rows.length}</Mono>}
      action={<Button asChild><Link to="/packages/new"><PlusMark />{fill("New package")}</Link></Button>}>
      <SegmentedControl label={fill("Packages shown")} value={tab} onValueChange={setScope} className="w-fit"
        options={[{ value: "false", label: fill("Active · section") }, { value: "true", label: fill("Archived · section") }]} />
      {list.isError ? <QueryError title={fill("Could not load the packages")} error={list.error} retry={list.refetch} />
        : !list.currentData ? <LoadingLine>{fill("Loading")}</LoadingLine>
          : !rows.length ? <EmptyBlock icon={Boxes} title={fill(tab === "true" ? "No archived packages" : "No packages yet")} text={fill(tab === "true" ? "A package you archive waits here, and can be restored." : "Make the first one, then choose it for a client.")} /> : (
            <ListTable label={fill("Packages")} cols={COLS} head={<><Head>{fill("Package")}</Head><Head>{fill("Modules")}</Head><Head>{fill("Clients")}</Head><Head>{fill("Status")}</Head><Head>{fill("Last change")}</Head><Head /></>}>
              {rows.map((item, index) => {
                const props = keys.rowProps(index);
                const names = item.features.map((key) => fill(featureLabel(catalog, key))).join(language === "ar" ? "، " : ", ");
                return (
                  <ListRow key={item.id} tall cols={COLS} active={props.selected} rowRef={props.rowRef} onOpen={() => open(item)}>
                    <span role="rowheader" className="flex min-w-0 flex-col items-start gap-1.5">
                      <Link to={packagePagePath(item.id)} dir="auto" onClick={(event) => event.stopPropagation()} className="block w-fit max-w-full truncate text-[13.5px] font-semibold text-t1 hover:underline">{item.name}</Link>
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-t3 min-[760px]:hidden"><PackageBadge item={item} />{modulesText(item.features.length, language)}</span>
                    </span>
                    <span role="cell" className={MID}><TooltipProvider delayDuration={150}><Tooltip content={names}><span tabIndex={0}><Mono className="text-[13px] text-t1">{item.features.length}</Mono></span></Tooltip></TooltipProvider></span>
                    <span role="cell" className={MID}><Mono className="text-[13px] text-t1">{item.clients}</Mono></span>
                    <span role="cell" className={MID}><PackageBadge item={item} /></span>
                    <span role="cell" className={cn("text-[12.5px] text-t3", MID)}><DateText>{formatFeedTimeIn(item.updated_at, now, language)}</DateText></span>
                    <span className="flex items-center justify-end gap-1" onClick={(event) => event.stopPropagation()}>
                      {!item.archived && item.outdated > 0 ? <Button size="compact" variant="secondary" onClick={() => setUpdating(item.id)} aria-label={`${fill("Update all")}: ${item.name}`}>{fill("Update all")}</Button> : (
                        <RowMenu of={item.name}>
                          <DropdownMenuItem onSelect={() => open(item)}>{fill(item.archived ? "Open · section" : "Edit · section")}</DropdownMenuItem>
                          <DropdownMenuItem onSelect={() => setArchiving(item)}>{fill(item.archived ? "Restore · section" : "Archive · section")}</DropdownMenuItem>
                        </RowMenu>
                      )}
                    </span>
                  </ListRow>
                );
              })}
            </ListTable>
          )}
      {updating && <UpdateClientsDialog id={updating} onClose={() => setUpdating(null)} />}
      {archiving && <PackageArchive item={archiving} open onOpenChange={(next) => { if (!next) setArchiving(null); }} />}
    </SettingsFrame>
  );
}
