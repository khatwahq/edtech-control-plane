import { Hourglass, Info } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExact } from "@/lib/datetime";

import { FeatureBadges } from "./FeaturePicker";
import { type CatalogFeature, type ChosenPackage, useGetCatalogQuery } from "./packagesApi";
import { deliveryText, refusalText } from "./refusals";
import { fileStateLabel } from "./fileStateLabel";
import { MacRotationDialog, MacRotationStatus } from "./MacRotation";
import { chosenSetLabel, KIND_LABELS, shortFingerprint } from "./signerLabels";
import {
  type Deliveries,
  type Delivery,
  type DeliveryServer,
  type FeatureFile,
  type RequestState,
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

const STATE_LABELS: Record<RequestState, string> = {
  pending: "Waiting for the signer",
  held: "Held",
  signed: "Signed",
  refused: "Refused",
  cancelled: "Cancelled",
};

const STATE_VARIANTS: Record<RequestState, "secondary" | "orange" | "success" | "destructive" | "silver"> = {
  pending: "secondary",
  held: "orange",
  signed: "success",
  refused: "destructive",
  cancelled: "silver",
};


/** A request still undecided: the lists are re-read every few seconds until the signer decides it. */
const UNDECIDED: RequestState[] = ["pending", "held"];
const POLL_MS = 10_000;

function StateBadge({ state }: { state: RequestState }) {
  return <Badge variant={STATE_VARIANTS[state] ?? "secondary"}>{STATE_LABELS[state] ?? state}</Badge>;
}

/** The request's state in words: pending, signed, held until (Cairo time), refused (in plain words) or cancelled. */

function ChosenSetLabel({ chosen }: { chosen: ChosenPackage }) {
  const label = chosenSetLabel(chosen);
  return (
    <>
      <span className="font-medium">{label.title}</span>
      {label.note ? <span className="block text-muted-foreground">{label.note}</span> : null}
    </>
  );
}

export function RequestStateText({ row }: { row: SigningRequest }) {
  const now = new Date();
  switch (row.state) {
    case "pending":
      return <span>Waiting for the signer.</span>;
    case "held":
      return (
        <span>
          Held until <time dateTime={row.hold_ends_at ?? undefined}>{formatExact(row.hold_ends_at)}</time> (Cairo time).
        </span>
      );
    case "signed":
      return <span>Signed <RelativeTime value={row.decided_at} now={now} />. Its delivery is shown in the signed files below.</span>;
    case "refused":
      return <span>Refused: {refusalText(row.refusal)}</span>;
    case "cancelled":
      return <span>Cancelled <RelativeTime value={row.decided_at} now={now} />.</span>;
    default:
      return <span>{row.state}</span>;
  }
}

function staleVersion(error: unknown): number | undefined {
  const apiError = error as Partial<ApiError> | undefined;
  return apiError?.code === "stale_version" && typeof apiError.version === "number" ? apiError.version : undefined;
}

function SignForm({ clientId, catalog, onDone }: { clientId: string; catalog: CatalogFeature[] | undefined; onDone: () => void }) {
  const { currentData: data, error: loadError, refetch } = useGetSignableQuery(clientId);
  const [reason, setReason] = useState("");
  // the version this person saw: a refusal for a newer one shows the error, and the next send is a new decision
  const [version, setVersion] = useState<number | null>(null);
  const [sign, sending] = useSignFeaturesMutation();
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);
  if (loadError) return <QueryError title="Could not load the chosen package" error={loadError} retry={refetch} />;
  if (!data) return <Spinner />;
  const chosen = data.chosen_package;
  const seen = version ?? data.version;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.isLoading || !reason.trim()) return;
    setError(null);
    const result = await sign({ clientId, version: seen, reason });
    if (result.error) {
      setError(result.error);
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    toast.success("Sent to the signer.");
    onDone();
  }

  if (!chosen) return <p className="text-sm text-muted-foreground">Choose a package for this client first: the signer signs the chosen set.</p>;
  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <dl className="divide-y divide-border text-sm">
        <div className="grid grid-cols-3 gap-2 py-2">
          <dt className="text-muted-foreground">Package</dt>
          <dd className="col-span-2">
            <ChosenSetLabel chosen={chosen} />
          </dd>
        </div>
        <div className="grid grid-cols-3 gap-2 py-2">
          <dt className="text-muted-foreground">Features to sign</dt>
          <dd className="col-span-2"><FeatureBadges catalog={catalog} features={chosen.features} /></dd>
        </div>
      </dl>
      <Field label="Reason" hint="Why this client's file is signed now. Every Owner sees it if the file is held.">
        <Textarea required aria-required="true" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={sending.isLoading || !reason.trim()}>Ask the signer to sign</Button>
      </DialogFooter>
    </form>
  );
}

function SignDialog({ clientId, clientName, catalog }: { clientId: string; clientName: string; catalog: CatalogFeature[] | undefined }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="sm">Sign features file</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[680px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Sign the features file for {clientName}</DialogTitle></DialogHeader>
          <DialogDescription>
            The panel&apos;s signer signs the chosen set into a features file. A file that removes a feature or changes
            suspension waits in a hold first, every Owner is told, and any Owner may cancel it. You will be asked for a
            fresh code from your authenticator app. Delivering the signed file to the client&apos;s servers is a separate step.
          </DialogDescription>
          <SignForm clientId={clientId} catalog={catalog} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function holdChange(row: SigningRequest, catalog: CatalogFeature[] | undefined): ReactNode {
  if (row.kind === "suspend") return "Suspends the client: the file switches the platform to suspended mode.";
  if (row.kind === "unsuspend") return "Un-suspends the client: the file switches suspended mode off.";
  if (row.kind === "rotation") return "Rotates the signing key the client's server trusts.";
  if (row.kind === "mac_rotation") return "Moves the client from the Mac key to the panel's key, with every module ON.";
  if (row.removed?.length) {
    return <span className="inline-flex flex-wrap items-center gap-1.5">Removes <FeatureBadges catalog={catalog} features={row.removed} /></span>;
  }
  return "Changes the client's suspended mode.";
}

/**
 * A held request (design/signer.md §5): what it removes or suspends, who asked and why, and when the hold ends in
 * Cairo time. Every reader sees it; only an Owner gets "Cancel" (a confirm dialog, then a fresh code for
 * features.hold_cancel). The server checks again.
 */
export function HeldBanner({ row, catalog }: { row: SigningRequest; catalog: CatalogFeature[] | undefined }) {
  const me = useMe();
  const [cancel] = useCancelSigningRequestMutation();
  const owner = isOwner(me);
  return (
    <section aria-label="Held features file" className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-gray-900">
      <div className="flex items-start gap-2">
        <Hourglass aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
        <div className="min-w-0 space-y-1">
          <h4 className="font-semibold">
            Features file held until <time dateTime={row.hold_ends_at ?? undefined}>{formatExact(row.hold_ends_at)}</time> (Cairo time)
          </h4>
          <div>{holdChange(row, catalog)}</div>
          <dl className="grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)] gap-x-2 gap-y-1">
            <dt className="text-gray-600">Asked by</dt>
            <dd className="min-w-0 break-words">{row.requested_by ?? "the system"}</dd>
            <dt className="text-gray-600">Reason</dt>
            <dd className="min-w-0 whitespace-pre-wrap break-words">{row.reason || "—"}</dd>
          </dl>
          {row.kind === "suspend" ? (
            <p>
              {row.approved_by
                ? `Approved by ${row.approved_by}: the signer checks everything again and signs it now.`
                : "When the hold ends, the signer checks everything again and signs. Any Owner may cancel it; another Owner (not the one who asked) may approve it now, on the client's details."}
            </p>
          ) : (
            <p>
              The hold always runs its full time; then the signer checks everything again and signs. Any Owner may
              cancel it.
            </p>
          )}
        </div>
      </div>
      {owner && (
        <ConfirmAction
          trigger="Cancel"
          danger
          title="Cancel this held features file?"
          confirmLabel="Cancel the request"
          success="Cancelled. Nothing will be signed for this request."
          description={
            <>
              <p>The request is cancelled and the signer never signs it. Every Owner can see it was cancelled, and it is recorded in the audit log.</p>
              <p>You will be asked for a fresh code from your authenticator app.</p>
            </>
          }
          version={0}
          run={async () => {
            const result = await cancel(row.id);
            const code = (result.error as { code?: string } | undefined)?.code;
            // owner_required is shared with maintenance: say what it means here
            if (code === "owner_required") return { error: { ...result.error, code: undefined, message: "Only an Owner can cancel a held features file." } };
            if (code === "not_cancellable") return { error: { ...result.error, code: undefined, message: "The signer has already decided this request. The list has been reloaded." } };
            return result;
          }}
        />
      )}
    </section>
  );
}

/**
 * The requests list in the client sheet: two columns so it fits the sheet at 1440 and 1600 without scrolling sideways
 * (a table is as wide as its content, index.css, so each cell's text is capped and wraps).
 * "Request" holds the kind, the state (held until, or why it was refused) and when it was decided; "Requested" holds
 * who asked, when, and the reason (three lines, the whole reason on hover).
 */
function requestColumns(now: Date): ColumnDef<SigningRequest, unknown>[] {
  return [
    {
      id: "request", accessorKey: "kind", meta: { label: "Request" }, header: "Request",
      cell: ({ row }) => {
        const request = row.original;
        return (
          <div className="max-w-[11rem] space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{KIND_LABELS[request.kind] ?? request.kind}</span>
              <StateBadge state={request.state} />
            </div>
            {request.state === "held" && <p className="text-xs">until {formatExact(request.hold_ends_at)}</p>}
            {request.state === "refused" && <p className="text-xs">{refusalText(request.refusal)}</p>}
            <p className="text-xs text-muted-foreground">
              {request.decided_at ? <>Decided <RelativeTime value={request.decided_at} now={now} /></> : "Not decided yet"}
            </p>
          </div>
        );
      },
    },
    {
      id: "requested", accessorKey: "created_at", meta: { label: "Requested", hideable: true }, header: "Requested",
      cell: ({ row }) => {
        const request = row.original;
        return (
          <div className="max-w-[12rem] space-y-1">
            <p className="wrap-anywhere">{request.requested_by ?? "the system"}</p>
            <p className="text-xs text-muted-foreground"><RelativeTime value={request.created_at} now={now} /></p>
            <p className="text-xs line-clamp-3 whitespace-pre-wrap wrap-anywhere" title={request.reason || undefined}>{request.reason || "—"}</p>
          </div>
        );
      },
    },
  ];
}

/** The deliveries of a file to a server, newest first. */
function deliveriesOf(deliveries: Deliveries | undefined, fileId: string, serverId: string): Delivery[] {
  return (deliveries?.results ?? [])
    .filter((row) => row.file === fileId && row.server === serverId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}

const DELIVERY_VARIANTS: Record<Delivery["state"], "secondary" | "orange" | "success" | "destructive" | "silver"> = {
  queued: "secondary",
  running: "secondary",
  confirmed: "success",
  refused: "destructive",
  unknown: "orange",
  failed: "destructive",
};

/** One server's delivery of one file, in words: the newest attempt decides, and it says why when it did not confirm. */
export function DeliveryState({ row, now, version }: { row: Delivery | undefined; now: Date; version: number }) {
  if (!row) return <span className="text-muted-foreground">Not delivered</span>;
  let label: string;
  let detail: ReactNode = null;
  switch (row.state) {
    case "queued":
    case "running":
      label = "Delivering";
      break;
    case "confirmed":
      label = `Confirmed v${row.reported_version ?? version}`;
      detail = row.confirmed_via === "report" ? "Confirmed by the server's report." : null;
      break;
    case "refused":
      label = row.result === "server_cannot_receive_features" ? "Server cannot receive yet" : "Refused";
      detail = row.result === "server_cannot_receive_features" ? deliveryText(row.result) : (
        <>{deliveryText(row.result)}{row.installer_reason ? <> Reason given: <code>{row.installer_reason}</code>.</> : null}</>
      );
      break;
    case "unknown":
      label = "Unknown";
      detail = deliveryText(row.result);
      break;
    default:
      label = "Failed";
      detail = deliveryText(row.result);
  }
  return (
    <>
      <Badge variant={DELIVERY_VARIANTS[row.state] ?? "secondary"}>{label}</Badge>
      {detail && <span className="block text-xs text-muted-foreground">{detail}</span>}
      <span className="block text-xs text-muted-foreground" title={row.requested_by ?? undefined}>
        {TRIGGER_LABELS[row.trigger]}, <RelativeTime value={row.finished_at ?? row.started_at ?? row.created_at} now={now} />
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
  const reported = server.reported;
  if (!reported) return null;
  const days = reported.days_left;
  return (
    <li>
      <span className="font-medium">{server.label}</span> reports version <span className="tabular-nums">{reported.version}</span>
      {reported.valid ? "" : ", not valid"}
      {reported.suspended ? ", suspended" : ""}
      {days !== null ? <>, <span className="tabular-nums">{days}</span> {days === 1 ? "day" : "days"} left</> : null}.
    </li>
  );
}

/**
 * The newest file the Deliver button may send: signed or delivered, not a rotation's, not yet confirmed everywhere. A
 * Mac rotation's file (GAP 7) goes with its rotation, and only an Owner sends it by hand.
 */
function deliverable(files: FeatureFile[], deliveries: Deliveries | undefined, owner: boolean): { file: FeatureFile; servers: DeliveryServer[] } | undefined {
  const newest = [...files].sort((a, b) => b.version - a.version)[0];
  if (!newest || newest.rotation || !["signed", "delivered"].includes(newest.state) || !deliveries) return undefined;
  if (newest.mac_rotation && !owner) return undefined;
  // GAP 7: a server still on the Mac key gets only a new Mac rotation (the backend's delivery.targets)
  const stranded = deliveries.servers.filter((server) => server.on_mac_key);
  const servers = newest.mac_rotation
    ? (stranded.length ? stranded : deliveries.servers)
    : deliveries.servers.filter((server) => !server.on_mac_key);
  const open = servers.filter((server) => deliveriesOf(deliveries, newest.id, server.id)[0]?.state !== "confirmed");
  const busy = servers.some((server) => ["queued", "running"].includes(deliveriesOf(deliveries, newest.id, server.id)[0]?.state ?? ""));
  return open.length > 0 && !busy ? { file: newest, servers: open } : undefined;
}

/**
 * The files list in the client sheet, condensed to two columns for the sheet's width: "File" holds the version, its
 * state, the package, the enabled feature count, when it was issued, when it expires, the signing key (short; the
 * whole fingerprint on hover) and whether the client's support WhatsApp link is in the file (never the link); "Delivery" holds, per server of the client in service, its newest delivery of the file
 * and what the server reports of its own file.
 */
function fileColumns(now: Date, deliveries: Deliveries | undefined): ColumnDef<FeatureFile, unknown>[] {
  return [
    {
      id: "file", accessorKey: "version", meta: { label: "File" }, header: "File",
      cell: ({ row }) => {
        const file = row.original;
        const count = file.enabled.length;
        return (
          <div className="min-w-[10rem] max-w-[13rem] space-y-1">
            <p className="font-medium">Version <span className="tabular-nums">{file.version}</span></p>
            <p className="text-xs">{fileStateLabel(file, deliveries)}</p>
            <p className="text-xs text-muted-foreground">
              {file.package_name ? `${file.package_name}, version ${file.package_version}` : "A custom set"}
              {" · "}<span className="tabular-nums">{count}</span> {count === 1 ? "feature" : "features"}
            </p>
            <p className="text-xs">Issued <RelativeTime value={file.issued_at} now={now} /></p>
            <p className="text-xs">Expires <RelativeTime value={file.expires_at} now={now} /></p>
            <p className="whitespace-nowrap text-xs">Key <code title={file.signer_fingerprint}>{shortFingerprint(file.signer_fingerprint)}</code></p>
            <p className="text-xs">Support link: {file.support_link_included ? "included" : "not included"}</p>
          </div>
        );
      },
    },
    {
      id: "delivery", accessorKey: "state", meta: { label: "Delivery", hideable: true }, header: "Delivery",
      enableSorting: false,
      cell: ({ row }) => {
        const file = row.original;
        if (!deliveries) return <span className="text-xs text-muted-foreground">—</span>;
        if (file.rotation) return <span className="text-xs text-muted-foreground">A key rotation&apos;s file: not delivered from here.</span>;
        const servers = deliveries.servers;
        if (servers.length === 0) return <span className="text-xs text-muted-foreground">No server in service.</span>;
        const old = file.state === "superseded" || file.state === "failed";
        return (
          <ul className="w-[13rem] space-y-2 whitespace-normal break-words pe-3 text-sm">
            {servers.map((server) => {
              const newest = deliveriesOf(deliveries, file.id, server.id)[0];
              return (
                <li key={server.id} aria-label={`Delivery to ${server.label}`}>
                  <span className="block text-xs font-medium">{server.label}</span>
                  {old && !newest ? <span className="text-xs text-muted-foreground">—</span> : <DeliveryState row={newest} now={now} version={file.version} />}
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
function DeliverDialog({ file, clientName, servers }: { file: FeatureFile; clientName: string; servers: DeliveryServer[] }) {
  const [open, setOpen] = useState(false);
  const [deliver, { isLoading }] = useDeliverFileMutation();
  const [error, setError] = useState<unknown>(null);
  async function confirm() {
    setError(null);
    const result = await deliver(file.id);
    if ("error" in result && result.error) {
      setError(result.error);
      return;
    }
    setOpen(false);
    toast.success(`Version ${file.version} is on its way to ${clientName}'s servers.`);
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
      <DialogTrigger asChild><Button type="button" size="sm" variant="outline">Deliver</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[560px]">
          <DialogHeader><DialogTitle>Deliver version {file.version} to the servers of {clientName}</DialogTitle></DialogHeader>
          <DialogDescription>
            The panel sends the signed file over SSH to each server below that has not confirmed it. Each server checks
            the signature and the version itself, installs the file and answers with one result line. You will be asked
            for a fresh code from your authenticator app.
            {file.mac_rotation && " This file goes with the move to the panel's key: the Mac-signed rotation is sent with it."}
          </DialogDescription>
          <ul className="space-y-1 text-sm" aria-label="Servers">
            {servers.map((server) => <li key={server.id}><span className="font-medium">{server.label}</span></li>)}
          </ul>
          <p className="text-xs text-muted-foreground">
            A server whose connection ends before it answers shows Unknown and is not sent the file again automatically.
          </p>
          <FormError message={error ? describeApiError(error) : null} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="button" disabled={isLoading} onClick={() => void confirm()}>Deliver</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}

/** The confirmed file's days left: what the panel knows the servers run. */
function ConfirmedSummary({ deliveries }: { deliveries: Deliveries }) {
  const confirmed = deliveries.confirmed;
  if (!confirmed) return <p className="text-muted-foreground">No features file is confirmed on this client&apos;s servers yet.</p>;
  const days = confirmed.days_left;
  return (
    <p>
      <span className="font-medium">Confirmed file:</span> version <span className="tabular-nums">{confirmed.version}</span>,{" "}
      <span className={days <= 10 ? "font-medium text-orange-700" : undefined}>
        <span className="tabular-nums">{days}</span> {days === 1 ? "day" : "days"} left
      </span>{" "}
      (expires <time dateTime={confirmed.expires_at}>{formatExact(confirmed.expires_at)}</time>, Cairo time). It is renewed
      automatically when 10 days are left.
    </p>
  );
}

/** The confirmed file's days left, and what each server reports of its own file (when it reports it). */
function DaysLeft({ deliveries }: { deliveries: Deliveries }) {
  const reporting = deliveries.servers.filter((server) => server.reported);
  return (
    <div className="space-y-1">
      <ConfirmedSummary deliveries={deliveries} />
      {reporting.length > 0 && (
        <ul aria-label="What the servers report" className="text-xs text-muted-foreground">
          {reporting.map((server) => <Reported key={server.id} server={server} />)}
        </ul>
      )}
    </div>
  );
}

function ListHeading({ id, children }: { id: string; children: ReactNode }) {
  return <h4 id={id} className="text-sm font-semibold">{children}</h4>;
}

/**
 * The client sheet's Features file tab (features.manage or features.sign, and a client reader): the latest signing
 * request's state, held banners, "Sign features file" for holders of features.sign, the requests and files lists, each
 * file's delivery per server, and "Deliver" (features.sign) for the newest signed file.
 * No list has an export, and no file's bytes are ever fetched (decision 22).
 */
export function FeaturesFileSection({ clientId, clientName, archived }: { clientId: string; clientName: string; archived: boolean }) {
  const me = useMe();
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
  const requestCols = useMemo(() => requestColumns(new Date()), [requests.currentData]); // eslint-disable-line react-hooks/exhaustive-deps
  const fileCols = useMemo(() => fileColumns(new Date(), deliveries.currentData), [files.currentData, deliveries.currentData]); // eslint-disable-line react-hooks/exhaustive-deps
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
        <h3 id="features-file-heading" className="text-base font-semibold">Features file</h3>
        {canSign && !archived && (
          <div className="ms-auto flex flex-wrap gap-2">
            {canMove && <MacRotationDialog clientId={clientId} clientName={clientName} catalog={catalog} />}
            <SignDialog clientId={clientId} clientName={clientName} catalog={catalog} />
          </div>
        )}
      </div>
      <div role="note" className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
        <p>
          The panel&apos;s signer turns the chosen package into a signed features file, and the panel delivers it to the
          client&apos;s servers over SSH. A file counts as confirmed only once every server in service has confirmed it.
        </p>
      </div>
      {deliveries.error ? (
        <QueryError title="Could not load the deliveries" error={deliveries.error} retry={deliveries.refetch} />
      ) : deliveries.currentData ? (
        <div className="rounded-md border p-3 text-sm" aria-label="Confirmed file"><DaysLeft deliveries={deliveries.currentData} /></div>
      ) : null}
      {shownRotation && <MacRotationStatus rotation={shownRotation} deliveries={deliveries.currentData} />}
      {requests.error ? (
        <QueryError title="Could not load the signing requests" error={requests.error} retry={requests.refetch} />
      ) : !requests.currentData ? <Spinner /> : (
        <>
          <div className="rounded-md border p-3 text-sm" aria-label="Latest request">
            {latest ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">Latest request ({KIND_LABELS[latest.kind] ?? latest.kind}):</span>
                <StateBadge state={latest.state} />
                <RequestStateText row={latest} />
              </div>
            ) : <p className="text-muted-foreground">No features file has been asked for this client yet.</p>}
          </div>
          {held.map((row) => <HeldBanner key={row.id} row={row} catalog={catalog} />)}
          <div className="space-y-2" role="group" aria-labelledby="signing-requests-heading">
            <ListHeading id="signing-requests-heading">Signing requests</ListHeading>
            <CrmDataTable label="Signing requests" noun="requests" data={rows} columns={requestCols} getRowId={(row) => row.id}
              loading={false} fetching={false} count={rows.length} page={1} hasNext={false} hasPrevious={false} onPage={() => undefined} stickyFooter={false} />
          </div>
        </>
      )}
      <div className="space-y-2" role="group" aria-labelledby="signed-files-heading">
        <div className="flex flex-wrap items-center gap-2">
          <ListHeading id="signed-files-heading">Signed files</ListHeading>
          {toDeliver && (
            <div className="ms-auto"><DeliverDialog file={toDeliver.file} clientName={clientName} servers={toDeliver.servers} /></div>
          )}
        </div>
        {files.error ? <QueryError title="Could not load the signed files" error={files.error} retry={files.refetch} /> : (
          <CrmDataTable label="Signed files" noun="files" data={files.currentData?.results ?? []} columns={fileCols} getRowId={(row) => row.id}
            loading={!files.currentData} fetching={false} count={files.currentData?.results.length ?? 0} page={1} hasNext={false} hasPrevious={false} onPage={() => undefined} stickyFooter={false} />
        )}
      </div>
    </section>
  );
}
