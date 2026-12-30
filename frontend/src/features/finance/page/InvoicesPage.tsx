import { ArrowRight } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";

import { ExportBoardIcon, FileBoardIcon } from "@/components/layout/boardIcons";
import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { cn } from "@/lib/utils";
import { useFilterSet } from "@/lib/useFilterSet";

import { DateText, Mono, Soon } from "../expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "../expenses/states";
import { useAutoRetry } from "../expenses/useExpenseData";
import { type Invoice, clientContractsPath } from "../financeApi";
import { InvoiceDetail } from "../Invoices";
import { useFinanceText } from "../text";
import { useGetInvoiceListQuery } from "./financePageApi";
import { late, owing } from "./invoiceState";
import { InvoiceStateBadge } from "./InvoiceStateBadge";
import { NewInvoiceButton } from "./NewInvoice";
import { useCount, useFinanceAccess, useDayText } from "./hooks";
import { CellAmount, ClientCell, ClientSearch, FinanceError, FinanceFrame, Head, ListRow, ListTable, RowMenu } from "./parts";
import { OpenCorrections } from "./OpenCorrections";
import { PaidOf } from "./PlainWords";
import { MarkPaidSheet } from "./RecordPayment";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_120px_100px_96px_30px] min-[1180px]:grid-cols-[120px_minmax(0,1.5fr)_120px_112px_92px_150px_30px]";
const WIDE = "max-[1180px]:hidden";
const MID = "max-[760px]:hidden";
const FILTERS = ["search", "state", "invoice"] as const;

const KEPT: Record<string, (row: Invoice) => boolean> = {
  "": () => true,
  open: owing,
  late,
  draft: (row) => row.status === "draft",
  paid: (row) => row.settlement === "paid" || row.settlement === "credited",
};

/** Finance, Invoices (Screen 22): every client's invoices, what each is waiting for, and its next step on the row. */
export function InvoicesPage() {
  const { tx, month } = useFinanceText();
  const navigate = useNavigate();
  const count = useCount();
  const access = useFinanceAccess();
  const dayText = useDayText();
  const { values, apply } = useFilterSet(FILTERS);
  const list = useGetInvoiceListQuery();
  const data = list.currentData;
  useAutoRetry(list.isError, () => void list.refetch());
  const [down, setDown] = useState<boolean | null>(null);
  const [paying, setPaying] = useState<string | null>(null);

  const all = useMemo(() => data?.results ?? [], [data]);
  const word = values.search.toLowerCase();
  const found = useMemo(() => all.filter((row) => !word || row.client.name.toLowerCase().includes(word) || row.number?.toLowerCase().includes(word)), [all, word]);
  const state = Object.hasOwn(KEPT, values.state) ? values.state : "";
  const rows = useMemo(() => {
    const kept = found.filter(KEPT[state]!);
    if (down === null) return kept;
    return [...kept].sort((a, b) => (a.due_on ?? "9999").localeCompare(b.due_on ?? "9999") * (down ? -1 : 1));
  }, [found, state, down]);
  const open = (row: Invoice) => apply({ invoice: row.id });
  const keys = useListKeys({ count: rows.length, onOpen: (index) => open(rows[index]!) });
  const segment = (value: string, label: string) => ({ value, label: <>{tx(label)}{data && <Mono className="text-[11px] font-normal text-t3">{found.filter(KEPT[value]!).length}</Mono>}</> });
  const payable = (row: Invoice) => access.canRecord && owing(row) && row.commission !== "hidden";
  const target = all.find((row) => row.id === paying);

  /** The row's next step, as the board gives one to each state. */
  const step = (row: Invoice) => {
    if (row.status === "draft") return access.canManage ? <Button size="compact" variant="secondary" onClick={() => open(row)}><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 rtl:rotate-180" />{tx("Issue · control")}</Button> : null;
    if (payable(row)) return <Button size="compact" variant="secondary" onClick={() => setPaying(row.id)}>{tx("Mark paid")}</Button>;
    if (row.settlement === "paid") return <Soon><Button size="compact" variant="ghost" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3" />PDF</Button></Soon>;
    return null;
  };

  return (
    <FinanceFrame current="invoices" paused={list.isError}>
      {list.isError && <FinanceError onRetry={() => void list.refetch()} />}
      {!data && !list.isError && <LoadingLine>{tx("Loading finance…")}</LoadingLine>}
      {data && all.length === 0 ? (
        <EmptyBlock icon={FileBoardIcon} title={tx("No invoices yet")} text={tx("A draft is built for each contract on the first of the month. You can also build one for a closed month here.")}><NewInvoiceButton /></EmptyBlock>
      ) : !list.isError && (
        <>
          <OpenCorrections onOpen={(invoice) => apply({ invoice })} />
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl size="sm" label={tx("Invoice state")} value={state} onValueChange={(next) => apply({ state: next })} className="max-w-full flex-wrap"
              options={[segment("", "All"), segment("open", "Waiting for payment"), segment("late", "Overdue · state"), segment("draft", "Draft"), segment("paid", "Paid · state")]} />
            <ClientSearch value={values.search} onChange={(search) => apply({ search })} />
          </div>
          <ListTable label={tx("Invoices · section")} cols={COLS}
            head={<><Head className={WIDE}>{tx("Number")}</Head><Head>{tx("Client")}</Head><Head>{tx("Amount")}</Head><Head>{tx("Status")}</Head><Head className={WIDE} sort={{ down: down ?? true, turn: () => setDown(!(down ?? false)) }}>{tx("Due")}</Head><Head end /><Head /></>}
            foot={data && <>{rows.length === 0 ? tx("No invoice matches these filters.") : `${count(rows.length, "invoice")} · ${tx("numbers are given automatically")}`}{data.more && <span className="ms-auto">{tx("Only the newest 200 invoices are listed. Older ones are on the client's Money tab.")}</span>}</>}>
            {!data && [0, 1, 2, 3].map((i) => <div key={i} aria-hidden="true" className="flex min-h-12 items-center gap-3 px-3.5"><Bar className="h-2.5 w-20" /><Bar className="size-[26px] rounded-full" /><Bar className="h-2.5 w-28" /><Bar className="ms-auto h-2.5 w-20" /></div>)}
            {rows.map((row, index) => {
              const props = keys.rowProps(index);
              const number = row.number ? <Mono className="text-[12.5px] font-medium text-t1">{row.number}</Mono> : <span className="truncate text-meta text-t3">{month(row.period)}</span>;
              return (
                <ListRow key={row.id} cols={COLS} active={props.selected} rowRef={props.rowRef} onOpen={() => open(row)}>
                  <span role="cell" className={cn("min-w-0 truncate", WIDE)}>{number}</span>
                  <ClientCell name={row.client.name} sub={(
                    <>
                      <PaidOf invoice={row} />
                      <span className="flex min-w-0 flex-wrap gap-x-1.5 text-[12px] text-t3 min-[1180px]:hidden">{number}{row.due_on && <span>{tx("due {day}", { day: dayText(row.due_on) })}</span>}</span>
                      <span className="flex items-center gap-2 min-[760px]:hidden" onClick={(event) => event.stopPropagation()}><InvoiceStateBadge invoice={row} />{step(row)}</span>
                    </>
                  )} />
                  <div role="cell" className="flex flex-col items-start max-[760px]:items-end">
                    <CellAmount minor={row.total_minor} currency={row.currency} />
                  </div>
                  <div role="cell" className={MID}><InvoiceStateBadge invoice={row} /></div>
                  <span role="cell" className={cn("text-meta text-t2", WIDE)}>{row.due_on ? <DateText>{dayText(row.due_on)}</DateText> : "—"}</span>
                  <div role="cell" className={cn("flex justify-end", MID)} onClick={(event) => event.stopPropagation()}>{step(row)}</div>
                  <RowMenu of={row.number ?? `${row.client.name} ${month(row.period)}`}>
                    <DropdownMenuItem onSelect={() => open(row)}>{tx("View invoice")}</DropdownMenuItem>
                    {payable(row) && <DropdownMenuItem onSelect={() => setPaying(row.id)}>{tx("Mark paid")}</DropdownMenuItem>}
                    <DropdownMenuItem onSelect={() => void navigate(clientContractsPath(row.client.id))}>{tx("Open the client's money")}</DropdownMenuItem>
                    {late(row) && <DropdownMenuItem disabled>{tx("Remind")} · {tx("Soon")}</DropdownMenuItem>}
                  </RowMenu>
                </ListRow>
              );
            })}
          </ListTable>
        </>
      )}
      {values.invoice && <InvoiceDetail id={values.invoice} canManage={access.canManage} close={() => apply({ invoice: "" })} />}
      {target && <MarkPaidSheet invoice={target} close={() => setPaying(null)} />}
    </FinanceFrame>
  );
}
