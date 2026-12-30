import { CircleCheck, CircleDashed, Lock } from "lucide-react";

import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { OnboardingDetail } from "./onboardingApi";
import { isCurrent, needsOlderKey, recoveryOf, serverWords } from "./recovery";
import { Whole } from "./setupParts";

/** The key by its fingerprint, and what is recorded for each server. It asks for nothing: Prepare adds the key by itself. */
export function RecoveryKey({ detail }: { detail: OnboardingDetail }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const recovery = recoveryOf(detail);
  if (!recovery) return null;
  return (
    <>
      {recovery.servers.length > 0 && (
        <ul aria-label={fill("The key on this client's servers")} className="m-0 flex list-none flex-col gap-2 p-0">
          {recovery.servers.map((server) => {
            const current = isCurrent(server);
            const Icon = current ? CircleCheck : server.sealed_with === "older" ? Lock : CircleDashed;
            const { title, beside } = serverWords(server);
            return (
              <li key={server.server} className={`flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] ${current ? "bg-ok-tint" : "bg-soft"}`}>
                <Icon aria-hidden="true" strokeWidth={1.75} className={`mt-[3px] size-4 flex-none ${current ? "text-ok-text" : "text-t3"}`} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  {title && <span className="font-medium text-t1">{fill(title)}</span>}
                  <span className="flex flex-wrap items-baseline gap-x-2.5 text-t2">
                    <Mono className="whitespace-normal break-all text-[12.5px]">{server.label}</Mono>
                    {beside && <span>{fill(beside)}</span>}
                    {server.sealed_at && <time dateTime={server.sealed_at}>{formatInstantDayIn(server.sealed_at, language)}</time>}
                  </span>
                  {server.stored_at && <span className="text-[12.5px] text-t3">{fill("Its locked copy is in the panel since {day}", { day: formatInstantDayIn(server.stored_at, language) })}</span>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {needsOlderKey(recovery.servers) && (
        <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{fill("The owners must keep the old key as long as a server is locked with it.")}</p>
      )}
      <div className="flex min-w-0 flex-col gap-1.5">
        <span className="text-[12.5px] font-medium text-t2">{fill("The key's fingerprint")}</span>
        <Whole>{recovery.fingerprint}</Whole>
      </div>
    </>
  );
}
