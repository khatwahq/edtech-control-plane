import { AlertTriangle, ArrowRight, CalendarClock, ClipboardList, Receipt, Sun } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { SeverityBadge } from "@/components/ui/severity-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { RelativeTime } from "@/components/ui/when";
import { describeApiError } from "@/lib/api/errorMessages";
import { useAcknowledgeAlertMutation } from "@/features/alerts/alertsApi";
import { crmErrorText, isStale } from "@/features/crm/codes";
import { useCompleteFollowUpMutation } from "@/features/crm/crmApi";
import { RescheduleDialog } from "@/features/crm/FollowUpActions";
import { shortTime } from "@/features/crm/format";
import { FollowUpStatusPill } from "@/features/crm/look";
import { formatMinor } from "@/features/finance/format";
import { cairoToday, formatDay, formatRelativeDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import {
  type Section, type TodayAlert, type TodayFollowUp, type TodayInvoice, type TodayOnboarding, TODAY_REFRESH, useGetTodayQuery,
} from "./todayApi";

const ROW = "[data-today-row]";
const FOCUS = "rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2";

/** A key press that belongs to the page's shortcuts only: not in a field, not in a dialog, not with a modifier. */
function isPageKey(event: KeyboardEvent): boolean {
  if (event.metaKey || event.ctrlKey || event.altKey) return false;
  const target = event.target;
  if (!(target instanceof HTMLElement)) return true;
  if (target.isContentEditable || target.closest("input, textarea, select, [role=dialog], [role=alertdialog], [role=menu]")) return false;
  return true;
}

/**
 * j and k move through the rows of every section, in the order on screen; Enter on a row opens it (its main link).
 * Rows are in the tab order (each is focusable) and show the panel's focus ring.
 */
function useRowKeys(root: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!isPageKey(event) || !root.current) return;
      const rows = Array.from(root.current.querySelectorAll<HTMLElement>(ROW));
      if (event.key === "j" || event.key === "k") {
        if (rows.length === 0) return;
        event.preventDefault();
        const at = rows.findIndex((row) => row === document.activeElement || row.contains(document.activeElement));
        const next = event.key === "j" ? Math.min(rows.length - 1, at + 1) : Math.max(0, at < 0 ? 0 : at - 1);
        const row = rows[next]!;
        row.focus();
        row.scrollIntoView?.({ block: "nearest" });
      } else if (event.key === "Enter" && document.activeElement instanceof HTMLElement && document.activeElement.matches(ROW)) {
        const open = document.activeElement.querySelector<HTMLElement>("[data-open]");
        if (open) { event.preventDefault(); open.click(); }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [root]);
}

function Row({ children, label }: { children: ReactNode; label: string }) {
  return (
    <li data-today-row tabIndex={0} aria-label={label}
      className={cn("flex flex-col gap-2 border-b border-gray-100 px-3 py-3 last:border-b-0 sm:flex-row sm:items-center sm:justify-between", FOCUS)}>
      {children}
    </li>
  );
}

function Panel({ id, title, icon: Icon, count, seeAll, children }: {
  id: string;
  title: string;
  icon: typeof Sun;
  count: number;
  /** Where the full list is, and what to call it. */
  seeAll?: { to: string; label: string };
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="min-w-0 rounded-lg border border-border bg-white p-4 shadow-sm">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 id={id} className="flex items-center gap-2 text-lg font-semibold">
          <Icon aria-hidden="true" className="h-5 w-5 text-primary" />
          {title}
          <span aria-label={`${count} in total`} className="rounded-full bg-gray-100 px-2 py-0.5 text-sm font-medium tabular-nums text-gray-700">{count}</span>
        </h2>
        {seeAll && count > 0 && (
          <Link to={seeAll.to} className={cn("inline-flex items-center gap-1 px-1 text-sm font-medium text-primary hover:underline", FOCUS)}>
            {seeAll.label}<ArrowRight aria-hidden="true" className="h-4 w-4" />
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

/** The rows of a section, or its sentence in plain words when there are none. */
function Rows<Row>({ section, empty, render }: { section: Section<Row>; empty: string; render: (row: Row) => ReactNode }) {
  if (section.results.length === 0) return <p className="px-3 py-6 text-sm text-gray-600">{empty}</p>;
  return (
    <>
      <ul>{section.results.map(render)}</ul>
      {section.count > section.results.length && (
        <p className="px-3 pt-2 text-xs text-gray-600">Showing {section.results.length} of {section.count}.</p>
      )}
    </>
  );
}

function FollowUpRow({ followUp, canAct }: { followUp: TodayFollowUp; canAct: boolean }) {
  const [complete, completing] = useCompleteFollowUpMutation();
  const [error, setError] = useState<unknown>(null);
  const due = followUp.due_time ? `${formatRelativeDay(followUp.due_on)}, ${shortTime(followUp.due_time)}` : formatRelativeDay(followUp.due_on);

  async function done() {
    setError(null);
    const result = await complete({ id: followUp.id, version: followUp.version });
    if (result.error) setError(result.error);
    else toast.success("Follow-up done.");
  }

  return (
    <Row label={`${followUp.title}, ${followUp.prospect_name}`}>
      <div className="min-w-0 space-y-1">
        <p className="break-words font-medium text-gray-900">{followUp.title}</p>
        <div className="flex flex-wrap items-center gap-2 text-sm text-gray-600">
          <FollowUpStatusPill status={followUp.status} />
          <span>{due}</span>
          <span aria-hidden="true">·</span>
          <Link data-open to={`/crm/leads/${encodeURIComponent(followUp.prospect)}`} className={cn("font-medium text-primary hover:underline", FOCUS)}>
            {followUp.prospect_name}
          </Link>
        </div>
        <FormError message={error ? (isStale(error) ? "Someone else changed this follow-up. It has been reloaded: try again." : crmErrorText(error)) : null} />
      </div>
      {canAct && (
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button size="sm" disabled={completing.isLoading} onClick={() => void done()}>Done</Button>
          <RescheduleDialog followUp={followUp} />
        </div>
      )}
    </Row>
  );
}

function AlertRow({ alert, canAct, now }: { alert: TodayAlert; canAct: boolean; now: string }) {
  const [acknowledge, acknowledging] = useAcknowledgeAlertMutation();
  const [error, setError] = useState<unknown>(null);

  async function ack() {
    setError(null);
    const result = await acknowledge({ id: alert.id, version: alert.version });
    if (result.error) setError(result.error);
    else toast.success("Alert acknowledged.");
  }

  return (
    <Row label={alert.text}>
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityBadge severity={alert.severity} />
          <span className="break-words font-medium text-gray-900">{alert.text}</span>
        </div>
        <p className="text-sm text-gray-600">
          Opened <RelativeTime value={alert.opened_at} now={now} />
          {alert.link && <> · <Link data-open to={alert.link} className={cn("font-medium text-primary hover:underline", FOCUS)}>Open where it is handled</Link></>}
        </p>
        <FormError message={error ? describeApiError(error) : null} />
      </div>
      <div className="flex shrink-0 gap-2">
        {!alert.link && <Link data-open to="/alerts" className={cn("inline-flex h-9 items-center px-2 text-sm font-medium text-primary hover:underline", FOCUS)}>Details</Link>}
        {canAct && <Button size="sm" variant="outline" disabled={acknowledging.isLoading} onClick={() => void ack()}>Acknowledge</Button>}
      </div>
    </Row>
  );
}

function InvoiceRow({ invoice }: { invoice: TodayInvoice }) {
  const total = invoice.total_minor === null ? "Amount hidden" : formatMinor(invoice.total_minor, invoice.currency);
  const number = invoice.number ?? "Draft";
  return (
    <Row label={`${number}, ${invoice.client.name}`}>
      <div className="min-w-0 space-y-1">
        <p className="break-words font-medium text-gray-900">{invoice.client.name}</p>
        <p className="text-sm text-gray-600">
          <span className="font-medium text-gray-800">{number}</span> · <span className="tabular-nums">{total}</span> ·{" "}
          <span className="font-medium text-red-700">{invoice.days_overdue} {invoice.days_overdue === 1 ? "day" : "days"} overdue</span>
          {" "}(due {formatDay(invoice.due_on)})
        </p>
      </div>
      <Link data-open to={`/finance/contracts/${encodeURIComponent(invoice.client.id)}?tab=invoices`}
        className={cn("inline-flex h-9 shrink-0 items-center gap-1 px-2 text-sm font-medium text-primary hover:underline", FOCUS)}>
        Open invoice<ArrowRight aria-hidden="true" className="h-4 w-4" />
      </Link>
    </Row>
  );
}

function OnboardingRow({ onboarding, now }: { onboarding: TodayOnboarding; now: string }) {
  return (
    <Row label={onboarding.client.name}>
      <div className="min-w-0 space-y-1">
        <p className="break-words font-medium text-gray-900">{onboarding.client.name}</p>
        <p className="text-sm text-gray-600">
          Now: {onboarding.current_step} · {onboarding.steps_done} of {onboarding.steps_total} steps done · saved <RelativeTime value={onboarding.updated_at} now={now} />
        </p>
      </div>
      <Button asChild size="sm"><Link data-open to={`/onboarding/${encodeURIComponent(onboarding.id)}`}>Continue</Link></Button>
    </Row>
  );
}

function Loading() {
  return (
    <div className="grid gap-4 lg:grid-cols-2" aria-busy="true" aria-label="Loading">
      {[0, 1, 2, 3].map((n) => <Skeleton key={n} className="h-48 w-full rounded-lg" />)}
    </div>
  );
}

/**
 * Today (`/`, the page after sign-in): what needs a person now, from one request. Follow-ups due and overdue, open alerts,
 * overdue invoices, onboardings in progress; each section only for the person who may open its own page (the server
 * leaves the others out), with its count, at most a few rows, an inline action where the person may act, and a link to
 * the full page. Refreshes on focus and every minute, and after any action here.
 */
export function TodayPage() {
  const today = useGetTodayQuery(undefined, TODAY_REFRESH);
  const root = useRef<HTMLDivElement>(null);
  useRowKeys(root);
  const sections = today.currentData?.sections;
  const now = new Date().toISOString();

  return (
    <div ref={root} className="space-y-4 py-4">
      <header className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-3xl font-medium">Today</h1>
          <p className="text-sm text-gray-600">{formatDay(cairoToday())}. Press j and k to move, Enter to open.</p>
        </div>
      </header>
      {today.error && !sections ? (
        <QueryError title="Could not load Today" error={today.error} retry={today.refetch} />
      ) : !sections ? (
        <Loading />
      ) : Object.keys(sections).length === 0 ? (
        <EmptyState icon={Sun} title="Nothing assigned to you here"
          description="Today shows follow-ups, alerts, overdue invoices and onboardings for the people who work with them. Your role has none of these."
          action={<Button asChild variant="outline"><Link to="/overview">Open the overview</Link></Button>} />
      ) : (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {sections.follow_ups && (
            <Panel id="today-follow-ups" title="My follow-ups" icon={CalendarClock} count={sections.follow_ups.count}
              seeAll={{ to: "/crm/follow-ups", label: "See all follow-ups" }}>
              <Rows section={sections.follow_ups} empty="Nothing due. Good."
                render={(row) => <FollowUpRow key={row.id} followUp={row} canAct={sections.follow_ups!.can_act} />} />
            </Panel>
          )}
          {sections.alerts && (
            <Panel id="today-alerts" title="Open alerts" icon={AlertTriangle} count={sections.alerts.count}
              seeAll={{ to: "/alerts", label: "See all alerts" }}>
              <Rows section={sections.alerts} empty="No open alerts. Good."
                render={(row) => <AlertRow key={row.id} alert={row} canAct={sections.alerts!.can_act} now={now} />} />
            </Panel>
          )}
          {sections.invoices && (
            <Panel id="today-invoices" title="Overdue invoices" icon={Receipt} count={sections.invoices.count}
              seeAll={{ to: "/finance/contracts", label: "Open finance" }}>
              <Rows section={sections.invoices} empty="Nothing overdue. Good." render={(row) => <InvoiceRow key={row.id} invoice={row} />} />
            </Panel>
          )}
          {sections.onboardings && (
            <Panel id="today-onboardings" title="Onboardings in progress" icon={ClipboardList} count={sections.onboardings.count}
              seeAll={{ to: "/onboarding", label: "See all onboardings" }}>
              <Rows section={sections.onboardings} empty="No onboarding in progress."
                render={(row) => <OnboardingRow key={row.id} onboarding={row} now={now} />} />
            </Panel>
          )}
        </div>
      )}
    </div>
  );
}
