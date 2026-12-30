import { ImageUp } from "lucide-react";
import { type ChangeEvent, type FormEvent, type RefObject, useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";

import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { BrandPreview } from "./BrandPreview";
import { type AssetSpec, BrandClashes, BrandFields, PictureRow, ProblemCount } from "./BrandForm";
import { useBrandDraft } from "./brandDraft";
import { focusFirstProblem } from "./brandFields";
import { brandRefusal } from "./brandProblems";
import {
  type AssetRole, type BrandField, type OnboardingDetail, assetUrl, brandZipUrl, useFinishBrandMutation,
  useRemoveAssetMutation, useSaveBrandMutation, useUploadAssetMutation,
} from "./onboardingApi";
import { Note } from "./setupParts";

type Values = Record<BrandField, string>;

function AssetTile({ id, version, spec, asset, problem }: {
  id: string; version: number; spec: AssetSpec; asset: OnboardingDetail["assets"][AssetRole]; problem?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [upload, uploading] = useUploadAssetMutation();
  const [remove, removing] = useRemoveAssetMutation();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const [refusal, setRefusal] = useState<unknown>(null);
  const [bust, setBust] = useState(0); // a new picture bypasses the browser's cache of the old one

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setRefusal(null);
    const result = await upload({ id, role: spec.role, file, version });
    if ("error" in result && result.error) setRefusal(result.error);
    else setBust((current) => current + 1);
  }

  async function clear() {
    setRefusal(null);
    const result = await remove({ id, role: spec.role, version });
    if ("error" in result && result.error) setRefusal(result.error);
    else setBust((current) => current + 1);
  }

  const why = refusal ? brandRefusal(refusal, tx, language) : problem;
  return (
    <PictureRow spec={spec} note={tx(spec.hint)} problem={why}
      picture={asset.present ? <img src={`${assetUrl(id, spec.role)}?v=${bust}`} alt={fill("{name} as uploaded", { name: tx(spec.label) })} className="max-h-full max-w-full object-contain" /> : tx("No file yet")}>
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-label={fill("{name} file", { name: tx(spec.label) })} accept=".png,.jpg,.jpeg,.webp,.ico,.svg" onChange={(event) => void pick(event)} />
      <Button type="button" variant="secondary" disabled={uploading.isLoading} onClick={() => input.current?.click()}>
        <ImageUp aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{asset.present ? tx("Replace") : tx("Upload")}
      </Button>
      {asset.present && <Button type="button" variant="ghost" disabled={removing.isLoading} onClick={() => void clear()}>{tx("Remove")}</Button>}
    </PictureRow>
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
  const form = useBrandDraft(detail as { version: number; brand: Values });
  const { values, dirty } = form;
  const tx = useBoardText();
  const { language } = useT();
  const kept = useRef<Values | null>(null); // what the last save sent: it needs no second one on the way out
  const [save, saving] = useSaveBrandMutation();
  const [finish, finishing] = useFinishBrandMutation();
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const done = Boolean(detail.brand_done);
  // a problem is shown for a field the person has not edited since the last save: a changed field is rechecked on save
  const problems: Record<string, string[] | undefined> = {};
  for (const [name, list] of Object.entries(detail.problems)) {
    if (!(name in values) || values[name as BrandField] === detail.brand[name as BrandField]) problems[name] = list;
  }
  const busy = saving.isLoading || finishing.isLoading;
  const problemCount = Object.keys(detail.problems).length;

  const set = (name: BrandField) => (value: string) => { setNotice(null); form.set(name, value); };
  const formRef = useRef<HTMLFormElement>(null);

  async function persist(): Promise<number | null> {
    setFailure(null);
    const result = await save({ id: detail.id, version: Math.max(detail.version, draft?.version.current ?? 0), values: form.changes });
    if ("error" in result && result.error) {
      setFailure(brandRefusal(result.error, tx, language));
      return null;
    }
    if (draft) draft.version.current = result.data.version;
    form.saved(result.data as { version: number; brand: Values }, values);
    kept.current = values;
    return result.data.version;
  }

  // leaving by a link, the browser's back or the sidebar: what was typed is saved first; closing the tab asks
  const unsaved = () => dirty && kept.current !== values;
  const leave = async () => !unsaved() || await persist() !== null;
  const latest = useRef(leave);
  latest.current = leave;
  useEffect(() => {
    if (!draft) return;
    const { leave: slot } = draft;
    slot.current = () => latest.current();
    return () => { slot.current = null; };
  }, [draft]);

  const blocker = useBlocker(({ currentLocation, nextLocation }) => unsaved() && currentLocation.pathname !== nextLocation.pathname);
  const { state: blocked, proceed } = blocker;
  useEffect(() => {
    if (blocked === "blocked") void latest.current().then((saved) => { if (saved) proceed(); });
  }, [blocked, proceed]);
  useEffect(() => {
    if (!dirty) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [dirty]);

  async function onSave(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (await persist() !== null) setNotice(tx("Saved. You can leave and come back later."));
  }

  async function onFinish() {
    if (busy) return;
    const version = dirty ? await persist() : detail.version;
    if (version === null) return;
    const result = await finish({ id: detail.id, version });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(brandRefusal(error, tx, language));
      if (error.code === "brand_has_problems") focusFirstProblem(formRef.current, detail.problems);
      return;
    }
    setNotice(tx("Brand step finished."));
  }

  return (
    <form ref={formRef} onSubmit={(event) => void onSave(event)} aria-label={tx("Brand")} className="grid min-w-0 gap-5 min-[1280px]:grid-cols-[minmax(0,1fr)_264px]">
      <div className="flex min-w-0 flex-col gap-5">
        {done && !dirty && (
          <Note tone="ok" role="status" title={tx("The Brand step is finished.")}>
            <div className="flex flex-col items-start gap-2.5">
              <span>{tx("The files are ready for the platform. Download them here.")}</span>
              <Button asChild variant="secondary"><a href={brandZipUrl(detail.id)}>{tx("Download the brand files")}</a></Button>
              {!detail.brand_request.enabled && <span className="text-[12.5px] text-t3">{tx("The panel cannot send them to the platform by itself yet.")}</span>}
            </div>
          </Note>
        )}

        <BrandFields values={values} problems={problems} onChange={set} assetTile={(spec, problem) => (
          <AssetTile id={detail.id} version={detail.version} spec={spec} asset={detail.assets[spec.role]} problem={problem} />
        )} />

        <div className="sticky bottom-0 z-10 flex flex-col gap-2 border-t border-line bg-surface py-3.5">
          <FormError message={failure} />
          <BrandClashes clashes={form.clashes} />
          {!failure && <ProblemCount count={problemCount} onShow={() => focusFirstProblem(formRef.current, detail.problems)} />}
          {notice && !failure && <p role="status" className="m-0 text-[13px] text-ok-text">{notice}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" disabled={busy} onClick={() => void onFinish()}>{tx("Finish this step")}</Button>
            <Button type="submit" variant="secondary" disabled={busy || !dirty}>{tx("Save")}</Button>
            {blocked === "blocked" && failure && !busy && <Button type="button" variant="ghost" onClick={proceed}>{tx("Leave without saving")}</Button>}
            {dirty && <span className="text-[12.5px] text-t3">{tx("You have changes that are not saved.")}</span>}
          </div>
        </div>
      </div>

      <aside className="min-w-0 min-[1280px]:sticky min-[1280px]:top-4 min-[1280px]:self-start">
        <BrandPreview primary={values.color_primary} accent={values.color_accent} namePrimary={values.name_primary} nameAccent={values.name_accent}
          fontDisplay={values.font_display} surfaces={detail.preview} logoUrl={detail.assets.logo.present ? assetUrl(detail.id, "logo") : null} />
      </aside>
    </form>
  );
}
