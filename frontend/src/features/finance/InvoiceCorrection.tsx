import { Check, CircleSlash } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Day } from "@/components/ui/day";
import { Field } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { cairoDayOf } from "@/lib/datetime";

import { type Correction, type CorrectionState, type Invoice, useCloseCorrectionMutation, useGetInvoicesQuery } from "./financeApi";
import { ActionDialog } from "./InvoiceAction";
import { PHONE_TABLE } from "./invoiceTable";
import { useFinanceText } from "./text";

const STATE: Record<CorrectionState, [BadgeTone, string]> = {
  open: ["warn", "Needs a decision · state"], settled: ["ok", "Difference settled"], dismissed: ["neutral", "Left as it is"], cleared: ["neutral", "No difference now"],
};

/**
 * What the month's newer data says about an issued invoice, and what a person decided. The invoice itself never
 * changes; the figures and the difference are the API's, and hidden without the client's business numbers.
 */
export function CorrectionSection({ invoice, correction, canManage }: { invoice: Invoice; correction: Correction; canManage: boolean }) {
  const { tx, money } = useFinanceText();
  const [tone, word] = STATE[correction.state] ?? STATE.open;
  const { invoiced, now, difference_minor: difference, currency, closed } = correction;
  const open = correction.state === "open";
  return (
    <section aria-labelledby="invoice-correction" className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="invoice-correction" className="m-0 text-[13px] font-semibold text-t1">{tx("Corrected after it went out")}</h3>
        <StatusBadge dot tone={tone}>{tx(word)}</StatusBadge>
      </div>
      {difference === null ? (
        <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("The month's data changed after this invoice went out. The figures show with access to the client's business numbers.")}</p>
      ) : open && (
        <p className="m-0 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text">
          {tx(difference > 0 ? "The month's data changed after this invoice went out: {amount} too little was invoiced." : "The month's data changed after this invoice went out: {amount} too much was invoiced.", { amount: money(Math.abs(difference), currency) })}
        </p>
      )}
      {invoiced && now && (
        <Table aria-label={tx("As invoiced and now")} className={PHONE_TABLE}>
          <TableHeader><TableRow><TableHead><span className="sr-only">{tx("Figure")}</span></TableHead><TableHead>{tx("As invoiced")}</TableHead><TableHead>{tx("By today's data")}</TableHead></TableRow></TableHeader>
          <TableBody>
            {([
              ["The month's sales", invoiced.sales_minor, now.sales_minor, true],
              ["Orders counted", invoiced.orders, now.orders, false],
              ["Our share of them", invoiced.commission_minor, now.commission_minor, true],
            ] as const).filter(([, before, after]) => before !== null || after !== null).map(([label, before, after, isMoney]) => (
              <TableRow key={label}>
                <TableCell>{tx(label)}</TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">{isMoney ? money(before, currency) : before ?? "—"}</TableCell>
                <TableCell className="whitespace-nowrap font-medium tabular-nums">{isMoney ? money(after, currency) : after ?? "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {correction.order_credits_minor ? <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("{amount} of it is given back by itself for reversed orders, and is not in the difference.", { amount: money(Math.abs(correction.order_credits_minor), currency) })}</p> : null}
      {correction.settled_minor && open ? <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("{amount} was settled before, and is not in the difference.", { amount: money(Math.abs(correction.settled_minor), currency) })}</p> : null}
      {closed && (
        <p className="m-0 text-[12.5px] leading-[1.65] text-t2">
          <Day value={cairoDayOf(closed.at)} />{" · "}
          {closed.credit_note ? tx("Settled by credit note {number} ({amount}).", { number: closed.credit_note.number, amount: money(closed.credit_note.amount_minor, currency) })
            : closed.adjustment ? tx("Settled by an adjustment of {amount}.", { amount: money(closed.adjustment.amount_minor, currency) })
              : closed.reason ? tx("Left as it is: {reason}", { reason: closed.reason }) : tx(word)}
        </p>
      )}
      {open && canManage && difference !== null && (
        <div role="toolbar" aria-label={tx("Decide on the difference")} className="flex flex-wrap gap-2">
          <SettleDialog invoice={invoice} correction={correction} difference={difference} />
          <LeaveDialog invoice={invoice} correction={correction} />
        </div>
      )}
    </section>
  );
}

/** The client's documents that can settle it, as far as the page knows; the API checks each again, its date included. */
function useDocuments(invoice: Invoice, correction: Correction, difference: number) {
  const { tx, money, month } = useFinanceText();
  const list = useGetInvoicesQuery({ client: invoice.client.id });
  const found = cairoDayOf(correction.found_at);
  const options = (list.currentData?.results ?? []).filter((row) => row.currency === correction.currency).flatMap((row) => [
    ...(difference < 0 ? row.credit_notes : []).filter((note) => !note.for_reversed_orders && note.issued_on >= found)
      .map((note) => ({ value: `credit_note:${note.id}`, label: tx("Credit note {number}, {amount}", { number: note.number, amount: money(note.amount_minor, note.currency) }) })),
    ...row.lines.filter((line) => line.adjustment && line.amount_minor !== null && line.amount_minor > 0 === difference > 0)
      .map((line) => ({ value: `adjustment:${line.adjustment}`, label: tx("Adjustment of {amount} on {month}", { amount: money(line.amount_minor, row.currency), month: month(row.period) }) })),
  ]);
  return { options, loading: list.isFetching && !list.currentData, failed: Boolean(list.error) };
}

function SettleDialog({ invoice, correction, difference }: { invoice: Invoice; correction: Correction; difference: number }) {
  const { tx, money } = useFinanceText();
  const [closeCorrection] = useCloseCorrectionMutation();
  const { options, loading, failed } = useDocuments(invoice, correction, difference);
  const [chosen, setChosen] = useState("");
  const none = !loading && !failed && options.length === 0;
  return (
    <ActionDialog trigger={tx("Settle the difference")} icon={<Check className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Settle {amount}", { amount: money(Math.abs(difference), correction.currency) })}
      label={tx("Mark as settled")}
      description={<>
        <p>{tx("Choose what already put it right. This only links the two: it makes no document and moves no money.")}</p>
        {none && <p>{tx(difference < 0
          ? "There is nothing to choose yet. Write a credit note on this invoice, or take the amount off the client's next draft with an adjustment, then come back."
          : "There is nothing to choose yet. Add the amount to the client's next draft with an adjustment, then come back.")}</p>}
        {failed && <p>{tx("The client's documents could not be loaded. Close this and try again.")}</p>}
      </>}
      submit={() => {
        const [kind, id] = chosen.split(":");
        if (!id) return { errors: { document: tx("Choose the credit note or the adjustment that settles it.") } };
        return closeCorrection({ id: invoice.id, version: correction.version, outcome: "settled", ...(kind === "credit_note" ? { credit_note: id } : { adjustment: id }) }).then((result) => {
          if (!result.error) toast.success(tx("Difference settled."));
          return result;
        });
      }}>
      {(shown) => (
        <LabeledSelect required label={tx("Settled by")} value={chosen} onValueChange={setChosen} error={shown.document}
          options={[{ value: "", label: tx(loading ? "Loading…" : "Choose a document"), disabled: true }, ...options]} />
      )}
    </ActionDialog>
  );
}

function LeaveDialog({ invoice, correction }: { invoice: Invoice; correction: Correction }) {
  const { tx } = useFinanceText();
  const [closeCorrection] = useCloseCorrectionMutation();
  const [reason, setReason] = useState("");
  return (
    <ActionDialog trigger={tx("Leave it")} icon={<CircleSlash className="size-3.5" strokeWidth={1.75} aria-hidden="true" />} title={tx("Leave the difference as it is")}
      label={tx("Leave it as it is")}
      description={<p>{tx("Nothing is charged or given back. If newer data changes the difference, it asks again.")}</p>}
      submit={() => {
        if (!reason.trim()) return { errors: { reason: tx("Give the reason.") } };
        return closeCorrection({ id: invoice.id, version: correction.version, outcome: "dismissed", reason: reason.trim() }).then((result) => {
          if (!result.error) toast.success(tx("The difference stays as it is."));
          return result;
        });
      }}>
      {(shown, fields) => (
        <Field required label={tx("Reason")} hint={tx("Kept with the decision; not written to the audit log.")} error={shown.reason ?? fields.reason?.join(" ")}>
          <Textarea maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
      )}
    </ActionDialog>
  );
}
