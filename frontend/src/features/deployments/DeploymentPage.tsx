import { CheckCircle2, ChevronRight, CircleDashed, Clock, Info, MinusCircle, TriangleAlert, XCircle } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { PageHeader } from "@/components/crm/PageHeader";
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { SeverityBadge } from "@/components/ui/severity-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { formatExact } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { CANCELLABLE_STATES, FINAL_STATES, RECONCILABLE_STATES, STATE_INFO, WARNING_TEXT, describeCode, describeRowCode } from "./codes";
import { LiveGateNote } from "./DeployDialog";
import {
  type Deployment,
  useCancelDeploymentMutation,
  useConfirmDeploymentMutation,
  useGetDeploymentQuery,
  useReconcileDeploymentMutation,
  useRerunDeploymentMutation,
  useRunDeploymentMutation,
} from "./deploymentsApi";
import { POLL_MS, UNCLEAR_POLL_MS, deployErrorText, permissionFor, raisedAlert, timeLeft, useNow } from "./logic";
import { DeploymentStateBadge, StepList } from "./parts";

/** FINDING-10: the dry_run_result of a deployment an Owner ran again: it had no dry-run, on purpose. */
const RERUN = "rerun";

/** The waiting states in which the requester's session must stay live until the ssh-worker claims the run (#60). */
const SESSION_MATTERS = new Set(["awaiting_confirmation", "approved", "queued"]);

/**
 * The pre-checks of WORKFLOWS.md §2.2 as a checklist (deployments.prechecks, in its order). A deployment exists only
 * once every check passed at the request; a later refusal (at confirmation, at the run, or the worker's re-check) is
 * recorded in `refusal` and marks its own line.
 */
const CHECKS: {
  name: string;
  codes: string[];
  skip?: (row: Deployment) => string | null;
  /** A pre-check warning the deployment went ahead with: shown instead of a pass (GAP 9). */
  warn?: (row: Deployment) => string | null;
}[] = [
  { name: "The client may receive updates", codes: ["client_archived", "client_suspended", "support_ended_policy_stop"] },
  { name: "Your deploy permission for the client's stage", codes: ["permission_denied", "live_gate_closed", "reader_required"] },
  {
    name: "The release is available, mirrored, built for the client and within the pin",
    codes: ["release_not_available", "release_not_mirrored", "release_not_built_for_client", "above_pin"],
  },
  { name: "The server is the client's and in service", codes: ["server_not_of_client", "server_archived", "server_state"] },
  { name: "The SSH channel can be used (host key, no hold, a deploy key)", codes: ["host_key_not_pinned", "host_hold", "no_ssh_key"] },
  {
    name: "The release is newer than what the server runs",
    codes: ["version_unknown", "same_version", "downgrade"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile: it re-runs the same target." : row.kind === "first" ? "First deploy: the server runs no version yet." : null),
  },
  {
    name: "The server is up and has a fresh nightly backup",
    codes: ["server_down", "backup_stale"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (deploy.sh backs up before it migrates)." : row.kind === "first" ? "First deploy: nothing runs and there is no data yet." : null),
    warn: (row) => (row.kind !== "reconcile" && row.backup_unverified_no_agent
      ? `Not verified: no monitoring agent. ${WARNING_TEXT.backup_unverified_no_agent}`
      : null),
  },
  {
    name: "The client's features file (when the release gates modules)",
    codes: ["features_file_not_confirmed"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (checked for the original)." : null),
  },
  {
    name: "No other deployment of the client or the server is in progress",
    codes: ["client_busy", "server_busy"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (it runs beside the deployment it settles)." : null),
  },
];

function CheckLine({ status, name, detail }: { status: "passed" | "failed" | "skipped" | "warning"; name: string; detail?: string }) {
  const Icon = status === "passed" ? CheckCircle2 : status === "failed" ? XCircle : status === "warning" ? TriangleAlert : MinusCircle;
  const tone = { passed: "text-green-700", failed: "text-red-700", warning: "text-amber-700", skipped: "text-gray-500" }[status];
  return (
    <li className="flex items-start gap-3 px-4 py-2.5">
      <Icon aria-hidden="true" className={cn("mt-0.5 h-4 w-4 shrink-0", tone)} />
      <div className="min-w-0">
        <p className="text-sm text-gray-900">
          {name}
          <span className="sr-only">: {status}</span>
        </p>
        {detail && <p className={cn("text-sm", status === "failed" ? "text-red-700" : status === "warning" ? "text-amber-800" : "text-muted-foreground")}>{detail}</p>}
      </div>
    </li>
  );
}

function Checklist({ row }: { row: Deployment }) {
  const failedHere = row.refusal && CHECKS.some((check) => check.codes.includes(row.refusal));
  const warnings = CHECKS.filter((check) => !(row.refusal && check.codes.includes(row.refusal)) && check.warn?.(row)).length;
  const counted = warnings ? ` (${warnings} ${warnings === 1 ? "warning" : "warnings"})` : "";
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted-foreground">
        Every check passed{counted} when this deployment was requested. They run again at the confirmation, at the run,
        and in the SSH worker just before it connects.
      </p>
      <ul aria-label="Pre-checks" className="divide-y divide-border rounded-lg border border-border bg-white">
        {CHECKS.map((check) => {
          const skipped = check.skip?.(row);
          const warned = check.warn?.(row);
          if (row.refusal && check.codes.includes(row.refusal)) return <CheckLine key={check.name} status="failed" name={check.name} detail={describeRowCode(row.dry_run_result === RERUN, row.refusal)} />;
          if (warned) return <CheckLine key={check.name} status="warning" name={check.name} detail={warned} />;
          if (skipped) return <CheckLine key={check.name} status="skipped" name={check.name} detail={skipped} />;
          return <CheckLine key={check.name} status="passed" name={check.name} />;
        })}
        {row.refusal && !failedHere && (
          <CheckLine status="failed" name="Checked again before the run" detail={describeRowCode(row.dry_run_result === RERUN, row.refusal)} />
        )}
      </ul>
    </div>
  );
}

/** The dry-run's result: a pass reads as success (green, the plan is the step list below), anything else as a stop. */
function DryRunResult({ code }: { code: string }) {
  const passed = code === "dry_run_ok";
  const Icon = passed ? CheckCircle2 : XCircle;
  return (
    <p className={cn("flex items-start gap-2 text-sm", passed ? "text-green-800" : "text-red-700")} data-dry-run={passed ? "passed" : "stopped"}>
      <Icon aria-hidden="true" className={cn("mt-0.5 h-4 w-4 shrink-0", passed ? "text-green-700" : "text-red-700")} />
      <span>{describeCode(code)}</span>
    </p>
  );
}

function Card({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  const id = `deploy-${title.toLowerCase().replaceAll(/[^a-z]+/g, "-")}`;
  return (
    <section aria-labelledby={id} className={cn("space-y-3 rounded-xl border border-border bg-white px-5 py-4 shadow-sm", className)}>
      <h2 id={id} className="text-base font-semibold text-gray-900">{title}</h2>
      {children}
    </section>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-gray-500">{label}</dt>
      <dd className="break-words text-sm text-gray-900">{children}</dd>
    </div>
  );
}

function Countdown({ until, now }: { until: string | null; now: Date }) {
  const left = timeLeft(until, now);
  return left ? (
    <p className="flex items-center gap-2 text-sm text-gray-700">
      <Clock aria-hidden="true" className="h-4 w-4 text-gray-500" />
      <span>Before {formatExact(until)} Cairo time: <span className="font-semibold tabular-nums" aria-label={`${left} left`}>{left}</span> left.</span>
    </p>
  ) : (
    <p role="alert" className="text-sm text-red-700">
      The 30 minutes after the dry-run have passed. This deployment expires; request it again.
    </p>
  );
}

function ConfirmForm({ row, now }: { row: Deployment; now: Date }) {
  const [typed, setTyped] = useState("");
  const [confirm, confirming] = useConfirmDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const expired = !timeLeft(row.confirm_until, now);
  const matches = typed.trim() === row.client_slug;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!matches || expired || confirming.isLoading) return;
    setError(null);
    const result = await confirm({ id: row.id, confirm: typed.trim() });
    if (result.error) setError(result.error);
    else toast.success("Confirmed. Start the run when you are ready.");
  }

  return (
    <form onSubmit={submit} className="grid max-w-lg gap-4">
      <Countdown until={row.confirm_until} now={now} />
      <Field label={`Type ${row.client_slug} to confirm`} hint="The client's slug, exactly. Confirming asks for a fresh code.">
        <Input value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      <FormError message={error ? deployErrorText(error) : null} />
      <div><Button type="submit" disabled={!matches || expired || confirming.isLoading}>Confirm deployment</Button></div>
    </form>
  );
}

function RunButton({ row, now }: { row: Deployment; now: Date }) {
  const [run, running] = useRunDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const expired = !timeLeft(row.confirm_until, now);
  return (
    <div className="grid max-w-lg gap-3">
      <Countdown until={row.confirm_until} now={now} />
      <FormError message={error ? deployErrorText(error) : null} />
      <div>
        <Button type="button" disabled={expired || running.isLoading} onClick={async () => {
          setError(null);
          const result = await run(row.id);
          if (result.error) setError(result.error);
          else toast.success("The run is queued.");
        }}>Start the run</Button>
      </div>
    </div>
  );
}

function CancelButton({ row }: { row: Deployment }) {
  const [open, setOpen] = useState(false);
  const [cancel, cancelling] = useCancelDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  return (
    <AlertDialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
      <AlertDialogTrigger asChild><Button type="button" variant="outline">Cancel deployment</Button></AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Cancel this deployment?</AlertDialogTitle>
        <AlertDialogDescription>
          It ends before its run: nothing changes on {row.server_label}. To deploy later, request it again.
        </AlertDialogDescription>
        <div className="mt-3"><FormError message={error ? deployErrorText(error) : null} /></div>
        <div className="flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-2">
          <AlertDialogCancel asChild><Button variant="outline">Keep it</Button></AlertDialogCancel>
          <Button variant="destructive" disabled={cancelling.isLoading} onClick={async () => {
            const result = await cancel(row.id);
            if (result.error) setError(result.error);
            else {
              setOpen(false);
              toast.success("Deployment cancelled. Nothing changed on the server.");
            }
          }}>Cancel deployment</Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function ReconcileButton({ row }: { row: Deployment }) {
  const [reconcile, reconciling] = useReconcileDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const navigate = useNavigate();
  return (
    <div className="grid gap-3">
      <p className="text-sm text-gray-700">
        A reconcile re-runs {row.tag} on {row.server_label}: a dry-run first, and a real run only if deploy.sh reports an
        unfinished switch to finish or the target already running. Otherwise it closes with what the server reports.
        It asks for a fresh code.
      </p>
      <FormError message={error ? deployErrorText(error) : null} />
      <div>
        <Button type="button" disabled={reconciling.isLoading} onClick={async () => {
          setError(null);
          const result = await reconcile(row.id);
          if (result.error) setError(result.error);
          else {
            toast.success("Reconcile requested: its dry-run is starting.");
            navigate(`/deployments/${encodeURIComponent(result.data.id)}`);
          }
        }}>Reconcile</Button>
      </div>
    </div>
  );
}

/** FINDING-10: "Run the deploy again" for a deployment that needs a person (Owners only; the slug typed, step-up). */
function RerunForm({ row }: { row: Deployment }) {
  const [typed, setTyped] = useState("");
  const [rerun, rerunning] = useRerunDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const navigate = useNavigate();
  const matches = typed.trim() === row.client_slug;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!matches || rerunning.isLoading) return;
    setError(null);
    const result = await rerun({ id: row.id, confirm: typed.trim() });
    if (result.error) setError(result.error);
    else {
      toast.success("The deploy is queued again. Keep this page open until it starts.");
      navigate(`/deployments/${encodeURIComponent(result.data.id)}`);
    }
  }

  return (
    <form onSubmit={submit} className="grid max-w-2xl gap-4" aria-labelledby="deploy-run-the-deploy-again">
      <p className="text-sm text-gray-700">
        This runs {row.tag} on {row.server_label} again, the same way: the same release, the same signed command. There
        is no dry-run first. Fix what made it fail before you run it again (for example the files&apos; owner on the server).
      </p>
      <p className="text-sm text-gray-700">
        If it ends well, this deployment is settled, and the client is free again once the run is verified. If it fails,
        this deployment still needs a person, with the new exit code. If the run is refused before it starts, nothing
        changes here.
      </p>
      <Field label={`Type ${row.client_slug} to run it again`} hint="The client's slug, exactly. It asks for a fresh code.">
        <Input value={typed} autoComplete="off" spellCheck={false} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      <FormError message={error ? rerunErrorText(error) : null} />
      <div><Button type="submit" disabled={!matches || rerunning.isLoading}>Run the deploy again</Button></div>
    </form>
  );
}

function rerunErrorText(error: unknown): string {
  // owner_required is shared with the first gated deploy: say what it means here
  if ((error as { code?: string } | null)?.code === "owner_required") return "Only an Owner can run a deploy again.";
  return deployErrorText(error);
}

function Outcome({ row }: { row: Deployment }) {
  const state = STATE_INFO[row.state];
  const raised = raisedAlert(row);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <DeploymentStateBadge state={row.state} className="text-sm" />
        {raised && (
          <span className="flex items-center gap-2 text-sm text-gray-700">
            Alert raised: <SeverityBadge severity={raised} />
          </span>
        )}
      </div>
      {state && <p className="text-sm text-gray-700">{state.text}</p>}
      {(row.refusal || row.result) && <p className="text-sm text-gray-900">{describeRowCode(row.dry_run_result === RERUN, row.refusal || row.result)}</p>}
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Fact label="Exit code">{row.exit_status ?? "—"}</Fact>
        <Fact label="Running after">{row.running_version || "not known"}</Fact>
        <Fact label="Finished"><RelativeTime value={row.finished_at} now={new Date()} empty="—" /></Fact>
        <Fact label="Registry password revoked">
          {row.pull_access_revoked === null ? "none was made" : row.pull_access_revoked ? "yes, confirmed" : "not confirmed (alert raised)"}
        </Fact>
      </dl>
    </div>
  );
}

function Body({ row }: { row: Deployment }) {
  const me = useMe();
  const isRequester = Boolean(me && me.email === row.requested_by);
  const mayAct = hasPermission(me, permissionFor(row.stage));
  const live = row.stage === "live";
  const waiting = row.state === "awaiting_confirmation" || row.state === "approved";
  const now = useNow(waiting);
  const dryRunSteps = (row.steps ?? []).filter((step) => step.phase === "dry_run");
  const runSteps = (row.steps ?? []).filter((step) => step.phase === "run");
  const ran = Boolean(row.started_at) || runSteps.length > 0;
  const final = FINAL_STATES.has(row.state);

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-border bg-white px-5 py-4 shadow-sm">
        <div className="min-w-0 space-y-2">
          <h1 className="flex flex-wrap items-center gap-3 text-2xl font-semibold text-gray-900">
            {row.tag} to {row.server_label}
            <DeploymentStateBadge state={row.state} className="text-sm" />
          </h1>
          <p className="text-sm text-gray-600">
            <span className="font-medium text-gray-900">{row.client_name}</span> ({row.client_slug}) · {row.stage === "live" ? "Live" : "UAT"}
            {" · "}{row.kind === "first" ? "first deploy" : row.kind === "reconcile" ? (row.dry_run_result === RERUN ? `run again by ${row.confirmed_by || "an Owner"}` : "reconcile re-run") : `update from ${row.from_version || "an unknown version"}`}
            {" · "}requested by {row.requested_by} <RelativeTime value={row.created_at} now={new Date()} />
          </p>
          {row.reason && <p className="text-sm text-gray-700"><span className="text-gray-500">Reason:</span> {row.reason}</p>}
          {row.reconciles && (
            <p className="text-sm"><Link className="text-primary hover:underline" to={`/deployments/${encodeURIComponent(row.reconciles)}`}>The deployment this reconciles</Link></p>
          )}
        </div>
        {!final && (
          <p className="flex items-center gap-2 text-sm text-gray-500">
            <CircleDashed aria-hidden="true" className="h-4 w-4 animate-spin" />
            {RECONCILABLE_STATES.has(row.state) ? "Updating every 30 seconds while this tab is open in front" : "Updating every 5 seconds"}
          </p>
        )}
      </header>

      {live && <LiveGateNote />}
      {SESSION_MATTERS.has(row.state) && (
        <div role="note" className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground">
          <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
          <p>
            Keep this page open until the run starts. The requester&apos;s session must stay open (signed in, not idle for 30
            minutes) until the SSH worker picks up the run, or the worker refuses it. This page keeps the session in use
            while it waits.
          </p>
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Pre-checks"><Checklist row={row} /></Card>
        <Card title="Dry-run">
          {row.state === "dry_running" && !row.dry_run_result ? (
            <p className="text-sm text-gray-700">The dry-run is running on the server. It changes nothing.</p>
          ) : row.dry_run_result === RERUN ? (
            <p className="text-sm text-gray-700">No dry-run: an Owner ran the deploy again after it needed a person.</p>
          ) : row.dry_run_result ? (
            <DryRunResult code={row.dry_run_result} />
          ) : (
            <p className="text-sm text-muted-foreground">No dry-run ran.</p>
          )}
          <StepList steps={dryRunSteps} label="Dry-run steps" />
        </Card>
      </div>

      {row.state === "awaiting_confirmation" && !live && (
        <Card title="Confirm">
          {isRequester ? <ConfirmForm row={row} now={now} /> : (
            <p className="text-sm text-gray-700">Only the requester ({row.requested_by}) can confirm this deployment.</p>
          )}
        </Card>
      )}
      {row.state === "approved" && !live && (
        <Card title="Run">
          {isRequester ? <RunButton row={row} now={now} /> : (
            <p className="text-sm text-gray-700">Confirmed. Only the requester ({row.requested_by}) can start the run.</p>
          )}
        </Card>
      )}

      {(ran || row.state === "queued") && (
        <Card title="Run steps">
          {row.state === "queued" && <p className="text-sm text-gray-700">Queued: waiting for the SSH worker to pick the run up.</p>}
          {row.state === "running" && !runSteps.length && <p className="text-sm text-gray-700">Started. The steps show here as they arrive.</p>}
          <StepList steps={runSteps} label="Run steps" />
          {row.state === "running" && runSteps.length > 0 && <p className="text-sm text-muted-foreground">More steps show as they arrive.</p>}
        </Card>
      )}

      {(final || row.result || RECONCILABLE_STATES.has(row.state) || row.state === "verifying") && (
        <Card title="Result"><Outcome row={row} /></Card>
      )}

      {mayAct && RECONCILABLE_STATES.has(row.state) && row.kind !== "reconcile" && (
        <Card title="Reconcile"><ReconcileButton row={row} /></Card>
      )}
      {row.state === "needs_human" && isOwner(me) && (
        <Card title="Run the deploy again"><RerunForm row={row} /></Card>
      )}
      {mayAct && CANCELLABLE_STATES.has(row.state) && (
        <div className="flex justify-end"><CancelButton row={row} /></div>
      )}
    </div>
  );
}

/**
 * One deployment (design/phase-3.md §5.1): the pre-check checklist, the dry-run, the typed confirmation with its
 * countdown, the run, the parsed step lines as they arrive, the final state from the exit map with its alert, cancel
 * before the run and reconcile after an unclear end. Polls every 5 seconds until the deployment is final.
 */
export function DeploymentPage() {
  const { id = "" } = useParams();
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
    <section className="container my-5 min-w-0 space-y-4">
      <PageHeader title="Deployment" />
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-sm text-gray-500">
        <Link to="/deployments" className="hover:text-primary hover:underline">Deployments</Link>
        <ChevronRight aria-hidden="true" className="h-4 w-4" />
        <span className="text-gray-700">{row ? `${row.client_name} · ${row.server_label}` : "Deployment"}</span>
      </nav>
      {query.isError && !row ? (
        <QueryError title="Could not load this deployment" error={query.error} retry={query.refetch} />
      ) : !row ? (
        <div role="status" aria-label="Loading the deployment" className="space-y-3">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      ) : (
        <Body row={row} />
      )}
    </section>
  );
}
