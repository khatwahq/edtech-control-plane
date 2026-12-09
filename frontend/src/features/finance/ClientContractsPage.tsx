import { ArrowLeft, Handshake } from "lucide-react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { clientReaders } from "@/components/layout/navigation";
import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { useGetClientQuery } from "@/features/fleet/fleetApi";
import { cairoToday } from "@/lib/datetime";

import { NewContractDialog, NewVersionDialog } from "./ContractDialogs";
import { type ContractState, STATE_TEXT, contractState, firstStart, versionOn } from "./contracts";
import { type Contract, useGetContractsQuery } from "./financeApi";
import { formatMinor, termsLine } from "./format";
import { TermsSummary } from "./Terms";

const STATE_BADGE: Record<ContractState, "success" | "secondary" | "orange"> = { in_force: "success", upcoming: "orange", ended: "secondary" };

function ContractCard({ contract, canManage, today }: { contract: Contract; canManage: boolean; today: string }) {
  const state = contractState(contract, today);
  const current = versionOn(contract, today);
  const headingId = `contract-${contract.id}`;
  return (
    <section aria-labelledby={headingId} className="border border-border p-5 rounded-lg w-full shadow-md bg-white space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id={headingId} className="text-2xl font-medium">{`Contract ${contract.number}`}</h2>
        <Badge variant={STATE_BADGE[state]}>{STATE_TEXT[state]}</Badge>
        <span className="text-sm text-gray-600">
          <Day value={firstStart(contract)} /> – {contract.ends_on ? <Day value={contract.ends_on} /> : "open-ended"}
        </span>
        {canManage && !contract.ends_on && <div className="ms-auto"><NewVersionDialog contract={contract} /></div>}
      </div>
      {contract.ends_on && (
        <p role="note" className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm">
          Ended on <Day value={contract.ends_on} />{contract.end_reason ? `: ${contract.end_reason}` : "."}
        </p>
      )}
      <div className="overflow-x-auto">
        <Table aria-label={`Versions of contract ${contract.number}`}>
          <TableHeader>
            <TableRow>
              <TableHead>Version</TableHead><TableHead>From</TableHead><TableHead>Until</TableHead><TableHead>Plan</TableHead>
              <TableHead>Base fee</TableHead><TableHead>Commission</TableHead><TableHead>Signed on</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {[...contract.versions].reverse().map((version) => (
              <TableRow key={version.id} aria-current={version.id === current?.id && state === "in_force" ? "true" : undefined}>
                <TableCell className="whitespace-nowrap">
                  {`v${version.version}`}
                  {version.id === current?.id && state === "in_force" && <Badge variant="silver" className="ml-2">In force</Badge>}
                </TableCell>
                <TableCell className="whitespace-nowrap"><Day value={version.starts_on} /></TableCell>
                <TableCell className="whitespace-nowrap">{version.ends_on ? <Day value={version.ends_on} /> : "open-ended"}</TableCell>
                <TableCell>{version.plan}</TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">{version.base_fee_minor === null ? "None" : formatMinor(version.base_fee_minor, version.currency)}</TableCell>
                <TableCell>
                  {termsLine(version.commission_terms, version.commission_terms?.currency ?? version.currency)}
                  {version.commission_terms && !version.commission_terms.has_rate && (
                    <Badge variant="orange" className="ml-2">No commission line</Badge>
                  )}
                </TableCell>
                <TableCell className="whitespace-nowrap"><Day value={version.signed_on} /></TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {current && (
        <div className="rounded-lg border border-gray-200 p-4">
          <h3 className="mb-1 text-base font-medium">{`Commission terms of v${current.version}`}</h3>
          {current.commission_terms ? (
            <>
              <TermsSummary terms={current.commission_terms} currency={current.commission_terms.currency} />
              {!current.commission_terms.has_rate && (
                <p className="mt-2 text-sm text-muted-foreground">
                  A number this model needs is not set, so this version gives no commission line. Record a new version with it.
                </p>
              )}
            </>
          ) : <p className="text-sm text-muted-foreground">None: this version gives no commission line.</p>}
        </div>
      )}
    </section>
  );
}

/**
 * One client's contracts (Finance > Contracts > the client): each contract with its versions and the commission terms
 * of the version in force; finance.manage records a new version (never an edit) or, with no contract in force, a new
 * contract. A page of its own rather than a tab of the client sheet: the sheet is the client readers', and a finance
 * role needs no client permission (design/finance.md §7.1). Its business numbers link shows only with
 * clients.business_metrics, as the sheet's does.
 */
export function ClientContractsPage() {
  const { clientId = "" } = useParams();
  const me = useMe();
  const canManage = hasPermission(me, "finance.manage");
  const readsClient = clientReaders.some((key) => hasPermission(me, key));
  const contracts = useGetContractsQuery({ client: clientId });
  // the name of a client without a contract comes from the client list, when this person may read it
  const client = useGetClientQuery(clientId, { skip: !readsClient || !contracts.currentData || contracts.currentData.results.length > 0 });
  const rows = [...(contracts.currentData?.results ?? [])].sort((a, b) => (firstStart(b) ?? "").localeCompare(firstStart(a) ?? ""));
  const name = rows[0]?.client.name ?? client.currentData?.name;
  const today = cairoToday();
  // a new contract starts after every earlier one has ended (the server checks the days): offered once each has an end
  const openEnded = rows.some((contract) => !contract.ends_on);
  return (
    <div className="container min-w-0 space-y-6">
      <PageHeader title={name ? `${name}: contracts` : "Client contracts"} />
      <div className="flex flex-wrap items-center gap-4">
        <Link to="/finance/contracts" className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">
          <ArrowLeft aria-hidden="true" className="h-4 w-4" />All contracts
        </Link>
        {hasPermission(me, "clients.business_metrics") && (
          <Link to={businessPath(clientId)} className="text-sm font-medium text-primary hover:underline">Business numbers</Link>
        )}
        {canManage && contracts.currentData && !openEnded && (
          <div className="ms-auto"><NewContractDialog clientId={clientId} clientName={name} /></div>
        )}
      </div>
      {contracts.error ? (
        <QueryError title="Could not load this client's contracts" error={contracts.error} retry={contracts.refetch} />
      ) : !contracts.currentData ? (
        <Spinner />
      ) : !rows.length ? (
        <EmptyState icon={Handshake} title="No contract yet"
          description={canManage ? "Record the client's signed contract with New contract." : "A contract appears here once someone with finance.manage records it."} />
      ) : (
        rows.map((contract) => <ContractCard key={contract.id} contract={contract} canManage={canManage} today={today} />)
      )}
    </div>
  );
}
