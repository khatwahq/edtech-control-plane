import { FileText } from "lucide-react";
import type { ReactNode } from "react";

import { Day } from "@/components/ui/day";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";

import { type PlanVersion, useGetClientPlanQuery } from "./financeApi";
import { BILLING_PERIOD_TEXT, MODEL_TEXT } from "./format";
import { TermsSummary } from "./Terms";
import { useFinanceText } from "./text";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-t3">{label}</dt>
      <dd className="col-span-2 break-words text-t1">{children}</dd>
    </div>
  );
}

/** The commission of one version: none, the model with "commission: hidden", or the terms in words. */
function Commission({ version, hidden }: { version: PlanVersion; hidden: boolean }) {
  const { tx } = useFinanceText();
  const terms = version.commission_terms;
  if (!terms) return <p className="text-sm text-t3">{tx("None: this version gives no commission line.")}</p>;
  const currency = terms.currency || version.currency;
  if (hidden) {
    return (
      <dl className="divide-y divide-line text-sm">
        <Fact label={tx("Model")}>{tx(MODEL_TEXT[terms.model] ?? terms.model)}</Fact>
        <Fact label={tx("Rates and amounts")}><span className="text-t3">{tx("commission: hidden")}</span></Fact>
      </dl>
    );
  }
  return (
    <TermsSummary
      terms={{ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null, tiers: terms.tiers ?? undefined }}
      currency={currency} />
  );
}

function VersionCard({ version, hidden, defaultDays }: { version: PlanVersion; hidden: boolean; defaultDays: number }) {
  const { tx, money } = useFinanceText();
  const headingId = `plan-${version.id}`;
  return (
    <section aria-labelledby={headingId} className="space-y-3 rounded-xl border border-line p-[18px]">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id={headingId} className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{tx("{plan} · contract {number}, v{version}", { plan: version.plan, number: version.contract.number, version: version.version })}</h2>
        {version.in_force && <StatusBadge dot tone="ok">{tx("In force")}</StatusBadge>}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <dl className="divide-y divide-line text-sm">
          <Fact label={tx("Period · section")}>
            <Day value={version.starts_on} /> – {version.ends_on ? <Day value={version.ends_on} /> : tx("open-ended")}
          </Fact>
          <Fact label={tx("Currency")}>{version.currency}</Fact>
          <Fact label={tx("Billing · section")}>{tx(BILLING_PERIOD_TEXT[version.billing_period] ?? version.billing_period)}</Fact>
          <Fact label={tx("Payment terms")}>
            {version.payment_terms_days === null
              ? tx("{n} days (the Settings' default)", { n: defaultDays })
              : tx("{n} days · state", { n: version.payment_terms_days })}
          </Fact>
          <Fact label={tx("Base fee")}>{version.base_fee_minor === null ? tx("None · state") : money(version.base_fee_minor, version.currency)}</Fact>
          <Fact label={tx("Signed on")}>{version.signed_on ? <Day value={version.signed_on} /> : tx("Not recorded")}</Fact>
        </dl>
        <div className="rounded-lg border border-line p-4">
          <h3 className="mb-1 mt-0 text-[13.5px] font-semibold text-t1">{tx("Commission")}</h3>
          <Commission version={version} hidden={hidden} />
        </div>
      </div>
    </section>
  );
}

/**
 * The Plan tab of a client's finance page (PR F7b), read only: every version of the client's contracts, the one in
 * force first, with its payment terms, currency, billing period and commission terms. The commission's rates and
 * amounts come only to a holder of clients.business_metrics: the API leaves them out otherwise, and the tab says
 * "commission: hidden". Nothing here changes a contract (the Contract tab does, with finance.manage).
 */
export function PlanTab({ clientId }: { clientId: string }) {
  const { tx } = useFinanceText();
  const plan = useGetClientPlanQuery(clientId);
  if (plan.error) return <QueryError title={tx("Could not load this client's plan")} error={plan.error} retry={plan.refetch} />;
  if (!plan.currentData) return <Spinner />;
  const { results, commission, default_payment_terms_days: defaultDays } = plan.currentData;
  if (!results.length) {
    return <EmptyState icon={FileText} title={tx("No plan yet")} description={tx("The plan appears here once the client's contract is recorded.")} />;
  }
  return (
    <div className="space-y-4">
      {results.map((version) => (
        <VersionCard key={version.id} version={version} hidden={commission === "hidden"} defaultDays={defaultDays} />
      ))}
    </div>
  );
}
