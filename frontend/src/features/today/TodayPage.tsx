import { Fragment, type ReactNode, useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";

import { Iso, Msg } from "@/components/ds/Iso";
import { Kbd } from "@/components/ds/Kbd";
import { KpiStrip, type Kpi } from "@/components/ds/KpiStrip";
import { ListRow, ListRows } from "@/components/ds/ListRow";
import { Num } from "@/components/ds/Num";
import { SectionHeader } from "@/components/ds/SectionHeader";
import { isTypingTarget, useListKeys } from "@/components/ds/useListKeys";
import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { describeApiError } from "@/lib/api/errorMessages";
import { serverReaders } from "@/components/layout/navigation";
import { useAcknowledgeAlertMutation } from "@/features/alerts/alertsApi";
import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";
import { crmErrorText, isStale } from "@/features/crm/codes";
import { useCompleteFollowUpMutation, useRescheduleFollowUpMutation } from "@/features/crm/crmApi";
import { useGetFleetStatusQuery } from "@/features/status/statusApi";
import { formatMinor } from "@/features/finance/format";
import { useT } from "@/i18n";
import { alertTextAr } from "@/i18n/alertText";
import { cairoPlusHour, cairoToday, formatClock, formatLongDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { buildItems, type Filter, type Item, listed, type Kind, openedMs, stampOf, totals } from "./model";
import { fleetFigures } from "./fleet";
import { TodayRail } from "./TodayRail";
import { TODAY_REFRESH, useGetTodayQuery } from "./todayApi";
import { days, duration, emphasised, greetingKey } from "./text";

const FILTERS = [
  { key: "all", label: "today.filter.all" },
  { key: "followUp", label: "today.filter.followUps" },
  { key: "money", label: "today.filter.money" },
  { key: "alert", label: "today.filter.alerts" },
  { key: "onboarding", label: "today.filter.onboarding" },
] as const;

const SEE_ALL = {
  followUp: { to: "/crm/follow-ups", label: "today.seeAll.followUps" },
  money: { to: "/finance/contracts", label: "today.seeAll.money" },
  alert: { to: "/alerts", label: "today.seeAll.alerts" },
  onboarding: { to: "/onboarding", label: "today.seeAll.onboarding" },
} as const;

const TAG = { followUp: "today.tag.followUp", money: "today.tag.money", alert: "today.tag.alert", onboarding: "today.tag.onboarding" } as const;

const STATUS_LABEL = { danger: "today.status.danger", warning: "today.status.warning", success: "today.status.neutral", neutral: "today.status.neutral" } as const;

type Action = "done" | "snooze" | "acknowledge" | "open";

/** The letter of each action: shown as a key hint on the selected row and pressed to run it. */
const KEY_OF: Record<Action, string> = { done: "d", snooze: "s", acknowledge: "a", open: "o" };

const LABEL = {
  done: "today.action.done", snooze: "today.action.snooze", acknowledge: "today.action.acknowledge", open: "today.action.open",
} as const;

/** The wizard's step an onboarding waits at: the server sends its English name. As a name "Create server" is not the button's word. */
const stepText = (name: string, tx: (en: string) => string) => tx(name === "Create server" ? "Create server · section" : name);

/** The actions of a row, the person's permissions applied (the server decides again on every write). */
function actionsOf(item: Item, canAct: Record<Kind, boolean>): Action[] {
  if (item.kind === "followUp") return canAct.followUp ? ["done", "snooze", "open"] : ["open"];
  if (item.kind === "alert") return canAct.alert ? ["acknowledge", "open"] : ["open"];
  return ["open"];
}

function withoutKey<V>(record: Record<string, V>, key: string): Record<string, V> {
  return Object.fromEntries(Object.entries(record).filter(([name]) => name !== key));
}

function Joined({ parts }: { parts: ReactNode[] }) {
  return <>{parts.map((part, index) => <Fragment key={index}>{index > 0 ? " · " : ""}{part}</Fragment>)}</>;
}

/**
 * Today (`/`, the page after sign-in): the staff's daily home. ONE prioritised "Needs you" list mixes the follow-ups due,
 * the overdue invoices, the open alerts (alerts of one kind and target are one row with a count) and the onboardings in
 * progress, the most urgent first. J and K move, Enter opens, and D, S, A and O run the row's actions; the buttons are
 * there for the mouse and the touch. One request (`GET /api/today/`) feeds the whole page, the right rail included.
 */
export function TodayPage() {
  const { t, tc, language } = useT();
  const me = useMe();
  const navigate = useNavigate();
  const today = useGetTodayQuery(undefined, TODAY_REFRESH);
  const sections = today.currentData?.sections;
  // the fleet is the Servers status page's own read, only for a person who reads servers; the page never waits for it
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
  const fleet = useGetFleetStatusQuery({ state: "", client: "", provider: "" }, { skip: !readsServers, ...TODAY_REFRESH }).currentData;
  const figures = fleet && fleet.summary.servers > 0 ? fleetFigures(fleet) : undefined;
  const [filter, setFilter] = useState<Filter>("all");
  const [errors, setErrors] = useState<Record<string, string>>({});
  // the rows being written: a row stays busy until the page has read the new version, so a second key never sends a stale one
  const busyRef = useRef(new Map<string, { stamp: string; after: string | null }>());
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [selKey, setSelKey] = useState<string | null>(null);
  const lastIndex = useRef(-1);
  const [complete] = useCompleteFollowUpMutation();
  const [reschedule] = useRescheduleFollowUpMutation();
  const [acknowledge] = useAcknowledgeAlertMutation();

  const fetching = today.isFetching;
  const request = useRef<string | null>(null); // the latest read of the page; a new one after a write is the read of what it changed
  request.current = today.requestId ?? null;
  const now = new Date();
  const all = sections ? buildItems(sections, now) : [];
  const shown = filter === "all" ? all : all.filter((item) => item.kind === filter);
  const canAct: Record<Kind, boolean> = {
    followUp: sections?.follow_ups?.can_act ?? false,
    money: false,
    alert: sections?.alerts?.can_act ?? false,
    onboarding: sections?.onboardings?.can_act ?? false,
  };

  // the selection is a row (its stable key), never a position: a reload that reorders or removes rows keeps the same row
  const active = selKey === null ? -1 : shown.findIndex((item) => item.key === selKey);
  if (active >= 0) lastIndex.current = active;
  const shownRef = useRef(shown);
  shownRef.current = shown;
  const openItem = useCallback((index: number) => { const item = shownRef.current[index]; if (item) void navigate(item.open); }, [navigate]);
  const select = useCallback((index: number) => setSelKey(shownRef.current[index]?.key ?? null), []);
  const { rowProps } = useListKeys({ count: shown.length, onOpen: openItem, selected: active, onSelect: select });

  // the selected row is gone (done, acknowledged, no longer listed): the row now in its place is selected, or none; no jump
  useEffect(() => {
    if (selKey !== null && active < 0) setSelKey(shown[Math.min(lastIndex.current, shown.length - 1)]?.key ?? null);
  }, [selKey, active, shown]);

  // a busy row is released once a read finished after its write, or its version changed, or it is gone
  useEffect(() => {
    let cleared = false;
    for (const [key, entry] of busyRef.current) {
      const item = all.find((candidate) => candidate.key === key);
      if (!item || stampOf(item) !== entry.stamp || (entry.after !== null && request.current !== entry.after && !fetching)) { busyRef.current.delete(key); cleared = true; }
    }
    if (cleared) redraw();
  });

  async function run(item: Item, action: Action) {
    if (action === "open") { void navigate(item.open); return; }
    if (busyRef.current.has(item.key)) return;
    busyRef.current.set(item.key, { stamp: stampOf(item), after: null });
    redraw();
    setErrors((current) => withoutKey(current, item.key));
    let error: string | null = null;
    let stale = false;
    if (item.kind === "followUp") {
      const { id, version } = item.row;
      const result = action === "done" ? await complete({ id, version }) : await reschedule({ id, version, ...cairoPlusHour() });
      if (result.error) { stale = isStale(result.error); error = stale ? t("today.stale") : crmErrorText(result.error); }
      else toast.success(t(action === "done" ? "today.done" : "today.snoozed"));
    } else if (item.kind === "alert") {
      // a group is acknowledged one alert after the other, and stops at the first one that is refused
      for (const alert of item.rows) {
        const result = await acknowledge({ id: alert.id, version: alert.version });
        if (result.error) { stale = isStale(result.error); error = stale ? t("today.staleAlert") : describeApiError(result.error); break; }
      }
      if (!error) toast.success(t("today.acknowledged"));
    }
    // a refused write that is not stale changed nothing: free the row; a stale one reads the page again, and so does a done one
    if (error && !stale) busyRef.current.delete(item.key);
    else if (busyRef.current.has(item.key)) busyRef.current.set(item.key, { stamp: stampOf(item), after: request.current });
    if (stale) void today.refetch();
    redraw();
    if (error) setErrors((current) => ({ ...current, [item.key]: error }));
  }

  // the single letters run the selected row's actions; never while typing, in a dialog or with a modifier held
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || isTypingTarget(event.target)) return;
      const item = shown[active];
      if (!item) return;
      const action = actionsOf(item, canAct).find((candidate) => KEY_OF[candidate] === event.key.toLowerCase());
      if (!action) return;
      event.preventDefault();
      void run(item, action);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const total = Object.values(totals(sections ?? {})).reduce<number>((sum, count) => sum + (count ?? 0), 0);
  const name = (me.name ?? "").trim().split(/\s+/)[0] || me.email;
  const hour = Number(formatClock(now.toISOString()).slice(0, 2));
  const canOnboard = hasPermission(me, "clients.onboard");
  const canLeads = hasPermission(me, "crm.view") || hasPermission(me, "crm.manage");

  const lead = sections && total === 0 ? t("today.leadNone") : tc("today.lead", total);
  const header = (
    <PageHeader level={1} className="mb-0" eyebrow={formatLongDay(cairoToday(now), language)} title={<Msg text={t(greetingKey(hour))} values={{ name: <Iso>{name}</Iso> }} />}
      subtitle={sections ? emphasised(lead).map((part, index) => (part.strong ? <span key={index} className="font-medium text-t1">{part.text}</span> : <span key={index}>{part.text}</span>)) : undefined}
      actions={canLeads || canOnboard ? (
        <>
          {canLeads ? <Button asChild variant="secondary"><Link to="/crm/leads">{t("nav.leads")}</Link></Button> : null}
          {canOnboard ? <Button asChild><Link to="/onboarding">{t("nav.onboard")}</Link></Button> : null}
        </>
      ) : undefined} />
  );

  if (today.error && !sections) {
    return (
      <div className="flex flex-col gap-7">
        {header}
        <section className="flex flex-col items-start gap-3" role="alert">
          <h2 className="m-0 text-section font-semibold text-t1">{t("today.error.title")}</h2>
          <p className="m-0 text-meta text-t3">{describeApiError(today.error)}</p>
          <Button variant="secondary" onClick={() => void today.refetch()}>{t("common.tryAgain")}</Button>
        </section>
      </div>
    );
  }
  if (!sections) {
    return (
      <div className="flex flex-col gap-7">
        {header}
        <p aria-busy="true" role="status" className="m-0 text-meta text-t3">{t("today.loading")}</p>
      </div>
    );
  }
  if (Object.keys(sections).length === 0) {
    return (
      <div className="flex flex-col gap-7">
        {header}
        <section className="flex flex-col items-start gap-3">
          <h2 className="m-0 text-section font-semibold text-t1">{t("today.none.title")}</h2>
          <p className="m-0 max-w-[60ch] text-meta text-t3">{t("today.none.body")}</p>
        </section>
      </div>
    );
  }

  const count = totals(sections);
  const rows = listed(sections);
  const followUps = sections.follow_ups;
  const overdue = followUps?.results.filter((row) => row.status === "overdue").length ?? 0;
  const invoices = sections.invoices;
  const alerts = sections.alerts;
  const onboardings = sections.onboardings;
  const kpis: Kpi[] = [];
  if (followUps) {
    kpis.push({
      label: t("today.kpi.followUps"), value: followUps.count,
      subline: overdue === 0 ? t("today.kpi.noneOverdue") : followUps.count > followUps.results.length && overdue === followUps.results.length ? t("today.kpi.overdueMore", { count: overdue }) : tc("today.kpi.overdue", overdue),
      tone: overdue > 0 ? "danger" : "neutral",
    });
  }
  if (invoices) {
    const oldest = invoices.results[0]?.days_overdue;
    kpis.push({ label: t("today.kpi.invoices"), value: invoices.count, subline: oldest ? t("today.kpi.oldest", { dur: days(tc, oldest) }) : t("today.kpi.noInvoices") });
  }
  if (alerts) {
    kpis.push({
      label: t("today.kpi.alerts"), value: alerts.by_severity.critical,
      subline: alerts.count > 0 ? t("today.kpi.alertsOpen", { count: alerts.count }) : t("today.kpi.noAlerts"), tone: alerts.by_severity.critical > 0 ? "danger" : "neutral",
    });
  }
  if (fleet && figures) {
    // the artboard's fourth figure; a person who does not read servers keeps "In onboarding" there
    kpis.push({
      label: t("today.kpi.fleet"), value: `${figures.up} / ${figures.total}`,
      subline: figures.attention === 0 ? t("today.kpi.fleetOk") : tc("today.kpi.fleetBad", figures.attention),
      tone: figures.tone === "warning" ? "neutral" : figures.tone,
    });
  } else if (onboardings) {
    kpis.push({ label: t("today.kpi.onboardings"), value: onboardings.count, subline: onboardings.results[0] ? <Msg text={t("today.kpi.latest")} values={{ name: <Iso>{onboardings.results[0].client.name}</Iso> }} /> : t("today.kpi.noOnboardings") });
  }

  const hidden = Object.entries(count).reduce((sum, [kind, value]) => (filter === "all" || filter === kind ? sum + Math.max(0, (value ?? 0) - rows[kind as Kind]) : sum), 0);
  const kinds = (["followUp", "money", "alert", "onboarding"] as const).filter((kind) => count[kind] !== null);
  const seeAll = kinds.filter((kind) => (filter === "all" || filter === kind) && (count[kind] ?? 0) > rows[kind]);
  const filters = FILTERS.filter((entry) => entry.key === "all" || count[entry.key] !== null)
    .map((entry) => ({ key: entry.key, label: t(entry.label), count: entry.key === "all" ? total : count[entry.key] ?? 0 }));

  return (
    <div className="flex flex-col gap-7">
      {header}
      <KpiStrip items={kpis} className={{ 1: "sm:grid-cols-1", 2: "sm:grid-cols-2", 3: "sm:grid-cols-3", 4: "sm:grid-cols-4" }[kpis.length as 1 | 2 | 3 | 4]} />
      <section aria-label={t("today.needs")} className="flex flex-col gap-1.5">
        <SectionHeader title={t("today.needs")} count={total} filters={filters} active={filter} onFilter={(key) => { setFilter(key as Filter); setSelKey(null); }} />
        {shown.length === 0 ? (
          <div className="px-4 py-6">
            <p className="m-0 text-row font-medium text-t1">{filter === "all" ? t("today.emptyTitle") : t("today.emptyFilter")}</p>
            {filter === "all" ? <p className="m-0 mt-1 max-w-[60ch] text-meta text-t3">{t("today.emptyBody")}</p> : null}
          </div>
        ) : (
          <ListRows label={t("today.listLabel")}>
            {shown.map((item, index) => (
              <Row key={item.key} item={item} actions={actionsOf(item, canAct)} busy={busyRef.current.has(item.key)} error={errors[item.key]}
                selected={index === active} onRun={(action) => void run(item, action)} props={rowProps(index)} now={now} />
            ))}
          </ListRows>
        )}
        <p className="m-0 flex flex-wrap items-center gap-x-1.5 gap-y-1 px-4 py-2.5 text-section text-t3">
          <span className="flex gap-1"><Kbd>J</Kbd><Kbd>K</Kbd></span> {t("keys.move")} · <Kbd>Enter</Kbd> {t("keys.open")}
          {hidden > 0 ? <> · <span className="font-medium text-t1">{tc("today.more", hidden)}</span></> : null}
          {seeAll.map((kind) => <span key={kind}> · <Link to={SEE_ALL[kind].to} className="text-primary-text hover:underline">{t(SEE_ALL[kind].label)}</Link></span>)}
        </p>
      </section>
      <TodayRail sections={sections} items={all} now={now} fleet={fleet} figures={figures} />
    </div>
  );
}

function Row({ item, actions, busy, error, selected, onRun, props, now }: {
  item: Item;
  actions: Action[];
  busy: boolean;
  error: string | undefined;
  selected: boolean;
  onRun: (action: Action) => void;
  props: ReturnType<ReturnType<typeof useListKeys>["rowProps"]>;
  now: Date;
}) {
  const { t, tc, language } = useT();
  const tx = useBoardText();
  let title: ReactNode;
  let meta: ReactNode;
  if (item.kind === "followUp") {
    title = <Iso>{item.row.title}</Iso>;
    const when = item.row.status === "overdue"
      ? t("today.meta.overdueBy", { dur: item.overdueDays > 0 ? days(tc, item.overdueDays) : duration(tc, item.overdueMs) })
      : t("today.meta.dueToday");
    meta = <Joined parts={[<Iso>{item.row.prospect_name}</Iso>, when]} />;
  } else if (item.kind === "money") {
    const { row } = item;
    title = <>{t("today.invoice")} <Num>{row.number ?? "—"}</Num></>;
    meta = <Joined parts={[
      <Iso>{row.client.name}</Iso>,
      row.total_minor === null ? t("today.invoice.hidden") : <Num>{formatMinor(row.total_minor, row.currency)}</Num>,
      t("today.meta.overdueBy", { dur: days(tc, row.days_overdue) }),
    ]} />;
  } else if (item.kind === "alert") {
    // an Arabic sentence stands bare, so that the row reads its direction from it and cuts a long one at its end
    const arabic = language === "ar" ? alertTextAr(item.rows[0]!.text) : null;
    title = <>{arabic ?? <Iso>{item.rows[0]!.text}</Iso>}{item.rows.length > 1 && <> <Num className="font-normal text-t3">×{item.rows.length}</Num></>}</>;
    meta = t("today.meta.opened", { dur: duration(tc, now.getTime() - openedMs(item.rows)) });
  } else {
    title = <Msg text={t("today.onboarding.waiting")} values={{ client: <Iso>{item.row.client.name}</Iso>, step: <Iso>{stepText(item.row.current_step, tx)}</Iso> }} />;
    meta = <Joined parts={[
      t("today.meta.steps", { done: item.row.steps_done, total: item.row.steps_total }),
      t("today.meta.saved", { dur: duration(tc, now.getTime() - Date.parse(item.row.updated_at)) }),
    ]} />;
  }

  const [primary] = actions;
  return (
    <ListRow
      {...props}
      selected={selected}
      time={item.time}
      status={item.status}
      statusLabel={t(STATUS_LABEL[item.status])}
      tag={t(TAG[item.kind])}
      title={title}
      meta={error ? <span role="alert" className="text-danger"><Iso>{error}</Iso></span> : meta}
      onOpen={() => onRun("open")}
      actions={actions.map((action) => {
        const label = action === "open" && item.kind === "onboarding" ? t("today.action.continue") : t(LABEL[action]);
        const variant = action === primary && selected ? "default" : action === "snooze" ? "ghost" : "secondary";
        return (
          <span key={action} className="flex items-center gap-1.5">
            {action === "open"
              ? <Button asChild variant={variant}><Link to={item.open}>{label}</Link></Button>
              : <Button variant={variant} disabled={busy} onClick={() => onRun(action)}>{label}</Button>}
            {selected ? <Kbd className={cn("max-sm:hidden")}>{KEY_OF[action].toUpperCase()}</Kbd> : null}
          </span>
        );
      })}
    />
  );
}
