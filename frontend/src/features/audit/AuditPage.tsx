import { ArrowLeft, ChevronDown, Info, ScrollText, X } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";

import { SearchBox } from "@/components/crm/SearchBox";
import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { AUDIT_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { DateText, Mono, Soon } from "@/features/finance/expenses/bits";
import { EmptyBlock, ErrorBanner, LoadingLine } from "@/features/finance/expenses/states";
import { FIELD_WORDS } from "@/features/fleet/hub/activityText";
import { Row } from "@/features/fleet/hub/parts";
import { useGetUsersQuery } from "@/features/rbac/rbacApi";
import { useT } from "@/i18n";
import { AUDIT_ACTION_AR } from "@/i18n/auditActions";
import { actionsSaying, auditSentence } from "@/i18n/auditSentences";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cairoDayOf, cairoToday, dayPlus, formatClock, formatDayIn, formatExactIn, formatMonthIn } from "@/lib/datetime";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type AuditEvent, cursorOf, useAuditActionsQuery, useAuditEventsQuery } from "./auditApi";
import { type AuditRow, dayBoundary, toRow } from "./details";

const FILTERS = ["search", "actor", "area", "outcome", "action", "target_type", "target_id", "period", "from", "to"] as const;
type FilterName = (typeof FILTERS)[number];

const AREAS = [["people", "Sign-in and team"], ["clients", "Clients"], ["leads", "Leads"], ["money", "Money"], ["servers", "Servers"], ["releases", "Deployments and releases"], ["features", "Features files"], ["ai", "Khatwa AI"], ["other", "Alerts and the rest"]] as const;
const PERIODS = [["today", "Today · section"], ["", "Last 7 days"], ["30d", "Last 30 days"], ["all", "Any time"], ["custom", "Choose the days"]] as const;
/** How many days back a period starts; "all" and "custom" have none. */
const DAYS_BACK: Record<string, number> = { today: 0, "": 6, "30d": 29 };
/** A search that finds more actions than the server takes is too wide to answer in full. */
const MOST_ACTIONS = 100;

/** Who acted when nobody was signed in: the log's own words for it. */
const MACHINES: Record<string, string> = { system: "The panel", host: "The host (by command)", anonymous: "Not signed in" };
const TARGETS: Record<string, string> = {
  client: "Client", server: "Server", deployment: "Deployment", package: "Package", prospect: "Lead", release: "Release", role: "Role", staff_user: "Person",
};
const REFUSALS: Record<string, string> = {
  permission_denied: "Their role does not allow it.", step_up_required: "No fresh code was entered.", stale_version: "Someone else had changed it first.",
  throttled: "Too many tries in a short time.", owner_required: "Only an Owner may do it.", owner_only: "Only an Owner may do it.",
  self_approval: "Nobody approves their own request.", escalation: "It gives more than they have themselves.", assign_exceeds_actor: "It gives more than they have themselves.",
};

function useFilters() {
  const filters: Record<FilterName, [string, (value: string) => void]> = {
    search: useUrlFilter("search", ""), actor: useUrlFilter("actor", ""), area: useUrlFilter("area", ""), outcome: useUrlFilter("outcome", ""),
    action: useUrlFilter("action", ""), target_type: useUrlFilter("target_type", ""), target_id: useUrlFilter("target_id", ""),
    period: useUrlFilter("period", ""), from: useUrlFilter("from", ""), to: useUrlFilter("to", ""),
  };
  const [cursor, setCursor] = useUrlFilter("cursor", "");
  const [event, setEvent] = useUrlFilter("event", "");
  const values = Object.fromEntries(FILTERS.map((name) => [name, filters[name][0]])) as Record<FilterName, string>;
  if ((values.from || values.to) && !values.period) values.period = "custom"; // a link that names the days only
  function apply(next: Partial<Record<FilterName, string>>) {
    // Only the names given: a render's other values may already be out of date.
    for (const name of FILTERS) if (next[name] !== undefined) filters[name][1](next[name].trim());
    setCursor("");
    setEvent("");
  }
  return { values, apply, cursor, event, setEvent, setCursor: (value: string) => { setCursor(value); setEvent(""); } };
}

/** The event in words. A name keeps its own direction inside an Arabic sentence. */
function useSentence() {
  const { language } = useT();
  const fill = useFilledBoardText();
  return (row: AuditRow) => {
    const { values } = row;
    const months = Object.fromEntries(["period", "month"].map((key) => [key, /^\d{4}-\d{2}/.test(values[key] ?? "") ? formatMonthIn(values[key]!.slice(0, 7), language) : values[key] ?? ""]));
    const isolate = language === "ar" ? (value: string) => `\u2068${value}\u2069` : undefined;
    const said = auditSentence(row.action, language, { ...values, ...months, t: row.targetName }, isolate)
      ?? (language === "ar" && Object.hasOwn(AUDIT_ACTION_AR, row.action) ? AUDIT_ACTION_AR[row.action]! : row.actionLabel || row.action || "—");
    return row.outcome === "refused" ? fill("Tried, and was refused: {what}", { what: said }) : said;
  };
}

function usePerson() {
  const tx = useBoardText();
  return (row: AuditRow) => (!row.actorId && Object.hasOwn(MACHINES, row.actorLabel) ? tx(MACHINES[row.actorLabel]!) : row.actorName || "—");
}

const initials = (name: string) => name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((word) => [...word][0]).join("").toUpperCase();

function Person({ row }: { row: AuditRow }) {
  const name = usePerson()(row);
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span aria-hidden="true" className="flex size-6 flex-none items-center justify-center rounded-full bg-track text-[10px] font-semibold text-t2">{row.actorId ? initials(name) : "–"}</span>
      <span dir="auto" title={name} className="min-w-0 truncate text-[13.5px] font-medium text-t1">{name}</span>
    </span>
  );
}

function Outcome({ outcome }: { outcome: string }) {
  const tx = useBoardText();
  if (outcome !== "success" && outcome !== "refused") return <StatusBadge>{outcome || "—"}</StatusBadge>;
  return <StatusBadge tone={outcome === "success" ? "ok" : "warn"} dot>{tx(outcome === "success" ? "Done" : "Refused · state")}</StatusBadge>;
}

/** Two in a row on a phone, their own width from there on. */
const HALF = "h-8 max-sm:w-[calc(50%-5px)]";
const COLS = "grid grid-cols-[52px_minmax(0,1fr)_auto] gap-x-3 min-[900px]:grid-cols-[56px_170px_minmax(0,1fr)_96px] min-[900px]:gap-x-4";

function EventRow({ row, current, chosen, onOpen }: { row: AuditRow; current: boolean; chosen: boolean; onOpen: () => void }) {
  const sentence = useSentence()(row);
  return (
    <li>
      <Button type="button" variant="bare" size="bare" onClick={onOpen} aria-current={current || undefined}
        className={cn(COLS, "min-h-[52px] w-full items-center rounded-lg px-3.5 py-2.5 text-start font-normal whitespace-normal", current ? (chosen ? "bg-blue-tint" : "hover:bg-soft xl:bg-blue-tint") : "hover:bg-soft")}>
        <span><Mono className="text-[12.5px] text-t2">{row.createdAt ? formatClock(row.createdAt) : "—"}</Mono></span>
        <span className="max-[899px]:hidden"><Person row={row} /></span>
        <span className="flex min-w-0 flex-col gap-1">
          <span className="min-[900px]:hidden"><Person row={row} /></span>
          <span className="text-[13.5px] leading-[1.55] text-t1 [overflow-wrap:anywhere] ar:text-[14px]">{sentence}</span>
        </span>
        <span><Outcome outcome={row.outcome} /></span>
      </Button>
    </li>
  );
}

/** What only an engineer needs: the ids, the codes and the event's stored details, closed until asked for. */
function Raw({ row }: { row: AuditRow }) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  const lines: [string, string][] = [
    [tx("Action code"), row.action], [tx("Event number"), row.key.startsWith("row-") ? "" : row.key], [tx("Account"), row.actorLabel], [tx("Account id"), row.actorId],
    [tx("Kind of target"), row.targetType], [tx("Target id"), row.targetId], [tx("Request id"), row.requestId], [tx("Network address"), row.ip],
  ];
  return (
    <div className="border-t border-line pt-3">
      <Button type="button" variant="ghost" size="sm" aria-expanded={open} onClick={() => setOpen(!open)} className="-ms-2">
        <ChevronDown aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 transition-transform", open && "rotate-180")} />{tx("Details")}
      </Button>
      {open && (
        <dl className="m-0 mt-2 flex flex-col gap-2 text-[12px]">
          {[...lines.filter(([, value]) => value), ...row.details].map(([label, value], index) => (
            <div key={`${label}-${index}`} className="flex flex-col gap-0.5">
              <dt className="text-t3"><bdi>{label}</bdi></dt>
              <dd dir="ltr" className="m-0 w-fit max-w-full font-mono text-t2 [overflow-wrap:anywhere]">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

function Entry({ row, onBack, onOnly }: { row: AuditRow; onBack: () => void; onOnly: (next: { actor: string } | { target_id: string }) => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const sentence = useSentence()(row);
  const person = usePerson()(row);
  const changed = row.fields.flatMap((name) => (Object.hasOwn(FIELD_WORDS, name) ? [FIELD_WORDS[name]![language]] : []));
  const rows: [string, ReactNode][] = [
    ["Who", <span key="w" dir="auto" className="text-[13.5px] font-medium text-t1">{person}</span>],
    ["When", <DateText key="t" className="text-[13px] text-t1">{formatExactIn(row.createdAt, language)}</DateText>],
    ...(row.targetName ? [[TARGETS[row.targetType] ?? "On what", <span key="o" dir="auto" className="text-[13.5px] text-t1 [overflow-wrap:anywhere]">{row.targetName}</span>] as [string, ReactNode]] : []),
    ...(changed.length ? [["What changed", <span key="c" className="py-2 text-[13px] leading-[1.6] text-t1">{changed.join(language === "ar" ? "، " : ", ")}</span>] as [string, ReactNode]] : []),
    ["Result", <Outcome key="r" outcome={row.outcome} />],
    ...(row.outcome === "refused" ? [["Why", <span key="y" className="py-2 text-[13px] leading-[1.6] text-t1">{tx(Object.hasOwn(REFUSALS, row.refusal) ? REFUSALS[row.refusal]! : "The panel did not allow it. The code is in the details.")}</span>] as [string, ReactNode]] : []),
  ];
  return (
    <>
      <Button type="button" variant="ghost" size="sm" onClick={onBack} className="-ms-2 self-start xl:hidden">
        <ArrowLeft aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Back to the list")}
      </Button>
      <h2 id="audit-entry" tabIndex={-1} className="m-0 text-[15.5px] font-semibold leading-[1.6] text-t1 outline-none [overflow-wrap:anywhere]">{sentence}</h2>
      <div className="[&>div>span:first-child]:w-[92px]">{rows.map(([label, value], index) => <Row key={label} label={tx(label)} first={index === 0}>{value}</Row>)}</div>
      {(row.actorId || row.targetId) && (
        <div className="flex flex-wrap gap-2">
          {row.actorId && <Button type="button" variant="secondary" size="compact" onClick={() => onOnly({ actor: row.actorId })}>{tx("Only this person")}</Button>}
          {row.targetId && <Button type="button" variant="secondary" size="compact" onClick={() => onOnly({ target_id: row.targetId })}>{tx("Everything about this")}</Button>}
        </div>
      )}
      <Raw row={row} />
    </>
  );
}

/** A filter the page got from a link or from an entry: said in words, and taken off with one press. */
function Chip({ children, onClear }: { children: string; onClear: () => void }) {
  const tx = useBoardText();
  return (
    <span className="inline-flex h-7 max-w-full items-center gap-1 rounded-md bg-blue-tint ps-2.5 pe-1 text-[12.5px] font-medium text-primary-text">
      <span className="truncate">{children}</span>
      <Button type="button" variant="ghost" size="icon" aria-label={`${tx("Remove filter")}: ${children}`} onClick={onClear} className="size-5 text-primary-text"><X aria-hidden="true" strokeWidth={1.75} className="size-3" /></Button>
    </span>
  );
}

/**
 * The audit log (Screen 40; SECURITY_AND_PERMISSIONS.md §7), read only: every event as one plain sentence, by day, with
 * the ids and codes behind "Details". Every filter is in the URL. There is no write or delete control: the API has none.
 */
export function AuditPage() {
  const me = useMe();
  const { language } = useT();
  const tx = useBoardText();
  const seesAll = hasPermission(me, "audit.view", "all");
  const readsUsers = seesAll && ["users.view", "users.manage"].some((key) => hasPermission(me, key, "all"));
  const { values, apply, cursor, setCursor, event, setEvent } = useFilters();
  const actions = useAuditActionsQuery(undefined, { skip: !values.search });
  const users = useGetUsersQuery(undefined, { skip: !readsUsers }).currentData;
  const words = useMemo(() => {
    const known = new Set((Array.isArray(actions.data?.results) ? actions.data.results : []).map(({ key }) => key));
    return actionsSaying(values.search, language, (action) => known.has(action));
  }, [actions.data, values.search, language]);
  const tooWide = words.length > MOST_ACTIONS;
  const back = DAYS_BACK[values.period];
  const custom = values.period === "custom";
  const waitingWords = Boolean(values.search) && actions.isLoading;
  const events = useAuditEventsQuery({
    search: values.search, search_action: values.search ? words.join(",") : "", area: values.area,
    actor: values.actor, action: values.action, target_type: values.target_type, target_id: values.target_id, outcome: values.outcome,
    since: back !== undefined ? dayBoundary(dayPlus(cairoToday(), -back), false) : custom ? dayBoundary(values.from, false) : "",
    until: custom ? dayBoundary(values.to, true) : "",
    cursor,
  }, { skip: waitingWords || tooWide });
  const data = tooWide ? undefined : events.currentData;
  const rows = (Array.isArray(data?.results) ? data.results : []).map((one: Partial<AuditEvent> | null, index) => toRow(one, index));
  const shown = event ? rows.find((row) => row.key === event) : rows[0];
  const newer = cursorOf(data?.previous ?? null);
  const older = cursorOf(data?.next ?? null);
  const problems = Object.values(fieldErrors(events.error)).flat();
  const filtered = FILTERS.some((name) => values[name]) || Boolean(cursor);
  const clear = () => apply(Object.fromEntries(FILTERS.map((name) => [name, ""])));

  const location = useLocation();
  const navigate = useNavigate();
  const list = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  useEffect(() => {
    // on a narrow screen the entry replaces the list: the focus goes with it, and comes back
    if (!opened.current) return;
    opened.current = false;
    if (event && list.current?.offsetParent === null) document.getElementById("audit-entry")?.focus();
    else if (!event) list.current?.focus();
  }, [event]);
  /** On a narrow screen an entry is a page of its own: the browser's Back leads from it to the list. */
  function open(key: string) {
    opened.current = key !== event;
    if (key && !event && window.matchMedia?.("(max-width: 1279px)").matches) {
      const query = new URLSearchParams(location.search);
      query.set("event", key);
      void navigate({ search: query.toString() }, { state: { fromList: true } });
    } else if (!key && event && (location.state as { fromList?: boolean } | null)?.fromList) void navigate(-1);
    else setEvent(key);
  }

  // the team when this person may read it, else the people on the page; the chosen one always has a line
  const people = new Map<string, string>((users ?? []).map((user) => [user.id, user.name || user.email]));
  if (!users) for (const row of rows) if (row.actorId) people.set(row.actorId, row.actorName);
  if (values.actor && !people.has(values.actor)) people.set(values.actor, tx("One person"));

  const today = cairoToday();
  const yesterday = dayPlus(today, -1);
  const days: { day: string; rows: AuditRow[] }[] = [];
  for (const row of rows) {
    const day = cairoDayOf(row.createdAt);
    if (days.at(-1)?.day !== day) days.push({ day, rows: [] });
    days.at(-1)!.rows.push(row);
  }
  const dayName = (day: string) => (day === today ? tx("Today · section") : day === yesterday ? tx("Yesterday") : day ? formatDayIn(day, language) : "—");
  const picker = (label: string, name: "from" | "to") => (
    <DatePicker aria-label={tx(label)} placeholder={tx(label)} value={values[name]} display={(day) => formatDayIn(day, language)} onChange={(day) => apply({ period: "custom", [name]: day })} className={cn(HALF, "sm:w-[150px]")} />
  );

  return (
    <SettingsFrame title={tx("Audit log")} at={AUDIT_PATH}
      action={<Soon><Button type="button" variant="secondary" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export · control")}</Button></Soon>}>
      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBox label={tx("Search the log")} value={values.search} maxLength={100} onChange={(search) => apply({ search })} />
        {seesAll && (
          <SelectField aria-label={tx("Person")} value={values.actor} onValueChange={(actor) => apply({ actor })} className={cn(HALF, "sm:w-[170px]")}
            options={[{ value: "", label: tx("All people") }, ...[...people].map(([value, label]) => ({ value, label }))]} />
        )}
        <SelectField aria-label={tx("Part of the panel")} value={values.area} onValueChange={(area) => apply({ area })} className={cn(HALF, "sm:w-[190px]")}
          options={[{ value: "", label: tx("The whole panel") }, ...AREAS.map(([value, label]) => ({ value, label: tx(label) }))]} />
        <SelectField aria-label={tx("Period")} value={values.period} onValueChange={(period) => apply({ period, from: "", to: "" })} className={cn(HALF, "sm:w-[150px]")}
          options={PERIODS.map(([value, label]) => ({ value, label: tx(label) }))} />
        <SelectField aria-label={tx("Result")} value={values.outcome} onValueChange={(outcome) => apply({ outcome })} className={cn(HALF, "sm:w-[150px]")}
          options={[{ value: "", label: tx("Every result") }, { value: "success", label: tx("Done") }, { value: "refused", label: tx("Refused · state") }]} />
        {custom && <>{picker("From day", "from")}{picker("To day", "to")}</>}
        {values.target_id && <Chip onClear={() => apply({ target_id: "", target_type: "" })}>{shown?.targetId === values.target_id && shown.targetName ? shown.targetName : tx("One thing only")}</Chip>}
        {values.target_type && !values.target_id && <Chip onClear={() => apply({ target_type: "" })}>{tx(TARGETS[values.target_type] ?? "One kind of thing")}</Chip>}
        {values.action && <Chip onClear={() => apply({ action: "" })}>{auditSentence(values.action, language, {}) ?? values.action}</Chip>}
      </div>

      {tooWide ? <EmptyBlock icon={ScrollText} title={tx("Write a longer word")} text={tx("Too many kinds of events have this word in them.")} />
        : problems.length > 0 ? <FormError message={tx("These filters do not work together. Clear them and try again.")} />
        : events.isError && <ErrorBanner title={tx("We could not load the audit log")} retrying={events.isFetching} onRetry={() => void events.refetch()} />}
      {problems.length > 0 && <Button type="button" variant="secondary" className="self-start" onClick={clear}>{tx("Clear filters")}</Button>}
      {!tooWide && !data && !events.isError && <LoadingLine>{tx("Loading")}</LoadingLine>}
      {data && rows.length === 0 && (
        <EmptyBlock icon={ScrollText} title={tx("Nothing happened here")} text={tx(filtered ? "Try another word, or clear the filters." : "Nothing was recorded in the last 7 days.")}>
          {filtered ? <Button type="button" variant="secondary" onClick={clear}>{tx("Clear filters")}</Button> : <Button type="button" variant="secondary" onClick={() => apply({ period: "all" })}>{tx("Any time")}</Button>}
        </EmptyBlock>
      )}

      {rows.length > 0 && (
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_330px]">
          <div ref={list} tabIndex={-1} className={cn("flex min-w-0 flex-col gap-3 outline-none", event && "max-xl:hidden")}>
            <div className="rounded-xl border border-line px-1.5 py-1.5">
              <div aria-hidden="true" className={cn(COLS, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3 max-[899px]:hidden ar:text-[12.5px]")}>
                <span>{tx("Time")}</span><span>{tx("Person")}</span><span>{tx("What happened")}</span><span>{tx("Result")}</span>
              </div>
              {days.map(({ day, rows: ofDay }, index) => (
                <Fragment key={`${day}-${index}`}>
                  <h2 id={`audit-day-${index}`} className="m-0 px-3.5 pb-1 pt-4 text-[12.5px] font-semibold text-t2">{dayName(day)}</h2>
                  <ol aria-labelledby={`audit-day-${index}`} className="m-0 flex list-none flex-col gap-0.5 p-0">
                    {ofDay.map((row) => <EventRow key={row.key} row={row} current={row.key === shown?.key} chosen={event !== ""} onOpen={() => open(row.key)} />)}
                  </ol>
                </Fragment>
              ))}
            </div>
            {(newer || older) && (
              <nav aria-label={tx("Pages")} className="flex justify-between gap-3">
                <Button type="button" variant="secondary" size="compact" disabled={!newer} onClick={() => setCursor(newer)}>{tx("Newer")}</Button>
                <Button type="button" variant="secondary" size="compact" disabled={!older} onClick={() => setCursor(older)}>{tx("Older")}</Button>
              </nav>
            )}
          </div>
          <div className={cn("flex min-w-0 flex-col gap-3", !event && "max-xl:hidden")}>
            {shown ? (
              <article aria-labelledby="audit-entry" className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line px-[18px] py-4">
                <Entry key={shown.key} row={shown} onBack={() => open("")} onOnly={(next) => apply({ search: "", actor: "", area: "", outcome: "", action: "", target_type: "", target_id: "", ...next })} />
              </article>
            ) : (
              <div className="flex flex-col items-start gap-3 rounded-xl border border-dashed border-line-panel px-[18px] py-6 text-[13px] text-t3">
                <span>{tx("This entry is not in this list.")}</span>
                <Button type="button" variant="secondary" onClick={() => open("")}>{tx("Back to the list")}</Button>
              </div>
            )}
          </div>
        </div>
      )}
      <div role="note" className="flex items-start gap-2.5 rounded-[10px] bg-soft px-3.5 py-3 text-[12.5px] leading-[1.7] text-t2">
        <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] flex-none text-t3" />
        <span>{!seesAll && <>{tx("You see only what you did yourself.")} </>}{tx("The log cannot be edited or turned off. It records who did what, never a password or a secret.")}</span>
      </div>
    </SettingsFrame>
  );
}
