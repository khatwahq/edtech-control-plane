/**
 * The role and roles-of-a-user endpoints replace the whole list they are given. An editor opened a while ago must not
 * send its stale snapshot: it re-reads the current value just before saving and replays only what this person changed
 * on it, so a change another administrator made meanwhile is kept. (The server has no version check; the remaining
 * window is the time between that read and the write.)
 */
export function replayMapEdits<V>(current: Record<string, V>, opened: Record<string, V>, draft: Record<string, V>) {
  const next = { ...current };
  for (const key of Object.keys(opened)) if (!Object.hasOwn(draft, key)) delete next[key];
  for (const [key, value] of Object.entries(draft)) if (opened[key] !== value) next[key] = value;
  return next;
}

export function replayListEdits(current: string[], opened: string[], draft: string[]): string[] {
  const removed = new Set(opened.filter((id) => !draft.includes(id)));
  const added = draft.filter((id) => !opened.includes(id));
  return [...current.filter((id) => !removed.has(id)), ...added.filter((id) => !current.includes(id))];
}

export function sameMembers(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((id) => b.includes(id));
}
