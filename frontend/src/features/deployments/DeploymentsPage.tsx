import { Clock } from "lucide-react";
import { useCallback } from "react";
import { Link, useNavigate } from "react-router";

import { useListKeys } from "@/components/ds/useListKeys";
import { DeploymentsIcon } from "@/components/layout/boardIcons";
import { releaseReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { useAutoRetry } from "@/features/finance/expenses/useExpenseData";
import { Head, Kpi, KpiStrip, ListRow, ListTable, NotAllowed, RowMenu } from "@/features/finance/page/parts";
import { type Server, useGetServersQuery } from "@/features/fleet/fleetApi";
import { newestOf, releaseState } from "@/features/releases/releaseState";
import { type Release, useGetReleasesQuery } from "@/features/releases/releasesApi";
import { useT } from "@/i18n";
import { formatInstantDayShortIn } from "@/lib/datetime";
import { useFilterSet, usePastTheEnd } from "@/lib/useFilterSet";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { STATE_INFO, type StateTone } from "./codes";
import { type Deployment, type DeploymentList, useGetDeploymentsQuery } from "./deploymentsApi";
import { DeploymentsError } from "./DeploymentsError";
import { DeploymentsFrame } from "./DeploymentsFrame";
import { NewDeployment } from "./NewDeployment";
import { dayText, whenText } from "./words";

const RELEASES = { search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1, page_size: 5 };
/** The newest one that may count as "latest", however many trial or withdrawn ones came after it. */
const LATEST = { ...RELEASES, prerelease: "false", withdrawn: "false", integrity_alert: "false", page_size: 1 };
const SERVERS = { status: "", provider: "", assigned: "", client: "", search: "", archived: "", page: 1, page_size: 200 };
const PAGE_SIZE = 20;
const IN_SERVICE = new Set(["provisioned", "ready", "maintenance"]);
const RELEASE_COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_30px]";
const HISTORY_COLS = "min-[760px]:grid-cols-[130px_90px_minmax(0,1.2fr)_minmax(0,1fr)_210px_30px] max-[760px]:grid-cols-[minmax(0,1fr)_24px]";
const MID = "max-[760px]:hidden";
const TONE: Record<StateTone, BadgeTone> = { good: "ok", warning: "warn", bad: "bad", waiting: "warn", running: "blue", neutral: "neutral" };

/**
 * Deployments (Screens 23 and 45): the newest releases, how many servers run them, and every deployment with its result.
 * The releases and the servers are other permissions: without them their figures and card are not here.
 */
export function DeploymentsPage() {
  const fill = useFilledBoardText();
  const me = useMe();
  const readsReleases = releaseReaders.some((key) => hasPermission(me, key));
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
  const { page, setPage } = useFilterSet([]);
  const list = useGetDeploymentsQuery({ page, page_size: PAGE_SIZE });
  const past = usePastTheEnd(list.error, page, setPage);
  const releases = useGetReleasesQuery(RELEASES, { skip: !readsReleases });
  const latest = useGetReleasesQuery(LATEST, { skip: !readsReleases });
  const servers = useGetServersQuery(SERVERS, { skip: !readsServers });
  const failed = (list.isError && !past) || releases.isError || latest.isError || servers.isError;
  const { refetch: again } = list;
  const { refetch: releasesAgain } = releases;
  const { refetch: latestAgain } = latest;
  const { refetch: serversAgain } = servers;
  const retry = useCallback(() => {
    if (list.isError) void again();
    if (releases.isError) void releasesAgain();
    if (latest.isError) void latestAgain();
    if (servers.isError) void serversAgain();
  }, [list.isError, releases.isError, latest.isError, servers.isError, again, releasesAgain, latestAgain, serversAgain]);
  useAutoRetry(failed, retry);

  const history = list.currentData;
  const loading = !failed && (!history || (readsReleases && !(releases.currentData && latest.currentData)) || (readsServers && !servers.currentData));
  // more servers than one answer holds: a count over a part of them would be wrong, so there is none
  const fleet = servers.currentData && !servers.currentData.next ? servers.currentData.results.filter((server) => IN_SERVICE.has(server.status) && !server.archived_at) : undefined;
  const newest = latest.currentData && newestOf(latest.currentData.results);
  const action = <NewDeployment paused={failed || loading} />;
  return (
    <DeploymentsFrame current="deployments" action={action}>
      {failed ? <DeploymentsError onRetry={retry} /> : loading ? <Loading /> : history && (
        <>
          <Figures history={history} readsReleases={readsReleases} newest={newest} servers={fleet} first={page === 1} />
          {releases.currentData && <ReleasesCard releases={releases.currentData.results} newest={newest} servers={fleet} />}
          {history.count === 0 ? (
            <EmptyBlock icon={Clock} title={fill("Nothing deployed yet")} text={fill("Every deployment, with its result, is listed here. Pick a ready release and a client to start the first one.")}>
              <NewDeployment paused={false} />
            </EmptyBlock>
          ) : <History data={history} page={page} setPage={setPage} />}
        </>
      )}
    </DeploymentsFrame>
  );
}

function Figures({ history, readsReleases, newest, servers, first }: { history: DeploymentList; readsReleases: boolean; newest?: Release; servers?: Server[]; first: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const now = new Date();
  const last = first ? history.results.find((row) => row.started_at) : undefined;
  const failures = history.summary.failed_30_days;
  const on = newest && servers ? servers.filter((server) => server.installed_release === newest.id).length : 0;
  const others = new Map<string, number>();
  for (const { installed_release: id, installed_release_tag: tag } of servers ?? []) if (tag && id !== newest?.id) others.set(tag, (others.get(tag) ?? 0) + 1);
  const behind = [...others.values()].reduce((sum, n) => sum + n, 0);
  const unknown = servers ? servers.length - on - behind : 0;
  const rest = [others.size === 1 ? fill("{n} on {tag}", { n: behind, tag: [...others.keys()][0]! }) : fill("{n} on other versions", { n: behind }), unknown > 0 && fill("{n} not recorded", { n: unknown })].filter(Boolean).join(" · ");
  const cards = [
    readsReleases && (
      <Kpi key="latest" label={fill("Latest release")} sub={!newest ? fill("No release is ready yet") : [fill(newest.ready ? "Ready · state" : "Not ready"), newest.published_at && formatInstantDayShortIn(newest.published_at, language)].filter(Boolean).join(" · ")}>
        {newest ? <bdi dir="ltr" className="font-sans">{newest.tag}</bdi> : "—"}
      </Kpi>
    ),
    newest && servers && (
      <Kpi key="servers" label={fill("Servers on latest")} tone={behind ? "warn" : on === servers.length && on > 0 ? "ok" : undefined}
        sub={servers.length === 0 ? fill("No server in service yet") : behind ? rest : on === servers.length ? fill("All of them") : fill("The rest have no version recorded")}>
        <bdi dir="ltr" className="font-sans">{on} / {servers.length}</bdi>
      </Kpi>
    ),
    // the last one that ran is on the first page only
    first && (
      <Kpi key="last" label={fill("Last deploy")} sub={last ? <bdi dir="ltr" className="font-sans">{last.server_label}</bdi> : fill("Nothing ran yet")}>
        {last ? dayText(last.started_at!, now, language) : "—"}
      </Kpi>
    ),
    <Kpi key="failed" label={fill("Failed · 30 days")} tone={failures ? "bad" : history.count ? "ok" : undefined}
      sub={failures ? fill("Open one to see what happened") : history.count ? fill("None failed") : fill("Nothing deployed yet")}>
      {failures}
    </Kpi>,
  ].filter(Boolean);
  return <KpiStrip>{cards}</KpiStrip>;
}

function ReleasesCard({ releases, newest, servers }: { releases: Release[]; newest?: Release; servers?: Server[] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  if (releases.length === 0) return <EmptyBlock icon={DeploymentsIcon} title={fill("No release is ready yet")} text={fill("New releases show up here by themselves when Khatwa publishes them. Only ready ones can be deployed.")} />;
  const open = (release: Release) => void navigate(`/releases?release=${encodeURIComponent(release.id)}`);
  return (
    <section aria-label={fill("Releases")} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex items-center gap-2.5">
        <h2 className="m-0 text-[14.5px] font-semibold text-t1">{fill("Releases")}</h2>
        <Link to="/releases" className="ms-auto rounded-sm text-[12.5px] font-medium text-t2 hover:text-t1 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{fill("All releases")}</Link>
      </div>
      <ListTable label={fill("Releases")} cols={RELEASE_COLS} head={<><Head>{fill("Release")}</Head><Head>{fill("Date")}</Head><Head>{fill("Servers")}</Head><Head>{fill("Status")}</Head><Head /></>}>
        {releases.map((release) => {
          const { tone, word, why } = releaseState(release, release.id === newest?.id);
          const badge = <StatusBadge tone={tone} dot>{fill(word)}</StatusBadge>;
          return (
            <ListRow key={release.id} cols={RELEASE_COLS} onOpen={() => open(release)}>
              <span role="rowheader"><Mono className="text-[13px] font-semibold text-t1">{release.tag}</Mono></span>
              <span role="cell" className={cn("text-[12.5px] text-t3", MID)}>{release.published_at ? <DateText>{formatInstantDayShortIn(release.published_at, language)}</DateText> : "—"}</span>
              <span role="cell" className={MID}>{servers ? <Mono className="text-[12.5px] text-t1">{servers.filter((server) => server.installed_release === release.id).length}</Mono> : <span className="text-t3">—</span>}</span>
              <span role="cell">{why ? <NotAllowed why={fill(why)}>{badge}</NotAllowed> : badge}</span>
              <RowMenu of={release.tag}><DropdownMenuItem onSelect={() => open(release)}>{fill("Release details")}</DropdownMenuItem></RowMenu>
            </ListRow>
          );
        })}
      </ListTable>
    </section>
  );
}

function History({ data, page, setPage }: { data: DeploymentList; page: number; setPage: (page: number) => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const now = new Date();
  const rows = data.results;
  const open = (row: Deployment) => void navigate(`/deployments/${encodeURIComponent(row.id)}`);
  const keys = useListKeys({ count: rows.length, onOpen: (index) => open(rows[index]!) });
  const from = (page - 1) * PAGE_SIZE + 1;
  return (
    <section aria-label={fill("Deployment history")} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <h2 className="m-0 text-[14.5px] font-semibold text-t1">{fill("Deployment history")}</h2>
      <ListTable label={fill("Deployment history")} cols={HISTORY_COLS}
        head={<><Head>{fill("When · section")}</Head><Head>{fill("Release")}</Head><Head>{fill("Server")}</Head><Head>{fill("By")}</Head><Head>{fill("Result")}</Head><Head /></>}
        foot={data.next || page > 1 ? (
          <>
            <span>{fill("{from} to {to} of {total}", { from, to: from + rows.length - 1, total: data.count })}</span>
            <span className="ms-auto flex gap-2">
              <Button size="compact" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>{fill("Previous")}</Button>
              <Button size="compact" variant="secondary" disabled={!data.next} onClick={() => setPage(page + 1)}>{fill("Next")}</Button>
            </span>
          </>
        ) : undefined}>
        {rows.map((row, index) => {
          const state = STATE_INFO[row.state];
          const props = keys.rowProps(index);
          const badge = <StatusBadge tone={state ? TONE[state.tone] : "neutral"} dot>{fill(state?.label ?? "Unknown")}</StatusBadge>;
          return (
            <ListRow key={row.id} cols={HISTORY_COLS} active={props.selected} rowRef={props.rowRef} onOpen={() => open(row)}>
              <span role="cell" className={cn("text-[12.5px] text-t3", MID)}><DateText>{whenText(row.created_at, now, language)}</DateText></span>
              <span role="cell" className={MID}><Mono className="text-[12.5px] text-t1">{row.tag}</Mono></span>
              <span role="rowheader" className="flex min-w-0 flex-col gap-1 font-normal">
                <Link to={`/deployments/${encodeURIComponent(row.id)}`} onClick={(event) => event.stopPropagation()} dir="ltr" title={row.server_label} className="block w-fit max-w-full truncate rounded-sm font-mono text-[12.5px] text-t1 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{row.server_label}</Link>
                <span className="flex gap-1.5 text-[12px] text-t3 min-[760px]:hidden"><Mono>{row.tag}</Mono><DateText>{whenText(row.created_at, now, language)}</DateText></span>
                <span className="min-[760px]:hidden">{badge}</span>
              </span>
              <span role="cell" dir="auto" title={row.requested_by} className={cn("block w-fit max-w-full truncate text-[13px] text-t2", MID)}>{row.requested_by_name || row.requested_by}</span>
              <span role="cell" className={MID}>{badge}</span>
              <RowMenu of={`${row.tag} ${row.server_label}`}><DropdownMenuItem onSelect={() => open(row)}>{fill("Open this deployment")}</DropdownMenuItem></RowMenu>
            </ListRow>
          );
        })}
      </ListTable>
    </section>
  );
}

/** The page's shape while everything loads together, so nothing jumps. */
function Loading() {
  const fill = useFilledBoardText();
  return (
    <>
      <LoadingLine>{fill("Loading releases…")}</LoadingLine>
      <KpiStrip>{[0, 1, 2, 3].map((index) => <div key={index} aria-hidden="true" className="flex flex-1 flex-col gap-[9px] py-3.5"><Bar className="h-2.5 w-20" /><Bar className="h-6 w-[70px]" /><Bar className="h-2.5 w-[110px]" /></div>)}</KpiStrip>
      <div aria-hidden="true" className="rounded-xl border border-line px-1.5 py-2">
        {["w-[420px]", "w-[330px]", "w-[372px]"].map((width) => <div key={width} className="flex h-12 items-center gap-12 border-b border-line px-4 last:border-0"><Bar className="h-3 w-14" /><Bar className="h-3 w-14" /><Bar className={cn("h-3 max-w-[30%]", width)} /><Bar className="ms-auto h-[18px] w-[70px]" /></div>)}
      </div>
    </>
  );
}
