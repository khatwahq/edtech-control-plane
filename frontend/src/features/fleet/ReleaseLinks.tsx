import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { releaseReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetReleasesQuery } from "@/features/releases/releasesApi";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Attention, type Client, type Server, useSetInstalledMutation, useSetPinMutation } from "./fleetApi";
import { ATTENTION_TEXT, ELIGIBILITY_TEXT } from "./labels";
import { Code, Part, PartNote } from "./sheetParts";

// One page of releases for a picker (the server's maximum); newest first, as the releases list orders them.
const PICKER_PAGE = { search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1, page_size: 200 };
const GOOD_ONLY = { ...PICKER_PAGE, withdrawn: "false", integrity_alert: "false" };

/** The server's update eligibility, in words. Display only: nothing enforces it before Phase 3. */
export function EligibilityBadge({ eligibility }: { eligibility: Client["update_eligibility"] }) {
  const tx = useBoardText();
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <StatusBadge tone={eligibility.allowed ? "ok" : "warn"}>{tx(eligibility.allowed ? "Updates allowed · state" : "No updates")}</StatusBadge>
      <span>{tx(ELIGIBILITY_TEXT[eligibility.reason] ?? "Unknown reason.")}</span>
    </span>
  );
}

export function AttentionNote({ attention }: { attention: Attention }) {
  const tx = useBoardText();
  return attention ? <PartNote tone="bad" role="alert"><p className="m-0">{tx(ATTENTION_TEXT[attention])}</p></PartNote> : null;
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

const MUTED = "m-0 text-[12.5px] leading-[1.6] text-t3";

/** The choice of a release and its button, on one line. */
function PickRelease({ label, hint, value, onChoose, options, action, onAction }: {
  label: string; hint?: string; value: string; onChoose: (release: string) => void; options: { value: string; label: string }[]; action: string; onAction: () => void;
}) {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1"><LabeledSelect label={label} value={value} onValueChange={onChoose} options={[{ value: "", label: tx("Choose a release") }, ...options]} /></div>
        <Button disabled={!value} onClick={onAction}>{action}</Button>
      </div>
      {hint && <p className={MUTED}>{hint}</p>}
    </div>
  );
}

/** A client's pinned release: the tag, a warning when it went bad, and (clients.manage) set or clear. */
export function PinSection({ client, canManage }: { client: Client; canManage: boolean }) {
  const fill = useFilledBoardText();
  const readsReleases = useReadsReleases();
  const picking = canManage && readsReleases && client.status !== "archived";
  const releases = useGetReleasesQuery(GOOD_ONLY, { skip: !picking });
  const [setPin] = useSetPinMutation();
  const { choice, error, choose, settle } = useChoice(client.version);
  const options = (releases.currentData?.results ?? []).filter((release) => release.id !== client.pinned_release);

  async function pin() {
    if (settle(await setPin({ clientId: client.id, release: choice.release, version: choice.version }))) toast.success(fill("Release pinned."));
  }

  return (
    <Part id="pin" title={fill("Pinned release")} hint={fill("The release this client is held at. Recorded only: nothing deploys or enforces it yet.")}>
      <p className="m-0 text-[13px] text-t1">{client.pinned_release_tag ? <Code>{client.pinned_release_tag}</Code> : fill("No pin.")}</p>
      <AttentionNote attention={client.pin_attention} />
      {canManage && client.status !== "archived" && (
        <>
          {picking ? (
            <PickRelease label={fill("Pin to a release")} hint={fill("Only releases that are neither withdrawn nor under an integrity alert.")} value={choice.release} onChoose={choose}
              options={options.map((release) => ({ value: release.id, label: release.prerelease ? fill("{tag} (pre-release)", { tag: release.tag }) : release.tag }))}
              action={fill("Pin")} onAction={() => void pin()} />
          ) : <p className={MUTED}>{fill("You need releases.view to choose a release.")}</p>}
          {client.pinned_release && (
            <div><ConfirmAction
              trigger="Clear pin" title={fill("Clear the pin of {name}?", { name: client.name })} confirmLabel="Clear pin" success="Pin cleared."
              description={<p>{fill("The client is no longer held at {tag}.", { tag: client.pinned_release_tag ?? "" })}</p>}
              version={client.version} run={(version) => setPin({ clientId: client.id, release: null, version })}
            /></div>
          )}
          <FormError message={error ? fill(describeApiError(error)) : null} />
        </>
      )}
    </Part>
  );
}

/** What runs on a server, as staff recorded it: any release, with a warning when that release is bad. */
export function InstalledSection({ server, canManage }: { server: Server; canManage: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const readsReleases = useReadsReleases();
  const picking = canManage && readsReleases && !server.archived_at;
  const releases = useGetReleasesQuery(PICKER_PAGE, { skip: !picking });
  const [setInstalled] = useSetInstalledMutation();
  const { choice, error, choose, settle } = useChoice(server.version);
  const options = (releases.currentData?.results ?? []).filter((release) => release.id !== server.installed_release);

  async function record() {
    if (settle(await setInstalled({ serverId: server.id, release: choice.release, version: choice.version }))) toast.success(fill("Installed release recorded."));
  }

  return (
    <Part id="installed" title={fill("Installed release")}
      hint={fill("A manual record of what runs on this server. The panel does not check the server; it records what you enter, even a bad release, so the record matches reality.")}>
      <p className="m-0 text-[13px] text-t1">
        {server.installed_release_tag
          ? <><Code>{server.installed_release_tag}</Code>{server.installed_recorded_at && <span className="text-t3"> · {fill("recorded {time}", { time: formatExactIn(server.installed_recorded_at, language) })}</span>}</>
          : fill("Not recorded.")}
      </p>
      <AttentionNote attention={server.installed_attention} />
      {canManage && !server.archived_at && (
        <>
          {picking ? (
            <PickRelease label={fill("Record the installed release")} value={choice.release} onChoose={choose} options={options.map((release) => ({
              value: release.id, label: release.integrity_alert ? fill("{tag} (integrity alert)", { tag: release.tag }) : release.withdrawn ? fill("{tag} (withdrawn)", { tag: release.tag }) : release.tag,
            }))} action={fill("Record")} onAction={() => void record()} />
          ) : <p className={MUTED}>{fill("You need releases.view to choose a release.")}</p>}
          {server.installed_release && (
            <div><ConfirmAction
              trigger="Clear record" title={fill("Clear the installed release of {name}?", { name: server.label })} confirmLabel="Clear record" success="Record cleared."
              description={<p>{fill("The panel will no longer say {tag} runs here.", { tag: server.installed_release_tag ?? "" })}</p>}
              version={server.version} run={(version) => setInstalled({ serverId: server.id, release: null, version })}
            /></div>
          )}
          <FormError message={error ? fill(describeApiError(error)) : null} />
        </>
      )}
    </Part>
  );
}
