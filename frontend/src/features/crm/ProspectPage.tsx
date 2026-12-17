import {
  ArrowLeft, ArrowRightLeft, Building2, CalendarClock, CalendarDays, Eye, EyeOff, History, Mail, MessageCircle, MessageSquare,
  NotebookPen, Phone, PhoneCall, Tag, Target, Timer, User, UserCog, Users, XCircle, type LucideIcon,
} from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { DETAIL_TAB as TAB, DETAIL_TAB_LIST as TAB_LIST, DetailItem } from "@/components/crm/DetailTabs";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { RelativeDay } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientPagePath } from "@/features/fleet/clientPath";
import { formatExact } from "@/lib/datetime";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";

import {
  ACTIVITY_KIND_TEXT, CONTACT_LABEL, FOLLOWUP_KIND_TEXT, OUTCOME_TEXT, crmErrorText, isStale, textOf,
} from "./codes";
import {
  type Activity, type ContactField, type FollowUp, type ProspectDetail, type Stage, useAddNoteMutation,
  useCancelFollowUpMutation, useCompleteFollowUpMutation, useGetCrmOptionsQuery, useGetProspectFollowUpsQuery,
  useGetProspectQuery, useGetTimelineQuery, useReopenProspectMutation, useRevealContactMutation,
} from "./crmApi";
import { ConvertDialog } from "./ConvertDialog";
import { ListActionButton } from "./LeadListActions";
import { RescheduleDialog } from "./FollowUpActions";
import { LogActivityDialog } from "./LogActivityDialog";
import { initials, shortTime } from "./format";
import { FollowUpStatusPill, StageBadge, TonePill } from "./look";
import { AssignDialog, LostDialog } from "./PipelineDialogs";
import { ProspectEditor } from "./ProspectForm";

/** The Deal CRM's notes block (DetailItem type "notes"). */
function NotesBlock({ text }: { text: string }) {
  return (
    <div className="mt-6 bg-gray-50 hover:bg-gray-100/80 transition-colors duration-200 rounded-xl p-6 shadow-sm w-full">
      <div className="flex items-center space-x-2 mb-3">
        <span className="p-2 bg-white rounded-lg shadow-sm"><NotebookPen className="h-4 w-4" aria-hidden="true" /></span>
        <h3 className="font-medium text-gray-700">Notes</h3>
      </div>
      <p className="pl-12 whitespace-pre-line break-words text-gray-600 leading-relaxed">{text || "—"}</p>
    </div>
  );
}

/**
 * A contact, masked as the server sent it, with "Show" for crm.manage holders: one audited, throttled request for
 * this one field. The value lives in this component's state only (gone on Hide, on leaving the page, and never in
 * the API cache or browser storage). A 429 is said in words.
 */
function ContactValue({ prospectId, field, masked, canReveal }: {
  prospectId: string; field: ContactField; masked: string | null; canReveal: boolean;
}) {
  const [reveal, state] = useRevealContactMutation();
  const [value, setValue] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => () => setValue(null), []);
  if (!masked) return <span className="text-gray-500">Not set</span>;

  async function show() {
    setError(null);
    const request = reveal({ prospectId, field });
    const result = await request;
    request.reset(); // the answer is not kept in the store
    if (result.error) setError(result.error);
    else setValue(result.data.value);
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span dir="ltr" className="tabular-nums select-all">{value ?? masked}</span>
      {canReveal && (value === null ? (
        <Button type="button" variant="outline" size="sm" className="h-7 space-x-1" disabled={state.isLoading}
          aria-label={`Show the ${CONTACT_LABEL[field].toLowerCase()}`} onClick={() => void show()}>
          <Eye className="h-3.5 w-3.5" aria-hidden="true" /><span>Show</span>
        </Button>
      ) : (
        <Button type="button" variant="ghost" size="sm" className="h-7 space-x-1" onClick={() => setValue(null)}
          aria-label={`Hide the ${CONTACT_LABEL[field].toLowerCase()}`}>
          <EyeOff className="h-3.5 w-3.5" aria-hidden="true" /><span>Hide</span>
        </Button>
      ))}
      {error ? <span role="alert" className="basis-full text-sm font-normal text-red-600">{crmErrorText(error)}</span> : null}
    </span>
  );
}

const KIND_ICON: Record<string, LucideIcon> = {
  call: PhoneCall, whatsapp: MessageCircle, meeting: Users, demo: Target, note: NotebookPen,
  lost: XCircle, assigned: UserCog, converted: ArrowRightLeft,
};

function stageName(slug: string, stages: Stage[] | undefined) {
  return stages?.find((stage) => stage.slug === slug)?.name ?? slug;
}

/** What a system row says, in words, from its flat facts (stage slugs, assignee names). */
function systemText(activity: Activity, stages: Stage[] | undefined): string {
  switch (activity.kind) {
    case "created": return `Added at ${stageName(activity.to_stage, stages)}${activity.assignee_name ? `, assigned to ${activity.assignee_name}` : ", unassigned"}.`;
    case "stage_changed": return `${stageName(activity.from_stage, stages)} → ${stageName(activity.to_stage, stages)}.`;
    case "assigned": return activity.assignee_name
      ? `Assigned to ${activity.assignee_name}${activity.previous_assignee_name ? ` (was ${activity.previous_assignee_name})` : ""}.`
      : `Unassigned${activity.previous_assignee_name ? ` (was ${activity.previous_assignee_name})` : ""}.`;
    case "lost": return "Marked lost.";
    case "reopened": return `Reopened at ${stageName(activity.to_stage, stages)}.`;
    case "converted": return `Converted to a client (from ${stageName(activity.from_stage, stages)}).`;
    default: return "";
  }
}

const PEOPLE = new Set(["call", "whatsapp", "meeting", "demo", "note"]);
const GOOD = new Set(["answered", "replied", "held", "sent"]);

/**
 * One timeline row (the Deal CRM's ActivityCard): an icon, the kind, the outcome pill, who and when, the text. Rows the
 * system recorded (stage changes, assignments) are muted.
 */
function ActivityCard({ activity, stages }: { activity: Activity; stages: Stage[] | undefined }) {
  const person = PEOPLE.has(activity.kind);
  const Icon = KIND_ICON[activity.kind] ?? (person ? MessageSquare : History);
  return (
    <article data-system={!person || undefined}
      className={cn("rounded-xl border p-3 sm:p-4", person ? "border-gray-200 bg-white shadow-sm transition-shadow hover:shadow-md" : "border-gray-100 bg-gray-50 text-gray-500")}>
      <header>
        <div className="flex items-center gap-3">
          <div aria-hidden="true" className={cn("flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full", person ? "bg-primary/10 text-primary" : "bg-gray-100 text-gray-400")}>
            <Icon className="h-4 w-4" />
          </div>
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            <h4 className={cn("text-sm font-semibold", person ? "text-gray-900" : "text-gray-600")}>{textOf(ACTIVITY_KIND_TEXT, activity.kind)}</h4>
            {activity.outcome && <TonePill tone={GOOD.has(activity.outcome) ? "success" : "warning"}>{textOf(OUTCOME_TEXT, activity.outcome)}</TonePill>}
          </div>
        </div>
        <p className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-gray-500 sm:mt-1 sm:ps-12">
          <User className="h-3.5 w-3.5" aria-hidden="true" />
          <span className="font-medium text-gray-700">{activity.author_name ?? "System"}</span>
          <span aria-hidden="true">·</span>
          <time dateTime={activity.occurred_at}>{formatExact(activity.occurred_at)}</time>
        </p>
      </header>
      {!person && <p className="mt-2 text-sm sm:ps-12">{systemText(activity, stages)}</p>}
      {person && activity.body && <p className="mt-3 whitespace-pre-line break-words text-sm leading-relaxed text-gray-800">{activity.body}</p>}
      {activity.duration_minutes ? (
        <dl className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
          <div className="flex min-w-0 items-start gap-2.5 rounded-lg bg-gray-50 px-3 py-2.5">
            <Timer className="mt-0.5 h-4 w-4 flex-shrink-0 text-gray-400" aria-hidden="true" />
            <div><dt className="text-xs font-medium text-gray-500">Duration</dt><dd className="mt-0.5 text-sm font-medium text-gray-900">{activity.duration_minutes} min</dd></div>
          </div>
        </dl>
      ) : null}
    </article>
  );
}

/** One page of the timeline (50 rows); the next is asked for only when the person wants older rows. */
function TimelinePage({ prospectId, kind, page, stages, onMore }: {
  prospectId: string; kind?: string; page: number; stages: Stage[] | undefined; onMore?: () => void;
}) {
  const timeline = useGetTimelineQuery({ prospectId, kind, page });
  if (timeline.isError) return <QueryError title="Could not load the history" error={timeline.error} retry={timeline.refetch} />;
  const rows = timeline.currentData?.results;
  if (!rows) return <Spinner />;
  if (page === 1 && !rows.length) {
    return <div className="text-center py-12 text-gray-500">{kind === "note" ? "No notes yet." : "Nothing logged yet."}</div>;
  }
  return (
    <>
      {rows.map((activity) => <ActivityCard key={activity.id} activity={activity} stages={stages} />)}
      {timeline.currentData?.next && onMore && <Button variant="outline" onClick={onMore}>Show older</Button>}
    </>
  );
}

function Timeline({ prospectId, kind, stages }: { prospectId: string; kind?: string; stages: Stage[] | undefined }) {
  const [pages, setPages] = useState(1);
  return (
    <div className="space-y-3">
      {Array.from({ length: pages }, (_, index) => (
        <TimelinePage key={index} prospectId={prospectId} kind={kind} page={index + 1} stages={stages}
          onMore={index + 1 === pages ? () => setPages(pages + 1) : undefined} />
      ))}
    </div>
  );
}

function FollowUpCard({ followUp, canManage }: { followUp: FollowUp; canManage: boolean }) {
  const [complete, completing] = useCompleteFollowUpMutation();
  const [error, setError] = useState<unknown>(null);
  const open = !followUp.done_at && !followUp.cancelled_at;
  const [cancel] = useCancelFollowUpMutation();

  async function done() {
    setError(null);
    const result = await complete({ id: followUp.id, version: followUp.version });
    if (result.error) setError(result.error);
    else toast.success("Follow-up done.");
  }

  return (
    <article className={cn("rounded-xl border bg-white p-3 shadow-sm sm:p-4", followUp.status === "overdue" ? "border-red-200" : "border-gray-200", !open && "opacity-80")}>
      <div className="flex flex-wrap items-center gap-3">
        <div aria-hidden="true" className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
          <CalendarClock className="h-4 w-4" />
        </div>
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <h4 className="text-sm font-semibold text-gray-900 break-words">{followUp.title}</h4>
          <FollowUpStatusPill status={followUp.status} />
        </div>
        {canManage && open && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={completing.isLoading} onClick={() => void done()}>Done</Button>
            <RescheduleDialog followUp={followUp} />
            <ConfirmAction trigger="Cancel" title={`Cancel “${followUp.title}”?`} confirmLabel="Cancel follow-up"
              success="Follow-up cancelled." description={<p>It stays in the list as cancelled.</p>} version={followUp.version}
              describe={crmErrorText} run={(version) => cancel({ id: followUp.id, version })} />
          </div>
        )}
      </div>
      <p className="mt-2 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-gray-500 sm:mt-1 sm:ps-12">
        <span>{textOf(FOLLOWUP_KIND_TEXT, followUp.kind)}</span>
        <span aria-hidden="true">·</span>
        <span>Due <RelativeDay value={followUp.due_on} />{followUp.due_time ? `, ${shortTime(followUp.due_time)}` : ""}</span>
        <span aria-hidden="true">·</span>
        <span className="font-medium text-gray-700">{followUp.assignee_name}</span>
      </p>
      <FormError message={error ? (isStale(error) ? "Someone else changed this follow-up meanwhile. It has been reloaded: try again." : crmErrorText(error)) : null} />
    </article>
  );
}

function FollowUps({ prospectId, canManage }: { prospectId: string; canManage: boolean }) {
  const followUps = useGetProspectFollowUpsQuery(prospectId);
  if (followUps.isError) return <QueryError title="Could not load the follow-ups" error={followUps.error} retry={followUps.refetch} />;
  const rows = followUps.currentData?.results;
  if (!rows) return <Spinner />;
  if (!rows.length) return <div className="text-center py-12 text-gray-500">No follow-ups. Set the next one when you log an activity.</div>;
  // the server sends the open ones first, by due date, then the closed ones, newest first
  return <div className="space-y-3">{rows.map((row) => <FollowUpCard key={row.id} followUp={row} canManage={canManage} />)}</div>;
}

function AddNote({ prospectId }: { prospectId: string }) {
  const [body, setBody] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [add, state] = useAddNoteMutation();

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const result = await add({ prospectId, body: body.trim() });
    if (result.error) { setError(result.error); return; }
    setBody("");
    toast.success("Note added.");
  }

  return (
    <form onSubmit={submit} className="mb-4 grid gap-2 rounded-lg border bg-gray-50 p-4">
      <Field label="New note" hint="Plain text. A note is never edited: a correction is a new note.">
        <Textarea rows={3} maxLength={2000} value={body} onChange={(event) => setBody(event.target.value)} />
      </Field>
      <FormError message={error ? (fieldErrors(error).body?.join(" ") ?? crmErrorText(error)) : null} />
      <div><Button type="submit" size="sm" disabled={state.isLoading || !body.trim()}>Add note</Button></div>
    </form>
  );
}

function Header({ prospect, stages }: { prospect: ProspectDetail; stages: Stage[] | undefined }) {
  return (
    <div className="flex items-center justify-between my-4">
      <div className="flex items-center space-x-3">
        <Avatar className="rounded-full text-3xl h-20 w-20">
          <AvatarFallback>{initials(prospect.name)}</AvatarFallback>
        </Avatar>
        <div className="text-left space-y-1">
          <h1 className="text-xl font-semibold break-words">{prospect.name}</h1>
          {prospect.brand_name && <p className="text-lg text-gray-700 break-words">{prospect.brand_name}</p>}
          <StageBadge slug={prospect.stage} stages={stages} />
        </div>
      </div>
    </div>
  );
}

/** "Converted to <client>", linked to the client for a reader who may see clients (the server names it only then). */
function ConvertedTo({ prospect }: { prospect: ProspectDetail }) {
  if (!prospect.converted_client) return <>a client</>;
  return (
    <Link to={clientPagePath(prospect.converted_client)} className="text-primary hover:underline">
      {prospect.converted_client_name || "the client"}
    </Link>
  );
}

/**
 * The prospect sheet (`/crm/<id>`), the Deal CRM's LeadProfile: the action bar (Log activity, Edit, Assign, Mark lost
 * or Reopen, Convert to client), the avatar header, the details grid with the masked contacts, and the History,
 * Follow-ups and Notes tabs. A lost prospect allows only Reopen (§2.2; the server refuses the rest with 409
 * `prospect_lost`): no other action, no Show, and read-only tabs. Convert to client (PR C6) is offered on an open
 * prospect to a holder of crm.manage AND clients.manage; a converted one says what it became, and its stage is final
 * (no Mark lost, no move: the server refuses both with 409 `already_converted`).
 */
export function ProspectPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const canManage = hasPermission(me, "crm.manage");
  const canAssign = hasPermission(me, "crm.assign", "all");
  const makesClients = hasPermission(me, "clients.manage");
  const [canArchive, canDelete, canRestore, canPurge] = ["crm.archive", "crm.delete", "crm.restore", "crm.purge"].map((key) => hasPermission(me, key));
  const navigate = useNavigate();
  const prospect = useGetProspectQuery(id);
  const options = useGetCrmOptionsQuery().currentData;
  const [reopen] = useReopenProspectMutation();
  const [tab, setTab] = useState("history");
  const data = prospect.currentData;
  const stages = options?.stages;

  if (prospect.isError) {
    const missing = (prospect.error as Partial<ApiError>).status === 404;
    return (
      <section className="container my-5">
        <QueryError title={missing ? "This lead does not exist, or it is not yours to see" : "Could not load this lead"}
          error={prospect.error} retry={prospect.refetch} />
      </section>
    );
  }
  if (!data) return <section className="container my-5"><Spinner /></section>;

  const lost = data.stage === "lost";
  const converted = data.stage === "converted";
  // an archived, deleted or duplicate lead is read-only (PR C-A, §12): the server refuses every write with its own 409
  const archived = data.archived_at !== null;
  const deleted = data.deleted_at !== null;
  const frozen = archived || deleted || data.in_duplicate_case;
  const canWork = canManage && !lost && !frozen; // a lost prospect: Reopen only
  const canConvert = canWork && makesClients; // ConvertDialog hides itself on a converted lead, once closed
  const listActions = deleted
    ? canRestore || canPurge
    : (canArchive && !data.in_duplicate_case) || (canDelete && !converted && !data.in_duplicate_case);
  const actions = canWork || (canAssign && !lost && !frozen) || (canManage && lost && !frozen) || listActions;
  const reason = options?.lost_reasons.find((item) => item.slug === data.lost_reason)?.name ?? data.lost_reason;
  const source = options?.sources.find((item) => item.slug === data.source)?.name ?? data.source;
  return (
    <section className="container my-5 min-w-0">
      <Link to="/crm/leads" className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />Leads
      </Link>
      {actions && (
        <div role="toolbar" aria-label="Lead actions" className="flex w-full flex-wrap justify-end gap-2">
          {canWork && <LogActivityDialog prospect={data} />}
          {canWork && <ProspectEditor prospect={data} />}
          {canAssign && !lost && !frozen && <AssignDialog prospects={[data]} />}
          {canConvert && <ConvertDialog prospect={data} />}
          {canWork && !converted && <LostDialog prospect={data} />}
          {canManage && lost && !frozen && (
            <ConfirmAction trigger="Reopen" size="default" title={`Reopen ${data.name}?`} confirmLabel="Reopen"
              success="Lead reopened." version={data.version} describe={crmErrorText}
              description={<p>It goes back to the first open stage, and its lost reason is cleared.</p>}
              run={(version) => reopen({ id: data.id, version })} />
          )}
          {canArchive && !deleted && !data.in_duplicate_case && <ListActionButton action={archived ? "unarchive" : "archive"} prospects={[data]} />}
          {canDelete && !deleted && !converted && !data.in_duplicate_case && <ListActionButton action="delete" prospects={[data]} onDone={() => void navigate("/crm/leads")} />}
          {canRestore && deleted && <ListActionButton action="restore" prospects={[data]} />}
          {canPurge && deleted && <ListActionButton action="purge" prospects={[data]} onDone={() => void navigate("/crm/leads?list=deleted")} />}
        </div>
      )}
      <Header prospect={data} stages={stages} />
      {frozen && (
        <p role="note" className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-gray-800">
          {deleted
            ? `This lead was deleted${data.deleted_by_name ? ` by ${data.deleted_by_name}` : ""}. It is read-only until it is restored.`
            : archived
              ? `This lead is archived${data.archived_by_name ? ` by ${data.archived_by_name}` : ""}. It is read-only until it is unarchived.`
              : "This lead is waiting in a duplicate case. It is read-only until the case is decided."}
        </p>
      )}
      {converted && (
        <p role="note" className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-green-200 bg-green-50 p-3 text-sm text-gray-800">
          <ArrowRightLeft className="h-4 w-4 text-green-700" aria-hidden="true" />
          <span>Converted to <ConvertedTo prospect={data} />{data.converted_at ? ` on ${formatExact(data.converted_at)}` : ""}. Its stage is final.</span>
        </p>
      )}
      <div className="bg-white w-full p-6 rounded-md">
        <ul aria-label="Lead details" className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
          <DetailItem icon={Tag} label="Stage"><StageBadge slug={data.stage} stages={stages} /></DetailItem>
          <DetailItem icon={User} label="Assignee">{data.assignee_name ?? "Unassigned"}</DetailItem>
          <DetailItem icon={Target} label="Source">{source ?? "—"}</DetailItem>
          <DetailItem icon={Building2} label="Subject">{data.subject || "—"}</DetailItem>
          <DetailItem icon={UserCog} label="Added by">{data.created_by_name || "—"}</DetailItem>
          <DetailItem icon={CalendarDays} label="Added on">{formatExact(data.created_at)}</DetailItem>
          <DetailItem icon={CalendarDays} label="Last activity">{formatExact(data.last_activity_at)}</DetailItem>
          {lost && <DetailItem icon={XCircle} label="Lost reason">{reason}{data.lost_description ? `: ${data.lost_description}` : ""}</DetailItem>}
          {converted && <DetailItem icon={ArrowRightLeft} label="Converted to"><ConvertedTo prospect={data} /></DetailItem>}
          {(["phone", "whatsapp", "email"] as const).map((field) => (
            <DetailItem key={field} icon={field === "email" ? Mail : field === "phone" ? Phone : MessageCircle} label={CONTACT_LABEL[field]}>
              <ContactValue prospectId={data.id} field={field} masked={data.contacts[field]} canReveal={canWork} />
            </DetailItem>
          ))}
        </ul>
        <NotesBlock text={data.notes} />
      </div>
      <Tabs value={tab} onValueChange={setTab} className="mt-5">
        <TabsList aria-label="Lead sections" className={TAB_LIST}>
          <TabsTrigger value="history" className={TAB}>History</TabsTrigger>
          <TabsTrigger value="follow-ups" className={TAB}>Follow-ups</TabsTrigger>
          <TabsTrigger value="notes" className={TAB}>Notes</TabsTrigger>
        </TabsList>
        <TabsContent value="history" className="bg-white rounded-lg p-6">
          <Timeline prospectId={data.id} stages={stages} />
        </TabsContent>
        <TabsContent value="follow-ups" className="bg-white rounded-lg p-6">
          <FollowUps prospectId={data.id} canManage={canWork} />
        </TabsContent>
        <TabsContent value="notes" className="bg-white rounded-lg p-6">
          {canWork && <AddNote prospectId={data.id} />}
          <Timeline prospectId={data.id} kind="note" stages={stages} />
        </TabsContent>
      </Tabs>
    </section>
  );
}
