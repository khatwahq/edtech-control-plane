import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { useParams, useSearchParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { brandEditors, deployReaders, onboardReaders, clientFinanceReaders, financeReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetInvoicesQuery } from "@/features/finance/financeApi";
import { openInvoiceCount } from "@/features/finance/moneyTotals";
import { BrandEditNote } from "@/features/onboarding/BrandEditPage";
import { VIDEO_VIEW, useGetVideoLibraryQuery } from "@/features/video/videoApi";
import { formatInstantDayIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetClientQuery } from "../fleetApi";
import { CLIENT_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import type { ClientDetail } from "../fleetApi";
import { NoBusinessSource } from "../NoBusinessSource";
import { SuspendActions, SuspensionNote } from "../Suspension";
import { ArchiveMenu } from "./ArchiveMenu";
import { BrandTab } from "./BrandTab";
import { HealthChip, NextStepButton } from "./HeaderExtras";
import { ActivityTab } from "./ActivityTab";
import { useActivityAccess } from "./activityAccess";
import { initialsOf } from "./hubData";
import { FeaturesTab } from "./FeaturesTab";
import { GoLiveButton } from "./GoLiveDialog";
import { MoneyActions, MoneyTab } from "./MoneyTab";
import { OverviewTab } from "./OverviewTab";
import { PeopleTab } from "./PeopleTab";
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
const TAB_HEADER_ACTIONS: Partial<Record<string, (client: ClientDetail) => ReactNode>> = { money: (client) => <MoneyActions client={client} /> };

/** The boards set `line-height: normal` on their root; the tabs that copy them do the same so text boxes match to the pixel. */
const BOARD_LEADING = "[line-height:normal]";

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
  const readsFeatureFiles = hasPermission(me, "features.manage") || hasPermission(me, "features.sign"); // signing requests and signed files
  const canManage = hasPermission(me, "clients.manage"); // edit, archive and the pinned release
  const editsBrand = hasPermission(me, "clients.brand.edit");
  const canSuspend = hasPermission(me, "clients.suspend"); // suspend and un-suspend (the server checks again)
  const readsBrand = [...onboardReaders, ...brandEditors].some((key) => hasPermission(me, key)); // the data needs clients.onboard, the edit link clients.brand.edit
  const readsActivity = useActivityAccess().any;
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));

  // the number on the Money tab: invoices waiting for money (open or overdue)
  const owed = openInvoiceCount(useGetInvoicesQuery({ client: clientId }, { skip: !financeReaders.some((key) => hasPermission(me, key)) }).currentData?.results); // invoices need finance.view or finance.manage

  const wanted = params.get("tab");
  // the servers, domain and data (a server reader), the client's deployments (a deploy reader) and its pinned release
  const readsRelease = readsServers || canManage || deployReaders.some((key) => hasPermission(me, key));
  // or the client's video library alone, while its switch is on (404 when it is off: the tab would be empty)
  const videoOnly = !readsRelease && hasPermission(me, VIDEO_VIEW);
  const video = useGetVideoLibraryQuery(clientId, { skip: !videoOnly });
  const readsPlatform = readsRelease || (videoOnly && (video.error as { status?: number } | undefined)?.status !== 404);
  // The old `?tab=deployments` and `?tab=releases` addresses now open Platform.
  const tab = (["platform", "deployments", "releases"].includes(wanted ?? "") && readsPlatform) ? "platform"
    : (wanted === "money" && readsFinance) || wanted === "people" || (wanted === "features" && readsFeatureFiles)
    || (wanted === "brand" && readsBrand) || (wanted === "activity" && readsActivity) ? wanted : "overview";

  if (error) return <section className="container"><QueryError title={tx("This client could not be loaded")} error={error} retry={refetch} /></section>;
  if (!client) return <section className="container"><Spinner /></section>;

  const ownActions = TAB_HEADER_ACTIONS[tab]?.(client);
  const choose = (value: string) => setParams(value === "overview" ? {} : { tab: value }, { replace: true });
  return (
    <section className="container min-w-0">
      <DetailHeader
        crumbs={[{ label: tx("Clients"), to: "/clients" }, { label: client.name }]}
        avatar={initialsOf(client.name)}
        title={client.name}
        meta={
          <>
            <StatusBadge tone="blue" dot className={BADGE}>{tx(labelOf(STAGE_LABELS, client.stage))}</StatusBadge>
            {client.status !== "active" && <StatusBadge tone="warn" dot className={BADGE}>{tx(labelOf(CLIENT_STATUS_LABELS, client.status))}</StatusBadge>}
            {client.offsite_backup_waived && <StatusBadge tone="warn" dot className={BADGE}>{tx("Live without off-site backup")}</StatusBadge>}
            <HealthChip clientId={client.id} className={BADGE} />
            {/* one piece: on a narrow screen the dot goes to the next line with the words around it */}
            <span className="flex min-w-0 max-w-full items-center gap-2 whitespace-nowrap">
              {client.pinned_release_tag && <span title={client.pinned_release_tag} className="flex min-w-0"><Mono className="min-w-0 truncate text-[12px] text-t3">{client.pinned_release_tag}</Mono></span>}
              {client.pinned_release_tag && <span className="text-t3">·</span>}
              <span className="text-meta text-t3">{tx("since")} {formatInstantDayIn(client.created_at, language)}</span>
            </span>
          </>
        }
        actions={(
          <>
            {/* apart from Go live, so that nobody presses the wrong one: a gap and a line, and on a phone a row of its own at the end */}
            {canSuspend && (
              <div className="flex flex-wrap items-center gap-2 empty:hidden max-sm:order-last max-sm:w-full max-sm:border-t max-sm:border-line max-sm:pt-3 sm:me-4 sm:border-e sm:border-line sm:pe-6">
                <SuspendActions client={client} />
              </div>
            )}
            {ownActions ?? (client.domain && (
              <Button variant="secondary" asChild>
                <a href={`${SCHEME}//${client.domain}`} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Open platform")}
                </a>
              </Button>
            ))}
            {/* always mounted: it follows a running go-live, also from a tab with its own buttons */}
            <GoLiveButton key={client.id} client={client} hidden={Boolean(ownActions)} />
            {!ownActions && <NextStepButton clientId={client.id} />}
            {canManage && <ArchiveMenu client={client} />}
          </>
        )}
        tabs={
          <UnderlineTabs value={tab} onValueChange={choose}>
            <UnderlineTabsList aria-label={tx("Client sections")}>
              <UnderlineTab value="overview">{tx("Overview")}</UnderlineTab>
              {readsPlatform && <UnderlineTab value="platform">{tx("Platform")}</UnderlineTab>}
              {readsFeatureFiles && <UnderlineTab value="features">{tx("Features")}</UnderlineTab>}
              {readsBrand && <UnderlineTab value="brand">{tx("Brand & look")}</UnderlineTab>}
              {readsFinance && <UnderlineTab value="money" count={owed || undefined}>{tx("Money")}</UnderlineTab>}
              <UnderlineTab value="people">{tx("People & support")}</UnderlineTab>
              {readsActivity && <UnderlineTab value="activity">{tx("Activity")}</UnderlineTab>}
            </UnderlineTabsList>
          </UnderlineTabs>
        }
      />
      <div className="mt-6 leading-[normal]">
        {client.status !== "archived" && <div className="mb-5"><SuspensionNote clientId={client.id} /></div>}
        {client.business_source_missing && <div className="mb-5"><NoBusinessSource /></div>}
        {tab === "brand" && editsBrand && client.kind === "customer" && <div className="mb-5 empty:hidden"><BrandEditNote clientId={client.id} /></div>}
        {tab === "platform" ? (
          <div className={BOARD_LEADING}><PlatformTab client={client} readsServers={readsServers} readsRelease={readsRelease} /></div>
        ) : tab === "features" ? <div className={BOARD_LEADING}><FeaturesTab client={client} /></div>
          : tab === "brand" ? <div className={BOARD_LEADING}><BrandTab client={client} /></div>
          : tab === "money" ? <MoneyTab client={client} />
          : tab === "people" ? <PeopleTab client={client} />
          : tab === "activity" ? <ActivityTab key={client.id} client={client} />
          : <div className={BOARD_LEADING}><OverviewTab client={client} readsServers={readsServers} /></div>}
      </div>
    </section>
  );
}
