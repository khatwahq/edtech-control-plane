import { alertTarget } from "@/features/fleet/clientPath";
import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { SheetContent } from "@/components/ui/sheet";
import { ArrowRight, Info, TriangleAlert } from "lucide-react";
import { Link } from "react-router";
import { useMemo, useRef } from "react";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { QueryError } from "@/components/ui/query-error";
import { SeverityBadge } from "@/components/ui/severity-badge";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { formatExact } from "@/lib/datetime";

import {
  type Alert,
  type AlertDetail,
  type DeliveryState,
  useAcknowledgeAlertMutation,
  useGetAlertQuery,
  useGetAlertsQuery,
} from "./alertsApi";

const FILTERS = ["search", "state", "severity"] as const;
type FilterName = (typeof FILTERS)[number];
const FILTER_GROUPS: FilterGroup<"severity">[] = [
  {
    title: "Severity",
    fields: [
      {
        name: "severity",
        label: "Severity",
        placeholder: "Every severity",
        options: [
          ["critical", "Critical"],
          ["warning", "Warning"],
          ["info", "Info"],
        ],
      },
    ],
  },
];

/** The pills: each is one `state` filter, as the API filters it. "Active" (open or acknowledged) is the default. */
const TABS = [
  { value: "", name: "Active" },
  { value: "open", name: "Not acknowledged" },
  { value: "acknowledged", name: "Acknowledged" },
  { value: "resolved", name: "Resolved" },
] as const;
type TabValue = (typeof TABS)[number]["value"];

/** The URL keeps `state` empty for the default tab; the API is asked for `active` then. */
function apiState(state: string) {
  return state || "active";
}

function useTabCount(values: Record<FilterName, string>, state: TabValue) {
  return useGetAlertsQuery({ ...values, state: apiState(state), page: 1, page_size: 1 }).currentData?.count;
}

const STATE_LABEL: Record<Alert["state"], string> = {
  open: "Not acknowledged",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
};

const CHANNEL_LABEL = { email: "Email", telegram: "Telegram" } as const;
const DELIVERY_LABEL: Record<DeliveryState, string> = {
  sent: "sent",
  pending: "waiting or being retried",
  failed: "not delivered",
  cancelled: "cancelled (the person may no longer read alerts)",
};

/** An alert's link is a path of this panel only (the server checks it too): never "//", a scheme or another host. */
function isPanelPath(link: string | undefined): link is string {
  return Boolean(link) && /^\/[a-z0-9_-][a-z0-9/_-]*$/.test(link!);
}

function When({ value, empty = "—" }: { value: string | null; empty?: string }) {
  if (!value) return <>{empty}</>;
  const moment = new Date(value);
  return Number.isNaN(moment.getTime()) ? <>—</> : <time dateTime={value}>{formatExact(value)}</time>;
}

function DeliveryFailed() {
  return (
    <span className="inline-flex items-center gap-1 text-sm text-red-600">
      <TriangleAlert aria-hidden="true" className="h-4 w-4" />
      A message was not delivered
    </span>
  );
}

function Delivery({ alert }: { alert: AlertDetail }) {
  const channels = (Object.keys(CHANNEL_LABEL) as (keyof typeof CHANNEL_LABEL)[]).filter((channel) => alert.delivery?.[channel]);
  if (channels.length === 0) return <p className="text-sm text-gray-500">No messages: this alert is shown here only.</p>;
  return (
    <ul className="space-y-1 text-sm" aria-label="Messages">
      {channels.map((channel) => {
        const counts = alert.delivery[channel]!;
        const parts = (Object.keys(DELIVERY_LABEL) as DeliveryState[])
          .filter((state) => counts[state] > 0)
          .map((state) => `${counts[state]} ${DELIVERY_LABEL[state]}`);
        return (
          <li key={channel} className={counts.failed > 0 ? "text-red-600" : "text-gray-900"}>
            <span className="font-medium">{CHANNEL_LABEL[channel]}:</span> {parts.join(", ")}
          </li>
        );
      })}
    </ul>
  );
}

function AlertSheet({ id, canAck, close, returnFocus }: {
  id: string;
  canAck: boolean;
  close: () => void;
  returnFocus: () => void;
}) {
  const { currentData: alert, error, refetch } = useGetAlertQuery(id);
  const [acknowledge] = useAcknowledgeAlertMutation();
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetContent
        className="overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <DialogTitle className="break-words pe-8">{alert?.text ?? "Alert details"}</DialogTitle>
        <DialogDescription>An alert raised by the panel. It closes by itself when its condition clears.</DialogDescription>
        {error ? (
          <QueryError title="Could not load this alert" error={error} retry={refetch} />
        ) : !alert ? (
          <Spinner />
        ) : (
          <div className="mt-4 space-y-4">
            <dl className="divide-y divide-border text-sm">
              {(
                [
                  ["Severity", <SeverityBadge key="severity" severity={alert.severity} />],
                  ["State", STATE_LABEL[alert.state]],
                  ["Kind", <code key="kind" dir="ltr">{alert.kind}</code>],
                  ["Opened", <When key="opened" value={alert.opened_at} />],
                  ["Last seen", <When key="seen" value={alert.last_seen_at} />],
                  ["Times seen", alert.times_seen],
                  ["Resolved", <When key="resolved" value={alert.resolved_at} empty="Not yet" />],
                  [
                    "Acknowledged",
                    alert.acknowledged_at ? (
                      <span key="ack">
                        {alert.acknowledged_by_name ?? "Someone"}, <When value={alert.acknowledged_at} />
                      </span>
                    ) : (
                      "No"
                    ),
                  ],
                ] as [string, React.ReactNode][]
              ).map(([label, value]) => (
                <div key={label} className="grid grid-cols-3 gap-2 py-1.5">
                  <dt className="text-gray-500">{label}</dt>
                  <dd className="col-span-2 text-gray-900">{value}</dd>
                </div>
              ))}
            </dl>
            {isPanelPath(alert.link) && (
              <Link to={alertTarget(alert.link)} className="inline-flex items-center gap-1 text-sm font-medium text-primary-text hover:underline">
                {alert.kind === "finance.report_conflict" ? "Resolve conflict" : "Open where it is handled"}
                <ArrowRight aria-hidden="true" className="h-4 w-4" />
              </Link>
            )}
            <section aria-label="Delivery" className="space-y-1">
              <h3 className="text-sm font-semibold text-gray-900">Messages</h3>
              <Delivery alert={alert} />
            </section>
            {canAck && alert.state === "open" && (
              <ConfirmAction
                trigger="Acknowledge"
                title="Acknowledge this alert?"
                confirmLabel="Acknowledge"
                success="Alert acknowledged."
                description={
                  <p>
                    This records that you have seen it. It silences nothing: the alert stays open until its condition
                    clears, and a worse state is still sent.
                  </p>
                }
                version={alert.version}
                run={(version) => acknowledge({ id: alert.id, version })}
              />
            )}
          </div>
        )}
      </SheetContent>
    </Dialog>
  );
}

/** Alerts (design/phase-3.md §6.1): what needs a look, newest first; acknowledge with alerts.ack. */
export function AlertsPage() {
  const me = useMe();
  const canAck = hasPermission(me, "alerts.ack");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("alert", "");
  const alerts = useGetAlertsQuery({ ...values, state: apiState(values.state), page });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLDivElement>(null);
  const openAlert = useRef(setSelected); // the columns are made once; they call the latest setter
  openAlert.current = setSelected;
  const rows: Alert[] = useMemo(
    () => (Array.isArray(alerts.currentData?.results) ? alerts.currentData.results : []),
    [alerts.currentData],
  );
  const set = (next: Partial<Record<FilterName, string>>) => apply(next);
  const counts: Record<TabValue, number | undefined> = {
    "": useTabCount(values, ""),
    open: useTabCount(values, "open"),
    acknowledged: useTabCount(values, "acknowledged"),
    resolved: useTabCount(values, "resolved"),
  };

  const columns = useMemo<ColumnDef<Alert, unknown>[]>(
    () => [
      {
        id: "severity",
        accessorFn: (alert) => ({ critical: 3, warning: 2, info: 1 })[alert.severity] ?? 0,
        meta: { label: "Severity" },
        header: "Severity",
        cell: ({ row: { original: alert } }) => <SeverityBadge severity={alert.severity} />,
      },
      {
        id: "text",
        accessorFn: (alert) => alert.text,
        meta: { label: "Alert" },
        header: "Alert",
        cell: ({ row: { original: alert } }) => (
          <div className="space-y-1">
            <Button
              type="button"
              variant="link"
              className="h-auto p-0 text-start font-medium whitespace-normal"
              onClick={(event) => {
                opener.current = event.currentTarget;
                openAlert.current(alert.id);
              }}
            >
              {alert.text}
            </Button>
            {alert.delivery_failed && <DeliveryFailed />}
          </div>
        ),
      },
      {
        id: "state",
        accessorFn: (alert) => alert.state,
        meta: { label: "State", hideable: true },
        header: "State",
        cell: ({ row: { original: alert } }) => STATE_LABEL[alert.state],
      },
      {
        id: "opened",
        accessorFn: (alert) => alert.opened_at,
        meta: { label: "Opened", hideable: true },
        header: "Opened",
        cell: ({ row: { original: alert } }) => <When value={alert.opened_at} />,
      },
      {
        id: "seen",
        accessorFn: (alert) => alert.last_seen_at,
        meta: { label: "Last seen", hideable: true },
        header: "Last seen",
        cell: ({ row: { original: alert } }) => <When value={alert.last_seen_at} />,
      },
      {
        id: "actions",
        header: "Actions",
        enableSorting: false,
        cell: ({ row }) => (
          <ViewButton
            onClick={(event) => {
              opener.current = event.currentTarget;
              openAlert.current(row.original.id);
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
        <PageHeader title="Alerts" />
      </div>
      <div className="mt-4">
        <StatusPills
          aria-label="Alert state"
          selectedStage={values.state}
          onStageChange={(value) => set({ state: value })}
          stages={TABS.map((tab) => ({ value: tab.value, name: tab.name, count: counts[tab.value] }))}
        />
      </div>
      <div
        role="note"
        className="mt-4 flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground"
      >
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
        <p>
          Every alert is also emailed to the people who can read alerts; critical ones go to Telegram too. An alert
          closes by itself when its condition clears.
        </p>
      </div>
      <div className="flex flex-col h-full">
        <ListToolbar
          aria-label="Search alerts"
          placeholder="Text"
          value={values.search}
          onSearch={(search) => set({ search })}
          filter={<FilterDrawer groups={FILTER_GROUPS} values={values} onApply={set} count={alerts.currentData?.count} />}
        />
        <CrmDataTable
          label="Alerts"
          noun="alerts"
          data={rows}
          columns={columns}
          getRowId={(alert) => alert.id}
          loading={!alerts.currentData && !alerts.isError}
          fetching={alerts.isFetching}
          error={alerts.isError && <QueryError title="Could not load alerts" error={alerts.error} retry={alerts.refetch} />}
          count={alerts.currentData?.count}
          page={page}
          onPage={setPage}
          hasPrevious={Boolean(alerts.currentData?.previous)}
          hasNext={Boolean(alerts.currentData?.next)}
        />
      </div>
      {selected && (
        <AlertSheet
          key={selected}
          id={selected}
          canAck={canAck}
          close={() => setSelected("")}
          returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()}
        />
      )}
    </section>
  );
}
