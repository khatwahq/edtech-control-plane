import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { Day } from "@/components/ui/day";
import { PeriodFilter } from "@/components/ui/period-filter";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { BusinessView } from "@/features/fleet/hub/ActivityBusiness";
import { CLIENT_STATUS_LABELS, labelOf } from "@/features/fleet/labels";
import { useT } from "@/i18n";
import { usePeriod } from "@/lib/period";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { businessPath, useGetBusinessClientsQuery, useGetClientBusinessQuery } from "./businessApi";

const HEAD = "px-3.5 py-2.5 text-start text-[12.5px] font-medium text-t3";
const CELL = "whitespace-normal px-3.5 py-3 text-start align-middle wrap-anywhere";

function Title({ children, note }: { children: ReactNode; note?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{children}</h1>
      {note && <p className="m-0 text-[13.5px] text-t3">{note}</p>}
    </div>
  );
}

/**
 * The clients whose numbers this person may open, with the last day that has numbers (decision 21). Needs
 * clients.business_metrics only; it shows no server or contact detail.
 */
export function BusinessPage() {
  const tx = useBoardText();
  const { currentData, error, refetch } = useGetBusinessClientsQuery();
  const clients = currentData?.results;
  return (
    <div className="container flex min-w-0 flex-col gap-6">
      <Title note={tx("Daily students, orders and sales per client, from each platform's reports")}>{tx("Business numbers")}</Title>
      {error ? (
        <QueryError title={tx("Could not load the clients")} error={error} retry={refetch} />
      ) : !clients ? (
        <Spinner />
      ) : !clients.length ? (
        <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center">
          <div className="text-[14px] font-semibold text-t1 ar:text-[15px]">{tx("No clients yet")}</div>
          <div className="mt-1 text-[13px] text-t3 ar:text-[13.5px]">{tx("A client's business numbers appear here once it is recorded.")}</div>
        </div>
      ) : (
        <>
          <div className="overflow-hidden rounded-xl border border-line">
            <table aria-label={tx("Clients")} className="w-full! table-fixed border-collapse text-[13.5px] text-t1">
              <thead className="border-b border-line bg-soft">
                <tr>
                  <th scope="col" className={HEAD}>{tx("Client")}</th>
                  <th scope="col" className={HEAD}>{tx("Status")}</th>
                  <th scope="col" className={HEAD}>{tx("Last day with numbers")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {clients.map((client) => (
                  <tr key={client.id}>
                    <td className={CELL}><Link className="font-medium text-primary-text hover:underline" to={businessPath(client.id)}><span dir="auto">{client.name}</span></Link></td>
                    <td className={CELL}><StatusBadge tone={client.status === "active" ? "ok" : "neutral"}>{tx(labelOf(CLIENT_STATUS_LABELS, client.status))}</StatusBadge></td>
                    <td className={CELL}>{client.latest_day ? <Day value={client.latest_day} /> : <span className="text-t3">{tx("No numbers yet")}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {currentData.truncated && <p className="m-0 text-[13px] text-t3">{tx("Only the first 500 clients are listed.")}</p>}
        </>
      )}
    </div>
  );
}

/**
 * One client's business numbers (design/observability.md §7.3): the same view as the client page's Activity tab, with a
 * period filter. It needs clients.business_metrics only, so a business role sees it without any other client or server
 * access. Counts and sums only; nothing here downloads, copies or exports (decision 22).
 */
export function ClientBusinessPage() {
  const { clientId = "" } = useParams();
  const tx = useBoardText();
  const { t } = useT();
  const period = usePeriod();
  // the same request as the view's own: one read
  const name = useGetClientBusinessQuery({ clientId, period: period.params }).data?.client.name;
  return (
    <div className="container flex min-w-0 flex-col gap-6">
      <div className="flex flex-col gap-2">
        <nav aria-label={tx("Breadcrumb")} className="flex min-w-0 items-center gap-1.5 text-[13px] text-t3">
          <Link to="/business" className="hover:text-t1 hover:underline">{tx("Business numbers")}</Link>
          {name && <><ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3 shrink-0 rtl:rotate-180" /><span dir="auto" className="truncate text-t2">{name}</span></>}
        </nav>
        <Title>{name ? <span dir="auto">{name}</span> : tx("Business numbers")}</Title>
      </div>
      <BusinessView clientId={clientId} period={{
        params: period.params, picked: period.choice.name !== "default", truncatedText: t("period.truncated"),
        filter: <PeriodFilter value={period.choice} onChange={period.setChoice} defaultLabel={t("period.defaultBusiness")} />,
      }} />
    </div>
  );
}
