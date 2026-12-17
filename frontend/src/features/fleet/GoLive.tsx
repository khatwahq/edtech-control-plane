import { CircleCheck, CircleX } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { describeApiError } from "@/lib/api/errorMessages";

import type { ClientDetail } from "./fleetApi";
import { type LiveGate, useGetLiveGateQuery, useGoLiveMutation } from "./goLiveApi";

const STAGE_TEXT = {
  uat: "UAT: the client's platform runs with test data and no real students.",
  live: "Live: the client's platform is in real use, with real students.",
} as const;

/** The live gate's checks, each with pass or fail and the server's reason. */
function Checks({ gate }: { gate: LiveGate }) {
  return (
    <ul aria-label="Live gate checks" className="space-y-2">
      {gate.checks.map((check) => (
        <li key={check.key} className="flex items-start gap-2 text-sm">
          {check.ok
            ? <CircleCheck aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-green-700" />
            : <CircleX aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-red-700" />}
          <div className="min-w-0">
            <p className="font-medium text-gray-900">
              {check.label}
              <span className="sr-only">{check.ok ? ": passes" : ": not met"}</span>
            </p>
            <p className="text-gray-600">{check.reason}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

function GoLiveForm({ client, gate, onDone }: { client: Pick<ClientDetail, "id" | "name" | "slug">; gate: LiveGate; onDone: () => void }) {
  const [typed, setTyped] = useState("");
  const [goLive, sending] = useGoLiveMutation();
  const [error, setError] = useState<unknown>(null);
  const matches = typed.trim() === client.slug;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!matches || sending.isLoading) return;
    setError(null);
    const result = await goLive({ clientId: client.id, version: gate.version, confirm: typed.trim() });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(`${client.name} is live.`);
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <ul className="list-disc space-y-1 ps-5 text-sm">
        <li>The client&apos;s stage becomes Live: the same platform, now in real use.</li>
        <li>Going live is one way: a live client never goes back to UAT.</li>
        <li>From then on, a deployment to this client needs deploy.live.</li>
        <li>Every Owner is told, and the audit log records who did it.</li>
      </ul>
      <Field label={`Type ${client.slug} to confirm`} hint="The client's slug, exactly. Going live asks for a fresh code from your authenticator app.">
        <Input value={typed} autoComplete="off" spellCheck={false} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={!matches || sending.isLoading}>Go live</Button>
      </DialogFooter>
    </form>
  );
}

/**
 * The client's stage (UAT or Live) and the live gate (backend deployments.golive): its checks, each with pass or fail and
 * why, for every client reader. For clients.manage: "Go live", disabled with the reason until every check passes, then a
 * dialog with the client's slug typed and a step-up (purpose clients.go_live, asked for by the base query). Back to UAT
 * is never offered (the server says why). The server checks everything again.
 */
export function StageSection({ client, canManage }: { client: Pick<ClientDetail, "id" | "name" | "slug" | "stage" | "status">; canManage: boolean }) {
  const { currentData: answer, error, refetch, isFetching } = useGetLiveGateQuery(client.id);
  // only an answer of the expected shape is shown; anything else reads as "could not load"
  const gate = answer && Array.isArray(answer.checks) && answer.back_to_uat ? answer : undefined;
  const malformed = Boolean(answer) && !gate;
  const [open, setOpen] = useState(false);
  const stage = gate?.stage ?? client.stage;
  const failing = gate ? gate.checks.filter((check) => !check.ok).length : 0;
  const offerGoLive = canManage && stage === "uat" && client.status !== "archived";

  return (
    <section aria-labelledby="stage-heading" className="space-y-3 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="stage-heading" className="text-base font-semibold text-gray-900">Stage</h3>
        <Badge variant={stage === "live" ? "success" : "silver"}>{stage === "live" ? "Live" : "UAT"}</Badge>
        {offerGoLive && gate && (
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogTrigger asChild>
              <Button type="button" size="sm" className="ms-auto" disabled={!gate.met} aria-describedby={gate.met ? undefined : "go-live-why"}>
                Go live
              </Button>
            </DialogTrigger>
            {open && (
              <DialogContent className="sm:max-w-[560px] max-h-[90vh] overflow-y-auto">
                <DialogHeader>
                  <DialogTitle>Take {client.name} live?</DialogTitle>
                </DialogHeader>
                <DialogDescription className="sr-only">Going live moves the client from UAT to Live, for good.</DialogDescription>
                <GoLiveForm client={client} gate={gate} onDone={() => setOpen(false)} />
              </DialogContent>
            )}
          </Dialog>
        )}
        {stage === "live" && canManage && (
          <Button type="button" size="sm" variant="outline" className="ms-auto" disabled aria-describedby="back-to-uat-why">
            Back to UAT
          </Button>
        )}
      </div>
      <p className="text-sm text-gray-700">{STAGE_TEXT[stage]}</p>
      {error || malformed ? (
        <div className="flex items-center gap-2 text-sm text-gray-700">
          <span>Could not load the live gate&apos;s checks.</span>
          <Button type="button" size="sm" variant="outline" disabled={isFetching} onClick={() => void refetch()}>Try again</Button>
        </div>
      ) : !gate ? (
        <p className="text-sm text-gray-500">Loading the live gate&apos;s checks…</p>
      ) : stage === "live" ? (
        <p id="back-to-uat-why" className="text-sm text-gray-700">Back to UAT is not possible. {gate.back_to_uat.reason}</p>
      ) : (
        <>
          <h4 className="text-sm font-semibold text-gray-900">Live gate</h4>
          <Checks gate={gate} />
          {!gate.met && (
            <p id="go-live-why" role="note" className="rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-gray-900">
              {failing === 1 ? "Go live is not possible yet: 1 check is not met." : `Go live is not possible yet: ${failing} checks are not met.`}{" "}
              Each one says why above.
            </p>
          )}
        </>
      )}
    </section>
  );
}
