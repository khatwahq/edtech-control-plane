import { Info } from "lucide-react";
import { useRef } from "react";

import { DeploymentsIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { DeploymentsError } from "@/features/deployments/DeploymentsError";
import { DeploymentsFrame } from "@/features/deployments/DeploymentsFrame";
import { NewDeployment } from "@/features/deployments/NewDeployment";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { useAutoRetry } from "@/features/finance/expenses/useExpenseData";
import { Head, ListRow, ListTable, NotAllowed, RowMenu } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { formatInstantDayShortIn } from "@/lib/datetime";
import { useFilterSet, usePastTheEnd } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ReleaseChecks } from "./ReleaseChecks";
import { type Release, useGetReleasesQuery } from "./releasesApi";
import { ReleaseSheet } from "./ReleaseSheet";
import { releaseState } from "./releaseState";
import { clientsText } from "./words";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1.6fr)_100px_30px]";
const MID = "max-[760px]:hidden";
const PAGE_SIZE = 50;
const FILTERS = ["ready", "withdrawn", "integrity_alert"] as const;
const SHOWN = { all: {}, ready: { ready: "true" }, withdrawn: { withdrawn: "true" }, alert: { integrity_alert: "true" } } as const;
const NONE = { ready: "", withdrawn: "", integrity_alert: "" };
const ALERTS = { search: "", prerelease: "", withdrawn: "", integrity_alert: "true", page: 1, page_size: 1 };

/**
 * Releases (Screen 35): every release the panel read, whether it may be deployed, and who runs it. Nothing here is typed by
 * anyone: a release appears when the panel's check finds it. "Not safe" is offered once there is such a release.
 */
export function ReleasesPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("release", "");
  const opener = useRef<HTMLElement | null>(null);
  const list = useGetReleasesQuery({ search: "", prerelease: "", ...values, page, page_size: PAGE_SIZE });
  const unsafe = useGetReleasesQuery(ALERTS).currentData?.count ?? 0;
  const past = usePastTheEnd(list.error, page, setPage);
  const failed = list.isError && !past;
  useAutoRetry(failed, list.refetch);
  const data = list.isError ? undefined : list.currentData;
  const shown = values.integrity_alert ? "alert" : values.withdrawn ? "withdrawn" : values.ready ? "ready" : "all";
  const open = (release: Release, from?: HTMLElement | null) => {
    opener.current = from ?? null;
    setSelected(release.id);
  };
  return (
    <DeploymentsFrame current="releases" count={shown === "all" ? data?.count : undefined}>
      <div className="flex">
        <SegmentedControl label={fill("Which releases")} value={shown} onValueChange={(next) => apply({ ...NONE, ...SHOWN[next as keyof typeof SHOWN] })}
          options={[{ value: "all", label: fill("All") }, { value: "ready", label: fill("Ready · section") }, { value: "withdrawn", label: fill("Withdrawn · section") },
            ...(unsafe > 0 || shown === "alert" ? [{ value: "alert", label: fill("Not safe") }] : [])]} />
      </div>
      <p className="m-0 flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.6] text-t2">
        <Info aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-3.5 flex-none text-t3" />{fill("New releases show up here by themselves when Khatwa publishes them. Only ready ones can be deployed.")}
      </p>
      {failed ? <DeploymentsError onRetry={list.refetch} /> : !data ? <Loading /> : data.count === 0 ? (
        <EmptyBlock icon={DeploymentsIcon} title={fill(shown === "all" ? "No release yet" : "No release here")} text={fill(shown === "all" ? "The first one shows here after the panel's next check." : "No release is in this state now.")} />
      ) : (
        <ListTable label={fill("Releases")} cols={COLS}
          head={<><Head>{fill("Version · section")}</Head><Head>{fill("Date")}</Head><Head>{fill("Status")}</Head><Head>{fill("Clients on it")}</Head><Head /><Head /></>}
          foot={data.next || page > 1 ? (
            <>
              <span>{fill("{from} to {to} of {total}", { from: (page - 1) * PAGE_SIZE + 1, to: (page - 1) * PAGE_SIZE + data.results.length, total: data.count })}</span>
              <span className="ms-auto flex gap-2">
                <Button size="compact" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>{fill("Previous")}</Button>
                <Button size="compact" variant="secondary" disabled={!data.next} onClick={() => setPage(page + 1)}>{fill("Next")}</Button>
              </span>
            </>
          ) : undefined}>
          {data.results.map((release) => {
            const { tone, word, why } = releaseState(release, false);
            const badge = <StatusBadge tone={tone} dot>{fill(word)}</StatusBadge>;
            const day = release.published_at ? <DateText>{formatInstantDayShortIn(release.published_at, language)}</DateText> : "—";
            return (
              <ListRow key={release.id} cols={COLS} tall onOpen={() => open(release)}>
                <span role="rowheader" className="flex min-w-0 flex-col items-start gap-1 font-normal">
                  <Button variant="bare" size="bare" onClick={(event) => { event.stopPropagation(); open(release, event.currentTarget); }} className="rounded-sm hover:underline"><Mono className="text-[13px] font-semibold text-t1">{release.tag}</Mono></Button>
                  <span className="flex flex-wrap gap-x-1.5 text-[12px] text-t3 min-[760px]:hidden">{day}{release.clients_count ? <span>{clientsText(release.clients_count, language)}</span> : null}</span>
                </span>
                <span role="cell" className={cn("text-[12.5px] text-t3", MID)}>{day}</span>
                <span role="cell">{why ? <NotAllowed why={fill(why)}>{badge}</NotAllowed> : badge}</span>
                <span role="cell" className={cn("text-[13px] text-t2", MID)}>
                  {release.clients_count === undefined ? "—" : release.clients_count === 0 ? <span className="text-t3">{fill("No client yet")}</span>
                    : [clientsText(release.clients_count, language), (release.withdrawn || release.integrity_alert) && fill(release.clients_count === 1 ? "needs an update" : "need an update")].filter(Boolean).join(" · ")}
                </span>
                <span role="cell" className={MID} onClick={(event) => event.stopPropagation()}>{release.ready && <NewDeployment paused={false} release={release} />}</span>
                <RowMenu of={release.tag}><DropdownMenuItem onSelect={() => open(release)}>{fill("Release details")}</DropdownMenuItem></RowMenu>
              </ListRow>
            );
          })}
        </ListTable>
      )}
      <ReleaseChecks />
      {selected && <ReleaseSheet key={selected} id={selected} close={() => { setSelected(""); opener.current?.focus(); }} />}
    </DeploymentsFrame>
  );
}

function Loading() {
  const fill = useFilledBoardText();
  return (
    <>
      <LoadingLine>{fill("Loading releases…")}</LoadingLine>
      <div aria-hidden="true" className="rounded-xl border border-line px-1.5 py-2">
        {[0, 1, 2].map((index) => <div key={index} className="flex h-[50px] items-center gap-12 border-b border-line px-4 last:border-0"><Bar className="h-3 w-14" /><Bar className="h-3 w-16" /><Bar className="h-[18px] w-24" /><Bar className="ms-auto h-6 w-20" /></div>)}
      </div>
    </>
  );
}
