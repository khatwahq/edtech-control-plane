import { ChevronDown, Eye, Landmark, MoreHorizontal, Plus, Search } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useNavigate } from "react-router";

import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { PeriodFilter } from "@/components/ui/period-filter";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { formatDayShortIn, formatMonthNameIn } from "@/lib/datetime";
import { usePeriod } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { AddExpenseSheet } from "./AddExpense";
import { ExportBoardIcon, FileBoardIcon, UndoBoardIcon } from "@/components/layout/boardIcons";
import { Amount, CategoryPill, DateText, FinanceHeader, PaidFrom, RepeatPill, Soon, TotalText, VendorAvatar, Mono } from "./bits";
import { ReverseDialog } from "./ReverseExpense";
import { HOME } from "./expenseMath";
import { type Expense, type Service, SERVICES, useGetExpensesQuery } from "./expensesApi";
import { Bar, EmptyBlock, ErrorBanner, LoadingLine } from "./states";
import { useAutoRetry, useClientOptions, useExpenseAccess, useExpensePage } from "./useExpenseData";
import { REVERSED_AR, amountColumn, percentText, rangeText, expensesCount, serviceName } from "./helpers";
import { EXPENSES_PATH, VENDORS_PATH } from "./paths";

/** The columns of the board's table: date, vendor, category, description, client or service, card, amount, repeats, receipt, menu. */
const COLS = "grid gap-x-2.5 grid-cols-[62px_minmax(0,1.4fr)_114px_minmax(0,1fr)_var(--amount,100px)_18px_24px] max-[640px]:grid-cols-[minmax(0,1fr)_auto_24px] min-[1180px]:grid-cols-[62px_minmax(0,1.4fr)_114px_minmax(0,1fr)_90px_var(--amount,100px)_78px_18px_24px] min-[1400px]:gap-x-3 min-[1400px]:grid-cols-[78px_minmax(0,1.1fr)_116px_minmax(0,1.35fr)_minmax(0,1.15fr)_92px_var(--amount,104px)_84px_20px_26px]";
/** The board is drawn at 1440. On a narrower window the description moves under the vendor's name, then the card is left out and what repeats moves under the name; on a phone a row is the vendor, its day and category, and the amount. */
const WIDE = "max-[1400px]:hidden";
const CARD = "max-[1180px]:hidden";
const PHONE = "max-[640px]:hidden";
const SCROLL = "overflow-x-auto";
const TABLE = "min-[640px]:min-w-[660px]";
const ALL = "__all__";



/** "1" in English; in Arabic the count with the word the board uses: "واحد ملغي مش محسوب", "اتنين ملغيين مش محسوبين". */
function reversedWord(n: number, language: "en" | "ar"): string {
  if (language !== "ar") return String(n);
  return n === 1 ? "واحد ملغي مش محسوب" : n === 2 ? "اتنين ملغيين مش محسوبين" : `${n} ملغيين مش محسوبين`;
}

function FilterSelect({ label, value, onChange, options }: { label: string; value: string; onChange: (value: string) => void; options: { value: string; label: string }[] }) {
  const tx = useBoardText();
  const { dir } = useT();
  const chosen = options.find((option) => option.value === value);
  return (
    <Select dir={dir} value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className="h-8 rounded-md border-line-panel bg-surface px-2.5 py-0 text-[13.5px] ar:text-[14px] text-t1 shadow-none [&>svg]:hidden">
        <SelectValue dir={dir}>
          <span className="flex min-w-0 gap-1"><span className="shrink-0">{label}:</span>{" "}<span dir="auto" className="min-w-0 truncate">{chosen ? chosen.label : tx("all")}</span></span>
        </SelectValue>
        <span className="ms-auto inline-flex"><ChevronDown aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3" /></span>
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{tx("all")}</SelectItem>
        {options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}

function Kpi({ label, children, sub }: { label: string; children: ReactNode; sub: ReactNode }) {
  return (
    <div className="@container flex min-w-0 flex-col gap-[7px] rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[34px] items-center text-[clamp(16px,10.5cqi,24px)] font-semibold tracking-[-0.03em] text-t1 [&_bdi]:font-sans">{children}</span>
      <span className="text-[12.5px] leading-[1.5] text-t3 [&_bdi]:font-sans">{sub}</span>
    </div>
  );
}

function KpiSkeleton() {
  return (
    <div className="flex min-w-0 flex-col items-start gap-[7px] rounded-xl border border-line px-[18px] py-4" aria-hidden="true">
      <Bar className="h-2.5 w-[70%]" /><span className="flex min-h-[34px] items-center"><Bar className="h-5 w-[90%] min-w-[110px]" /></span><Bar className="h-2.5 w-1/2" />
    </div>
  );
}

function clientOrService(row: Expense, tx: (en: string) => string) {
  if (row.company_wide) return <span className="max-w-full truncate text-meta text-t2">{tx("Whole company")}</span>;
  const first = row.allocations[0]!;
  const more = row.allocations.length - 1;
  const name = first.client ? first.client.name : first.service ? serviceName(first.service, tx) : "—";
  return (
    <>
      <span dir="auto" title={name} className="max-w-full truncate text-meta text-t2">{name}</span>
      {first.client && first.service && <span className="text-[12px] text-t3">{serviceName(first.service, tx)}</span>}
      {more > 0 && <span className="text-[12px] text-t3">{`+${more}`}</span>}
    </>
  );
}

function RowMenu({ row, canReverse, onView, onReverse }: { row: Expense; canReverse: boolean; onView: () => void; onReverse: () => void }) {
  const tx = useBoardText();
  const reversed = Boolean(row.reversed_by);
  const item = "flex items-start gap-2.5 rounded-md px-2.5 py-2 text-[13.5px] focus:bg-soft";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={tx("Actions")} className="size-6 text-t3 hover:text-t2 data-[state=open]:text-t2" onClick={(event) => event.stopPropagation()}>
          <MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[230px] rounded-lg border-line-panel bg-raised p-[5px] shadow-float" onClick={(event) => event.stopPropagation()}>
        <DropdownMenuItem className={item} onSelect={onView}>
          <Eye aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-[15px] text-t3" /><span className="text-t1">{tx("View · section")}</span>
        </DropdownMenuItem>
        <DropdownMenuItem className={cn(item, !reversed && canReverse ? "text-bad" : "opacity-55")} disabled={reversed || !canReverse} onSelect={onReverse}>
          <UndoBoardIcon aria-hidden="true" strokeWidth={1.75} className={cn("mt-0.5 size-[15px]", !reversed && canReverse ? "text-bad" : "text-t3")} />
          <span className="flex flex-col gap-0.5">
            <span className={!reversed && canReverse ? "text-bad" : "text-t1"}>{tx(reversed ? "Already reversed" : "Reverse…")}</span>
            {(reversed || canReverse) && <span className="text-[12px] leading-[1.5] text-t3">{tx(reversed ? "It cannot be reversed twice" : "Asks for a reason first")}</span>}
            {!reversed && !canReverse && <span className="text-[12px] leading-[1.5] text-t3">{tx("Not allowed for your role")}</span>}
          </span>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Finance, Expenses: the ledger of what the company paid, by period, with the board's four numbers and filters. */
export function ExpensesPage() {
  const tx = useBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const access = useExpenseAccess();
  const period = usePeriod({ name: "this_month", from: "", to: "" });
  const [filters, setFilters] = useState({ category: ALL, vendor: ALL, client: ALL, service: ALL, paidFrom: ALL });
  const [adding, setAdding] = useState(false);
  const [reversing, setReversing] = useState<Expense | null>(null);
  const apiFilters = {
    ...(filters.category !== ALL ? { category: filters.category } : {}),
    ...(filters.vendor !== ALL ? { vendor: filters.vendor } : {}),
    ...(filters.client !== ALL ? { client: filters.client } : {}),
    ...(filters.service !== ALL ? { service: filters.service as Service } : {}),
    ...(filters.paidFrom !== ALL ? { paid_from: filters.paidFrom } : {}),
  };
  const data = useExpensePage(period.params, apiFilters);
  const { clients, allowed: readsClients } = useClientOptions();
  const failed = data.list.isError;
  useAutoRetry(failed, () => void data.list.refetch());
  useAutoRetry(data.report.isError, () => void data.report.refetch());

  const { shown, kept } = data;
  const keys = useListKeys({ count: shown.length, onOpen: (index) => navigate(`${EXPENSES_PATH}/${shown[index]!.id}`) });
  const paidFrom = [...new Set(data.rows.map((row) => row.paid_from).filter(Boolean))].sort();
  const filtered = Object.values(filters).some((value) => value !== ALL);
  const reversedCount = shown.length - kept.length;
  const range = data.range;
  const loading = data.list.isLoading && !data.list.data;
  const empty = !loading && !failed && shown.length === 0;
  // "No expenses yet" is only for a ledger with nothing in it at all: an empty period asks the whole ledger
  const lifetime = useGetExpensesQuery({ period: "lifetime" }, { skip: !empty || filtered || period.choice.name === "lifetime" });
  const ledgerEmpty = empty && !filtered && (period.choice.name === "lifetime" || (lifetime.currentData !== undefined && lifetime.currentData.results.length === 0));
  const { total, biggest, previous, recurring, withoutRate } = data.kpis;
  const difference = total && previous !== null ? total.minor - previous : null;
  const percent = difference !== null && previous ? Math.round((difference / previous) * 100) : null;
  const before = data.kpis.before;
  const categoryOptions = (data.categories.currentData?.results ?? []).map((category) => ({ value: category.id, label: language === "ar" && category.name_ar ? category.name_ar : category.name }));
  const vendorOptions = (data.vendors.currentData?.results ?? []).map((vendor) => ({ value: vendor.id, label: vendor.name }));
  const clientOptions = clients.map((client) => ({ value: client.id, label: client.name }));
  const serviceOptions = SERVICES.map((service) => ({ value: service, label: serviceName(service, tx) }));
  const set = (key: keyof typeof filters) => (value: string) => setFilters((current) => ({ ...current, [key]: value }));

  const header = (
    <FinanceHeader current="expenses" crumbs={[{ label: tx("Expenses") }]} title={tx("Expenses")}
      actions={(
        <>
          <Soon><Button variant="secondary" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export")}</Button></Soon>
          {access.manages
            ? <Button onClick={() => setAdding(true)}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add expense")}</Button>
            : <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex"><Button disabled><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add expense")}</Button></span></Tooltip></TooltipProvider>}
        </>
      )} />
  );

  const dayRange = range ? rangeText(range.from, range.to, language, tx) : "";
  return (
    <div className="flex flex-col gap-6 [line-height:normal]">
      {header}
      <div className="flex flex-wrap items-center gap-3">
        <PeriodFilter variant="segmented" value={period.choice} onChange={period.setChoice} />
        <span className="ms-auto text-[12.5px] text-t3">{dayRange}</span>
      </div>

      {loading && <LoadingLine>{tx("Loading expenses…")}</LoadingLine>}
      {!ledgerEmpty && <div className="grid grid-cols-1 gap-4 min-[520px]:grid-cols-2 min-[1180px]:grid-cols-4">
        {loading || (!total && !data.report.isError) ? [0, 1, 2, 3].map((i) => <KpiSkeleton key={i} />) : (
          <>
            <Kpi label={tx("Total spent")} sub={data.report.isError ? tx("We could not load this.") : [reversedCount > 0
              ? tx("{n}, {r} reversed not counted").replace("{n}", expensesCount(kept.length, language, tx)).replace("{r}", reversedWord(reversedCount, language))
              : expensesCount(kept.length, language, tx),
              withoutRate > 0 && tx("{n} with no exchange rate, so not counted").replace("{n}", String(withoutRate))].filter(Boolean).join(" · ")}>
              <TotalText total={total} />
            </Kpi>
            <Kpi label={tx("Recurring per month")} sub={[tx("Yearly bills are split over 12 months"),
              recurring && recurring.rows_without_rate > 0 && tx("{n} with no exchange rate, so not counted").replace("{n}", String(recurring.rows_without_rate))].filter(Boolean).join(" · ")}>
              {recurring && (recurring.amount_minor > 0 || recurring.rows_without_rate === 0) ? <Amount minor={recurring.amount_minor} currency={HOME} /> : <span className="text-t3">—</span>}
            </Kpi>
            <Kpi label={tx("Biggest category")} sub={biggest && total && total.minor > 0 ? (
              <><Amount minor={biggest.amount_minor} currency={HOME} className="text-[12.5px]" />{tx(", {p}% of the total").replace("{p}%", percentText(Math.round((biggest.amount_minor / total.minor) * 100), language))}</>
            ) : "—"}>
              {biggest ? (language === "ar" && biggest.category.name_ar ? biggest.category.name_ar : biggest.category.name) : <span className="text-t3">—</span>}
            </Kpi>
            <Kpi label={tx(period.params.period === "this_month" ? "Compared with last month" : period.params.period === "this_year" ? "Compared with last year" : "Compared with the earlier period")} sub={difference !== null && before ? (
              language === "ar"
                ? <>{tx(difference >= 0 ? "More by" : "Less by")} <Amount minor={Math.abs(difference)} currency={HOME} className="text-[12.5px]" /> {period.params.period === "this_month" ? tx("from the same days in {month}").replace("{month}", formatMonthNameIn(before.from.slice(0, 7), language)) : rangeText(before.from, before.to, language, tx)}</>
                : <><Amount minor={Math.abs(difference)} currency={HOME} className="text-[12.5px]" /> {tx(difference >= 0 ? "more than {range}" : "less than {range}").replace("{range}", rangeText(before.from, before.to, language, tx, before.from.slice(0, 4) !== range?.from.slice(0, 4)))}</>
            ) : "—"}>
              {percent !== null ? <Mono className="font-sans">{`${percent >= 0 ? "+" : ""}${percent}%`}</Mono> : <span className="text-t3">—</span>}
            </Kpi>
          </>
        )}
      </div>}

      {!loading && !ledgerEmpty && <div className="grid grid-cols-2 gap-2 min-[760px]:grid-cols-3 min-[1180px]:grid-cols-5">
        <FilterSelect label={tx("Category")} value={filters.category} onChange={set("category")} options={categoryOptions} />
        <FilterSelect label={tx("Vendor")} value={filters.vendor} onChange={set("vendor")} options={vendorOptions} />
        {readsClients ? <FilterSelect label={tx("Client")} value={filters.client} onChange={set("client")} options={clientOptions} />
          : <Soon><div className="opacity-55"><FilterSelect label={tx("Client")} value={ALL} onChange={() => undefined} options={[]} /></div></Soon>}
        <FilterSelect label={tx("Service")} value={filters.service} onChange={set("service")} options={serviceOptions} />
        <FilterSelect label={tx("Paid from")} value={filters.paidFrom} onChange={set("paidFrom")} options={paidFrom.map((label) => ({ value: label, label }))} />
      </div>}

      {!failed && data.report.isError && <ErrorBanner title={tx("We could not load the totals")} since={null} retrying onRetry={() => void data.report.refetch()} />}
      {failed && <ErrorBanner title={tx("We could not load expenses")} since={data.list.fulfilledTimeStamp ? new Date(data.list.fulfilledTimeStamp).toISOString() : null} retrying onRetry={() => void data.list.refetch()} />}
      {loading ? <LoadingTable />
        : empty ? (
          !ledgerEmpty ? (
            <EmptyBlock icon={Search} title={tx("No expense matches")} text={tx(filtered ? "Nothing matches these filters in this period. Try a longer period or clear the filters." : "Nothing was spent in this period. Try a longer period.")}>
              {filtered && <Button onClick={() => setFilters({ category: ALL, vendor: ALL, client: ALL, service: ALL, paidFrom: ALL })}>{tx("Clear filters")}</Button>}
              {period.choice.name !== "lifetime" && <Button variant={filtered ? "secondary" : "default"} onClick={() => period.setChoice({ name: "lifetime", from: "", to: "" })}>{tx("Show lifetime")}</Button>}
            </EmptyBlock>
          ) : (
            <EmptyBlock icon={Landmark} title={tx("No expenses yet")} text={tx("Add what the company pays for: servers, video, AI, domains. The totals and the profit page fill in by themselves.")}>
              {access.manages && <Button onClick={() => setAdding(true)}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add expense")}</Button>}
              <Button variant="secondary" onClick={() => navigate(VENDORS_PATH)}>{tx("Add vendors first")}</Button>
            </EmptyBlock>
          )
        ) : (
          <div className={cn(SCROLL, "rounded-xl border border-line px-1.5 pt-1.5", failed && "opacity-55")} style={amountColumn(shown.map((row) => row.amount_minor))}><div className={TABLE}>
            <div role="row" className={cn(COLS, PHONE, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
              <span className="flex items-center gap-1 font-semibold text-t2">{tx("Date")}<Chevrons /></span>
              <span>{tx("Vendor")}</span><span>{tx("Category")}</span><span className={WIDE}>{tx("Description")}</span><span>{tx("Client or service")}</span><span className={CARD}>{tx("Paid from")}</span>
              <span>{tx("Amount")}</span><span className={CARD}>{tx("Repeats")}</span><span /><span />
            </div>
            <div className="flex flex-col gap-0.5 pt-1">
              {shown.map((row, index) => {
                const reversed = Boolean(row.reversed_by);
                const egp = row.currency === HOME ? null : row.converted;
                const struck = reversed ? "line-through text-t3" : "text-t1";
                const { selected, rowRef, onActivate } = keys.rowProps(index);
                return (
                  <div key={row.id} ref={rowRef} role="row" tabIndex={0} data-selected={selected || undefined}
                    onClick={() => navigate(`${EXPENSES_PATH}/${row.id}`)} onMouseEnter={onActivate}
                    onKeyDown={(event) => { if (event.key === "Enter" && event.target === event.currentTarget) navigate(`${EXPENSES_PATH}/${row.id}`); }}
                    className={cn(COLS, "h-[54px] cursor-pointer items-center rounded-lg px-3.5 outline-none max-[1180px]:h-auto max-[1180px]:min-h-[54px] max-[1180px]:py-2 hover:bg-blue-tint focus-visible:ring-2 focus-visible:ring-ring", selected && "bg-blue-tint shadow-[inset_0_0_0_2px_var(--color-primary)]")}>
                    <span className={PHONE}><DateText className="text-meta text-t2">{formatDayShortIn(row.spent_on, language)}</DateText></span>
                    <div className="flex min-w-0 items-center gap-[9px]"><VendorAvatar name={row.vendor.name} /><span className="flex min-w-0 flex-col gap-px"><span dir="auto" title={row.vendor.name} className="max-w-full self-start truncate text-[13.5px] font-medium text-t1">{row.vendor.name}</span>{row.note && <span aria-hidden="true" dir="auto" title={row.note} className="max-w-full self-start truncate text-[12px] text-t3 min-[1400px]:hidden">{row.note}</span>}
                      {(reversed || row.cycle) && <span className="hidden pt-0.5 min-[640px]:max-[1180px]:flex">{reversed ? <ReversedPill /> : <RepeatPill cycle={row.cycle!} />}</span>}
                      <span className="flex flex-wrap items-center gap-1.5 text-[12px] text-t3 min-[640px]:hidden"><span>{formatDayShortIn(row.spent_on, language)}</span><CategoryPill category={row.category} />{reversed ? <ReversedPill /> : row.cycle ? <RepeatPill cycle={row.cycle} /> : null}</span></span></div>
                    <div className={PHONE}><CategoryPill category={row.category} /></div>
                    <span dir="auto" title={row.note || undefined} className={cn(WIDE, "max-w-full justify-self-start truncate text-meta", reversed ? "text-t3" : "text-t2")}>{row.note || "—"}</span>
                    <div className={cn(PHONE, "flex min-w-0 flex-col items-start gap-px")}>{clientOrService(row, tx)}</div>
                    <span className={cn(CARD, "inline-flex min-w-0 items-center text-meta text-t2")}>{row.paid_from ? <PaidFrom label={row.paid_from} /> : "—"}</span>
                    <div className="flex flex-col items-start gap-0.5 max-[640px]:items-end">
                      <Amount minor={row.amount_minor} currency={row.currency} className={cn("text-[13px] font-medium", struck)} unitClassName={cn("text-[12px]", reversed && "line-through text-t3")} />
                      {egp && <Amount minor={egp.amount_minor} currency={egp.currency} className={cn("text-[11.5px] font-normal text-t3", reversed && "line-through")} unitClassName={cn("text-[11px]", reversed && "line-through")} />}
                    </div>
                    <div className={CARD}>{reversed ? <ReversedPill /> : row.cycle ? <RepeatPill cycle={row.cycle} /> : null}</div>
                    <span className={cn(PHONE, "flex")}>{row.receipts?.some((receipt) => !receipt.withdrawn)
                      ? <FileBoardIcon role="img" aria-label={tx("Has a receipt")} strokeWidth={1.75} className="size-[15px] text-t2" />
                      : <FileBoardIcon role="img" aria-label={tx("No receipt attached")} strokeWidth={1.75} className="size-[15px] text-t3 opacity-40" />}</span>
                    <div className="flex justify-end"><RowMenu row={row} canReverse={access.manages} onView={() => navigate(`${EXPENSES_PATH}/${row.id}`)} onReverse={() => setReversing(row)} /></div>
                  </div>
                );
              })}
            </div>
            <div className="mt-1.5 flex items-center gap-3 border-t border-line px-3.5 py-3 text-[12.5px] leading-[1.6] text-t3">
              <span>{expensesCount(shown.length, language, tx)}.{reversedCount > 0 ? ` ${tx("A reversed one stays in the list and is not counted.")}` : ""}</span>
              <span className="ms-auto inline-flex items-baseline gap-2">{tx("Total")}<TotalText total={total} className="text-[13.5px] font-semibold text-t1" /></span>
            </div>
          </div></div>
        )}
      {adding && <AddExpenseSheet open onOpenChange={setAdding} />}
      {reversing && <ReverseDialog expense={reversing} open onOpenChange={(open) => { if (!open) setReversing(null); }} />}
    </div>
  );
}

function Chevrons() {
  return <svg aria-hidden="true" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"><path d="m7 15 5 5 5-5M7 9l5-5 5 5" /></svg>;
}

function ReversedPill() {
  const tx = useBoardText();
  const { language } = useT();
  return <span className="inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-sm border border-badge-edge bg-soft px-[7px] text-[11.5px] font-medium text-t2 ar:text-[12px]"><UndoBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-[11px] rtl:-scale-x-100" />{language === "ar" ? REVERSED_AR : tx("Reversed")}</span>;
}

/** The loading state: the table keeps its shape with grey bars where the rows go. */
export function LoadingTable() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-4">
      <div className={cn(SCROLL, "rounded-xl border border-line px-1.5 pt-1.5")} aria-hidden="true"><div className={TABLE}>
        <div className={cn(COLS, PHONE, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
          <span>{tx("Date")}</span><span>{tx("Vendor")}</span><span>{tx("Category")}</span><span className={WIDE} /><span /><span className={CARD} /><span>{tx("Amount")}</span><span className={CARD} /><span /><span />
        </div>
        {[44, 56, 42, 60, 48].map((width, index) => (
          <div key={index} className={cn(COLS, "h-[54px] items-center px-3.5 max-[640px]:[&>*:nth-child(n+4)]:hidden", index > 0 && "border-t border-line")}>
            <Bar className="h-3 w-11" />
            <div className="flex items-center gap-2.5"><span className="size-[26px] flex-none rounded-full bg-track" /><Bar className="h-3" style={{ width: `${width}%` }} /></div>
            <Bar className="h-[18px] w-[76px]" /><Bar className={cn(WIDE, "h-3 w-3/4")} /><Bar className="h-3 w-3/5" /><Bar className={cn(CARD, "h-3 w-12")} /><Bar className="h-3 w-20 max-[640px]:ms-auto" /><span className={CARD} /><span /><span />
          </div>
        ))}
      </div></div>
    </div>
  );
}
