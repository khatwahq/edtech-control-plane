import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { SheetContent } from "@/components/ui/sheet";
import { Info, RefreshCw, ShieldAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { formatExact } from "@/lib/datetime";

import { useAppDispatch } from "@/app/hooks";

import { MIRROR_POLL_MS, mirrorActive } from "./mirrorState";
import { MirrorBadge, ReleaseMirror } from "./ReleaseMirror";
import {
  type Release,
  releasesApi,
  useCheckReleasesNowMutation,
  useGetPollStateQuery,
  useGetReleaseQuery,
  useGetReleasesQuery,
  useSetWithdrawnMutation,
} from "./releasesApi";
import { pollErrorSentence } from "./pollErrors";
import { ReleaseRebuilds } from "./ReleaseRebuilds";

const FILTERS = [
  "search",
  "prerelease",
  "withdrawn",
  "integrity_alert",
] as const;
type FilterName = (typeof FILTERS)[number];
const FILTER_GROUPS: FilterGroup<Exclude<FilterName, "search">>[] = [
  {
    title: "Kind",
    fields: [
      {
        name: "prerelease",
        label: "Pre-release",
        placeholder: "Releases and pre-releases",
        options: [
          ["true", "Pre-releases only"],
          ["false", "Releases only"],
        ],
      },
    ],
  },
  {
    title: "Withdrawn",
    fields: [
      {
        name: "withdrawn",
        label: "Withdrawn",
        placeholder: "Withdrawn or not",
        options: [
          ["true", "Withdrawn only"],
          ["false", "Not withdrawn"],
        ],
      },
    ],
  },
  {
    title: "Integrity alert",
    fields: [
      {
        name: "integrity_alert",
        label: "Integrity alert",
        placeholder: "With or without an alert",
        options: [
          ["true", "With an integrity alert"],
          ["false", "Without an alert"],
        ],
      },
    ],
  },
];

/** The pills: each one is a combination of the withdrawn and integrity-alert filters, as the API filters them. */
const TABS = [
  { value: "all", name: "All", filter: { withdrawn: "", integrity_alert: "" } },
  {
    value: "withdrawn",
    name: "Withdrawn",
    filter: { withdrawn: "true", integrity_alert: "" },
  },
  {
    value: "alert",
    name: "Integrity alert",
    filter: { withdrawn: "", integrity_alert: "true" },
  },
] as const;

/** One pill's count: the same search and filters with that pill's combination, one row (the server's `count`). */
function useTabCount(
  values: Record<FilterName, string>,
  filter: { withdrawn: string; integrity_alert: string },
) {
  return useGetReleasesQuery({ ...values, ...filter, page: 1, page_size: 1 })
    .currentData?.count;
}

const INTEGRITY_TEXT =
  "This tag moved to a different commit after it was first recorded. The commit shown is the one first seen; the tag now " +
  "points somewhere else. Treat this release as untrusted and do not deploy it: ask the platform owners why the tag moved.";

function When({
  value,
  empty = "Never",
}: {
  value: string | null;
  empty?: string;
}) {
  if (!value) return <>{empty}</>;
  const moment = new Date(value);
  return Number.isNaN(moment.getTime()) ? (
    <>—</>
  ) : (
    <time dateTime={value}>{formatExact(value)}</time>
  );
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
      toast.success(
        `Checked: ${added} new ${added === 1 ? "release" : "releases"}${alerts ? `, ${alerts} integrity ${alerts === 1 ? "alert" : "alerts"}` : ""}.`,
      );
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
      <Button
        variant="outline"
        disabled={state.isLoading || waiting}
        onClick={() => void run()}
      >
        <RefreshCw aria-hidden="true" className="h-4 w-4" />
        {waiting
          ? `Check again in ${cooldown.left} s`
          : state.isLoading
            ? "Checking…"
            : "Check now"}
      </Button>
      {waiting && (
        <p role="status" className="text-xs text-gray-500">
          Releases were checked a moment ago; checking again is possible when
          the countdown ends.
        </p>
      )}
      <FormError message={error} />
    </div>
  );
}

function PollBanner({ canCheck }: { canCheck: boolean }) {
  const poll = useGetPollStateQuery();
  if (poll.isError)
    return (
      <FormError
        message={`Could not read the release check's state: ${describeApiError(poll.error)}`}
      />
    );
  const state = poll.currentData;
  if (!state)
    return (
      <div role="status" aria-label="Loading the release check's state">
        <Spinner />
      </div>
    );
  const failing = Boolean(state.last_error_code);
  return (
    <section
      aria-label="Release checks"
      className={`flex flex-wrap items-start justify-between gap-4 rounded-lg border p-4 ${failing ? "border-amber-200 bg-amber-50" : "border-border bg-white"}`}
    >
      <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
        <dt className="text-gray-500">Last successful check</dt>
        <dd>
          <When value={state.last_success_at} />
        </dd>
        <dt className="text-gray-500">Last attempt</dt>
        <dd>
          <When value={state.last_attempt_at} />
        </dd>
        <dt className="text-gray-500">Failures in a row</dt>
        <dd>{state.consecutive_failures}</dd>
        <dt className="text-gray-500">Releases recorded</dt>
        <dd>{state.releases_seen}</dd>
        {failing && (
          <>
            <dt className="text-gray-500">Last error</dt>
            <dd>
              {pollErrorSentence(state.last_error_code) ??
                "The last check failed."}
            </dd>
          </>
        )}
      </dl>
      {canCheck && <CheckNow />}
    </section>
  );
}

function ReleaseSheet({
  id,
  canManage,
  close,
  returnFocus,
}: {
  id: string;
  canManage: boolean;
  close: () => void;
  returnFocus: () => void;
}) {
  // read again every 2 s while a mirror run is queued or under way (R2: live progress, no websocket)
  const [watching, setWatching] = useState(false);
  const { currentData: release, error, refetch } = useGetReleaseQuery(id, { pollingInterval: watching ? MIRROR_POLL_MS : 0 });
  const [setWithdrawn] = useSetWithdrawnMutation();
  const dispatch = useAppDispatch();
  const active = mirrorActive(release);
  const wasActive = useRef(false);
  useEffect(() => {
    // the run just ended: the list shows its result too
    if (wasActive.current && !active) dispatch(releasesApi.util.invalidateTags(["Releases"]));
    wasActive.current = active;
    setWatching(active);
  }, [active, dispatch]);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <SheetContent
        className="overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <DialogTitle className="break-words pe-8">
          {release ? <bdi dir="ltr">{release.tag}</bdi> : "Release details"}
        </DialogTitle>
        <DialogDescription>
          A record of a platform release, read from GitHub.
        </DialogDescription>
        {error ? (
          <QueryError
            title="Could not load this release"
            error={error}
            retry={refetch}
          />
        ) : !release ? (
          <Spinner />
        ) : (
          <div className="mt-4 space-y-4">
            {release.integrity_alert && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-gray-900"
              >
                <ShieldAlert
                  aria-hidden="true"
                  className="mt-0.5 h-4 w-4 shrink-0 text-red-600"
                />
                <div>
                  <p className="font-semibold text-red-600">Integrity alert</p>
                  <p>{INTEGRITY_TEXT}</p>
                </div>
              </div>
            )}
            <dl className="divide-y divide-border text-sm">
              {(
                [
                  [
                    "First commit seen",
                    <code key="sha" dir="ltr" className="break-all">
                      {release.commit_sha}
                    </code>,
                  ],
                  [
                    "Published",
                    <When
                      key="published"
                      value={release.published_at}
                      empty="—"
                    />,
                  ],
                  [
                    "First recorded",
                    <When key="seen" value={release.first_seen_at} empty="—" />,
                  ],
                  ["Kind", release.prerelease ? "Pre-release" : "Release"],
                  ["Withdrawn", release.withdrawn ? "Yes" : "No"],
                  // Shown as text, not a link: the panel makes no requests to, and offers no navigation to, another site.
                  [
                    "On GitHub",
                    <span key="url" dir="ltr" className="break-all">
                      {release.html_url || "—"}
                    </span>,
                  ],
                  ["Version", release.version],
                ] as [string, React.ReactNode][]
              ).map(([label, value]) => (
                <div key={label} className="grid grid-cols-3 gap-2 py-1.5">
                  <dt className="text-gray-500">{label}</dt>
                  <dd className="col-span-2 text-gray-900">{value}</dd>
                </div>
              ))}
            </dl>
            <ReleaseMirror release={release} canManage={canManage} />
            <ReleaseRebuilds releaseId={release.id} releaseTag={release.tag} />
            {canManage &&
              (release.withdrawn ? (
                <ConfirmAction
                  trigger="Restore"
                  title={`Restore ${release.tag}?`}
                  confirmLabel="Restore release"
                  success="Release restored."
                  description={
                    <p>
                      The release is listed as not withdrawn again. It is still
                      a record only
                      {release.integrity_alert
                        ? ", and its integrity alert stays"
                        : ""}
                      .
                    </p>
                  }
                  version={release.version}
                  run={(version) =>
                    setWithdrawn({ id: release.id, version, withdrawn: false })
                  }
                />
              ) : (
                <ConfirmAction
                  trigger="Withdraw"
                  danger
                  title={`Withdraw ${release.tag}?`}
                  confirmLabel="Withdraw release"
                  success="Release withdrawn."
                  description={
                    <p>
                      A withdrawn release is marked as one that must not be
                      used. The record is kept, and it can be restored.
                    </p>
                  }
                  version={release.version}
                  run={(version) =>
                    setWithdrawn({ id: release.id, version, withdrawn: true })
                  }
                />
              ))}
          </div>
        )}
      </SheetContent>
    </Dialog>
  );
}

/** Releases (decision 18): recorded from GitHub, filters in the URL, the poll's state and an on-demand check. */
export function ReleasesPage() {
  const me = useMe();
  const canManage = hasPermission(me, "releases.manage");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("release", "");
  // the list follows runs too (every 5 s while one of its rows is queued or mirroring)
  const [listWatching, setListWatching] = useState(false);
  const releases = useGetReleasesQuery({ ...values, page }, { pollingInterval: listWatching ? 5000 : 0 });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLDivElement>(null);
  const openRelease = useRef(setSelected); // the columns are made once; they call the latest setter
  openRelease.current = setSelected;
  const rows: Release[] = useMemo(
    () =>
      Array.isArray(releases.currentData?.results)
        ? releases.currentData.results
        : [],
    [releases.currentData],
  );
  const anyActive = rows.some((release) => mirrorActive(release));
  useEffect(() => setListWatching(anyActive), [anyActive]);
  const set = (next: Partial<Record<FilterName, string>>) => apply(next);
  const counts = {
    all: useTabCount(values, TABS[0].filter),
    withdrawn: useTabCount(values, TABS[1].filter),
    alert: useTabCount(values, TABS[2].filter),
  };
  const tab =
    TABS.find(
      (candidate) =>
        candidate.filter.withdrawn === values.withdrawn &&
        candidate.filter.integrity_alert === values.integrity_alert,
    )?.value ?? "";

  const columns = useMemo<ColumnDef<Release, unknown>[]>(
    () => [
      {
        id: "tag",
        accessorFn: (release) => release.tag,
        meta: { label: "Tag" },
        header: "Tag",
        cell: ({ row: { original: release } }) => (
          <Button
            type="button"
            variant="link"
            dir="ltr"
            className="h-auto p-0 text-start font-medium whitespace-normal"
            onClick={(event) => {
              opener.current = event.currentTarget;
              openRelease.current(release.id);
            }}
          >
            {release.tag}
          </Button>
        ),
      },
      {
        id: "published",
        accessorFn: (release) => release.published_at ?? "",
        meta: { label: "Published", hideable: true },
        header: "Published",
        cell: ({ row: { original: release } }) => (
          <When value={release.published_at} empty="—" />
        ),
      },
      {
        id: "kind",
        accessorFn: (release) => (release.prerelease ? 1 : 0),
        meta: { label: "Kind", hideable: true },
        header: "Kind",
        cell: ({ row: { original: release } }) =>
          release.prerelease ? (
            <Badge variant="silver">Pre-release</Badge>
          ) : (
            "Release"
          ),
      },
      {
        id: "state",
        accessorFn: (release) =>
          release.integrity_alert ? 2 : release.withdrawn ? 1 : 0,
        meta: { label: "State", hideable: true },
        header: "State",
        cell: ({ row: { original: release } }) => (
          <span className="space-x-1 rtl:space-x-reverse">
            {release.integrity_alert && (
              <span className="inline-flex items-center gap-1">
                <ShieldAlert
                  aria-hidden="true"
                  className="h-4 w-4 text-red-600"
                />
                <Badge variant="destructive">Integrity alert: tag moved</Badge>
              </span>
            )}
            {release.withdrawn && <Badge variant="secondary">Withdrawn</Badge>}
            {!release.integrity_alert && !release.withdrawn && (
              <Badge variant="secondary">Recorded</Badge>
            )}
          </span>
        ),
      },
      {
        id: "mirror",
        accessorFn: (release) => release.mirror_state,
        meta: { label: "Registry copy", hideable: true },
        header: "Registry copy",
        cell: ({ row: { original: release } }) => <MirrorBadge release={release} />,
      },
      {
        id: "commit",
        accessorFn: (release) => release.commit_sha,
        meta: { label: "First commit seen", hideable: true },
        header: "First commit seen",
        cell: ({ row: { original: release } }) => (
          <code dir="ltr">{release.commit_sha.slice(0, 12)}</code>
        ),
      },
      {
        id: "actions",
        header: "Actions",
        enableSorting: false,
        cell: ({ row }) => (
          <ViewButton
            onClick={(event) => {
              opener.current = event.currentTarget;
              openRelease.current(row.original.id);
            }}
          />
        ),
      },
    ],
    [],
  );

  return (
    <section className="container min-w-0">
      <div ref={heading} tabIndex={-1}>
        <PageHeader title="Releases" />
      </div>
      <div className="mt-4">
        <StatusPills
          aria-label="Release state"
          selectedStage={tab}
          onStageChange={(value) => {
            const next = TABS.find((candidate) => candidate.value === value);
            if (next) set(next.filter);
          }}
          stages={TABS.map((candidate) => ({
            value: candidate.value,
            name: candidate.name,
            count: counts[candidate.value],
          }))}
        />
      </div>
      <div className="space-y-3 mt-4">
        <div
          role="note"
          className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground"
        >
          <Info
            aria-hidden="true"
            className="mt-0.5 h-4 w-4 shrink-0 text-blue-700"
          />
          <p>
            Releases are recorded only. Nothing on this page is trusted for
            deployment yet: that needs the signed release manifest, which comes
            later. A release listed here is not a statement that it is safe to
            deploy.
          </p>
        </div>
        <PollBanner canCheck={canManage} />
      </div>
      <div className="flex flex-col h-full">
        <ListToolbar
          aria-label="Search releases"
          placeholder="Tag"
          value={values.search}
          onSearch={(search) => set({ search })}
          filter={
            <FilterDrawer
              groups={FILTER_GROUPS}
              values={values}
              onApply={set}
              count={releases.currentData?.count}
            />
          }
        />
        <CrmDataTable
          label="Releases"
          noun="releases"
          data={rows}
          columns={columns}
          getRowId={(release) => release.id}
          loading={!releases.currentData && !releases.isError}
          fetching={releases.isFetching}
          error={
            releases.isError && (
              <QueryError
                title="Could not load releases"
                error={releases.error}
                retry={releases.refetch}
              />
            )
          }
          count={releases.currentData?.count}
          page={page}
          onPage={setPage}
          hasPrevious={Boolean(releases.currentData?.previous)}
          hasNext={Boolean(releases.currentData?.next)}
        />
      </div>
      {selected && (
        <ReleaseSheet
          key={selected}
          id={selected}
          canManage={canManage}
          close={() => setSelected("")}
          returnFocus={() =>
            (opener.current?.isConnected
              ? opener.current
              : heading.current
            )?.focus()
          }
        />
      )}
    </section>
  );
}
