import { Check, Clock, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { FormError } from "@/components/ui/field";
import { useT } from "@/i18n";
import { cairoDayOf, formatDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { closedMeanwhile, FOLLOWUP_KIND_TEXT, followUpErrorText, textOf } from "./codes";
import { type FollowUp, useCancelFollowUpMutation, useCompleteFollowUpMutation } from "./crmApi";
import { RescheduleDialog } from "./FollowUpActions";
import { leadPath, nextLook } from "./leads/leadLook";

/**
 * One follow-up, on the lead's page and in the list of follow-ups: what is to be done, when, and how it ended. Whoever
 * works the lead may close, move or cancel an open one, each on the version shown; a refusal is said in words.
 */
export function FollowUpItem({ followUp, canWork, showLead, showAssignee, onLog }: {
  followUp: FollowUp;
  canWork: boolean;
  /** Whose lead it is, and the kind of step: the lead's own page needs neither. */
  showLead?: boolean;
  /** Who does it, when the list is not only mine. */
  showAssignee?: boolean;
  /** Opens the action's sheet, set to close this one. */
  onLog?: () => void;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const [complete, completing] = useCompleteFollowUpMutation();
  const [cancel] = useCancelFollowUpMutation();
  const [error, setError] = useState<unknown>(null);
  const open = !followUp.done_at && !followUp.cancelled_at;
  const { when, where, tone } = nextLook(followUp, language, tx);
  const closed = followUp.cancelled_at ? "Cancelled · state" : followUp.done_at && cairoDayOf(followUp.done_at) <= followUp.due_on ? "Done on time" : "Done late";
  const Icon = open ? Clock : followUp.cancelled_at ? X : Check;
  const due = tone !== "text-t1";
  const kind = textOf(FOLLOWUP_KIND_TEXT, followUp.kind);

  // the reload takes a closed row off the list, so the reason is said where it outlives the row
  function sayIfClosed(failure: unknown) {
    if (closedMeanwhile(failure)) toast.error(tx("This follow-up is already done or cancelled."));
  }

  async function done() {
    setError(null);
    const result = await complete({ id: followUp.id, version: followUp.version });
    sayIfClosed(result.error);
    if (result.error) setError(result.error);
    else toast.success(tx("Follow-up done."));
  }

  return (
    <li aria-label={showLead ? followUp.title : undefined} className="flex min-h-11 flex-wrap items-center gap-3 border-t border-line pt-3 first:border-t-0 first:pt-0">
      <span aria-hidden="true" className={cn("flex size-8 flex-none items-center justify-center rounded-[9px]", !open ? (followUp.cancelled_at ? "bg-soft text-t3" : "bg-ok-tint text-ok-text") : tone === "text-bad" ? "bg-bad-tint text-bad" : due ? "bg-warn-tint text-warn-text" : "bg-soft text-t2")}><Icon strokeWidth={1.75} className="size-[15px]" /></span>
      <div className={cn("flex min-w-0 flex-1 flex-col gap-0.5", showLead ? "basis-[220px]" : "basis-[160px]")}>
        <span className={cn("break-words", open ? "text-[13.5px] font-semibold text-t1" : "text-[13px] text-t2")}><span dir="auto">{followUp.title}</span></span>
        {showLead && (
          <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 text-[12.5px] text-t3">
            <Link to={leadPath({ id: followUp.prospect })} dir="auto" className="min-w-0 max-w-full truncate font-medium text-t2 hover:underline">{followUp.prospect_name}</Link>
            <span><span aria-hidden="true">· </span>{tx(kind === "Call" ? "Call · state" : kind)}</span>
            {showAssignee && <span className="flex min-w-0 max-w-full gap-1"><span aria-hidden="true">·</span><span dir="auto" className="min-w-0 truncate">{followUp.assignee_name}</span></span>}
          </span>
        )}
        {open ? <span className={cn("text-[12.5px]", due ? tone : "text-t3")}>{where ? `${where} · ` : ""}{when}</span>
          : <span className="text-[11.5px] text-t3">{tx(closed)} · {formatDayShortIn(cairoDayOf((followUp.done_at ?? followUp.cancelled_at)!), language)}</span>}
      </div>
      {open && canWork && (
        <div className="flex flex-wrap gap-1.5 [&_button]:h-7 [&_button]:px-3 [&_button]:text-[12.5px]">
          <ConfirmAction trigger="Cancel" title={fill("Cancel “{title}”?", { title: followUp.title })} confirmLabel="Cancel follow-up"
            success="Follow-up cancelled." description={<p>{tx("It stays in the list as cancelled.")}</p>} version={followUp.version}
            describe={followUpErrorText}
            run={async (version) => { const result = await cancel({ id: followUp.id, version }); sayIfClosed(result.error); return result; }} />
          <RescheduleDialog followUp={followUp} />
          {onLog && <Button type="button" variant="secondary" onClick={onLog}>{tx("Done and log…")}</Button>}
          <Button type="button" disabled={completing.isLoading} onClick={() => void done()}>{tx("Done · control")}</Button>
        </div>
      )}
      {error ? <div className="basis-full"><FormError message={tx(followUpErrorText(error))} /></div> : null}
    </li>
  );
}
