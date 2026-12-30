import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ASSET_SPECS, COLOUR_FIELDS, FONT_FIELDS, FONT_SUGGESTIONS, MORE_GROUPS, NAME_GROUP, HEX, LANGUAGES, type FieldSpec } from "./brandFields";
import type { BrandClash } from "./brandDraft";
import { useBrandProblem } from "./brandProblems";
import type { BrandField } from "./onboardingApi";

export type BrandValues = Record<BrandField, string>;
export type AssetSpec = (typeof ASSET_SPECS)[number];

/** What a colour picker shows while the typed colour is not complete (the picker needs some value). */
const BLACK = `#${(0).toString(16).padStart(6, "0")}`;

/** "N fields need a look." as a button: it takes the person to the first one. */
export function ProblemCount({ count, onShow }: { count: number; onShow: () => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  if (count === 0) return null;
  return (
    <p role="status" className="m-0 text-[13px] text-bad">
      <Button type="button" variant="link" className="h-auto whitespace-normal p-0 text-start text-[13px] text-bad underline underline-offset-4 hover:no-underline" onClick={onShow}>
        {count === 1 ? tx("1 field needs a look.") : fill("{n} fields need a look.", { n: count })} {tx("Show the first.")}
      </Button>
    </p>
  );
}

const SPECS = [...NAME_GROUP.fields, ...COLOUR_FIELDS, ...FONT_FIELDS, ...MORE_GROUPS.flatMap((group) => group.fields)];

/** Someone else saved another value in a field this person changed too: said here, so a save never replaces it without a word. */
export function BrandClashes({ clashes }: { clashes: BrandClash[] }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  if (!clashes.length) return null;
  return (
    <div role="status" className="flex flex-col gap-1 rounded-lg bg-warn-tint px-3 py-2 text-[12.5px] text-warn-text">
      {clashes.map(({ name, theirs }) => {
        const label = tx(SPECS.find((spec) => spec.name === name)?.label ?? (name === "lang" ? "Language of the client's pages" : name));
        const value = name === "lang" ? tx(LANGUAGES.find((option) => option.value === theirs)?.label ?? theirs) : theirs;
        return <p key={name} className="m-0">{fill(theirs ? "{field}: someone else saved “{value}”. Saving again keeps yours." : "{field}: someone else emptied it. Saving again keeps yours.", { field: label, value })}</p>;
      })}
    </div>
  );
}

function useLabel() {
  const tx = useBoardText();
  return (spec: { label: string; optional?: boolean }) => (spec.optional ? `${tx(spec.label)} (${tx("optional")})` : tx(spec.label));
}

function ColourField({ spec, value, errors, onChange }: { spec: FieldSpec; value: string; errors?: string[]; onChange: (value: string) => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const problem = useBrandProblem();
  const id = `brand-${spec.name}`;
  return (
    <div data-brand-field={spec.name} className="flex flex-col gap-1.5">
      <Field label={tx(spec.label)} hint={spec.hint && tx(spec.hint)} htmlFor={id}>
        <div className="flex w-full items-center gap-2">
          <input type="color" aria-label={fill("{name}: pick a colour", { name: tx(spec.label) })} className="h-8 w-10 shrink-0 cursor-pointer rounded-lg border border-line-panel bg-surface p-[3px]"
            value={HEX.test(value) && value.length === 7 ? value : BLACK} onChange={(event) => onChange(event.target.value)} />
          <Input id={id} dir="ltr" value={value} maxLength={7} placeholder={tx("Type or pick a colour")} spellCheck={false} autoComplete="off" className="max-w-[200px]"
            aria-invalid={errors?.length ? true : undefined} onChange={(event) => onChange(event.target.value.trim())} />
        </div>
      </Field>
      {errors?.map((message) => <FormError key={message} message={problem(message)} />)}
    </div>
  );
}

function TextField({ spec, value, error, onChange, list }: { spec: FieldSpec; value: string; error?: string; onChange: (value: string) => void; list?: string }) {
  const tx = useBoardText();
  const labelOf = useLabel();
  const problem = useBrandProblem();
  const example = spec.placeholder && tx(spec.placeholder);
  // an empty field follows the page, unless its example is a number or an address
  const dir = spec.ltr ? (value || example === spec.placeholder ? "ltr" : undefined) : value ? "auto" : undefined;
  return (
    <div data-brand-field={spec.name}>
      <Field label={labelOf(spec)} hint={spec.hint && tx(spec.hint)} error={error && problem(error)}>
        <Input value={value} maxLength={spec.maxLength ?? 300} placeholder={example} dir={dir} list={list}
          aria-invalid={error ? true : undefined} spellCheck={false} autoComplete="off" onChange={(event) => onChange(event.target.value)} />
      </Field>
    </div>
  );
}

function Group({ id, title, intro, children }: { id: string; title: string; intro: string; children: ReactNode }) {
  const tx = useBoardText();
  return (
    <section aria-labelledby={`g-${id}`} className="flex min-w-0 flex-col gap-4 rounded-xl border border-line p-[18px]">
      <div className="flex flex-col gap-0.5"><h3 id={`g-${id}`} className="m-0 text-[14.5px] font-semibold text-t1">{tx(title)}</h3><p className="m-0 text-[12.5px] text-t3">{tx(intro)}</p></div>
      {children}
    </section>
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
  const tx = useBoardText();
  const problem = useBrandProblem();
  const first = (name: string) => problems[name]?.[0];
  const text = (spec: FieldSpec, list?: string) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={onChange(spec.name)} list={list} />;
  return (
    <>
      <Group id={NAME_GROUP.id} title={NAME_GROUP.title} intro={NAME_GROUP.intro}>{NAME_GROUP.fields.map((spec) => text(spec))}</Group>
      <Group id="colours" title="Colours" intro="Type a colour or pick one. The preview updates as you go.">
        {COLOUR_FIELDS.map((spec) => <ColourField key={spec.name} spec={spec} value={values[spec.name]} errors={problems[spec.name]} onChange={onChange(spec.name)} />)}
      </Group>
      <Group id="fonts" title="Fonts" intro="Only fonts from Google Fonts can be used.">
        <datalist id="font-suggestions">{FONT_SUGGESTIONS.map((font) => <option key={font} value={font} />)}</datalist>
        {FONT_FIELDS.map((spec) => text(spec, "font-suggestions"))}
      </Group>
      <Group id="logo" title="Logo and icons" intro="Small files only. The panel checks each one when you upload it.">
        {ASSET_SPECS.map((spec) => <div key={spec.role} data-brand-field={spec.role} className="border-t border-line pt-3.5 first-of-type:border-t-0 first-of-type:pt-0">{assetTile(spec, first(spec.role) && problem(first(spec.role)!))}</div>)}
      </Group>
      {MORE_GROUPS.map((group) => (
        <Group key={group.id} id={group.id} title={group.title} intro={group.intro}>
          {group.id === "page" && (
            <div data-brand-field="lang">
              <Field label={tx("Language of the client's pages")} error={first("lang") && problem(first("lang")!)}>
                <SelectField value={values.lang} onValueChange={onChange("lang")} options={LANGUAGES.map((option) => ({ ...option, label: tx(option.label) }))} aria-label={tx("Language of the client's pages")} />
              </Field>
            </div>
          )}
          {group.fields.map((spec) => text(spec))}
        </Group>
      ))}
    </>
  );
}

/** One picture of the brand: what it looks like now, what to do with it, and why a file was refused. */
export function PictureRow({ spec, note, picture, children, problem }: { spec: AssetSpec; note: string; picture: ReactNode; children: ReactNode; problem?: string | null }) {
  const labelOf = useLabel();
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <span className="flex h-12 w-20 flex-none items-center justify-center overflow-hidden rounded-[9px] bg-soft p-1.5 text-center text-[11px] leading-tight text-t3">{picture}</span>
        <span className="flex min-w-0 flex-1 basis-[170px] flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{labelOf({ label: spec.label, optional: !spec.required })}</span><span className="text-[12px] leading-normal text-t3">{note}</span></span>
        <span className="flex flex-wrap gap-2">{children}</span>
      </div>
      <FormError message={problem} />
    </div>
  );
}
