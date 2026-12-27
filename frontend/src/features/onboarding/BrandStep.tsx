import { Check, ImageUp, Lock, Trash2 } from "lucide-react";
import { type ChangeEvent, type FormEvent, type RefObject, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { BrandPreview } from "./BrandPreview";
import { type AssetSpec, BrandFields, ProblemCount } from "./BrandForm";
import { focusFirstProblem } from "./brandFields";
import {
  type AssetRole, type BrandField, type OnboardingDetail, assetUrl, brandZipUrl, useFinishBrandMutation,
  useRemoveAssetMutation, useSaveBrandMutation, useUploadAssetMutation,
} from "./onboardingApi";

type Values = Record<BrandField, string>;

function AssetTile({ id, version, spec, asset, problem }: {
  id: string; version: number; spec: AssetSpec; asset: OnboardingDetail["assets"][AssetRole]; problem?: string;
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
    <div className="flex w-full flex-col gap-3 rounded-lg border p-4">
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
/** What the wizard shares with this form: the newest version it knows, and how to keep what was typed before leaving. */
export interface BrandDraft {
  version: RefObject<number>;
  /** Saves the draft if something was typed; false: it could not be saved, and the form says why. Null while the form is not open. */
  leave: RefObject<(() => Promise<boolean>) | null>;
}

export function BrandStep({ detail, draft }: { detail: OnboardingDetail; draft?: BrandDraft }) {
  const [values, setValues] = useState<Values>(detail.brand as Values);
  const [save, saving] = useSaveBrandMutation();
  const [finish, finishing] = useFinishBrandMutation();
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const dirty = (Object.keys(values) as BrandField[]).some((name) => values[name] !== detail.brand[name]);
  const done = Boolean(detail.brand_done);
  // a problem is shown for a field the person has not edited since the last save: a changed field is rechecked on save
  const problems: Record<string, string[] | undefined> = {};
  for (const [name, list] of Object.entries(detail.problems)) {
    if (!(name in values) || values[name as BrandField] === detail.brand[name as BrandField]) problems[name] = list;
  }
  const busy = saving.isLoading || finishing.isLoading;
  const problemCount = Object.keys(detail.problems).length;

  const set = (name: BrandField) => (value: string) => { setNotice(null); setValues((current) => ({ ...current, [name]: value })); };
  const formRef = useRef<HTMLFormElement>(null);

  async function persist(): Promise<number | null> {
    setFailure(null);
    const result = await save({ id: detail.id, version: Math.max(detail.version, draft?.version.current ?? 0), values });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(error.code === "stale_version"
        ? "Someone else changed this meanwhile. Reload the page to see their changes."
        : describeApiError(error));
      return null;
    }
    if (draft) draft.version.current = result.data.version;
    return result.data.version;
  }

  const leave = async () => !dirty || await persist() !== null;
  const latest = useRef(leave);
  latest.current = leave;
  useEffect(() => {
    if (!draft) return;
    const { leave: slot } = draft;
    slot.current = () => latest.current();
    return () => { slot.current = null; };
  }, [draft]);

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
      if (error.code === "brand_has_problems") focusFirstProblem(formRef.current, detail.problems);
      return;
    }
    setNotice("Brand step finished.");
  }

  return (
    <form ref={formRef} onSubmit={(event) => void onSave(event)} aria-label="Brand" className="grid gap-6 lg:grid-cols-3">
      <div className="min-w-0 space-y-6 lg:col-span-2">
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

        <BrandFields values={values} problems={problems} onChange={set} assetTile={(spec, problem) => (
          <AssetTile id={detail.id} version={detail.version} spec={spec} asset={detail.assets[spec.role]} problem={problem} />
        )} />

        <div className="sticky bottom-0 z-10 -mx-1 space-y-2 border-t bg-white/95 px-1 py-4 backdrop-blur">
          {failure && <FormError message={failure} />}
          {!failure && <ProblemCount count={problemCount} onShow={() => focusFirstProblem(formRef.current, detail.problems)} />}
          {notice && !failure && <p role="status" className="text-sm text-green-700">{notice}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" disabled={busy} onClick={() => void onFinish()}>Finish this step</Button>
            <Button type="submit" variant="outline" disabled={busy || !dirty}>Save and come back later</Button>
            {dirty && <span className="text-sm text-muted-foreground">You have changes that are not saved.</span>}
          </div>
        </div>
      </div>

      <aside className="min-w-0 lg:sticky lg:top-4 lg:self-start">
        <BrandPreview primary={values.color_primary} accent={values.color_accent} namePrimary={values.name_primary} nameAccent={values.name_accent}
          fontDisplay={values.font_display} surfaces={detail.preview} logoUrl={detail.assets.logo.present ? assetUrl(detail.id, "logo") : null} />
      </aside>
    </form>
  );
}
