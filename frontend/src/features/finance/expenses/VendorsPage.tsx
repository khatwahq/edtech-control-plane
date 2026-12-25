import { ArrowUpDown, MoreHorizontal, Pencil, Plus, Power } from "lucide-react";
import { useMemo, useState } from "react";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { cairoToday, formatDayIn, formatDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { toast } from "sonner";

import { Amount, FinanceHeader, Mono, PaidFrom, Soon, TotalText, VendorAvatar } from "./bits";
import { expenseErrorKey } from "./codes";
import { HOME, currencyWord, perCurrency } from "./expenseMath";
import { type Billing, type Vendor, useGetVendorsDueQuery, useGetVendorsQuery, useUpdateVendorMutation } from "./expensesApi";
import { EmptyBlock, ErrorBanner, LoadingLine, Bar } from "./states";
import { Users } from "lucide-react";
import { useAutoRetry, useExpenseAccess, useExpensePage } from "./useExpenseData";
import { VendorForm } from "./VendorForm";
import { BILLING_TEXT, amountColumn, amountText, dayOfMonth } from "./helpers";


const COLS = "grid gap-x-2.5 grid-cols-[minmax(0,1fr)_148px_100px_var(--amount,100px)_24px] max-[640px]:grid-cols-[minmax(0,1fr)_auto_24px] min-[1280px]:grid-cols-[minmax(0,1fr)_148px_66px_54px_90px_56px_100px_var(--amount,100px)_24px] min-[1400px]:gap-x-3 min-[1400px]:grid-cols-[minmax(0,1.15fr)_minmax(0,1.2fr)_148px_74px_62px_92px_66px_92px_var(--amount,112px)_26px]";
/** Under the board's 1440: what a vendor is for moves under its name, then the due day (the next due date says it), the currency, the card and the owner; on a phone a row is the vendor and what it took this month. */
const WIDE = "max-[1400px]:hidden";
const CARD = "max-[1280px]:hidden";
const PHONE = "max-[640px]:hidden";
const TABLE = "min-[640px]:min-w-[660px]";
const THIS_MONTH = { period: "this_month" } as const;
const BILLING: Billing[] = ["subscription", "prepaid", "postpaid", "yearly"];

function Kpi({ label, value, sub }: { label: string; value: React.ReactNode; sub: React.ReactNode }) {
  return (
    <div className="@container flex min-w-0 flex-col gap-[7px] rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[34px] items-center text-[clamp(16px,10.5cqi,24px)] font-semibold tracking-[-0.03em] text-t1 [&_bdi]:font-sans">{value}</span>
      <span className="text-[12.5px] leading-[1.5] text-t3 [&_bdi]:font-sans">{sub}</span>
    </div>
  );
}

/** Finance, Vendors: the register of who the company pays, with what each took this month. */
export function VendorsPage() {
  const tx = useBoardText();
  const { language } = useT();
  const access = useExpenseAccess();
  const vendors = useGetVendorsQuery();
  const data = useExpensePage(THIS_MONTH, {});
  const kept = data.kept;
  const [update] = useUpdateVendorMutation();
  const due = useGetVendorsDueQuery();
  const [billing, setBilling] = useState<Billing | "all">("all");
  const [latestFirst, setLatestFirst] = useState(false);
  const [search, setSearch] = useState("");
  // the forms open under the list: a new vendor, and any vendors being edited, side by side
  const [open, setOpen] = useState<(Vendor | "new")[]>([]);
  const keyOf = (form: Vendor | "new") => (form === "new" ? "new" : form.id);
  const show = (form: Vendor | "new") => setOpen((forms) => (forms.some((row) => keyOf(row) === keyOf(form)) ? forms : [...forms, form]));
  const close = (key: string) => setOpen((forms) => forms.filter((row) => keyOf(row) !== key));
  useAutoRetry(vendors.isError, () => void vendors.refetch());
  useAutoRetry(data.report.isError, () => void data.report.refetch());

  const rows = useMemo(() => vendors.currentData?.results ?? [], [vendors.currentData]);
  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    const found = rows.filter((vendor) => (billing === "all" || vendor.billing === billing) && (!needle || `${vendor.name} ${vendor.purpose}`.toLowerCase().includes(needle)));
    // the soonest due first; a vendor with no due day is last either way
    return found.sort((a, b) => (!a.next_due || !b.next_due ? Number(!a.next_due) - Number(!b.next_due) : (latestFirst ? -1 : 1) * a.next_due.localeCompare(b.next_due)) || a.name.localeCompare(b.name));
  }, [rows, search, billing, latestFirst]);
  const byVendor = useMemo(() => {
    const map = new Map<string, typeof kept>();
    for (const row of kept) map.set(row.vendor.id, [...(map.get(row.vendor.id) ?? []), row]);
    return map;
  }, [kept]);
  const active = rows.filter((row) => row.active);
  const loading = vendors.isLoading && !vendors.data;
  const report = data.report.currentData;
  const inPounds = new Map(report?.by_vendor_converted.map((row) => [row.vendor.id, row.amount_minor]));
  // the year only for a day far ahead (a yearly renewal), as the board writes it
  const dayText = (day: string) => (Date.parse(day) - Date.parse(cairoToday()) > 300 * 86_400_000 ? formatDayIn(day, language) : formatDayShortIn(day, language));
  const soon = due.currentData?.subscriptions_due;
  const nextOne = due.currentData?.next_one;
  // one total in pounds; the currencies apart only while none of them has a stored rate
  const pounds = soon && (soon.converted.amount_minor > 0 || soon.converted.without_rate === 0) ? soon.converted : null;
  const nextAmount = nextOne?.converted ?? nextOne?.expected_amount;
  const noRate = pounds?.without_rate ?? 0;
  const names = (list: string[]) => new Intl.ListFormat(language === "ar" ? "ar" : "en-GB", { type: "conjunction" }).format(list);
  const waiting = due.isError ? tx("We could not load this.") : "…";

  async function toggle(vendor: Vendor) {
    const result = await update({ id: vendor.id, active: !vendor.active, version: vendor.version });
    if ("error" in result) toast.error(tx(expenseErrorKey(result.error)));
    else toast.success(tx(vendor.active ? "Vendor switched off" : "Vendor switched on"));
  }

  return (
    <div className="flex flex-col gap-6 [line-height:normal]">
      <FinanceHeader current="vendors" crumbs={[{ label: tx("Vendors") }]} title={tx("Vendors")}
        actions={(
          <>
            <Soon><Button variant="secondary" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export")}</Button></Soon>
            {access.manages
              ? <Button onClick={() => show("new")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button>
              : <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex"><Button disabled><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button></span></Tooltip></TooltipProvider>}
          </>
        )} />
      <div className="grid grid-cols-1 gap-4 min-[900px]:grid-cols-3">
        <Kpi label={tx("Spent this month")} value={<TotalText total={data.kpis.total} />}
          sub={data.report.isError ? tx("We could not load this.") : [tx("With {n} vendors").replace("{n}", String(byVendor.size)),
            data.kpis.withoutRate > 0 && tx("{n} with no exchange rate, so not counted").replace("{n}", String(data.kpis.withoutRate))].filter(Boolean).join(" · ")} />
        <Kpi label={soon ? tx("Subscriptions due by {day}").replace("{day}", dayText(soon.until)) : tx("Subscriptions due soon")}
          value={!soon || soon.expected.length === 0 ? "—" : pounds ? <Amount minor={pounds.amount_minor} currency={HOME} /> : <span className="flex flex-wrap gap-x-3">{soon.expected.map((money) => <Amount key={money.currency} minor={money.amount_minor} currency={money.currency} />)}</span>}
          sub={!soon ? waiting : soon.count === 0 ? tx("No subscription is due") : [names(soon.vendors.map((row) => row.name)),
            soon.expected.length > 0 && tx(pounds ? "approximate" : "estimated from the last payment"),
            noRate > 0 && tx("{n} with no exchange rate, so not counted").replace("{n}", String(noRate)), soon.without_estimate > 0 && tx("{n} not paid before, so not counted").replace("{n}", String(soon.without_estimate))].filter(Boolean).join(" · ")} />
        <Kpi label={tx("Next one due")} value={nextOne ? nextOne.vendor.name : "—"}
          sub={!due.currentData ? waiting : !nextOne ? tx("No vendor has a due day") : nextAmount
            ? tx("{day}, about {amount}").replace("{day}", dayText(nextOne.next_due)).replace("{amount}", amountText(nextAmount.amount_minor, nextAmount.currency, language)) : dayText(nextOne.next_due)} />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="max-w-full overflow-x-auto"><SegmentedControl label={tx("Billing")} value={billing} onValueChange={(next) => setBilling(next as Billing | "all")}
          options={(["all", ...BILLING] as const).map((kind) => ({
            value: kind,
            label: <span className="inline-flex items-center gap-1.5">{tx(kind === "all" ? "All" : BILLING_TEXT[kind])}<Mono className="text-[11px] font-normal text-t3">{kind === "all" ? rows.length : rows.filter((row) => row.billing === kind).length}</Mono></span>,
          }))}/></div>
        <label className="ms-auto flex h-8 w-[220px] items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] focus-within:border-primary focus-within:shadow-field-focus">
          <input type="search" aria-label={tx("Search vendors")} placeholder={tx("Search vendors")} value={search} onChange={(event) => setSearch(event.target.value)}
            className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[13.5px] text-t1 outline-none placeholder:text-t3 [&::-webkit-search-cancel-button]:hidden" />
          <kbd className="rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] font-normal text-t3 [unicode-bidi:isolate]" dir="ltr">/</kbd>
        </label>
      </div>

      {vendors.isError && <ErrorBanner title={tx("We could not load vendors")} since={null} retrying onRetry={() => void vendors.refetch()} />}
      {loading ? (
        <div className="flex flex-col gap-4"><LoadingLine>{tx("Loading vendors…")}</LoadingLine>
          <div className="overflow-hidden rounded-xl border border-line px-1.5 pt-1.5" aria-hidden="true">{[0, 1, 2, 3, 4].map((i) => <div key={i} className={cn(COLS, "h-[50px] items-center px-3.5 max-[640px]:[&>*:nth-child(n+3)]:hidden", i > 0 && "border-t border-line")}><Bar className="h-3 w-24" /><Bar className={cn(WIDE, "h-3 w-28")} /><Bar className="h-[18px] w-24" /></div>)}</div></div>
      ) : !vendors.isError && rows.length === 0 ? (
        <EmptyBlock icon={Users} title={tx("No vendors yet")} text={tx("A vendor is anyone the company pays. Add one once and its currency, card and due day fill in every time.")}>
          {access.manages && <Button onClick={() => show("new")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button>}
        </EmptyBlock>
      ) : (
        <div className={cn("overflow-x-auto rounded-xl border border-line px-1.5 pt-1.5", vendors.isError && "opacity-55")} style={amountColumn([...inPounds.values()])}><div className={TABLE}>
          <div role="row" className={cn(COLS, PHONE, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
            <span>{tx("Name")}</span><span className={WIDE}>{tx("What it is for")}</span><span>{tx("Billing")}</span><span className={CARD}>{tx("Due day")}</span><span className={CARD}>{tx("Currency")}</span><span className={CARD}>{tx("Card")}</span><span className={CARD}>{tx("Owner · section")}</span>
            <Button variant="bare" size="bare" aria-pressed={latestFirst} onClick={() => setLatestFirst(!latestFirst)} className="justify-start gap-1 text-[12px] font-semibold text-t2">{tx("Next due")}<ArrowUpDown aria-hidden="true" strokeWidth={1.75} className="size-3" /></Button><span className="text-end">{tx("This month")}</span><span />
          </div>
          <div className="flex flex-col gap-0.5 pt-1">
            {shown.map((vendor) => {
              const mine = byVendor.get(vendor.id) ?? [];
              const sum = inPounds.get(vendor.id) ?? 0;
              const unrated = perCurrency(mine.filter((row) => !row.converted)); // no rate to pounds: shown in their own currency
              const next = vendor.next_due ? dayText(vendor.next_due) : vendor.billing === "prepaid" && vendor.active ? tx("When it runs low") : "";
              // on a narrow window the columns left out are said under the name
              const under = [vendor.paid_from, vendor.owner?.name, vendor.currency && currencyWord(vendor.currency, language)].filter(Boolean).join(" · ");
              return (
                <div key={vendor.id} role="row" className={cn(COLS, "min-h-[50px] items-center rounded-[10px] px-3.5 max-[1280px]:py-2 hover:bg-blue-tint", !vendor.active && "opacity-60", open.some((form) => keyOf(form) === vendor.id) && "bg-blue-tint ring-2 ring-inset ring-primary")}>
                  <div className="flex min-w-0 items-center gap-[9px]"><VendorAvatar name={vendor.name} /><span className="flex min-w-0 flex-col gap-px"><span dir="auto" title={vendor.name} className="max-w-full self-start truncate text-[13.5px] font-medium text-t1">{vendor.name}</span>{vendor.purpose && <span aria-hidden="true" dir="auto" title={vendor.purpose} className="max-w-full self-start truncate text-[12px] text-t3 min-[1400px]:hidden">{vendor.purpose}</span>}
                    {(vendor.billing || next) && <span className="text-[12px] text-t3 min-[640px]:hidden">{[vendor.billing && tx(BILLING_TEXT[vendor.billing]), next].filter(Boolean).join(" · ")}</span>}
                    {under && <span className="break-words text-[12px] text-t3 min-[1280px]:hidden">{under}</span>}</span>
                    {!vendor.active && <span className="inline-flex h-5 items-center rounded-sm border border-badge-edge bg-soft px-[7px] text-[11.5px] font-medium text-t2">{tx("Switched off")}</span>}</div>
                  <span dir="auto" title={vendor.purpose || undefined} className={cn(WIDE, "max-w-full justify-self-start truncate text-[12.5px] text-t2")}>{vendor.purpose || "—"}</span>
                  <div className={PHONE}>{vendor.billing ? <StatusBadge>{tx(BILLING_TEXT[vendor.billing])}</StatusBadge> : <span className="text-t3">—</span>}</div>
                  {vendor.due_day ? <span className="max-[1280px]:hidden font-mono text-[12.5px] text-t2 ar:font-sans ar:text-[13px]">{dayOfMonth(vendor.due_day, language)}</span> : <span className={cn(CARD, "text-t3")}>—</span>}
                  {language === "ar" ? <span className={cn(CARD, "text-[13px] text-t2")}>{vendor.currency ? currencyWord(vendor.currency, language) : "—"}</span> : <Mono className={cn(CARD, "text-[12.5px] text-t2")}>{vendor.currency || "—"}</Mono>}
                  <span className={cn(CARD, "inline-flex min-w-0 items-center text-[12.5px] text-t2 ar:text-[13px]")}>{vendor.paid_from ? <PaidFrom label={vendor.paid_from} /> : "—"}</span>
                  <span dir="auto" title={vendor.owner?.name} className={cn(CARD, "max-w-full justify-self-start truncate text-[12.5px] ar:text-[13px]", vendor.owner ? "text-t2" : "text-t3")}>{vendor.owner?.name ?? "—"}</span>
                  {vendor.next_due ? <span className="max-[640px]:hidden whitespace-nowrap font-mono text-[12.5px] text-t2 ar:font-sans ar:text-[13px]">{dayText(vendor.next_due)}</span>
                    : <span className={cn(PHONE, "whitespace-nowrap text-[12.5px] text-t3 ar:text-[13px]")}>{next || "—"}</span>}
                  <div className="flex flex-col items-end justify-center">
                    {sum ? <Amount minor={sum} currency={HOME} className="text-[13px] font-medium text-t1" unitClassName="text-[12px]" /> : unrated.length === 0 && <span className="text-t3">{report || mine.length === 0 ? "—" : "…"}</span>}
                    {unrated.map((money) => <Amount key={money.currency} minor={money.amount_minor} currency={money.currency} className={sum ? "text-[11.5px] text-t3" : "text-[13px] font-medium text-t1"} unitClassName="text-[11px]" />)}
                  </div>
                  <div className="flex justify-end">
                    {access.manages ? (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="size-6 text-t2" aria-label={tx("Actions")}><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-[210px] rounded-[10px] border-line-panel bg-raised p-[5px] shadow-float">
                          <DropdownMenuItem className="gap-2.5 rounded-md px-2.5 py-2 text-[13.5px]" onSelect={() => show(vendor)}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-[15px] text-t3" />{tx("Edit vendor")}</DropdownMenuItem>
                          <DropdownMenuItem className="gap-2.5 rounded-md px-2.5 py-2 text-[13.5px]" onSelect={() => void toggle(vendor)}><Power aria-hidden="true" strokeWidth={1.75} className="size-[15px] text-t3" />{tx(vendor.active ? "Switch off" : "Switch on")}</DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-1.5 flex items-center gap-3 border-t border-line px-3.5 py-3 text-[12.5px] leading-[1.6] text-t3">
            <span>{tx("{n} vendors. Amounts are in pounds at the rate of each payment day.").replace("{n}", String(active.length))}</span>
            <span className="ms-auto inline-flex items-baseline gap-2">{tx("Total")}<TotalText total={data.kpis.total} className="text-[13.5px] font-semibold text-t1" /></span>
          </div>
        </div></div>
      )}
      {open.length > 0 && (
        <div className="flex flex-col gap-6">
          <div className="flex items-center gap-3 pt-3"><h2 className="m-0 text-[12px] font-medium !leading-[normal] text-t3">{tx("Add or edit a vendor")}</h2><span className="h-px flex-1 bg-line" /></div>
          <div className="grid grid-cols-1 items-start gap-4 min-[1100px]:grid-cols-2">
            {open.map((form) => <VendorForm key={keyOf(form)} vendor={form === "new" ? null : form} onClose={() => close(keyOf(form))} />)}
          </div>
        </div>
      )}
    </div>
  );
}
