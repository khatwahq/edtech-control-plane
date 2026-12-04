import { useMemo, useState } from "react";

import { replayMapEdits } from "@/features/rbac/merge";

export type Draft = Record<string, string>;

/** The fields of `draft` that differ from `opened`: what this person changed. */
export function changedFields(opened: Draft, draft: Draft): Draft {
  return Object.fromEntries(Object.entries(draft).filter(([key, value]) => opened[key] !== value));
}

/**
 * A form's draft over a record that carries a `version` (clients, servers). The record it was opened on is kept, even
 * if the list refreshes meanwhile, so a save names the version the person actually saw. When the server refuses with
 * 409 `stale_version` and sends the current record, `rebase` keeps every field this person changed and takes the rest
 * from the current record: someone else's change is shown, not overwritten, and nothing the person typed is lost.
 */
export function useVersionedDraft<T extends { version: number }>(record: T | undefined, toDraft: (record?: T) => Draft) {
  const [base, setBase] = useState(record);
  const opened = useMemo(() => toDraft(base), [base, toDraft]);
  const [draft, setDraft] = useState(opened);
  return {
    base,
    draft,
    changes: changedFields(opened, draft),
    set: (name: string) => (event: { target: { value: string } }) => setDraft((current) => ({ ...current, [name]: event.target.value })),
    rebase(current: T) {
      setDraft(replayMapEdits(toDraft(current), opened, draft));
      setBase(current);
    },
    /** After a save: the saved record is the new starting point. */
    reset(saved: T) {
      setBase(saved);
      setDraft(toDraft(saved));
    },
  };
}

/** "" for an empty date or number field becomes null; numbers are parsed. Text stays as typed. */
export function toPayload(changes: Draft, kinds: { dates?: string[]; numbers?: string[] }): Record<string, string | number | null> {
  return Object.fromEntries(Object.entries(changes).map(([key, value]) => {
    if (kinds.dates?.includes(key)) return [key, value || null];
    if (kinds.numbers?.includes(key)) return [key, value.trim() ? Number(value) : null];
    return [key, value];
  }));
}

export function withoutKeys(draft: Draft, keys: string[]): Draft {
  return Object.fromEntries(Object.entries(draft).filter(([key]) => !keys.includes(key)));
}
