import { AlertTriangle, CheckCircle2, KeyRound, ShieldAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { formatExact } from "@/lib/datetime";
import { describeApiError } from "@/lib/api/errorMessages";

import { SelectableValue } from "./SelectableValue";
import { abandonRefusalText, prepareFailureText } from "./prepareCodes";
import {
  type BaselineSummary, PREPARE_POLL_MS, type PrepareRun, firstDeployPath, type PrepareView, WORKING, useAbandonPrepareMutation, useCancelPrepareMutation,
  useConfirmHostKeyMutation, useGetPrepareQuery, useRemovePrepareKeyMutation, useRequestPrepareMutation, useRunPrepareMutation,
} from "./prepareApi";

function Note({ tone = "info", icon, children }: { tone?: "info" | "warn" | "danger" | "ok"; icon?: ReactNode; children: ReactNode }) {
  const tones = {
    info: "border-border bg-gray-50",
    warn: "border-amber-200 bg-amber-50",
    danger: "border-red-200 bg-red-50",
    ok: "border-green-200 bg-green-50",
  };
  return (
    <div role="note" className={`flex items-start gap-2 rounded-md border p-3 text-sm text-gray-900 ${tones[tone]}`}>
      {icon}
      <div className="min-w-0 space-y-1">{children}</div>
    </div>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-border text-sm">
      {rows.map(([term, value]) => (
        <div key={term} className="grid gap-1 py-2 sm:grid-cols-3 sm:gap-3">
          <dt className="text-gray-500">{term}</dt>
          <dd className="min-w-0 break-words sm:col-span-2">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Typed({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <Field label={`Type ${label} to confirm`}>
      <Input dir="ltr" autoComplete="off" spellCheck={false} value={value} onChange={(event) => onChange(event.target.value)} />
    </Field>
  );
}

/** Step 1: the key to add, the release, the typed label. Also "Run again" after a failure. */
function RequestStep({ view, onCancel }: { view: PrepareView; onCancel?: () => void }) {
  const { server } = view;
  const [release, setRelease] = useState(view.releases[0]?.id ?? "");
  const [typed, setTyped] = useState("");
  const [send, sending] = useRequestPrepareMutation();
  const [error, setError] = useState<unknown>(null);
  const missing: string[] = [];
  if (!server.client) missing.push("Assign the server to its client first: the app folder is named after the client.");
  if (!server.address) missing.push("Record the server's address first (Set address and host key).");
  if (!view.edtech_ops_key) missing.push("Generate the server's edtech-ops key with the host command below.");
  if (!view.from_configured) missing.push("The panel's address for the server key (REMOTE_PREPARE_FROM) is not set on the panel host.");
  if (!view.releases.length) missing.push("No verified release has the server baseline and setup scripts yet (v1.3.0 or later).");
  const ready = missing.length === 0 && Boolean(view.provisioning_key);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || sending.isLoading || typed.trim() !== server.label) return;
    setError(null);
    const result = await send({ serverId: server.id, release, confirm: typed.trim() });
    if (result.error) setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />}>
        <p className="font-medium">Before you start: a fresh Ubuntu 24.04 server, with root key login on.</p>
        <p>
          The panel first runs the platform&apos;s server baseline: it installs Docker and the packages the setup needs,
          sets the time zone, and adds a 4 GB swap file if the server has none. Then it runs the setup. Keep root key
          login on until the prepare has finished: the panel logs in as root with the key below.
        </p>
      </Note>
      <section aria-labelledby="prepare-key-heading" className="space-y-2">
        <h3 id="prepare-key-heading" className="flex items-center gap-2 text-sm font-semibold text-gray-900">
          <KeyRound aria-hidden="true" className="h-4 w-4" />1. Add the panel&apos;s provisioning key to the new server
        </h3>
        {view.provisioning_key ? (
          <>
            <p className="text-sm text-gray-700">
              Add this one line to <code>/root/.ssh/authorized_keys</code> on {server.label} (the provider&apos;s console or
              its first-login key). It is the public half only. After the setup the panel removes this line itself and
              destroys the key.
            </p>
            <div className="rounded-md border border-border bg-white p-2">
              <SelectableValue value={view.provisioning_key.public_key} label="Public key" />
            </div>
            <Rows rows={[
              ["Fingerprint", <SelectableValue key="f" value={view.provisioning_key.fingerprint} label="Fingerprint" />],
              ["Expires", view.provisioning_key.expires_at ? formatExact(view.provisioning_key.expires_at) : "—"],
            ]} />
          </>
        ) : (
          <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />}>
            <p className="font-medium">This server has no provisioning key yet.</p>
            <p>Keys are made only on the panel host, never in the browser. Run there, then reopen this dialog:</p>
            <SelectableValue value={view.host_commands.provisioning_key} label="Command" />
          </Note>
        )}
        {!view.edtech_ops_key && (
          <Note tone="warn">
            <p>The edtech-ops key (the one later deployments use) is generated on the panel host too:</p>
            <SelectableValue value={view.host_commands.edtech_ops_key} label="Command" />
          </Note>
        )}
      </section>
      {missing.length > 0 && (
        <ul className="list-disc space-y-1 ps-5 text-sm text-gray-700" aria-label="Still needed">
          {missing.map((line) => <li key={line}>{line}</li>)}
        </ul>
      )}
      <section aria-labelledby="prepare-run-heading" className="grid gap-3">
        <h3 id="prepare-run-heading" className="text-sm font-semibold text-gray-900">2. Choose the release whose setup runs</h3>
        <LabeledSelect label="Release" value={release} onValueChange={setRelease} disabled={!view.releases.length}
          options={view.releases.map((item) => ({ value: item.id, label: item.tag }))} />
        {view.refused_releases.length > 0 && (
          <div className="text-sm text-gray-700">
            <p className="font-medium text-gray-900">Not offered</p>
            <ul className="list-disc space-y-1 ps-5" aria-label="Releases not offered">
              {view.refused_releases.map((item) => (
                <li key={item.tag}><span className="font-medium" dir="ltr">{item.tag}</span>: {prepareFailureText(item.code)}</li>
              ))}
            </ul>
          </div>
        )}
        <p className="text-xs text-gray-500">
          Next the panel reads the server&apos;s SSH host key (without logging in) and shows its fingerprint for you to
          compare with the provider&apos;s console. Nothing runs before you confirm it.
        </p>
        <Typed label={server.label} value={typed} onChange={setTyped} />
      </section>
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        {onCancel && <Button type="button" variant="outline" onClick={onCancel}>Back</Button>}
        <Button type="submit" disabled={!ready || !release || typed.trim() !== server.label || sending.isLoading}>
          Read the host key
        </Button>
      </DialogFooter>
    </form>
  );
}

function CancelButton({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const [cancel, cancelling] = useCancelPrepareMutation();
  return (
    <Button type="button" variant="outline" disabled={cancelling.isLoading}
      onClick={() => cancel({ serverId: view.server.id, prepareId: run.id })}>
      Cancel the prepare
    </Button>
  );
}

/** Step 2: the fingerprint the server presented, confirmed by the Owner (servers.set_host_key, the 1-hour hold). */
function HostKeyStep({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const [compared, setCompared] = useState(false);
  const checkId = useId();
  const [confirm, confirming] = useConfirmHostKeyMutation();
  const [error, setError] = useState<unknown>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!compared || confirming.isLoading) return;
    setError(null);
    const result = await confirm({ serverId: view.server.id, prepareId: run.id, fingerprint: run.presented_fingerprint });
    if (result.error) setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <h3 className="text-sm font-semibold text-gray-900">Confirm the server&apos;s host key</h3>
      <p className="text-sm text-gray-700">
        {view.server.address} presented this SSH host-key fingerprint. Compare it, character by character, with what the
        provider&apos;s console shows for <code>ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</code>.
      </p>
      <div className="rounded-md border border-border bg-white p-3 text-base">
        <SelectableValue value={run.presented_fingerprint} label="Fingerprint" />
      </div>
      <div className="flex items-start gap-2 text-sm text-gray-900">
        <Checkbox id={checkId} className="mt-0.5" checked={compared} onCheckedChange={(value) => setCompared(value === true)} />
        <label htmlFor={checkId}>I compared it with the server&apos;s own console and it is the same.</label>
      </div>
      <Note>
        <p>Confirming pins this key: every later SSH session checks it. It starts the usual 1-hour hold, every Owner is
          told, and it asks for a fresh code.</p>
      </Note>
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <CancelButton view={view} run={run} />
        <Button type="submit" disabled={!compared || confirming.isLoading}>Confirm the fingerprint</Button>
      </DialogFooter>
    </form>
  );
}

/** Step 3: run the setup once the hold is over (typed label; step-up deploy.provision). */
function RunStep({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const [typed, setTyped] = useState("");
  const [start, starting] = useRunPrepareMutation();
  const [error, setError] = useState<unknown>(null);
  const held = view.server.host_hold_until;
  const label = view.server.label;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (held || starting.isLoading || typed.trim() !== label) return;
    setError(null);
    const result = await start({ serverId: view.server.id, prepareId: run.id, confirm: typed.trim() });
    if (result.error) setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <h3 className="text-sm font-semibold text-gray-900">Run the setup</h3>
      <Rows rows={[
        ["Host key", <SelectableValue key="k" value={run.confirmed_fingerprint} label="Fingerprint" />],
        ["Release", run.release.tag],
        ["App folder", <code key="a" dir="ltr">{run.app_dir}</code>],
      ]} />
      <p className="text-sm text-gray-700">
        The panel fetches the release&apos;s server scripts and checks each against the signed release.json. Then it
        runs, as root over the pinned connection, first <code>server-baseline.sh</code> (packages, Docker, time zone,
        swap; this can take several minutes) and, only if it ends ok, <code>edtech-ops-setup.sh</code>. The setup
        creates the edtech-ops user and its locked-down key, the app and backup folders, and the deploy tools. Then the
        panel removes its own root key.
      </p>
      {held && (
        <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />}>
          <p className="font-medium">The 1-hour hold after pinning the host key is running.</p>
          <p>The setup can run from {formatExact(held)}. Any Owner can revert the pin until then.</p>
        </Note>
      )}
      <Typed label={label} value={typed} onChange={setTyped} />
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <CancelButton view={view} run={run} />
        <Button type="submit" disabled={Boolean(held) || typed.trim() !== label || starting.isLoading}>Run the setup</Button>
      </DialogFooter>
    </form>
  );
}

const WORKING_TEXT: Record<string, string> = {
  requested: "Reading the server's SSH host key (no login)…",
  fetching: "Fetching the release's server scripts and checking each sha256…",
  baseline: "Running the server baseline on the server as root (packages and Docker: this can take several minutes)…",
  running: "Running the setup on the server as root…",
  closing: "Removing the panel's root key from the server…",
};

const STEP_LABEL: Record<string, string> = {
  fetching: "Fetch and check the scripts",
  baseline: "Server baseline",
  running: "Platform setup",
  closing: "Remove the panel's root key",
};

function Working({ run }: { run: PrepareRun }) {
  const steps = ["fetching", "baseline", "running", "closing"];
  const abandoning = Boolean(run.abandoned_at); // FINDING-11: only the key's removal runs, not the steps
  return (
    <div className="grid gap-3" aria-live="polite">
      <p className="flex items-center gap-2 text-sm font-medium text-gray-900"><Spinner />{WORKING_TEXT[run.state]}</p>
      {abandoning && (
        <p className="text-sm text-gray-700">
          This failed prepare is being abandoned. When root refuses the key, the panel destroys it.
        </p>
      )}
      {run.state !== "requested" && !abandoning && (
        <ol className="space-y-1 text-sm">
          {steps.map((name, index) => {
            const at = steps.indexOf(run.state);
            const mark = index < at ? "done" : index === at ? "now" : "next";
            return (
              <li key={name} className={mark === "next" ? "text-gray-400" : "text-gray-900"}>
                {mark === "done" ? "✓ " : mark === "now" ? "→ " : "· "}
                {STEP_LABEL[name]}
              </li>
            );
          })}
        </ol>
      )}
      {run.deadline && <p className="text-xs text-gray-500">This step stops by itself at {formatExact(run.deadline)} at the latest.</p>}
      {run.baseline && <BaselineRows baseline={run.baseline} />}
    </div>
  );
}

const row = (term: string, value: ReactNode): [string, ReactNode] => [term, value];

/** GAP 4b: the server baseline's result line, in words (status and exit code decided; the rest is shown). */
function BaselineRows({ baseline }: { baseline: BaselineSummary }) {
  return (
    <section aria-labelledby="prepare-baseline-heading" className="space-y-1">
      <h4 id="prepare-baseline-heading" className="text-sm font-semibold text-gray-900">Server baseline</h4>
      <Rows rows={[
        row("Result", `${baseline.status} (exit code ${baseline.exit_code ?? "—"})`),
        ...(baseline.installed != null ? [row("Packages installed", String(baseline.installed))] : []),
        ...(baseline.docker ? [row("Docker", baseline.docker)] : []),
        ...(baseline.compose ? [row("Docker Compose", baseline.compose)] : []),
        ...(baseline.swap ? [row("Swap", baseline.swap)] : []),
        ...(baseline.timezone ? [row("Time zone", baseline.timezone)] : []),
        ...(baseline.ssh_include ? [row("SSH Include line", baseline.ssh_include)] : []),
        ...(baseline.changed != null ? [row("Changes made", String(baseline.changed))] : []),
        ...(baseline.reason ? [row("Reason", baseline.reason)] : []),
      ]} />
    </section>
  );
}

function ResultRows({ run }: { run: PrepareRun }) {
  const { result } = run;
  return (
    <section aria-labelledby="prepare-setup-heading" className="space-y-1">
      <h4 id="prepare-setup-heading" className="text-sm font-semibold text-gray-900">Platform setup</h4>
      <Rows rows={[
      ["Release", run.release.tag],
      ["Result", result.status ? `${result.status} (exit code ${result.exit_code ?? "—"})` : "No result line"],
      ...(run.exit_status != null ? [["Session exit status", String(run.exit_status)] as [string, ReactNode]] : []),
      ...(result.changed != null ? [["Changes made", String(result.changed)] as [string, ReactNode]] : []),
      ...(result.floor ? [["Release floor", result.floor] as [string, ReactNode]] : []),
      ...(result.release_key ? [["Release signing key", result.release_key] as [string, ReactNode]] : []),
      ...(result.reason ? [["Reason", result.reason] as [string, ReactNode]] : []),
      ]} />
    </section>
  );
}

function Log({ text, title = "Log (the end, secrets removed)" }: { text: string; title?: string }) {
  const headingId = useId();
  if (!text) return null;
  return (
    <section aria-labelledby={headingId} className="space-y-1">
      <h4 id={headingId} className="text-sm font-semibold text-gray-900">{title}</h4>
      <pre dir="ltr" className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md bg-gray-900 p-3 font-mono text-xs text-gray-100">
        {text}
      </pre>
    </section>
  );
}

function Done({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const client = view.server.client;
  return (
    <div className="grid gap-4">
      <Note tone="ok" icon={<CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-green-700" />}>
        <p className="font-medium">{view.server.label} is prepared.</p>
        <p>
          {run.root_line_removed
            ? "The setup reported ok, root no longer accepts the panel's key, and the key is destroyed."
            : "The setup reported ok. The provisioning key expired and is destroyed; root did not confirm the line's removal, so check /root/.ssh/authorized_keys by hand."}
        </p>
      </Note>
      {run.baseline && <BaselineRows baseline={run.baseline} />}
      <ResultRows run={run} />
      {client && (
        <Note icon={<ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />}>
          <p className="font-medium">Next: the first deploy, with the client&apos;s features file.</p>
          <p>
            <Link to={firstDeployPath(client.id)} className="font-medium text-primary hover:underline">
              Open {client.name}&apos;s deployments
            </Link>{" "}
            and choose <span className="font-medium">First deploy with features file</span>.
          </p>
        </Note>
      )}
      <Log text={run.log} title="Setup log (the end, secrets removed)" />
    </div>
  );
}

/** FINDING-11: "Abandon this prepare": the same key removal as after a setup, then the key is destroyed. */
function AbandonForm({ view, run, onBack }: { view: PrepareView; run: PrepareRun; onBack: () => void }) {
  const [typed, setTyped] = useState("");
  const [abandon, abandoning] = useAbandonPrepareMutation();
  const [error, setError] = useState<unknown>(null);
  const label = view.server.label;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (abandoning.isLoading || typed.trim() !== label) return;
    setError(null);
    const result = await abandon({ serverId: view.server.id, prepareId: run.id, confirm: typed.trim() });
    if (result.error) setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4" aria-labelledby="prepare-abandon-heading">
      <h3 id="prepare-abandon-heading" className="text-sm font-semibold text-gray-900">Abandon this prepare</h3>
      <div className="space-y-2 text-sm text-gray-700">
        <p>
          The panel logs in to {label} as root one last time, with its provisioning key, and removes that key&apos;s line
          from <code>/root/.ssh/authorized_keys</code>. It then checks that root refuses the key, and only then destroys
          the key.
        </p>
        <p>
          Nothing else on the server is changed or undone. Every Owner is told. To prepare this server later, you will
          need a new provisioning key.
        </p>
      </div>
      <Typed label={label} value={typed} onChange={setTyped} />
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onBack}>Back</Button>
        <Button type="submit" variant="destructive" disabled={typed.trim() !== label || abandoning.isLoading}>
          Abandon this prepare
        </Button>
      </DialogFooter>
    </form>
  );
}

function Failed({ view, run, onAgain }: { view: PrepareView; run: PrepareRun; onAgain: () => void }) {
  const [abandoning, setAbandoning] = useState(false);
  // the setup's result is shown only when the setup ran (a baseline failure stops the prepare before it)
  const setupRan = !run.failure_code.startsWith("baseline_")
    && (Boolean(run.result.status) || run.exit_status != null || run.lost || Boolean(run.log));
  const refusal = run.abandon.refusal;
  // offered while the panel may still hold a root key line there: a key not yet destroyed and a confirmed host key
  // (a newer key is the next attempt's: key_replaced says so in plain words, with no button)
  const offered = refusal === "" || (refusal !== "wrong_state" && refusal !== "no_provisioning_key" && refusal !== "key_replaced"
    && Boolean(run.confirmed_fingerprint));
  const autoAt = run.abandon.auto_at;
  const autoPast = autoAt !== null && Date.parse(autoAt) <= Date.now();
  if (abandoning) return <AbandonForm view={view} run={run} onBack={() => setAbandoning(false)} />;
  return (
    <div className="grid gap-4">
      <Note tone="danger" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-red-700" />}>
        <p className="font-medium">The prepare failed.</p>
        <p>{prepareFailureText(run.failure_code)}</p>
      </Note>
      {run.baseline && <BaselineRows baseline={run.baseline} />}
      {setupRan && <ResultRows run={run} />}
      <Log text={run.baseline_log} title="Server baseline log (the end, secrets removed)" />
      <Log text={run.log} title="Setup log (the end, secrets removed)" />
      {offered && (
        <div className="space-y-1 text-sm text-gray-700">
          <p>
            The panel&apos;s provisioning key may still be in root&apos;s <code>authorized_keys</code>. Run the prepare again,
            or abandon it: the panel then removes the key&apos;s line and destroys the key.
          </p>
          {autoAt && !autoPast && (
            <p>If nobody runs it again, the panel abandons it by itself at {formatExact(autoAt)}.</p>
          )}
          {autoAt && autoPast && (
            <p>The panel was due to abandon it by itself at {formatExact(autoAt)}. It does so at its next check, unless a reason shows here.</p>
          )}
          {refusal !== "" && <p className="text-amber-800">{abandonRefusalText(refusal)}</p>}
        </div>
      )}
      {refusal === "key_replaced" && <p className="text-sm text-gray-700">{abandonRefusalText(refusal)}</p>}
      {!view.server.archived && (
        <DialogFooter>
          {offered && (
            <Button type="button" variant="outline" disabled={refusal !== ""} onClick={() => setAbandoning(true)}>
              Abandon this prepare
            </Button>
          )}
          <Button type="button" onClick={onAgain}>Run again</Button>
        </DialogFooter>
      )}
    </div>
  );
}

function Abandoned({ view, run, onAgain }: { view: PrepareView; run: PrepareRun; onAgain: () => void }) {
  return (
    <div className="grid gap-4">
      <Note tone="ok" icon={<CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-green-700" />}>
        <p className="font-medium">This prepare was abandoned.</p>
        <p>
          {run.root_line_removed
            ? "Root no longer accepts the panel's provisioning key, and the key is destroyed."
            : "The provisioning key expired and is destroyed; root did not confirm the line's removal, so check /root/.ssh/authorized_keys by hand."}
          {run.abandoned_automatically ? " The panel did it by itself: nobody ran the prepare again in time." : ""}
        </p>
      </Note>
      <Note tone="danger" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-red-700" />}>
        <p className="font-medium">{view.server.label} is not prepared.</p>
        <p>{prepareFailureText(run.failure_code)}</p>
      </Note>
      <Log text={run.baseline_log} title="Server baseline log (the end, secrets removed)" />
      <Log text={run.log} title="Setup log (the end, secrets removed)" />
      {!view.server.archived && (
        <DialogFooter><Button type="button" onClick={onAgain}>Prepare again</Button></DialogFooter>
      )}
    </div>
  );
}

function KeyLeft({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const [typed, setTyped] = useState("");
  const [remove, removing] = useRemovePrepareKeyMutation();
  const [error, setError] = useState<unknown>(null);
  const label = view.server.label;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (removing.isLoading || typed.trim() !== label) return;
    setError(null);
    const result = await remove({ serverId: view.server.id, prepareId: run.id, confirm: typed.trim() });
    if (result.error) setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Note tone="danger" icon={<ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-red-700" />}>
        <p className="font-medium">
          {run.abandoned_at
            ? "The prepare was abandoned, but root still accepts the panel's key."
            : "The setup worked, but root still accepts the panel's key."}
        </p>
        <p>
          The key is kept (not destroyed) until root refuses it, and no first deploy is offered. Remove the key again, or
          delete its line from <code>/root/.ssh/authorized_keys</code> by hand and then press the button.
        </p>
      </Note>
      {!run.abandoned_at && <ResultRows run={run} />}
      <Typed label={label} value={typed} onChange={setTyped} />
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" variant="destructive" disabled={typed.trim() !== label || removing.isLoading}>Remove the key again</Button>
      </DialogFooter>
      <Log text={run.log} />
    </form>
  );
}

function Body({ serverId }: { serverId: string }) {
  const [poll, setPoll] = useState(0);
  const query = useGetPrepareQuery(serverId, { pollingInterval: poll, skipPollingIfUnfocused: true });
  const [again, setAgain] = useState<string | null>(null);
  const view = query.currentData;
  const run = view?.prepare ?? null;
  const working = Boolean(run && WORKING.includes(run.state));
  useEffect(() => setPoll(working ? PREPARE_POLL_MS : 0), [working]);

  if (query.error) return <QueryError title="Could not load the prepare" error={query.error} retry={query.refetch} />;
  if (!view) return <Spinner />;
  if (!run || ((run.state === "failed" || run.state === "abandoned") && again === run.id)) {
    return <RequestStep key={run?.id ?? "new"} view={view} onCancel={run ? () => setAgain(null) : undefined} />;
  }
  if (working) return <Working run={run} />;
  switch (run.state) {
    case "host_key_shown": return <HostKeyStep view={view} run={run} />;
    case "confirmed": return <RunStep view={view} run={run} />;
    case "key_left": return <KeyLeft view={view} run={run} />;
    case "ok": return <Done view={view} run={run} />;
    case "abandoned": return <Abandoned view={view} run={run} onAgain={() => setAgain(run.id)} />;
    default: return <Failed view={view} run={run} onAgain={() => setAgain(run.id)} />;
  }
}

/**
 * "Prepare server" (GAP 4, docs/design/prepare-server.md §4), Owners only (the API refuses anyone else; this button is
 * only shown to them). The steps: the key to add and the release; the server's host-key fingerprint to compare and
 * confirm; the setup, once the hold is over; ok with the first deploy offered, or the failure with its log.
 */
export function PrepareServer({ server }: { server: { id: string; label: string } }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="sm">Prepare server</Button></DialogTrigger>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[680px]">
          <DialogHeader>
            <DialogTitle>Prepare {server.label}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Runs the platform&apos;s own setup on a new server as root, once, over a pinned connection: the deploy
            user and its key, the folders and the deploy tools. Each step is recorded in the audit log.
          </DialogDescription>
          <Body serverId={server.id} />
        </DialogContent>
      )}
    </Dialog>
  );
}
