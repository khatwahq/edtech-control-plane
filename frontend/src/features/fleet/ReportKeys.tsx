import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type ReportKey, useGetReportKeysQuery } from "./reportKeysApi";
import { Code, Part } from "./sheetParts";

function trustedLabel(key: ReportKey): string {
  if (key.trusted_via === "prepare") return "trusted from Prepare server";
  if (key.trusted_via === "person") return "trusted by a person";
  return "trusted";
}

function stateLabel(key: ReportKey, fill: FilledText): string {
  switch (key.state) {
    case "pending":
      return fill("pending: waiting for a person to compare the fingerprint");
    case "trusted":
      return fill(trustedLabel(key));
    case "retired":
      return fill("retired (was {state})", { state: fill(trustedLabel(key)) });
    case "revoked":
      return fill("revoked");
  }
}

const TONE: Record<ReportKey["state"], BadgeTone> = { trusted: "ok", revoked: "bad", pending: "warn", retired: "neutral" };

/**
 * The server's report-signing keys (design/finance.md §2.3): the public fingerprint and how each came to be trusted.
 * A key the server's own Prepare server pinned is trusted by the system and says so ("trusted from Prepare server");
 * any other key stays pending for a person. Read only here.
 */
export function ReportKeys({ serverId }: { serverId: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { data, isLoading, isError } = useGetReportKeysQuery(serverId);
  const keys = data?.results ?? [];
  const at = (value: string) => formatExactIn(value, language);
  return (
    <Part id="report-keys" title={fill("Report-signing key")}>
      {isLoading && <p className="m-0 text-[13px] text-t3">{fill("Loading…")}</p>}
      {isError && <p className="m-0 text-[13px] text-t2">{fill("The report-signing keys could not be loaded.")}</p>}
      {!isLoading && !isError && keys.length === 0 && (
        <p className="m-0 text-[13px] text-t2">{fill("No report-signing key yet: the server has not sent a signed report.")}</p>
      )}
      {keys.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0" aria-label={fill("Report-signing keys")}>
          {keys.map((key) => (
            <li key={key.id} className="flex flex-col items-start gap-1.5 border-t border-line py-2.5 first:border-t-0 first:pt-0">
              <Code>{key.fingerprint}</Code>
              <StatusBadge tone={TONE[key.state]} className="h-auto min-h-5 whitespace-normal">{stateLabel(key, fill)}</StatusBadge>
              <span className="text-[12px] text-t3">
                {[
                  fill("First seen {time}", { time: at(key.first_seen_at) }), key.trusted_at && fill("trusted {time}", { time: at(key.trusted_at) }),
                  key.revoked_at && fill("revoked {time}", { time: at(key.revoked_at) }),
                ].filter(Boolean).join(" · ")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Part>
  );
}
