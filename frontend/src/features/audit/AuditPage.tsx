import { useId } from "react";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { CheckCircle2, Clock, Info, ScrollText, ServerCrash, ShieldX } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { LabeledSelect } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { formatExact } from "@/lib/datetime";

import { cursorOf, useAuditEventsQuery } from "./auditApi";
import { dayBoundary, toRow, type AuditRow } from "./details";

const FILTERS = ["actor", "action", "target_type", "target_id", "outcome", "from", "to"] as const;
type FilterName = (typeof FILTERS)[number];

function useFilters() {
  const filters: Record<FilterName, [string, (value: string) => void]> = {
    actor: useUrlFilter("actor", ""),
    action: useUrlFilter("action", ""),
    target_type: useUrlFilter("target_type", ""),
    target_id: useUrlFilter("target_id", ""),
    outcome: useUrlFilter("outcome", ""),
    from: useUrlFilter("from", ""),
    to: useUrlFilter("to", ""),
  };
  const [cursor, setCursor] = useUrlFilter("cursor", "");
  const values = Object.fromEntries(FILTERS.map((name) => [name, filters[name][0]])) as Record<FilterName, string>;
  function apply(next: Partial<Record<FilterName, string>>) {
    // Only the names given: a render's other values may already be out of date.
    for (const name of FILTERS) if (next[name] !== undefined) filters[name][1](next[name].trim());
    setCursor("");
  }
  return { values, apply, cursor, setCursor };
}

function Time({ value }: { value: string }) {
  const moment = new Date(value);
  if (!value || Number.isNaN(moment.getTime())) return <>—</>;
  return (
    <time dateTime={value} title={`${moment.toISOString().replace("T", " ").slice(0, 19)} UTC`}>
      {formatExact(value)}
    </time>
  );
}

function Details({ entries }: { entries: AuditRow["details"] }) {
  if (!entries.length) return <>—</>;
  return (
    <dl className="space-y-0.5">
      {entries.map(([key, value], index) => (
        <div key={`${key}-${index}`} className="flex gap-1">
          <dt className="text-ui-ink-muted">{key}:</dt>
          <dd className="break-all">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const FILTER_GROUPS: FilterGroup<FilterName>[] = [
  { title: "Actor", fields: [{ name: "actor", label: "Actor id", kind: "text", placeholder: "Staff user id" }] },
  { title: "Action", fields: [{ name: "action", label: "Action", kind: "text", placeholder: "e.g. roles.updated" }] },
  { title: "Target", fields: [
    { name: "target_type", label: "Target type", kind: "text", placeholder: "e.g. staff_user" },
    { name: "target_id", label: "Target id", kind: "text" },
  ] },
  { title: "Outcome", fields: [
    { name: "outcome", label: "Outcome", placeholder: "Any outcome", options: [["success", "Success"], ["refused", "Refused"]] },
  ] },
  { title: "Dates", fields: [
    { name: "from", to: "to", label: "Date range", kind: "daterange" },
  ] },
];

const PERIODS: [string, string, number][] = [["today", "Today", 0], ["3d", "Last 3 days", 2], ["week", "Last week", 6], ["month", "Last month", 29]];

/** A local calendar day, N days back, as the date filters write it (YYYY-MM-DD). */
function daysAgo(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() - days);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}

/** Which time period the from/to filters match, if any ("custom" when someone chose their own dates). */
function periodOf(from: string, to: string): string {
  if (!from && !to) return "any";
  const match = !to && PERIODS.find(([, , days]) => daysAgo(days) === from);
  return match ? match[0] : "custom";
}

/** The CRM's activity card (components/activities/ActivityItem.tsx), for one audit event: green when it succeeded, orange when refused. */
function EventCard({ row, onActor }: { row: AuditRow; onActor: () => void }) {
  const refused = row.outcome === "refused";
  const styles = refused
    ? { bg: "bg-ui-warn-bg", icon: "text-ui-warn", border: "border-ui-warn/30" } // the CRM's "no answer"
    : { bg: "bg-ui-good-bg", icon: "text-ui-good", border: "border-ui-good/30" }; // the CRM's "following"
  const Icon = refused ? ShieldX : CheckCircle2;
  return (
    <li className="break-inside-avoid">
      <article className="rounded-2xl border border-ui-line bg-ui-card shadow-sm transition-all duration-200 hover:bg-ui-sunken">
        <div className="p-4">
          <div className="flex items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-3 min-w-0">
              <div className={cn("rounded-full p-2", styles.bg, styles.icon)}><Icon className="w-5 h-5" aria-hidden="true" /></div>
              <div className="min-w-0">
                <h3 className="font-medium text-ui-ink break-all">
                  {row.actorId ? (
                    <Button type="button" variant="link" className="h-auto p-0 text-start text-base font-medium text-ui-ink whitespace-normal hover:text-primary" title="Show only this actor"
                      onClick={onActor}>{row.actorLabel || row.actorId}</Button>
                  ) : row.actorLabel || "—"}
                </h3>
                <div className="flex items-center text-sm text-ui-ink-muted gap-1">
                  <Clock className="w-4 h-4" aria-hidden="true" />
                  <Time value={row.createdAt} />
                </div>
              </div>
            </div>
            <span className={cn("text-sm font-medium px-3 py-1 rounded-lg border capitalize", styles.bg, styles.icon, styles.border)}>
              {row.outcome === "success" ? "Success" : refused ? "Refused" : row.outcome || "—"}
            </span>
          </div>
          <p className="text-xl font-normal text-ui-ink border-b border-ui-line pb-4 break-all">{row.action || "—"}</p>
          <dl className="grid grid-cols-4 gap-1 text-sm mt-4">
            <div>
              <dt className="text-ui-ink-muted mb-1">Target</dt>
              <dd className="font-medium text-ui-ink-soft">
                {row.targetType || "—"}
                {row.targetId ? <span className="block break-all font-mono text-xs text-ui-ink-soft">{row.targetId}</span> : null}
              </dd>
            </div>
            <div className="col-span-3">
              <dt className="text-ui-ink-muted mb-1">Request id</dt>
              <dd className="font-medium font-mono text-ui-ink-soft break-all">{row.requestId || "—"}</dd>
            </div>
            <div className="col-span-4">
              <dt className="text-ui-ink-muted mb-1">Details</dt>
              <dd className="font-medium text-ui-ink-soft"><Details entries={row.details} /></dd>
            </div>
          </dl>
        </div>
      </article>
    </li>
  );
}

function EventSkeletons() {
  return (
    <div role="status" aria-label="Loading the audit log" className="columns-1 md:columns-2 gap-6 space-y-6">
      {Array.from({ length: 4 }, (_, index) => (
        <div key={index} className="break-inside-avoid bg-ui-card rounded-2xl border border-ui-line p-4 shadow-sm">
          <div className="flex items-center gap-3 mb-4">
            <Skeleton className="h-10 w-10 rounded-full" />
            <div><Skeleton className="h-4 w-24 mb-2" /><Skeleton className="h-3 w-32" /></div>
          </div>
          <Skeleton className="h-16 w-full" />
        </div>
      ))}
    </div>
  );
}

/**
 * The audit log, read only (SECURITY_AND_PERMISSIONS.md §7), in the look of the CRM's Activity page: the hero, a filter
 * card (time period and outcome apply at once; the action search and the Filter drawer hold the rest), then the events
 * as activity cards, newest first, with cursor pages. Every filter is in the URL. There is no write, export or delete
 * control: the API has none. Every value is rendered as text.
 */
export function AuditPage() {
  const me = useMe();
  const searchId = useId();
  const seesAll = hasPermission(me, "audit.view", "all");
  const { values, apply, cursor, setCursor } = useFilters();
  const events = useAuditEventsQuery({
    actor: values.actor,
    action: values.action,
    target_type: values.target_type,
    target_id: values.target_id,
    outcome: values.outcome,
    since: dayBoundary(values.from, false),
    until: dayBoundary(values.to, true),
    cursor,
  });
  const rows = (Array.isArray(events.currentData?.results) ? events.currentData.results : []).map(toRow);
  const newer = cursorOf(events.currentData?.previous ?? null);
  const older = cursorOf(events.currentData?.next ?? null);
  const filterErrors = Object.entries(fieldErrors(events.error)).map(([field, messages]) => `${field}: ${messages.join(" ")}`);
  const period = periodOf(values.from, values.to);

  function choosePeriod(next: string) {
    const days = PERIODS.find(([value]) => value === next)?.[2];
    apply({ from: days === undefined ? "" : daysAgo(days), to: "" });
  }

  return (
    <div className="container min-w-0 bg-ui-page">
      <PageHeader title="Audit log" />
      <div className="px-6 mt-8">
        <div className="bg-ui-card rounded-2xl border border-ui-line shadow-sm p-6 mb-8 transition-all duration-300 space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
            <LabeledSelect colon={false} label="Time period" value={period} onValueChange={choosePeriod} className="w-full" wrapperClassName="space-y-2" labelClassName="text-sm font-medium"
              options={[
                { value: "any", label: "Any time" },
                ...PERIODS.map(([value, label]) => ({ value, label })),
                ...(period === "custom" ? [{ value: "custom", label: "Chosen dates", disabled: true }] : []),
              ]} />
            <LabeledSelect colon={false} label="Outcome" value={values.outcome} className="w-full" wrapperClassName="space-y-2" labelClassName="text-sm font-medium"
              onValueChange={(outcome) => apply({ outcome })}
              options={[{ value: "", label: "Any outcome" }, { value: "success", label: "Success" }, { value: "refused", label: "Refused" }]} />
            <div className="md:col-span-2 space-y-2">
              <Label htmlFor={searchId} className="text-sm font-medium">Search actions</Label>
              <ListToolbar id={searchId} aria-label="Search actions" placeholder="Search actions" value={values.action} className="" controlHeight="h-12"
                onSearch={(action) => apply({ action })}
                filter={<FilterDrawer groups={FILTER_GROUPS} values={values} triggerHeight="h-12"
                  onApply={(next) => apply(next)} />} />
            </div>
          </div>
          <div role="note" className="flex items-start gap-2 rounded-xl border border-ui-line bg-ui-tint-primary p-3 text-sm text-ui-primary-ink">
            <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-primary-ink" />
            <div className="space-y-1">
              <p>
                {seesAll
                  ? "You see every event."
                  : "You see only the events you did yourself (your audit access has the \"own\" scope)."}{" "}
                Read only: nobody can change or delete an event, an Owner included.
              </p>
              <p>
                This page does not check the log's integrity. The hash chain is verified on the host with{" "}
                <code>verify_audit_chain</code> and anchored with <code>audit_anchor</code>.
              </p>
            </div>
          </div>
        </div>
        {events.isError ? (
          filterErrors.length ? (
            <FormError message={`Check the filters. ${filterErrors.join(" ")}`} />
          ) : (
            <EmptyState icon={ServerCrash} title="Could not load the audit log" description={describeApiError(events.error)}
              action={<Button type="button" variant="outline" onClick={() => void events.refetch()}>Try again</Button>} />
          )
        ) : !events.currentData ? (
          <EventSkeletons />
        ) : !rows.length ? (
          <EmptyState icon={ScrollText} title={cursor || Object.values(values).some(Boolean) ? "No events match" : "No events yet"} />
        ) : (
          <ol aria-label="Audit events" className="columns-1 md:columns-2 gap-6 mb-5 space-y-6">
            {rows.map((row) => <EventCard key={row.key} row={row} onActor={() => apply({ actor: row.actorId })} />)}
          </ol>
        )}
        {events.currentData && (newer || older) ? (
          <nav aria-label="Audit pages" className="flex justify-between gap-3 pb-6">
            <Button type="button" variant="outline" disabled={!newer} onClick={() => setCursor(newer)}>Newer events</Button>
            <Button type="button" variant="outline" disabled={!older} onClick={() => setCursor(older)}>Older events</Button>
          </nav>
        ) : null}
      </div>
    </div>
  );
}
