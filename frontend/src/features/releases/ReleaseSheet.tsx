import { ShieldAlert } from "lucide-react";

import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog } from "@/components/ui/dialog";
import { SheetBody, SheetFooter, SheetFrame } from "@/components/ui/form-sheet";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { DateText } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Fact } from "./ReleaseChecks";
import { ReleaseRebuilds } from "./ReleaseRebuilds";
import { type Release, useGetReleaseQuery, useSetWithdrawnMutation } from "./releasesApi";
import { releaseState } from "./releaseState";
import { clientsText } from "./words";

/** One release: whether it may be deployed and why not, who runs it, its commit, its clients' rebuilds, and withdraw or restore. */
export function ReleaseSheet({ id, close }: { id: string; close: () => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const { currentData: release, error, refetch } = useGetReleaseQuery(id);
  const when = (value: string | null) => (value ? <DateText>{formatExactIn(value, language)}</DateText> : "—");
  const state = release && releaseState(release, false);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetFrame title={release?.tag ?? fill("Release details")} description={fill("Release details")}>
        <SheetBody>
          {error ? <QueryError title={fill("Could not load this release")} error={error} retry={refetch} /> : !release || !state ? <Spinner /> : (
            <>
              {release.integrity_alert && (
                <div role="alert" className="flex items-start gap-3 rounded-lg bg-bad-tint p-3.5 text-[13px] leading-[1.65] text-t2">
                  <ShieldAlert aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-4 flex-none text-bad" />
                  <span><strong className="block font-semibold text-bad">{fill("Do not deploy this release")}</strong>{fill("Its tag points to another commit than the first one the panel saw. The commit below is the first one. Ask the platform's owners why it moved.")}</span>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2 text-[13px] text-t2">
                <StatusBadge tone={state.tone} dot>{fill(state.word)}</StatusBadge>{state.why && !release.integrity_alert && <span>{fill(state.why)}</span>}
              </div>
              <dl className="m-0 grid grid-cols-1 gap-x-6 min-[400px]:grid-cols-2 gap-y-3.5">
                <Fact label={fill("Published · section")}>{when(release.published_at)}</Fact>
                <Fact label={fill("First seen by the panel")}>{when(release.first_seen_at)}</Fact>
                <Fact label={fill("Kind · section")}>{fill(release.prerelease ? "Trial release" : "Full release")}</Fact>
                {release.clients_count !== undefined && <Fact label={fill("Clients on it")}>{release.clients_count ? clientsText(release.clients_count, language) : fill("No client yet")}</Fact>}
                <div className="min-[400px]:col-span-2"><Fact label={fill("First commit seen")}><bdi dir="ltr" className="break-all font-mono text-[12.5px]">{release.commit_sha}</bdi></Fact></div>
                {/* text, not a link: the panel offers no way to another site */}
                {release.html_url && <div className="min-[400px]:col-span-2"><Fact label={fill("On GitHub")}><bdi dir="ltr" className="break-all font-mono text-[12.5px]">{release.html_url}</bdi></Fact></div>}
              </dl>
              <ReleaseRebuilds releaseId={release.id} releaseTag={release.tag} />
            </>
          )}
        </SheetBody>
        {release && hasPermission(me, "releases.manage") && <SheetFooter><div className="flex justify-end"><WithdrawOrRestore release={release} /></div></SheetFooter>}
      </SheetFrame>
    </Dialog>
  );
}

function WithdrawOrRestore({ release }: { release: Release }) {
  const fill = useFilledBoardText();
  const [setWithdrawn] = useSetWithdrawnMutation();
  if (release.withdrawn) {
    return (
      <ConfirmAction key="restore" size="default" trigger={fill("Restore · control")} title={fill("Restore {tag}?", { tag: release.tag })} confirmLabel={fill("Restore release")} success={fill("Release restored.")}
        description={<p className="m-0">{fill(release.integrity_alert ? "It is no longer withdrawn, but it still cannot be deployed: its tag moved." : "It is no longer withdrawn. It can be deployed again if everything else about it is ready.")}</p>}
        version={release.version} run={(version) => setWithdrawn({ id: release.id, version, withdrawn: false })} />
    );
  }
  return (
    <ConfirmAction key="withdraw" size="default" danger trigger={fill("Withdraw")} title={fill("Withdraw {tag}?", { tag: release.tag })} confirmLabel={fill("Withdraw release")} success={fill("Release withdrawn.")}
      description={<p className="m-0">{fill("Nobody can deploy it after that. Servers that run it now keep running it. You can restore it later.")}</p>}
      version={release.version} run={(version) => setWithdrawn({ id: release.id, version, withdrawn: true })} />
  );
}
