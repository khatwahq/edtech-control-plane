import { FileKey2 } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type ClientDetail } from "@/features/fleet/fleetApi";
import { featureLabel } from "@/features/packages/featureRules";
import { useGetCatalogQuery } from "@/features/packages/packagesApi";
import { useT } from "@/i18n";
import type { FirstGatedOffer } from "@/lib/api/errors";
import { formatInstantDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { useRequestDeploymentMutation } from "./deploymentsApi";
import { useDeployErrorText } from "./logic";

/** The line the design gives this dialog (docs/design/first-gated-deploy.md §4 step 2), word for word. */
export const FIRST_GATED_LINE =
  "This server has never run a release. Gated modules stay OFF until the file is installed, right after the deploy.";

/**
 * What the deploy form shows under a `features_file_not_confirmed` refusal when the API says `first_gated_available`
 * (an Owner, one fresh server, the client's shippable file): the way to the "First deploy with features file" dialog.
 */
export function FirstGatedOption({ onChoose }: { onChoose: () => void }) {
  const fill = useFilledBoardText();
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
      <FileKey2 aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none text-t3" />
      <div className="grid justify-items-start gap-2.5">
        <p className="m-0"><strong className="font-semibold text-t1">{fill("This server has never run a release.")}</strong> {fill("As an Owner you may send the client's signed features file with its first deploy: the panel installs it right after the deploy.")}</p>
        <Button type="button" size="compact" variant="secondary" onClick={onChoose}>{fill("First deploy with features file")}</Button>
      </div>
    </div>
  );
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 border-b border-line py-2.5 last:border-0 sm:grid-cols-[110px_minmax(0,1fr)] sm:gap-3">
      <dt className="text-t3">{term}</dt>
      <dd className="m-0 min-w-0 break-words text-t1">{children}</dd>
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
  const fill = useFilledBoardText();
  const { language } = useT();
  const errorText = useDeployErrorText();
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
    toast.success(fill("First deploy requested. The pre-checks passed and the dry-run is starting."));
    onDone(result.data.deployments[0]?.id);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
        <DialogHeader><DialogTitle>{fill("First deploy with features file")}</DialogTitle></DialogHeader>
        <DialogDescription>{fill(FIRST_GATED_LINE)}</DialogDescription>
        <dl className="m-0 rounded-xl border border-line px-4 text-[13px]">
          <Row term={fill("Server")}><bdi dir="ltr" className="font-mono text-[12.5px] font-medium">{offer.server_label}</bdi></Row>
          <Row term={fill("Release")}><bdi dir="ltr" className="font-mono text-[12.5px] font-medium">{offer.tag}</bdi></Row>
          <Row term={fill("Features file")}>{fill("Version {n}", { n: offer.version })} · <bdi dir="ltr" className="font-mono text-[12px] text-t2">sha256 {offer.sha256_prefix}…</bdi></Row>
          <Row term={fill("Modules")}>{offer.modules.length ? offer.modules.map((key) => fill(featureLabel(catalog, key))).join(language === "ar" ? "، " : ", ") : fill("None")}</Row>
          <Row term={fill("Expires")}>{formatInstantDayIn(offer.expires_at, language)}</Row>
        </dl>
        <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{fill("Owners only. One code covers the deploy and the file; the trial run, the confirmation and the run follow as usual.")}</p>
        <form onSubmit={submit} className="grid gap-4">
          <Field label={fill("Type {slug} to confirm", { slug: client.slug })} hint={fill("The client's short name, exactly. It then asks for a new code.")}>
            <Input dir="ltr" className="font-mono rtl:text-end" value={typed} autoComplete="off" spellCheck={false} onChange={(event) => setTyped(event.target.value)} />
          </Field>
          <FormError message={error ? errorText(error) : null} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>{fill("Back · control")}</Button>
            <Button type="submit" disabled={!matches || sending.isLoading}>{fill("Request first deploy")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
