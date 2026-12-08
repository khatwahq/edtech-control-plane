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
import { refusalText } from "./refusals";
import { chosenSetLabel, KIND_LABELS, shortFingerprint } from "./signerLabels";
import {
  type FeatureFile,
  type RequestState,
  type SigningRequest,
  useCancelSigningRequestMutation,
  useGetFeatureFilesQuery,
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

const FILE_STATE_LABELS: Record<string, string> = {
  signed: "Signed, not delivered",
  delivered: "Delivered",
  confirmed: "Confirmed by the server",
  superseded: "Superseded",
  failed: "Failed",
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
      return <span>Signed <RelativeTime value={row.decided_at} now={now} />. Not delivered yet: delivery comes with 3h.</span>;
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
            fresh code from your authenticator app. Nothing is delivered to the client&apos;s server yet.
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
          <p>
            The hold always runs its full time; then the signer checks everything again and signs. Any Owner may
            cancel it.
          </p>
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

/**
 * The files list in the client sheet, condensed the same way: "File" holds the version, its state, the package and
 * the enabled feature count; "Validity" holds when it was issued, when it expires and the signing key (short; the
 * whole fingerprint on hover).
 */
function fileColumns(now: Date): ColumnDef<FeatureFile, unknown>[] {
  return [
    {
      id: "file", accessorKey: "version", meta: { label: "File" }, header: "File",
      cell: ({ row }) => {
        const file = row.original;
        const count = file.enabled.length;
        return (
          <div className="max-w-[12rem] space-y-1">
            <p className="font-medium">Version <span className="tabular-nums">{file.version}</span></p>
            <p className="text-xs">{FILE_STATE_LABELS[file.state] ?? file.state}</p>
            <p className="text-xs text-muted-foreground">
              {file.package_name ? `${file.package_name}, version ${file.package_version}` : "A custom set"}
              {" · "}<span className="tabular-nums">{count}</span> {count === 1 ? "feature" : "features"}
            </p>
          </div>
        );
      },
    },
    {
      id: "validity", accessorKey: "issued_at", meta: { label: "Validity", hideable: true }, header: "Validity",
      cell: ({ row }) => {
        const file = row.original;
        return (
          <div className="space-y-1 text-xs">
            <p>Issued <RelativeTime value={file.issued_at} now={now} /></p>
            <p>Expires <RelativeTime value={file.expires_at} now={now} /></p>
            <p className="whitespace-nowrap">Key <code title={file.signer_fingerprint}>{shortFingerprint(file.signer_fingerprint)}</code></p>
          </div>
        );
      },
    },
  ];
}

function ListHeading({ id, children }: { id: string; children: ReactNode }) {
  return <h4 id={id} className="text-sm font-semibold">{children}</h4>;
}

/**
 * The client sheet's Features file tab (features.manage or features.sign, and a client reader): the latest signing
 * request's state, held banners, "Sign features file" for holders of features.sign, and the requests and files lists.
 * No list has an export, and no file's bytes are ever fetched (decision 22).
 */
export function FeaturesFileSection({ clientId, clientName, archived }: { clientId: string; clientName: string; archived: boolean }) {
  const me = useMe();
  const canSign = hasPermission(me, "features.sign");
  const catalog = useGetCatalogQuery(undefined, { skip: !hasPermission(me, "features.manage") }).currentData?.features;
  const [poll, setPoll] = useState(0);
  const requests = useGetSigningRequestsQuery(clientId, { pollingInterval: poll });
  const files = useGetFeatureFilesQuery(clientId, { pollingInterval: poll });
  const rows = useMemo(() => requests.currentData?.results ?? [], [requests.currentData]);
  const undecided = rows.some((row) => UNDECIDED.includes(row.state));
  useEffect(() => setPoll(undecided ? POLL_MS : 0), [undecided]);
  const requestCols = useMemo(() => requestColumns(new Date()), [requests.currentData]); // eslint-disable-line react-hooks/exhaustive-deps
  const fileCols = useMemo(() => fileColumns(new Date()), [files.currentData]); // eslint-disable-line react-hooks/exhaustive-deps
  const latest = rows[0];
  const held = rows.filter((row) => row.state === "held");
  return (
    <section aria-labelledby="features-file-heading" className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="features-file-heading" className="text-base font-semibold">Features file</h3>
        {canSign && !archived && <div className="ms-auto"><SignDialog clientId={clientId} clientName={clientName} catalog={catalog} /></div>}
      </div>
      <div role="note" className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
        <p>The panel&apos;s signer turns the chosen package into a signed features file. Delivery to the client&apos;s server comes with 3h: a signed file is not on the server yet.</p>
      </div>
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
        <ListHeading id="signed-files-heading">Signed files</ListHeading>
        {files.error ? <QueryError title="Could not load the signed files" error={files.error} retry={files.refetch} /> : (
          <CrmDataTable label="Signed files" noun="files" data={files.currentData?.results ?? []} columns={fileCols} getRowId={(row) => row.id}
            loading={!files.currentData} fetching={false} count={files.currentData?.results.length ?? 0} page={1} hasNext={false} hasPrevious={false} onPage={() => undefined} stickyFooter={false} />
        )}
      </div>
    </section>
  );
}
