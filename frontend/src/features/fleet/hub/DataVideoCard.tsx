import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetServerStatusQuery } from "@/features/status/statusApi";
import { VIDEO_VIEW, connectedAt, useGetVideoLibraryQuery } from "@/features/video/videoApi";
import { useT } from "@/i18n";
import { formatClock, formatInstantDayShortIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Card, NotAvailable } from "./parts";

/** The board's rows are 130 px wide in this card (the Domain card's are 120). */
const LABEL = "w-[130px] flex-none text-[12.5px] text-t3";

/** What the board draws but nothing backs yet: a dash with a short "Soon" tooltip. */
function Soon() {
  const tx = useBoardText();
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={tx("Soon")}><span tabIndex={0} className="inline-flex items-center gap-2 text-[12.5px] text-t3"><span>—</span><span className="text-[11.5px]">{tx("Soon")}</span></span></Tooltip>
    </TooltipProvider>
  );
}

/** The newest nightly backup of the settings the server's agent reported: Saved with its day and time, Failed, or a dash. */
function RecoveryCopy({ serverId }: { serverId: string | undefined }) {
  const tx = useBoardText();
  const { language } = useT();
  const status = useGetServerStatusQuery(serverId ?? "", { skip: !serverId });
  if (!serverId) return <Soon />;
  if (status.isError) return <QueryError compact title={tx("Could not load")} error={status.error} retry={status.refetch} />;
  if (!status.currentData) return <span className="text-[12.5px] text-t3">…</span>;
  const run = [...(status.currentData.backups ?? [])].filter((row) => row.kind === "nightly").sort((a, b) => b.stamp.localeCompare(a.stamp))[0];
  if (!run) return <Soon />;
  return (
    <span className="inline-flex items-center gap-2.5">
      <StatusBadge tone={run.ok ? "ok" : "bad"} dot>{run.ok ? tx("Saved ✓") : tx("Failed")}</StatusBadge>
      <span className="font-mono text-[12.5px] text-t2 [font-variant-numeric:tabular-nums]">{`${formatInstantDayShortIn(run.stamp, language)} · ${formatClock(run.stamp)}`}</span>
    </span>
  );
}

/**
 * Where the client's videos are set up to be kept, from the same answer as the video library card below it. While the
 * switch is off (404) or there is no library, it is the client's own server. A connected library is not yet said to hold
 * the videos: the platform uses it only once the feature is switched on there.
 */
function VideoStorage({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const reads = hasPermission(useMe(), VIDEO_VIEW);
  const library = useGetVideoLibraryQuery(clientId, { skip: !reads });
  if (!reads) return <NotAvailable>{tx("Not available for your role")}</NotAvailable>;
  const off = (library.error as { status?: number } | undefined)?.status === 404;
  if (library.isError && !off) return <QueryError compact title={tx("Could not load")} error={library.error} retry={library.refetch} />;
  if (!off && !library.currentData) return <span className="text-[12.5px] text-t3">…</span>;
  const data = off ? undefined : library.currentData;
  const [tone, state, note] = !data?.library_id ? ["neutral", "On the server", "Videos stay on the client's own server. Simpler, but it uses that server's disk and bandwidth."] as const
    : connectedAt(data) === null ? ["warn", "VStream library linked, its setup is not finished", "The steps left are in the video library card below."] as const
      : ["blue", "VStream library set up", "Videos go there once VStream video is switched on in Features."] as const;
  return (
    <div className="flex min-w-0 flex-col items-start gap-1.5">
      <StatusBadge tone={tone} dot>{tx(state)}</StatusBadge>
      <span className="text-[12px] leading-[1.6] text-t3">{tx(note)}</span>
    </div>
  );
}

/**
 * The board's "Data and video" card. Recovery copy is the server's own nightly backup report (the first server in
 * service). The board draws video storage as a choice; it is a state here, since nothing on this card changes it.
 */
export function DataVideoCard({ clientId, serverId }: { clientId: string; serverId: string | undefined }) {
  const tx = useBoardText();
  return (
    <Card title={tx("Data and video")}>
      <div className="flex min-h-[44px] flex-wrap items-center gap-x-3 gap-y-1.5"><span className={LABEL}>{tx("Recovery copy")}</span><RecoveryCopy serverId={serverId} /></div>
      <div className="flex flex-col items-start gap-x-3 gap-y-2 border-t border-line pt-3.5 sm:flex-row">
        <span className={`${LABEL} pt-1`}>{tx("Video storage")}</span>
        <VideoStorage clientId={clientId} />
      </div>
    </Card>
  );
}
