import { Mail, MessageCircle, Phone } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Num } from "@/components/ds/Num";
import { DetailHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { useAppDispatch } from "@/app/hooks";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ConvertDialog } from "../ConvertDialog";
import { crmErrorText, isStale } from "../codes";
import {
  type ContactField, type CrmOptions, type ProspectDetail, crmApi, useAssignProspectMutation, useChangeStageMutation, useGetAssigneesQuery, useReopenProspectMutation,
} from "../crmApi";
import { initials } from "../format";
import { LostDialog } from "../PipelineDialogs";
import { PRIORITY } from "./leadLook";
import { LogButton } from "./LogSheet";
import type { useLeadContacts } from "./useLeadContacts";

const REACH = [
  { field: "phone", icon: Phone, name: "Call · control", title: "Show the phone number" },
  { field: "whatsapp", icon: MessageCircle, name: "WhatsApp", title: "Show the WhatsApp number" },
  { field: "email", icon: Mail, name: "Email", title: "Show the email" },
] as const;

/** Who the lead is, how to reach them and what may be done with them. The number buttons show the number: they do not dial. */
export function LeadHeader({ prospect, options, contacts, canWork, canConvert, canReopen }: {
  prospect: ProspectDetail; options: CrmOptions | undefined; contacts: ReturnType<typeof useLeadContacts>; canWork: boolean; canConvert: boolean; canReopen: boolean;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [reopen] = useReopenProspectMutation();
  const [front, setFront] = useState<ContactField | null>(null);
  const source = options?.sources.find((one) => one.slug === prospect.source)?.name ?? prospect.source;
  const answer = front && contacts.shown[front];
  return (
    <div className="flex flex-col gap-3">
      <DetailHeader crumbs={[{ label: tx("Leads"), to: "/crm/leads" }, { label: prospect.name }]} avatar={initials(prospect.name)} title={<span dir="auto">{prospect.name}</span>}
        className="[&_span.size-11]:rounded-full [&_span.size-11]:text-[13px]"
        meta={<>
          {prospect.brand_name && <span dir="auto" className="text-[13px] text-t2">{prospect.brand_name}</span>}
          <StatusBadge>{tx(prospect.priority === "medium" ? "Medium · state" : PRIORITY[prospect.priority]?.text ?? prospect.priority)}</StatusBadge>
          {source && <StatusBadge>{tx(source)}</StatusBadge>}
          {prospect.subject && <StatusBadge className="max-w-full"><span dir="auto" className="truncate">{prospect.subject}</span></StatusBadge>}
        </>}
        actions={canWork || canReopen ? (
          <div role="toolbar" aria-label={tx("Lead actions")} className="flex flex-wrap gap-2 [&_button]:h-[34px] [&_button]:px-4 [&_button]:text-[13.5px]">
            {canWork && REACH.filter(({ field }) => prospect.contacts[field]).map(({ field, icon: Icon, name, title }) => (
              <Button key={field} type="button" variant="secondary" title={tx(title)} aria-pressed={front === field && Boolean(answer?.value)} onClick={() => { setFront(field); void contacts.show(field); }}>
                <Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx(name)}
              </Button>
            ))}
            {canWork && <LogButton prospect={prospect} className="xl:hidden" />}
            {canConvert && <ConvertDialog prospect={prospect} />}
            {canReopen && (
              <ConfirmAction trigger="Reopen" size="default" title={fill("Reopen {name}?", { name: prospect.name })} confirmLabel="Reopen"
                success="Lead reopened." version={prospect.version} describe={crmErrorText}
                description={<p>{tx("It goes back to the first open stage, and its lost reason is cleared.")}</p>}
                run={(version) => reopen({ id: prospect.id, version })} />
            )}
          </div>
        ) : undefined} />
      {answer?.value && <p role="status" className="m-0 flex w-fit max-w-full items-center gap-2 rounded-lg bg-soft px-3 py-2"><Num className="select-all truncate font-mono text-[13px] text-t1">{answer.value}</Num><span className="text-[11.5px] text-t3">{tx("Logged")}</span></p>}
      {answer?.error && <FormError message={tx(answer.error)} />}
    </div>
  );
}

/** The path through the stages, with one press to move; then "Mark as lost" and the owner. */
export function LeadStages({ prospect, options, canWork, canAssign }: { prospect: ProspectDetail; options: CrmOptions | undefined; canWork: boolean; canAssign: boolean }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const [move, moving] = useChangeStageMutation();
  const [assign, assigning] = useAssignProspectMutation();
  const people = useGetAssigneesQuery(undefined, { skip: !canAssign }).currentData?.results;
  const [error, setError] = useState<unknown>(null);
  const open = !["converted", "lost"].includes(prospect.stage);
  const stages = (options?.stages ?? []).filter((stage) => stage.kind === "won" || (stage.kind === "open" && (stage.is_active || stage.slug === prospect.stage)));
  const at = stages.findIndex((stage) => stage.slug === prospect.stage);

  async function moveTo(slug: string, name: string) {
    setError(null);
    const result = await move({ id: prospect.id, version: prospect.version, stage: slug });
    if (result.error) setError(result.error);
    else toast.success(fill("Moved to {stage}.", { stage: tx(name) }));
  }
  async function give(id: string) {
    setError(null);
    const result = await assign({ id: prospect.id, version: prospect.version, assignee: id || null });
    if (result.error) { setError(result.error); return; }
    toast.success(tx(id ? "Lead assigned." : "Lead unassigned."));
    // 204: given away by someone who sees only their own leads: done, and no longer theirs to open
    if (result.data === null) void navigate("/crm/leads");
  }

  const owners = [{ value: "", label: tx("Unassigned") }, ...(people ?? []).map(({ id, name }) => ({ value: id, label: name }))];
  if (prospect.assignee && !owners.some(({ value }) => value === prospect.assignee)) owners.push({ value: prospect.assignee, label: prospect.assignee_name ?? "" });
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <ol aria-label={tx("Stage")} className="m-0 flex min-w-0 flex-1 basis-[420px] list-none gap-1 overflow-x-auto p-0 [scrollbar-width:none]">
          {stages.map((stage, index) => {
            const on = index === at;
            const may = canWork && open && !on && stage.kind === "open";
            return (
              <li key={stage.slug} aria-current={on ? "step" : undefined} className="min-w-[72px] flex-1">
                <Button type="button" variant="bare" size="bare" disabled={!may || moving.isLoading} title={may ? fill("Move to {stage}", { stage: tx(stage.name) }) : undefined} onClick={() => void moveTo(stage.slug, stage.name)}
                  className="group flex h-auto w-full flex-col items-stretch gap-1.5 rounded-sm border-0 text-start disabled:opacity-100">
                  <span aria-hidden="true" className={cn("h-1 rounded-[2px]", index <= at ? "bg-primary" : "bg-track", may && "group-hover:bg-primary")} />
                  <span dir="auto" className={cn("w-fit max-w-full truncate text-[12px]", on ? "font-semibold text-t1" : index < at ? "font-medium text-t1" : "font-medium text-t3")}>{tx(stage.name)}</span>
                </Button>
              </li>
            );
          })}
        </ol>
        {canWork && open && <LostDialog prospect={prospect} />}
        <div className="flex items-center gap-2 text-[12px] text-t3">
          <span>{tx("Owner · section")}</span>
          {canAssign
            ? <SelectField aria-label={tx("Owner · section")} value={prospect.assignee ?? ""} disabled={assigning.isLoading} onValueChange={(id) => void give(id)} className="h-8 w-[200px]" options={owners} />
            : <span dir="auto" className="text-[13.5px] text-t1">{prospect.assignee_name ?? tx("Unassigned")}</span>}
        </div>
      </div>
      {error ? (
        <div className="flex flex-wrap items-center gap-2"><FormError message={tx(crmErrorText(error))} />
          {isStale(error) && <Button type="button" variant="secondary" size="compact" onClick={() => { setError(null); dispatch(crmApi.util.invalidateTags(["Prospects"])); }}>{tx("Reload")}</Button>}</div>
      ) : null}
    </div>
  );
}
