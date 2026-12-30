import { Library } from "lucide-react";
import { useState } from "react";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { LabeledSelect } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Amount, Mono } from "@/features/finance/expenses/bits";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable, PlusMark, RowMenu } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CatalogEntrySheet } from "./CatalogEntrySheet";
import { type CatalogEntry, type CatalogList, MASCULINE, useGetCatalogsQuery } from "./catalogsApi";
import { currencyFullLabel } from "./currencies";

const LISTS: { value: CatalogList; label: string; noun: string; add: string; empty: string }[] = [
  { value: "providers", label: "Providers · section", noun: "Provider · section", add: "Add provider", empty: "No providers yet" },
  { value: "plans", label: "Plans · section", noun: "Plan · section", add: "Add plan", empty: "No plans for this provider yet" },
  { value: "regions", label: "Regions · section", noun: "Region · section", add: "Add region", empty: "No regions for this provider yet" },
  { value: "os_images", label: "OS images · section", noun: "OS image · section", add: "Add OS image", empty: "No OS images yet" },
  { value: "currencies", label: "Currencies · section", noun: "Currency", add: "Add currency", empty: "No currencies yet" },
];

const PLAN_COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_70px_90px_90px_130px_100px_40px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const PLAN_COLS_NO_PRICE = "min-[760px]:grid-cols-[minmax(0,1fr)_70px_90px_90px_100px_40px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_100px_100px_40px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const COLS_NO_COUNT = "min-[760px]:grid-cols-[minmax(0,1fr)_100px_40px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const MID = "max-[760px]:hidden";

/**
 * Settings, Catalogs (Screen 4): the providers, plans, regions and OS images the server forms offer and the currencies
 * every money form offers, for servers.manage; a plan's price is for servers.costs. Nothing is deleted: an entry is hidden.
 */
export function CatalogsPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const prices = hasPermission(me, "servers.costs");
  const [wanted, setList] = useUrlFilter("list", "plans");
  const catalogs = useGetCatalogsQuery();
  const data = catalogs.currentData;
  const lists = LISTS.filter((item) => (item.value !== "os_images" && item.value !== "currencies") || data?.[item.value]);
  const list = lists.find((item) => item.value === wanted) ?? lists[1]!;
  const providers = data?.providers ?? [];
  const [chosen, setChosen] = useUrlFilter("provider", "");
  const provider = providers.find((item) => item.id === chosen) ?? providers.find((item) => item.is_default) ?? providers[0];
  const ofProvider = list.value === "plans" || list.value === "regions";
  const all = data?.[list.value] ?? [];
  const rows = ofProvider ? all.filter((item) => item.provider === provider?.id) : all;
  // the sheet: "new", an entry's id, or closed
  const [editing, setEditing] = useState<string | null>(null);
  const edited = rows.find((item) => item.id === editing);
  const keys = useListKeys({ count: rows.length, onOpen: (index) => { const item = rows[index]; if (item) setEditing(item.id); } });
  const plans = list.value === "plans";
  const currencies = list.value === "currencies";
  const cols = plans ? (prices ? PLAN_COLS : PLAN_COLS_NO_PRICE) : currencies ? COLS_NO_COUNT : COLS;
  const needsProvider = ofProvider && !provider;

  const badge = (item: CatalogEntry) => item.is_active
    ? <StatusBadge dot tone="ok">{fill(MASCULINE.has(list.value) ? "Shown · rule" : "Shown · state")}</StatusBadge>
    : <StatusBadge>{fill(MASCULINE.has(list.value) ? "Hidden · rule" : "Hidden · state")}</StatusBadge>;

  return (
    <SettingsFrame at="/catalogs" title={fill("Catalogs")} sub={fill(currencies ? "Every form with money offers these. A hidden currency stays on the records that have it." : "The server forms offer these. Hidden entries stay on the servers that have them.")}
      action={data && !needsProvider && <Button type="button" onClick={() => setEditing("new")}><PlusMark />{fill(list.add)}</Button>}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <SegmentedControl label={fill("List shown")} value={list.value} onValueChange={setList} className="w-fit flex-wrap"
          options={lists.map((item) => ({
            value: item.value,
            label: <>{fill(item.label)}{data && <Mono className="ms-1.5 text-t3">{data[item.value]?.length}</Mono>}</>,
          }))} />
        {ofProvider && provider && (
          <LabeledSelect label={fill("Provider · section")} wrapperClassName="flex w-56 flex-col gap-1.5" value={provider.id} onValueChange={setChosen}
            options={providers.map((item) => ({ value: item.id, label: item.name }))} />
        )}
      </div>
      {data && !data.os_images && <p className="m-0 text-meta text-t3">{fill("The operating system is fixed by the platform: Ubuntu 24.04 LTS.")}</p>}
      {catalogs.isError ? <QueryError title={fill("Could not load the catalogs")} error={catalogs.error} retry={catalogs.refetch} />
        : !data ? <LoadingLine>{fill("Loading")}</LoadingLine>
          : needsProvider ? <EmptyBlock icon={Library} title={fill("Add a provider first")} text={fill("Plans and regions belong to a provider.")} />
            : !rows.length ? <EmptyBlock icon={Library} title={fill(list.empty)} text={fill(currencies ? "What you add here is offered in every form with money." : "What you add here is offered in the server forms.")} /> : (
              <ListTable label={fill(list.label)} cols={cols} head={plans
                ? <><Head>{fill(list.noun)}</Head><Head>{fill("vCPU")}</Head><Head>{fill("RAM")}</Head><Head>{fill("Disk")}</Head>{prices && <Head>{fill("Cost / month")}</Head>}<Head>{fill("Status")}</Head><Head /></>
                : <><Head>{fill(list.noun)}</Head>{!currencies && <Head>{fill("Servers")}</Head>}<Head>{fill("Status")}</Head><Head /></>}>
                {rows.map((item, index) => {
                  const props = keys.rowProps(index);
                  return (
                    <ListRow key={item.id} tall cols={cols} active={props.selected} rowRef={props.rowRef} onOpen={() => setEditing(item.id)}>
                      <span role="rowheader" className="flex min-w-0 flex-wrap items-center gap-2">
                        <bdi className={cn("min-w-0 truncate text-[13.5px] font-semibold", item.is_active ? "text-t1" : "text-t3", currencies && "font-sans")}>{currencies ? currencyFullLabel(item.name, language) : item.name}</bdi>
                        {item.is_default && <StatusBadge>{fill("Default · state")}</StatusBadge>}
                        {!item.is_active && <span className="min-[760px]:hidden">{badge(item)}</span>}
                      </span>
                      {plans ? (
                        <>
                          <span role="cell" className={MID}><Mono className="text-[13px] text-t1">{item.vcpu}</Mono></span>
                          <span role="cell" className={MID}><Mono className="text-[13px] text-t1">{`${(item.ram_mb ?? 0) / 1024} GB`}</Mono></span>
                          <span role="cell" className={MID}><Mono className="text-[13px] text-t1">{`${item.disk_gb} GB`}</Mono></span>
                          {prices && (
                            <span role="cell" className={cn("text-[13px] text-t1", MID)}>
                              {item.monthly_price_minor === null || item.monthly_price_minor === undefined || !item.currency ? <span className="text-t3">—</span> : <Amount minor={item.monthly_price_minor} currency={item.currency} />}
                            </span>
                          )}
                        </>
                      ) : !currencies && <span role="cell" className={MID}><Mono className="text-[13px] text-t1">{item.servers}</Mono></span>}
                      <span role="cell" className={MID}>{badge(item)}</span>
                      <RowMenu of={item.name}>
                        <DropdownMenuItem onSelect={() => setEditing(item.id)}>{fill("Edit · section")}</DropdownMenuItem>
                      </RowMenu>
                    </ListRow>
                  );
                })}
              </ListTable>
            )}
      {editing && (editing === "new" || edited) && (
        <CatalogEntrySheet key={editing} list={list.value} entry={edited} listed={all.map((item) => item.name)} provider={ofProvider ? provider : undefined} prices={prices} onClose={() => setEditing(null)} />
      )}
    </SettingsFrame>
  );
}
