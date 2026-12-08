import type { RequestKind } from "./signerApi";

export const KIND_LABELS: Record<RequestKind, string> = {
  sign: "Signing",
  renewal: "Renewal",
  rotation: "Key rotation",
  suspend: "Suspend",
  unsuspend: "Un-suspend",
};

/** "sha256:3f9a1c2b4d5e…": the start of a key fingerprint (the whole one is in its title, on hover). */
export function shortFingerprint(value: string): string {
  const [scheme, hex] = value.includes(":") ? value.split(":", 2) as [string, string] : ["", value];
  const head = hex.length > 12 ? `${hex.slice(0, 12)}…` : hex;
  return scheme ? `${scheme}:${head}` : head;
}
