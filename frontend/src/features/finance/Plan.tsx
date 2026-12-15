import { FileText } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";

import { type PlanVersion, useGetClientPlanQuery } from "./financeApi";
import { BILLING_PERIOD_TEXT, MODEL_TEXT, formatMinor } from "./format";
import { TermsSummary } from "./Terms";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="col-span-2 break-words text-foreground">{children}</dd>
    </div>
  );
}

/** The commission of one version: none, the model with "commission: hidden", or the terms in words. */
function Commission({ version, hidden }: { version: PlanVersion; hidden: boolean }) {
  const terms = version.commission_terms;
  if (!terms) return <p className="text-sm text-muted-foreground">None: this version gives no commission line.</p>;
  const currency = terms.currency || version.currency;
  if (hidden) {
    return (
      <dl className="divide-y divide-border text-sm">
        <Fact label="Model">{MODEL_TEXT[terms.model] ?? terms.model}</Fact>
        <Fact label="Rates and amounts"><span className="text-muted-foreground">commission: hidden</span></Fact>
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
  const headingId = `plan-${version.id}`;
  return (
    <section aria-labelledby={headingId} className="space-y-3 rounded-lg border border-border bg-white p-5 shadow-md">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id={headingId} className="text-xl font-medium">{`${version.plan} · contract ${version.contract.number}, v${version.version}`}</h2>
        {version.in_force && <Badge variant="success">In force</Badge>}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <dl className="divide-y divide-border text-sm">
          <Fact label="Period">
            <Day value={version.starts_on} /> – {version.ends_on ? <Day value={version.ends_on} /> : "open-ended"}
          </Fact>
          <Fact label="Currency">{version.currency}</Fact>
          <Fact label="Billing">{BILLING_PERIOD_TEXT[version.billing_period] ?? version.billing_period}</Fact>
          <Fact label="Payment terms">
            {version.payment_terms_days === null
              ? `${defaultDays} days (the Settings' default)`
              : `${version.payment_terms_days} days`}
          </Fact>
          <Fact label="Base fee">{version.base_fee_minor === null ? "None" : formatMinor(version.base_fee_minor, version.currency)}</Fact>
          <Fact label="Signed on">{version.signed_on ? <Day value={version.signed_on} /> : "Not recorded"}</Fact>
        </dl>
        <div className="rounded-lg border border-gray-200 p-4">
          <h3 className="mb-1 text-base font-medium">Commission</h3>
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
  const plan = useGetClientPlanQuery(clientId);
  if (plan.error) return <QueryError title="Could not load this client's plan" error={plan.error} retry={plan.refetch} />;
  if (!plan.currentData) return <Spinner />;
  const { results, commission, default_payment_terms_days: defaultDays } = plan.currentData;
  if (!results.length) {
    return <EmptyState icon={FileText} title="No plan yet" description="The plan appears here once the client's contract is recorded." />;
  }
  return (
    <div className="space-y-4">
      {results.map((version) => (
        <VersionCard key={version.id} version={version} hidden={commission === "hidden"} defaultDays={defaultDays} />
      ))}
    </div>
  );
}
