import { CloudDownload } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExact } from "@/lib/datetime";

import { MIRROR_NOW_REFUSALS, type MirrorPhase, mirrorPhase, mirrorReason } from "./mirrorState";
import { type Release, useMirrorReleaseMutation } from "./releasesApi";

const BADGE: Record<MirrorPhase, { label: string; variant: "gold" | "success" | "silver" | "destructive" | "secondary" }> = {
  queued: { label: "Queued", variant: "gold" },
  running: { label: "Mirroring", variant: "gold" },
  mirrored: { label: "Mirrored", variant: "success" },
  failed: { label: "Not mirrored", variant: "destructive" },
  none: { label: "Not mirrored yet", variant: "secondary" },
};

/** The registry copy's state in a few words, for the list. */
export function MirrorBadge({ release }: { release: Release }) {
  const phase = mirrorPhase(release);
  const { label, variant } = BADGE[phase];
  const counts = phase === "running" && release.mirror_images_total > 0 ? ` ${release.mirror_images_done}/${release.mirror_images_total}` : "";
  return <Badge variant={variant}>{label + counts}</Badge>;
}

/** What the panel knows of the release's signature, in words (never "safe": the signature says who built it). */
function signatureText(release: Release): string {
  switch (release.release_signature) {
    case "verified":
      return "Signed with the platform's release key, checked by the panel.";
    case "unsigned":
      return "Not signed.";
    case "signature_unverified":
      return "Signed, but the panel had no release key to check it with.";
    default:
      return "Not checked yet: the panel checks it when it mirrors the release.";
  }
}

function Progress({ done, total }: { done: number; total: number }) {
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <div
      role="progressbar"
      aria-label="Images mirrored"
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={done}
      className="h-2 w-full overflow-hidden rounded-full bg-gray-200"
    >
      <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} />
    </div>
  );
}

function Status({ release, phase }: { release: Release; phase: MirrorPhase }) {
  if (phase === "queued")
    return (
      <p role="status" className="flex items-center gap-2">
        <Spinner /> Queued: waiting for the worker to start the run.
      </p>
    );
  if (phase === "running") {
    const { mirror_images_done: done, mirror_images_total: total } = release;
    return (
      <div role="status" className="space-y-2">
        <p className="flex items-center gap-2">
          <Spinner /> {total > 0 ? `Mirroring: ${done} of ${total} images done.` : "Mirroring: reading the release from GitHub."}
        </p>
        {total > 0 && <Progress done={done} total={total} />}
      </div>
    );
  }
  if (phase === "mirrored")
    return (
      <p role="status">
        Mirrored{release.mirrored_at ? <> on <time dateTime={release.mirrored_at}>{formatExact(release.mirrored_at)}</time></> : null}. Client
        servers pull this release's images from the panel's registry.
        {release.mirror_error && (
          <span className="mt-2 block text-amber-700">
            The last run did not finish: {mirrorReason(release.mirror_error)} The images mirrored before are kept.
          </span>
        )}
      </p>
    );
  if (phase === "failed")
    return (
      <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-gray-900">
        <p className="font-semibold text-red-600">Not mirrored</p>
        <p>{mirrorReason(release.mirror_error || "error")}</p>
      </div>
    );
  return (
    <p role="status">
      Not mirrored yet. The panel mirrors each new signed stable release on its own within the hour; Mirror now does it at once.
    </p>
  );
}

/** The release's copy in the panel's registry (R2): its state, live while a run is queued or under way (the sheet reads
 * the release again every 2 s meanwhile), and "Mirror now" for releases.manage. */
export function ReleaseMirror({ release, canManage }: { release: Release; canManage: boolean }) {
  const [mirror, state] = useMirrorReleaseMutation();
  const [error, setError] = useState<string | null>(null);
  const phase = mirrorPhase(release);
  const busy = phase === "queued" || phase === "running";
  const blocked = release.withdrawn
    ? "A withdrawn release is not mirrored."
    : release.integrity_alert
      ? "A release with an integrity alert is not mirrored."
      : null;

  async function run() {
    setError(null);
    const result = await mirror(release.id);
    if (!result.error) return;
    const code = (result.error as Partial<ApiError>).code;
    setError((code && MIRROR_NOW_REFUSALS[code]) || describeApiError(result.error));
  }

  return (
    <section aria-label="Registry copy" className="space-y-3 rounded-lg border border-border p-3 text-sm">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-gray-900">Registry copy</h3>
        <MirrorBadge release={release} />
      </div>
      <Status release={release} phase={phase} />
      <p className="text-gray-500">{signatureText(release)}</p>
      {canManage &&
        (blocked ? (
          <p className="text-gray-500">{blocked}</p>
        ) : (
          <div className="space-y-2">
            <Button type="button" className="gap-2" disabled={busy || state.isLoading} onClick={() => void run()}>
              <CloudDownload aria-hidden="true" className="h-4 w-4" />
              {state.isLoading ? "Asking…" : "Mirror now"}
            </Button>
            <FormError message={error} />
          </div>
        ))}
    </section>
  );
}
