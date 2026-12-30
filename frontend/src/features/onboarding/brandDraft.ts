import { useState } from "react";

import type { BrandField } from "./onboardingApi";

type Values = Record<BrandField, string>;
interface BrandRecord { version: number; brand: Values }
/** A field that this person and someone else both changed: this person's text stays in the form, theirs is told. */
export interface BrandClash { name: BrandField; theirs: string }
interface State { version: number; base: Values; values: Values; clashes: BrandClash[] }

const names = (values: Values) => Object.keys(values) as BrandField[];
const start = ({ version, brand }: BrandRecord): State => ({ version, base: brand, values: brand, clashes: [] });

/** The form over a newer record: what this person changed stays, every other field takes the record's value. */
function rebased({ base, values, clashes }: State, { version, brand }: BrandRecord): State {
  const next = { ...brand };
  const clash: BrandClash[] = [];
  for (const name of names(brand)) {
    if (values[name] === base[name]) continue;
    next[name] = values[name];
    const known = clashes.some((one) => one.name === name);
    if ((known || brand[name] !== base[name]) && brand[name] !== values[name]) clash.push({ name, theirs: brand[name] });
  }
  return { version, base: brand, values: next, clashes: clash };
}

/**
 * A brand form over a record that others may save too. The page asks for the record again on its own (after a refused
 * save, an upload, a poll), and with it comes the newest version: the form then takes the other person's changes, so a
 * save never puts an old value back over them. Only the fields this person changed are sent.
 */
export function useBrandDraft(record: BrandRecord) {
  const [state, setState] = useState(() => start(record));
  let now = state;
  if (record.version > state.version) {
    now = rebased(state, record);
    setState(now);
  }
  const { base, values, clashes, version } = now;
  const changes = Object.fromEntries(names(values).filter((name) => values[name] !== base[name]).map((name) => [name, values[name]])) as Partial<Values>;
  return {
    values, changes, clashes, version,
    dirty: Object.keys(changes).length > 0,
    set: (name: BrandField, value: string) => setState((current) => ({ ...current, values: { ...current.values, [name]: value } })),
    /** After a save of `sent`: the answer is the new starting point; what was typed since stays. */
    saved: (answer: BrandRecord, sent: Values) => setState((current) => {
      const next = { ...answer.brand };
      for (const name of names(next)) if (current.values[name] !== sent[name]) next[name] = current.values[name];
      return { version: answer.version, base: answer.brand, values: next, clashes: [] };
    }),
  };
}
