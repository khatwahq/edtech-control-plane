import { useState } from "react";

import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useGetServerStatusQuery } from "@/features/status/statusApi";
import { useT } from "@/i18n";
import { formatClock, formatInstantDayShortIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Card } from "./parts";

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
 * The board's "Data and video" card. Recovery copy is the server's own nightly backup report (the first server in
 * service). Video storage has one real answer today, the client's own server: VStream is shown locked, «Soon», and
 * nothing here changes where videos are kept.
 */
export function DataVideoCard({ serverId }: { serverId: string | undefined }) {
  const tx = useBoardText();
  const [where, setWhere] = useState("server");
  const word = (name: string, text: string) => (
    <div className="flex items-start gap-2 text-[12px] leading-[1.6] text-t3">
      <span className="whitespace-nowrap font-medium text-t2">{name}</span><span>{text}</span>
    </div>
  );
  return (
    <Card title={tx("Data and video")}>
      <div className="flex min-h-[44px] flex-wrap items-center gap-x-3 gap-y-1.5"><span className={LABEL}>{tx("Recovery copy")}</span><RecoveryCopy serverId={serverId} /></div>
      <div className="flex flex-col items-start gap-x-3 gap-y-2 border-t border-line pt-3.5 sm:flex-row">
        <span className={`${LABEL} pt-1`}>{tx("Video storage")}</span>
        <div className="flex min-w-0 flex-col gap-2.5">
          <div className="flex">
            <SegmentedControl size="sm" label={tx("Video storage")} value={where} onValueChange={setWhere} options={[
              { value: "vstream", label: tx("VStream"), locked: true, lockedReason: tx("Soon") },
              { value: "server", label: tx("On the server") },
            ]} />
          </div>
          <div className="flex flex-col gap-1">
            {word(tx("VStream"), tx("Videos are stored and streamed by Khatwa's video service. Light on the client server."))}
            {word(tx("On the server"), tx("Videos stay on the client's own server. Simpler, but it uses that server's disk and bandwidth."))}
          </div>
        </div>
      </div>
    </Card>
  );
}
