import { Hourglass, Info } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useT } from "@/i18n";
import type { Language } from "@/i18n/core";
import { formatExactIn } from "@/lib/datetime";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { FeatureBadges } from "./FeaturePicker";
import { type CatalogFeature, type ChosenPackage, useGetCatalogQuery } from "./packagesApi";
import { deliveryText, INSTALLER_TEXT, refusalText } from "./refusals";
import { deliverable, deliveriesOf, hasNoServer } from "./deliveryRules";
import { fileStateLabel } from "./fileStateLabel";
import { MacRotationDialog, MacRotationStatus } from "./MacRotation";
import { chosenSetLabel, KIND_LABELS, shortFingerprint } from "./signerLabels";
import {
  type Deliveries,
  type Delivery,
  type DeliveryServer,
  type FeatureFile,
  type RequestState,
  sentByItself,
  type SigningRequest,
  useCancelSigningRequestMutation,
  useDeliverFileMutation,
  useGetDeliveriesQuery,
  useGetFeatureFilesQuery,
  useGetMacRotationsQuery,
  useGetSignableQuery,
  useGetSigningRequestsQuery,
  useSignFeaturesMutation,
} from "./signerApi";
import { TakesAway } from "./TakesAway";
import { useRunsNow } from "./useRunsNow";
import { daysLeftText, deliverErrorText, fileVersionText, modulesText, signErrorText } from "./words";

const STATE_LABELS: Record<RequestState, string> = {
  pending: "Waiting for the signer",
  held: "Held · state",
  signed: "Signed",
  refused: "Refused",
  cancelled: "Cancelled",
};

const STATE_TONES: Record<RequestState, BadgeTone> = { pending: "neutral", held: "warn", signed: "ok", refused: "bad", cancelled: "neutral" };

/** A request still undecided: the lists are re-read every few seconds until the signer decides it. */
const UNDECIDED: RequestState[] = ["pending", "held"];
const POLL_MS = 10_000;

function StateBadge({ state }: { state: RequestState }) {
  const fill = useFilledBoardText();
  return <StatusBadge tone={STATE_TONES[state] ?? "neutral"}>{fill(STATE_LABELS[state] ?? state)}</StatusBadge>;
}

function ChosenSetLabel({ chosen }: { chosen: ChosenPackage }) {
  const label = chosenSetLabel(chosen, useFilledBoardText());
  return (
    <>
      <span className="font-medium">{label.title}</span>
      {label.note ? <span className="block text-[12.5px] text-t3">{label.note}</span> : null}
    </>
  );
}

/** The request's state in words: pending, signed, held until (Cairo time), refused (in plain words) or cancelled. */
export function RequestStateText({ row }: { row: SigningRequest }) {
  const now = new Date();
  const fill = useFilledBoardText();
  const { language } = useT();
  switch (row.state) {
    case "pending":
      return <span>{fill("Waiting for the signer.")}</span>;
    case "held":
      return <span>{fill("Held until {time} (Cairo time).", { time: formatExactIn(row.hold_ends_at, language) })}</span>;
    case "signed":
      return <span>{fill("Signed")} <RelativeTime value={row.decided_at} now={now} />. {fill("Its delivery is shown in the signed files below.")}</span>;
    case "refused":
      return <span>{fill("Refused: {why}", { why: fill(refusalText(row.refusal)) })}</span>;
    case "cancelled":
      return <span>{fill("Cancelled")} <RelativeTime value={row.decided_at} now={now} />.</span>;
    default:
      return <span>{row.state}</span>;
  }
}

function staleVersion(error: unknown): number | undefined {
  const apiError = error as Partial<ApiError> | undefined;
  return apiError?.code === "stale_version" && typeof apiError.version === "number" ? apiError.version : undefined;
}

export function SignForm({ clientId, catalog, onDone }: { clientId: string; catalog: CatalogFeature[] | undefined; onDone: () => void }) {
  const { currentData: data, error: loadError, refetch } = useGetSignableQuery(clientId);
  const [reason, setReason] = useState("");
  // the version this person saw: a refusal for a newer one shows the error, and the next send is a new decision
  const [version, setVersion] = useState<number | null>(null);
  const [sign, sending] = useSignFeaturesMutation();
  const now = useRunsNow(clientId);
  const fill = useFilledBoardText();
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);
  if (loadError) return <QueryError title={fill("Could not load the chosen package")} error={loadError} retry={refetch} />;
  if (!data) return <Spinner />;
  const chosen = data.chosen_package;
  const seen = version ?? data.version;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.isLoading || now.checking || !reason.trim()) return;
    setError(null);
    const result = await sign({ clientId, version: seen, reason });
    if (result.error) {
      setError(result.error);
      now.recheck();
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    toast.success(fill("Sent to the signer."));
    onDone();
  }

  if (!chosen) return <p className="m-0 text-[13px] text-t2">{fill("Choose a package for this client first: the signer signs the chosen set.")}</p>;
  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <dl className="m-0 divide-y divide-line text-[13.5px] text-t1">
        <div className="grid grid-cols-[116px_minmax(0,1fr)] gap-3 py-2.5">
          <dt className="text-[13px] text-t3">{fill("Package")}</dt>
          <dd className="m-0 min-w-0"><ChosenSetLabel chosen={chosen} /></dd>
        </div>
        <div className="grid grid-cols-[116px_minmax(0,1fr)] gap-3 py-2.5">
          <dt className="text-[13px] text-t3">{fill("Modules to sign")}</dt>
          <dd className="m-0 min-w-0"><FeatureBadges catalog={catalog} features={chosen.features} /></dd>
        </div>
      </dl>
      <TakesAway now={now} catalog={catalog} features={chosen.features} />
      <Field label={fill("Reason")} hint={fill("Why this client's file is signed now. Every Owner sees it if the file is held.")}>
        <Textarea required aria-required="true" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? fill(signErrorText(error)) : null} />
      <DialogFooter>
        <Button type="submit" loading={sending.isLoading} disabled={now.checking || !reason.trim()}>{fill("Ask the signer to sign")}</Button>
      </DialogFooter>
    </form>
  );
}

function SignDialog({ clientId, clientName, catalog }: { clientId: string; clientName: string; catalog: CatalogFeature[] | undefined }) {
  const [open, setOpen] = useState(false);
  const fill = useFilledBoardText();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="sm">{fill("Sign features file")}</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[680px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{fill("Sign the features file for {client}", { client: clientName })}</DialogTitle></DialogHeader>
          <DialogDescription>
            {fill("The panel's signer signs the chosen set into a features file. A file that removes a feature or changes suspension waits in a hold first, every Owner is told, and any Owner may cancel it. You will be asked for a fresh code from your authenticator app. Delivering the signed file to the client's servers is a separate step.")}
          </DialogDescription>
          <SignForm clientId={clientId} catalog={catalog} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function holdChange(row: SigningRequest, catalog: CatalogFeature[] | undefined, tx: FilledText): ReactNode {
  if (row.kind === "suspend") return tx("Suspends the client: the file switches the platform to suspended mode.");
  if (row.kind === "unsuspend") return tx("Un-suspends the client: the file switches suspended mode off.");
  if (row.kind === "rotation") return tx("Rotates the signing key the client's server trusts.");
  if (row.kind === "mac_rotation") return tx("Moves the client from the Mac key to the panel's key, with every module ON.");
  if (row.removed?.length) {
    return <span className="inline-flex flex-wrap items-center gap-1.5">{tx("Removes")} <FeatureBadges catalog={catalog} features={row.removed} /></span>;
  }
  return tx("Changes the client's suspended mode.");
}

/**
 * A held request (design/signer.md §5): what it removes or suspends, who asked and why, and when the hold ends in
 * Cairo time. Every reader sees it; only an Owner gets "Cancel" (a confirm dialog, then a fresh code for
 * features.hold_cancel). The server checks again.
 */
export function HeldBanner({ row, catalog, noServer }: { row: SigningRequest; catalog: CatalogFeature[] | undefined; noServer: boolean }) {
  const tx = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const [cancel] = useCancelSigningRequestMutation();
  const owner = isOwner(me);
  return (
    <section aria-label={tx("Held features file")} className="space-y-2 rounded-xl bg-warn-tint p-3 text-sm text-t1">
      <div className="flex items-start gap-2">
        <Hourglass aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warn-text" />
        <div className="min-w-0 space-y-1">
          <h4 className="font-semibold">
            {tx("Features file held until")} <time dateTime={row.hold_ends_at ?? undefined}>{formatExactIn(row.hold_ends_at, language)}</time> {tx("(Cairo time)")}
          </h4>
          <div>{holdChange(row, catalog, tx)}</div>
          <dl className="grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)] gap-x-2 gap-y-1">
            <dt className="text-t3">{tx("Asked by")}</dt>
            <dd className="min-w-0 break-words"><bdi className="font-sans">{row.requested_by ?? tx("the system")}</bdi></dd>
            <dt className="text-t3">{tx("Reason")}</dt>
            <dd className="min-w-0 whitespace-pre-wrap break-words"><bdi className="font-sans">{row.reason || "—"}</bdi></dd>
          </dl>
          <p>
            {row.kind !== "suspend"
              ? tx("The hold always runs its full time; then the signer checks everything again and signs. Any Owner may cancel it.")
              : row.approved_by
                ? tx("Approved by {name}: the signer checks everything again and signs it now.", { name: row.approved_by })
                : tx("When the hold ends, the signer checks everything again and signs. Any Owner may cancel it; another Owner (not the one who asked) may approve it now, on the client's details.")}
          </p>
          {sentByItself(row) && (
            <p className="font-medium">
              {tx(noServer
                ? "If nobody cancels it, it is then signed. Cancel it before that if it is not wanted."
                : "If nobody cancels it, it is then signed and sent to the client's server by itself. Cancel it before that if it is not wanted.")}
            </p>
          )}
        </div>
      </div>
      {owner && (
        <div className="ps-6">
          <ConfirmAction
            trigger="Cancel"
            danger
            title="Cancel this held features file?"
            confirmLabel="Cancel the request"
            success="Cancelled. Nothing will be signed for this request."
            description={
              <>
                <p>{tx("The request is cancelled and the signer never signs it. Every Owner can see it was cancelled, and it is recorded in the audit log.")}</p>
                <p>{tx("You will be asked for a fresh code from your authenticator app.")}</p>
              </>
            }
            version={0}
            run={async () => {
              const result = await cancel(row.id);
              const code = (result.error as { code?: string } | undefined)?.code;
              // owner_required is shared with maintenance: say what it means here
              if (code === "owner_required") return { error: { ...result.error, code: undefined, message: tx("Only an Owner can cancel a held features file.") } };
              if (code === "not_cancellable") {
                // the reloaded list takes this banner away, with its dialog: a toast stays
                const message = tx("The signer has already decided this request. The list has been reloaded.");
                toast.error(message);
                return { error: { ...result.error, code: undefined, message } };
              }
              return result;
            }}
          />
        </div>
      )}
    </section>
  );
}

/** One column of the two lists below: its heading, and what it shows of a row. */
interface Column<T> { id: string; header: string; cell: (row: T) => ReactNode }

/**
 * The two lists: everything is loaded, so they have no pages. Two equal columns that wrap, so a phone shows both, and
 * each heading starts where its values start.
 */
function RowsTable<T extends { id: string }>({ label, columns, rows }: { label: string; columns: Column<T>[]; rows: T[] }) {
  const fill = useFilledBoardText();
  return (
    <div className="overflow-hidden rounded-xl border border-line">
      <table aria-label={label} className="w-full! table-fixed border-collapse text-[13px] text-t1">
        <thead className="border-b border-line bg-soft">
          <tr>{columns.map((column) => <th key={column.id} scope="col" className="px-3.5 py-2.5 text-start text-[12.5px] font-medium text-t3">{column.header}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.length === 0 && <tr><td colSpan={columns.length} className="px-3.5 py-5 text-start text-t2">{fill("No results.")}</td></tr>}
          {rows.map((row) => (
            <tr key={row.id}>
              {columns.map((column) => <td key={column.id} className="whitespace-normal px-3.5 py-3 text-start align-top wrap-anywhere">{column.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The requests list: "Request" holds the kind, the state (held until, or why it was refused) and when it was decided;
 * "Requested" holds who asked, when, and the reason (three lines, the whole reason on hover).
 */
function requestColumns(now: Date, fill: FilledText, language: Language): Column<SigningRequest>[] {
  return [
    {
      id: "request", header: fill("Request"),
      cell: (request) => {
        return (
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{fill(KIND_LABELS[request.kind] ?? request.kind)}</span>
              <StateBadge state={request.state} />
            </div>
            {request.state === "held" && <p className="m-0 text-xs">{fill("until {time}", { time: formatExactIn(request.hold_ends_at, language) })}</p>}
            {request.state === "refused" && <p className="m-0 text-xs">{fill(refusalText(request.refusal))}</p>}
            <p className="m-0 text-xs text-t3">
              {request.decided_at ? <>{fill("Decided")} <RelativeTime value={request.decided_at} now={now} /></> : fill("Not decided yet")}
            </p>
          </div>
        );
      },
    },
    {
      id: "requested", header: fill("Requested · section"),
      cell: (request) => {
        return (
          <div className="space-y-1">
            <p className="m-0 wrap-anywhere">{request.requested_by ? <span dir="auto">{request.requested_by}</span> : fill("the system")}</p>
            <p className="m-0 text-xs text-t3"><RelativeTime value={request.created_at} now={now} /></p>
            <p className="m-0 text-xs line-clamp-3 whitespace-pre-wrap wrap-anywhere" title={request.reason || undefined}>{request.reason || "—"}</p>
          </div>
        );
      },
    },
  ];
}

const DELIVERY_TONES: Record<Delivery["state"], BadgeTone> = {
  queued: "neutral", running: "neutral", confirmed: "ok", refused: "bad", unknown: "warn", failed: "bad",
};

/** One server's delivery of one file, in words: the newest attempt decides, and it says why when it did not confirm. */
export function DeliveryState({ row, now, version }: { row: Delivery | undefined; now: Date; version: number }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (!row) return <span className="text-t3">{fill("Not delivered")}</span>;
  let label: string;
  let detail: ReactNode = null;
  switch (row.state) {
    case "queued":
    case "running":
      label = fill("Delivering");
      break;
    case "confirmed":
      label = fill("Confirmed version {version}", { version: fileVersionText(row.reported_version ?? version, language) });
      detail = row.confirmed_via === "report" ? fill("Confirmed by the server's report.") : null;
      break;
    case "refused":
      label = fill(row.result === "server_cannot_receive_features" ? "Server cannot receive yet" : "Refused");
      detail = row.result === "server_cannot_receive_features" ? fill(deliveryText(row.result)) : (
        <>{fill(deliveryText(row.result))}{row.installer_reason ? <> {fill("Reason given:")} {Object.hasOwn(INSTALLER_TEXT, row.installer_reason) ? fill(INSTALLER_TEXT[row.installer_reason]!) : <>{fill("the panel has no words for it yet, code")} <code dir="ltr">{row.installer_reason}</code>.</>}</> : null}</>
      );
      break;
    case "unknown":
      label = fill("Unknown");
      detail = fill(deliveryText(row.result));
      break;
    default:
      label = fill("Failed");
      detail = fill(deliveryText(row.result));
  }
  return (
    <>
      <StatusBadge tone={DELIVERY_TONES[row.state] ?? "neutral"} className="h-auto max-w-full whitespace-normal">{label}</StatusBadge>
      {detail && <span className="block text-xs text-t2">{detail}</span>}
      <span className="block text-xs text-t3" title={row.requested_by ?? undefined}>
        {fill(TRIGGER_LABELS[row.trigger])} · <RelativeTime value={row.finished_at ?? row.started_at ?? row.created_at} now={now} />
      </span>
    </>
  );
}

const TRIGGER_LABELS: Record<Delivery["trigger"], string> = {
  manual: "Sent by a person",
  renewal: "Sent by the renewal",
  renewal_retry: "Sent again by the renewal",
  hold_release: "Sent automatically once signed",
  suspension_retry: "Sent again until the suspension is done",
  first_deploy: "Sent with the server's first deploy",
};

/** What a server reports of its own file; nothing when it reports none (the agent does not report it everywhere yet). */
function Reported({ server }: { server: DeliveryServer }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const reported = server.reported;
  if (!reported) return null;
  const parts = [
    fill("{server} reports version {version}", { server: server.label, version: fileVersionText(reported.version, language) }),
    ...(reported.valid ? [] : [fill("not valid")]),
    ...(reported.suspended ? [fill("suspended")] : []),
    ...(reported.days_left === null ? [] : [daysLeftText(reported.days_left, language)]),
  ];
  return <li>{parts.join(language === "ar" ? "، " : ", ")}.</li>;
}

/**
 * The files list, in two columns: "File" holds the version, its
 * state, the package, the enabled feature count, when it was issued, when it expires, the signing key (short; the
 * whole fingerprint on hover) and whether the client's support WhatsApp link is in the file (never the link); "Delivery" holds, per server of the client in service, its newest delivery of the file
 * and what the server reports of its own file.
 */
function fileColumns(now: Date, deliveries: Deliveries | undefined, fill: FilledText, language: Language): Column<FeatureFile>[] {
  return [
    {
      id: "file", header: fill("File"),
      cell: (file) => {
        return (
          <div className="space-y-1">
            <p className="m-0 font-medium tabular-nums" title={String(file.version)}>{fill("Version {version}", { version: fileVersionText(file.version, language) })}</p>
            <p className="m-0 text-xs">{fileStateLabel(file, deliveries, fill)}</p>
            <p className="m-0 text-xs text-t3">
              {file.package_name ? fill("{name}, version {version}", { name: file.package_name, version: file.package_version ?? "" }) : fill("A custom set")}
              {" · "}{modulesText(file.enabled.length, language)}
            </p>
            <p className="m-0 text-xs">{fill("Issued · section")} <RelativeTime value={file.issued_at} now={now} /></p>
            <p className="m-0 text-xs">{fill("Expires")} <RelativeTime value={file.expires_at} now={now} /></p>
            <p className="m-0 text-xs">{fill("Key")} <code dir="ltr" className="break-all" title={file.signer_fingerprint}>{shortFingerprint(file.signer_fingerprint)}</code></p>
            <p className="m-0 text-xs">{fill(file.support_link_included ? "Support link: included" : "Support link: not included")}</p>
          </div>
        );
      },
    },
    {
      id: "delivery", header: fill("Delivery"),
      cell: (file) => {
        if (!deliveries) return <span className="text-xs text-t3">—</span>;
        if (file.rotation) return <span className="text-xs text-t3">{fill("A key rotation's file: not delivered from here.")}</span>;
        const servers = deliveries.servers;
        if (servers.length === 0) return <span className="text-xs text-t3">{fill("No server in service.")}</span>;
        const old = file.state === "superseded" || file.state === "failed";
        return (
          <ul className="m-0 list-none space-y-2 p-0">
            {servers.map((server) => {
              const newest = deliveriesOf(deliveries, file.id, server.id)[0];
              return (
                <li key={server.id} aria-label={fill("Delivery to {server}", { server: server.label })}>
                  <span dir="ltr" className="block w-fit text-xs font-medium">{server.label}</span>
                  {old && !newest ? <span className="text-xs text-t3">—</span> : <DeliveryState row={newest} now={now} version={file.version} />}
                </li>
              );
            })}
          </ul>
        );
      },
    },
  ];
}

/**
 * "Deliver": sends the newest signed file to every server of the client in service that has not confirmed it, over
 * SSH, as ``features install``. The server checks the file itself; the panel only reads its one result line.
 * features.sign, with a fresh code (step-up purpose features.deliver).
 */
export function DeliverDialog({ file, clientName, servers, label, variant = "outline", size = "sm" }: {
  file: FeatureFile; clientName: string; servers: DeliveryServer[];
  /** The trigger's words, look and size: the Features tab shows "Try again" in the board's own style. */
  label?: string; variant?: "outline" | "secondary"; size?: "sm" | "compact";
}) {
  const [open, setOpen] = useState(false);
  const [deliver, { isLoading }] = useDeliverFileMutation();
  const fill = useFilledBoardText();
  const { language } = useT();
  const [error, setError] = useState<unknown>(null);
  async function confirm() {
    setError(null);
    const result = await deliver(file.id);
    if ("error" in result && result.error) {
      setError(result.error);
      return;
    }
    setOpen(false);
    toast.success(fill("Version {version} is on its way to {client}'s servers.", { version: fileVersionText(file.version, language), client: clientName }));
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
      <DialogTrigger asChild><Button type="button" size={size} variant={variant}>{label ?? fill("Deliver · control")}</Button></DialogTrigger>
      {open && (
        <DialogContent size="form">
          <DialogHeader><DialogTitle>{fill("Deliver version {version} to the servers of {client}", { version: fileVersionText(file.version, language), client: clientName })}</DialogTitle></DialogHeader>
          <DialogDescription>
            {fill("The panel sends the signed file to each server below that has not confirmed it. Each server checks the file itself, installs it and answers. You will be asked for a fresh code from your authenticator app.")}
            {file.mac_rotation && ` ${fill("This file goes with the move to the panel's key: the Mac-signed rotation is sent with it.")}`}
          </DialogDescription>
          <ul className="m-0 grid list-none gap-1 rounded-lg border border-line px-3.5 py-2.5 text-[13px]" aria-label={fill("Servers")}>
            {servers.map((server) => <li key={server.id}><span dir="ltr" className="block w-fit max-w-full truncate font-mono font-medium text-t1">{server.label}</span></li>)}
          </ul>
          <p className="m-0 text-[12.5px] leading-[1.6] text-t3">
            {fill("A server whose connection ends before it answers shows Unknown and is not sent the file again automatically.")}
          </p>
          <FormError message={error ? fill(deliverErrorText(error)) : null} />
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{fill("Cancel")}</Button>
            <Button type="button" loading={isLoading} onClick={() => void confirm()}>{fill("Deliver · control")}</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}

/** The confirmed file's days left: what the panel knows the servers run. */
function ConfirmedSummary({ deliveries }: { deliveries: Deliveries }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const confirmed = deliveries.confirmed;
  if (!confirmed) return <p className="m-0 text-t2">{fill("No features file is confirmed on this client's servers yet.")}</p>;
  return (
    <p className="m-0">
      <span className="font-medium">{fill("Confirmed file:")}</span> {fill("version {version}", { version: fileVersionText(confirmed.version, language) })}{language === "ar" ? "،" : ","}{" "}
      <span className={confirmed.days_left <= 10 ? "font-medium text-warn-text" : undefined}>{daysLeftText(confirmed.days_left, language)}</span>{" "}
      {fill("(expires {time}, Cairo time). It is renewed automatically when 10 days are left.", { time: formatExactIn(confirmed.expires_at, language) })}
    </p>
  );
}

/** The confirmed file's days left, and what each server reports of its own file (when it reports it). */
function DaysLeft({ deliveries }: { deliveries: Deliveries }) {
  const fill = useFilledBoardText();
  const reporting = deliveries.servers.filter((server) => server.reported);
  return (
    <div className="space-y-1">
      <ConfirmedSummary deliveries={deliveries} />
      {reporting.length > 0 && (
        <ul aria-label={fill("What the servers report")} className="m-0 list-none p-0 text-xs text-t3">
          {reporting.map((server) => <Reported key={server.id} server={server} />)}
        </ul>
      )}
    </div>
  );
}

function ListHeading({ id, children }: { id: string; children: ReactNode }) {
  return <h4 id={id} className="m-0 text-[13.5px] font-semibold text-t1">{children}</h4>;
}

/**
 * The client sheet's Features file tab (features.manage or features.sign, and a client reader): the latest signing
 * request's state, held banners, "Sign features file" for holders of features.sign, the requests and files lists, each
 * file's delivery per server, and "Deliver" (features.sign) for the newest signed file.
 * No list has an export, and no file's bytes are ever fetched (decision 22).
 */
export function FeaturesFileSection({ clientId, clientName, archived, lifted = false }: {
  clientId: string; clientName: string; archived: boolean;
  /** The caller shows the held banners and the key move's status itself (the client hub's Features tab does). */
  lifted?: boolean;
}) {
  const me = useMe();
  const fill = useFilledBoardText();
  const { language } = useT();
  const canSign = hasPermission(me, "features.sign");
  const catalog = useGetCatalogQuery(undefined, { skip: !hasPermission(me, "features.manage") }).currentData?.features;
  const [poll, setPoll] = useState(0);
  const requests = useGetSigningRequestsQuery(clientId, { pollingInterval: poll });
  const files = useGetFeatureFilesQuery(clientId, { pollingInterval: poll });
  const deliveries = useGetDeliveriesQuery(clientId, { pollingInterval: poll });
  const rows = useMemo(() => requests.currentData?.results ?? [], [requests.currentData]);
  const undecided = rows.some((row) => UNDECIDED.includes(row.state));
  const delivering = (deliveries.currentData?.results ?? []).some((row) => row.state === "queued" || row.state === "running");
  useEffect(() => setPoll(undecided || delivering ? POLL_MS : 0), [undecided, delivering]);
  const requestCols = useMemo(() => requestColumns(new Date(), fill, language), [requests.currentData, fill, language]); // eslint-disable-line react-hooks/exhaustive-deps
  const fileCols = useMemo(() => fileColumns(new Date(), deliveries.currentData, fill, language), [files.currentData, deliveries.currentData, fill, language]); // eslint-disable-line react-hooks/exhaustive-deps
  const owner = isOwner(me);
  const toDeliver = canSign && !archived ? deliverable(files.currentData?.results ?? [], deliveries.currentData, owner) : undefined;
  const rotations = useGetMacRotationsQuery(clientId, { pollingInterval: poll }).currentData?.results ?? [];
  const rotation = rotations[0];
  const shownRotation = rotation && rotation.state !== "cancelled" ? rotation : undefined;
  // GAP 7: an Owner with features.sign may move a client still on the Mac key (the server checks it all again)
  // (hidden once a panel-signed file was confirmed: those servers trust the panel's key already)
  const onPanelKey = (files.currentData?.results ?? []).some((file) => ["confirmed", "superseded"].includes(file.state));
  const stranded = (deliveries.currentData?.servers ?? []).some((server) => server.on_mac_key);
  const canMove = owner && canSign && !archived && (!onPanelKey || stranded) && files.currentData !== undefined
    && !rotations.some((row) => ["held", "signed", "delivered"].includes(row.state) || (row.state === "confirmed" && !stranded));
  const latest = rows[0];
  const held = rows.filter((row) => row.state === "held");
  return (
    <section aria-labelledby="features-file-heading" className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="features-file-heading" className="m-0 text-[14px] font-semibold text-t1">{fill("Features file")}</h3>
        {canSign && !archived && (
          <div className="ms-auto flex flex-wrap gap-2">
            {canMove && <MacRotationDialog clientId={clientId} clientName={clientName} catalog={catalog} />}
            <SignDialog clientId={clientId} clientName={clientName} catalog={catalog} />
          </div>
        )}
      </div>
      <div role="note" className="flex items-start gap-2 rounded-xl bg-soft p-3 text-[13px] leading-[1.6] text-t2">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-t3" />
        <p className="m-0">{fill("The panel signs the chosen package into a features file and delivers it to the client's servers. A file counts as confirmed only once every server in service has confirmed it.")}</p>
      </div>
      {deliveries.error ? (
        <QueryError title={fill("Could not load the deliveries")} error={deliveries.error} retry={deliveries.refetch} />
      ) : deliveries.currentData ? (
        <div role="group" className="rounded-xl border border-line p-3 text-[13px] leading-[1.6] text-t1" aria-label={fill("Confirmed file")}><DaysLeft deliveries={deliveries.currentData} /></div>
      ) : null}
      {shownRotation && !lifted && <MacRotationStatus rotation={shownRotation} deliveries={deliveries.currentData} />}
      {requests.error ? (
        <QueryError title={fill("Could not load the signing requests")} error={requests.error} retry={requests.refetch} />
      ) : !requests.currentData ? <Spinner /> : (
        <>
          <div role="group" className="rounded-xl border border-line p-3 text-[13px] leading-[1.6] text-t1" aria-label={fill("Latest request")}>
            {latest ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{fill("Latest request ({kind}):", { kind: fill(KIND_LABELS[latest.kind] ?? latest.kind) })}</span>
                <StateBadge state={latest.state} />
                <RequestStateText row={latest} />
              </div>
            ) : <p className="m-0 text-t2">{fill("No features file has been asked for this client yet.")}</p>}
          </div>
          {!lifted && held.map((row) => <HeldBanner key={row.id} row={row} catalog={catalog} noServer={hasNoServer(deliveries.currentData)} />)}
          <div className="space-y-2" role="group" aria-labelledby="signing-requests-heading">
            <ListHeading id="signing-requests-heading">{fill("Signing requests")}</ListHeading>
            <RowsTable label={fill("Signing requests")} columns={requestCols} rows={rows} />
          </div>
        </>
      )}
      <div className="space-y-2" role="group" aria-labelledby="signed-files-heading">
        <div className="flex flex-wrap items-center gap-2">
          <ListHeading id="signed-files-heading">{fill("Signed files")}</ListHeading>
          {toDeliver && (
            <div className="ms-auto"><DeliverDialog file={toDeliver.file} clientName={clientName} servers={toDeliver.servers} /></div>
          )}
        </div>
        {files.error ? <QueryError title={fill("Could not load the signed files")} error={files.error} retry={files.refetch} /> : !files.currentData ? <Spinner /> : (
          <RowsTable label={fill("Signed files")} columns={fileCols} rows={files.currentData.results} />
        )}
      </div>
    </section>
  );
}
