import { Info } from "lucide-react";
import { type ReactNode, useId, useState } from "react";

import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { ClientsError } from "@/features/fleet/ClientsBoard";
import { useFinanceText } from "@/features/finance/text";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatInstantDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { CONTACT_LABEL } from "../codes";
import { type ContactField, type ProspectDetail, useGetProspectFollowUpsQuery } from "../crmApi";
import { FollowUpItem } from "../FollowUpItem";
import { ProspectEditor } from "../ProspectForm";
import type { useLeadContacts } from "./useLeadContacts";

const LINK = "h-auto rounded-none border-0 p-0 text-[12px] font-medium text-primary-text hover:bg-transparent hover:underline";

export function LeadCard({ title, end, children }: { title: string; end?: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line bg-surface p-[18px] max-sm:p-4">
      <div className="flex flex-wrap items-center gap-2.5"><h2 id={id} className="m-0 text-[14px] font-semibold text-t1">{title}</h2>{end && <div className="ms-auto max-w-full max-sm:ms-0">{end}</div>}</div>
      {children}
    </section>
  );
}

const CLOSED_SHOWN = 2;

/** The open follow-ups by day, then the latest closed ones (the server's order). */
export function LeadFollowUps({ prospectId, canWork }: { prospectId: string; canWork: boolean }) {
  const tx = useBoardText();
  const query = useGetProspectFollowUpsQuery(prospectId);
  const [all, setAll] = useState(false);
  const rows = query.currentData?.results;
  const open = rows?.filter((row) => !row.done_at && !row.cancelled_at) ?? [];
  const closed = rows?.filter((row) => row.done_at || row.cancelled_at) ?? [];
  const shown = all ? closed : closed.slice(0, CLOSED_SHOWN);
  return (
    <LeadCard title={tx("Follow-ups")}>
      {query.isError ? <ClientsError title={tx("Could not load the follow-ups")} detail={tx(describeApiError(query.error))} retry={() => void query.refetch()} />
        : !rows ? <Spinner />
          : !rows.length ? <p className="m-0 text-[13px] text-t3">{tx("No follow-ups yet. Set the next one when you log an action.")}</p>
            : <ul className="m-0 flex list-none flex-col gap-3 p-0">{[...open, ...shown].map((row) => <FollowUpItem key={row.id} followUp={row} canWork={canWork} />)}</ul>}
      {closed.length > shown.length && <Button type="button" variant="ghost" className={cn(LINK, "self-start")} onClick={() => setAll(true)}>{tx("Show the older ones")}</Button>}
    </LeadCard>
  );
}

const SHOW: Record<ContactField, [show: string, hide: string]> = {
  phone: ["Show the phone", "Hide the phone"], whatsapp: ["Show the WhatsApp number", "Hide the WhatsApp number"], email: ["Show the email", "Hide the email"],
};

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return <div className="flex min-h-[38px] items-center gap-3 border-t border-line py-1.5 first:border-t-0"><dt className="w-[120px] flex-none text-[12.5px] text-t3 max-sm:w-[96px]">{name}</dt><dd className="m-0 min-w-0 flex-1 text-[13px] text-t2">{children}</dd></div>;
}

/** How to reach the lead (hidden until asked for, and asking is recorded), and the facts about it. */
export function LeadContact({ prospect, contacts, canWork }: { prospect: ProspectDetail; contacts: ReturnType<typeof useLeadContacts>; canWork: boolean }) {
  const tx = useBoardText();
  const { language } = useT();
  const { money } = useFinanceText();
  return (
    <LeadCard title={tx("Contact · section")} end={canWork && <ProspectEditor prospect={prospect} />}>
      <dl aria-label={tx("Lead details")} className="m-0 flex flex-col">
        {(["phone", "whatsapp", "email"] as const).map((field) => {
          const masked = prospect.contacts[field];
          const answer = contacts.shown[field];
          const [show, hide] = SHOW[field];
          return (
            <Fact key={field} name={tx(CONTACT_LABEL[field])}>
              {!masked ? <span className="text-t3">{tx("Not set")}</span> : (
                <span className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
                  <Num className={cn("min-w-0 break-all font-mono text-[12.5px] text-t1", answer?.value && "select-all")}>{answer?.value ?? masked}</Num>
                  {canWork && (answer?.value
                    ? <Button type="button" variant="ghost" className={LINK} aria-label={tx(hide)} onClick={() => contacts.hide(field)}>{tx("Hide")}</Button>
                    : <Button type="button" variant="ghost" className={LINK} aria-label={tx(show)} onClick={() => void contacts.show(field)}>{tx("Show · control")}</Button>)}
                  {answer?.error && <span role="alert" className="basis-full text-[12px] text-bad">{tx(answer.error)}</span>}
                </span>
              )}
            </Fact>
          );
        })}
        <Fact name={tx("Came in")}>{formatInstantDayIn(prospect.created_at, language)}</Fact>
        <Fact name={tx("Added by")}><span dir="auto">{prospect.created_by_name || "—"}</span></Fact>
        {prospect.estimate_minor !== null && <Fact name={tx("Estimate")}><Num className="font-mono text-[12.5px] font-medium text-t1">{money(prospect.estimate_minor, prospect.estimate_currency).replace(/\.00(?!\d)/, "")}</Num></Fact>}
        {prospect.package && <Fact name={tx("Package")}><span dir="auto">{prospect.package.name}</span></Fact>}
        {prospect.notes && <Fact name={tx("Summary")}><p dir="auto" className="m-0 w-fit max-w-full whitespace-pre-line break-words text-start leading-[1.7]">{prospect.notes}</p></Fact>}
      </dl>
      {canWork && <p className="m-0 flex items-center gap-2 text-[12px] text-t3"><Info aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none" />{tx("Showing a number or an email is recorded.")}</p>}
    </LeadCard>
  );
}
