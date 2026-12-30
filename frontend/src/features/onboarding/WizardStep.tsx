import { CircleAlert, CircleCheck, CircleHelp, ExternalLink, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { clientFinanceReaders, clientReaders, deployReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientPagePath } from "@/features/fleet/clientPath";
import { type Server, useGetClientQuery, useGetServersQuery } from "@/features/fleet/fleetApi";
import { isOwner } from "@/features/fleet/hostRules";
import { ServerEditor } from "@/features/fleet/ServerForm";
import { VideoLibrarySteps } from "@/features/video/VideoLibraryCard";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type BrandDraft, BrandStep } from "./BrandStep";
import { DomainSetup } from "./DomainSetup";
import type { OnboardingCheck, OnboardingDetail } from "./onboardingApi";
import { ServerSetup } from "./ServerSetup";
import { Note } from "./setupParts";
import { checkWords } from "./wizardSteps";

const LOOK = {
  ok: { box: "bg-ok-tint", mark: "text-ok-text", Icon: CircleCheck }, warn: { box: "bg-warn-tint", mark: "text-warn-text", Icon: TriangleAlert },
  blocked: { box: "bg-warn-tint", mark: "text-warn-text", Icon: CircleAlert }, off: { box: "bg-soft", mark: "text-t3", Icon: CircleHelp },
} as const;

/** Where the step stands, from the panel's own records: a coloured line with one sentence. */
export function CheckNote({ check }: { check: OnboardingCheck | undefined }) {
  const tx = useBoardText();
  if (!check) return <Skeleton aria-hidden className="h-11 rounded-lg" />;
  const { box, mark, Icon } = LOOK[check.status];
  return (
    <p role="status" className={cn("m-0 flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] text-t1", box)}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("mt-[3px] size-4 flex-none", mark)} />{tx(checkWords(check.code, check.status, check.step))}
    </p>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="m-0 rounded-xl border border-line px-4">
      {rows.map(([label, value]) => (
        <div key={label} className="flex min-h-11 items-center gap-3 border-t border-line py-1.5 first:border-t-0">
          <dt className="w-[150px] flex-none text-[12.5px] text-t3 max-[640px]:w-[110px]">{label}</dt><dd className="m-0 min-w-0 text-[13.5px] font-medium text-t1">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Go({ to, children, primary }: { to: string; children: ReactNode; primary?: boolean }) {
  return <Button asChild variant={primary ? "default" : "secondary"}><Link to={to}><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:-scale-x-100" />{children}</Link></Button>;
}
const Actions = ({ children }: { children: ReactNode }) => <div className="flex flex-wrap items-center gap-2">{children}</div>;

const useReads = () => {
  const me = useMe();
  return (keys: string[]) => keys.some((key) => hasPermission(me, key));
};

function ClientFacts({ detail }: { detail: OnboardingDetail }) {
  const tx = useBoardText();
  const reads = useReads();
  const allowed = reads(clientReaders);
  const { currentData: client } = useGetClientQuery(detail.client.id, { skip: !allowed });
  const contact = client?.contacts[0];
  const none = <span className="font-normal text-t3">{tx("Not recorded yet")}</span>;
  return (
    <>
      <Rows rows={[
        [tx("Name"), <span key="n" dir="auto">{detail.client.name}</span>],
        [tx("Short name"), <Mono key="s" className="text-[13px]">{detail.client.slug}</Mono>],
        ...(allowed ? [
          [tx("Domain"), client?.domain ? <Mono key="d" className="whitespace-normal break-all text-[13px]">{client.domain}</Mono> : client ? none : "…"] as [string, ReactNode],
          [tx("Contact"), contact ? <span key="c" dir="auto">{contact.name}{client.contacts.length > 1 ? ` +${client.contacts.length - 1}` : ""}</span> : client ? none : "…"] as [string, ReactNode],
        ] : []),
      ]} />
      {allowed && <Actions><Go to={clientPagePath(detail.client.id)}>{tx("Open the client's page")}</Go><Go to={`${clientPagePath(detail.client.id)}?tab=people`}>{tx("People and contacts")}</Go></Actions>}
    </>
  );
}

function MoneyLink({ detail }: { detail: OnboardingDetail }) {
  const tx = useBoardText();
  const reads = useReads();
  return reads(clientFinanceReaders) ? <Actions><Go primary to={`${clientPagePath(detail.client.id)}?tab=money`}>{tx("Open the Money tab")}</Go></Actions> : null;
}

/** The client's servers, each with its address; `below` adds what this step does on one. */
function ServersOf({ detail, below, empty }: { detail: OnboardingDetail; below?: (server: Server) => ReactNode; empty?: ReactNode }) {
  const tx = useBoardText();
  const reads = useReads();
  const allowed = reads(serverReaders);
  const { currentData, isError } = useGetServersQuery({ search: "", status: "", provider: "", assigned: "", client: detail.client.id, archived: "", page: 1 }, { skip: !allowed });
  if (!allowed) return null;
  if (isError) return <p role="alert" className="m-0 text-[13px] text-bad">{tx("The servers could not be loaded.")}</p>;
  if (!currentData) return <Skeleton aria-hidden className="h-16 rounded-xl" />;
  const rows = currentData.results.filter((server) => server.status !== "decommissioned");
  if (!rows.length) return <>{empty}</>;
  return (
    <ul aria-label={tx("Servers")} className="m-0 flex list-none flex-col rounded-xl border border-line p-0">
      {rows.map((server) => (
        <li key={server.id} className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3 first:border-t-0">
          <span className="flex min-w-0 flex-col items-start gap-0.5">
            <Mono className="text-[13px] font-medium text-t1">{server.label}</Mono>
            {server.address ? <Mono className="text-[12px] text-t3">{server.address}</Mono> : <span className="text-[12px] text-warn-text">{tx("No address yet")}</span>}
          </span>
          <span className="ms-auto"><Go to={`/servers?server=${encodeURIComponent(server.id)}`}>{tx("Server details")}</Go></span>
          {below && <div className="flex w-full min-w-0 flex-col gap-4 pt-1 empty:hidden">{below(server)}</div>}
        </li>
      ))}
    </ul>
  );
}

function CreateServer({ detail }: { detail: OnboardingDetail }) {
  const tx = useBoardText();
  const canManage = hasPermission(useMe(), "servers.manage");
  const create = canManage ? <Actions><ServerEditor clientId={detail.client.id} clientName={detail.client.name} trigger={<Button type="button">{tx("Create server")}</Button>} /></Actions> : null;
  return <ServersOf detail={detail} empty={create} />;
}

function Prepare({ detail, part, onStep }: { detail: OnboardingDetail; part: "confirm" | "prepare"; onStep: (key: string) => void }) {
  const owner = isOwner(useMe());
  const tx = useBoardText();
  return (
    <>
      <ServersOf detail={detail} below={(server) => (owner && !server.archived_at && ["planned", "provisioned"].includes(server.status) ? <ServerSetup serverId={server.id} part={part} onOther={() => onStep(part === "confirm" ? "prepare" : "server_confirm")} /> : null)} />
      {!owner && <p className="m-0 text-[12.5px] text-t3">{tx("Only an Owner can do this step.")}</p>}
    </>
  );
}

/** The library's four steps, as the client's Platform tab has them; that tab opens only for someone who may see the servers. */
function VideoLibrary({ detail }: { detail: OnboardingDetail }) {
  const tx = useBoardText();
  const reads = useReads();
  const allowed = reads(clientReaders) && reads(["video.view"]);
  const { currentData: client, error, refetch } = useGetClientQuery(detail.client.id, { skip: !allowed });
  if (!allowed) return null;
  return (
    <>
      {client ? <VideoLibrarySteps client={client} /> : error ? <QueryError compact title={tx("Could not load")} error={error} retry={refetch} /> : <Skeleton aria-hidden className="h-16 rounded-xl" />}
      {reads(serverReaders) && <Actions><Go to={`${clientPagePath(detail.client.id)}?tab=platform`}>{tx("Open the video library")}</Go></Actions>}
    </>
  );
}

/** The list is one for every client, in Settings; only its keepers may open it (backend fleet/access_keys.py). */
function TeamAccess() {
  const tx = useBoardText();
  return hasPermission(useMe(), "servers.access.manage")
    ? <Actions><Go primary to="/server-access">{tx("Open Server access")}</Go></Actions>
    : <p className="m-0 text-[12.5px] text-t3">{tx("Only someone who may change that list opens it. Ask an Owner.")}</p>;
}

function Deploy({ detail }: { detail: OnboardingDetail }) {
  const tx = useBoardText();
  const reads = useReads();
  if (detail.steps.find((step) => step.key === "deploy")?.state === "done") {
    return (
      <Note tone="ok" title={tx("The client's platform is live.")}>
        <div className="flex flex-col items-start gap-2.5">
          <span>{tx(detail.steps_done === detail.steps_total ? "Every step is done. From here you follow the client on their own page." : "Some steps are still open. They stay in the list beside this one.")}</span>
          {reads(clientReaders) && <Go to={clientPagePath(detail.client.id)}>{tx("Open the client's page")}</Go>}
        </div>
      </Note>
    );
  }
  return reads(deployReaders) ? <Actions><Go primary to="/deployments">{tx("Open Deployments")}</Go></Actions> : null;
}

/** What a step lets the person do here. Whether it is done comes from the check above it, never from this page. */
export function StepBody({ step, detail, draft, onStep }: { step: string; detail: OnboardingDetail; draft: BrandDraft; onStep: (key: string) => void }) {
  switch (step) {
    case "client": return <ClientFacts detail={detail} />;
    case "contract": case "payment": return <MoneyLink detail={detail} />;
    case "server": return <CreateServer detail={detail} />;
    case "server_setup": return <ServersOf detail={detail} />;
    case "server_confirm": case "prepare": return <Prepare key={step} detail={detail} part={step === "prepare" ? "prepare" : "confirm"} onStep={onStep} />;
    case "domain": return <DomainSetup clientId={detail.client.id} />;
    case "video": return <VideoLibrary detail={detail} />;
    case "team_access": return <TeamAccess />;
    case "brand": return <BrandStep key={detail.id} detail={detail} draft={draft} />;
    case "deploy": return <Deploy detail={detail} />;
    default: return null;
  }
}
