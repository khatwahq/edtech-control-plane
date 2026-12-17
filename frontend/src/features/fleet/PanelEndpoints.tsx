import { AlertTriangle, CheckCircle2, ShieldAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExact } from "@/lib/datetime";

import { endpointsFailureText } from "./endpointsCodes";
import {
  ENDPOINTS_POLL_MS, ENDPOINTS_WORKING, type EndpointsScope, type EndpointsSetAnswer, type EndpointsView,
  useGetEndpointsQuery, useSetEndpointsMutation, useShowEndpointsMutation,
} from "./endpointsApi";

function Note({ tone, icon, children }: { tone: "warn" | "danger" | "ok" | "info"; icon?: ReactNode; children: ReactNode }) {
  const tones = {
    info: "border-ui-line bg-ui-tint-primary text-ui-primary-ink",
    warn: "border-ui-line bg-ui-warn-bg text-ui-warn",
    danger: "border-ui-line bg-ui-bad-bg text-ui-bad",
    ok: "border-ui-line bg-ui-good-bg text-ui-good",
  };
  return (
    <div role="note" className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${tones[tone]}`}>
      {icon}
      <div className="min-w-0 space-y-1">{children}</div>
    </div>
  );
}

function Value({ value, missing = "—" }: { value: string | null | undefined; missing?: string }) {
  return value ? <code dir="ltr" className="break-all text-xs">{value}</code> : <span className="text-ui-ink-muted">{missing}</span>;
}

function Compare({ view }: { view: EndpointsView }) {
  const { current, panel, mismatch } = view;
  const rows: [string, "registry_host" | "hooks_base_url", string | null | undefined, string][] = [
    ["Registry host", "registry_host", current?.registry_host, panel.registry_host],
    ["Hooks address", "hooks_base_url", current?.hooks_base_url, panel.hooks_base_url],
  ];
  return (
    <dl className="divide-y divide-ui-line text-sm">
      {rows.map(([term, key, server, own]) => (
        <div key={term} className="grid gap-1 py-2 sm:grid-cols-3 sm:gap-3">
          <dt className="text-ui-ink-muted">{term}</dt>
          <dd className="min-w-0 space-y-1 sm:col-span-2">
            <div>
              <span className="text-ui-ink-muted">This server: </span>
              {current ? <Value value={server} missing="never set" /> : <span className="text-ui-ink-muted">not read yet</span>}
              {mismatch.includes(key) && <span className="ms-2 text-xs font-medium text-ui-warn">differs</span>}
            </div>
            <div><span className="text-ui-ink-muted">This panel: </span><Value value={own} missing="not set" /></div>
          </dd>
        </div>
      ))}
    </dl>
  );
}

const SCOPE_LABEL: Record<EndpointsScope, string> = {
  server: "This server only",
  client: "Every server of this client",
  all: "Every server of every client",
};

function UpdateDialog({ view, working }: { view: EndpointsView; working: boolean }) {
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<EndpointsScope>("server");
  const [typed, setTyped] = useState("");
  const [answer, setAnswer] = useState<EndpointsSetAnswer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [send, sending] = useSetEndpointsMutation();
  const expected = view.confirm[scope];
  const scopes: EndpointsScope[] = view.client ? ["server", "client", "all"] : ["server", "all"];
  const blocked = Boolean(view.panel.problem);

  function reset(next: boolean) {
    setOpen(next);
    if (!next) {
      setAnswer(null);
      setError(null);
      setTyped("");
      setScope("server");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (blocked || sending.isLoading || typed.trim() !== expected) return;
    setError(null);
    const result = await send({ serverId: view.server.id, scope, confirm: typed.trim() });
    if (result.error) setError(result.error);
    else setAnswer(result.data);
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" disabled={blocked || working}>Update panel endpoints</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[620px]">
          <DialogHeader>
            <DialogTitle>Update panel endpoints</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Points the server at this panel: its registry host and its reporting agent&apos;s addresses. The values are
            always this panel&apos;s own; nothing here can be typed in.
          </DialogDescription>
          {answer ? (
            <div className="grid gap-3">
              <Note tone="ok" icon={<CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-good" />}>
                <p className="font-medium">
                  {answer.queued.length === 1 ? "1 server is being updated." : `${answer.queued.length} servers are being updated.`}
                </p>
                <p>Each one is its own job in the audit log. Its sheet shows the result when it ends.</p>
                <ul className="list-disc ps-5" aria-label="Being updated">
                  {answer.queued.map((item) => <li key={item.job} dir="ltr">{item.server.label}</li>)}
                </ul>
              </Note>
              {answer.skipped.length > 0 && (
                <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-warn" />}>
                  <p className="font-medium">Skipped</p>
                  <ul className="list-disc space-y-1 ps-5" aria-label="Skipped">
                    {answer.skipped.map((item) => (
                      <li key={item.server.id}><span dir="ltr">{item.server.label}</span>: {item.message}</li>
                    ))}
                  </ul>
                </Note>
              )}
              <DialogFooter><Button type="button" onClick={() => reset(false)}>Close</Button></DialogFooter>
            </div>
          ) : (
            <form onSubmit={submit} className="grid gap-4">
              <dl className="divide-y divide-ui-line rounded-md border border-ui-line px-3 text-sm">
                <div className="grid gap-1 py-2 sm:grid-cols-3"><dt className="text-ui-ink-muted">Registry host</dt><dd className="sm:col-span-2"><Value value={view.panel.registry_host} /></dd></div>
                <div className="grid gap-1 py-2 sm:grid-cols-3"><dt className="text-ui-ink-muted">Hooks address</dt><dd className="sm:col-span-2"><Value value={view.panel.hooks_base_url} /></dd></div>
              </dl>
              <ul className="list-disc space-y-1 ps-5 text-sm text-ui-ink-soft">
                <li>The server re-tags the images it has under the new registry host. Nothing is pulled and the app keeps running.</li>
                <li>Its next deployment pulls from this panel&apos;s registry. Only the reporting agent restarts now.</li>
                <li>One server at a time: a server with a deployment or another job under way is skipped.</li>
              </ul>
              <LabeledSelect label="Which servers" value={scope} onValueChange={(next) => { setScope(next as EndpointsScope); setTyped(""); }}
                options={scopes.map((item) => ({ value: item, label: SCOPE_LABEL[item] }))} />
              <Field label={`Type ${expected} to confirm`}>
                <Input dir="ltr" autoComplete="off" spellCheck={false} value={typed} onChange={(event) => setTyped(event.target.value)} />
              </Field>
              <p className="text-xs text-ui-ink-muted">You will be asked for a fresh authenticator code.</p>
              <FormError message={error ? describeApiError(error) : null} />
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => reset(false)}>Cancel</Button>
                <Button type="submit" disabled={blocked || typed.trim() !== expected || sending.isLoading}>Update panel endpoints</Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      )}
    </Dialog>
  );
}

function Latest({ view }: { view: EndpointsView }) {
  const job = view.latest;
  if (!job) return null;
  if (ENDPOINTS_WORKING.includes(job.state)) {
    return (
      <p className="flex items-center gap-2 text-sm text-ui-ink">
        <Spinner />
        {job.action === "set" ? "Updating the server's panel endpoints…" : "Reading the server's panel endpoints…"}
      </p>
    );
  }
  const when = job.finished_at ? formatExact(job.finished_at) : "";
  if (job.state === "failed") {
    return (
      <Note tone="danger" icon={<ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-bad" />}>
        <p className="font-medium">{job.action === "set" ? "The update failed." : "Reading the server failed."}</p>
        <p>{endpointsFailureText(job.failure_code, view.upgrade_from)}</p>
        {when && <p className="text-xs text-ui-ink-muted">{when}</p>}
      </Note>
    );
  }
  if (job.action === "set") {
    const unchanged = job.result?.status === "unchanged";
    return (
      <Note tone="ok" icon={<CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-good" />}>
        <p className="font-medium">{unchanged ? "The server already pointed at this panel." : "The server now points at this panel."}</p>
        {!unchanged && job.result && (
          <p>
            {job.result.retagged ?? 0} image tags moved to the new registry host. Reporting agent:{" "}
            {AGENT_TEXT[job.result.agent] ?? job.result.agent}.
          </p>
        )}
        {when && <p className="text-xs text-ui-ink-muted">{when}</p>}
      </Note>
    );
  }
  return null;
}

const AGENT_TEXT: Record<string, string> = {
  restarted: "restarted",
  not_enabled: "not enabled on this server",
  restart_failed: "did not restart",
  not_run: "not needed",
};

/**
 * "Panel endpoints" on the Server sheet (GAP 15), Owners only (the API refuses anyone else; the section is only shown
 * to them): what the server holds against this panel's own values, a warning when they differ, "Check now" (read only)
 * and "Update panel endpoints" (step-up, typed confirmation; one server, its client's servers or all servers).
 */
export function PanelEndpoints({ serverId }: { serverId: string }) {
  const [poll, setPoll] = useState(0);
  const query = useGetEndpointsQuery(serverId, { pollingInterval: poll, skipPollingIfUnfocused: true });
  const [look, looking] = useShowEndpointsMutation();
  const [error, setError] = useState<unknown>(null);
  const view = query.currentData;
  const working = Boolean(view?.latest && ENDPOINTS_WORKING.includes(view.latest.state));
  useEffect(() => setPoll(working ? ENDPOINTS_POLL_MS : 0), [working]);

  if (query.error) return <QueryError title="Could not load the panel endpoints" error={query.error} retry={query.refetch} />;
  if (!view) return <Spinner />;

  async function check() {
    setError(null);
    const result = await look({ serverId });
    if (result.error) setError(result.error);
  }

  const neverSet = view.current !== null && view.current.hooks_base_url === null;
  return (
    <div className="space-y-3">
      {view.panel.problem && (
        <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-warn" />}>
          <p>{endpointsFailureText(view.panel.problem, view.upgrade_from)}</p>
        </Note>
      )}
      {view.mismatch.length > 0 && (
        <Note tone="warn" icon={<AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-warn" />}>
          <p className="font-medium">This server does not point at this panel.</p>
          <p>
            {neverSet
              ? "Its reporting agent's address was never set."
              : "It still holds another panel's values."}{" "}
            Its next deployment or report would go elsewhere. Update its panel endpoints.
          </p>
        </Note>
      )}
      <Compare view={view} />
      {view.current && <p className="text-xs text-ui-ink-muted">Read from the server {formatExact(view.current.seen_at)}.</p>}
      <Latest view={view} />
      <FormError message={error ? describeApiError(error) : null} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="outline" disabled={working || looking.isLoading} onClick={check}>Check now</Button>
        <UpdateDialog view={view} working={working} />
      </div>
    </div>
  );
}
