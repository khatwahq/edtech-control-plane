import { type FormEvent, useState } from "react";

import { Button } from "./button";
import { Field, Input, Select } from "./input";

export type FilterField<N extends string> =
  | { name: N; label: string; kind: "search"; placeholder?: string }
  | { name: N; label: string; kind: "select"; options: [value: string, label: string][] };

/** A list's filters as one form: edit, then apply (written to the URL by the page) or clear. */
export function FilterForm<N extends string>({ label, fields, values, apply }: {
  label: string;
  fields: FilterField<N>[];
  values: Record<N, string>;
  apply: (next: Record<N, string>) => void;
}) {
  const [draft, setDraft] = useState(values);
  const set = (name: N) => (event: { target: { value: string } }) => setDraft({ ...draft, [name]: event.target.value });
  function submit(event: FormEvent) {
    event.preventDefault();
    apply(draft);
  }
  function clear() {
    const empty = Object.fromEntries(fields.map(({ name }) => [name, ""])) as Record<N, string>;
    setDraft(empty);
    apply(empty);
  }
  return (
    <form aria-label={label} onSubmit={submit} className="space-y-3 rounded-card border border-border bg-surface p-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {fields.map((field) => (
          <Field key={field.name} label={field.label}>
            {field.kind === "search" ? (
              <Input type="search" maxLength={100} value={draft[field.name]} placeholder={field.placeholder} onChange={set(field.name)} />
            ) : (
              <Select value={draft[field.name]} onChange={set(field.name)}>
                {field.options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              </Select>
            )}
          </Field>
        ))}
      </div>
      <div className="flex gap-3">
        <Button type="submit">Apply filters</Button>
        <Button type="button" variant="secondary" onClick={clear}>Clear</Button>
      </div>
    </form>
  );
}
