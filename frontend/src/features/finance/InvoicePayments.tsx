import { Link } from "react-router";

import { Dot } from "@/components/ds/Dot";
import { Button } from "@/components/ui/button";
import { Day } from "@/components/ui/day";
import { useT } from "@/i18n";

import { type Invoice, clientFinancePath } from "./financeApi";
import { formatMinor } from "./format";

/**
 * The payments applied to an invoice, as the API lists them: the day, the method, the reference and what this invoice
 * took of each (with the payment's whole amount when it paid more than this one). Payments are recorded, applied and
 * undone on the client's Payments tab; this list only reads.
 */
export function InvoicePayments({ invoice, canRecord }: { invoice: Invoice; canRecord: boolean }) {
  const { t } = useT();
  const live = invoice.status === "issued" || invoice.status === "overdue";
  if (!live && !invoice.payments.length) return null;
  const money = (minor: number | null) => formatMinor(minor, invoice.currency);
  return (
    <section aria-labelledby="invoice-payments" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="invoice-payments" className="text-base font-medium">{t("invoice.payments.title")}</h3>
        {canRecord && live && (invoice.outstanding_minor ?? 0) > 0 && (
          <Button asChild size="sm" variant="secondary"><Link to={clientFinancePath(invoice.client.id, "payments")}>{t("invoice.payments.goRecord")}</Link></Button>
        )}
      </div>
      {invoice.payments.length > 0 ? (
        <ul aria-label={t("invoice.payments.label")} className="divide-y divide-line rounded-lg border border-line">
          {invoice.payments.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5 text-sm">
              <Dot status={row.reversed ? "neutral" : "success"} />
              <Day value={row.received_on} />
              <span className="text-t2">{t(`payments.method.${row.method}`)}</span>
              <span className="min-w-0 break-all text-t3" dir="ltr">{row.reference ?? "—"}</span>
              <span className="ms-auto tabular-nums text-t1">
                {row.payment_amount_minor !== null && row.amount_minor !== null && row.payment_amount_minor !== row.amount_minor
                  ? t("invoice.payments.part", { amount: money(row.amount_minor), total: money(row.payment_amount_minor) })
                  : money(row.amount_minor)}
              </span>
              {row.reversed && <span className="text-t3">{t("invoice.payments.reversed")}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{`${t("invoice.payments.none")} ${t("invoice.payments.how")}`}</p>
      )}
    </section>
  );
}
