import { ConfirmAction } from "@/components/ui/confirm-action";
import { FormError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { isOwner } from "@/features/fleet/hostRules";
import { useMe } from "@/features/auth/useMe";
import { DateText } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type ReleaseRebuild, useAcceptRebuildMutation, useGetReleaseRebuildsQuery } from "./releasesApi";

const STATE: Record<ReleaseRebuild["state"], { label: string; tone: BadgeTone }> = {
  pending: { label: "Waiting for an Owner", tone: "warn" },
  accepted: { label: "Accepted", tone: "ok" },
  superseded: { label: "Superseded · state", tone: "neutral" },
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

const short = (digest: string) => digest.replace(/^sha256:/, "").slice(0, 12);

/** The two images a rebuild replaces: [name, before, after]. */
const images = (rebuild: ReleaseRebuild) => [
  ["Website", rebuild.old_frontend_digest, rebuild.new_frontend_digest],
  ["Dashboard", rebuild.old_dashboard_digest, rebuild.new_dashboard_digest],
] as const;

function AcceptRebuild({ releaseId, releaseTag, rebuild }: { releaseId: string; releaseTag: string; rebuild: ReleaseRebuild }) {
  const fill = useFilledBoardText();
  const [accept] = useAcceptRebuildMutation();
  const names = { client: rebuild.slug, tag: releaseTag };
  return (
    <ConfirmAction
      trigger={fill("Accept rebuild")}
      title={fill("Accept client {client}'s rebuild?", names)}
      confirmLabel={fill("Accept rebuild")}
      success={fill("Rebuild accepted. Now deploy {tag} to {client}'s servers again.", names)}
      describe={describe}
      description={
        <>
          <p>{fill("The platform rebuilt {client}'s images for {tag}, signed with the release key.", names)}</p>
          <p>{fill("Accept, then deploy {tag} to its servers again: from then on they pull these images. Servers already on {tag} keep the old images until that deployment.", names)}</p>
          <p>{fill("The registry keeps them under this name:")} <bdi dir="ltr" className="font-mono text-[12.5px]">{rebuild.tag}</bdi></p>
          <div className="space-y-2.5 rounded-lg border border-line p-3">
            {images(rebuild).map(([label, before, after]) => (
              <div key={label} className="space-y-0.5">
                <p className="font-medium text-t1">{fill(label)}</p>
                <p>{fill("Now · section")}: <bdi dir="ltr" className="break-all font-mono text-[12px]">{before}</bdi></p>
                <p>{fill("After · section")}: <bdi dir="ltr" className="break-all font-mono text-[12px]">{after}</bdi></p>
              </div>
            ))}
          </div>
          <p>{fill("You will be asked for a code from your authenticator app.")}</p>
        </>
      }
      version={rebuild.version}
      run={(version) => accept({ release: releaseId, rebuild: rebuild.id, version })}
    />
  );
}

/** A release's client rebuilds under the same version (GAP 8b), with the Owner's Accept action on a pending one. */
export function ReleaseRebuilds({ releaseId, releaseTag }: { releaseId: string; releaseTag: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const owner = isOwner(useMe());
  const { currentData: rows, error } = useGetReleaseRebuildsQuery(releaseId);
  if (error) return <FormError message={`${fill("Could not load this release's client rebuilds.")} ${fill(describeApiError(error))}`} />;
  if (!rows) return <Spinner />;
  if (rows.length === 0) return null;
  const when = (value: string) => <DateText>{formatExactIn(value, language)}</DateText>;
  return (
    <section aria-label={fill("Client rebuilds")} className="flex flex-col gap-2.5">
      <h3 className="m-0 text-[14px] font-semibold text-t1">{fill("Client rebuilds")}</h3>
      <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{fill("The platform rebuilt a client's images under this version. Its servers keep the images they have: an Owner accepts, then deploys {tag} to its servers again.", { tag: releaseTag })}</p>
      <ul className="m-0 flex list-none flex-col gap-2.5 p-0">
        {rows.map((rebuild) => (
          <li key={rebuild.id} aria-label={fill("Rebuild {rebuild} of {client}", { rebuild: rebuild.tag, client: rebuild.slug })} className="flex flex-col items-start gap-2.5 rounded-xl border border-line px-3.5 py-3">
            <div className="flex w-full flex-wrap items-center justify-between gap-2">
              <span className="text-[13px] font-medium text-t1"><bdi className="font-sans">{rebuild.slug}</bdi> · <bdi dir="ltr" className="font-mono text-[12.5px]">{rebuild.tag}</bdi></span>
              <StatusBadge tone={STATE[rebuild.state].tone} dot>{fill(STATE[rebuild.state].label)}</StatusBadge>
            </div>
            <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[13px]">
              {images(rebuild).map(([label, before, after]) => (
                <div key={label} className="contents">
                  <dt className="text-t3">{fill(label)}</dt>
                  <dd dir="ltr" className="m-0 font-mono text-[12px] text-t1 rtl:text-end">
                    <span title={before}>{short(before)}</span><span aria-hidden="true"> → </span><span className="sr-only"> {fill("becomes")} </span><span title={after}>{short(after)}</span>
                  </dd>
                </div>
              ))}
            </dl>
            <p className="m-0 text-[12px] text-t3">
              {fill("Copied to our registry")} {when(rebuild.created_at)}
              {rebuild.state === "accepted" && rebuild.accepted_at && <> · {fill("Accepted · state")} {when(rebuild.accepted_at)}{rebuild.accepted_by && <> · <bdi className="font-sans">{rebuild.accepted_by}</bdi></>}</>}
            </p>
            {rebuild.state === "pending" && (owner ? <AcceptRebuild releaseId={releaseId} releaseTag={releaseTag} rebuild={rebuild} /> : <p className="m-0 text-[12px] text-t3">{fill("Only an Owner can accept it.")}</p>)}
          </li>
        ))}
      </ul>
    </section>
  );
}
