import { Check, CircleHelp, Clock, Loader2, MoreHorizontal, TriangleAlert, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import type { ClientDetail } from "@/features/fleet/fleetApi";
import { isOwner } from "@/features/fleet/hostRules";
import { Card, TextLink } from "@/features/fleet/hub/parts";
import { SelectableValue } from "@/features/fleet/SelectableValue";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatClock, formatInstantDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import {
  ACTION_TEXT, CONTROL_TEXT, NEEDS_OTHERWISE, NEEDS_TEXT, NO_BUTTON_TEXT, OPTION_TEXT, OWNER_ADDS_KEY, PROTECTION_NEXT, PROTECTION_TEXT, REFUSAL_TEXT, SETTING_TEXT, SITE_MAY_BE_DOWN, STATE_TEXT, STEP_TEXT, type ShownStep,
  KEY_AGAIN, KEY_ASKED_AGAIN, KEY_NOT_SENT, KEY_UNSURE, WAITING_TEXT, WAITS_OTHERWISE, differingOptions, domainProblem, failureText, fixFirst, keyIsKnown, lateKeyText, leavesSiteDown, nextAction, outcomeOf, protectionOf, siteAtRisk, stepsOf, stoppedAtOne, unknownFailure, unsureText, waitsOutside,
} from "./libraryCodes";
import { LibraryByHand } from "./LibraryByHand";
import { LibraryKeyField } from "./LibraryKeyField";
import { type HeldRequest, isLost, useHeldRequest } from "./libraryRequests";
import {
  type LibraryAction, type LibraryJob, type LibraryServer, type LibrarySetting, type LibraryStepState, VIDEO_MANAGE, VIDEO_VIEW, type VideoLibrary, connectedAt, openLibrary, useConfirmOldKeyDeletedMutation, useGetVideoLibraryQuery,
  useLinkLibraryMutation, useRequestLibraryJobMutation,
} from "./videoApi";

const POLL_MS = 5_000;
const JOB_TONE: Record<LibraryJob["state"], BadgeTone> = { queued: "neutral", running: "blue", done: "ok", failed: "bad", unknown: "warn" };
const STEP_TONE: Record<LibraryStepState, BadgeTone> = { waiting: "neutral", ...JOB_TONE };
const waitingFor = (code: string) => WAITING_TEXT[code] ?? WAITS_OTHERWISE;
const SETTING_TONE: Record<LibrarySetting["state"], BadgeTone> = { same: "ok", differs: "warn", not_reported: "neutral" };
const SETTING_STATE: Record<LibrarySetting["state"], string> = { same: "As it should be", differs: "Different", not_reported: "Not reported · state" };

/**
 * The client's library at VStream. One button starts four steps that the panel does by itself, the client's server
 * included, and goes on at the first that is not done. Nobody sees a secret here, and there is no field but the fallback's (LibraryKeyField).
 * Not drawn without video.view, nor while the API answers 404 (the switch is off).
 */
export function VideoLibraryCard({ client }: { client: ClientDetail }) {
  return hasPermission(useMe(), VIDEO_VIEW) ? <Library key={client.id} client={client} /> : null;
}

/** The same inside the wizard's own step, which has the title. */
export function VideoLibrarySteps({ client }: { client: ClientDetail }) {
  return hasPermission(useMe(), VIDEO_VIEW) ? <Library key={client.id} client={client} bare /> : null;
}

function Library({ client, bare }: { client: ClientDetail; bare?: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const archived = client.status === "archived";
  const manages = hasPermission(me, VIDEO_MANAGE) && !archived;
  const opensFeatures = hasPermission(me, "features.manage") || hasPermission(me, "features.sign"); // the Features tab's own
  const [poll, setPoll] = useState(0);
  const library = useGetVideoLibraryQuery(client.id, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true }); // an old failed read is not shown again
  const [request] = useRequestLibraryJobMutation();
  const [link] = useLinkLibraryMutation();
  const [forget] = useConfirmOldKeyDeletedMutation();
  const { held, once } = useHeldRequest(client.id);
  useEffect(() => openLibrary(client.id), [client.id]);
  const [rotating, setRotating] = useState(false);
  /** The last refusal, whichever request it was: held here alone, as the next read may take away what was pressed. `seen`: what was on the page when it was sent; `ofKey`: a pasted key was refused. */
  const [refused, setRefused] = useState<{ error: unknown; seen: string; ofKey?: boolean } | null>(null);
  const data = library.currentData;
  // a create that ended without a link says nothing any more once a person linked the library by hand
  const newest = data?.job ?? null;
  const settled = newest?.action === "create" && data?.library_id && !["", "created_not_set_up"].includes(newest.failure_code);
  const job = settled ? null : newest;
  const working = job?.state === "queued" || job?.state === "running";
  // a read that failed is not repeated by itself: the card says so, with Try again
  const follows = working && !library.isError;
  useEffect(() => setPoll(follows ? POLL_MS : 0), [follows]);

  // archived while the request waited: the client on the page is old, and so are its buttons
  const dispatch = useAppDispatch();
  const archivedSince = newest?.failure_code === "client_archived" && client.status !== "archived" ? newest.id : null;
  useEffect(() => {
    if (archivedSince) dispatch(api.util.invalidateTags(["Clients"]));
  }, [archivedSince, dispatch]);

  const title = fill("Video library (VStream)");
  const frame = (content: ReactNode, menu?: ReactNode) => (bare
    ? <div className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line px-4 py-3">{menu && <div className="-mb-3.5 flex justify-end">{menu}</div>}{content}</div>
    : <Card title={title} action={menu}>{content}</Card>);
  if ((library.error as { status?: number } | undefined)?.status === 404) return null;
  const lostRequest = held?.lost && <LostRequest held={held} readAgain={() => void library.refetch()} fill={fill} />;
  const shown = data ? `${newest?.id ?? ""} ${data.library_version}` : ""; // a new job has a new id, a new link a new version
  const needed = job?.needs === "library_key";
  // after a lost answer the read decides: once it shows something newer, the failure says nothing any more; of a key it stays unsure until that has ended
  const outdated = refused && isLost(refused.error) && (held || (data && refused.seen !== shown && !(refused.ofKey && working)));
  const refusal = refused && !outdated ? refused : null;
  const notice = refusal && !refusal.ofKey && <FormError message={refusalOf(refusal.error, fill)} />;
  /** Of a pasted key. `field`: it is there to be used again. */
  const keyNotice = (field: boolean) => refusal?.ofKey && <FormError message={keyRefusalOf(refusal.error, field, fill)} />;
  if (lostRequest && (library.isError || !data)) return frame(lostRequest);
  if (library.isError || !data) return library.isError ? frame(<>{keyNotice(false)}{notice}<QueryError compact title={fill("Could not load")} error={library.error} retry={library.refetch} /></>) : null;

  const problem = domainProblem(client.domain);
  const linked = data.library_id !== null;
  const busy = working || held !== null;
  const when = (value: string) => `${formatInstantDayShortIn(value, language)} · ${formatClock(value)}`;
  const version = data.library_version;
  const send = async (what: () => PromiseLike<{ error?: unknown }>) => {
    const sent = once(what);
    if (!sent) return;
    setRefused(null);
    const { error } = await sent;
    setRefused(error ? { error, seen: shown } : null);
  };
  const ask = (action: LibraryAction) => send(() => request({ clientId: client.id, action, version }));
  const button = (action: LibraryAction, label: string, variant: "default" | "secondary" = "secondary") => manages && !problem && (
    <Button type="button" size="compact" variant={variant} disabled={busy} onClick={() => void ask(action)}>{fill(label)}</Button>
  );
  const automatic = data.connection !== undefined || job?.steps !== undefined; // else an older API, which only makes the library
  const byHand = !automatic && data.server !== undefined; // the API gives the line to run: today's way stays until it has its own
  const steps = stepsOf(data);
  const byName = Object.fromEntries(steps.map((step) => [step.name, step])) as Record<ShownStep["name"], ShownStep>;
  const allDone = steps.every((step) => step.state === "done");
  // the setup's own job is told by its steps; a check, "Apply settings" and an older job by the line under them
  const told = job?.steps !== undefined && !["check", "apply"].includes(job.action);
  const stopped = steps.some((step) => step.state === "failed" || step.state === "unknown");
  const lost = told && !stopped && !Object.hasOwn(WAITING_TEXT, job.failure_code) && (job.state === "failed" || job.state === "unknown") ? job : null; // it ended before any step
  const found = !linked && job && (job.failure_code === "library_exists" || byName.create.failure_code === "library_exists") ? job : null;
  const outcome = job && !told ? outcomeOf(job) : { said: [], next: [] };
  const protection = protectionOf(newest, data.library_id);
  const later = bare && waitsOutside(steps); // the wizard comes before the first deploy: it is finished on the client's page
  const starts = manages && !problem && !working && (automatic ? !allDone : !linked) && !found?.library_id && !byHand && !later;
  const danger = siteAtRisk(steps);
  const needsKey = needed && !danger && !archived && !problem && !working; // an Owner can paste it now
  const asksKey = needsKey && manages;
  const keyField = asksKey && isOwner(me);
  const lateKey = job && lateKeyText(job);
  const connect = connectedAt(data) ? "Connect again" : "Connect · state";
  const start = !automatic ? (byHand && linked ? connect : "Create library") : stopped || lost ? (fixFirst(steps, job) ? "It is put right, go on" : "Try again") : steps.some((step) => step.state === "done" || step.state === "waiting") ? "Finish the setup" : "Set up the library";
  // what to press is said only where the button is; anyone else reads who can go on
  const has = manages && !problem && (job?.action === "create" && job.failure_code !== "created_not_set_up" ? !linked : linked);
  const noButton = (outcome.next.length > 0 || found || stopped || lost || data.old_key || (told && !working && !needsKey && (job.needs || waitsOutside(steps)))) && !manages ? NO_BUTTON_TEXT[archived ? "archived" : "permission"] : null;
  const connected = connectedAt(data);
  const key = data.connection;
  const servers = byName.server.servers ?? [];
  const menu = automatic && key?.key_set_at && manages && !problem && (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={fill("More actions")} className="size-6"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end"><DropdownMenuItem disabled={busy} onSelect={() => setRotating(true)}>{fill("Make a new key")}</DropdownMenuItem></DropdownMenuContent>
    </DropdownMenu>
  );
  const plain = (step: ShownStep) => { const now = said(step.state, step.failure_code, step.name === "server"); return step.state === "failed" && leavesSiteDown(step.failure_code) ? <SiteDown fill={fill}>{fill(now!.text)}</SiteDown> : <span className={now?.look}>{fill(now?.text ?? STEP_TEXT[step.name][1])}{step.state === "failed" && <Code code={unknownFailure(step.failure_code)} />}</span>; };

  return frame(
    <>
      {problem && <p className="m-0 text-[12.5px] leading-[1.7] text-warn-text">{fill(REFUSAL_TEXT[problem]!)}</p>}
      {byHand ? (
        <LibraryByHand library={data} opensFeatures={opensFeatures} featuresPath={`/clients/${client.id}?tab=features`} when={when} fill={fill} create={!linked && !found?.library_id && button("create", "Create library", "default")} connect={linked && button("connect", connect, connected ? "secondary" : "default")}
          about={linked ? <>{fill(PROTECTION_TEXT[protection])}{protection === "unchecked" && manages && !problem && ` ${fill(PROTECTION_NEXT)}`}</> : fill(STEP_TEXT.create[1])} />
      ) : <ol aria-label={fill("Steps of the setup")} className="m-0 flex list-none flex-col p-0">
        <Step n={1} step={byName.create} when={when} fill={fill} badge={byName.create.state === "done" ? <StepBadge state="done" code="" done="Linked · state" fill={fill} /> : undefined}>{byName.create.state !== "done" && plain(byName.create)}</Step>
        <Step n={2} step={byName.settings} when={when} fill={fill} badge={byName.settings.state === "done" && protection === "wrong" ? <StatusBadge tone="warn" dot>{fill("Different")}</StatusBadge> : undefined}>
          {linked && ["done", "none"].includes(byName.settings.state) && !(byName.settings.state === "done" && protection === "unchecked") ? (
            <span>{fill(PROTECTION_TEXT[protection])}{protection === "unchecked" && manages && !problem && ` ${fill(PROTECTION_NEXT)}`}</span>
          ) : plain(byName.settings)}
        </Step>
        <Step n={3} step={byName.server} when={when} fill={fill}>
          {byName.server.state !== "done" && plain(byName.server)}
          {linked && key === null && !job?.steps && <span>{fill("The panel knows of no server that has the library's values.")}</span>}
          {key?.key_last4 && keyIsKnown(byName.server) && <span>{key.key_set_at ? fill("The library's key ends in {last4}, set {when}.", { last4: key.key_last4, when: when(key.key_set_at) }) : fill("The library's key ends in {last4}.", { last4: key.key_last4 })}</span>}
          <Servers rows={servers} step={byName.server} when={when} fill={fill} />
        </Step>
        <Step n={4} step={byName.test} when={when} fill={fill} badge={byName.test.state === "done" ? <StatusBadge tone="blue" dot>{fill("Test message asked for")}</StatusBadge> : undefined}>
          {byName.test.state === "done" ? <span>{fill("This does not say that the message arrived: check it on the client's platform.")}</span> : plain(byName.test)}
        </Step>
      </ol>}
      {job?.needs && !working && !needsKey && !danger && <Needs what={job.needs} fill={fill} />}
      {lateKey && <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill(lateKey)}</p>}
      {needsKey && !(manages && isOwner(me)) && <p role="status" className={NOTE}>{fill(OWNER_ADDS_KEY)}</p>}
      {keyNotice(keyField)}
      {keyField && <LibraryKeyField clientId={client.id} action={job.action === "rotate" ? "rotate" : "setup"} version={version} busy={busy} answered={(error) => setRefused(error && { error, seen: shown, ofKey: true })} />}
      {lost && <p className={cn("m-0 text-[12.5px] leading-[1.7]", lost.state === "unknown" ? "text-warn-text" : "text-bad")}>{fill(lost.state === "unknown" ? unsureText(lost.failure_code) : failureText(lost.failure_code))}{lost.state === "failed" && <Code code={unknownFailure(lost.failure_code)} />}</p>}
      {later && !working && <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill("After the first deploy, finish it on the client's page, in the Platform tab.")}</p>}
      {working && <p role="status" className="m-0 text-[12.5px] leading-[1.7] text-t3">{fill("It can wait behind a deploy. This page follows it.")}</p>}
      {starts && !asksKey && <div><Button type="button" size="compact" variant={fixFirst(steps, job) || waitsOutside(steps) ? "secondary" : "default"} disabled={busy} onClick={() => void ask(automatic ? nextAction(steps, job) : "create")}>{fill(start)}</Button></div>}
      {!automatic && !byHand && linked && !connected && <p className="m-0 text-[12.5px] leading-[1.7] text-t3">{fill("The panel cannot do the rest by itself yet.")}</p>}
      {allDone && !byHand && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px] leading-[1.7] text-t2">
          <span>{fill("What is left: in Features, switch on VStream video and send the file to the server.")}</span>
          {opensFeatures && <TextLink to={`/clients/${client.id}?tab=features`}>{fill("Features")}</TextLink>}
        </div>
      )}
      {data.old_key && <OldKey oldKey={data.old_key} manages={manages} busy={busy} when={when} fill={fill} confirm={() => void send(() => forget({ clientId: client.id, version }))} />}
      {lostRequest}
      {notice}
      {(job || linked) && (
        <div className="flex flex-col gap-3 border-t border-line pt-3.5">
          <div className="flex flex-wrap items-center gap-2.5">
            {job && !told && (
              <>
                <span className="text-[12.5px] font-medium text-t2">{fill(ACTION_TEXT[job.action])}</span>
                <StatusBadge tone={JOB_TONE[job.state]} dot>{fill(STATE_TEXT[job.state])}</StatusBadge>
                <span className="text-[12px] text-t3">{when(job.finished_at ?? job.created_at)}</span>
              </>
            )}
            {linked && <span className="ms-auto flex flex-wrap gap-2">{button("check", "Check settings")}{button("apply", "Apply settings")}</span>}
          </div>
          {outcome.said.length > 0 && job && <p className={cn("m-0 text-[12.5px] leading-[1.7]", job.state === "unknown" ? "text-warn-text" : "text-bad")}>{[...outcome.said, ...(has ? outcome.next.filter((text) => starts || byHand || !text.includes("{button}")) : [])].map((text) => fill(text, { button: fill(start) })).join(" ")}{job.state === "failed" && <Code code={unknownFailure(job.failure_code)} />}</p>}
          {found && (found.library_id ? (
            <div className="flex flex-col items-start gap-2 text-[12.5px] leading-[1.7] text-t2">
              <span>{fill("Its number is below.")}{manages && ` ${fill("Check in VStream that it is this client's, then link it.")}`}</span>
              <SelectableValue value={found.library_id} label="Library number" />
              {manages && (
                <Button type="button" size="compact" variant="secondary" disabled={busy}
                  onClick={() => void send(() => link({ clientId: client.id, libraryId: found.library_id!, version }))}>{fill("Link this library")}</Button>
              )}
            </div>
          ) : <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill("There is more than one with this name.")}{has && ` ${fill("Leave one of them with it in VStream, then press {button}.", { button: fill(start) })}`}</p>)}
          {noButton && <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill(noButton)}</p>}
          {/* only of the library that is linked now: a create may have read another client's */}
          {job && linked && job.library_id === data.library_id && job.settings.length > 0 && <Settings rows={job.settings} before={job.settings_before} fill={fill} />}
        </div>
      )}
      <ConfirmAction open={rotating} onOpenChange={setRotating} title={fill("Make a new key for this library?")} confirmLabel="Make a new key" success="Asked for. When the panel is ready, an Owner pastes the new key here." version={version}
        description={<p className="m-0">{fill("An Owner makes the new key in VStream and pastes it here. The panel then puts it on the client's servers, and the site's API restarts, for about a minute. After that, the old key has to be deleted in VStream: the panel reminds you.")}</p>}
        run={async (seen) => {
          setRefused(null);
          const result = await once(() => request({ clientId: client.id, action: "rotate", version: seen }));
          const error = result ? result.error : { code: "job_active", status: 409 };
          if (error) setRotating(false); // the card says it: a question can be taken away by the next read
          setRefused(error ? { error, seen: shown } : null);
          return { error };
        }} />
    </>, menu || undefined);
}

/** After a lost answer: the page reads first, and only what it reads gives a button back. */
function LostRequest({ held, readAgain, fill }: { held: HeldRequest; readAgain: () => void; fill: FilledText }) {
  return held.state === "unread" ? (
    <div role="alert" className="flex flex-col items-start gap-2 text-[12.5px] leading-[1.7] text-warn-text">
      <p className="m-0">{fill("It is not known whether it was sent, and the library could not be read again.")}</p>
      <Button type="button" size="compact" variant="secondary" onClick={readAgain}>{fill("Read again")}</Button>
    </div>
  ) : <p role="status" className="m-0 text-[12.5px] leading-[1.7] text-warn-text">{fill("It is not known whether it was sent. Reading again…")}</p>;
}

const refusalOf = (error: unknown, fill: FilledText): string => {
  const code = (error as { code?: string } | null)?.code ?? "";
  const text = REFUSAL_TEXT[code] ?? WAITING_TEXT[code]?.[1];
  return text ? fill(text) : describeApiError(error);
};

/** Of a pasted key: what became of it, and that it has to be pasted again. Who is no Owner any more is not asked to. */
const keyRefusalOf = (error: unknown, field: boolean, fill: FilledText): string => {
  const code = (error as { code?: string }).code ?? "";
  const text = isLost(error) ? fill(KEY_UNSURE) : KEY_NOT_SENT[code] ? fill(KEY_NOT_SENT[code]) : refusalOf(error, fill);
  return code === "owner_required" ? text : `${text} ${fill(field ? KEY_AGAIN : KEY_ASKED_AGAIN)}`;
};

const MARK = "flex size-[22px] flex-none items-center justify-center rounded-full";
/** The step's number until something happened to it; a wait is a clock, never a fault. */
function Mark({ n, state }: { n: number; state: ShownStep["state"] }) {
  if (state === "running") return <Loader2 aria-hidden="true" className="size-[22px] flex-none animate-spin text-primary-text motion-reduce:animate-none" />;
  const [look, Icon] = state === "done" ? ["bg-success text-surface", Check] as const : state === "failed" ? ["bg-bad-tint text-bad", X] as const
    : state === "unknown" ? ["bg-warn-tint text-warn-text", CircleHelp] as const : state === "waiting" || state === "queued" ? ["bg-soft text-t2", Clock] as const : ["bg-soft text-[12px] font-semibold text-t2", null] as const;
  return <span aria-hidden="true" className={cn(MARK, look)}>{Icon ? <Icon strokeWidth={2} className="size-3" /> : n}</span>;
}

/** What a step or a server's part of it is at: a badge, and for a wait what it waits for. */
function StepBadge({ state, code, done, fill }: { state: ShownStep["state"]; code: string; done?: string; fill: FilledText }) {
  if (state === "none") return null;
  return <StatusBadge tone={STEP_TONE[state]} dot>{fill(state === "waiting" ? waitingFor(code)[0] : (state === "done" && done) || STATE_TEXT[state])}</StatusBadge>;
}

function Step({ n, step, badge, when, fill, children }: { n: number; step: ShownStep; badge?: ReactNode; when: (value: string) => string; fill: FilledText; children: ReactNode }) {
  const current = step.state === "running" || step.state === "queued";
  return (
    <li aria-current={current ? "step" : undefined} className={cn("flex gap-3 py-3", n > 1 && "border-t border-line")}>
      <Mark n={n} state={step.state} />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex min-h-[22px] flex-wrap items-center gap-x-2.5 gap-y-1">
          <h3 className="m-0 text-[13.5px] font-medium text-t1">{fill(STEP_TEXT[step.name][0])}</h3>
          {badge ?? <StepBadge state={step.state} code={step.failure_code} fill={fill} />}
          {step.at && step.state !== "none" && step.state !== "waiting" && <span className="text-[12px] text-t3">{when(step.at)}</span>}
        </div>
        <div className="flex flex-col gap-1 text-[12.5px] leading-[1.7] text-t3">{children}</div>
      </div>
    </li>
  );
}

/** The code of a failure that has no words here, small beside the sentence. */
function Code({ code }: { code: string }) {
  return code ? <bdi dir="ltr" className="ms-1.5 break-all font-mono text-[11.5px] text-t3">{code}</bdi> : null;
}

/** The only end that asks for somebody at once. */
function SiteDown({ children, fill }: { children: ReactNode; fill: FilledText }) {
  return (
    <div role="alert" className="flex items-start gap-2.5 rounded-lg border border-bad bg-bad-tint px-3.5 py-3 text-[13px] leading-[1.7] text-bad">
      <TriangleAlert aria-hidden="true" strokeWidth={2} className="mt-[3px] size-4 flex-none" />
      <div className="min-w-0"><p className="m-0 font-semibold">{fill(SITE_MAY_BE_DOWN)}</p>{children}</div>
    </div>
  );
}

/** What a step says now: why it stopped, what it waits for, or what it does. */
function said(state: ShownStep["state"], code: string, atServer: boolean): { text: string; look?: string } | null {
  // the values were taken back and the site runs: told as a warning, not as a loss
  if (state === "failed") return { text: failureText(code, atServer), look: code === "rolled_back" ? "text-warn-text" : "text-bad" };
  if (state === "unknown") return { text: unsureText(code), look: "text-warn-text" };
  if (state === "waiting") return { text: waitingFor(code)[1] };
  return null;
}

/** The client's servers, each with its own state: all of them get the library's values. */
function Servers({ rows, step, when, fill }: { rows: LibraryServer[]; /** The step above them: its reason is not said twice. */ step: ShownStep; when: (value: string) => string; fill: FilledText }) {
  if (!rows.length) return null;
  const stopped = stoppedAtOne(rows);
  return (
    <ul aria-label={fill("Servers")} className="m-0 mt-1 flex list-none flex-col rounded-lg border border-line p-0">
      {rows.map((row) => {
        const text = row.state === step.state && row.failure_code === step.failure_code ? null : said(row.state, row.failure_code, true);
        const state = row.state === "waiting" && !row.failure_code ? "none" : row.state;
        return (
          <li key={row.server} className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 border-t border-line px-3 py-2 first:border-t-0">
            <bdi className="break-all font-mono text-[12px] text-t1">{row.label}</bdi>
            {state === "none" && stopped ? <StatusBadge tone="neutral" dot>{fill("Not reached yet · state")}</StatusBadge> : <StepBadge state={state} code={row.failure_code} fill={fill} />}
            {row.at && state === "done" && <span className="text-[12px]">{when(row.at)}</span>}
            {text && state === "failed" && leavesSiteDown(row.failure_code) ? <div className="w-full"><SiteDown fill={fill}>{fill(text.text)}</SiteDown></div> : text && state !== "none" && <span className={cn("w-full", text.look)}>{fill(text.text)}{state === "failed" && <Code code={unknownFailure(row.failure_code)} />}</span>}
          </li>
        );
      })}
    </ul>
  );
}

const NOTE = "m-0 rounded-lg bg-soft px-3.5 py-3 text-[12.5px] leading-[1.7] text-t2";
/** What the job cannot get by itself, in words. */
function Needs({ what, fill }: { what: string; fill: FilledText }) {
  return <p role="status" className={NOTE}>{fill(NEEDS_TEXT[what] ?? NEEDS_OTHERWISE)}</p>;
}

/** After a new key, until a person says that the old one is deleted: only VStream's dashboard deletes a key. */
function OldKey({ oldKey, manages, busy, confirm, when, fill }: { oldKey: NonNullable<VideoLibrary["old_key"]>; manages: boolean; busy: boolean; confirm: () => void; when: (value: string) => string; fill: FilledText }) {
  return (
    <div role="note" className="flex flex-col items-start gap-2 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.7] text-t2">
      <p className="m-0 font-medium text-t1">{fill("Delete the library's old key in VStream")}</p>
      <p className="m-0">
        {oldKey.last4 && `${fill("It ends in {last4}.", { last4: oldKey.last4 })} `}
        {fill("The library has a new key since {when}, but the old one still opens it. Only VStream's dashboard can delete it.", { when: when(oldKey.since) })}
      </p>
      {manages && <Button type="button" size="compact" variant="secondary" disabled={busy} onClick={confirm}>{fill("I deleted the old key")}</Button>}
    </div>
  );
}

/** Each setting, what it should be and what VStream has. An object is told by the options of it that differ. */
function Settings({ rows, before, fill }: { rows: LibrarySetting[]; before: LibrarySetting[]; fill: FilledText }) {
  const { language } = useT();
  const label = (name: string) => fill(SETTING_TEXT[name] ?? name);
  const value = (of: unknown): ReactNode => typeof of === "boolean" ? fill(of ? "Yes · state" : "No · state")
    : of === null || of === undefined || of === "" ? "—"
      : Array.isArray(of) ? of.map((item, index) => <bdi key={index} dir="ltr" className="me-3 inline-block max-w-full [overflow-wrap:anywhere]">{String(item)}</bdi>)
        : <bdi className="[overflow-wrap:anywhere]">{String(of)}</bdi>;
  const word = (of: unknown): ReactNode => Array.isArray(of) ? of.map((item) => fill(CONTROL_TEXT[String(item)] ?? String(item))).join(language === "ar" ? "، " : ", ")
    : typeof of === "boolean" ? fill(of ? "On · state" : "Off · state") : value(of);
  const isObject = (of: unknown) => of !== null && typeof of === "object" && !Array.isArray(of);
  const fixed = before.filter((row) => row.state !== "same" && rows.find((now) => now.name === row.name)?.state === "same");
  const wrong = rows.filter((row) => row.state !== "same");
  return (
    <div className="flex flex-col gap-2 text-[12.5px]">
      {fixed.length > 0 && <p className="m-0 leading-[1.7] text-t2">{fill("Put right: {list}.", { list: fixed.map((row) => label(row.name)).join(language === "ar" ? "، " : ", ") })}</p>}
      <details open={wrong.length > 0} className="rounded-xl border border-line">
        <summary className="cursor-pointer px-3.5 py-2.5 text-t2">
          {wrong.length === 0 ? fill("Every setting is as it should be") : fill("Settings that need a look: {n} of {all}", { n: wrong.length, all: rows.length })}
        </summary>
        <ul className="m-0 list-none border-t border-line p-0">
          {rows.map((row) => (
            <li key={row.name} className="flex flex-col gap-1 border-t border-line px-3.5 py-2.5 first:border-t-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="text-t1">{label(row.name)}</span>
                <StatusBadge tone={SETTING_TONE[row.state]} dot className="ms-auto">{fill(SETTING_STATE[row.state])}</StatusBadge>
              </div>
              {row.state === "differs" && (isObject(row.wanted) ? (
                <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-t3">
                  {differingOptions(row.wanted, row.found).map((option) => (
                    <li key={option.name} className="flex flex-wrap gap-x-5 gap-y-0.5">
                      <span className="text-t2">{OPTION_TEXT[option.name] ? fill(OPTION_TEXT[option.name]!) : <bdi className="break-all">{option.name}</bdi>}</span>
                      <span>{fill("Should be:")} {word(option.wanted)}</span><span>{fill("In VStream:")} {word(option.found)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="flex flex-wrap gap-x-5 gap-y-0.5 text-t3"><span>{fill("Should be:")} {value(row.wanted)}</span><span>{fill("In VStream:")} {value(row.found)}</span></span>
              ))}
              {row.state === "differs" && !row.applied && <span className="text-t3">{fill("The panel only shows this one. Change it in VStream.")}</span>}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
