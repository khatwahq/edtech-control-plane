import { useState } from "react";

import { Button } from "@/components/ui/button";

import { useGetOpenCorrectionsQuery } from "../financeApi";
import { useFinanceText } from "../text";

const FIRST = 3;

/** The issued invoices whose month was corrected after they went out and that nobody has decided on. Nothing shows when there are none. */
export function OpenCorrections({ onOpen }: { onOpen: (invoice: string) => void }) {
  const { tx, money, month } = useFinanceText();
  const [all, setAll] = useState(false);
  const { currentData: data } = useGetOpenCorrectionsQuery();
  if (!data?.results.length) return null;
  const rows = all ? data.results : data.results.slice(0, FIRST);
  return (
    <section aria-labelledby="open-corrections" className="rounded-xl bg-warn-tint px-4 py-3">
      <h2 id="open-corrections" className="m-0 text-[13px] font-semibold text-warn-text">
        {tx("Invoices corrected after going out, waiting for a decision: {n}", { n: `${data.results.length}${data.more ? "+" : ""}` })}
      </h2>
      <ul className="m-0 mt-1.5 list-none p-0">
        {rows.map((row) => (
          <li key={row.id}>
            <button type="button" onClick={() => onOpen(row.invoice.id)} className="flex min-h-9 w-full flex-wrap items-center gap-x-3 gap-y-0.5 rounded-lg py-1 text-start text-[13px] text-t1 hover:underline focus-visible:outline-2 focus-visible:outline-primary">
              <bdi dir="ltr" className="font-mono text-[12.5px] font-medium">{row.invoice.number}</bdi>
              <span className="min-w-0 break-words">{row.client.name}</span>
              <span className="text-t2">{month(row.period)}</span>
              <span className="text-t2">{row.difference_minor === null ? tx("Amount hidden") : tx(row.difference_minor > 0 ? "{amount} too little" : "{amount} too much", { amount: money(Math.abs(row.difference_minor), row.currency) })}</span>
            </button>
          </li>
        ))}
      </ul>
      {data.results.length > FIRST && !all && <Button type="button" size="compact" variant="ghost" onClick={() => setAll(true)}>{tx("Show all of them")}</Button>}
      {data.more && all && <p className="m-0 mt-1 text-[12px] text-t2">{tx("Only the newest 200 are listed.")}</p>}
    </section>
  );
}
