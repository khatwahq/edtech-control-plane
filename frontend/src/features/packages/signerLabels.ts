import type { ChosenPackage } from "./packagesApi";
import type { RequestKind } from "./signerApi";

export const KIND_LABELS: Record<RequestKind, string> = {
  sign: "Signing",
  renewal: "Renewal",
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

/** What the set to sign is, never naming a package next to a set it does not match (Supervisor, #57). */
export function chosenSetLabel(chosen: ChosenPackage): { title: string; note?: string } {
  if (!chosen.package) return { title: "Custom set", note: "Not taken from a package." };
  const name = `${chosen.package.name} version ${chosen.package_version}`;
  if (chosen.matches_package) return { title: name };
  if (chosen.outdated) {
    return { title: `Based on ${name}`, note: `The package has changed since (now version ${chosen.package.version}); the features below are what is signed.` };
  }
  return { title: `${chosen.package.name} + changes`, note: "The chosen set differs from the package; the features below are what is signed." };
}
