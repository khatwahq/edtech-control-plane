import { ArrowLeft, Handshake } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";

import { DETAIL_TAB, DETAIL_TAB_LIST } from "@/components/crm/DetailTabs";
import { PageHeader } from "@/components/crm/PageHeader";
import { clientReaders, deployReaders, financeReaders, paymentReaders, releaseReaders, serverReaders } from "@/components/layout/navigation";
import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { clientPagePath } from "@/features/fleet/clientPath";
import { useGetClientQuery } from "@/features/fleet/fleetApi";
import { useT } from "@/i18n";
import { cairoToday } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { NewContractDialog, NewVersionDialog } from "./ContractDialogs";
import { type ContractState, STATE_TEXT, contractState, firstStart, versionOn } from "./contracts";
import { type Contract, type FinanceTab, type VisibleTerms, useGetClientPaymentsQuery, useGetContractsQuery, useGetInvoicesQuery } from "./financeApi";
import { MODEL_TEXT, termsLine } from "./format";
import { InvoicesTab } from "./Invoices";
import { PaymentsTab } from "./Payments";
import { PlanTab } from "./Plan";
import { ReleasesTab, ServersTab } from "./ServerTabs";
import { TermsSummary } from "./Terms";
import { useFinanceText } from "./text";
import { TransactionsTab } from "./Transactions";

/** Terms with every number the API sent; a number it left out reads as not set (only shown when not hidden). */
function fullTerms(terms: VisibleTerms | null) {
  if (!terms) return null;
  return { ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null, tiers: terms.tiers ?? null, per_order_minor: terms.per_order_minor ?? null };
}

const STATE_BADGE: Record<ContractState, "success" | "secondary" | "orange"> = { in_force: "success", upcoming: "orange", ended: "secondary" };

function ContractCard({ contract, canManage, today }: { contract: Contract; canManage: boolean; today: string }) {
  const text = useFinanceText();
  const { tx, money } = text;
  const state = contractState(contract, today);
  const hidden = contract.commission === "hidden";
  const current = versionOn(contract, today);
  const headingId = `contract-${contract.id}`;
  return (
    <section aria-labelledby={headingId} className="border border-border p-5 rounded-lg w-full shadow-md bg-white space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id={headingId} className="text-2xl font-medium">{tx("Contract {number}", { number: contract.number })}</h2>
        <Badge variant={STATE_BADGE[state]}>{tx(STATE_TEXT[state])}</Badge>
        <span className="text-sm text-gray-600">
          <Day value={firstStart(contract)} /> – {contract.ends_on ? <Day value={contract.ends_on} /> : tx("open-ended")}
        </span>
        {canManage && !contract.ends_on && <div className="ms-auto"><NewVersionDialog contract={contract} /></div>}
      </div>
      {contract.ends_on && (
        <p role="note" className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm">
          {tx("Ended on")} <Day value={contract.ends_on} />{contract.end_reason ? `: ${contract.end_reason}` : "."}
        </p>
      )}
      <div className="overflow-x-auto">
        <Table aria-label={tx("Versions of contract {number}", { number: contract.number })}>
          <TableHeader>
            <TableRow>
              <TableHead>{tx("Version")}</TableHead><TableHead>{tx("From")}</TableHead><TableHead>{tx("Until")}</TableHead><TableHead>{tx("Plan")}</TableHead>
              <TableHead>{tx("Base fee")}</TableHead><TableHead>{tx("Commission")}</TableHead><TableHead>{tx("Signed on")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {[...contract.versions].reverse().map((version) => (
              <TableRow key={version.id} aria-current={version.id === current?.id && state === "in_force" ? "true" : undefined}>
                <TableCell className="whitespace-nowrap">
                  {`v${version.version}`}
                  {version.id === current?.id && state === "in_force" && <Badge variant="silver" className="ms-2">{tx("In force")}</Badge>}
                </TableCell>
                <TableCell className="whitespace-nowrap"><Day value={version.starts_on} /></TableCell>
                <TableCell className="whitespace-nowrap">{version.ends_on ? <Day value={version.ends_on} /> : tx("open-ended")}</TableCell>
                <TableCell>{version.plan}</TableCell>
                <TableCell className="whitespace-nowrap tabular-nums">{version.base_fee_minor === null ? tx("None") : money(version.base_fee_minor, version.currency)}</TableCell>
                <TableCell>
                  {hidden && version.commission_terms
                    ? `${tx(MODEL_TEXT[version.commission_terms.model] ?? version.commission_terms.model)} · ${tx("commission: hidden")}`
                    : termsLine(fullTerms(version.commission_terms), version.commission_terms?.currency ?? version.currency, text)}
                  {version.commission_terms && !version.commission_terms.has_rate && (
                    <Badge variant="orange" className="ms-2">{tx("No commission line")}</Badge>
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
          <h3 className="mb-1 text-base font-medium">{tx("Commission terms of v{version}", { version: current.version })}</h3>
          {current.commission_terms && hidden ? (
            <p className="text-sm">
              {tx(MODEL_TEXT[current.commission_terms.model] ?? current.commission_terms.model)}
              <span className="text-muted-foreground"> · {tx("commission: hidden (its rates and amounts need clients.business_metrics)")}</span>
            </p>
          ) : current.commission_terms ? (
            <>
              <TermsSummary terms={fullTerms(current.commission_terms)!} currency={current.commission_terms.currency} />
              {!current.commission_terms.has_rate && (
                <p className="mt-2 text-sm text-muted-foreground">
                  {tx("A number this model needs is not set, so this version gives no commission line. Record a new version with it.")}
                </p>
              )}
            </>
          ) : <p className="text-sm text-muted-foreground">{tx("None: this version gives no commission line.")}</p>}
        </div>
      )}
    </section>
  );
}

/** The Contract tab: each contract with its versions and the terms in force (what PR F5b's page showed). */
function ContractTab({ clientId, name, canManage }: { clientId: string; name?: string; canManage: boolean }) {
  const { tx } = useFinanceText();
  const contracts = useGetContractsQuery({ client: clientId });
  const rows = sortedContracts(contracts.currentData?.results);
  const today = cairoToday();
  // a new contract starts after every earlier one has ended (the server checks the days): offered once each has an end
  const openEnded = rows.some((contract) => !contract.ends_on);
  if (contracts.error) return <QueryError title={tx("Could not load this client's contracts")} error={contracts.error} retry={contracts.refetch} />;
  if (!contracts.currentData) return <Spinner />;
  return (
    <div className="space-y-4">
      {canManage && !openEnded && <div className="flex justify-end"><NewContractDialog clientId={clientId} clientName={name} /></div>}
      {!rows.length ? (
        <EmptyState icon={Handshake} title={tx("No contract yet")}
          description={canManage ? tx("Record the client's signed contract with New contract.") : tx("A contract appears here once someone with finance.manage records it.")} />
      ) : (
        rows.map((contract) => <ContractCard key={contract.id} contract={contract} canManage={canManage} today={today} />)
      )}
    </div>
  );
}

function sortedContracts(rows: Contract[] | undefined): Contract[] {
  return [...(rows ?? [])].sort((a, b) => (firstStart(b) ?? "").localeCompare(firstStart(a) ?? ""));
}

// design/finance.md §8's order; Plan, Servers, Releases and Transactions are read only (PR F7b)
const TABS: { value: FinanceTab; label: string }[] = [
  { value: "contract", label: "Contract" },
  { value: "plan", label: "Plan" },
  { value: "servers", label: "Servers" },
  { value: "releases", label: "Releases" },
  { value: "transactions", label: "Transactions" },
  { value: "invoices", label: "Invoices" },
  { value: "payments", label: "Payments" },
];

/**
 * A client's finance page (Finance > Contracts > the client, or Finance on the client's sheet), laid out as the Deal
 * CRM's lead profile: the header, then the Contract, Plan, Servers, Releases, Transactions, Invoices and Payments tabs
 * (PR F7a; the read-only Plan, Servers, Releases and Transactions with F7b). The tab is in the address (`?tab=`), never
 * in browser storage. Each tab is shown only to a reader of its API: Contract, Plan and Invoices to finance.view or
 * finance.manage, Payments to finance.view or finance.record_payment, Transactions to either, Servers to the servers'
 * readers, Releases to them, to a release reader (releases.view alone, §8) or to a deployments reader who reads
 * clients too (decision 21: the finance page grants nothing there). A page of its own rather than a tab of the client
 * sheet: the sheet is the client readers',
 * and a finance role needs no client permission (design/finance.md §7.1). Its business numbers link shows only with
 * clients.business_metrics, as the sheet's does. The route stays `/finance/contracts/:clientId`, so every earlier link
 * still lands here, on the Contract tab.
 */
export function ClientFinancePage() {
  const { tx } = useFinanceText();
  const { dir } = useT();
  const { clientId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const me = useMe();
  const canManage = hasPermission(me, "finance.manage");
  const canRecord = hasPermission(me, "finance.record_payment");
  const readsFinance = financeReaders.some((key) => hasPermission(me, key));
  const readsPayments = paymentReaders.some((key) => hasPermission(me, key));
  const readsClient = clientReaders.some((key) => hasPermission(me, key));
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
  const readsReleases = releaseReaders.some((key) => hasPermission(me, key));
  const readsDeployments = readsClient && deployReaders.some((key) => hasPermission(me, key));
  const reads: Record<FinanceTab, boolean> = {
    contract: readsFinance,
    plan: readsFinance,
    servers: readsServers,
    releases: readsServers || readsReleases || readsDeployments,
    transactions: readsFinance || readsPayments,
    invoices: readsFinance,
    payments: readsPayments,
  };
  const tabs = TABS.filter((tab) => reads[tab.value]);
  const wanted = params.get("tab");
  const tab = tabs.find((candidate) => candidate.value === wanted)?.value ?? tabs[0]?.value ?? "contract";

  // the client's name, from whichever of its finance rows this person reads, else from the client list
  const contracts = useGetContractsQuery({ client: clientId }, { skip: !readsFinance });
  const invoices = useGetInvoicesQuery({ client: clientId }, { skip: !readsFinance });
  const payments = useGetClientPaymentsQuery(clientId, { skip: !readsPayments });
  const named = sortedContracts(contracts.currentData?.results)[0]?.client.name
    ?? invoices.currentData?.results[0]?.client.name ?? payments.currentData?.results[0]?.client.name;
  const done = (query: { currentData?: unknown; error?: unknown }) => Boolean(query.currentData ?? query.error);
  const settled = (!readsFinance || (done(contracts) && done(invoices))) && (!readsPayments || done(payments));
  const client = useGetClientQuery(clientId, { skip: !readsClient || !settled || Boolean(named) });
  const name = named ?? client.currentData?.name;
  // the currency a new payment starts with: the contract's in force, else the newest invoice's (never a rate)
  const newest = sortedContracts(contracts.currentData?.results)[0];
  const currency = (newest && versionOn(newest, cairoToday())?.currency) ?? invoices.currentData?.results[0]?.currency ?? "";

  // another tab starts clean: an open invoice belongs to the Invoices tab
  const choose = (value: string) => setParams(value === "contract" ? {} : { tab: value });

  return (
    <section className="container min-w-0 space-y-5">
      <Link to="/finance/contracts" className="inline-flex items-center gap-1 text-sm font-medium text-primary-text hover:underline">
        <ArrowLeft aria-hidden="true" className="h-4 w-4 rtl:rotate-180" />{tx("All contracts")}
      </Link>
      <PageHeader title={name ? tx("{client}: finance", { client: name }) : tx("Client finance")} />
      <div className="flex flex-wrap items-center gap-4">
        {readsClient && (
          <Link to={clientPagePath(clientId)} className="text-sm font-medium text-primary-text hover:underline">{tx("Client page")}</Link>
        )}
        {hasPermission(me, "clients.business_metrics") && (
          <Link to={businessPath(clientId)} className="text-sm font-medium text-primary-text hover:underline">{tx("Business numbers")}</Link>
        )}
      </div>
      <Tabs dir={dir} value={tab} onValueChange={choose}>
        {/* seven tabs: on a phone they wrap onto a second line rather than run off the screen */}
        <TabsList aria-label={tx("Finance sections")} className={cn(DETAIL_TAB_LIST, "h-auto flex-wrap gap-x-5 gap-y-3 space-x-0")}>
          {tabs.map((item) => <TabsTrigger key={item.value} value={item.value} className={DETAIL_TAB}>{tx(item.label)}</TabsTrigger>)}
        </TabsList>
        {readsFinance && (
          <TabsContent value="contract" className="bg-white rounded-lg p-6">
            <ContractTab clientId={clientId} name={name} canManage={canManage} />
          </TabsContent>
        )}
        {reads.plan && (
          <TabsContent value="plan" className="bg-white rounded-lg p-6">
            <PlanTab clientId={clientId} />
          </TabsContent>
        )}
        {reads.servers && (
          <TabsContent value="servers" className="bg-white rounded-lg p-6">
            <ServersTab clientId={clientId} />
          </TabsContent>
        )}
        {reads.releases && (
          <TabsContent value="releases" className="bg-white rounded-lg p-6">
            <ReleasesTab clientId={clientId} readsServers={readsServers} readsRunning={readsServers || readsReleases} readsDeployments={readsDeployments} />
          </TabsContent>
        )}
        {reads.transactions && (
          <TabsContent value="transactions" className="bg-white rounded-lg p-6">
            <TransactionsTab clientId={clientId} readsInvoices={readsFinance} readsPayments={readsPayments} />
          </TabsContent>
        )}
        {readsFinance && (
          <TabsContent value="invoices" className="bg-white rounded-lg p-6">
            <InvoicesTab clientId={clientId} canManage={canManage} />
          </TabsContent>
        )}
        {readsPayments && (
          <TabsContent value="payments" className="bg-white rounded-lg p-6">
            <PaymentsTab clientId={clientId} canRecord={canRecord} currency={currency} />
          </TabsContent>
        )}
      </Tabs>
    </section>
  );
}
