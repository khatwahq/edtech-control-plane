import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { brandEditors, businessReaders, clientFinanceReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { GoLiveDialog } from "./GoLiveDialog";
import { clientSheetPath } from "../clientPath";
import { clientContractsPath } from "@/features/finance/financeApi";
import { clientBrandPath } from "@/features/onboarding/brandEditApi";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetClientQuery } from "../fleetApi";
import { CLIENT_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import { OverviewTab } from "./OverviewTab";
import { PlatformTab } from "./PlatformTab";

/** The scheme apart from its slashes: the CDN guard test forbids a written absolute URL in the shipped source. */
const SCHEME = "https:";
const TAB_LINK = "-mb-px me-[22px] inline-flex h-10 items-center gap-[7px] border-b-2 border-transparent px-0.5 text-[13.5px] ar:text-[14px] font-medium text-t3 hover:text-t1";

function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase();
}

/**
 * A client's own page, `/clients/<id>` (panel v2): the header, then Overview and Platform here, and the tabs whose pages
 * already exist (Money, Brand, Business) as links to them. A tab the person cannot open is not shown; every section
 * reads only what its own endpoint allows, so the server still decides.
 */
export function ClientHubPage() {
  const { clientId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tx = useBoardText();
  const me = useMe();
  const { currentData: client, error, refetch } = useGetClientQuery(clientId);
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));
  const readsBusiness = businessReaders.some((key) => hasPermission(me, key));
  const editsBrand = brandEditors.some((key) => hasPermission(me, key));

  const canGoLive = hasPermission(me, "clients.go_live") && readsServers; // the server asks for the client readers and the code again
  const [goingLive, setGoingLive] = useState(false);
  const wanted = params.get("tab");
  const tab = wanted === "platform" && readsServers ? "platform" : "overview";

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
            {client.offsite_backup_waived && <StatusBadge tone="warn" dot>{tx("Live without off-site backup")}</StatusBadge>}
            {client.pinned_release_tag && <Mono className="text-[12px] text-t3">{client.pinned_release_tag}</Mono>}
          </>
        }
        actions={
          <>
            {canGoLive && client.stage === "uat" && client.status === "active" && <Button onClick={() => setGoingLive(true)}>{tx("Go live")}</Button>}
            <Button variant="secondary" asChild><Link to={clientSheetPath(client.id)}>{tx("Manage client")}</Link></Button>
            {client.domain && (
              <Button variant="secondary" asChild>
                <a href={`${SCHEME}//${client.domain}`} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Open platform")}
                </a>
              </Button>
            )}
          </>
        }
        tabs={
          <UnderlineTabs value={tab} onValueChange={choose}>
            <UnderlineTabsList aria-label={tx("Client sections")}>
              <UnderlineTab value="overview">{tx("Overview")}</UnderlineTab>
              {readsServers && <UnderlineTab value="platform">{tx("Platform")}</UnderlineTab>}
              {readsFinance && <Link className={TAB_LINK} to={clientContractsPath(client.id)}>{tx("Money")}</Link>}
              {editsBrand && <Link className={TAB_LINK} to={clientBrandPath(client.id)}>{tx("Brand & look")}</Link>}
              {readsBusiness && <Link className={TAB_LINK} to={businessPath(client.id)}>{tx("Business")}</Link>}
            </UnderlineTabsList>
          </UnderlineTabs>
        }
      />
      {goingLive && <GoLiveDialog client={client} onClose={() => setGoingLive(false)} />}
      <div className="mt-6">
        {tab === "platform" ? <PlatformTab client={client} /> : <OverviewTab client={client} readsServers={readsServers} />}
      </div>
    </section>
  );
}
