import type { Contract, ContractVersion } from "./financeApi";

/** Where a contract stands on a Cairo day: not started yet, in force, or ended (its last day is before today). */
export type ContractState = "upcoming" | "in_force" | "ended";

export const STATE_TEXT: Record<ContractState, string> = { upcoming: "Starts later", in_force: "In force", ended: "Ended" };

export function firstStart(contract: Contract): string | null {
  return contract.versions[0]?.starts_on ?? null;
}

export function contractState(contract: Contract, today: string): ContractState {
  if (contract.ends_on && contract.ends_on < today) return "ended";
  const start = firstStart(contract);
  if (start && start > today) return "upcoming";
  return "in_force";
}

/** The version in force on `today`; before the first one starts, the first; after the end, the last. */
export function versionOn(contract: Contract, today: string): ContractVersion | undefined {
  const started = contract.versions.filter((version) => version.starts_on <= today);
  return started.at(-1) ?? contract.versions[0];
}

/** A client's contracts never overlap: its current one is the one that starts last. */
export function newestContract(contracts: Contract[]): Contract | undefined {
  return [...contracts].sort((a, b) => (firstStart(b) ?? "").localeCompare(firstStart(a) ?? ""))[0];
}

/** Each client once, with its current contract and how many it has. */
export function byClient(contracts: Contract[]): { contract: Contract; count: number }[] {
  const groups = new Map<string, Contract[]>();
  for (const contract of contracts) groups.set(contract.client.id, [...(groups.get(contract.client.id) ?? []), contract]);
  return [...groups.values()].map((group) => ({ contract: newestContract(group)!, count: group.length }));
}
