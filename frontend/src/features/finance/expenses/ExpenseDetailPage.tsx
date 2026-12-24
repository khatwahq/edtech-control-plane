import { ExternalLink, Lock, Plus } from "lucide-react";

import { UndoBoardIcon as Undo2 } from "@/components/layout/boardIcons";
import { type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";

import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { formatDayIn, formatFeedTimeIn, formatInstantDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Amount, CategoryPill, DateText, FinanceHeader, Mono, PaidFrom, Soon, VendorAvatar } from "./bits";
import { HOME, converted, currencyWord } from "./expenseMath";
import { useGetExpenseQuery } from "./expensesApi";
import { ReverseDialog } from "./ReverseExpense";
import { useExpenseAccess } from "./useExpenseData";
import { REVERSED_AR, amountText, serviceName } from "./helpers";
import { EXPENSES_PATH } from "./paths";

function Row({ label, first, children }: { label: string; first?: boolean; children: ReactNode }) {
  return (
    <div className={cn("flex items-center gap-3", first ? "min-h-10" : "min-h-[41px] border-t border-line")}>
      <span className="w-[140px] flex-none text-[12.5px] text-t3 ar:text-[13px]">{label}</span>
      <span className="inline-flex min-w-0 flex-wrap items-center gap-2">{children}</span>
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex items-center gap-2.5"><h2 className="m-0 text-[14px] ar:text-[14.5px] font-semibold text-t1">{title}</h2></div>
      {children}
    </section>
  );
}

function Event({ icon: Icon, title, when, detail, last }: { icon: typeof Plus; title: string; when: string; detail: ReactNode; last?: boolean }) {
  return (
    <div className="flex gap-3.5">
      <div className="flex flex-col items-center gap-1.5">
        <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] bg-soft text-t2"><Icon strokeWidth={1.75} className="size-3.5" /></span>
        {!last && <span aria-hidden="true" className="w-px flex-1 bg-line" />}
      </div>
      <div className={cn("flex flex-1 flex-col gap-[3px] pt-[5px]", !last && "pb-5")}>
        <div className="flex items-baseline gap-3"><span className="text-[13.5px] leading-[1.55] text-t1">{title}</span><span className="ms-auto"><DateText className="text-[12px] text-t3 ar:text-[12.5px]">{when}</DateText></span></div>
        <span className="text-[12.5px] leading-[1.55] text-t3">{detail}</span>
      </div>
    </div>
  );
}

/** One expense, read only: what was recorded, where it was counted, what happened to it, and Reverse (a reversal row, never an edit). */
export function ExpenseDetailPage() {
  const { expenseId = "" } = useParams();
  const tx = useBoardText();
  const { language } = useT();
  const access = useExpenseAccess();
  const query = useGetExpenseQuery(expenseId);
  const expense = query.currentData;
  const reversal = useGetExpenseQuery(expense?.reversed_by ?? "", { skip: !expense?.reversed_by });
  const [reversing, setReversing] = useState(false);

  if (query.isError) return <div className="flex flex-col gap-6"><FinanceHeader current="expenses" crumbs={[{ label: tx("Expenses"), to: EXPENSES_PATH }]} title={tx("Expenses")} /><QueryError title={tx("We could not load expenses")} error={query.error} retry={() => void query.refetch()} /></div>;
  if (!expense) return <div className="flex flex-col gap-6"><FinanceHeader current="expenses" crumbs={[{ label: tx("Expenses"), to: EXPENSES_PATH }]} title={tx("Expenses")} /><div className="flex justify-center py-16"><Spinner /></div></div>;

  const reversed = Boolean(expense.reversed_by);
  const isReversal = expense.kind === "reversal";
  const egp = expense.currency === HOME ? null : converted(expense);
  const rate = expense.fx_rate && expense.fx_currency ? `1 ${language === "ar" ? currencyWord(expense.currency, language) : expense.currency} = ${expense.fx_rate} ${language === "ar" ? currencyWord(expense.fx_currency, language) : expense.fx_currency}` : null;
  const lines = expense.allocations;
  const struck = reversed ? "line-through text-t3" : "text-t1";
  const reversalRow = reversal.currentData;

  return (
    <div className="flex flex-col gap-6 [line-height:normal]">
      <div className="flex flex-col gap-4">
        <nav aria-label="breadcrumb" className="flex items-center gap-1.5 text-[12.5px] text-t3">
          <span>{tx("Finance")}</span><Chevron /><Link to={EXPENSES_PATH} className="hover:text-t1">{tx("Expenses")}</Link><Chevron />{expense.number ? <Mono className="text-[12px] text-t2">{expense.number}</Mono> : <span className="text-t2">{expense.vendor.name}</span>}
        </nav>
        <div className="flex items-center gap-4">
          <VendorAvatar name={expense.vendor.name} size={44} />
          <div className="flex flex-col items-start gap-1.5">
            <div className="flex items-baseline gap-3">
              <h1 className="m-0 text-[24px] font-semibold leading-[1.3] en:tracking-[-0.025em] text-t1">{expense.vendor.name}</h1>
              <Amount minor={expense.amount_minor} currency={expense.currency} className={cn("text-[24px] font-sans font-semibold tracking-[-0.03em]", struck)} unitClassName={cn("text-[20.6px] font-semibold", struck)} />
            </div>
            <div className="flex items-center gap-2 [&>*]:leading-[normal]">
              <StatusBadge tone={reversed || isReversal ? "neutral" : "ok"} dot className="h-5">{isReversal ? tx("Reversal") : reversed ? (language === "ar" ? REVERSED_AR : tx("Reversed")) : tx("Counted")}</StatusBadge>
              <CategoryPill category={expense.category} />
              <span className="text-[12.5px] text-t3">{formatDayIn(expense.spent_on, language)}</span>
            </div>
          </div>
          <div className="ms-auto flex gap-2">
            {isReversal || reversed ? null : access.manages
              ? <Button variant="danger" onClick={() => setReversing(true)}><Undo2 aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:-scale-x-100" />{tx("Reverse…")}</Button>
              : <TooltipProvider delayDuration={150}><Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex"><Button variant="danger" disabled><Undo2 aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:-scale-x-100" />{tx("Reverse…")}</Button></span></Tooltip></TooltipProvider>}
          </div>
        </div>
      </div>

      {reversed ? (
        <div className="flex items-start gap-3.5 rounded-[10px] bg-soft p-4">
          <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] bg-track text-t2"><Undo2 strokeWidth={1.75} className="size-4" /></span>
          <div className="flex flex-1 flex-col gap-1">
            <span className="text-[14px] font-semibold text-t1">{reversalRow ? tx("Reversed on {day}").replace("{day}", formatInstantDayShortIn(reversalRow.recorded_at, language)) : language === "ar" ? REVERSED_AR : tx("Reversed")}</span>
            <span className="text-[12.5px] leading-[1.65] text-t2 ar:text-[13px]">{reversalRow ? `${tx("Reason:")} ${reversalRow.reason}. ` : ""}{tx("It is not counted in any total.")}</span>
          </div>
        </div>
      ) : (
        <div className="flex items-start gap-2.5 rounded-[10px] bg-soft px-3.5 py-3 text-[12.5px] leading-[1.65] text-t2 ar:text-[13px]">
          <Lock aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3 flex-none text-t3" />
          <span>{tx("Saved expenses cannot be edited. To fix a mistake, reverse this one and add a new one.")}</span>
        </div>
      )}

      <div className="grid grid-cols-[minmax(0,1fr)_440px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("Details")}>
            <div className="flex flex-col">
              {expense.number && <Row label={tx("Number")} first><Mono className="text-[13px] font-medium text-t1">{expense.number}</Mono></Row>}
              <Row label={tx("Date")} first={!expense.number}><span className="text-[13.5px] text-t1 ar:text-[14px]">{formatDayIn(expense.spent_on, language)}</span></Row>
              <Row label={tx("Vendor")}><span className="flex min-w-0 items-center gap-[9px]"><VendorAvatar name={expense.vendor.name} size={22} /><span className="truncate text-[13.5px] font-medium text-t1 ar:text-[14px]">{expense.vendor.name}</span></span></Row>
              <Row label={tx("Category")}><CategoryPill category={expense.category} /></Row>
              <Row label={tx("Description")}><span className="text-[13.5px] text-t1 ar:text-[14px]">{expense.note || "—"}</span></Row>
              <Row label={tx("Amount")}><Amount minor={expense.amount_minor} currency={expense.currency} className={cn("text-[13.5px] font-semibold", struck)} unitClassName="text-[13px]" /></Row>
              {rate && <Row label={tx("Exchange rate")}><span className="text-[13.5px] text-t1 ar:text-[14px]">{language === "ar" ? <bdi dir="rtl" className="font-sans">{rate}</bdi> : <Mono>{rate}</Mono>}</span></Row>}
              {egp !== null && <Row label={tx("In pounds")}><Amount minor={egp} currency={HOME} className={cn("text-[13.5px] font-semibold", struck)} unitClassName="text-[13px]" /></Row>}
              <Row label={tx("Counted on")}>
                {lines.length === 0 ? <span className="text-[13.5px] text-t1 ar:text-[14px]">{tx("Whole company")}</span> : (
                  <span className="flex flex-col gap-1.5">
                    {lines.map((line, index) => (
                      <span key={index} className="flex flex-wrap items-center gap-2">
                        {line.client && <span className="inline-flex items-center gap-1 text-[13.5px] font-medium text-primary-text">{line.client.name}</span>}
                        {line.service && <span className="inline-flex h-5 items-center rounded-sm border border-badge-edge bg-soft px-[7px] text-[11.5px] font-medium text-t2">{serviceName(line.service, tx)}</span>}
                        {lines.length > 1 && <Amount minor={line.amount_minor} currency={expense.currency} className="text-[12.5px] text-t3" unitClassName="text-[12px]" />}
                      </span>
                    ))}
                  </span>
                )}
              </Row>
              <Row label={tx("Paid from")}><span className="inline-flex items-center gap-[5px] text-[12.5px] text-t1">{expense.paid_from ? <PaidFrom label={expense.paid_from} /> : "—"}</span></Row>
              <Row label={tx("Repeats")}><span className="text-[13.5px] text-t1 ar:text-[14px]">{expense.cycle ? tx(expense.cycle === "monthly" ? "Monthly" : "Yearly") : tx("No")}</span></Row>
            </div>
          </Card>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Receipt")}>
            <div className="flex h-[150px] items-end justify-center overflow-hidden rounded-lg bg-soft">
              <div className="box-border flex h-32 w-[170px] flex-col gap-[9px] rounded-t-md border border-b-0 border-line-panel bg-raised p-4" aria-hidden="true">
                <span className="h-2.5 w-[44%] rounded-[3px] bg-track" /><span className="h-[7px] w-[70%] rounded-[3px] bg-track" /><span className="h-[7px] w-full rounded-[3px] bg-track" /><span className="h-[7px] w-full rounded-[3px] bg-track" /><span className="h-[7px] w-[56%] rounded-[3px] bg-track" />
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[12.5px] text-t3">{tx("No receipt attached")}</span>
              <Soon><Button variant="secondary" size="compact" disabled className="ms-auto"><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3" />{language === "ar" ? "افتح" : tx("Open")}</Button></Soon>
            </div>
          </Card>
          <Card title={tx("What happened")}>
            <div className="flex flex-col">
              {reversed && reversalRow && (
                <Event icon={Undo2} title={tx("This expense was reversed")} when={formatFeedTimeIn(reversalRow.recorded_at, new Date(), language)} detail={`${tx("Reason:")} ${reversalRow.reason}`} />
              )}
              <Event icon={Plus} last title={tx(isReversal ? "This reversal was recorded" : "This expense was added")} when={formatFeedTimeIn(expense.recorded_at, new Date(), language)}
                detail={`${expense.vendor.name}, ${amountText(expense.amount_minor, expense.currency, language)}${lines.length ? `, ${tx("counted on")} ${lines.map((line) => line.client?.name ?? (line.service ? serviceName(line.service, tx) : "")).join(", ")}` : ""}`} />
            </div>
          </Card>
        </div>
      </div>
      {reversing && <ReverseDialog expense={expense} open onOpenChange={setReversing} />}
    </div>
  );
}

function Chevron() {
  return <svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className="rtl:rotate-180"><path d="m9 18 6-6-6-6" /></svg>;
}
