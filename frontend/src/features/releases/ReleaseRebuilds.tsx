import { Badge } from "@/components/ui/badge";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { FormError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { isOwner } from "@/features/fleet/hostRules";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExact } from "@/lib/datetime";

import { type ReleaseRebuild, useAcceptRebuildMutation, useGetReleaseRebuildsQuery } from "./releasesApi";

const STATE: Record<ReleaseRebuild["state"], { label: string; variant: "gold" | "success" | "silver" }> = {
  pending: { label: "Waiting for an Owner", variant: "gold" },
  accepted: { label: "Accepted", variant: "success" },
  superseded: { label: "Superseded", variant: "silver" },
};

/** The refusals of an acceptance in words (releases.rebuilds.accept); anything else in the panel's usual words. */
const REFUSALS: Record<string, string> = {
  owner_required: "Only an Owner can accept a rebuild.",
  superseded: "A newer rebuild of this client replaced this one. Review the newer one instead.",
  already_accepted: "This rebuild is already accepted.",
  release_changed: "The release changed since this rebuild was mirrored, so it can no longer be accepted.",
  not_verified: "The rebuilt release.json no longer checks out against the panel's release key. Nothing was changed.",
  mirror_running: "A mirror run of this release is under way. Try again once it ends.",
  deploy_in_progress: "A deployment of this release to this client is under way. Try again once it ends.",
  release_not_available: "This release is withdrawn or has an integrity alert.",
};

function describe(error: unknown): string {
  const code = (error as Partial<ApiError>)?.code;
  return (code && REFUSALS[code]) || describeApiError(error);
}

function Digest({ value }: { value: string }) {
  return (
    <code dir="ltr" className="break-all text-xs">
      {value}
    </code>
  );
}

function short(digest: string): string {
  return digest.replace(/^sha256:/, "").slice(0, 12);
}

function DigestRows({ rebuild }: { rebuild: ReleaseRebuild }) {
  const rows: [string, string, string][] = [
    ["Website", rebuild.old_frontend_digest, rebuild.new_frontend_digest],
    ["Dashboard", rebuild.old_dashboard_digest, rebuild.new_dashboard_digest],
  ];
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
      {rows.map(([label, before, after]) => (
        <div key={label} className="contents">
          <dt className="text-ui-ink-muted">{label}</dt>
          <dd dir="ltr" className="font-mono text-xs text-ui-ink">
            <span title={before}>{short(before)}</span>
            <span aria-hidden="true"> → </span>
            <span className="sr-only"> becomes </span>
            <span title={after}>{short(after)}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function AcceptRebuild({ releaseId, releaseTag, rebuild }: { releaseId: string; releaseTag: string; rebuild: ReleaseRebuild }) {
  const [accept] = useAcceptRebuildMutation();
  return (
    <ConfirmAction
      trigger="Accept rebuild"
      title={`Accept client ${rebuild.slug}'s rebuild?`}
      confirmLabel="Accept rebuild"
      success={`Rebuild accepted. Now deploy ${releaseTag} to ${rebuild.slug}'s servers again.`}
      describe={describe}
      description={
        <>
          <p>
            The platform rebuilt client <strong>{rebuild.slug}</strong>&rsquo;s images for {releaseTag}, signed with the
            release key. Accept, then deploy {releaseTag} to its servers again: from then on every deployment of{" "}
            {releaseTag} to this client sends the new release.json and its servers pull these images, which the registry
            keeps under <code dir="ltr">{rebuild.tag}</code>. Servers already on {releaseTag} keep the old images until
            that deployment.
          </p>
          <div className="space-y-2 rounded-2xl border border-ui-line bg-ui-card p-3 shadow-sm">
            {(
              [
                ["Website", rebuild.old_frontend_digest, rebuild.new_frontend_digest],
                ["Dashboard", rebuild.old_dashboard_digest, rebuild.new_dashboard_digest],
              ] as const
            ).map(([label, before, after]) => (
              <div key={label} className="space-y-0.5">
                <p className="font-medium text-ui-ink">{label}</p>
                <p className="text-ui-ink-muted">
                  Now: <Digest value={before} />
                </p>
                <p className="text-ui-ink-muted">
                  After: <Digest value={after} />
                </p>
              </div>
            ))}
          </div>
          <p>You will be asked for a code from your authenticator app.</p>
        </>
      }
      version={rebuild.version}
      run={(version) => accept({ release: releaseId, rebuild: rebuild.id, version })}
    />
  );
}

/** A release's client rebuilds under the same version (GAP 8b), with the Owner's Accept action on a pending one. */
export function ReleaseRebuilds({ releaseId, releaseTag }: { releaseId: string; releaseTag: string }) {
  const me = useMe();
  const owner = isOwner(me);
  const { currentData: rows, error } = useGetReleaseRebuildsQuery(releaseId);
  if (error) return <FormError message={`Could not load this release's client rebuilds: ${describeApiError(error)}`} />;
  if (!rows) return <Spinner />;
  if (rows.length === 0) return null;
  return (
    <section aria-label="Client rebuilds" className="space-y-3">
      <h3 className="text-sm font-semibold text-ui-ink">Client rebuilds</h3>
      <p className="text-sm text-ui-ink-muted">
        The platform rebuilt a client&rsquo;s images under this version. Its servers keep the images they have: an
        Owner accepts, then deploys {releaseTag} to its servers again.
      </p>
      <ul className="space-y-3">
        {rows.map((rebuild) => (
          <li key={rebuild.id} aria-label={`Rebuild ${rebuild.tag} of ${rebuild.slug}`} className="space-y-2 rounded-2xl border border-ui-line bg-ui-card p-3 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm font-medium text-ui-ink">
                <span dir="ltr">{rebuild.slug}</span> · <code dir="ltr">{rebuild.tag}</code>
              </p>
              <Badge variant={STATE[rebuild.state].variant}>{STATE[rebuild.state].label}</Badge>
            </div>
            <DigestRows rebuild={rebuild} />
            <p className="text-xs text-ui-ink-muted">
              Mirrored <time dateTime={rebuild.created_at}>{formatExact(rebuild.created_at)}</time>
              {rebuild.state === "accepted" && rebuild.accepted_at && (
                <>
                  {" "}
                  · accepted <time dateTime={rebuild.accepted_at}>{formatExact(rebuild.accepted_at)}</time>
                  {rebuild.accepted_by ? ` by ${rebuild.accepted_by}` : ""}
                </>
              )}
            </p>
            {rebuild.state === "pending" &&
              (owner ? (
                <AcceptRebuild releaseId={releaseId} releaseTag={releaseTag} rebuild={rebuild} />
              ) : (
                <p className="text-xs text-ui-ink-muted">Only an Owner can accept it.</p>
              ))}
          </li>
        ))}
      </ul>
    </section>
  );
}
