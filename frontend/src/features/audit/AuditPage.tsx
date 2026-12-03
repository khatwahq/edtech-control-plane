import { Info, ScrollText, ServerCrash } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError, Input } from "@/components/ui/input";
import { TableSkeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { cursorOf, useAuditEventsQuery } from "./auditApi";
import { dayBoundary, toRow, type AuditRow } from "./details";

const selectStyle = "h-10 w-full rounded-control border border-border-input bg-surface px-3 text-label text-ink";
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
  function apply(next: Record<FilterName, string>) {
    for (const name of FILTERS) filters[name][1](next[name].trim());
    setCursor("");
  }
  return { values, apply, cursor, setCursor };
}

function Time({ value }: { value: string }) {
  const moment = new Date(value);
  if (!value || Number.isNaN(moment.getTime())) return <>—</>;
  return (
    <time dateTime={value} title={`${moment.toISOString().replace("T", " ").slice(0, 19)} UTC`}>
      {moment.toLocaleString()}
    </time>
  );
}

function OutcomeBadge({ outcome }: { outcome: string }) {
  const style =
    outcome === "success" ? "bg-success-soft text-success" :
    outcome === "refused" ? "bg-error-soft text-error" : "bg-surface-soft text-ink-muted-on-soft";
  const label = outcome === "success" ? "Success" : outcome === "refused" ? "Refused" : outcome || "—";
  return <span className={`inline-block rounded-control px-2 py-1 text-caption ${style}`}>{label}</span>;
}

function Details({ entries }: { entries: AuditRow["details"] }) {
  if (!entries.length) return <>—</>;
  return (
    <dl className="space-y-0.5">
      {entries.map(([key, value], index) => (
        <div key={`${key}-${index}`} className="flex gap-1">
          <dt className="text-ink-muted">{key}:</dt>
          <dd className="break-all">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function FilterForm({ values, apply }: Pick<ReturnType<typeof useFilters>, "values" | "apply">) {
  const [draft, setDraft] = useState(values);
  const set = (name: FilterName) => (event: { target: { value: string } }) => setDraft({ ...draft, [name]: event.target.value });
  function submit(event: FormEvent) {
    event.preventDefault();
    apply(draft);
  }
  function clear() {
    const empty = Object.fromEntries(FILTERS.map((name) => [name, ""])) as Record<FilterName, string>;
    setDraft(empty);
    apply(empty);
  }
  return (
    <form aria-label="Filter the audit log" onSubmit={submit} className="space-y-3 rounded-card border border-border bg-surface p-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Actor id"><Input value={draft.actor} onChange={set("actor")} placeholder="Staff user id" /></Field>
        <Field label="Action"><Input value={draft.action} onChange={set("action")} placeholder="e.g. roles.updated" /></Field>
        <Field label="Target type"><Input value={draft.target_type} onChange={set("target_type")} placeholder="e.g. staff_user" /></Field>
        <Field label="Target id"><Input value={draft.target_id} onChange={set("target_id")} /></Field>
        <Field label="Outcome">
          <select className={selectStyle} value={draft.outcome} onChange={set("outcome")}>
            <option value="">Any outcome</option>
            <option value="success">Success</option>
            <option value="refused">Refused</option>
          </select>
        </Field>
        <Field label="From (day)"><Input type="date" value={draft.from} onChange={set("from")} /></Field>
        <Field label="To (day)"><Input type="date" value={draft.to} onChange={set("to")} /></Field>
      </div>
      <div className="flex gap-3">
        <Button type="submit">Apply filters</Button>
        <Button type="button" variant="secondary" onClick={clear}>Clear</Button>
      </div>
    </form>
  );
}

/**
 * The audit log, read only (SECURITY_AND_PERMISSIONS.md §7): newest first, filters in the URL, cursor pages. There is
 * no write, export or delete control: the API has none. Every value is rendered as text.
 */
export function AuditPage() {
  const me = useMe();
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

  return (
    <section className="space-y-5">
      <h1 className="text-h3 font-semibold text-ink">Audit log</h1>
      <div role="note" className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3 text-label text-ink">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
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
      <FilterForm key={JSON.stringify(values)} values={values} apply={apply} />
      {events.isError ? (
        filterErrors.length ? (
          <FormError message={`Check the filters. ${filterErrors.join(" ")}`} />
        ) : (
          <EmptyState icon={ServerCrash} title="Could not load the audit log" description={describeApiError(events.error)}
            action={<Button variant="secondary" onClick={() => void events.refetch()}>Try again</Button>} />
        )
      ) : !events.currentData ? (
        <TableSkeleton label="Loading the audit log" />
      ) : !rows.length ? (
        <EmptyState icon={ScrollText} title={cursor || Object.values(values).some(Boolean) ? "No events match" : "No events yet"} />
      ) : (
        <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table aria-label="Audit events" className="w-full text-start text-label text-ink">
            <thead className="bg-surface-soft text-ink-muted-on-soft">
              <tr>
                {["Time", "Actor", "Action", "Target", "Outcome", "Request id", "Details"].map((label) => (
                  <th key={label} scope="col" className="px-4 py-3 text-start font-medium">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border align-top">
              {rows.map((row) => (
                <tr key={row.key}>
                  <td className="whitespace-nowrap px-4 py-3"><Time value={row.createdAt} /></td>
                  <td className="px-4 py-3">
                    {row.actorId ? (
                      <button type="button" className="text-start text-primary hover:underline" title="Show only this actor"
                        onClick={() => apply({ ...values, actor: row.actorId })}>{row.actorLabel || row.actorId}</button>
                    ) : row.actorLabel || "—"}
                  </td>
                  <td className="px-4 py-3 font-mono text-caption">{row.action || "—"}</td>
                  <td className="px-4 py-3">
                    {row.targetType ? <span>{row.targetType}</span> : "—"}
                    {row.targetId ? <span className="block break-all font-mono text-caption text-ink-muted">{row.targetId}</span> : null}
                  </td>
                  <td className="px-4 py-3"><OutcomeBadge outcome={row.outcome} /></td>
                  <td className="px-4 py-3 font-mono text-caption">{row.requestId || "—"}</td>
                  <td className="px-4 py-3 text-caption"><Details entries={row.details} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {events.currentData && (newer || older) ? (
        <nav aria-label="Audit pages" className="flex justify-between gap-3">
          <Button variant="secondary" disabled={!newer} onClick={() => setCursor(newer)}>Newer events</Button>
          <Button variant="secondary" disabled={!older} onClick={() => setCursor(older)}>Older events</Button>
        </nav>
      ) : null}
    </section>
  );
}
