import { MoreHorizontal, Pencil, Plus, Power } from "lucide-react";
import { useMemo, useState } from "react";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { PeriodFilter } from "@/components/ui/period-filter";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { usePeriod } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { toast } from "sonner";

import { Amount, FinanceHeader, Mono, Soon, VendorAvatar } from "./bits";
import { expenseErrorKey } from "./codes";
import { HOME, currencyWord, totalIn, perCurrency } from "./expenseMath";
import { type Vendor, useGetVendorsQuery, useUpdateVendorMutation } from "./expensesApi";
import { EmptyBlock, ErrorBanner, LoadingLine, Bar } from "./states";
import { Users } from "lucide-react";
import { useAutoRetry, useExpenseAccess, useExpensePage } from "./useExpenseData";
import { VendorSheet } from "./VendorSheet";
import { rangeText, amountText } from "./helpers";


const COLS = "grid grid-cols-[minmax(0,1.15fr)_minmax(0,1.2fr)_148px_74px_62px_92px_66px_92px_112px_26px] gap-x-3";
const BILLING = ["Subscription", "Prepaid wallet", "Postpaid card", "Yearly"];

function Kpi({ label, value, sub }: { label: string; value: React.ReactNode; sub: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-[7px] rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[34px] items-center text-[24px] font-semibold tracking-[-0.03em] text-t1 [&_bdi]:font-sans">{value}</span>
      <span className="text-[12.5px] leading-[1.5] text-t3 [&_bdi]:font-sans">{sub}</span>
    </div>
  );
}

/** Finance, Vendors: the register of who the company pays, with what each took this month. */
export function VendorsPage() {
  const tx = useBoardText();
  const { language } = useT();
  const access = useExpenseAccess();
  const period = usePeriod({ name: "this_month", from: "", to: "" });
  const vendors = useGetVendorsQuery();
  const data = useExpensePage(period.params, {});
  const kept = data.kept;
  const [update] = useUpdateVendorMutation();
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<Vendor | "new" | null>(null);
  useAutoRetry(vendors.isError, () => void vendors.refetch());

  const rows = useMemo(() => vendors.currentData?.results ?? [], [vendors.currentData]);
  const shown = useMemo(() => rows.filter((vendor) => !search.trim() || `${vendor.name} ${vendor.purpose}`.toLowerCase().includes(search.trim().toLowerCase())), [rows, search]);
  const byVendor = useMemo(() => {
    const map = new Map<string, typeof kept>();
    for (const row of kept) map.set(row.vendor.id, [...(map.get(row.vendor.id) ?? []), row]);
    return map;
  }, [kept]);
  const active = rows.filter((row) => row.active);
  const loading = vendors.isLoading && !vendors.data;
  const total = data.kpis.total;
  const range = data.range;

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
              ? <Button onClick={() => setEditing("new")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button>
              : <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex"><Button disabled><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button></span></Tooltip></TooltipProvider>}
          </>
        )} />
      <div className="flex items-center gap-3">
        <PeriodFilter variant="segmented" value={period.choice} onChange={period.setChoice} />
        <span className="ms-auto text-[12.5px] text-t3">{range ? rangeText(range.from, range.to, language, tx) : ""}</span>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <Kpi label={tx("Spent this month")} value={total !== null && total !== undefined ? <Amount minor={total} currency={HOME} /> : <span className="flex gap-3">{perCurrency(data.kept).map((m) => <Mono key={m.currency}>{amountText(m.amount_minor, m.currency, language)}</Mono>)}</span>}
          sub={tx("With {n} vendors").replace("{n}", String(byVendor.size))} />
        <Soon block><div className="flex opacity-55 [&>*]:flex-1"><Kpi label={tx("Subscriptions due soon")} value="—" sub={tx("Needs the billing day of each vendor")} /></div></Soon>
        <Soon block><div className="flex opacity-55 [&>*]:flex-1"><Kpi label={tx("Next one due")} value="—" sub={tx("Needs the billing day of each vendor")} /></div></Soon>
      </div>

      <div className="flex items-center gap-2">
        <div role="group" aria-label={tx("Billing")} className="inline-flex gap-0.5 rounded-lg bg-soft p-0.5">
          <span aria-current="true" className="inline-flex h-5 items-center gap-1.5 rounded-md border border-line bg-surface px-2.5 text-[12.5px] font-semibold text-t1 shadow-seg">{tx("All")}<Mono className="text-[11px] font-normal text-t3">{rows.length}</Mono></span>
          {BILLING.map((name) => (
            <Soon key={name}><span aria-disabled="true" className="inline-flex h-5 cursor-not-allowed items-center gap-1.5 rounded-md border border-transparent px-2.5 text-[12.5px] font-medium text-t3">{tx(name)}</span></Soon>
          ))}
        </div>
        <label className="ms-auto flex h-8 w-[220px] items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] focus-within:border-primary focus-within:shadow-field-focus">
          <input type="search" aria-label={tx("Search vendors")} placeholder={tx("Search vendors")} value={search} onChange={(event) => setSearch(event.target.value)}
            className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[13.5px] text-t1 outline-none placeholder:text-t3 [&::-webkit-search-cancel-button]:hidden" />
          <kbd className="rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] font-normal text-t3 [unicode-bidi:isolate]" dir="ltr">/</kbd>
        </label>
      </div>

      {vendors.isError && <ErrorBanner title={tx("We could not load vendors")} since={null} retrying onRetry={() => void vendors.refetch()} />}
      {loading ? (
        <div className="flex flex-col gap-4"><LoadingLine>{tx("Loading vendors…")}</LoadingLine>
          <div className="rounded-xl border border-line px-1.5 pt-1.5" aria-hidden="true">{[0, 1, 2, 3, 4].map((i) => <div key={i} className={cn(COLS, "h-[50px] items-center px-3.5", i > 0 && "border-t border-line")}><Bar className="h-3 w-24" /><Bar className="h-3 w-28" /><Bar className="h-[18px] w-24" /></div>)}</div></div>
      ) : !vendors.isError && rows.length === 0 ? (
        <EmptyBlock icon={Users} title={tx("No vendors yet")} text={tx("A vendor is anyone the company pays. Add one once and its currency, card and due day fill in every time.")}>
          {access.manages && <Button onClick={() => setEditing("new")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add vendor")}</Button>}
        </EmptyBlock>
      ) : (
        <div className={cn("rounded-xl border border-line px-1.5 pt-1.5", vendors.isError && "opacity-55")}>
          <div role="row" className={cn(COLS, "border-b border-line px-3.5 py-2.5 text-[12px] font-medium text-t3")}>
            <span>{tx("Name")}</span><span>{tx("What it is for")}</span><span>{tx("Billing")}</span><span>{tx("Due day")}</span><span>{tx("Currency")}</span><span>{tx("Card")}</span><span>{tx("Owner · section")}</span>
            <span className="font-semibold text-t2">{tx("Next due")}</span><span className="text-end">{tx("This month")}</span><span />
          </div>
          <div className="flex flex-col gap-0.5 pt-1">
            {shown.map((vendor) => {
              const mine = byVendor.get(vendor.id) ?? [];
              const sum = mine.length ? totalIn(mine) : 0;
              const card = /^(.*?)\s*(·+\s*\d+)\s*$/.exec(vendor.paid_from);
              return (
                <div key={vendor.id} role="row" className={cn(COLS, "h-[50px] items-center rounded-[10px] px-3.5 hover:bg-blue-tint", !vendor.active && "opacity-60")}>
                  <div className="flex min-w-0 items-center gap-[9px]"><VendorAvatar name={vendor.name} /><span className="truncate text-[13.5px] font-medium text-t1">{vendor.name}</span>
                    {!vendor.active && <span className="inline-flex h-5 items-center rounded-sm border border-badge-edge bg-soft px-[7px] text-[11.5px] font-medium text-t2">{tx("Switched off")}</span>}</div>
                  <span className="truncate text-[12.5px] text-t2">{vendor.purpose || "—"}</span>
                  <span className="text-t3">—</span><span className="text-t3">—</span>
                  {language === "ar" ? <span className="text-[13px] text-t2">{vendor.currency ? currencyWord(vendor.currency, language) : "—"}</span> : <Mono className="text-[12.5px] text-t2">{vendor.currency || "—"}</Mono>}
                  <span className="inline-flex items-center gap-[5px] whitespace-nowrap text-[12.5px] text-t2 ar:text-[13px]">{card ? <>{card[1]}<Mono className="text-[12px] text-t3">{card[2]}</Mono></> : vendor.paid_from || "—"}</span>
                  <span className="text-t3">—</span><span className="text-t3">—</span>
                  <div className="flex items-center justify-end gap-2">
                    {sum === null ? <Mono className="text-[13px] font-medium text-t1">{perCurrency(mine).map((m) => amountText(m.amount_minor, m.currency, language)).join(" · ")}</Mono>
                      : sum ? <Amount minor={sum} currency={HOME} className="text-[13px] font-medium text-t1" unitClassName="text-[12px]" /> : <span className="text-t3">—</span>}
                  </div>
                  <div className="flex justify-end">
                    {access.manages ? (
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild><Button variant="ghost" size="icon" className="size-6 text-t2" aria-label={tx("Actions")}><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-[210px] rounded-[10px] border-line-panel bg-raised p-[5px] shadow-float">
                          <DropdownMenuItem className="gap-2.5 rounded-md px-2.5 py-2 text-[13.5px]" onSelect={() => setEditing(vendor)}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-[15px] text-t3" />{tx("Edit vendor")}</DropdownMenuItem>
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
            <span className="ms-auto inline-flex items-baseline gap-2">{tx("Total")}{total !== null && total !== undefined ? <Amount minor={total} currency={HOME} className="text-[13.5px] font-semibold text-t1" /> : "—"}</span>
          </div>
        </div>
      )}
      {editing && <VendorSheet open vendor={editing === "new" ? null : editing} onOpenChange={(open) => { if (!open) setEditing(null); }} />}
    </div>
  );
}
