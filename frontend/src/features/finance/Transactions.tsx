import { ArrowLeftRight } from "lucide-react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cairoToday } from "@/lib/datetime";

import { type Invoice, type Payment, clientFinancePath, useGetClientPaymentsQuery, useGetInvoicesQuery } from "./financeApi";
import { type FinanceText, useFinanceText } from "./text";

type Kind = "invoice" | "void" | "credit_note" | "payment" | "refund" | "reversal";

const KIND_TEXT: Record<Kind, string> = {
  invoice: "Invoice issued",
  void: "Invoice voided",
  credit_note: "Credit note",
  payment: "Payment",
  refund: "Refund",
  reversal: "Reversal",
};
const KIND_BADGE: Record<Kind, "secondary" | "success" | "orange" | "silver"> = {
  invoice: "silver",
  void: "secondary",
  credit_note: "orange",
  payment: "success",
  refund: "orange",
  reversal: "secondary",
};

/** One dated row of the timeline: an amount exactly as the API gave it (null: none, or hidden), never computed. */
interface Entry {
  key: string;
  day: string;
  kind: Kind;
  reference: string;
  amount: number | null;
  currency: string;
  hidden: boolean;
  to: string;
}

function fromInvoices(invoices: Invoice[], clientId: string, tx: FinanceText["tx"]): Entry[] {
  const open = (id: string) => `${clientFinancePath(clientId, "invoices")}&invoice=${encodeURIComponent(id)}`;
  return invoices.flatMap((invoice) => {
    if (!invoice.number || !invoice.issued_on) return []; // a draft is no transaction yet
    const hidden = invoice.commission === "hidden";
    const rows: Entry[] = [{
      key: `i-${invoice.id}`, day: invoice.issued_on, kind: "invoice", reference: invoice.number, amount: invoice.total_minor,
      currency: invoice.currency, hidden, to: open(invoice.id),
    }];
    for (const note of invoice.credit_notes) {
      rows.push({
        key: `cn-${note.id}`, day: note.issued_on, kind: "credit_note", reference: tx("{note} (on {invoice})", { note: note.number, invoice: invoice.number! }),
        amount: note.amount_minor, currency: note.currency, hidden, to: open(invoice.id),
      });
    }
    if (invoice.voided_at) {
      rows.push({
        key: `v-${invoice.id}`, day: cairoToday(new Date(invoice.voided_at)), kind: "void", reference: invoice.number, amount: null,
        currency: invoice.currency, hidden: false, to: open(invoice.id),
      });
    }
    return rows;
  });
}

function fromPayments(payments: Payment[], clientId: string): Entry[] {
  return payments.map((payment) => ({
    key: `p-${payment.id}`, day: payment.received_on, kind: payment.kind, reference: payment.reference ?? "—",
    amount: payment.amount_minor, currency: payment.currency, hidden: false,
    to: `${clientFinancePath(clientId, "payments")}#payment-${encodeURIComponent(payment.id)}`,
  }));
}

function amountText(entry: Entry, { tx, money }: FinanceText): string {
  if (entry.amount !== null) return money(entry.amount, entry.currency);
  return entry.hidden ? tx("commission: hidden") : "—";
}

/**
 * The Transactions tab of a client's finance page (PR F7b), read only: one dated timeline, newest first, of the
 * client's issued invoices, their credit notes and voids (finance.view or finance.manage) and its payments, refunds
 * and reversals (finance.view or finance.record_payment), each linking to its row on the Invoices or Payments tab. The
 * amounts are the API's, in minor units through format.ts; an invoice total or credit note that would reveal the
 * commission comes without its amount to a reader lacking clients.business_metrics, and says so. No running balance:
 * the API gives none, and a payment carries no invoice link, so nothing here allocates or adds up.
 */
export function TransactionsTab({ clientId, readsInvoices, readsPayments }: { clientId: string; readsInvoices: boolean; readsPayments: boolean }) {
  const text = useFinanceText();
  const { tx } = text;
  const invoices = useGetInvoicesQuery({ client: clientId }, { skip: !readsInvoices });
  const payments = useGetClientPaymentsQuery(clientId, { skip: !readsPayments });
  const error = invoices.error ?? payments.error;
  if (error) {
    const retry = () => { if (invoices.error) void invoices.refetch(); if (payments.error) void payments.refetch(); };
    return <QueryError title={tx("Could not load this client's transactions")} error={error} retry={retry} />;
  }
  if ((readsInvoices && !invoices.currentData) || (readsPayments && !payments.currentData)) return <Spinner />;
  const entries = [
    ...fromInvoices(invoices.currentData?.results ?? [], clientId, tx),
    ...fromPayments(payments.currentData?.results ?? [], clientId),
  ].sort((a, b) => b.day.localeCompare(a.day));
  if (!entries.length) {
    return <EmptyState icon={ArrowLeftRight} title={tx("No transaction yet")} description={tx("Issued invoices, credit notes and payments appear here as they happen.")} />;
  }
  const more = Boolean(invoices.currentData?.more || payments.currentData?.more);
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        {readsInvoices && readsPayments
          ? tx("Issued invoices, credit notes, voids, payments, refunds and reversals, newest first. No running balance: payments are not linked to invoices.")
          : readsInvoices
            ? tx("Issued invoices, credit notes and voids, newest first. Payments need finance.view or finance.record_payment.")
            : tx("Payments, refunds and reversals, newest first. Invoices need finance.view or finance.manage.")}
      </p>
      <div className="overflow-x-auto">
        <Table aria-label={tx("Transactions")}>
          <TableHeader>
            <TableRow>
              <TableHead>{tx("Date")}</TableHead><TableHead>{tx("Kind")}</TableHead><TableHead>{tx("Reference")}</TableHead>
              <TableHead className="text-end">{tx("Amount")}</TableHead><TableHead><span className="sr-only">{tx("Open")}</span></TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {entries.map((entry) => (
              <TableRow key={entry.key}>
                <TableCell className="whitespace-nowrap"><Day value={entry.day} /></TableCell>
                <TableCell><Badge variant={KIND_BADGE[entry.kind]}>{tx(KIND_TEXT[entry.kind])}</Badge></TableCell>
                <TableCell className="break-all">{entry.kind === "credit_note" ? entry.reference : <span dir="auto">{entry.reference}</span>}</TableCell>
                <TableCell className={entry.amount === null ? "whitespace-nowrap text-end text-muted-foreground" : "whitespace-nowrap text-end tabular-nums"}>
                  {amountText(entry, text)}
                </TableCell>
                <TableCell>
                  <Link to={entry.to} className="whitespace-nowrap text-sm font-medium text-primary-text hover:underline">
                    {entry.kind === "invoice" || entry.kind === "void" || entry.kind === "credit_note" ? tx("Open invoice") : tx("Open payment")}
                  </Link>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {more && <p className="text-sm text-muted-foreground">{tx("The newest 200 invoices and 200 payments are included.")}</p>}
    </div>
  );
}
