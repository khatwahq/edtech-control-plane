import { ArrowRight, Check, Clock, Info, Lock, Redo2, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { SeverityBadge } from "@/components/ui/severity-badge";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Mono, Soon } from "@/features/finance/expenses/bits";
import { LoadingLine } from "@/features/finance/expenses/states";
import { useT } from "@/i18n";
import { formatClock } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CANCELLABLE_STATES, FINAL_STATES, RECONCILABLE_STATES, STATE_INFO, describeCodeIn, stateIn, warningIn } from "./codes";
import { DeploymentDetails } from "./DeploymentDetails";
import { type Deployment, useCancelDeploymentMutation, useConfirmDeploymentMutation, useGetDeploymentQuery, useReconcileDeploymentMutation, useRunDeploymentMutation } from "./deploymentsApi";
import { ApproverSessionNote, AskAgain, LiveConfirmForm, LiveSiteNote, SecondPerson } from "./LiveApproval";
import { ENDED_ASK_AGAIN, POLL_MS, UNCLEAR_POLL_MS, asksAgain, awaitsApproval, permissionFor, raisedAlert, timeLeft, useDeployErrorText, useLiveErrorText, useNow, useSendOnce } from "./logic";
import { NewDeployment } from "./NewDeployment";
import { DeploymentStateBadge, Note } from "./parts";
import { plainSteps, tookText } from "./progress";

/** The waiting states in which the requester's session must stay live until the ssh-worker claims the run (#60). */
const SESSION_MATTERS = new Set(["awaiting_confirmation", "approved", "queued"]);
const ASKING = new Set(["dry_running", "awaiting_confirmation", "approved"]);
const RUNNING = new Set(["queued", "running", "verifying"]);
/** Ends after which asking for the same release again makes sense. */
const AGAIN = new Set(["verified_rolled_back", "dry_run_failed", "expired", "cancelled", "failed_nothing_changed", "blocked_by_migration_gate", "failed_after_migrate"]);

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid min-h-[39px] items-center gap-x-4 gap-y-1 border-b border-line py-2 last:border-0 sm:grid-cols-[116px_minmax(0,1fr)]">
      <dt className="text-[13px] text-t3">{term}</dt>
      <dd className="m-0 flex min-w-0 flex-wrap items-center gap-2 text-[13.5px] font-medium text-t1">{children}</dd>
    </div>
  );
}

/** What is about to happen, one line each (Screen 24). The second person also reads who asked, and for which client. */
function Summary({ row, approves }: { row: Deployment; approves: boolean }) {
  const fill = useFilledBoardText();
  return (
    <dl aria-label={approves ? fill("What you approve") : undefined} className="m-0 rounded-xl border border-line-panel px-[18px] py-1">
      {approves && (
        <>
          <Row term={fill("Asked by · section")}><bdi className="min-w-0 break-words font-sans">{row.requested_by_name ? `${row.requested_by_name} (${row.requested_by})` : row.requested_by}</bdi></Row>
          <Row term={fill("Live client · section")}><bdi className="min-w-0 break-words font-sans">{`${row.client_name} (${row.client_slug})`}</bdi></Row>
        </>
      )}
      <Row term={fill("Release")}>
        {row.kind === "update" && row.from_version && <><Mono className="text-[13px] font-normal text-t3">{row.from_version}</Mono><ArrowRight aria-label={fill("changes to")} strokeWidth={1.75} className="size-3 text-t3 rtl:-scale-x-100" /></>}
        <Mono className="text-[13px] font-semibold">{row.tag}</Mono>
        {row.kind !== "update" && <StatusBadge>{fill(row.kind === "first" ? "First deploy" : "A check of an unclear deployment")}</StatusBadge>}
      </Row>
      <Row term={fill("Server")}><Mono className="max-w-full truncate text-[13px]">{row.server_label}</Mono></Row>
      <Row term={fill("Stage")}><StatusBadge dot tone={row.stage === "live" ? "ok" : "warn"}>{fill(row.stage === "live" ? "Live" : "UAT")}</StatusBadge></Row>
      <Row term={fill("Safety check")}>
        {row.state === "dry_running" ? <StatusBadge dot tone="blue">{fill("Running now")}</StatusBadge> : <StatusBadge dot tone={row.backup_unverified_no_agent ? "warn" : "ok"}>{fill(row.backup_unverified_no_agent ? "Passed, with a warning" : "Passed automatically")}</StatusBadge>}
      </Row>
      {row.kind === "update" && (
        <Row term={fill("If it goes wrong")}>
          <span className="font-normal leading-[1.65]">{row.from_version ? fill("The app goes back to {tag} by itself. The data is never put back automatically.", { tag: row.from_version }) : fill("The app goes back to the version before it by itself. The data is never put back automatically.")}</span>
        </Row>
      )}
      {row.reason && <Row term={fill("Reason")}><span dir="auto" className="block w-fit max-w-full break-words font-normal leading-[1.65]">{row.reason}</span></Row>}
    </dl>
  );
}

function Countdown({ until, now }: { until: string | null; now: Date }) {
  const fill = useFilledBoardText();
  const left = timeLeft(until, now);
  if (!left) return <p role="alert" className="m-0 text-[13px] leading-[1.65] text-bad">{fill("The 30 minutes after the dry-run have passed. Ask for the deployment again.")}</p>;
  return (
    <p className="m-0 flex items-center gap-2 text-[13px] text-t2">
      <Clock aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none text-t3" />
      <span>{fill("Until {time}, Cairo time.", { time: formatClock(until!) })} <span aria-label={fill("{left} left", { left })} className="font-semibold text-t1">{fill("{left} left", { left })}</span></span>
    </p>
  );
}

function CancelButton({ row }: { row: Deployment }) {
  const fill = useFilledBoardText();
  const errorText = useDeployErrorText();
  const [open, setOpen] = useState(false);
  const [cancel, cancelling] = useCancelDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  return (
    <AlertDialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
      <AlertDialogTrigger asChild><Button type="button" variant="ghost">{fill("Cancel deployment")}</Button></AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{fill("Cancel this deployment?")}</AlertDialogTitle>
        <AlertDialogDescription>{fill("It ends before its run: nothing changes on {server}. To deploy later, ask for it again.", { server: row.server_label })}</AlertDialogDescription>
        <FormError message={error ? errorText(error) : null} />
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Keep it")}</Button></AlertDialogCancel>
          <Button variant="destructive" disabled={cancelling.isLoading} onClick={async () => {
            const result = await cancel(row.id);
            if (result.error) setError(result.error);
            else {
              setOpen(false);
              toast.success(fill("Deployment cancelled. Nothing changed on the server."));
            }
          }}>{fill("Cancel deployment")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** The two steps a person takes (a live client is confirmed in LiveConfirmForm): confirm with the client's short name and a fresh code, then start the run. */
function Act({ row, now, cancel }: { row: Deployment; now: Date; cancel: ReactNode }) {
  const fill = useFilledBoardText();
  const errorText = useDeployErrorText();
  const liveErrorText = useLiveErrorText(row.approval_rule === "single_holder" ? "run_alone" : "run");
  const [typed, setTyped] = useState("");
  const [confirm] = useConfirmDeploymentMutation();
  const [run] = useRunDeploymentMutation();
  const [busy, send] = useSendOnce();
  const [error, setError] = useState<unknown>(null);
  const expired = !timeLeft(row.confirm_until, now);
  const confirmed = row.state === "approved";
  const liveRun = confirmed && row.stage === "live";
  const again = liveRun && asksAgain((error as { code?: string } | null)?.code);
  const ready = !expired && !again && (confirmed || typed.trim() === row.client_slug);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setError(null);
    const result = await send(() => (confirmed ? run(row.id) : confirm({ id: row.id, confirm: typed.trim() })));
    if (!result) return;
    if (result.error) setError(result.error);
    else toast.success(fill(confirmed ? "The run is queued." : "Confirmed. Start the run when you are ready."));
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      {!confirmed && (
        <Field label={fill("Type {slug} to confirm", { slug: row.client_slug })} hint={fill("The client's short name, exactly. It then asks for a new code.")}>
          <Input dir="ltr" className="font-mono rtl:text-end" value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
        </Field>
      )}
      {row.approved_by && <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("Approved by {name}.", { name: row.approved_by })}</p>}
      {confirmed && !again && <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("Confirmed. Nothing runs until you start it.")}</p>}
      {!again && <Countdown until={row.confirm_until} now={now} />}
      {again ? <AskAgain row={row} text={liveErrorText(error)} /> : <FormError message={!error ? null : liveRun ? liveErrorText(error) : errorText(error)} />}
      <div className="flex flex-wrap items-center justify-end gap-2.5">{cancel}{!again && <Button type="submit" variant="dangerConfirm" loading={busy} disabled={!ready}>{fill(confirmed ? "Start the run" : "Confirm deployment")}</Button>}</div>
    </form>
  );
}

/**
 * Before the run (Screen 24): what will happen, then the confirmation of whoever asked for it. A live client also needs
 * a second person, or an Owner's written reason (rule 11); its reconcile needs no new approval (backend
 * approval.needs_approval).
 */
function Asking({ row, mayAct, approves }: { row: Deployment; mayAct: boolean; approves: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const now = useNow(row.state !== "dry_running");
  const cancel = mayAct && <CancelButton row={row} />;
  const live = row.stage === "live";
  const mine = Boolean(me && me.email === row.requested_by);
  const who = row.requested_by_name || row.requested_by;
  const unchecked = live && row.state === "awaiting_confirmation" && row.server_verified === false;
  const waits = awaitsApproval(row);
  const countdown = <Countdown until={row.confirm_until} now={now} />;
  return (
    <>
      <h2 className="m-0 text-[20px] font-semibold leading-[1.5] text-t1 en:tracking-[-0.02em]">{fill("Deploy {tag} to {client}?", { tag: row.tag, client: row.client_name })}</h2>
      <Summary row={row} approves={approves} />
      {row.backup_unverified_no_agent && <Note icon={TriangleAlert}>{warningIn("backup_unverified_no_agent", language, row.kind === "first")}</Note>}
      {live && SESSION_MATTERS.has(row.state) && <LiveSiteNote>{fill("The run changes what {client}'s users see.", { client: row.client_name })}</LiveSiteNote>}
      {row.state === "dry_running" && <Note icon={Info} tone="plain">{fill("A dry-run is on the server now. It changes nothing. When it passes, you confirm here.")}</Note>}
      {SESSION_MATTERS.has(row.state) && <SessionNote />}
      {SESSION_MATTERS.has(row.state) && row.approval_rule === "second_person" && <ApproverSessionNote />}
      {waits ? <SecondPerson row={row} now={now} approves={approves} countdown={countdown} cancel={cancel} />
        : mine && row.state !== "dry_running" && !unchecked ? (
          live && row.kind !== "reconcile" && row.state === "awaiting_confirmation" ? <LiveConfirmForm row={row} now={now} countdown={countdown} cancel={cancel} />
            : <Act key={row.state} row={row} now={now} cancel={cancel} />
        ) : (
        <>
          {unchecked ? <FormError message={describeCodeIn("server_release_unverified", language)} /> : row.state !== "dry_running" && <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill(row.state === "approved" ? "Confirmed. Only {who}, who asked for it, can start the run." : "Only {who}, who asked for it, can confirm it.", { who })}</p>}
          {cancel && <div className="flex justify-end">{cancel}</div>}
        </>
      )}
    </>
  );
}

function SessionNote() {
  const fill = useFilledBoardText();
  return <Note icon={Info} tone="plain">{fill("Keep this page open until the run starts. The requester's session must stay open until then, or the server refuses the run.")}</Note>;
}

const STEP_WORDS = {
  copy: { later: "Safety copy", now: "Taking a safety copy", done: "Safety copy taken" },
  ready: { later: "New version ready", now: "Getting the new version ready", done: "New version is ready" },
  update: { later: "Update of the platform", now: "Updating the platform", done: "Platform updated" },
  check: { later: "A check that everything works", now: "Checking everything works", done: "Everything works" },
};
const STEP_STATE = { done: "Step done", now: "Step under way", later: "Step not started" };

/** While it runs (Screen 25): four plain steps, each from what the server reported. */
function Running({ row, cancel }: { row: Deployment; cancel: ReactNode }) {
  const fill = useFilledBoardText();
  return (
    <>
      <div className="flex flex-wrap items-center gap-2.5">
        <h2 className="m-0 text-[15px] font-semibold text-t1">{fill("Deploying {tag} to {client}", { tag: row.tag, client: row.client_name })}</h2>
        <DeploymentStateBadge row={row} />
      </div>
      <ol aria-label={fill("Steps of the deployment")} className="m-0 flex list-none flex-col gap-3.5 p-0">
        {plainSteps(row).map((step) => (
          <li key={step.id} aria-current={step.status === "now" ? "step" : undefined} className={cn("flex items-center gap-3 text-[14px]", step.status === "now" ? "font-semibold text-t1" : step.status === "done" ? "font-medium text-t1" : "text-t3")}>
            {step.status === "done" ? <span className="flex size-5 flex-none items-center justify-center rounded-full bg-success text-surface"><Check aria-hidden="true" strokeWidth={2.5} className="size-3" /></span>
              : <span aria-hidden="true" className={cn("size-5 flex-none rounded-full", step.status === "now" ? "animate-spin border-2 border-primary border-t-transparent motion-reduce:animate-none" : "border border-line-panel")} />}
            <span>{fill(STEP_WORDS[step.id][step.status])}<span className="sr-only">: {fill(STEP_STATE[step.status])}</span></span>
          </li>
        ))}
      </ol>
      {row.state === "queued" && row.stage === "live" && <LiveSiteNote>{fill("The run changes what {client}'s users see.", { client: row.client_name })}</LiveSiteNote>}
      {row.state === "queued" && row.approval_rule === "second_person" && <ApproverSessionNote />}
      {row.state === "queued" ? <SessionNote /> : <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{fill(row.state === "verifying" ? "The panel waits up to 10 minutes for the server to say it runs the new version." : "You can leave this page: the run goes on by itself.")}</p>}
      {cancel && <div className="flex justify-end">{cancel}</div>}
    </>
  );
}

const PANEL = {
  ok: { box: "bg-ok-tint", icon: "text-ok-text", title: "text-t1", Icon: Check },
  bad: { box: "bg-bad-tint", icon: "text-bad", title: "text-bad", Icon: TriangleAlert },
  neutral: { box: "bg-soft", icon: "text-t3", title: "text-t1", Icon: Info },
};

/** Results that say "unknown until reconciled": no longer true once the deployment is settled. */
const UNCLEAR = new Set(["interrupted_after_switch", "lost", "no_result", "result_disagrees", "unexpected_exit", "worker_error"]);

/** How it ended (Screen 25): in one sentence, what it means for the client, and the next thing to do. */
function Ended({ row, mayAct }: { row: Deployment; mayAct: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const good = row.state === "verified";
  const back = row.state === "verified_rolled_back";
  const tone = good ? "ok" : back ? "bad" : STATE_INFO[row.state]?.tone === "neutral" ? "neutral" : "bad";
  const look = PANEL[tone];
  const took = tookText(row, language);
  const before = row.running_version || row.from_version;
  const alert = raisedAlert(row);
  const why = row.refusal || (row.state === "dry_run_failed" ? row.dry_run_result : row.result);
  const title = good ? fill("{client} is on {tag}", { client: row.client_name, tag: row.running_version || row.tag })
    : back ? (before ? fill("The update did not work, so we went back to {tag}", { tag: before }) : fill("The update did not work, so we went back to the version before it"))
      : fill(STATE_INFO[row.state]?.label ?? row.state);
  return (
    <>
      <div role={tone === "bad" ? "alert" : "status"} className={cn("flex flex-wrap items-start gap-3.5 rounded-[10px] p-4", look.box)}>
        <span aria-hidden="true" className={cn("flex size-8 flex-none items-center justify-center", look.icon)}><look.Icon strokeWidth={1.75} className="size-4" /></span>
        <div className="flex min-w-[200px] flex-1 flex-col gap-1.5">
          <h2 className={cn("m-0 text-[15px] font-semibold leading-[1.5]", look.title)}>{title}</h2>
          <p className="m-0 text-[13px] leading-[1.65] text-t2">
            {good ? [fill("Checked and working"), took && fill("took {time}", { time: took })].filter(Boolean).join(" · ")
              : back ? [took && fill("It took {time}.", { time: took }), fill("Only the app went back. The database was not restored.")].filter(Boolean).join(" ") : stateIn(row.state, language)}
          </p>
          {why && !(good && why === "deployed") && !(back && why === "rolled_back") && <p className="m-0 text-[13px] leading-[1.65] text-t2">{row.state === "reconciled" && UNCLEAR.has(why) ? fill("At first it was not clear how the run ended.") : describeCodeIn(why, language)}</p>}
          {alert && <p className="m-0 flex items-center gap-2 text-[12.5px] text-t2">{fill("An alert was raised:")} <SeverityBadge severity={alert}>{fill(alert === "critical" ? "Critical" : "Warning")}</SeverityBadge></p>}
        </div>
        {good ? <Button asChild size="compact" variant="secondary"><Link to={`/clients/${encodeURIComponent(row.client)}`}>{fill("Open client")}<ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 rtl:-scale-x-100" /></Link></Button>
          : mayAct && row.kind !== "reconcile" && AGAIN.has(row.state) && <NewDeployment paused={false} again={{ client: row.client, release: row.release }} />}
      </div>
      {row.stage === "live" && asksAgain(row.refusal) && <AskAgain row={row} text={fill(ENDED_ASK_AGAIN)} />}
      {row.reconciles && <Link className="w-fit text-[13px] font-medium text-primary-text hover:underline" to={`/deployments/${encodeURIComponent(row.reconciles)}`}>{fill("The deployment this one checks")}</Link>}
      {mayAct && RECONCILABLE_STATES.has(row.state) && row.kind !== "reconcile" && <Reconcile row={row} />}
      {(back || row.state === "failed_after_migrate") && <RestoreApart />}
    </>
  );
}

function RestoreApart() {
  const fill = useFilledBoardText();
  return (
    <div className="flex flex-wrap items-start gap-3.5 rounded-[10px] border border-dashed border-bad p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-lg bg-bad-tint text-bad"><Lock strokeWidth={1.75} className="size-3.5" /></span>
      <div className="flex min-w-[200px] flex-1 flex-col gap-1.5">
        <h3 className="m-0 text-[14.5px] font-semibold text-t1">{fill("A database restore is a separate action")}</h3>
        <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("Going back never restores the database. Restore it only if the data looks wrong: it replaces any newer data.")}</p>
      </div>
      <Soon><Button size="compact" variant="secondary" disabled><Redo2 aria-hidden="true" strokeWidth={1.75} className="size-3" />{fill("Ask for a restore…")}</Button></Soon>
    </div>
  );
}

function Reconcile({ row }: { row: Deployment }) {
  const fill = useFilledBoardText();
  const errorText = useDeployErrorText();
  const [reconcile, reconciling] = useReconcileDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const navigate = useNavigate();
  return (
    <div className="grid justify-items-start gap-3">
      <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("The panel can ask the server again: a dry-run of {tag} first, and a real one only to finish what was left half done. It asks for a new code.", { tag: row.tag })}</p>
      <FormError message={error ? errorText(error) : null} />
      <Button type="button" disabled={reconciling.isLoading} onClick={async () => {
        setError(null);
        const result = await reconcile(row.id);
        if (result.error) setError(result.error);
        else {
          toast.success(fill("Asked. The dry-run is starting."));
          navigate(`/deployments/${encodeURIComponent(result.data.id)}`);
        }
      }}>{fill("Ask the server again")}</Button>
    </div>
  );
}

function Body({ row }: { row: Deployment }) {
  const me = useMe();
  const mayAct = hasPermission(me, permissionFor(row.stage));
  const approves = awaitsApproval(row) && row.requested_by !== me?.email && hasPermission(me, "deploy.approve");
  return (
    <>
      <div className={cn("flex min-w-0 flex-col gap-5 rounded-xl border border-line p-[26px] max-[760px]:p-4", ASKING.has(row.state) ? "max-w-[814px]" : "max-w-[914px]")}>
        {ASKING.has(row.state) ? <Asking row={row} mayAct={mayAct} approves={approves} />
          : RUNNING.has(row.state) ? <Running row={row} cancel={mayAct && CANCELLABLE_STATES.has(row.state) && <CancelButton row={row} />} />
            : <Ended row={row} mayAct={mayAct} />}
      </div>
      {/* keyed: the second person's plan is open for them, the rest stays closed until asked for */}
      <DeploymentDetails key={approves ? "plan" : "closed"} row={row} open={approves} />
    </>
  );
}

/**
 * One deployment (Screens 24 and 25; design/phase-3.md §5.1): what will happen and the typed confirmation with its
 * countdown, four plain steps while it runs, then how it ended and what to do next. The checks and deploy.sh's own steps
 * are under Technical details. Polls every 5 seconds until the deployment is final.
 */
export function DeploymentPage() {
  const { id = "" } = useParams();
  const fill = useFilledBoardText();
  const [final, setFinal] = useState(false);
  const [unclear, setUnclear] = useState(false);
  // Waiting and running states poll every 5 s even in a background tab (the requester's session must stay live until
  // the run is claimed). An unclear end (unknown, needs human) may never move by itself: poll slowly, and only while
  // the tab is in front, so a forgotten tab does not keep a session alive for ever.
  const query = useGetDeploymentQuery(id, {
    pollingInterval: final ? 0 : unclear ? UNCLEAR_POLL_MS : POLL_MS,
    skipPollingIfUnfocused: unclear,
  });
  const row = query.currentData;
  const isFinal = Boolean(row && FINAL_STATES.has(row.state));
  if (isFinal !== final) setFinal(isFinal);
  const isUnclear = Boolean(row && RECONCILABLE_STATES.has(row.state));
  if (isUnclear !== unclear) setUnclear(isUnclear);

  return (
    <div className="flex min-w-0 flex-col gap-6 [line-height:normal]">
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{fill(row && ASKING.has(row.state) ? "Deploy · state" : row && RUNNING.has(row.state) ? "Deploying" : "Deployment · section")}</h1>
        {row && <Mono className="max-w-full truncate text-[13px] text-t3">{row.server_label}</Mono>}
        <Link to="/deployments" className="ms-auto text-[13px] font-medium text-t2 hover:text-t1 hover:underline">{fill("All deployments")}</Link>
      </div>
      {query.isError && !row ? <QueryError title={fill("Could not load this deployment")} error={query.error} retry={query.refetch} />
        : !row ? <LoadingLine>{fill("Loading the deployment")}</LoadingLine> : <Body row={row} />}
      {row && !isFinal && <p className="m-0 text-[12px] text-t3">{fill(isUnclear ? "Updates every 30 seconds while this page is in front" : "Updates every 5 seconds")}</p>}
    </div>
  );
}
