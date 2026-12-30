import { Info, Lock, Rocket, TriangleAlert } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { formatInstantDay } from "@/lib/datetime";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { type ClientDetail, useGetServersQuery } from "@/features/fleet/fleetApi";
import { ELIGIBILITY_TEXT, SERVER_STATUS_LABELS, labelOf } from "@/features/fleet/labels";

import { REFUSAL_TEXT, WARNING_TEXT } from "./codes";
import { type EligibleRelease, useRequestDeploymentMutation } from "./deploymentsApi";
import { FirstGatedDialog, FirstGatedOption } from "./FirstGatedDialog";
import { LiveSiteNote } from "./LiveApproval";
import { deployErrorText } from "./logic";

const IN_SERVICE = new Set(["provisioned", "ready", "maintenance"]);

/** A client marked live without the go-live record (`went_live_at`): the API refuses it live_gate_closed. */
function LiveGateNote() {
  return (
    <div role="note" className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-foreground">
      <Lock aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" />
      <p>
        <span className="font-semibold">The live gate is closed.</span> {REFUSAL_TEXT.live_gate_closed}
      </p>
    </div>
  );
}

/** A pre-check warning on one server: the deployment may go ahead (deployments.prechecks WARNINGS). */
function ServerWarning({ id, code }: { id: string; code: string }) {
  return (
    <div id={id} role="note" className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-foreground">
      <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" />
      <p>{WARNING_TEXT[code] ?? `Pre-check warning: ${code.replaceAll("_", " ")}.`}</p>
    </div>
  );
}

function DeployForm({ client, releases, warnings, onDone }: {
  client: ClientDetail;
  releases: EligibleRelease[];
  warnings: Record<string, string[]>;
  onDone: (deploymentId?: string) => void;
}) {
  const servers = useGetServersQuery({
    client: client.id, status: "", provider: "", assigned: "", search: "", archived: "", page: 1, page_size: 200,
  });
  const candidates = (servers.currentData?.results ?? []).filter((server) => IN_SERVICE.has(server.status) && !server.archived_at);
  const [release, setRelease] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [send, sending] = useRequestDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const [firstGatedOpen, setFirstGatedOpen] = useState(false);
  const tx = useBoardText();
  const fields = fieldErrors(error);
  // GAP 11b: the API offers an Owner's first deploy with the client's features file on this refusal only
  const offer = (error as ApiError | null)?.code === "features_file_not_confirmed" && (error as ApiError).first_gated_available
    ? (error as ApiError).first_gated ?? null
    : null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.isLoading || !release || !chosen.length || !reason.trim()) return;
    setError(null);
    const result = await send({ clientId: client.id, release, servers: chosen, reason: reason.trim() });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success("Deployment requested. The pre-checks passed and the dry-run is starting.");
    onDone(result.data.deployments.length === 1 ? result.data.deployments[0]!.id : undefined);
  }

  if (!releases.length) {
    return (
      <p className="text-sm text-muted-foreground">
        No release can go to this client now: none is available, mirrored and built for it, and at or below its pin.
        {client.stage === "live" && <> {tx("A live client also needs a release whose signature the panel checked.")}</>}
      </p>
    );
  }
  return (
    <form onSubmit={submit} className="grid gap-5">
      <Field label="Release" hint="Only the releases this client may receive are listed.">
        <SelectField
          value={release}
          onValueChange={setRelease}
          aria-label="Release"
          options={[
            { value: "", label: "Choose a release", disabled: true },
            ...releases.map((item) => ({
              value: item.id,
              label: item.published_at ? `${item.tag} (published ${formatInstantDay(item.published_at)})` : item.tag,
            })),
          ]}
        />
      </Field>
      <fieldset className="grid gap-3">
        <legend className="mb-3 text-sm font-medium after:content-[':']">Servers</legend>
        {servers.isError ? (
          <QueryError title="Could not load this client's servers" error={servers.error} retry={servers.refetch} />
        ) : !servers.currentData ? (
          <Spinner />
        ) : candidates.length ? (
          candidates.map((server) => {
            const checked = chosen.includes(server.id);
            const codes = warnings[server.id] ?? [];
            const noteIds = codes.map((code) => `deploy-server-${server.id}-${code}`);
            return (
              <div key={server.id} className="grid gap-2 rounded-lg border border-border bg-white px-3 py-2">
                <div className="flex items-start gap-3">
                  <Checkbox
                    id={`deploy-server-${server.id}`}
                    checked={checked}
                    className="mt-0.5"
                    aria-describedby={noteIds.length ? noteIds.join(" ") : undefined}
                    onCheckedChange={(next) =>
                      setChosen((current) => (next === true ? [...current, server.id] : current.filter((value) => value !== server.id)))}
                  />
                  <Label htmlFor={`deploy-server-${server.id}`} className="grid gap-0.5 font-normal">
                    <span className="font-medium text-gray-900">{server.label}</span>
                    <span className="text-xs text-muted-foreground">
                      {labelOf(SERVER_STATUS_LABELS, server.status)} · {server.installed_release_tag ? `runs ${server.installed_release_tag}` : "no version recorded"}
                    </span>
                  </Label>
                </div>
                {codes.map((code, index) => <ServerWarning key={code} id={noteIds[index]!} code={code} />)}
              </div>
            );
          })
        ) : (
          <p className="text-sm text-muted-foreground">This client has no server in service.</p>
        )}
      </fieldset>
      <Field label="Reason" hint="Why this release goes to these servers now. Kept with the deployment; the audit log records only that a reason was given.">
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? deployErrorText(error) : null} />
      {offer && (
        <>
          <FirstGatedOption onChoose={() => setFirstGatedOpen(true)} />
          <FirstGatedDialog
            client={client}
            offer={offer}
            reason={reason.trim()}
            open={firstGatedOpen}
            onOpenChange={setFirstGatedOpen}
            onDone={(deploymentId) => {
              setFirstGatedOpen(false);
              onDone(deploymentId);
            }}
          />
        </>
      )}
      <DialogFooter>
        <Button type="submit" disabled={sending.isLoading || !release || !chosen.length || !reason.trim()}>
          Request deployment
        </Button>
      </DialogFooter>
    </form>
  );
}

/**
 * "Deploy" on a client (design/phase-3.md §5.1 step 1): pick one of the releases the client may receive, its servers
 * and a reason; the server runs the pre-checks and asks for a fresh code (step-up `deploy.request`). A server with a
 * pre-check warning (no monitoring agent yet) shows it under its name: its deployment may go ahead. For a live client
 * the form says so and what follows; one with no go-live record shows the closed gate instead, and a client that may not
 * receive updates says why.
 */
export function DeployDialog({ client, releases, warnings }: {
  client: ClientDetail;
  releases: EligibleRelease[] | undefined;
  /** The pre-checks' warnings by server id (the client's deployments answer); none while it loads. */
  warnings?: Record<string, string[]>;
}) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const tx = useBoardText();
  const live = client.stage === "live";
  const gateClosed = live && !client.went_live_at;
  const blocked = !client.update_eligibility.allowed;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" className="gap-1.5"><Rocket aria-hidden="true" className="h-4 w-4" />Deploy</Button>
      </DialogTrigger>
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Deploy to {client.name}</DialogTitle></DialogHeader>
          <DialogDescription>
            The pre-checks run first, then a dry-run that changes nothing. You then confirm by typing the client&apos;s
            slug and start the run yourself, within 30 minutes of the dry-run. Each step asks for a fresh code from your
            authenticator app and is recorded in the audit log.
          </DialogDescription>
          {live && !gateClosed && !blocked && (
            <LiveSiteNote>{tx("After the dry-run a second person approves it, or an Owner writes why they deploy alone. Only then can the run start.")}</LiveSiteNote>
          )}
          {gateClosed ? (
            <LiveGateNote />
          ) : blocked ? (
            <div role="note" className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground">
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
              <p>{ELIGIBILITY_TEXT[client.update_eligibility.reason] ?? "This client may not receive updates now."}</p>
            </div>
          ) : !releases ? (
            <Spinner />
          ) : (
            <DeployForm
              client={client}
              releases={releases}
              warnings={warnings ?? {}}
              onDone={(deploymentId) => {
                setOpen(false);
                if (deploymentId) navigate(`/deployments/${encodeURIComponent(deploymentId)}`);
              }}
            />
          )}
        </DialogContent>
      )}
    </Dialog>
  );
}
