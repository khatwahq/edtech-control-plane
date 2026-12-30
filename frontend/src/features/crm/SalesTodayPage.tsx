import { ArrowRight } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate } from "react-router";

import { Num } from "@/components/ds/Num";
import { isTypingTarget, useListKeys } from "@/components/ds/useListKeys";
import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsEmpty, ClientsError, StatusTabs } from "@/features/fleet/ClientsBoard";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { cairoToday, formatDayTimeIn, formatLongDay } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Prospect, type SalesGroup, type SalesToday, useGetActivitySummaryQuery, useGetCrmOptionsQuery, useGetSalesTodayQuery } from "./crmApi";
import { REMINDERS_POLL } from "./followUpsApi";
import { LeadTabs } from "./leads/LeadTabs";
import { leadPath } from "./leads/leadLook";
import { LogLead } from "./leads/LogLead";
import { TodayGroup } from "./leads/TodayGroup";
import { useLeadKeys } from "./leads/useLeadKeys";
import { useShownContacts } from "./leads/useShownContacts";

const ORDER: SalesGroup[] = ["overdue", "today", "never_contacted"];

function Card({ title, children }: { title: string; children: ReactNode }) {
  return <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]"><h2 className="m-0 text-[14px] font-semibold text-t1">{title}</h2>{children}</section>;
}

/** Today's figures on every lead the reader may see: at own scope, the ones assigned to them (whoever acted). */
function TeamToday({ readsAll }: { readsAll: boolean }) {
  const tx = useBoardText();
  const totals = useGetActivitySummaryQuery().currentData?.totals;
  const rows = [{ name: "Calls", value: totals?.calls_today }, { name: "Answered · state", value: totals?.answered_today }, { name: "WhatsApp", value: totals?.whatsapp_today }, { name: "Meetings", value: totals?.meetings_today }];
  return (
    <Card title={tx(readsAll ? "Team today" : "Your leads today")}>
      <dl className="m-0 flex flex-col">
        {rows.map(({ name, value }) => <div key={name} className="flex min-h-[38px] items-center gap-3 border-b border-line last:border-b-0"><dt className="w-[120px] flex-none text-[12.5px] text-t3">{tx(name)}</dt><dd className="m-0 text-[13px] font-semibold text-t1"><Num className="font-mono">{value ?? "—"}</Num></dd></div>)}
      </dl>
    </Card>
  );
}

function Tomorrow({ tomorrow, link }: { tomorrow: SalesToday["tomorrow"]; link: string }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const more = tomorrow.count - tomorrow.results.length;
  return (
    <Card title={tx("Tomorrow · section")}>
      {tomorrow.count ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {tomorrow.results.map((step) => (
            <li key={step.id} className="flex min-h-11 items-center gap-3 border-b border-line last:border-b-0">
              <span className="flex min-w-0 flex-1 flex-col items-start gap-0.5 py-1">
                <Link to={leadPath({ id: step.prospect })} dir="auto" className="max-w-full truncate text-[13px] font-medium text-t1 hover:underline">{step.prospect_name}</Link>
                <span dir="auto" className="max-w-full truncate text-[11.5px] text-t3">{step.title}</span>
              </span>
              <span className="flex-none whitespace-nowrap text-[12px] text-t3">{step.due_time ? formatDayTimeIn(step.due_time, language) : tx("Any time")}</span>
            </li>
          ))}
        </ul>
      ) : <p className="m-0 text-[12.5px] text-t3">{tx("Nothing planned for tomorrow yet.")}</p>}
      <Link to={link} className="text-[12.5px] font-medium text-primary-text hover:underline">{more > 0 ? fill("Show {n} more", { n: more }) : tx("All follow-ups")}</Link>
    </Card>
  );
}

/** Sales Today (Screen 74): who to call now, in order, with everything needed to do it on the row. */
export function SalesTodayPage() {
  const me = useMe();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const { values, apply } = useFilterSet(["assignee"]);
  const canManage = hasPermission(me, "crm.manage");
  const manageAll = hasPermission(me, "crm.manage", "all");
  const readsAll = hasPermission(me, "crm.view", "all") || manageAll;
  const team = readsAll && values.assignee === "anyone"; // an old link's "whole team" at own scope: ignored, not sent
  const options = useGetCrmOptionsQuery().currentData;
  const query = useGetSalesTodayQuery(team ? { assignee: "anyone" } : {}, REMINDERS_POLL);
  const { shown, show } = useShownContacts();
  const [focused, setFocused] = useState<string>();
  // the leads after the one being logged, as the page stood when the sheet opened: saving moves rows, the order of work stays
  const [queue, setQueue] = useState<Prospect[]>([]);
  const logging = queue[0];

  const data = query.currentData;
  const rows = data ? ORDER.flatMap((group) => data.groups[group].results) : [];
  const works = (lead: Prospect) => manageAll || (canManage && lead.assignee === me?.id);
  const mine = rows.filter(works);
  const at = Math.max(0, rows.findIndex(({ id }) => id === focused)); // the first one, until another is chosen or this one is done
  const active = rows[at];
  useListKeys({ count: rows.length, selected: rows.length ? at : -1, onSelect: (index) => setFocused(rows[index]?.id), onOpen: (index) => { const lead = rows[index]; if (lead) navigate(leadPath(lead)); } });
  const log = (lead: Prospect) => { setFocused(lead.id); setQueue(mine.slice(mine.findIndex(({ id }) => id === lead.id))); };
  useLeadKeys(isTypingTarget, (key) => {
    if (!active || !works(active)) return false;
    if (key === "l") log(active);
    else if (active.has_whatsapp) void show(active, "whatsapp");
    return true;
  });

  const total = data ? data.done + data.to_go : 0;
  const shares = { stages: options?.stages, sources: options?.sources, shown, works, active: active?.id, onFocus: setFocused, onShow: (lead: Prospect, field: Parameters<typeof show>[1]) => void show(lead, field), onLog: log };
  return (
    <TooltipProvider>
      <section className="flex min-w-0 flex-col gap-[18px]">
        <ListHeader title={tx("Today · section")} note={formatLongDay(data?.date ?? cairoToday(), language)} className="max-md:[&>div]:ms-0 max-md:[&>div]:flex-wrap" actions={(
          <span className="flex flex-wrap items-center gap-3.5">
            {readsAll && <StatusTabs label={tx("Whose leads")} value={team ? "anyone" : ""} onChange={(assignee) => apply({ assignee })} tabs={[{ value: "", name: tx("Mine"), count: undefined }, { value: "anyone", name: tx("Whole team"), count: undefined }]} />}
            <Tooltip content={tx("Soon")}><span tabIndex={0} className="inline-flex cursor-not-allowed items-center gap-2 text-[13px] text-t2"><Switch disabled aria-label={tx("Reminder sound")} />{tx("Reminder sound")}</span></Tooltip>
          </span>
        )} />
        <LeadTabs current="/crm/today" />
        {query.isError && <ClientsError title={tx("We could not load today's leads")} detail={tx(describeApiError(query.error))} retry={() => void query.refetch()} />}
        {!data && !query.isError && <div aria-busy="true" className="flex flex-col gap-[18px]"><Skeleton aria-hidden className="h-16 rounded-xl" /><Skeleton aria-hidden className="h-72 rounded-xl" /></div>}
        {data && total > 0 && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border border-line px-4 py-3.5">
            <span id="today-progress" className="text-[15px] font-semibold text-t1">{fill("{done} of {total} done", { done: data.done, total })}</span>
            <div role="progressbar" aria-labelledby="today-progress" aria-valuemin={0} aria-valuemax={total} aria-valuenow={data.done} className="h-2 min-w-[120px] flex-1 overflow-hidden rounded-full bg-track"><span className="block h-2 rounded-full bg-primary" style={{ width: `${(data.done / total) * 100}%` }} /></div>
            <span className="text-[13px] text-t3">{data.to_go ? fill("{n} to go", { n: data.to_go }) : tx("All done")}</span>
            {mine.length > 0 && <Button type="button" className="h-[34px] px-4" onClick={() => log(mine[0]!)}><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Start with the first")}</Button>}
          </div>
        )}
        {data && (
          <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_250px]">
            <div className="flex min-w-0 flex-col gap-4">
              {data.to_go === 0 && <ClientsEmpty icon="users" title={tx(data.done ? "That is all for today" : "Nothing to do today")} text={tx("No one is waiting for a follow-up or a first call.")} actions={<Button asChild variant="secondary"><Link to="/crm/leads">{tx("Open leads")}</Link></Button>} />}
              {ORDER.map((group) => <TodayGroup key={`${group}${team}`} group={group} rows={data.groups[group]} {...shares} />)}
            </div>
            <div className="grid min-w-0 grid-cols-1 gap-4 md:max-xl:grid-cols-2">
              <TeamToday readsAll={readsAll} />
              <Tomorrow tomorrow={data.tomorrow} link={`/crm/follow-ups?tab=upcoming${team ? "&assignee=anyone" : ""}`} />
            </div>
          </div>
        )}
        {logging && <LogLead key={logging.id} id={logging.id} completes={logging.next_follow_up?.id} onClose={() => setQueue([])} onNext={queue.length > 1 ? () => setQueue(queue.slice(1)) : undefined} />}
      </section>
    </TooltipProvider>
  );
}
