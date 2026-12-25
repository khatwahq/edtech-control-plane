import { Landmark } from "lucide-react";
import { useNavigate } from "react-router";

import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SelectField } from "@/components/ui/select-field";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { formatMonthNameIn } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { cn } from "@/lib/utils";

import { NewContractDialog } from "../ContractDialogs";
import { DateText, Mono } from "../expenses/bits";
import { Bar, EmptyBlock, LoadingLine } from "../expenses/states";
import { useAutoRetry } from "../expenses/useExpenseData";
import { clientContractsPath } from "../financeApi";
import { rateText } from "../format";
import { useFinanceText } from "../text";
import { type ContractStatus, type ListedContract, type Overview, useGetContractListQuery, useGetFinanceOverviewQuery } from "./financePageApi";
import { useCount, useFinanceAccess } from "./hooks";
import { BigAmounts, CellAmount, ClientCell, ClientSearch, FinanceError, FinanceFrame, Head, Kpi, KpiStrip, ListRow, ListTable, NotAllowed, Pager, PlusMark, RowMenu } from "./parts";

/** The board's columns; below 1280 px the plan goes under the client and the signing day is left out, below 760 px a row is a card. */
const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_116px_108px_150px_30px] min-[1280px]:grid-cols-[minmax(0,1.5fr)_minmax(0,1.5fr)_116px_108px_108px_130px_30px]";
const WIDE = "max-[1279px]:hidden";
const MID = "max-[759px]:hidden";

const STATUS: Record<ContractStatus, { tone: BadgeTone; dot: boolean; word: string }> = {
  active: { tone: "ok", dot: true, word: "Active · state" },
  awaiting_first_payment: { tone: "warn", dot: true, word: "Awaiting first payment" },
  draft: { tone: "neutral", dot: true, word: "Draft" },
  ended: { tone: "neutral", dot: false, word: "Ended" },
};

/** What a status could not know (backend finance/contract_list.py), in words. */
const NOTES: Record<string, string> = {
  in_force_unsigned: "It is in force, but no signing date was recorded.",
  not_started: "It has not started yet.",
  upfront_unknown: "No upfront amount is recorded, so a first payment cannot be checked.",
  payments_hidden: "Your role does not see the payments, so a first payment is not checked.",
  unclassified_payments: "This client has a payment nobody classified. It may be the first payment.",
  payment_in_other_currency: "The upfront payment is in another currency than the contract.",
  upfront_refunded: "The upfront payment was refunded.",
  payment_of_other_contract: "This client has more than one contract, so the payment may be for another one.",
};

export function ContractStatusBadge({ row }: { row: ListedContract }) {
  const { tx } = useFinanceText();
  const { tone, dot, word } = STATUS[row.status];
  const notes = row.status_notes.map((code) => NOTES[code]).filter((text): text is string => Boolean(text)).map((text) => tx(text)).join(" ");
  const badge = <StatusBadge tone={tone} dot={dot}>{tx(word)}{notes && <span aria-hidden="true" className="opacity-70">*</span>}</StatusBadge>;
  return notes ? <NotAllowed why={notes}>{badge}<span className="sr-only">{notes}</span></NotAllowed> : badge;
}

/** The four figures over the contracts. Each says what it is compared with or made of; an unknown one is a dash. */
function Figures({ data, failed, canSee }: { data?: Overview; failed: boolean; canSee: boolean }) {
  const { tx, money } = useFinanceText();
  const { language } = useT();
  const count = useCount();
  if (failed || !data) {
    const names = ["Collected this month", "Due · section", "Overdue · section", "Revenue share this month"];
    if (failed) return <div className="opacity-55"><KpiStrip>{names.map((name) => <Kpi key={name} label={tx(name)} sub={tx("Could not load")}><span className="text-t3">—</span></Kpi>)}</KpiStrip></div>;
    return <KpiStrip>{names.map((name) => <div key={name} aria-hidden="true" className="flex flex-1 flex-col gap-2 py-3.5"><Bar className="h-2.5 w-[70px]" /><Bar className="h-[29px] w-[120px]" /><Bar className="h-2.5 w-24" /></div>)}</KpiStrip>;
  }
  const first = <T extends { currency: string }>(rows: T[]) => [...rows].sort((a, b) => Number(b.currency === "EGP") - Number(a.currency === "EGP"));
  const { collected, owed, revenue_share: share } = data;

  const got = first(collected.currencies);
  const against = formatMonthNameIn(collected.compared_with.month, language);
  const change = got[0]?.change_bp;
  const versus = collected.compared_with.whole_month ? "{change} vs {month}" : "{change} vs the same days of {month}";
  const percent = change == null ? "" : `${change > 0 ? "+" : ""}${Math.round(change / 100)}%`;

  const open = first(owed.currencies ?? []);
  const lateRows = open.filter((row) => row.overdue.invoices > 0);
  const hidden = owed.amounts === "hidden";
  const amountsHidden = canSee && hidden && owed.currencies;
  const total = (rows: number[]) => rows.reduce((sum, n) => sum + n, 0); // a number of invoices, never an amount
  const dueCount = total(open.map((row) => row.due.invoices));
  const lateCount = total(lateRows.map((row) => row.overdue.invoices));
  const oldest = Math.max(0, ...lateRows.map((row) => row.overdue.oldest_days));

  const ours = share.amounts === "shown" ? first(share.currencies) : [];
  const main = ours[0];
  const shareLine = !main ? tx("No sales reported yet")
    : [main.rate_bp !== null && main.base_minor !== null
      ? tx("{rate} of {amount} reported", { rate: `${rateText(main.rate_bp)}%`, amount: money(main.base_minor, main.currency).replace(/\.0+(?=\D*$)/, "") })
      : tx("Of {amount} reported", { amount: money(main.sales_paid_minor, main.currency).replace(/\.0+(?=\D*$)/, "") }),
    main.source === "estimated" && tx("estimate"),
    main.incomplete_clients > 0 && tx("{clients} not worked out", { clients: count(main.incomplete_clients, "client") })].filter(Boolean).join(" · ");
  const noAccess = tx("Hidden for your role");

  return (
    <KpiStrip>
      <Kpi label={tx("Collected this month")} tone={change == null ? undefined : change >= 0 ? "ok" : undefined}
        sub={change == null ? (got.length ? tx("Nothing in the same days of {month}", { month: against }) : tx("No payment this month")) : tx(versus, { change: percent, month: against })}>
        <BigAmounts rows={got.length ? got : [{ currency: "EGP", amount_minor: 0 }]} />
      </Kpi>
      <Kpi label={tx("Due · section")} sub={amountsHidden ? `${count(dueCount, "invoice")} · ${tx("amount hidden")}` : hidden ? noAccess : dueCount ? count(dueCount, "invoice") : tx("Nothing is due")}>
        <BigAmounts rows={hidden ? [] : open.length ? open.map((row) => ({ currency: row.currency, amount_minor: row.due.amount_minor })) : [{ currency: "EGP", amount_minor: 0 }]} />
      </Kpi>
      <Kpi label={tx("Overdue · section")} tone={lateCount ? "bad" : undefined}
        sub={hidden && !amountsHidden ? noAccess : lateCount ? tx(lateCount === 1 ? "1 invoice · {days} late" : "{invoices} · oldest {days} late", { invoices: count(lateCount, "invoice"), days: count(oldest, "day") }) : tx("No invoice is late")}>
        <BigAmounts rows={hidden ? [] : lateRows.length ? lateRows.map((row) => ({ currency: row.currency, amount_minor: row.overdue.amount_minor })) : [{ currency: "EGP", amount_minor: 0 }]} />
      </Kpi>
      <Kpi label={tx("Revenue share this month")} sub={share.amounts === "hidden" ? noAccess : shareLine}>
        <BigAmounts rows={ours.map((row) => ({ currency: row.currency, amount_minor: row.share_minor }))} />
      </Kpi>
    </KpiStrip>
  );
}

const FILTERS = ["status", "plan", "search", "offset"] as const;
const ANY = "";

/** Finance, Contracts (Screen 22): what came in, what is owed, and every client's contract with its state. */
export function ContractsPage() {
  const { tx, day } = useFinanceText();
  const navigate = useNavigate();
  const count = useCount();
  const access = useFinanceAccess();
  const { values, apply } = useFilterSet(FILTERS);
  const offset = Number.parseInt(values.offset, 10) || 0;
  const list = useGetContractListQuery({ status: values.status, plan: values.plan, search: values.search, offset });
  const overview = useGetFinanceOverviewQuery(undefined, { skip: !access.readsPayments });
  const data = list.currentData ?? (list.isError ? undefined : list.data);
  const failed = list.isError || overview.isError;
  const retry = () => { if (list.isError) void list.refetch(); if (overview.isError) void overview.refetch(); };
  useAutoRetry(failed, retry);

  const rows = data?.results ?? [];
  const open = (row: ListedContract) => void navigate(clientContractsPath(row.client.id));
  const keys = useListKeys({ count: rows.length, onOpen: (index) => open(rows[index]!) });
  const filtered = Boolean(values.status || values.plan || values.search);
  const segment = (value: string, word: string, n?: number) => ({ value, label: <>{tx(word)}{n !== undefined && <Mono className="text-[11px] font-normal text-t3">{n}</Mono>}</> });
  const counts = data?.counts;
  const newContract = access.canManage && access.readsClients ? <NewContractDialog trigger={<Button><PlusMark />{tx("New contract")}</Button>} /> : null;

  return (
    <FinanceFrame current="contracts" paused={failed}>
      {failed && <FinanceError onRetry={retry} />}
      {!data && !failed && <LoadingLine>{tx("Loading finance…")}</LoadingLine>}
      {access.readsPayments && <Figures data={overview.currentData} failed={overview.isError} canSee={access.readsAll} />}
      {data && data.counts.all === 0 && !filtered ? (
        <EmptyBlock icon={Landmark} title={tx("No contracts yet")} text={tx("A contract records what a client agreed to pay. Add one when you convert a lead, or start it here.")}>{newContract}</EmptyBlock>
      ) : !list.isError && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl size="sm" label={tx("Contract state")} value={values.status} onValueChange={(status) => apply({ status, offset: "" })}
              options={[segment("", "All", counts?.all), segment("active", "Active · state", counts?.active), segment("draft", "Draft", counts?.draft), segment("ended", "Ended", counts?.ended)]} />
            <SelectField aria-label={tx("Plan")} className="h-8 w-[170px]" value={values.plan} onValueChange={(plan) => apply({ plan, offset: "" })}
              options={[{ value: ANY, label: tx("Plan: any") }, ...(data?.plans ?? (values.plan ? [values.plan] : [])).map((plan) => ({ value: plan, label: tx(plan) }))]} />
            <ClientSearch value={values.search} onChange={(search) => apply({ search, offset: "" })} />
          </div>
          <ListTable label={tx("Contracts")} cols={COLS}
            head={<><Head>{tx("Client")}</Head><Head className={WIDE}>{tx("Plan")}</Head><Head end>{tx("Value")}</Head><Head className={WIDE}>{tx("Signed on · section")}</Head><Head>{tx("Ends")}</Head><Head>{tx("Status")}</Head><Head /></>}
            foot={data && <>{data.total === 0 ? tx("No contract matches these filters.") : count(data.total, "contract")}{newContract && data.total > 0 && <span className="ms-3"><NewContractDialog trigger={<Button size="compact" variant="secondary"><PlusMark />{tx("New contract")}</Button>} /></span>}<Pager offset={offset} shown={rows.length} more={data.more} onOffset={(next) => apply({ offset: next ? String(next) : "" })} /></>}>
            {!data && [0, 1, 2, 3].map((i) => <Skeleton key={i} />)}
            {rows.map((row, index) => {
              const { current } = row;
              const props = keys.rowProps(index);
              const monthly = current?.value_kind === "base_fee";
              return (
                <ListRow key={row.id} cols={COLS} tall active={props.selected} rowRef={props.rowRef} onOpen={() => open(row)}>
                  <ClientCell name={row.client.name} sub={<><span className="truncate text-[12px] text-t3 min-[1280px]:hidden">{tx(current?.plan ?? "")}</span><span className="min-[760px]:hidden"><ContractStatusBadge row={row} /></span></>} />
                  <span role="cell" className={cn("truncate text-[12.5px] text-t2 ar:text-[13px]", WIDE)}>{current ? tx(current.plan) : "—"}</span>
                  <div role="cell" className="flex min-w-0 flex-col items-end pe-5 max-[759px]:pe-0">
                    {current?.value_kind ? <CellAmount minor={current.value_minor} currency={current.value_currency} /> : <span className="text-[12.5px] text-t3">—</span>}
                    {monthly && <span className="text-[11.5px] text-t3">{tx("per month")}</span>}
                  </div>
                  <span role="cell" className={cn("text-[12.5px] text-t2 ar:text-[13px]", WIDE)}>{current?.signed_on ? <DateText>{day(current.signed_on)}</DateText> : "—"}</span>
                  <span role="cell" className={cn("text-[12.5px] ar:text-[13px]", MID, current?.ends_on ? "text-t2" : "text-t3")}>{current?.ends_on ? <DateText>{day(current.ends_on)}</DateText> : tx("No end date")}</span>
                  <div role="cell" className={MID}><ContractStatusBadge row={row} /></div>
                  <RowMenu of={row.client.name}>
                    <DropdownMenuItem onSelect={() => open(row)}>{tx("Open the client's money")}</DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => void navigate(`${clientContractsPath(row.client.id)}?tab=contract`)}>{tx("All terms and versions")}</DropdownMenuItem>
                  </RowMenu>
                </ListRow>
              );
            })}
          </ListTable>
        </>
      )}
    </FinanceFrame>
  );
}

function Skeleton() {
  return (
    <div aria-hidden="true" className="flex min-h-[46px] items-center gap-3 border-b border-line px-3.5 last:border-0">
      <Bar className="size-[26px] rounded-full" /><Bar className="h-2.5 w-28" /><Bar className="ms-auto h-2.5 w-20" /><Bar className="h-[18px] w-16" />
    </div>
  );
}
