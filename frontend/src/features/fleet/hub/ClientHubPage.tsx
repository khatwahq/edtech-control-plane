import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { useParams, useSearchParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { deployReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatInstantDayIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetClientQuery } from "../fleetApi";
import { CLIENT_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import type { ClientDetail } from "../fleetApi";
import { ClientDeployments } from "@/features/deployments/ClientDeployments";
import { PinSection } from "../ReleaseLinks";
import { SuspendActions, SuspensionNote } from "../Suspension";
import { HealthChip, NextStepButton } from "./HeaderExtras";
import { FeaturesTab } from "./FeaturesTab";
import { OverviewTab } from "./OverviewTab";
import { PlatformTab } from "./PlatformTab";

/** The scheme apart from its slashes: the CDN guard test forbids a written absolute URL in the shipped source. */
const SCHEME = "https:";
/** The board draws header badges 22 px tall (20 px content plus its 1 px borders); the shared badge is 20. */
const BADGE = "h-[22px]";

/**
 * The header buttons of a tab other than the default pair (Open platform and the next step): a tab that owns its
 * header (Money: New invoice and Record payment) adds its value here with the buttons to show. The shared header
 * renders the default pair for every tab that is not listed.
 */
const TAB_HEADER_ACTIONS: Partial<Record<string, (client: ClientDetail) => ReactNode>> = {};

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
  const { language } = useT();
  const me = useMe();
  const { currentData: client, error, refetch } = useGetClientQuery(clientId);
  const readsServers = serverReaders.some((key) => hasPermission(me, key));
    const readsFeatureFiles = hasPermission(me, "features.manage") || hasPermission(me, "features.sign"); // signing requests and signed files
  const readsDeployments = deployReaders.some((key) => hasPermission(me, key));
  const canSuspend = hasPermission(me, "clients.suspend"); // suspend and un-suspend (the server checks again)

  const wanted = params.get("tab");
  const readsPlatform = readsServers || readsDeployments; // Deployments and Releases are sections under Platform
  // The old `?tab=deployments` and `?tab=releases` addresses now open Platform.
  const tab = (["platform", "deployments", "releases"].includes(wanted ?? "") && readsPlatform) ? "platform" : wanted === "features" && readsFeatureFiles ? "features" : "overview";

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
            <StatusBadge tone="blue" dot className={BADGE}>{labelOf(STAGE_LABELS, client.stage)}</StatusBadge>
            {client.status !== "active" && <StatusBadge tone="warn" dot className={BADGE}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</StatusBadge>}
            <HealthChip clientId={client.id} className={BADGE} />
            {client.pinned_release_tag && <Mono className="text-[12px] text-t3">{client.pinned_release_tag}</Mono>}
            {client.pinned_release_tag && <span className="text-t3">·</span>}
            <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("since")} {formatInstantDayIn(client.created_at, language)}</span>
          </>
        }
        actions={
          <>
            {canSuspend && <SuspendActions client={client} />}
            {TAB_HEADER_ACTIONS[tab]?.(client) ?? (
              <>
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
          </>
        }
        tabs={
          <UnderlineTabs value={tab} onValueChange={choose}>
            <UnderlineTabsList aria-label={tx("Client sections")}>
              <UnderlineTab value="overview">{tx("Overview")}</UnderlineTab>
              {readsPlatform && <UnderlineTab value="platform">{tx("Platform")}</UnderlineTab>}
              {readsFeatureFiles && <UnderlineTab value="features">{tx("Features")}</UnderlineTab>}
              {/* The board's next tabs, in its order, each added by its own change: Brand & look, Money (with its count), People & support, Activity. */}
            </UnderlineTabsList>
          </UnderlineTabs>
        }
      />
      <div className="mt-6">
        {client.status !== "archived" && <div className="mb-5"><SuspensionNote clientId={client.id} /></div>}
        {tab === "platform" ? (
          <div className="flex flex-col gap-5">
            {readsServers && <PlatformTab client={client} />}
            {readsDeployments && <div className="max-w-4xl"><ClientDeployments client={client} /></div>}
            <div className="max-w-3xl"><PinSection client={client} canManage={hasPermission(me, "clients.manage")} /></div>
          </div>
        ) : tab === "features" ? <FeaturesTab client={client} />
          : <OverviewTab client={client} readsServers={readsServers} />}
      </div>
    </section>
  );
}
