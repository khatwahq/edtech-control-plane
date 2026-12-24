import { useMemo, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatMonthLongIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Amount } from "./bits";
import { expenseErrorKey } from "./codes";
import { HOME, converted, counts, totalIn } from "./expenseMath";
import { type Expense, useGetExpensesQuery, useReverseExpenseMutation } from "./expensesApi";
import { V2Field, V2Input, V2Select } from "./fields";
import { PanelDialog } from "./overlays";
import { REASONS } from "./helpers";


/** The first and last day (YYYY-MM-DD) of the month a day falls in. */
function monthOf(day: string): { from: string; to: string } {
  const year = Number(day.slice(0, 4));
  const month = Number(day.slice(5, 7));
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return { from: `${day.slice(0, 7)}-01`, to: `${day.slice(0, 7)}-${String(last).padStart(2, "0")}` };
}

/**
 * Reverse this expense? (the board's modal): a reason (the API needs one), an optional detail, and the effect shown
 * before anything happens: the month's total now and after. Nothing is edited: the API adds a reversal row.
 */
export function ReverseDialog({ expense, open, onOpenChange, onDone }: { expense: Expense; open: boolean; onOpenChange: (open: boolean) => void; onDone?: () => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const [reason, setReason] = useState("");
  const [details, setDetails] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [reverse, state] = useReverseExpenseMutation();
  const span = monthOf(expense.spent_on);
  const month = useGetExpensesQuery({ period: "custom", from: span.from, to: span.to }, { skip: !open });
  const effect = useMemo(() => {
    const rows = (month.currentData?.results ?? []).filter((row) => row.kind === "expense" && counts(row));
    const now = totalIn(rows);
    const mine = converted(expense);
    return now !== null && mine !== null ? { now, after: now - mine } : null;
  }, [month.currentData, expense]);

  async function submit() {
    if (!reason) { setProblem(tx("Choose why you are reversing it.")); return; }
    setProblem(null);
    const text = details.trim() ? `${tx(reason)}: ${details.trim()}` : tx(reason);
    const result = await reverse({ id: expense.id, reason: text });
    if ("error" in result) { setProblem(tx(expenseErrorKey(result.error))); return; }
    toast.success(tx("Expense reversed"), { description: tx("{vendor} is not counted any more.").replace("{vendor}", expense.vendor.name) });
    onOpenChange(false);
    onDone?.();
  }

  return (
    <PanelDialog open={open} onOpenChange={onOpenChange} title={tx("Reverse this expense?")}
      description={tx("It stays in the list, marked as reversed, and stops counting in every total. You cannot undo this.")}>
      <V2Field label={tx("Why are you reversing it?")} required error={problem}>
        <V2Select label={tx("Why are you reversing it?")} value={reason} onValueChange={setReason} invalid={Boolean(problem) && !reason} placeholder={tx("Choose")}
          options={REASONS.map((text) => ({ value: text, label: tx(text) }))} />
      </V2Field>
      <V2Field label={tx("More details")} htmlFor="reverse-details">
        <V2Input id="reverse-details" value={details} maxLength={300} onChange={(event) => setDetails(event.target.value)} />
      </V2Field>
      <div className="rounded-[10px] border border-line px-3.5 py-1">
        {effect ? (
          <>
            <Line label={tx("{month} total now").replace("{month}", formatMonthLongIn(span.from.slice(0, 7), language))}><Amount minor={effect.now} currency={HOME} className="text-[13px] font-medium" /></Line>
            <Line label={tx("After reversing")} top><Amount minor={effect.after} currency={HOME} className="text-[13px] font-medium" /></Line>
          </>
        ) : (
          <Line label={tx("Comes out of the total")}><Amount minor={expense.amount_minor} currency={expense.currency} className="text-[13px] font-medium" /></Line>
        )}
      </div>
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="secondary" size="large" onClick={() => onOpenChange(false)}>{tx("Keep it")}</Button>
        <Button variant="dangerConfirm" size="large" loading={state.isLoading} onClick={() => void submit()}>{tx("Reverse expense")}</Button>
      </div>
    </PanelDialog>
  );
}

function Line({ label, top, children }: { label: string; top?: boolean; children: React.ReactNode }) {
  return (
    <div className={`flex min-h-10 items-center gap-3 ${top ? "border-t border-line" : ""}`}>
      <span className="w-[190px] flex-none text-[12.5px] text-t3">{label}</span>
      <span className="inline-flex min-w-0 flex-wrap items-center gap-2">{children}</span>
    </div>
  );
}
