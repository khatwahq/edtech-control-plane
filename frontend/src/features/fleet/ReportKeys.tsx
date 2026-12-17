import { Badge } from "@/components/ui/badge";
import { formatExact } from "@/lib/datetime";

import { type ReportKey, useGetReportKeysQuery } from "./reportKeysApi";

function trustedLabel(key: ReportKey): string {
  if (key.trusted_via === "prepare") return "trusted from Prepare server";
  if (key.trusted_via === "person") return "trusted by a person";
  return "trusted";
}

function stateLabel(key: ReportKey): string {
  switch (key.state) {
    case "pending":
      return "pending: waiting for a person to compare the fingerprint";
    case "trusted":
      return trustedLabel(key);
    case "retired":
      return `retired (was ${trustedLabel(key)})`;
    case "revoked":
      return "revoked";
  }
}

function tone(state: ReportKey["state"]): "default" | "secondary" | "destructive" | "outline" {
  if (state === "trusted") return "default";
  if (state === "revoked") return "destructive";
  if (state === "pending") return "outline";
  return "secondary";
}

/**
 * The server's report-signing keys (design/finance.md §2.3): the public fingerprint and how each came to be trusted.
 * A key the server's own Prepare server pinned is trusted by the system and says so ("trusted from Prepare server");
 * any other key stays pending for a person. Read only here.
 */
export function ReportKeys({ serverId }: { serverId: string }) {
  const { data, isLoading, isError } = useGetReportKeysQuery(serverId);
  const keys = data?.results ?? [];
  return (
    <section aria-labelledby="report-keys-heading" className="space-y-3 border-t border-border pt-4">
      <h3 id="report-keys-heading" className="text-base font-semibold text-gray-900">Report-signing key</h3>
      {isLoading && <p className="text-sm text-gray-500">Loading…</p>}
      {isError && <p className="text-sm text-gray-500">The report-signing keys could not be loaded.</p>}
      {!isLoading && !isError && keys.length === 0 && (
        <p className="text-sm text-gray-500">No report-signing key yet: the server has not sent a signed report.</p>
      )}
      {keys.length > 0 && (
        <ul className="divide-y divide-border text-sm" aria-label="Report-signing keys">
          {keys.map((key) => (
            <li key={key.id} className="space-y-1 py-2">
              <code dir="ltr" className="block break-all text-xs">{key.fingerprint}</code>
              <Badge variant={tone(key.state)}>{stateLabel(key)}</Badge>
              <span className="block text-xs text-gray-500">
                First seen {formatExact(key.first_seen_at)}
                {key.trusted_at ? ` · trusted ${formatExact(key.trusted_at)}` : ""}
                {key.revoked_at ? ` · revoked ${formatExact(key.revoked_at)}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
