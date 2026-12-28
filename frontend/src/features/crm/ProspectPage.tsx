import { useState } from "react";
import { Link, useParams } from "react-router";

import { Spinner } from "@/components/ui/spinner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsError } from "@/features/fleet/ClientsBoard";
import { clientPagePath } from "@/features/fleet/clientPath";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatInstantDayIn } from "@/lib/datetime";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type CrmOptions, type ProspectDetail, useGetCrmOptionsQuery, useGetProspectQuery } from "./crmApi";
import { LeadContact, LeadFollowUps } from "./leads/LeadCards";
import { LeadHeader, LeadStages } from "./leads/LeadHeader";
import { LeadTimeline } from "./leads/LeadTimeline";
import { LogCard } from "./leads/LogSheet";
import { useLeadContacts } from "./leads/useLeadContacts";
import { managesLead } from "./leads/leadLook";

/** Why a closed lead is closed: what it became (named and linked for a reader who may see clients), or why it was lost. */
function ClosedNote({ prospect, options }: { prospect: ProspectDetail; options: CrmOptions | undefined }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  if (prospect.stage === "lost") {
    const reason = options?.lost_reasons.find((one) => one.slug === prospect.lost_reason)?.name ?? prospect.lost_reason;
    return (
      <p role="note" className="m-0 flex flex-wrap items-center gap-x-2 rounded-lg bg-bad-tint px-3.5 py-2.5 text-[13px] text-t1">
        <span className="font-semibold text-bad">{fill("Lost on {day}", { day: formatInstantDayIn(prospect.lost_at, language) })}</span>
        <span>{tx(reason ?? "—")}</span>{prospect.lost_description && <span dir="auto" className="text-t2">{prospect.lost_description}</span>}
      </p>
    );
  }
  if (prospect.stage !== "converted") return null;
  const [before, after] = fill("Converted to {client} on {day}. Its stage is final.", { day: formatInstantDayIn(prospect.converted_at, language) }).split("{client}");
  return (
    <p role="note" className="m-0 rounded-lg bg-ok-tint px-3.5 py-2.5 text-[13px] text-t1">
      {before}{prospect.converted_client
        ? <Link to={clientPagePath(prospect.converted_client)} className="font-semibold text-primary-text hover:underline"><span dir="auto">{prospect.converted_client_name || tx("the client")}</span></Link>
        : tx("a client")}{after}
    </p>
  );
}

function Lead({ prospect }: { prospect: ProspectDetail }) {
  const me = useMe();
  const options = useGetCrmOptionsQuery().currentData;
  const contacts = useLeadContacts(prospect.id);
  const [logged, setLogged] = useState(0);
  const lost = prospect.stage === "lost";
  const canManage = managesLead(me, prospect.assignee); // a colleague's lead, at "own", is only read
  const canWork = canManage && !lost; // a lost lead only reopens; the server refuses the rest
  const canAssign = hasPermission(me, "crm.assign", "all") && !lost;
  return (
    <TooltipProvider>
      <section className="flex min-w-0 flex-col gap-[18px]">
        {/* the conversion's dialog hides its own button on a converted lead, and stays to say what was made */}
        <LeadHeader prospect={prospect} options={options} contacts={contacts} canWork={canWork} canConvert={canWork && hasPermission(me, "clients.manage")} canReopen={canManage && lost} />
        <LeadStages prospect={prospect} options={options} canWork={canWork} canAssign={canAssign} />
        <ClosedNote prospect={prospect} options={options} />
        <div className={canWork ? "grid min-w-0 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_420px]" : "grid min-w-0 gap-5"}>
          <div className="flex min-w-0 flex-col gap-4">
            <LeadFollowUps prospectId={prospect.id} canWork={canWork} />
            <LeadTimeline prospectId={prospect.id} stages={options?.stages} />
            <LeadContact prospect={prospect} contacts={contacts} canWork={canWork} />
          </div>
          {/* narrower than this, "Log action" in the header opens the same form as a sheet */}
          {canWork && <div className="max-xl:hidden"><LogCard key={logged} prospect={prospect} onSaved={() => setLogged((count) => count + 1)} /></div>}
        </div>
      </section>
    </TooltipProvider>
  );
}

/**
 * A lead (`/crm/leads/<id>`, board 71): who it is and how to reach it, its stage and owner, its follow-ups and its whole
 * story, with the action's form beside them. A lost lead allows only Reopen (§2.2), and a converted one's stage is final.
 */
export function ProspectPage() {
  const { id = "" } = useParams();
  const tx = useBoardText();
  const query = useGetProspectQuery(id);
  if (query.isError) {
    const missing = (query.error as Partial<ApiError>).status === 404;
    if (missing) return <ClientsError title={tx("This lead does not exist, or it is not yours to see")} text={tx("It may have been given to someone else. The leads list shows the ones you can see.")} detail="" retry={() => void query.refetch()} />;
    return <ClientsError title={tx("Could not load this lead")} detail={tx(describeApiError(query.error))} retry={() => void query.refetch()} />;
  }
  return query.currentData ? <Lead key={id} prospect={query.currentData} /> : <Spinner />;
}
