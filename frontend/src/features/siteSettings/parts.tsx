import { Link } from "react-router";

import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { SiteJob, SiteServer } from "./siteSettingsApi";
import { FIELDS, SITE_TEXT, STILL_AT_IT, STOPPED_CHECKING, type SiteField, hintsOf, inOrder, isPastAlarm, isWorking, mayStillRun, reasonOf, siteOf, stillChecks } from "./siteSettingsRules";
import { useWhen } from "./text";

/** A value as students see it, or in words what stands in its place: never an empty space, never a built-in value as if it were typed here. */
export function SiteValue({ field, value, className }: { field: SiteField; value: string | null | undefined; className?: string }) {
  const fill = useFilledBoardText();
  if (value === undefined) return <span className="text-[13px] text-t3">{fill("Not known")}</span>;
  if (value === "" || (value === null && field.key.startsWith("payment."))) return <span className="text-[13px] text-t3">{fill("Nothing is shown")}</span>;
  if (value === null) return <span className="text-[13px] leading-[1.6] text-t3">{fill("Not set here: the site shows what was built into it")}</span>;
  const Tag = field.mono ? "bdi" : "span"; // the panel sets <bdi> in the code font: that is for numbers and addresses, not for sentences
  return (
    <Tag dir={field.mono || field.ltr ? "ltr" : "auto"} style={field.mono ? inOrder(value) : undefined} className={cn("min-w-0 whitespace-pre-line text-[13.5px] leading-[1.6] text-t1 [overflow-wrap:anywhere]", field.mono && "font-mono text-[13px]", className)}>{value}</Tag>
  );
}

/** The hints of a value, in the warning tone; nothing when there is none. */
export function Hints({ field, value }: { field: SiteField; value: string | null | undefined }) {
  const fill = useFilledBoardText();
  return hintsOf(field, value).map((hint) => <span key={hint} className="block text-[12px] leading-[1.6] text-warn-text">{fill(hint)}</span>);
}

const reasonText = (job: SiteJob, server: SiteServer, fill: FilledText) => {
  const reason = reasonOf(job);
  const now = Date.now();
  const site = job.state !== "unclear" ? SITE_TEXT[siteOf(job, server)] : mayStillRun(server, now) ? STILL_AT_IT : stillChecks(job, now) ? SITE_TEXT.unknown : STOPPED_CHECKING;
  const field = job.reason === "bad_value" ? FIELDS.find((item) => item.key === job.field) : undefined;
  return [field && `${fill(field.label)}:`, fill(reason.text), site && fill(site)].filter(Boolean).join(" ");
};

/** Where a server's last job stands, in one badge and one sentence. A read that went well says nothing. */
export function JobLine({ job, server, seesState = false }: { job: SiteJob; server: SiteServer; /** Whether the person sees the servers' state on Overview. */ seesState?: boolean }) {
  const fill = useFilledBoardText();
  const when = useWhen();
  if (isWorking(job)) {
    return job.action === "show" ? <StatusBadge tone="blue" dot className="self-start">{fill("Reading the server")}</StatusBadge>
      : job.state === "queued" ? <StatusBadge dot className="self-start">{fill("Waiting · state")}</StatusBadge> : <StatusBadge tone="blue" dot className="self-start">{fill("Changing now")}</StatusBadge>;
  }
  if (job.state === "done") {
    if (job.action === "show") return null;
    return (
      <span className="flex flex-wrap items-center gap-2">
        <StatusBadge tone="ok" dot>{fill(job.result === "finished" ? "The change was finished" : job.result === "unchanged" ? "It already had these values" : "Confirmed by the server")}</StatusBadge>
        <span className="text-[12px] text-t3">{when(job.at)}</span>
      </span>
    );
  }
  if (isPastAlarm(job, server, Date.now())) {
    return (
      <div className="flex flex-col items-start gap-1.5">
        <StatusBadge tone="warn" dot>{fill("The change failed")}</StatusBadge>
        <span className="text-[12.5px] leading-[1.7] text-warn-text">
          {fill("On {when} the change failed and the old values did not come back: the site may have been down then.", { when: when(job.at) })}
          {seesState && <>{" "}{fill("Its state now is on Overview.")}{" "}<Link to="?" className="font-medium text-primary-text hover:underline">{fill("Open Overview")}</Link></>}
        </span>
      </div>
    );
  }
  const reason = reasonOf(job);
  const down = reason.site === "down";
  const unclear = reason.site === "unknown";
  return (
    <div role={down ? "alert" : undefined} className={cn("flex flex-col items-start gap-1.5", down && "rounded-lg bg-bad-tint px-3 py-2.5")}>
      <span className="flex flex-wrap items-center gap-2">
        <StatusBadge tone={down ? "bad" : "warn"} dot>{fill(down ? "The site may be down" : unclear ? "Not known yet" : job.action === "show" ? "Could not be read · state" : "Not changed")}</StatusBadge>
        <span className="text-[12px] text-t3">{when(job.at)}</span>
      </span>
      <span className={cn("text-[12.5px] leading-[1.7]", down ? "text-bad" : "text-t2")}>{reasonText(job, server, fill)}</span>
    </div>
  );
}
