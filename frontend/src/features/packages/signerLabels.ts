import type { FilledText } from "@/pages/designV2/useBoardText";

import type { ChosenPackage } from "./packagesApi";
import type { RequestKind } from "./signerApi";

export const KIND_LABELS: Record<RequestKind, string> = {
  sign: "Signing",
  renewal: "Renewal · state",
  rotation: "Key rotation",
  suspend: "Suspend",
  unsuspend: "Un-suspend",
  mac_rotation: "Move to the panel's key",
};

/** "sha256:3f9a1c2b4d5e…": the start of a key fingerprint (the whole one is in its title, on hover). */
export function shortFingerprint(value: string): string {
  const [scheme, hex] = value.includes(":") ? value.split(":", 2) as [string, string] : ["", value];
  const head = hex.length > 12 ? `${hex.slice(0, 12)}…` : hex;
  return scheme ? `${scheme}:${head}` : head;
}

const plain: FilledText = (en, values) => en.replace(/\{(\w+)\}/g, (whole, key: string) => String(values?.[key] ?? whole));

/** What the set to sign is, never naming a package next to a set it does not match (Supervisor, #57). */
export function chosenSetLabel(chosen: ChosenPackage, fill: FilledText = plain): { title: string; note?: string } {
  if (!chosen.package) return { title: fill("Custom set"), note: fill("Not taken from a package.") };
  const values = { name: chosen.package.name, version: chosen.package_version ?? "" };
  const name = fill("{name} version {version}", values);
  if (chosen.matches_package) return { title: name };
  if (chosen.outdated) {
    return { title: fill("Based on {name} version {version}", values), note: fill("The package has changed since (now version {version}); the features below are what is signed.", { version: chosen.package.version }) };
  }
  return { title: fill("{name} + changes", values), note: fill("The chosen set differs from the package; the features below are what is signed.") };
}
