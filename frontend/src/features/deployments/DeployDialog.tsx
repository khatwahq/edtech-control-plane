import { Info, Lock, type LucideIcon, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { DeploymentsIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Label } from "@/components/ui/label";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { type ClientDetail, useGetServersQuery } from "@/features/fleet/fleetApi";
import { ELIGIBILITY_TEXT, SERVER_STATUS_LABELS, labelOf } from "@/features/fleet/labels";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatInstantDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { describeCodeIn, warningIn } from "./codes";
import { type EligibleRelease, useRequestDeploymentMutation } from "./deploymentsApi";
import { FirstGatedDialog, FirstGatedOption } from "./FirstGatedDialog";
import { useDeployErrorText } from "./logic";

const IN_SERVICE = new Set(["provisioned", "ready", "maintenance"]);

const NOTE = { warn: "bg-warn-tint text-warn-text", plain: "bg-soft text-t2" };

/** A line that needs attention, with its icon. */
export function Note({ id, icon: Icon, tone = "warn", children }: { id?: string; icon: LucideIcon; tone?: keyof typeof NOTE; children: ReactNode }) {
  return (
    <div id={id} role="note" className={cn("flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.65]", NOTE[tone])}>
      <Icon aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** The live gate, in one sentence everywhere it shows (PHASES.md, "Gate: first live client"). */
export function LiveGateNote() {
  const fill = useFilledBoardText();
  const { language } = useT();
  return <Note icon={Lock}><strong className="font-semibold">{fill("The live gate is closed.")}</strong> {describeCodeIn("live_gate_closed", language)}</Note>;
}

function DeployForm({ client, release: first, releases, warnings, onDone }: {
  client: ClientDetail;
  release?: string;
  releases: EligibleRelease[];
  warnings: Record<string, string[]>;
  onDone: (deploymentId?: string) => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const errorText = useDeployErrorText();
  const servers = useGetServersQuery({
    client: client.id, status: "", provider: "", assigned: "", search: "", archived: "", page: 1, page_size: 200,
  });
  const candidates = (servers.currentData?.results ?? []).filter((server) => IN_SERVICE.has(server.status) && !server.archived_at);
  const [release, setRelease] = useState(releases.some((row) => row.id === first) ? first! : "");
  const [chosen, setChosen] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [send, sending] = useRequestDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const [firstGatedOpen, setFirstGatedOpen] = useState(false);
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
    toast.success(fill("Deployment requested. The pre-checks passed and the dry-run is starting."));
    onDone(result.data.deployments.length === 1 ? result.data.deployments[0]!.id : undefined);
  }

  if (!releases.length) {
    return (
      <Note icon={Info} tone="plain">{fill("No release can go to this client now: none is ready, built for it, and at or below the version it is held at.")}</Note>
    );
  }
  return (
    <form onSubmit={submit} className="grid gap-5">
      <Field label={fill("Release")} hint={fill("Only the releases this client may receive are listed.")}>
        <SelectField
          value={release}
          onValueChange={setRelease}
          aria-label={fill("Release")}
          options={[
            { value: "", label: fill("Choose a release"), disabled: true },
            ...releases.map((item) => ({
              value: item.id,
              label: item.published_at ? fill("{tag} · {day}", { tag: item.tag, day: formatInstantDayIn(item.published_at, language) }) : item.tag,
            })),
          ]}
        />
      </Field>
      <fieldset className="m-0 grid gap-2 border-0 p-0">
        <legend className="mb-2 p-0 text-[13px] font-medium text-t1">{fill("Servers")}</legend>
        {servers.isError ? (
          <QueryError title={fill("Could not load this client's servers")} error={servers.error} retry={servers.refetch} />
        ) : !servers.currentData ? (
          <Spinner />
        ) : candidates.length ? (
          candidates.map((server) => {
            const checked = chosen.includes(server.id);
            const codes = warnings[server.id] ?? [];
            const noteIds = codes.map((code) => `deploy-server-${server.id}-${code}`);
            return (
              <div key={server.id} className={cn("grid gap-2.5 rounded-lg border px-3.5 py-2.5", checked ? "border-primary bg-brand-soft" : "border-line")}>
                <div className="flex items-start gap-3">
                  <Checkbox
                    id={`deploy-server-${server.id}`}
                    checked={checked}
                    className="mt-0.5"
                    aria-describedby={noteIds.length ? noteIds.join(" ") : undefined}
                    onCheckedChange={(next) =>
                      setChosen((current) => (next === true ? [...current, server.id] : current.filter((value) => value !== server.id)))}
                  />
                  <Label htmlFor={`deploy-server-${server.id}`} className="grid min-w-0 flex-1 gap-0.5 font-normal">
                    <span dir="ltr" className="block w-fit max-w-full truncate font-mono text-[13px] font-medium text-t1">{server.label}</span>
                    <span className="text-[12px] text-t3">
                      {fill(labelOf(SERVER_STATUS_LABELS, server.status))} · {server.installed_release_tag ? fill("runs {tag}", { tag: server.installed_release_tag }) : fill("no version recorded")}
                    </span>
                  </Label>
                </div>
                {codes.map((code, index) => <Note key={code} id={noteIds[index]} icon={TriangleAlert}>{warningIn(code, language, server.status === "provisioned" && !server.installed_release_tag)}</Note>)}
              </div>
            );
          })
        ) : (
          <p className="m-0 text-[13px] text-t3">{fill("This client has no server in service.")}</p>
        )}
      </fieldset>
      <Field label={fill("Reason")} hint={fill("Why this release goes to these servers now. It stays with the deployment.")}>
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? errorText(error) : null} />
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
          {fill("Request deployment")}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** What a deployment goes through, before anything is chosen. */
export function DeploySteps() {
  const fill = useFilledBoardText();
  return <DialogDescription>{fill("The pre-checks run first, then a trial run that changes nothing. You then confirm and start it yourself within 30 minutes. Asking for it and confirming it each need a new code from your authenticator app.")}</DialogDescription>;
}

/** The form for this client, or why there is none. `onDone` closes the dialog; one deployment then opens its page. */
export function DeployChoice({ client, release, releases, warnings, onDone }: {
  client: ClientDetail;
  /** Chosen before the form opened; left empty when this client may not receive it. */
  release?: string;
  releases: EligibleRelease[] | undefined;
  warnings?: Record<string, string[]>;
  onDone: () => void;
}) {
  const navigate = useNavigate();
  const fill = useFilledBoardText();
  if (client.stage === "live") return <LiveGateNote />;
  if (!client.update_eligibility.allowed) {
    return <Note icon={Info} tone="plain">{fill(ELIGIBILITY_TEXT[client.update_eligibility.reason] ?? "This client may not receive updates now.")}</Note>;
  }
  if (!releases) return <Spinner />;
  return (
    <DeployForm client={client} release={release} releases={releases} warnings={warnings ?? {}}
      onDone={(deploymentId) => {
        onDone();
        if (deploymentId) void navigate(`/deployments/${encodeURIComponent(deploymentId)}`);
      }} />
  );
}

/**
 * "Deploy" on a client (design/phase-3.md §5.1 step 1): pick one of the releases the client may receive, its servers
 * and a reason; the server runs the pre-checks and asks for a fresh code (step-up `deploy.request`). A server with a
 * pre-check warning (no monitoring agent yet) shows it under its name: its deployment may go ahead. A live client shows
 * the closed live gate instead, and a client that may not receive updates says why.
 */
export function DeployDialog({ client, releases, warnings }: {
  client: ClientDetail;
  releases: EligibleRelease[] | undefined;
  /** The pre-checks' warnings by server id (the client's deployments answer); none while it loads. */
  warnings?: Record<string, string[]>;
}) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button"><DeploymentsIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{fill("Deploy · control")}</Button>
      </DialogTrigger>
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{fill("Deploy to {name}", { name: client.name })}</DialogTitle></DialogHeader>
          <DeploySteps />
          <DeployChoice client={client} releases={releases} warnings={warnings} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
