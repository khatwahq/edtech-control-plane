import { ArrowRight, Bell, Info, TriangleAlert } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { SearchBox } from "@/components/crm/SearchBox";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SelectField } from "@/components/ui/select-field";
import { SheetContent } from "@/components/ui/sheet";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { EmptyBlock, ErrorBanner, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable } from "@/features/finance/page/parts";
import { Row } from "@/features/fleet/hub/parts";
import { InboxTop } from "@/features/inbox/InboxTop";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useT } from "@/i18n";
import { ALERT_KIND_TITLES } from "@/i18n/alertKinds";
import { alertTextAr } from "@/i18n/alertText";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatRowTimeIn, formatExactIn } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Alert, type AlertDetail, type DeliveryState, type Severity, useAcknowledgeAlertMutation, useGetAlertQuery, useGetAlertsQuery } from "./alertsApi";
import { openableLink } from "./links";

const FILTERS = ["search", "state", "severity"] as const;
const PAGE_SIZE = 50; // the API's page
const COLS = "min-[761px]:grid-cols-[110px_minmax(0,1fr)_170px_140px_120px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]! gap-x-4 px-4";

const SEVERITY: Record<Severity, [string, BadgeTone]> = { critical: ["Critical", "bad"], warning: ["Warning", "warn"], info: ["Info · state", "blue"] };
const STATE: Record<Alert["state"], [string, BadgeTone]> = {
  open: ["Not acknowledged", "neutral"], acknowledged: ["Acknowledged", "blue"], resolved: ["Resolved · state", "ok"],
};
/** The URL keeps `state` empty for the default; the API is asked for `active` (open or acknowledged) then. */
const SHOWN = [["", "Active · control"], ["open", "Not acknowledged · control"], ["acknowledged", "Acknowledged · control"], ["resolved", "Resolved · control"]] as const;
const SENT: Record<DeliveryState, string> = {
  sent: "{n} sent", pending: "{n} waiting or being retried", failed: "{n} not delivered", cancelled: "{n} cancelled (the person may no longer read alerts)",
};

/** What happened, in the reader's language: English says the server's own sentence; Arabic the kind's title, with the name under it. */
function useAlertWords() {
  const { language } = useT();
  return (alert: Alert) => {
    const title = language === "ar" && Object.hasOwn(ALERT_KIND_TITLES, alert.kind) ? ALERT_KIND_TITLES[alert.kind]!.ar : alert.text;
    const name = alert.subject_name && !title.includes(alert.subject_name) ? alert.subject_name : "";
    return { title, name };
  };
}

function When({ value }: { value: string }) {
  const { language } = useT();
  return <DateText className="text-[13px] text-t1">{formatExactIn(value, language)}</DateText>;
}

/** The state that a refused acknowledgement found the alert in, when it is no longer open; "" while there is still something to acknowledge. */
function settledState(error: ApiError | undefined): "" | "acknowledged" | "resolved" {
  if (error?.code === "already_acknowledged") return "acknowledged";
  if (error?.code === "alert_resolved") return "resolved";
  const state = staleCurrent<Alert>(error)?.state;
  return state && state !== "open" ? state : "";
}

function Acknowledge({ alert, size }: { alert: Alert; size: "compact" | "default" }) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  const [acknowledge] = useAcknowledgeAlertMutation();
  const run = async (version: number) => {
    const result = await acknowledge({ id: alert.id, version });
    const now = settledState(result.error as ApiError | undefined);
    if (now) { // nothing is left to decide: say so and go
      setOpen(false);
      toast.info(tx(now === "acknowledged" ? "Someone else acknowledged it already." : "This alert has closed already."));
    }
    return result;
  };
  return (
    <ConfirmAction trigger="Acknowledge" size={size} open={open} onOpenChange={setOpen} title="Acknowledge this alert?" confirmLabel="Acknowledge" success="Alert acknowledged."
      description={<p>{tx("This records that you have seen it. It silences nothing: the alert stays open until its condition clears, and a worse state is still sent.")}</p>}
      version={alert.version} run={run}
      describe={(error) => ((error as Partial<ApiError>).code === "stale_version" ? "This alert changed just now. Have another look at it." : describeApiError(error))} />
  );
}

function Delivery({ alert }: { alert: AlertDetail }) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const channels = ([["email", "Email"], ["telegram", "Telegram"]] as const).filter(([channel]) => alert.delivery?.[channel]);
  if (channels.length === 0) return <p className="m-0 text-[13px] text-t3">{tx("No messages: this alert is shown here only.")}</p>;
  return (
    <ul aria-label={tx("Messages")} className="m-0 flex list-none flex-col gap-1.5 p-0 text-[13px]">
      {channels.map(([channel, label]) => {
        const counts = alert.delivery[channel]!;
        const parts = (Object.keys(SENT) as DeliveryState[]).filter((state) => counts[state] > 0).map((state) => fill(SENT[state], { n: counts[state] }));
        return <li key={channel} className={counts.failed > 0 ? "text-bad" : "text-t1"}><span className="font-medium">{tx(label)}:</span> {parts.join(language === "ar" ? "، " : ", ")}</li>;
      })}
    </ul>
  );
}

function AlertSheet({ id, canAck, close, returnFocus }: { id: string; canAck: boolean; close: () => void; returnFocus: () => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const wordsOf = useAlertWords();
  const me = useMe();
  const { currentData: alert, error, isFetching, refetch } = useGetAlertQuery(id);
  const link = openableLink(me, alert?.link);
  const words = alert && wordsOf(alert);
  const arabic = alert && language === "ar" ? alertTextAr(alert.text) : null;
  const rows: [string, ReactNode][] = !alert ? [] : [
    ["Severity", <StatusBadge key="s" tone={SEVERITY[alert.severity][1]} dot>{tx(SEVERITY[alert.severity][0])}</StatusBadge>],
    ["State · section", <StatusBadge key="t" tone={STATE[alert.state][1]} dot>{tx(STATE[alert.state][0])}</StatusBadge>],
    ...(alert.subject_name ? [[alert.subject_type === "client" ? "Client" : "Server", <span key="n" dir="auto" className="text-[13.5px] text-t1">{alert.subject_name}</span>] as [string, ReactNode]] : []),
    ["Opened", <When key="o" value={alert.opened_at} />],
    ["Last seen", <When key="l" value={alert.last_seen_at} />],
    ["Times seen", <Mono key="c" className="text-[13px] text-t1">{String(alert.times_seen)}</Mono>],
    ...(alert.resolved_at ? [["Resolved at", <When key="r" value={alert.resolved_at} />] as [string, ReactNode]] : []),
    ...(alert.acknowledged_at ? [["Acknowledged by", (
      <span key="a" className="flex flex-col py-1.5"><span dir="auto" className="w-fit text-[13.5px] text-t1">{alert.acknowledged_by_name ?? tx("Someone")}</span><When value={alert.acknowledged_at} /></span>
    )] as [string, ReactNode]] : []),
  ];
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-[480px]" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <div className="flex flex-col gap-[18px]">
          <div className="flex flex-col gap-1.5 pe-8">
            <DialogTitle className="text-[18px] leading-[1.45] [overflow-wrap:anywhere]">{words?.title ?? tx("Alert details")}</DialogTitle>
            <DialogDescription>{tx("The panel raised this alert. It closes by itself when its condition clears.")}</DialogDescription>
          </div>
          {!alert && ((error as Partial<ApiError> | undefined)?.status === 404
            ? <p className="m-0 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">{tx("This alert is not here any more, or it is not for your role.")}</p>
            : error ? <ErrorBanner title={tx("We could not load this alert")} retrying={isFetching} onRetry={() => void refetch()} /> : <LoadingLine>{tx("Loading")}</LoadingLine>)}
          {alert && (
            <>
              <div>{rows.map(([label, value], index) => <Row key={label} label={tx(label)} first={index === 0}>{value}</Row>)}</div>
              {/* the server's own sentence has the numbers the Arabic title leaves out */}
              {language === "ar" && words!.title !== alert.text && (
                <div className="rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
                  {arabic ? <p className="m-0 [overflow-wrap:anywhere]">{arabic}</p> : (
                    <>
                      <span className="mb-1 block text-[12px] text-t3">{tx("As the server wrote it")}</span>
                      <p dir="ltr" lang="en" className="m-0 [overflow-wrap:anywhere]">{alert.text}</p>
                    </>
                  )}
                </div>
              )}
              <section aria-label={tx("Messages")} className="flex flex-col gap-2">
                <h3 className="m-0 text-[13.5px] font-semibold text-t1">{tx("Messages")}</h3>
                <Delivery alert={alert} />
              </section>
              <div className="flex flex-wrap gap-2">
                {link && (
                  <Button asChild><Link to={link}><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx(alert.kind === "finance.report_conflict" ? "Resolve conflict" : "Open where it is handled")}</Link></Button>
                )}
                {canAck && alert.state === "open" && <Acknowledge alert={alert} size="default" />}
              </div>
            </>
          )}
        </div>
      </SheetContent>
    </Dialog>
  );
}

function AlertRow({ alert, canAck, onOpen }: { alert: Alert; canAck: boolean; onOpen: (opener: HTMLElement | null) => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const { title, name } = useAlertWords()(alert);
  const link = openableLink(useMe(), alert.link);
  const opener = useRef<HTMLButtonElement>(null);
  const severity = <StatusBadge tone={SEVERITY[alert.severity][1]} dot>{tx(SEVERITY[alert.severity][0])}</StatusBadge>;
  const time = <DateText className="text-[12.5px] text-t3">{formatRowTimeIn(alert.opened_at, new Date(), language)}</DateText>;
  return (
    <ListRow cols={`${COLS} min-h-[58px]`} onOpen={() => onOpen(opener.current)}>
      <div role="cell" className="max-[760px]:hidden">{severity}</div>
      <div role="cell" className="flex min-w-0 flex-col items-start gap-1 py-2">
        <Button ref={opener} type="button" variant="bare" size="bare" onClick={(event) => { event.stopPropagation(); onOpen(opener.current); }}
          className="text-start text-[13.5px] font-medium leading-[1.5] whitespace-normal text-t1 [overflow-wrap:anywhere] ar:text-[14px]">{title}</Button>
        {name && <span dir="auto" title={name} className="max-w-full truncate text-[12px] text-t3">{name}</span>}
        {alert.delivery_failed && (
          <span className="inline-flex items-center gap-1 text-[12px] text-bad"><TriangleAlert aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none" />{tx("A message was not delivered")}</span>
        )}
        <span className="mt-0.5 flex flex-wrap items-center gap-2 min-[761px]:hidden">{severity}{time}</span>
      </div>
      <div role="cell" className="max-[760px]:hidden"><StatusBadge tone={STATE[alert.state][1]} dot>{tx(STATE[alert.state][0])}</StatusBadge></div>
      <div role="cell" className="max-[760px]:hidden" title={formatExactIn(alert.opened_at, language)}>{time}</div>
      <div role="cell" className="flex justify-start max-[760px]:justify-end" onClick={(event) => event.stopPropagation()}>
        {alert.state !== "resolved" && link
          ? <Button asChild variant="secondary" size="compact"><Link to={link}>{tx("Fix")}</Link></Button>
          : canAck && alert.state === "open" && <Acknowledge alert={alert} size="compact" />}
      </div>
    </ListRow>
  );
}

/** Alerts (Screen 39; design/phase-3.md §6.1): what needs a look, newest first; acknowledge with alerts.ack. Nothing here closes an alert. */
export function AlertsPage() {
  const me = useMe();
  const { language } = useT();
  const tx = useBoardText();
  const canAck = hasPermission(me, "alerts.ack");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("alert", "");
  const alerts = useGetAlertsQuery({ ...values, state: values.state || "active", page });
  const gone = usePageThatExists(alerts.error, page, setPage);
  const opener = useRef<HTMLElement | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const data = alerts.currentData;
  const rows = data?.results ?? [];
  const filtered = Boolean(values.search || values.severity || values.state);
  const clear = <Button type="button" variant="secondary" onClick={() => apply({ search: "", severity: "", state: "" })}>{tx("Clear filters")}</Button>;

  return (
    <section className="flex min-w-0 flex-col gap-6">
      <InboxTop title="Alerts" count={data?.count} />
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="max-w-full overflow-x-auto">
          <SegmentedControl size="sm" label={tx("Show")} value={values.state} onValueChange={(state) => apply({ state })} options={SHOWN.map(([value, label]) => ({ value, label: tx(label) }))} />
        </div>
        <div className="ms-auto flex flex-wrap gap-2.5 max-[760px]:w-full">
          <SearchBox label={tx("Search by client or server")} value={values.search} maxLength={64} onChange={(search) => apply({ search })} className="w-[240px]" />
          <SelectField aria-label={tx("Severity")} value={values.severity} onValueChange={(severity) => apply({ severity })} className="h-8 w-[150px]"
            options={[{ value: "", label: tx("Every severity") }, ...(["critical", "warning", "info"] as const).map((value) => ({ value, label: tx(SEVERITY[value][0]) }))]} />
        </div>
      </div>
      <div role="note" className="flex items-start gap-2.5 rounded-[10px] bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
        <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] flex-none text-t3" />
        <span>{tx("You get an email with every alert, and a critical one also reaches you on Telegram. An alert closes by itself when the problem is over.")}</span>
      </div>
      {alerts.isError && !gone && <ErrorBanner title={tx("We could not load the alerts")} retrying={alerts.isFetching} onRetry={() => void alerts.refetch()} />}
      {!data && (gone || !alerts.isError) && <LoadingLine>{tx("Loading")}</LoadingLine>}
      {data && rows.length === 0 && (filtered
        ? <EmptyBlock icon={Bell} title={tx("No alert matches")} text={tx("Try another word, or clear the filters.")}>{clear}</EmptyBlock>
        : <EmptyBlock icon={Bell} title={tx("No alerts now")} text={tx("When something needs a look, it shows here and you get an email.")} />)}
      {rows.length > 0 && (
        <div ref={list} tabIndex={-1} className="outline-none">
          <ListTable label={tx("Alerts")} cols={COLS}
            head={<><Head>{tx("Severity")}</Head><Head>{tx("Alert · section")}</Head><Head>{tx("State · section")}</Head><Head>{tx("Opened")}</Head><Head><span className="sr-only">{tx("Actions")}</span></Head></>}
            foot={data!.previous || data!.next ? (
              <>
                <Mono>{`${(page - 1) * PAGE_SIZE + 1}–${(page - 1) * PAGE_SIZE + rows.length} / ${data!.count}`}</Mono>
                <span className="ms-auto flex gap-2">
                  <Button type="button" variant="secondary" size="compact" disabled={!data!.previous} onClick={() => setPage(page - 1)}>{tx("Previous")}</Button>
                  <Button type="button" variant="secondary" size="compact" disabled={!data!.next} onClick={() => setPage(page + 1)}>{tx("Next")}</Button>
                </span>
              </>
            ) : undefined}>
            {rows.map((alert) => <AlertRow key={alert.id} alert={alert} canAck={canAck} onOpen={(from) => { opener.current = from; setSelected(alert.id); }} />)}
          </ListTable>
        </div>
      )}
      {selected && (
        <AlertSheet key={selected} id={selected} canAck={canAck} close={() => setSelected("")} returnFocus={() => (opener.current?.isConnected ? opener.current : list.current)?.focus()} />
      )}
      <span className="sr-only" aria-live="polite" lang={language}>{alerts.isFetching && data ? tx("Loading") : ""}</span>
    </section>
  );
}
