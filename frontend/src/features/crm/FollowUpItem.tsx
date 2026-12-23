import { Calendar, CircleUser } from "lucide-react";
import { Link } from "react-router";

import { formatDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { FOLLOWUP_KIND_TEXT, textOf } from "./codes";
import type { FollowUp } from "./crmApi";
import { FollowUpActions } from "./FollowUpActions";
import { shortTime } from "./format";
import { FollowUpStatusPill } from "./look";

/**
 * One follow-up (the Deal CRM's components/todos/TodoItem.tsx): the due day and time in the corner badge, the title,
 * its kind and status colour, and the prospect's name linking to the sheet. The card's colour is the CRM's: red while
 * overdue (its "delayed"), green once done. No contact: the CRM's phone number after the name is left out (§2.6).
 */
export function FollowUpItem({ followUp, canManage, showAssignee }: {
  followUp: FollowUp;
  canManage: boolean;
  /** Whose it is, when the list is not only mine (scope all: "everyone" or a person). */
  showAssignee: boolean;
}) {
  const open = !followUp.done_at && !followUp.cancelled_at;
  const due = `${formatDay(followUp.due_on)}${followUp.due_time ? `, ${shortTime(followUp.due_time)}` : ""}`;
  return (
    <li
      aria-label={followUp.title}
      className={cn(
        "group relative border p-6 rounded-xl transition-all duration-300",
        "hover:shadow-lg hover:-translate-y-0.5",
        "bg-surface/80 backdrop-blur-lg rounded-2xl shadow-lg border border-gray-200",
        followUp.status === "overdue" && "border-red-200 bg-red-50/80",
        followUp.status === "done" && "border-green-400 bg-green-100",
      )}
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-1.5 w-fit bg-primary/10 text-primary-text px-4 py-2 rounded-full absolute top-5 right-5">
          <Calendar className="w-4 h-4" aria-hidden="true" />
          <span className="sr-only">Due</span>
          <time dateTime={followUp.due_time ? `${followUp.due_on}T${shortTime(followUp.due_time)}` : followUp.due_on} className="text-sm font-medium">{due}</time>
        </div>
        <div className="pr-48">
          <h2 className="text-xl font-semibold text-gray-800 mb-2 group-hover:text-primary-text transition-colors break-words">{followUp.title}</h2>
          <div className="flex flex-wrap items-center gap-2 text-sm text-gray-600">
            <FollowUpStatusPill status={followUp.status} />
            <span>{textOf(FOLLOWUP_KIND_TEXT, followUp.kind)}</span>
            {showAssignee && <><span aria-hidden="true">·</span><span className="font-medium text-gray-700">{followUp.assignee_name}</span></>}
          </div>
        </div>
      </div>
      <div className="mt-4 pt-4 border-t border-gray-100 flex flex-wrap items-center justify-between gap-3">
        <Link to={`/crm/leads/${encodeURIComponent(followUp.prospect)}`}
          className="flex items-center space-x-3 text-gray-600 text-sm hover:text-primary-text transition-colors">
          <CircleUser className="w-5 h-5" aria-hidden="true" />
          <span className="font-medium">{followUp.prospect_name}</span>
        </Link>
        {canManage && open && <FollowUpActions followUp={followUp} />}
      </div>
    </li>
  );
}
