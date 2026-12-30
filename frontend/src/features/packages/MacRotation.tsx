import { KeyRound } from "lucide-react";
import { type ChangeEvent, type FormEvent, type ReactNode, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { FeatureBadges } from "./FeaturePicker";
import type { CatalogFeature } from "./packagesApi";
import { macRotationText } from "./refusals";
import {
  type Deliveries,
  type MacRotation,
  type MacRotationCheck,
  type MacRotationState,
  useCheckMacRotationMutation,
  useRequestMacRotationMutation,
} from "./signerApi";

/** The largest rotation file the panel reads (backend features.signer.MAX_FILE_BYTES). */
const MAX_BYTES = 65_536;

/** The refusal sentence of an upload: the panel's own words for its code, else the server's message. */
function uploadError(error: unknown): string | null {
  if (!error) return null;
  const code = (error as { code?: string }).code;
  const text = code ? macRotationText(code) : code;
  return text && text !== code ? text : describeApiError(error);
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[116px_minmax(0,1fr)] gap-3 py-2.5">
      <dt className="text-[13px] text-t3">{label}</dt>
      <dd className="m-0 min-w-0">{children}</dd>
    </div>
  );
}

/** Read left to right, and as wide as its text: in Arabic it stands at the right edge, under the other values. */
const MONO = "block w-fit max-w-full break-all text-start font-mono text-xs";

function Summary({ checked, catalog }: { checked: MacRotationCheck; catalog: CatalogFeature[] | undefined }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  return (
    <dl className="m-0 divide-y divide-line text-[13.5px] text-t1" aria-label={fill("What the rotation says")}>
      <Row label="sha256"><span dir="ltr" className={MONO}>{checked.sha256}</span></Row>
      <Row label={fill("From the Mac key")}><span dir="ltr" className={MONO}>{checked.old_fingerprint}</span></Row>
      <Row label={fill("To the panel's key")}><span dir="ltr" className={MONO}>{checked.new_fingerprint}</span></Row>
      <Row label={fill("Expires")}><time dateTime={checked.expires_at}>{formatExactIn(checked.expires_at, language)}</time> {fill("(Cairo time)")}</Row>
      <Row label={fill("The file sent with it")}>
        <p className="m-0 mb-1.5">{fill("Every module ON, signed by the panel's key:")}</p>
        <FeatureBadges catalog={catalog} features={checked.features} />
      </Row>
    </dl>
  );
}

function MoveForm({ clientId, catalog, onDone }: { clientId: string; catalog: CatalogFeature[] | undefined; onDone: () => void }) {
  const fill = useFilledBoardText();
  const [text, setText] = useState("");
  const [checked, setChecked] = useState<MacRotationCheck | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [check, checking] = useCheckMacRotationMutation();
  const [ask, asking] = useRequestMacRotationMutation();
  const fields = fieldErrors(error);
  const picker = useRef<HTMLInputElement>(null);

  function changed(next: string) {
    setText(next);
    setChecked(null);
    setError(null);
  }

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > MAX_BYTES) {
      changed("");
      setError({ code: "too_large" });
      return;
    }
    changed(await file.text());
  }

  async function runCheck() {
    if (!text || checking.isLoading) return;
    setError(null);
    const result = await check({ clientId, rotation: text });
    if (result.error) {
      setError(result.error);
      return;
    }
    setChecked(result.data);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!checked || !reason.trim() || asking.isLoading) return;
    setError(null);
    const result = await ask({ clientId, rotation: text, reason });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(fill("Sent to the signer. It is held first, and every Owner is told."));
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <Field label={fill("Rotation file")} hint={fill("The rotation.json the Mac wrote, unchanged. Choose the file or paste its text.")}>
        <div>
          {/* the native picker stays hidden: the panel's Button opens it */}
          <input ref={picker} type="file" accept=".json,application/json" tabIndex={-1} aria-hidden="true" className="sr-only"
            onChange={(event) => void pick(event)} />
          <Button type="button" variant="outline" size="sm" onClick={() => picker.current?.click()}>{fill("Choose the rotation file")}</Button>
        </div>
      </Field>
      <Field label={fill("Or paste it")}>
        <Textarea rows={5} dir="ltr" spellCheck={false} className="font-mono text-xs" value={text} onChange={(event) => changed(event.target.value)} />
      </Field>
      {!checked && (
        <div><Button type="button" variant="outline" loading={checking.isLoading} disabled={!text} onClick={() => void runCheck()}>{fill("Check the file")}</Button></div>
      )}
      {checked && (
        <>
          <Summary checked={checked} catalog={catalog} />
          <p className="m-0 text-[13px] leading-[1.65] text-t2">
            {fill("Compare the sha256 with the one the Mac printed. After you confirm, the request is held for {minutes} minutes, every Owner is told and any Owner may cancel it. Then the panel sends the rotation and this file together to each server.", { minutes: checked.hold_minutes })}
          </p>
          <Field label={fill("Reason")} hint={fill("Why this client moves now. Every Owner sees it during the hold.")}>
            <Textarea required aria-required="true" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
          <FormError message={fields.reason?.join(" ")} />
        </>
      )}
      <FormError message={!fields.reason ? fill(uploadError(error) ?? "") : null} />
      {checked && (
        <DialogFooter>
          <Button type="submit" loading={asking.isLoading} disabled={!reason.trim()}>{fill("Ask the signer")}</Button>
        </DialogFooter>
      )}
    </form>
  );
}

/**
 * GAP 7 (design/signer.md §6.6): the one screen exception to "the Mac key is only used on the Mac". An Owner with
 * features.sign uploads the rotation the Mac signed; the panel checks it and shows what it says, then the request
 * takes a fresh code (step-up purpose features.mac_rotation) and the signer's hold.
 */
export function MacRotationDialog({ clientId, clientName, catalog }: { clientId: string; clientName: string; catalog: CatalogFeature[] | undefined }) {
  const [open, setOpen] = useState(false);
  const fill = useFilledBoardText();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="sm" variant="outline">{fill("Move to the panel's key")}</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[680px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{fill("Move {client} to the panel's key", { client: clientName })}</DialogTitle></DialogHeader>
          <DialogDescription>
            {fill("Upload the key rotation the owner signed on the Mac for this client. The panel checks its signature with the Mac's public key, that it moves to the panel's active key, that it is for this client and not expired. Nothing is stored until you confirm, with a fresh code from your authenticator app.")}
          </DialogDescription>
          <MoveForm clientId={clientId} catalog={catalog} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

const STATE_TEXT: Record<MacRotationState, string> = {
  held: "Held: waiting for its hold to end",
  signed: "File signed: waiting for its delivery",
  delivered: "Being delivered",
  confirmed: "Done: the client trusts the panel's key",
  partial: "Partly done: some servers still on the Mac key",
  failed: "Failed: the servers keep the Mac key",
  refused: "Refused by the signer",
  cancelled: "Cancelled",
};

const STATE_TONES: Record<MacRotationState, BadgeTone> = {
  held: "warn", signed: "neutral", delivered: "neutral", confirmed: "ok", partial: "warn", failed: "bad", refused: "bad", cancelled: "neutral",
};

/** How many servers in service confirmed the rotation's file, of how many. */
function progress(rotation: MacRotation, deliveries: Deliveries | undefined): { done: number; total: number } | null {
  if (!rotation.file || !deliveries) return null;
  const done = deliveries.servers.filter((server) =>
    deliveries.results.some((row) => row.file === rotation.file && row.server === server.id && row.state === "confirmed"),
  ).length;
  return deliveries.servers.length ? { done, total: deliveries.servers.length } : null;
}

/** The newest Mac rotation of the client: its state, both keys and how many servers confirmed it. */
export function MacRotationStatus({ rotation, deliveries }: { rotation: MacRotation; deliveries: Deliveries | undefined }) {
  const tx = useFilledBoardText();
  const { language } = useT();
  const count = progress(rotation, deliveries);
  return (
    <section aria-label={tx("Move to the panel's key")} className="space-y-2 rounded-xl border border-line p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <KeyRound aria-hidden="true" className="h-4 w-4 text-t3" />
        <span className="font-medium">{tx("Move to the panel's key")}:</span>
        <StatusBadge tone={STATE_TONES[rotation.state]}>{tx(STATE_TEXT[rotation.state])}</StatusBadge>
        {count && (
          <span className="tabular-nums text-t3">
            {tx(count.total === 1 ? "{done} of {total} server confirmed" : "{done} of {total} servers confirmed", count)}
          </span>
        )}
      </div>
      <dl className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)] gap-x-2 gap-y-1 text-xs">
        <dt className="text-t3">{tx("From the Mac key")}</dt>
        <dd className="min-w-0 break-all font-mono"><bdi>{rotation.old_fingerprint}</bdi></dd>
        <dt className="text-t3">{tx("To the panel's key")}</dt>
        <dd className="min-w-0 break-all font-mono"><bdi>{rotation.new_fingerprint}</bdi></dd>
        <dt className="text-t3">{tx("Uploaded by")}</dt>
        <dd className="min-w-0 break-words"><span dir="auto">{rotation.uploaded_by ?? "—"}</span></dd>
        <dt className="text-t3">{tx("Rotation expires")}</dt>
        <dd><time dateTime={rotation.expires_at}>{formatExactIn(rotation.expires_at, language)}</time> {tx("(Cairo time)")}</dd>
      </dl>
      {rotation.state === "partial" && (
        <p className="text-xs">
          {tx("The servers that confirmed it trust the panel's key and are renewed as usual. The others keep the Mac key and their Mac-signed file, and get no other file: sign a new rotation on the Mac to move them.")}
        </p>
      )}
      {rotation.state === "failed" && (
        <p className="text-xs">{tx("Nothing was switched off: the servers keep their Mac-signed file. Sign a new rotation on the Mac to try again.")}</p>
      )}
    </section>
  );
}
