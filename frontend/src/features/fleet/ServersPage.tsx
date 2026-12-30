import { Loader2, Plus } from "lucide-react";
import { type ReactNode, useMemo, useRef } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { clientReaders } from "@/components/layout/navigation";
import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type FleetRow, useGetFleetStatusQuery } from "@/features/status/statusApi";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ClientsEmpty, ClientsError, DownloadIcon, SearchBox, SoonButton, StatusTabs } from "./ClientsBoard";
import { type ClientChoice, type Server, useGetClientChoicesQuery, useGetServersQuery } from "./fleetApi";
import { ServerEditor } from "./ServerForm";
import { ServerSheet } from "./ServerSheet";
import {
  HEALTHS, type ServerHealthWord, agoOf, certificateOf, healthNote, healthOf, matches, roleOf, serversOf, specsOf,
} from "./serversBoardData";

const FILTERS = ["search", "health", "role", "provider", "closed"] as const;
const EVERY = { state: "", client: "", provider: "" };
const REFRESH_MS = 60_000;

const HEALTH: Record<ServerHealthWord, { word: string; dot: string; note: string }> = {
  running: { word: "Running · state", dot: "bg-success", note: "text-t3" },
  warning: { word: "Warning", dot: "bg-warning", note: "text-warn-text" },
  down: { word: "Down · state", dot: "bg-bad", note: "text-bad" },
  maintenance: { word: "Maintenance", dot: "bg-t3", note: "text-t3" },
  unknown: { word: "Unknown", dot: "bg-t3", note: "text-t3" },
};
const ROLE = { production: "Production", staging: "Staging", none: "No client" } as const;
const CERT = { ok: "text-t2", warn: "font-medium text-warn-text", bad: "font-medium text-bad", none: "text-t3" } as const;

/** The board's six columns; under 1180 px the specs go, on a phone a row is the server and its health. */
const GRID = "grid grid-cols-[minmax(0,1.55fr)_104px_minmax(0,1.3fr)_minmax(0,1.45fr)_84px_118px] max-[1180px]:grid-cols-[minmax(0,1.55fr)_96px_minmax(0,1.3fr)_64px_100px] max-[640px]:grid-cols-[minmax(0,1fr)_124px] gap-x-3";
const WIDE = "max-[1180px]:hidden";
const MID = "max-[640px]:hidden";
const DASH = <span className="text-[12px] text-t3">—</span>;
const HEAD = "flex min-w-0 items-center whitespace-nowrap text-[12px] font-medium text-t3";

/** A server that left the fleet, in the fleet row's shape: nothing about it is watched any more. */
function closedRow(server: Server, client?: ClientChoice): FleetRow {
  return {
    id: server.id, label: server.label, client_id: server.client, client_name: server.client_name, stage: client?.stage ?? null, provider: server.provider,
    address: server.address, vcpu: server.vcpu, ram_mb: server.ram_mb, disk_gb: server.disk_gb, status: server.status, state: "unknown", since: null,
    version: server.installed_release_tag, cpu_pct: null, mem_pct: null, disk_pct: null, p95_ms: null, errors_5xx_pct: null, uptime_30d: null,
    last_report_at: null, report_fresh: false, alerts: { critical: 0, warning: 0, info: 0 }, features_days_left: null, certificate_days_left: null,
    renewal_date: server.renewal_date, worst: 0,
  };
}

function ServerRow({ row, now, to, state, closed }: { row: FleetRow; now: string; to: string; state?: object; closed?: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const health = HEALTH[healthOf(row)];
  const role = roleOf(row);
  const certificate = certificateOf(row.certificate_days_left, language);
  const specs = specsOf(row);
  return (
    <div role="row" className={cn(GRID, "relative min-h-[60px] items-center rounded-[10px] px-3.5 hover:bg-soft focus-within:bg-blue-tint focus-within:shadow-[inset_0_0_0_2px_var(--color-primary)] max-[640px]:py-2.5")}>
      <div role="cell" className="flex min-w-0 flex-col items-start gap-[3px]">
        <Link to={to} state={state} title={row.label} className="max-w-full outline-none after:absolute after:inset-0">
          <Mono className="block truncate text-[12.5px] font-medium text-t1 max-[640px]:whitespace-normal max-[640px]:wrap-anywhere ar:text-end">{row.label}</Mono>
        </Link>
        <span dir="auto" title={row.client_name ?? undefined} className="max-w-full truncate text-[12px] text-t3 max-[640px]:whitespace-normal max-[640px]:wrap-anywhere">{row.client_name ?? tx("No client")}</span>
        <span className="hidden items-center gap-2 max-[640px]:flex">
          {role !== "none" && <StatusBadge>{tx(ROLE[role])}</StatusBadge>}
          {row.version && <Mono className="text-[12px] text-t2">{row.version}</Mono>}
        </span>
      </div>
      <div role="cell" className={MID}>{role === "none" ? DASH : <StatusBadge>{tx(ROLE[role])}</StatusBadge>}</div>
      <div role="cell" className="flex min-w-0 flex-col gap-[5px]">
        {closed ? <span className="text-[12.5px] text-t3">{closed}</span> : (
          <>
            <span className="flex items-center gap-[7px] whitespace-nowrap text-[12.5px] text-t2"><span aria-hidden="true" className={cn("size-[7px] shrink-0 rounded-full", health.dot)} />{tx(health.word)}</span>
            <span className={cn("ps-3.5 text-[12px] ar:text-[12.5px]", health.note)}>{healthNote(row, now, language)}</span>
          </>
        )}
      </div>
      <div role="cell" className={cn("min-w-0", WIDE)}>{specs ? <Mono className="inline-block max-w-full truncate align-middle text-[12px] text-t2">{specs}</Mono> : DASH}</div>
      <div role="cell" className={MID}>{row.version ? <Mono className="inline-block max-w-full truncate align-middle text-[12px] text-t2">{row.version}</Mono> : DASH}</div>
      <div role="cell" className={cn("text-[12.5px] ar:text-[13px]", CERT[certificate.tone], MID)}>{certificate.text}</div>
    </div>
  );
}

function Table({ children, busy }: { children: ReactNode; busy?: boolean }) {
  const tx = useBoardText();
  return (
    <div role="table" aria-label={tx("Servers")} aria-busy={busy || undefined}>
      <div role="rowgroup"><div role="row" className={cn(GRID, "border-b border-line px-3.5 py-2.5", MID)}>
        <div role="columnheader" className={HEAD}>{tx("Server")}</div>
        <div role="columnheader" className={HEAD}>{tx("Role · section")}</div>
        <div role="columnheader" className={HEAD}>{tx("Health · section")}</div>
        <div role="columnheader" className={cn(HEAD, WIDE)}>{tx("Specs")}</div>
        <div role="columnheader" className={HEAD}>{tx("Version")}</div>
        <div role="columnheader" className={HEAD}>{tx("Certificate")}</div>
      </div></div>
      <div role="rowgroup" className="flex flex-col gap-0.5 pt-1">{children}</div>
    </div>
  );
}

const LOADING = ["78%", "64%", "72%", "58%", "68%"].map((width) => (
  <div key={width} role="row" className={cn(GRID, "h-[60px] items-center px-3.5")}>
    <Skeleton aria-hidden className="h-3 rounded-md" style={{ width }} />
    <Skeleton aria-hidden className={cn("h-[18px] w-[60px] rounded-[9px]", MID)} />
    <Skeleton aria-hidden className="h-3 w-16 rounded-md" />
    <Skeleton aria-hidden className={cn("h-3 w-28 rounded-md", WIDE)} />
    <Skeleton aria-hidden className={cn("h-3 w-[50px] rounded-md", MID)} />
    <Skeleton aria-hidden className={cn("h-3 w-16 rounded-md", MID)} />
  </div>
));

/**
 * Servers (panel v2 board "Servers list"): one row for each server of the fleet, the ones in trouble first. The whole
 * fleet comes in one answer, so the pills, the filters and the search work on it here; they live in the URL.
 */
export function ServersPage() {
  const me = useMe();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const canManage = hasPermission(me, "servers.manage");
  const readsClients = clientReaders.some((key) => hasPermission(me, key));
  const { values, apply } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("server", "");
  const location = useLocation();
  const navigate = useNavigate();
  const closed = values.closed === "true";
  /** The same list, filters and all, with this server's details open over it. */
  const detailsOf = (id: string) => {
    const query = new URLSearchParams(location.search);
    query.set("server", id);
    return `/servers?${query.toString()}`;
  };
  // details opened from a row are one step in the history: closing them takes that step back, so Back never repeats the list
  const closeDetails = () => ((location.state as { fromList?: boolean } | null)?.fromList ? void navigate(-1) : setSelected(""));
  const fleet = useGetFleetStatusQuery(EVERY, { pollingInterval: REFRESH_MS });
  const archived = useGetServersQuery({ search: "", status: "", provider: "", assigned: "", client: "", archived: "true", page: 1, page_size: 100 }, { skip: !closed });
  const ended = useGetServersQuery({ search: "", status: "decommissioned", provider: "", assigned: "", client: "", archived: "", page: 1, page_size: 100 }, { skip: !closed });
  const { currentData: choiceData } = useGetClientChoicesQuery();
  const choices = choiceData?.results;
  const clients = useMemo(() => (Array.isArray(choices) ? new Map(choices.map((client) => [client.id, client])) : undefined), [choices]);
  const heading = useRef<HTMLDivElement>(null);

  const data = fleet.data;
  const every = useMemo(() => data?.results ?? [], [data]);
  const now = data?.now ?? "";
  const source: { row: FleetRow; closed?: string }[] = closed
    ? [
      ...(ended.currentData?.results ?? []).map((server) => ({ row: closedRow(server, clients?.get(server.client ?? "")), closed: tx("Decommissioned") })),
      ...(archived.currentData?.results ?? []).map((server) => ({ row: closedRow(server, clients?.get(server.client ?? "")), closed: tx("Archived") })),
    ]
    : every.map((row) => ({ row }));
  // the pills count what the other filters leave, so each number is what a click on it shows
  const others = source.filter(({ row }) => matches(row, values.search) && (!values.role || roleOf(row) === values.role) && (!values.provider || row.provider === values.provider));
  const shown = closed || !values.health ? others : others.filter(({ row }) => healthOf(row) === values.health);
  const count = (health: ServerHealthWord) => others.filter(({ row }) => healthOf(row) === health).length;
  const pills = HEALTHS.filter((health) => health !== "unknown" || values.health === "unknown" || every.some((row) => healthOf(row) === "unknown"));

  const active = closed ? (archived.isError ? archived : ended) : fleet;
  const loading = closed ? !(archived.currentData && ended.currentData) && !active.isError : !data && !fleet.isError;
  const failed = active.isError;
  const total = source.length;
  // what this view holds: of the archived and the decommissioned only the first 100 each are listed, but all are counted
  const held = closed ? (archived.currentData && ended.currentData ? archived.currentData.count + ended.currentData.count : undefined) : data?.results.length;
  const clear = () => apply({ search: "", health: "", role: "", provider: "" });
  const terms = [
    values.health && tx(HEALTH[values.health as ServerHealthWord]?.word ?? values.health), values.role && tx(ROLE[values.role as keyof typeof ROLE] ?? values.role), values.provider, values.search && `"${values.search}"`,
  ].filter(Boolean).join(", ");
  const create = canManage && (
    <ServerEditor clients={readsClients && clients ? [...clients.values()] : undefined}
      trigger={<Button type="button"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("New server")}</Button>} />
  );

  return (
    <TooltipProvider delayDuration={150}>
      <section className="container flex min-w-0 flex-col gap-6 [line-height:normal]">
        <div ref={heading} tabIndex={-1} className="outline-none">
          <ListHeader title={tx("Servers")} count={held} actions={<><SoonButton><DownloadIcon />{tx("Export")}</SoonButton>{create}</>} />
        </div>
        {choiceData?.truncated && <p role="note" className="m-0 -mt-3 text-[12.5px] text-t3">{tx("Only the first 500 clients are listed when you choose a client.")}</p>}
        <div className="flex flex-wrap items-center gap-2">
          {!closed && (
            <div className="max-w-full overflow-x-auto"><StatusTabs label={tx("Health · section")} value={values.health} dim={loading} onChange={(health) => apply({ health })}
              tabs={[{ value: "", name: tx("All"), count: data ? others.length : undefined }, ...pills.map((health) => ({ value: health, name: tx(HEALTH[health].word), count: data ? count(health) : undefined }))]} /></div>
          )}
          <SelectField aria-label={tx("Role · section")} value={values.role} onValueChange={(role) => apply({ role })} className="h-8 w-[150px] rounded-md border-line-panel text-[13.5px]"
            options={[{ value: "", label: tx("Role: any") }, ...(Object.keys(ROLE) as (keyof typeof ROLE)[]).map((role) => ({ value: role, label: tx(ROLE[role]) }))]} />
          <SelectField aria-label={tx("Provider")} value={values.provider} onValueChange={(provider) => apply({ provider })} className="h-8 w-[160px] rounded-md border-line-panel text-[13.5px]"
            options={[{ value: "", label: tx("Provider: any") }, ...(data?.providers ?? []).map((provider) => ({ value: provider, label: provider }))]} />
          <SearchBox className="ms-auto w-[300px] max-sm:w-full" label={tx("Search by label, client or IP")} placeholder={tx("Search by label, client or IP")} value={values.search} onSearch={(search) => apply({ search })} />
        </div>
        {loading && <div role="status" className="-mb-3 flex items-center gap-2 text-[12.5px] text-t3"><Loader2 aria-hidden="true" className="size-3.5 animate-spin motion-reduce:animate-none" />{tx("Loading servers…")}</div>}
        {failed && (
          <ClientsError title={tx("We could not load the servers")} detail={closed ? (language === "ar" ? "" : describeApiError(active.error)) : tx("Trying again by itself every minute.")}
            text={!closed && data ? fill("Their state may be out of date. Showing the list from {when}. Your students are not affected.", { when: agoOf(now, new Date().toISOString(), language) }) : undefined}
            retry={() => { if (closed) { void archived.refetch(); void ended.refetch(); } else void fleet.refetch(); }} />
        )}
        {failed && !source.length ? null : !loading && !shown.length ? (
          total ? (
            <ClientsEmpty icon="search" title={tx("No server matches")} text={fill("Nothing matches {terms}. Clear the filters to see all {total}.", { terms, total: serversOf(total, language) })}
              actions={<Button type="button" variant="secondary" onClick={clear}>{tx("Clear filters")}</Button>} />
          ) : closed ? <ClientsEmpty icon="server" title={tx("No archived servers")} text={tx("A server you archive or decommission is kept here with its history.")} actions={null} />
            : <ClientsEmpty icon="server" title={tx("No servers yet")} text={tx("Create the first server for a client. Servers you create show up here by themselves.")} actions={create || null} />
        ) : (
          <div className={cn("rounded-xl border border-line p-1.5 pb-0", failed && "opacity-55")}>
            <Table busy={loading}>
              {loading ? LOADING : shown.map(({ row, closed: word }) => (
                <ServerRow key={row.id} row={row} now={now} closed={word}
                  to={word ? detailsOf(row.id) : `/fleet/servers/${encodeURIComponent(row.id)}/status`} state={word ? { fromList: true } : undefined} />
              ))}
            </Table>
            {closed && [archived, ended].some((list) => list.currentData?.next) && <p role="note" className="m-0 px-3.5 pt-2 text-[12.5px] text-t3">{tx("Only the first 100 of each kind are listed here, by name.")}</p>}
            {!loading && <div className="mt-1.5 border-t border-line px-3.5 py-3 text-[12.5px] text-t3">{fill(closed ? "{n} of {total}" : "{n} of {total} · click a row to open the server page", { n: shown.length, total: serversOf(held ?? total, language) })}</div>}
          </div>
        )}
        <Button type="button" variant="ghost" size="compact" className="-mt-3 self-start" onClick={() => apply({ closed: closed ? "" : "true", health: "", role: "", provider: "", search: "" })}>{tx(closed ? "Back to the servers" : "Archived and decommissioned")}</Button>
        {selected && (
          <ServerSheet key={selected} id={selected} clients={clients} readsClients={readsClients} close={closeDetails} returnFocus={() => heading.current?.focus()} />
        )}
      </section>
    </TooltipProvider>
  );
}
