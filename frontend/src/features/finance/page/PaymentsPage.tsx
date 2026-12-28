import { useMemo, useState } from "react";
import { useNavigate } from "react-router";

import { FileBoardIcon } from "@/components/layout/boardIcons";
import { useListKeys } from "@/components/ds/useListKeys";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { useFilterSet } from "@/lib/useFilterSet";
import { cn } from "@/lib/utils";

import { METHOD_TEXT, PURPOSE_TEXT, labelOf } from "../codes";
import { DateText } from "../expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "../expenses/states";
import { useAutoRetry } from "../expenses/useExpenseData";
import { type Payment, clientContractsPath } from "../financeApi";
import { useFinanceText } from "../text";
import { useGetPaymentListQuery } from "./financePageApi";
import { counted, standing, useDayText, useFinanceAccess } from "./hooks";
import { CellAmount, ClientCell, ClientSearch, FinanceError, FinanceFrame, Head, ListRow, ListTable, Pager, RowMenu } from "./parts";
import { PaymentAction, PaymentFlags, PaymentSheet } from "./PaymentSheet";
import { InvoiceOrPayment } from "./PlainWords";
import { RecordPaymentButton } from "./RecordPayment";

const COLS = "min-[760px]:grid-cols-[84px_minmax(0,1fr)_124px_150px_30px] min-[1180px]:grid-cols-[92px_minmax(0,1.3fr)_124px_120px_minmax(0,1.3fr)_150px_30px]";
const WIDE = "max-[1180px]:hidden";
const MID = "max-[760px]:hidden";
const FILTERS = ["search", "offset", "payment"] as const;

/** Finance, Payments (Screen 22): every client's payments and refunds, newest first; a reversed one stays, struck out. */
export function PaymentsPage() {
  const { tx } = useFinanceText();
  const navigate = useNavigate();
  const access = useFinanceAccess();
  const dayText = useDayText();
  const { values, apply } = useFilterSet(FILTERS);
  const offset = Number.parseInt(values.offset, 10) || 0;
  const list = useGetPaymentListQuery({ search: values.search, offset });
  const data = list.currentData ?? (list.isError ? undefined : list.data);
  useAutoRetry(list.isError, () => void list.refetch());
  const [down, setDown] = useState(true);
  const [action, setAction] = useState<{ id: string; kind: "classify" | "reverse" | "link" } | null>(null);

  // a reversal row is not a line of its own: it strikes out the row it cancels and gives the reason
  const all = useMemo(() => data?.results ?? [], [data]);
  const reversals = useMemo(() => new Map(all.filter((row) => row.kind === "reversal").map((row) => [row.reverses, row])), [all]);
  const rows = useMemo(() => {
    const shown = all.filter((row) => row.kind !== "reversal");
    return down ? shown : shown.reverse();
  }, [all, down]);
  const open = (row: Payment) => apply({ payment: row.id, offset: values.offset });
  const keys = useListKeys({ count: rows.length, onOpen: (index) => open(rows[index]!) });
  const opened = all.find((row) => row.id === values.payment);
  const acting = action && all.find((row) => row.id === action.id);

  const noteOf = (row: Payment) => {
    const reason = reversals.get(row.id)?.reason;
    if (row.reversed_by && reason) return reason;
    const paid = counted(row).map((link) => link.invoice.number).filter(Boolean);
    if (paid.length) return tx(paid.length === 1 ? "Invoice {number}" : "Invoices {number}", { number: paid.join(", ") });
    return row.note || (row.purpose ? tx(labelOf(PURPOSE_TEXT, row.purpose)) : row.reference ?? "");
  };

  return (
    <FinanceFrame current="payments" paused={list.isError}>
      <InvoiceOrPayment />
      {list.isError && <FinanceError onRetry={() => void list.refetch()} />}
      {!data && !list.isError && <LoadingLine>{tx("Loading finance…")}</LoadingLine>}
      {data && data.total === 0 && !values.search && !offset ? (
        <EmptyBlock icon={FileBoardIcon} title={tx("No payments yet")} text={tx("Record a payment by hand when a client pays. Bank transfer, cash or mobile wallet.")}><RecordPaymentButton /></EmptyBlock>
      ) : !list.isError && (
        <>
          <div className="flex"><ClientSearch value={values.search} onChange={(search) => apply({ search, offset: "" })} /></div>
          <ListTable label={tx("Payments · section")} cols={COLS}
            head={<><Head sort={{ down, turn: () => setDown(!down) }}>{tx("Date")}</Head><Head>{tx("Client")}</Head><Head>{tx("Amount")}</Head><Head className={WIDE}>{tx("Method")}</Head><Head className={WIDE}>{tx("Note")}</Head><Head>{tx("Flag")}</Head><Head /></>}
            foot={data && <>{rows.length === 0 ? tx("No payment matches this search.") : tx("A reversed payment stays in the list and is not counted. Nothing is ever deleted.")}<Pager offset={offset} shown={all.length} more={data.more} onOffset={(next) => apply({ offset: next ? String(next) : "" })} /></>}>
            {!data && [0, 1, 2, 3].map((i) => <div key={i} aria-hidden="true" className="flex min-h-12 items-center gap-3 px-3.5"><Bar className="h-2.5 w-12" /><Bar className="size-[26px] rounded-full" /><Bar className="h-2.5 w-28" /><Bar className="ms-auto h-2.5 w-20" /></div>)}
            {rows.map((row, index) => {
              const props = keys.rowProps(index);
              const live = standing(row);
              const note = noteOf(row);
              const name = `${row.client.name} ${dayText(row.received_on)}`;
              return (
                <ListRow key={row.id} cols={COLS} active={props.selected} rowRef={props.rowRef} onOpen={() => open(row)}>
                  <span role="cell" className={cn("text-meta text-t2", MID)}><DateText>{dayText(row.received_on)}</DateText></span>
                  <ClientCell name={row.client.name} sub={(
                    <>
                      <span className="flex min-w-0 max-w-full gap-1 text-[12px] text-t3 max-[760px]:flex-col max-[760px]:gap-0 min-[1180px]:hidden"><span className="flex-none"><span className="min-[760px]:hidden">{dayText(row.received_on)} · </span>{tx(labelOf(METHOD_TEXT, row.method))}{note && <span className="max-[760px]:hidden"> ·</span>}</span>{note && <span dir="auto" title={note} className="min-w-0 max-w-full truncate max-[760px]:self-start">{note}</span>}</span>
                      <span className="min-[760px]:hidden"><PaymentFlags row={row} /></span>
                    </>
                  )} />
                  <div role="cell" className="flex max-[760px]:justify-end"><CellAmount minor={row.amount_minor} currency={row.currency} struck={Boolean(row.reversed_by)} negative={row.kind === "refund"} /></div>
                  <span role="cell" className={cn("truncate text-meta text-t2", WIDE)}>{tx(labelOf(METHOD_TEXT, row.method))}</span>
                  <span role="cell" dir="auto" title={note} className={cn("max-w-full justify-self-start truncate text-meta text-t3", WIDE)}>{note || "—"}</span>
                  <div role="cell" className={MID}><PaymentFlags row={row} /></div>
                  <RowMenu of={name}>
                    <DropdownMenuItem onSelect={() => open(row)}>{tx("Open the payment")}</DropdownMenuItem>
                    {access.readsAll && <DropdownMenuItem onSelect={() => void navigate(clientContractsPath(row.client.id))}>{tx("Open the client's money")}</DropdownMenuItem>}
                    {access.canRecord && live && (
                      <>
                        {access.readsAll && row.kind === "payment" && (row.unallocated_minor ?? 0) > 0 && <DropdownMenuItem onSelect={() => setAction({ id: row.id, kind: "link" })}>{tx("Link to an invoice")}</DropdownMenuItem>}
                        <DropdownMenuItem onSelect={() => setAction({ id: row.id, kind: "classify" })}>{tx(row.purpose ? "Change what it is for" : "Classify")}</DropdownMenuItem>
                        <DropdownMenuItem className="text-bad" onSelect={() => setAction({ id: row.id, kind: "reverse" })}>{tx("Reverse")}</DropdownMenuItem>
                      </>
                    )}
                  </RowMenu>
                </ListRow>
              );
            })}
          </ListTable>
        </>
      )}
      {opened && <PaymentSheet payment={opened} reversal={reversals.get(opened.id)} close={() => apply({ payment: "", offset: values.offset })} />}
      {acting && <PaymentAction row={acting} action={action.kind} close={() => setAction(null)} />}
    </FinanceFrame>
  );
}
