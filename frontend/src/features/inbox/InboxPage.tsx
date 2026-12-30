import { ArrowLeft, ArrowRight, Check, Inbox as InboxIcon, Phone, RefreshCw, TriangleAlert } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { clientReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { openableLink } from "@/features/alerts/links";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Amount } from "@/features/fleet/hub/MoneyTab";
import { Row } from "@/features/fleet/hub/parts";
import { useT } from "@/i18n";
import { alertText } from "@/i18n/alertText";
import type { ApiError } from "@/lib/api/errors";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatDayIn, formatFeedTimeIn, formatMonthNameIn } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import {
  INBOX_CATEGORIES, INBOX_REFRESH, type InboxCategory, type InboxItem,
  useGetInboxCountsQuery, useGetInboxQuery, useMarkAllReadMutation, useMarkDoneMutation, useMarkReadMutation, useRestoreItemMutation,
} from "./inboxApi";
import { InboxTop } from "./InboxTop";
import { iconOf, subjectOf, TILE, titleOf, TONE } from "./item";

const FILTERS = ["category"] as const;
const PAGE_SIZE = 50; // the API's page
const CATEGORY_WORD: Record<InboxCategory, string> = { needs_action: "Needs action", money: "Money", platform: "Platform" };
const LINE_WORD: Record<string, string> = {
  base_fee: "Base fee", commission: "Support share", adjustment: "Adjustment", charge: "Service charge", order_credit: "Credit for reversed orders",
};

/** Today's clock, "Yesterday" or the day. Numbers are mono; Arabic words never are. */
function Time({ value }: { value: string }) {
  const { language } = useT();
  const text = formatFeedTimeIn(value, new Date(), language);
  const className = "flex-none text-[11.5px] text-t3";
  return (
    <time dateTime={value} className={className}>
      {language === "ar" && /[؀-ۿ]/.test(text) ? text : <Mono>{text}</Mono>}
    </time>
  );
}

function ItemRow({ item, current, chosen, onOpen }: { item: InboxItem; current: boolean; chosen: boolean; onOpen: () => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const Icon = iconOf(item);
  const unread = item.state === "unread";
  return (
    <li>
      <Button type="button" variant="bare" size="bare" onClick={onOpen} aria-current={current || undefined}
        className={cn(
          "w-full justify-start gap-3 rounded-lg px-3.5 py-3 text-start whitespace-normal",
          // nothing is chosen yet: the wide screen shows the first item beside the list, a narrow one shows the list alone
          current ? (chosen ? "bg-blue-tint" : "hover:bg-soft lg:bg-blue-tint") : "hover:bg-soft",
        )}>
        <span className={cn("size-[7px] flex-none rounded-full", unread && "bg-primary")}>{unread && <span className="sr-only">{tx("Unread")}</span>}</span>
        <span aria-hidden="true" className={cn("flex size-8 flex-none items-center justify-center rounded-[9px]", TILE[item.severity])}>
          <Icon className="size-4" strokeWidth={1.75} />
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-[3px]">
          <span className={cn("text-[13.5px] leading-[1.35] text-t1", unread ? "font-semibold" : "font-medium")}>{titleOf(item, language)}</span>
          {/* its own direction, so a long Latin name is cut at its end in Arabic too */}
          <span className="flex"><span dir="auto" title={subjectOf(item) || undefined} className="min-w-0 truncate text-[12px] font-normal text-t3">{subjectOf(item) || tx("The panel")}</span></span>
        </span>
        <Time value={item.raised_at} />
      </Button>
    </li>
  );
}

/** What the board draws but nothing backs yet: in its place, disabled, with a short "Soon" tooltip. */
function Reminder() {
  const tx = useBoardText();
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={tx("Soon")}>
        <span tabIndex={0} className="inline-flex">
          <Button type="button" disabled><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Send reminder on WhatsApp")}</Button>
        </span>
      </Tooltip>
    </TooltipProvider>
  );
}

const value = "text-[13.5px] text-t1";

function Facts({ item }: { item: InboxItem }) {
  const { language, tc } = useT();
  const tx = useBoardText();
  const { invoice, vendor, period } = item;
  const month = period ? formatMonthNameIn(period, language) : "";
  const late = invoice?.days_late || vendor?.days_late || 0;
  const due = invoice?.due_on ?? vendor?.due_on;
  const rows: [string, ReactNode][] = [];
  if (item.client) rows.push(["Client", <span key="c" dir="auto" className={value}>{item.client.name}</span>]);
  if (item.server) rows.push(["Server", <Mono key="s" className="text-[12.5px] text-t1">{item.server.name}</Mono>]);
  if (vendor) rows.push(["Vendor", <span key="v" dir="auto" className={value}>{vendor.name}</span>]);
  if (invoice) {
    const lines = invoice.line_kinds.map((kind) => tx(LINE_WORD[kind] ?? kind)).join(language === "ar" ? "، " : ", ");
    rows.push(["For", <span key="f" className={value}>{[lines, month].filter(Boolean).join(" · ")}</span>]);
    rows.push(["Amount", invoice.commission === "hidden"
      ? <span key="a" className="text-[12.5px] text-t3">{tx("Hidden for your role")}</span>
      : <Amount key="a" minor={invoice.total_minor} currency={invoice.currency} num="font-mono text-[12.5px] font-medium text-t1" unit="text-[12px] font-medium text-t1" />]);
  } else if (month) rows.push(["Month", <span key="m" className={value}>{month}</span>]);
  if (late > 0) rows.push(["Late", <StatusBadge key="l" tone="bad" dot>{tc("today.dur.day", late)}</StatusBadge>]);
  else if (due) rows.push(["Due", <span key="d" className={value}>{formatDayIn(due, language)}</span>]);
  if (rows.length === 0) return null;
  return <div className="flex flex-col">{rows.map(([label, content], index) => <Row key={label} label={tx(label)} first={index === 0}>{content}</Row>)}</div>;
}

function Detail({ item, onDone, busy, onBack }: { item: InboxItem; onDone: () => void; busy: boolean; onBack: () => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const me = useMe();
  const may = (keys: string[]) => keys.some((key) => hasPermission(me, key));
  const overdue = item.kind === "finance.invoice_overdue" && item.invoice !== null;
  const ways: [string, string][] = [];
  const link = openableLink(me, item.link);
  if (link) ways.push([link, "Open where it is handled"]);
  if (item.server && may(serverReaders)) ways.push([`/servers/${item.server.id}`, "Open server"]);
  if (item.client && may(clientReaders)) ways.push([`/clients/${item.client.id}`, "Open client"]);
  return (
    <>
      <Button type="button" variant="ghost" size="sm" onClick={onBack} className="-ms-2 self-start lg:hidden">
        <ArrowLeft aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Back to the list")}
      </Button>
      <div className="flex items-center gap-2.5">
        <StatusBadge tone={TONE[item.severity]} dot>{tx(CATEGORY_WORD[item.category])}</StatusBadge>
        <Time value={item.raised_at} />
      </div>
      <h2 id="inbox-item" tabIndex={-1} className="m-0 text-[22px] font-semibold leading-[1.4] text-t1 outline-none en:tracking-[-0.025em]">{titleOf(item, language)}</h2>
      <Facts item={item} />
      {/* the server's own sentence carries what the title leaves out; an overdue invoice is all in the rows above */}
      {!overdue && <p className="m-0 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.7] text-t2 [overflow-wrap:anywhere]"><bdi>{alertText(item.text, language)}</bdi></p>}
      <div className="flex flex-wrap gap-2">
        {overdue && <Reminder />}
        {ways.map(([to, label], index) => (
          <Button key={to} asChild variant={index === 0 && !overdue ? "default" : "secondary"}>
            <Link to={to}><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx(label)}</Link>
          </Button>
        ))}
        <Button type="button" variant="ghost" loading={busy} onClick={onDone}>{tx("Mark as done")}</Button>
      </div>
    </>
  );
}

function Box({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("rounded-xl border border-dashed border-line-panel px-5 py-[34px] text-center", className)}>{children}</div>;
}

const isStale = (error: unknown) => (error as Partial<ApiError> | undefined)?.code === "stale_version";

/** Inbox, my messages (Screen 26): the open alerts this person may see, each with their own read and done marks. */
export function InboxPage() {
  const tx = useBoardText();
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const category = INBOX_CATEGORIES.find((name) => name === values.category) ?? "";
  const [chosen, setChosen] = useUrlFilter("item", "");
  const inbox = useGetInboxQuery({ category, page }, INBOX_REFRESH);
  const counts = useGetInboxCountsQuery(undefined, INBOX_REFRESH).currentData;
  const [markRead] = useMarkReadMutation();
  const [markDone, done] = useMarkDoneMutation();
  const [restore] = useRestoreItemMutation();
  const [markAll, all] = useMarkAllReadMutation();
  const list = useRef<HTMLUListElement>(null);
  const opened = useRef(false);

  const gone = usePageThatExists(inbox.error, page, setPage);
  const data = inbox.currentData;
  const rows = data?.results ?? [];
  const unread = rows.filter((item) => item.state === "unread");
  const shown = chosen ? rows.find((item) => item.id === chosen) : rows[0];

  useEffect(() => {
    // on a narrow screen the item replaces the list: the focus goes with it
    if (!opened.current) return;
    opened.current = false;
    if (list.current && list.current.offsetParent === null) document.getElementById("inbox-item")?.focus();
  }, [chosen]);

  const failed = (error: unknown) => {
    if (isStale(error)) toast.info(tx("This alert changed just now. Have another look at it."));
    else toast.error(tx("That was not saved. Try again."), { description: tx(describeApiError(error)) });
  };
  const open = (item: InboxItem) => {
    opened.current = item.id !== chosen;
    setChosen(item.id);
    if (item.state === "unread") markRead({ id: item.id, revision: item.revision }).unwrap().catch(failed);
  };
  const putAway = async (item: InboxItem) => {
    const mark = { id: item.id, revision: item.revision };
    try {
      await markDone(mark).unwrap();
    } catch (error) {
      failed(error);
      return;
    }
    setChosen("");
    list.current?.focus();
    toast.success(tx("Marked as done."), { action: { label: tx("Undo"), onClick: () => { restore(mark).unwrap().catch(failed); } } });
  };

  return (
    <section className="flex flex-col gap-6">
      <InboxTop count={counts?.tabs.all.total} actions={(
        <Button type="button" variant="secondary" disabled={unread.length === 0} loading={all.isLoading}
          onClick={() => { markAll(unread.map(({ id, revision }) => ({ id, revision }))).unwrap().catch(failed); }}>
          <Check aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Mark all as read")}
        </Button>
      )} />
      <div className="flex">
        <SegmentedControl size="sm" label={tx("Show")} value={category} onValueChange={(next) => { apply({ category: next }); setChosen(""); }}
          options={[{ value: "", label: tx("All") }, ...INBOX_CATEGORIES.map((name) => ({ value: name, label: tx(CATEGORY_WORD[name]) }))]} />
      </div>
      {inbox.isError && !gone && (
        <div role="alert" className="flex items-start gap-3.5 rounded-lg bg-bad-tint p-4">
          <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-[18px] flex-none text-bad" />
          <div className="flex flex-1 flex-col gap-[5px]">
            <span className="text-[14.5px] font-semibold text-bad">{tx("We could not load your inbox")}</span>
            <span className="text-[12.5px] text-t2">{tx(describeApiError(inbox.error))}</span>
          </div>
          <Button type="button" size="compact" onClick={() => void inbox.refetch()}><RefreshCw aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Try again")}</Button>
        </div>
      )}
      {!data && (gone || !inbox.isError) && <Loading />}
      {data && rows.length === 0 && (
        <Box>
          <div className="flex flex-col items-center gap-3">
            <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-[14px] bg-track text-t2"><InboxIcon strokeWidth={1.75} className="size-5" /></span>
            <h2 className="m-0 text-[16px] font-semibold text-t1">{tx("Nothing needs you here")}</h2>
            <p className="m-0 max-w-[380px] text-[13px] leading-[1.7] text-t3">{tx("New messages appear here on their own. Everything that happened is under Alerts.")}</p>
          </div>
        </Box>
      )}
      {rows.length > 0 && (
        <div className="grid items-start gap-6 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[420px_minmax(0,1fr)]">
          <div className={cn("flex min-w-0 flex-col gap-3", chosen && "max-lg:hidden")}>
            <ul ref={list} tabIndex={-1} aria-label={tx("Messages")} className="m-0 flex list-none flex-col gap-0.5 rounded-xl border border-line p-2 outline-none">
              {rows.map((item) => (
                <ItemRow key={item.id} item={item} current={item.id === shown?.id} chosen={chosen !== ""} onOpen={() => open(item)} />
              ))}
            </ul>
            {(data!.previous || data!.next) && (
              <div className="flex items-center gap-2 px-1 text-[12.5px] text-t3">
                <Mono>{`${(page - 1) * PAGE_SIZE + 1}–${(page - 1) * PAGE_SIZE + rows.length} / ${data!.count}`}</Mono>
                <span className="ms-auto flex gap-2">
                  <Button type="button" variant="secondary" size="compact" disabled={!data!.previous} onClick={() => { setChosen(""); setPage(page - 1); }}>{tx("Previous")}</Button>
                  <Button type="button" variant="secondary" size="compact" disabled={!data!.next} onClick={() => { setChosen(""); setPage(page + 1); }}>{tx("Next")}</Button>
                </span>
              </div>
            )}
          </div>
          {shown ? (
            <article aria-labelledby="inbox-item" className={cn("flex min-w-0 flex-col gap-[18px] rounded-xl border border-line px-5 py-5 sm:px-[26px] sm:py-6", !chosen && "max-lg:hidden")}>
              <Detail item={shown} busy={done.isLoading} onDone={() => void putAway(shown)} onBack={() => setChosen("")} />
            </article>
          ) : (
            <Box className="flex flex-col items-center gap-3 text-[13px] text-t3">
              <span>{tx("This message is not in this list any more: it cleared, or you marked it as done.")}</span>
              <Button type="button" variant="secondary" onClick={() => setChosen("")}>{tx("Back to the list")}</Button>
            </Box>
          )}
        </div>
      )}
    </section>
  );
}

function Loading() {
  const tx = useBoardText();
  return (
    <div role="status" aria-busy="true" aria-label={tx("Loading")} className="grid items-start gap-6 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[420px_minmax(0,1fr)]">
      <div className="flex flex-col gap-0.5 rounded-xl border border-line p-2">
        {["62%", "48%", "70%", "54%"].map((width) => (
          <Fragment key={width}>
            <div className="flex items-center gap-3 px-3.5 py-3"><span className="size-[7px]" /><Skeleton className="size-8 rounded-[9px]" />
              <div className="flex flex-1 flex-col gap-2"><Skeleton className="h-3 rounded-md" style={{ width }} /><Skeleton className="h-2.5 w-24 rounded-md" /></div></div>
          </Fragment>
        ))}
      </div>
      <div className="flex flex-col gap-[18px] rounded-xl border border-line px-[26px] py-6 max-lg:hidden">
        <Skeleton className="h-5 w-24 rounded-md" /><Skeleton className="h-7 w-2/3 rounded-md" /><Skeleton className="h-28 rounded-md" />
      </div>
    </div>
  );
}
