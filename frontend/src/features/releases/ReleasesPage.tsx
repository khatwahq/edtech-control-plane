import { Info, PackageCheck, RefreshCw, ShieldAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterForm, type FilterField } from "@/components/ui/filter-form";
import { FormError } from "@/components/ui/input";
import { Pager } from "@/components/ui/pager";
import { QueryError } from "@/components/ui/query-error";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";

import {
  type Release, useCheckReleasesNowMutation, useGetPollStateQuery, useGetReleaseQuery, useGetReleasesQuery, useSetWithdrawnMutation,
} from "./releasesApi";
import { pollErrorSentence } from "./pollErrors";

const FILTERS = ["search", "prerelease", "withdrawn", "integrity_alert"] as const;
const yesNo = (any: string, yes: string, no: string): [string, string][] => [["", any], ["true", yes], ["false", no]];
const FIELDS: FilterField<(typeof FILTERS)[number]>[] = [
  { name: "search", label: "Search", kind: "search", placeholder: "Tag" },
  { name: "prerelease", label: "Pre-release", kind: "select", options: yesNo("Releases and pre-releases", "Pre-releases only", "Releases only") },
  { name: "withdrawn", label: "Withdrawn", kind: "select", options: yesNo("Withdrawn or not", "Withdrawn only", "Not withdrawn") },
  { name: "integrity_alert", label: "Integrity alert", kind: "select", options: yesNo("With or without an alert", "With an integrity alert", "Without an alert") },
];


const INTEGRITY_TEXT =
  "This tag moved to a different commit after it was first recorded. The commit shown is the one first seen; the tag now " +
  "points somewhere else. Treat this release as untrusted and do not deploy it: ask the platform owners why the tag moved.";

function When({ value, empty = "Never" }: { value: string | null; empty?: string }) {
  if (!value) return <>{empty}</>;
  const moment = new Date(value);
  return Number.isNaN(moment.getTime()) ? <>—</> : <time dateTime={value}>{moment.toLocaleString()}</time>;
}

/** Seconds left until `until`, ticking once a second while there are any. */
function useCountdown() {
  const [until, setUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (until <= Date.now()) return;
    const timer = setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= until) clearInterval(timer);
    }, 1000);
    return () => clearInterval(timer);
  }, [until]);
  return {
    left: Math.max(0, Math.ceil((until - now) / 1000)),
    start(seconds: number) {
      const at = Date.now();
      setNow(at);
      setUntil(at + seconds * 1000);
    },
  };
}

function CheckNow() {
  const [check, state] = useCheckReleasesNowMutation();
  const [error, setError] = useState<string | null>(null);
  const cooldown = useCountdown();

  async function run() {
    setError(null);
    const result = await check();
    if (!result.error) {
      const { new: added, alerts } = result.data;
      toast.success(`Checked: ${added} new ${added === 1 ? "release" : "releases"}${alerts ? `, ${alerts} integrity ${alerts === 1 ? "alert" : "alerts"}` : ""}.`);
      return;
    }
    const failure = result.error as Partial<ApiError>;
    if (failure.status === 429) {
      // The server's cooldown: wait as long as it says (60 s if it did not say), no automatic retry.
      cooldown.start(failure.retry_after ?? 60);
      return;
    }
    setError(pollErrorSentence(failure.code) ?? describeApiError(failure));
  }

  const waiting = cooldown.left > 0;
  return (
    <div className="space-y-2">
      <Button variant="secondary" disabled={state.isLoading || waiting} onClick={() => void run()}>
        <RefreshCw aria-hidden="true" className="h-4 w-4" />
        {waiting ? `Check again in ${cooldown.left} s` : state.isLoading ? "Checking…" : "Check now"}
      </Button>
      {waiting && <p role="status" className="text-caption text-ink-muted">Releases were checked a moment ago; checking again is possible when the countdown ends.</p>}
      <FormError message={error} />
    </div>
  );
}

function PollBanner({ canCheck }: { canCheck: boolean }) {
  const poll = useGetPollStateQuery();
  if (poll.isError) return <FormError message={`Could not read the release check's state: ${describeApiError(poll.error)}`} />;
  const state = poll.currentData;
  if (!state) return <div role="status" aria-label="Loading the release check's state"><Spinner /></div>;
  const failing = Boolean(state.last_error_code);
  return (
    <section aria-label="Release checks" className={`flex flex-wrap items-start justify-between gap-4 rounded-card border p-4 ${failing ? "border-warning bg-warning-soft" : "border-border bg-surface"}`}>
      <dl className="grid gap-x-6 gap-y-1 text-label sm:grid-cols-2">
        <dt className="text-ink-muted">Last successful check</dt><dd><When value={state.last_success_at} /></dd>
        <dt className="text-ink-muted">Last attempt</dt><dd><When value={state.last_attempt_at} /></dd>
        <dt className="text-ink-muted">Failures in a row</dt><dd>{state.consecutive_failures}</dd>
        <dt className="text-ink-muted">Releases recorded</dt><dd>{state.releases_seen}</dd>
        {failing && <>
          <dt className="text-ink-muted">Last error</dt>
          <dd>{pollErrorSentence(state.last_error_code) ?? "The last check failed."}</dd>
        </>}
      </dl>
      {canCheck && <CheckNow />}
    </section>
  );
}

function ReleaseSheet({ id, canManage, close, returnFocus }: { id: string; canManage: boolean; close: () => void; returnFocus: () => void }) {
  const { currentData: release, error, refetch } = useGetReleaseQuery(id);
  const [setWithdrawn] = useSetWithdrawnMutation();
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent variant="sheet" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <DialogTitle className="break-words pe-8" dir="ltr">{release?.tag ?? "Release details"}</DialogTitle>
        <DialogDescription>A record of a platform release, read from GitHub.</DialogDescription>
        {error ? <QueryError title="Could not load this release" error={error} retry={refetch} /> : !release ? <Spinner /> : (
          <div className="mt-4 space-y-4">
            {release.integrity_alert && (
              <div role="alert" className="flex items-start gap-2 rounded-control border border-error bg-error-soft p-3 text-label text-ink">
                <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-error" />
                <div><p className="font-semibold text-error">Integrity alert</p><p>{INTEGRITY_TEXT}</p></div>
              </div>
            )}
            <dl className="divide-y divide-border text-label">
              {([
                ["First commit seen", <code key="sha" dir="ltr" className="break-all">{release.commit_sha}</code>],
                ["Published", <When key="published" value={release.published_at} empty="—" />],
                ["First recorded", <When key="seen" value={release.first_seen_at} empty="—" />],
                ["Kind", release.prerelease ? "Pre-release" : "Release"],
                ["Withdrawn", release.withdrawn ? "Yes" : "No"],
                // Shown as text, not a link: the panel makes no requests to, and offers no navigation to, another site.
                ["On GitHub", <span key="url" dir="ltr" className="break-all">{release.html_url || "—"}</span>],
                ["Version", release.version],
              ] as [string, React.ReactNode][]).map(([label, value]) => (
                <div key={label} className="grid grid-cols-3 gap-2 py-1.5">
                  <dt className="text-ink-muted">{label}</dt><dd className="col-span-2 text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            {canManage && (release.withdrawn ? (
              <ConfirmAction
                trigger="Restore" title={`Restore ${release.tag}?`} confirmLabel="Restore release" success="Release restored."
                description={<p>The release is listed as not withdrawn again. It is still a record only{release.integrity_alert ? ", and its integrity alert stays" : ""}.</p>}
                version={release.version} run={(version) => setWithdrawn({ id: release.id, version, withdrawn: false })}
              />
            ) : (
              <ConfirmAction
                trigger="Withdraw" danger title={`Withdraw ${release.tag}?`} confirmLabel="Withdraw release" success="Release withdrawn."
                description={<p>A withdrawn release is marked as one that must not be used. The record is kept, and it can be restored.</p>}
                version={release.version} run={(version) => setWithdrawn({ id: release.id, version, withdrawn: true })}
              />
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Releases (decision 18): recorded from GitHub, filters in the URL, the poll's state and an on-demand check. */
export function ReleasesPage() {
  const me = useMe();
  const canManage = hasPermission(me, "releases.manage");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("release", "");
  const releases = useGetReleasesQuery({ ...values, page });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const rows: Release[] = Array.isArray(releases.currentData?.results) ? releases.currentData.results : [];
  const filtered = FILTERS.some((name) => values[name]);

  return (
    <section className="space-y-5">
      <h1 ref={heading} tabIndex={-1} className="text-h3 font-semibold text-ink">Releases</h1>
      <div role="note" className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3 text-label text-ink">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
        <p>
          Releases are recorded only. Nothing on this page is trusted for deployment yet: that needs the signed release
          manifest, which comes later. A release listed here is not a statement that it is safe to deploy.
        </p>
      </div>
      <PollBanner canCheck={canManage} />
      <FilterForm key={JSON.stringify(values)} label="Filter releases" fields={FIELDS} values={values} apply={apply} />
      {releases.isError ? <QueryError title="Could not load releases" error={releases.error} retry={releases.refetch} />
        : !releases.currentData ? <TableSkeleton label="Loading releases" />
        : !rows.length ? <EmptyState icon={PackageCheck} title={filtered ? "No matching releases" : "No releases recorded yet"} />
        : (
          <>
            <div className="overflow-x-auto rounded-card border border-border bg-surface">
              <table aria-label="Releases" className="w-full text-start text-label text-ink">
                <thead className="bg-surface-soft text-ink-muted-on-soft"><tr>
                  {["Tag", "Published", "Kind", "State", "First commit seen"].map((label) =>
                    <th key={label} scope="col" className="px-4 py-3 text-start font-medium">{label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-border">{rows.map((release) => (
                  <tr key={release.id} className={release.integrity_alert ? "bg-error-soft" : undefined}>
                    <th scope="row" className="px-4 py-3 text-start font-medium">
                      <button type="button" dir="ltr" className="text-start text-primary hover:underline" onClick={(event) => {
                        opener.current = event.currentTarget;
                        setSelected(release.id);
                      }}>{release.tag}</button>
                    </th>
                    <td className="px-4 py-3"><When value={release.published_at} empty="—" /></td>
                    <td className="px-4 py-3">{release.prerelease ? <Badge tone="info">Pre-release</Badge> : "Release"}</td>
                    <td className="space-x-1 px-4 py-3 rtl:space-x-reverse">
                      {release.integrity_alert && <span className="inline-flex items-center gap-1"><ShieldAlert aria-hidden="true" className="h-4 w-4 text-error" /><Badge tone="error">Integrity alert: tag moved</Badge></span>}
                      {release.withdrawn && <Badge tone="muted">Withdrawn</Badge>}
                      {!release.integrity_alert && !release.withdrawn && <Badge tone="muted">Recorded</Badge>}
                    </td>
                    <td className="px-4 py-3"><code dir="ltr">{release.commit_sha.slice(0, 12)}</code></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <Pager label="Release pages" page={page} count={releases.currentData.count} onPage={setPage}
              hasPrevious={Boolean(releases.currentData.previous)} hasNext={Boolean(releases.currentData.next)} />
          </>
        )}
      {selected && <ReleaseSheet key={selected} id={selected} canManage={canManage} close={() => setSelected("")}
        returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />}
    </section>
  );
}
