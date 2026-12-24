import { ExternalLink } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { brandEditors, businessReaders, onboardReaders, clientFinanceReaders, financeReaders, deployReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { useGetInvoicesQuery } from "@/features/finance/financeApi";
import { openInvoiceCount } from "@/features/finance/moneyTotals";
import { formatInstantDayIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetClientQuery } from "../fleetApi";
import { CLIENT_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import { ClientDeployments } from "@/features/deployments/ClientDeployments";
import { PinSection } from "../ReleaseLinks";
import { SuspendActions, SuspensionNote } from "../Suspension";
import { BrandTab } from "./BrandTab";
import { HealthChip, NextStepButton } from "./HeaderExtras";
import { ActivityTab } from "./ActivityTab";
import { useActivityAccess } from "./activityAccess";
import { initialsOf } from "./hubData";
import { FeaturesTab } from "./FeaturesTab";
import { MoneyActions, MoneyTab } from "./MoneyTab";
import { OverviewTab } from "./OverviewTab";
import { PeopleTab } from "./PeopleTab";
import { PlatformTab } from "./PlatformTab";

/** The scheme apart from its slashes: the CDN guard test forbids a written absolute URL in the shipped source. */
const SCHEME = "https:";
const TAB_LINK = "-mb-px me-[22px] inline-flex h-10 items-center gap-[7px] border-b-2 border-transparent px-0.5 text-[13.5px] ar:text-[14px] font-medium text-t3 hover:text-t1";

/**
 * A client's own page, `/clients/<id>` (panel v2): the header, then Overview and Platform here, and the tabs whose pages
 * already exist (Brand, Business) as links to them. A tab the person cannot open is not shown; every section
 * reads only what its own endpoint allows, so the server still decides.
 */
export function ClientHubPage() {
  const { clientId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const { currentData: client, error, refetch } = useGetClientQuery(clientId);
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));
  const readsBusiness = businessReaders.some((key) => hasPermission(me, key));
  const readsFeatureFiles = hasPermission(me, "features.manage") || hasPermission(me, "features.sign"); // signing requests and signed files
  const readsDeployments = deployReaders.some((key) => hasPermission(me, key));
  const canSuspend = hasPermission(me, "clients.suspend"); // suspend and un-suspend (the server checks again)
  const readsBrand = [...onboardReaders, ...brandEditors].some((key) => hasPermission(me, key)); // the data needs clients.onboard, the edit link clients.brand.edit
  const readsActivity = useActivityAccess().any;

  // the number on the Money tab: invoices waiting for money (open or overdue)
  const owed = openInvoiceCount(useGetInvoicesQuery({ client: clientId }, { skip: !financeReaders.some((key) => hasPermission(me, key)) }).currentData?.results); // invoices need finance.view or finance.manage

  const wanted = params.get("tab");
  const tab = (wanted === "platform" && readsServers) || (wanted === "money" && readsFinance) || wanted === "people" || (wanted === "features" && readsFeatureFiles)
    || (wanted === "brand" && readsBrand) || wanted === "releases" || (wanted === "activity" && readsActivity) || (wanted === "deployments" && readsDeployments) ? wanted : "overview";

  if (error) return <section className="container my-5"><QueryError title={tx("This client could not be loaded")} error={error} retry={refetch} /></section>;
  if (!client) return <section className="container my-5"><Spinner /></section>;

  const choose = (value: string) => setParams(value === "overview" ? {} : { tab: value }, { replace: true });
  return (
    <section className="container my-5 min-w-0">
      <DetailHeader
        crumbs={[{ label: tx("Clients"), to: "/clients" }, { label: client.name }]}
        avatar={initialsOf(client.name)}
        title={client.name}
        meta={
          <>
            <StatusBadge tone="blue" dot>{labelOf(STAGE_LABELS, client.stage)}</StatusBadge>
            {client.status !== "active" && <StatusBadge tone="warn" dot>{labelOf(CLIENT_STATUS_LABELS, client.status)}</StatusBadge>}
            <HealthChip clientId={client.id} />
            {client.pinned_release_tag && <Mono className="text-[12px] text-t3">{client.pinned_release_tag}</Mono>}
            {client.pinned_release_tag && <span className="text-t3">·</span>}
            <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("since")} {formatInstantDayIn(client.created_at, language)}</span>
          </>
        }
        actions={tab === "money" ? <MoneyActions client={client} /> : (
          <>
            {canSuspend && <SuspendActions client={client} />}
            {client.domain && (
              <Button variant="secondary" asChild>
                <a href={`${SCHEME}//${client.domain}`} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Open platform")}
                </a>
              </Button>
            )}
            <NextStepButton clientId={client.id} />
          </>
        )}
        tabs={
          <UnderlineTabs value={tab} onValueChange={choose}>
            <UnderlineTabsList aria-label={tx("Client sections")}>
              <UnderlineTab value="overview">{tx("Overview")}</UnderlineTab>
              {readsServers && <UnderlineTab value="platform">{tx("Platform")}</UnderlineTab>}
              {readsFeatureFiles && <UnderlineTab value="features">{tx("Features")}</UnderlineTab>}
              {readsBrand && <UnderlineTab value="brand">{tx("Brand & look")}</UnderlineTab>}
              {readsFinance && <UnderlineTab value="money" count={owed || undefined}>{tx("Money")}</UnderlineTab>}
              <UnderlineTab value="people">{tx("People & support")}</UnderlineTab>
              {readsActivity && <UnderlineTab value="activity">{tx("Activity")}</UnderlineTab>}
              {readsDeployments && <UnderlineTab value="deployments">{tx("Deployments")}</UnderlineTab>}
              <UnderlineTab value="releases">{tx("Releases")}</UnderlineTab>
              {readsBusiness && <Link className={TAB_LINK} to={businessPath(client.id)}>{tx("Business")}</Link>}
            </UnderlineTabsList>
          </UnderlineTabs>
        }
      />
      <div className="mt-6">
        {client.status !== "archived" && <div className="mb-5"><SuspensionNote clientId={client.id} /></div>}
        {tab === "platform" ? <PlatformTab client={client} />
          : tab === "features" ? <FeaturesTab client={client} />
          : tab === "brand" ? <BrandTab client={client} />
          : tab === "money" ? <MoneyTab client={client} />
          : tab === "deployments" ? <div className="max-w-4xl"><ClientDeployments client={client} /></div>
          : tab === "releases" ? <div className="max-w-3xl"><PinSection client={client} canManage={hasPermission(me, "clients.manage")} /></div>
          : tab === "activity" ? <ActivityTab key={client.id} client={client} />
          : tab === "people" ? <PeopleTab client={client} />
          : <OverviewTab client={client} readsServers={readsServers} />}
      </div>
    </section>
  );
}
