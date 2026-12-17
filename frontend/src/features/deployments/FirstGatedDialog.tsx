import { FileKey2, ShieldCheck } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type ClientDetail } from "@/features/fleet/fleetApi";
import { FeatureBadges } from "@/features/packages/FeaturePicker";
import { useGetCatalogQuery } from "@/features/packages/packagesApi";
import type { FirstGatedOffer } from "@/lib/api/errors";
import { formatInstantDay } from "@/lib/datetime";

import { useRequestDeploymentMutation } from "./deploymentsApi";
import { deployErrorText } from "./logic";

/** The line the design gives this dialog (docs/design/first-gated-deploy.md §4 step 2), word for word. */
export const FIRST_GATED_LINE =
  "This server has never run a release. Gated modules stay OFF until the file is installed, right after the deploy.";

/**
 * What the deploy form shows under a `features_file_not_confirmed` refusal when the API says `first_gated_available`
 * (an Owner, one fresh server, the client's shippable file): the way to the "First deploy with features file" dialog.
 */
export function FirstGatedOption({ onChoose }: { onChoose: () => void }) {
  return (
    <div role="note" className="grid gap-3 rounded-xl border border-ui-line bg-ui-tint-primary p-3 text-sm text-ui-primary-ink">
      <p className="flex items-start gap-2">
        <FileKey2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-primary-ink" />
        <span>
          <span className="font-semibold">This server has never run a release.</span> As an Owner you may ship the
          client&apos;s signed features file with its first deploy: the panel installs it right after the deploy.
        </span>
      </p>
      <div><Button type="button" size="sm" variant="outline" onClick={onChoose}>First deploy with features file</Button></div>
    </div>
  );
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 sm:grid-cols-3 sm:gap-3">
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="min-w-0 break-words sm:col-span-2">{children}</dd>
    </div>
  );
}

/**
 * "First deploy with features file" (GAP 11b, docs/design/first-gated-deploy.md §4 step 2): an Owner ships the
 * client's signed features file with the first deploy of a fresh server. It shows the server, the release and the
 * file (version, the start of its sha256, its modules, its expiry), and the design's line. The Owner types the
 * client's slug; the server checks everything again and asks for a fresh code (step-up `deploy.first_gated`). The
 * dry-run, the confirmation and the run then go as for any deployment.
 */
export function FirstGatedDialog({ client, offer, reason, open, onOpenChange, onDone }: {
  client: ClientDetail;
  offer: FirstGatedOffer;
  /** The reason typed in the deploy form: it goes with this request too. */
  reason: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: (deploymentId?: string) => void;
}) {
  const me = useMe();
  const catalog = useGetCatalogQuery(undefined, { skip: !hasPermission(me, "features.manage") }).currentData?.features;
  const [typed, setTyped] = useState("");
  const [send, sending] = useRequestDeploymentMutation();
  const [error, setError] = useState<unknown>(null);
  const matches = typed.trim() === client.slug;

  async function submit(event: FormEvent) {
    event.preventDefault();
    // the dialog is portaled, but React bubbles its submit to the deploy form it sits in: stop it there
    event.stopPropagation();
    if (!matches || sending.isLoading) return;
    setError(null);
    const result = await send({
      clientId: client.id, release: offer.release, servers: [offer.server], reason,
      first_gated_file: offer.file, confirm: typed.trim(),
    });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success("First deploy requested. The pre-checks passed and the dry-run is starting.");
    onDone(result.data.deployments[0]?.id);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[600px] max-h-[90vh] overflow-y-auto">
        <DialogHeader><DialogTitle>First deploy with features file</DialogTitle></DialogHeader>
        <DialogDescription>{FIRST_GATED_LINE}</DialogDescription>
        <dl className="grid gap-3 rounded-2xl border border-ui-line bg-ui-card p-3 text-sm shadow-sm">
          <Row term="Server"><span className="font-medium text-ui-ink">{offer.server_label}</span></Row>
          <Row term="Release">{offer.tag}</Row>
          <Row term="Features file">
            Version {offer.version} · sha256 <code className="font-mono text-xs">{offer.sha256_prefix}…</code>
          </Row>
          <Row term="Modules"><FeatureBadges catalog={catalog} features={offer.modules} /></Row>
          <Row term="Expires">{formatInstantDay(offer.expires_at)}</Row>
        </dl>
        <p className="flex items-start gap-2 text-sm text-muted-foreground">
          <ShieldCheck aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
          Owner only. The panel installs this file in the same job, right after deploy.sh reports the deploy. Your code
          for this request covers both; the dry-run, the confirmation and the run follow as usual.
        </p>
        <form onSubmit={submit} className="grid gap-4">
          <Field label={`Type ${client.slug} to confirm`} hint="The client's slug, exactly. Requesting asks for a fresh code.">
            <Input value={typed} autoComplete="off" spellCheck={false} onChange={(event) => setTyped(event.target.value)} />
          </Field>
          <FormError message={error ? deployErrorText(error) : null} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Back</Button>
            <Button type="submit" disabled={!matches || sending.isLoading}>Request first deploy</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
