import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";

import { ASSET_SPECS, COLOUR_FIELDS, FONT_FIELDS, FONT_SUGGESTIONS, MORE_GROUPS, NAME_GROUP, HEX, LANGUAGES, type FieldSpec } from "./brandFields";
import type { BrandField } from "./onboardingApi";

export type BrandValues = Record<BrandField, string>;
export type AssetSpec = (typeof ASSET_SPECS)[number];

/** What a colour picker shows while the typed colour is not complete (the picker needs some value). */
const BLACK = `#${(0).toString(16).padStart(6, "0")}`;

/** "N fields need a look." as a button: it takes the person to the first one. */
export function ProblemCount({ count, onShow }: { count: number; onShow: () => void }) {
  if (count === 0) return null;
  return (
    <p role="status" className="text-sm text-red-600">
      <Button type="button" variant="link" className="h-auto p-0 text-red-600 underline underline-offset-4 hover:no-underline" onClick={onShow}>
        {count === 1 ? "1 field needs a look." : `${count} fields need a look.`} Show the first.
      </Button>
    </p>
  );
}

function ColourField({ spec, value, errors, onChange }: { spec: FieldSpec; value: string; errors?: string[]; onChange: (value: string) => void }) {
  const id = `brand-${spec.name}`;
  return (
    <div data-brand-field={spec.name}>
      <Field label={spec.label} hint={spec.hint} htmlFor={id}>
        <div className="flex w-full items-center gap-3">
          <Input id={id} dir="ltr" value={value} maxLength={7} placeholder="Type or pick a colour" spellCheck={false} autoComplete="off"
            aria-invalid={errors?.length ? true : undefined} onChange={(event) => onChange(event.target.value.trim())} />
          <input type="color" aria-label={`${spec.label}: pick a colour`} className="h-12 w-14 shrink-0 cursor-pointer rounded-md border bg-white p-1"
            value={HEX.test(value) && value.length === 7 ? value : BLACK} onChange={(event) => onChange(event.target.value)} />
        </div>
      </Field>
      {errors?.map((message) => <FormError key={message} message={message} />)}
    </div>
  );
}

function TextField({ spec, value, error, onChange, list }: { spec: FieldSpec; value: string; error?: string; onChange: (value: string) => void; list?: string }) {
  return (
    <div data-brand-field={spec.name}>
      <Field label={spec.optional ? `${spec.label} (optional)` : spec.label} hint={spec.hint}>
        <Input value={value} maxLength={spec.maxLength ?? 300} placeholder={spec.placeholder} dir={spec.ltr ? "ltr" : undefined} list={list}
          aria-invalid={error ? true : undefined} spellCheck={false} autoComplete="off" onChange={(event) => onChange(event.target.value)} />
      </Field>
      <FormError message={error} />
    </div>
  );
}

/**
 * The Brand form's sections (W-1's Brand step, and W-2's edit of an existing client): the name, the colours, the
 * fonts, the pictures (drawn by the caller: a new client uploads, an existing one replaces) and the contact and page
 * details. Each field holder carries ``data-brand-field`` so "N fields need a look" can take the person there.
 */
export function BrandFields({ values, problems, onChange, assetTile }: {
  values: BrandValues;
  problems: Record<string, string[] | undefined>;
  onChange: (name: BrandField) => (value: string) => void;
  assetTile: (spec: AssetSpec, problem?: string) => ReactNode;
}) {
  const first = (name: string) => problems[name]?.[0];
  return (
    <>
      <section aria-labelledby="g-name" className="space-y-4 rounded-lg border bg-white p-5">
        <div><h3 id="g-name" className="text-lg font-semibold">{NAME_GROUP.title}</h3><p className="text-sm text-muted-foreground">{NAME_GROUP.intro}</p></div>
        {NAME_GROUP.fields.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={onChange(spec.name)} />)}
      </section>

      <section aria-labelledby="g-colours" className="space-y-4 rounded-lg border bg-white p-5">
        <div><h3 id="g-colours" className="text-lg font-semibold">Colours</h3><p className="text-sm text-muted-foreground">Type a colour or pick one. The preview updates as you go.</p></div>
        {COLOUR_FIELDS.map((spec) => <ColourField key={spec.name} spec={spec} value={values[spec.name]} errors={problems[spec.name]} onChange={onChange(spec.name)} />)}
      </section>

      <section aria-labelledby="g-fonts" className="space-y-4 rounded-lg border bg-white p-5">
        <div><h3 id="g-fonts" className="text-lg font-semibold">Fonts</h3><p className="text-sm text-muted-foreground">Only fonts from Google Fonts can be used.</p></div>
        <datalist id="font-suggestions">{FONT_SUGGESTIONS.map((font) => <option key={font} value={font} />)}</datalist>
        {FONT_FIELDS.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={onChange(spec.name)} list="font-suggestions" />)}
      </section>

      <section aria-labelledby="g-logo" className="space-y-4 rounded-lg border bg-white p-5">
        <div><h3 id="g-logo" className="text-lg font-semibold">Logo and icons</h3><p className="text-sm text-muted-foreground">Small files only. The panel checks each one when you upload it.</p></div>
        <div className="grid gap-4 md:grid-cols-3">
          {ASSET_SPECS.map((spec) => <div key={spec.role} data-brand-field={spec.role} className="flex">{assetTile(spec, first(spec.role))}</div>)}
        </div>
      </section>

      {MORE_GROUPS.map((group) => (
        <section key={group.id} aria-labelledby={`g-${group.id}`} className="space-y-4 rounded-lg border bg-white p-5">
          <div><h3 id={`g-${group.id}`} className="text-lg font-semibold">{group.title}</h3><p className="text-sm text-muted-foreground">{group.intro}</p></div>
          {group.id === "page" && (
            <div data-brand-field="lang">
              <Field label="Language of the client's pages"><SelectField value={values.lang} onValueChange={onChange("lang")} options={LANGUAGES} aria-label="Language of the client's pages" /></Field>
              <FormError message={first("lang")} />
            </div>
          )}
          {group.fields.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={onChange(spec.name)} />)}
        </section>
      ))}
    </>
  );
}
