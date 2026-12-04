import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Field, FormError, Select } from "@/components/ui/input";
import { releaseReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetReleasesQuery } from "@/features/releases/releasesApi";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { type Attention, type Client, type Server, useSetInstalledMutation, useSetPinMutation } from "./fleetApi";
import { ATTENTION_TEXT, ELIGIBILITY_TEXT } from "./labels";

// One page of releases for a picker (the server's maximum); newest first, as the releases list orders them.
const PICKER_PAGE = { search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1, page_size: 200 };
const GOOD_ONLY = { ...PICKER_PAGE, withdrawn: "false", integrity_alert: "false" };

/** The server's update eligibility, in words. Display only: nothing enforces it before Phase 3. */
export function EligibilityBadge({ eligibility }: { eligibility: Client["update_eligibility"] }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Badge tone={eligibility.allowed ? "success" : "warning"}>{eligibility.allowed ? "Updates allowed" : "No updates"}</Badge>
      <span>{ELIGIBILITY_TEXT[eligibility.reason] ?? "Unknown reason."}</span>
    </span>
  );
}

export function AttentionNote({ attention }: { attention: Attention }) {
  if (!attention) return null;
  return (
    <p role="alert" className="rounded-control border border-error bg-error-soft p-3 text-label text-ink">
      {ATTENTION_TEXT[attention]}
    </p>
  );
}

function useReadsReleases() {
  const me = useMe();
  return releaseReaders.some((key) => hasPermission(me, key));
}

/**
 * A choice made in a picker and the record's version when it was made: saving sends that version, so a change that
 * arrived meanwhile is refused (409) instead of overwritten. After a refusal the choice stays (the person's edit is
 * kept) with the version the refusal reported, and the panel behind shows the record as it is now: saving again is a
 * new decision on that state.
 */
function useChoice(version: number) {
  const [choice, setChoice] = useState({ release: "", version });
  const [error, setError] = useState<unknown>(null);
  return {
    choice,
    error,
    choose: (release: string) => { setError(null); setChoice({ release, version }); },
    settle: (result: { data?: { version: number }; error?: unknown }) => {
      if (!result.error) {
        setChoice({ release: "", version: result.data?.version ?? version });
        return true;
      }
      setError(result.error);
      const stale = result.error as Partial<ApiError>;
      if (stale.code === "stale_version" && stale.version !== undefined) setChoice((kept) => ({ ...kept, version: stale.version! }));
      return false;
    },
  };
}

/** A client's pinned release: the tag, a warning when it went bad, and (clients.manage) set or clear. */
export function PinSection({ client, canManage }: { client: Client; canManage: boolean }) {
  const readsReleases = useReadsReleases();
  const picking = canManage && readsReleases && client.status !== "archived";
  const releases = useGetReleasesQuery(GOOD_ONLY, { skip: !picking });
  const [setPin] = useSetPinMutation();
  const { choice, error, choose, settle } = useChoice(client.version);
  const options = (releases.currentData?.results ?? []).filter((release) => release.id !== client.pinned_release);

  async function pin() {
    if (settle(await setPin({ clientId: client.id, release: choice.release, version: choice.version }))) toast.success("Release pinned.");
  }

  return (
    <section aria-labelledby="pin-heading" className="space-y-3 border-t border-border pt-4">
      <h3 id="pin-heading" className="text-body font-semibold text-ink">Pinned release</h3>
      <p className="text-caption text-ink-muted">
        The release this client is held at. Recorded only: nothing deploys or enforces it yet.
      </p>
      <p className="text-label text-ink">
        {client.pinned_release_tag ? <code dir="ltr">{client.pinned_release_tag}</code> : "No pin."}
      </p>
      <AttentionNote attention={client.pin_attention} />
      {canManage && client.status !== "archived" && (
        <>
          {picking ? (
            <div className="flex items-end gap-2">
              <Field label="Pin to a release" hint="Only releases that are neither withdrawn nor under an integrity alert.">
                <Select value={choice.release} onChange={(event) => choose(event.target.value)}>
                  <option value="">Choose a release</option>
                  {options.map((release) => <option key={release.id} value={release.id}>{release.tag}{release.prerelease ? " (pre-release)" : ""}</option>)}
                </Select>
              </Field>
              <Button disabled={!choice.release} onClick={() => void pin()}>Pin</Button>
            </div>
          ) : <p className="text-caption text-ink-muted">You need releases.view to choose a release.</p>}
          {client.pinned_release && (
            <ConfirmAction
              trigger="Clear pin" title={`Clear ${client.name}'s pin?`} confirmLabel="Clear pin" success="Pin cleared."
              description={<p>The client is no longer held at {client.pinned_release_tag}.</p>}
              version={client.version} run={(version) => setPin({ clientId: client.id, release: null, version })}
            />
          )}
          <FormError message={error ? describeApiError(error) : null} />
        </>
      )}
    </section>
  );
}

/** What runs on a server, as staff recorded it: any release, with a warning when that release is bad. */
export function InstalledSection({ server, canManage }: { server: Server; canManage: boolean }) {
  const readsReleases = useReadsReleases();
  const picking = canManage && readsReleases && !server.archived_at;
  const releases = useGetReleasesQuery(PICKER_PAGE, { skip: !picking });
  const [setInstalled] = useSetInstalledMutation();
  const { choice, error, choose, settle } = useChoice(server.version);
  const options = (releases.currentData?.results ?? []).filter((release) => release.id !== server.installed_release);

  async function record() {
    if (settle(await setInstalled({ serverId: server.id, release: choice.release, version: choice.version }))) toast.success("Installed release recorded.");
  }

  return (
    <section aria-labelledby="installed-heading" className="space-y-3 border-t border-border pt-4">
      <h3 id="installed-heading" className="text-body font-semibold text-ink">Installed release</h3>
      <p className="text-caption text-ink-muted">
        A manual record of what runs on this server. The panel does not check the server; it records what you enter,
        even a bad release, so the record matches reality.
      </p>
      <p className="text-label text-ink">
        {server.installed_release_tag
          ? <><code dir="ltr">{server.installed_release_tag}</code>{server.installed_recorded_at && <span className="text-ink-muted"> · recorded {new Date(server.installed_recorded_at).toLocaleString()}</span>}</>
          : "Not recorded."}
      </p>
      <AttentionNote attention={server.installed_attention} />
      {canManage && !server.archived_at && (
        <>
          {picking ? (
            <div className="flex items-end gap-2">
              <Field label="Record the installed release">
                <Select value={choice.release} onChange={(event) => choose(event.target.value)}>
                  <option value="">Choose a release</option>
                  {options.map((release) => <option key={release.id} value={release.id}>
                    {release.tag}{release.integrity_alert ? " (integrity alert)" : release.withdrawn ? " (withdrawn)" : ""}
                  </option>)}
                </Select>
              </Field>
              <Button disabled={!choice.release} onClick={() => void record()}>Record</Button>
            </div>
          ) : <p className="text-caption text-ink-muted">You need releases.view to choose a release.</p>}
          {server.installed_release && (
            <ConfirmAction
              trigger="Clear record" title={`Clear ${server.label}'s installed release?`} confirmLabel="Clear record" success="Record cleared."
              description={<p>The panel will no longer say {server.installed_release_tag} runs here.</p>}
              version={server.version} run={(version) => setInstalled({ serverId: server.id, release: null, version })}
            />
          )}
          <FormError message={error ? describeApiError(error) : null} />
        </>
      )}
    </section>
  );
}
