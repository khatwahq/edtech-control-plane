import { Check, ImageUp, Lock, Trash2 } from "lucide-react";
import { type ChangeEvent, type FormEvent, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { BrandPreview } from "./BrandPreview";
import { buildBrandJson } from "./buildBrandJson";
import { PlatformPreview } from "./PlatformPreview";
import { fieldOfProblem, type PreviewProblem } from "./previewProtocol";
import { previewReason } from "./previewReasons";
import { assetNames, usePreviewAssets } from "./usePreviewAssets";
import { ASSET_SPECS, COLOUR_FIELDS, FONT_FIELDS, FONT_SUGGESTIONS, MORE_GROUPS, NAME_GROUP, HEX, LANGUAGES, type FieldSpec } from "./brandFields";
import {
  type AssetRole, type BrandField, type OnboardingDetail, assetUrl, brandZipUrl, useFinishBrandMutation,
  useGetBrandPreviewQuery, useRemoveAssetMutation, useSaveBrandMutation, useUploadAssetMutation,
} from "./onboardingApi";

type Values = Record<BrandField, string>;

/** What a colour picker shows while the typed colour is not complete (the picker needs some value). */
const BLACK = `#${(0).toString(16).padStart(6, "0")}`;

function ColourField({ spec, value, errors, onChange }: { spec: FieldSpec; value: string; errors?: string[]; onChange: (value: string) => void }) {
  return (
    <div>
      <Field label={spec.label} hint={spec.hint}>
        <div className="flex w-full items-center gap-3">
          <Input dir="ltr" value={value} maxLength={7} placeholder="Type or pick a colour" spellCheck={false} autoComplete="off"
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
    <div>
      <Field label={spec.optional ? `${spec.label} (optional)` : spec.label} hint={spec.hint}>
        <Input value={value} maxLength={spec.maxLength ?? 300} placeholder={spec.placeholder} dir={spec.ltr ? "ltr" : undefined} list={list}
          aria-invalid={error ? true : undefined} spellCheck={false} autoComplete="off" onChange={(event) => onChange(event.target.value)} />
      </Field>
      <FormError message={error} />
    </div>
  );
}

function AssetTile({ id, version, spec, asset, problem }: {
  id: string; version: number; spec: (typeof ASSET_SPECS)[number]; asset: OnboardingDetail["assets"][AssetRole]; problem?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [upload, uploading] = useUploadAssetMutation();
  const [remove, removing] = useRemoveAssetMutation();
  const [refusal, setRefusal] = useState<string | null>(null);
  const [bust, setBust] = useState(0); // a new picture bypasses the browser's cache of the old one

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setRefusal(null);
    const result = await upload({ id, role: spec.role, file, version });
    if ("error" in result && result.error) setRefusal(describeApiError(result.error));
    else setBust((current) => current + 1);
  }

  async function clear() {
    setRefusal(null);
    const result = await remove({ id, role: spec.role, version });
    if ("error" in result && result.error) setRefusal(describeApiError(result.error));
    else setBust((current) => current + 1);
  }

  return (
    <div className="flex flex-col gap-3 rounded-lg border p-4">
      <div>
        <p className="text-sm font-medium">{spec.label}{spec.required ? "" : " (optional)"}</p>
        <p className="text-sm text-muted-foreground">{spec.hint}</p>
      </div>
      <div className="flex h-24 items-center justify-center rounded-md border border-dashed bg-gray-50">
        {asset.present
          ? <img src={`${assetUrl(id, spec.role)}?v=${bust}`} alt={`${spec.label} as uploaded`} className="max-h-20 max-w-full object-contain" />
          : <span className="text-sm text-muted-foreground">Nothing uploaded yet</span>}
      </div>
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-label={`${spec.label} file`} accept=".png,.jpg,.jpeg,.webp,.ico,.svg" onChange={(event) => void pick(event)} />
      <div className="flex gap-2">
        <Button type="button" variant="outline" disabled={uploading.isLoading} className="space-x-2" onClick={() => input.current?.click()}>
          <ImageUp className="h-4 w-4" aria-hidden="true" /><span>{asset.present ? "Replace" : "Upload"}</span>
        </Button>
        {asset.present && (
          <Button type="button" variant="ghost" disabled={removing.isLoading} className="space-x-2" onClick={() => void clear()}>
            <Trash2 className="h-4 w-4" aria-hidden="true" /><span>Remove</span>
          </Button>
        )}
      </div>
      <FormError message={refusal ?? problem} />
    </div>
  );
}

/**
 * The Brand step (W-1): the client's name, colours, fonts, logo, favicon and contact details, with the headers drawn
 * live in the client's colours. The values are saved as a draft (the person can leave and come back); the step is
 * finished only when nothing is wrong, and the files for the platform can then be downloaded. Every refusal is
 * shown under its own field in plain words; the server decides each one, with the platform's own checker.
 */
export function BrandStep({ detail }: { detail: OnboardingDetail }) {
  const [values, setValues] = useState<Values>(detail.brand as Values);
  const [save, saving] = useSaveBrandMutation();
  const [finish, finishing] = useFinishBrandMutation();
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [frameProblems, setFrameProblems] = useState<PreviewProblem[]>([]);
  const fields = useRef<HTMLDivElement>(null);
  const previewStatus = useGetBrandPreviewQuery(undefined, { refetchOnMountOrArgChange: true });
  const previewUrl = previewStatus.data?.state === "ok" ? previewStatus.data.url : null;
  // the preview follows every keystroke: brand.json is built here from the typed values, not fetched
  const names = assetNames(detail.assets);
  const namesKey = JSON.stringify(names);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `namesKey` is the content of `names`
  const brandJson = useMemo(() => buildBrandJson(detail.client.slug, values, names), [detail.client.slug, values, namesKey]);
  const previewAssets = usePreviewAssets(detail, previewUrl !== null);
  const dirty = (Object.keys(values) as BrandField[]).some((name) => values[name] !== detail.brand[name]);
  const done = Boolean(detail.brand_done);
  // a problem is shown for a field the person has not edited since the last save: a changed field is rechecked on save
  const problems: Record<string, string[] | undefined> = {};
  for (const [name, list] of Object.entries(detail.problems)) {
    if (!(name in values) || values[name as BrandField] === detail.brand[name as BrandField]) problems[name] = list;
  }
  // what the platform's own pages say is wrong, beside the field it belongs to (the server's sentence wins when it has one)
  for (const item of frameProblems) {
    const field = fieldOfProblem(item.path);
    if (field && !problems[field]?.length) problems[field] = [`The preview cannot draw this: ${item.message}`];
  }
  const busy = saving.isLoading || finishing.isLoading;
  const problemCount = Object.keys(detail.problems).length;

  const set = (name: BrandField) => (value: string) => { setNotice(null); setValues((current) => ({ ...current, [name]: value })); };
  const first = (name: string) => problems[name]?.[0];

  /** "N fields need a look": the first field that needs attention gets the focus and scrolls into view. */
  function focusFirstProblem() {
    const target = fields.current?.querySelector<HTMLElement>('[aria-invalid="true"], [role="alert"]');
    if (!target) return;
    if (!target.matches("input, textarea, button, select")) target.tabIndex = -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  async function persist(): Promise<number | null> {
    setFailure(null);
    const result = await save({ id: detail.id, version: detail.version, values });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(error.code === "stale_version"
        ? "Someone else changed this meanwhile. Reload the page to see their changes."
        : describeApiError(error));
      return null;
    }
    return result.data.version;
  }

  async function onSave(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (await persist() !== null) setNotice("Saved. You can leave and come back later.");
  }

  async function onFinish() {
    if (busy) return;
    const version = dirty ? await persist() : detail.version;
    if (version === null) return;
    const result = await finish({ id: detail.id, version });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(error.code === "brand_has_problems"
        ? "Some fields need a look before this step can be finished. They are marked below."
        : describeApiError(error));
      if (error.code === "brand_has_problems") window.setTimeout(focusFirstProblem, 100);
      return;
    }
    setNotice("Brand step finished.");
  }

  return (
    <form onSubmit={(event) => void onSave(event)} aria-label="Brand" className="grid gap-6 lg:grid-cols-5">
      <div ref={fields} className="min-w-0 space-y-6 lg:col-span-3">
        {done && !dirty && (
          <div role="status" className="flex items-start gap-3 rounded-lg border border-green-200 bg-green-50 p-4 text-sm">
            <Check className="mt-0.5 h-5 w-5 shrink-0 text-green-600" aria-hidden="true" />
            <div className="space-y-3">
              <p className="font-medium">The Brand step is finished.</p>
              <p>The files are ready for the platform. Download them now; sending them to the platform is the next piece of work.</p>
              <div className="flex flex-wrap items-center gap-3">
                <Button asChild><a href={brandZipUrl(detail.id)}>Download the brand files</a></Button>
                <Button type="button" variant="outline" disabled aria-describedby="brand-request-reason" className="space-x-2">
                  <Lock className="h-4 w-4" aria-hidden="true" /><span>Create brand request</span>
                </Button>
              </div>
              <p id="brand-request-reason" className="text-muted-foreground">
                {detail.brand_request.reason || "Ready."}
              </p>
            </div>
          </div>
        )}

        <section aria-labelledby="g-name" className="space-y-4 rounded-lg border bg-white p-5">
          <div><h3 id="g-name" className="text-lg font-semibold">{NAME_GROUP.title}</h3><p className="text-sm text-muted-foreground">{NAME_GROUP.intro}</p></div>
          {NAME_GROUP.fields.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={set(spec.name)} />)}
        </section>

        <section aria-labelledby="g-colours" className="space-y-4 rounded-lg border bg-white p-5">
          <div><h3 id="g-colours" className="text-lg font-semibold">Colours</h3><p className="text-sm text-muted-foreground">Type a colour or pick one. The preview updates as you go.</p></div>
          {COLOUR_FIELDS.map((spec) => <ColourField key={spec.name} spec={spec} value={values[spec.name]} errors={problems[spec.name]} onChange={set(spec.name)} />)}
        </section>

        <section aria-labelledby="g-fonts" className="space-y-4 rounded-lg border bg-white p-5">
          <div><h3 id="g-fonts" className="text-lg font-semibold">Fonts</h3><p className="text-sm text-muted-foreground">Only fonts from Google Fonts can be used.</p></div>
          <datalist id="font-suggestions">{FONT_SUGGESTIONS.map((font) => <option key={font} value={font} />)}</datalist>
          {FONT_FIELDS.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={set(spec.name)} list="font-suggestions" />)}
        </section>

        <section aria-labelledby="g-logo" className="space-y-4 rounded-lg border bg-white p-5">
          <div><h3 id="g-logo" className="text-lg font-semibold">Logo and icons</h3><p className="text-sm text-muted-foreground">Small files only. The panel checks each one when you upload it.</p></div>
          <div className="grid gap-4 md:grid-cols-3">
            {ASSET_SPECS.map((spec) => (
              <AssetTile key={spec.role} id={detail.id} version={detail.version} spec={spec} asset={detail.assets[spec.role]} problem={first(spec.role)} />
            ))}
          </div>
        </section>

        {MORE_GROUPS.map((group) => (
          <section key={group.id} aria-labelledby={`g-${group.id}`} className="space-y-4 rounded-lg border bg-white p-5">
            <div><h3 id={`g-${group.id}`} className="text-lg font-semibold">{group.title}</h3><p className="text-sm text-muted-foreground">{group.intro}</p></div>
            {group.id === "page" && (
              <div>
                <Field label="Language of the client's pages"><SelectField value={values.lang} onValueChange={set("lang")} options={LANGUAGES} aria-label="Language of the client's pages" /></Field>
                <FormError message={first("lang")} />
              </div>
            )}
            {group.fields.map((spec) => <TextField key={spec.name} spec={spec} value={values[spec.name]} error={first(spec.name)} onChange={set(spec.name)} />)}
          </section>
        ))}

        <div className="sticky bottom-0 z-10 -mx-1 space-y-2 border-t bg-white/95 px-1 py-4 backdrop-blur">
          {failure && <FormError message={failure} />}
          {!failure && problemCount > 0 && (
            <p role="status" className="text-sm text-red-600">
              <button type="button" onClick={focusFirstProblem} className="text-left underline underline-offset-2 hover:no-underline focus-visible:outline focus-visible:outline-2">
                {problemCount === 1 ? "1 field needs a look." : `${problemCount} fields need a look.`}
              </button>{" "}Click to go to the first one.
            </p>
          )}
          {notice && !failure && <p role="status" className="text-sm text-green-700">{notice}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" disabled={busy} onClick={() => void onFinish()}>Finish this step</Button>
            <Button type="submit" variant="outline" disabled={busy || !dirty}>Save and come back later</Button>
            {dirty && <span className="text-sm text-muted-foreground">You have changes that are not saved.</span>}
          </div>
        </div>
      </div>

      <aside className="min-w-0 space-y-4 lg:col-span-2 lg:sticky lg:top-4 lg:self-start">
        {previewUrl ? (
          <PlatformPreview src={previewUrl} brand={brandJson} assets={previewAssets} onProblems={setFrameProblems} />
        ) : (
          <>
            {previewStatus.data?.state === "none" && (
              <div role="status" className="space-y-2 rounded-lg border bg-white p-4 text-sm">
                <p className="font-medium">{previewReason(previewStatus.data.reason)}</p>
                {previewStatus.data.reason !== "none" && (
                  <Button type="button" size="sm" variant="outline" onClick={() => void previewStatus.refetch()}>Check again</Button>
                )}
                <p className="text-muted-foreground">The headers below still show your colours. Everything else works as usual.</p>
              </div>
            )}
            <BrandPreview primary={values.color_primary} accent={values.color_accent} namePrimary={values.name_primary} nameAccent={values.name_accent}
              fontDisplay={values.font_display} surfaces={detail.preview} logoUrl={detail.assets.logo.present ? assetUrl(detail.id, "logo") : null} />
          </>
        )}
      </aside>
    </form>
  );
}
