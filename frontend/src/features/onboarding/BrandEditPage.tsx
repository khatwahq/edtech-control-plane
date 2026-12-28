import { Check, ExternalLink, ImageUp, Loader2 } from "lucide-react";
import { type ChangeEvent, type FormEvent, type ReactNode, useRef, useState } from "react";
import { useParams } from "react-router";

import { clientReaders } from "@/components/layout/navigation";
import { DetailHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientPagePath } from "@/features/fleet/clientPath";
import { useGetClientQuery } from "@/features/fleet/fleetApi";
import { initialsOf } from "@/features/fleet/hub/hubData";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type AssetSpec, BrandClashes, BrandFields, PictureRow, ProblemCount } from "./BrandForm";
import { useBrandDraft } from "./brandDraft";
import { focusFirstProblem } from "./brandFields";
import { BrandPreview } from "./BrandPreview";
import { brandRefusal, useBrandProblem } from "./brandProblems";
import {
  type BrandEditDetail, type BrandEditSummary, WORKING, brandEditAssetUrl, useCancelBrandEditMutation, useConfirmBrandEditMutation,
  useGetBrandEditQuery, useGetBrandEditsQuery, useKeepBrandEditAssetMutation, usePreviewBrandEditMutation,
  useReplaceBrandEditAssetMutation, useSaveBrandEditMutation, useStartBrandEditMutation,
} from "./brandEditApi";
import type { BrandField } from "./onboardingApi";
import { Note } from "./setupParts";

const POLL_MS = 4000;

/** Why the server refused, as one sentence of the panel's language. */
function useFailureText(): (error: unknown) => string {
  const tx = useBoardText();
  const { language } = useT();
  return (error) => brandRefusal(error, tx, language);
}

const CARD = "flex min-w-0 flex-col gap-4 rounded-xl border border-line p-[22px] max-[640px]:p-4";

/** The picture of a role as the client has it now, and its replacement if one was uploaded. */
function PictureTile({ edit, spec, problem }: { edit: BrandEditDetail; spec: AssetSpec; problem?: string }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const failureText = useFailureText();
  const input = useRef<HTMLInputElement>(null);
  const [replace, replacing] = useReplaceBrandEditAssetMutation();
  const [keep, keeping] = useKeepBrandEditAssetMutation();
  const [refusal, setRefusal] = useState<string | null>(null);
  const [bust, setBust] = useState(0);
  const asset = edit.assets[spec.role];
  const shown = asset.after.present ? "after" : asset.before.present ? "before" : null;

  async function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setRefusal(null);
    const result = await replace({ id: edit.id, role: spec.role, file, version: edit.version });
    if ("error" in result && result.error) setRefusal(failureText(result.error));
    else setBust((current) => current + 1);
  }

  async function undo() {
    setRefusal(null);
    const result = await keep({ id: edit.id, role: spec.role, version: edit.version });
    if ("error" in result && result.error) setRefusal(failureText(result.error));
  }

  const label = tx(spec.label);
  return (
    <PictureRow spec={{ ...spec, required: true } as AssetSpec} note={tx(asset.after.present ? "Replaced. It goes out with this change." : "The client's current file.")} problem={refusal ?? problem}
      picture={shown ? <img src={brandEditAssetUrl(edit.id, spec.role, shown, bust)} alt={fill(shown === "after" ? "{name}: the replacement" : "{name}: the current one", { name: label })} className="max-h-full max-w-full object-contain" /> : tx("Not shown here")}>
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-label={fill("{name} file", { name: label })} accept=".png,.jpg,.jpeg,.webp,.ico,.svg" onChange={(event) => void pick(event)} />
      <Button type="button" variant="secondary" disabled={replacing.isLoading} onClick={() => input.current?.click()}><ImageUp aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Replace")}</Button>
      {asset.after.present && <Button type="button" variant="ghost" disabled={keeping.isLoading} onClick={() => void undo()}>{tx("Keep the current one")}</Button>}
    </PictureRow>
  );
}

function logoOf(edit: BrandEditDetail, side: "before" | "after"): string | null {
  const logo = edit.assets.logo;
  if (side === "after" && logo.after.present) return brandEditAssetUrl(edit.id, "logo", "after");
  return logo.before.present ? brandEditAssetUrl(edit.id, "logo", "before") : null;
}

/** The Brand form, prefilled with the client's current brand. "Review the change" saves and shows the before/after. */
function EditForm({ edit }: { edit: BrandEditDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const failureText = useFailureText();
  const form = useBrandDraft(edit);
  const { values, dirty } = form;
  const [save, saving] = useSaveBrandEditMutation();
  const [review, reviewing] = usePreviewBrandEditMutation();
  const [cancel, cancelling] = useCancelBrandEditMutation();
  const [failure, setFailure] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const problems: Record<string, string[] | undefined> = {};
  for (const [name, list] of Object.entries(edit.problems)) {
    if (!(name in values) || values[name as BrandField] === edit.brand[name as BrandField]) problems[name] = list;
  }
  const busy = saving.isLoading || reviewing.isLoading || cancelling.isLoading;
  const set = (name: BrandField) => (value: string) => { setNotice(null); form.set(name, value); };

  async function persist(): Promise<number | null> {
    setFailure(null);
    const result = await save({ id: edit.id, version: Math.max(edit.version, form.version), values: form.changes });
    if ("error" in result && result.error) {
      setFailure(failureText(result.error));
      return null;
    }
    form.saved(result.data, values);
    return result.data.version;
  }

  async function onSave(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (await persist() !== null) setNotice(tx("Saved. You can leave and come back later."));
  }

  async function onReview() {
    if (busy) return;
    const version = dirty ? await persist() : edit.version;
    if (version === null) return;
    const result = await review({ id: edit.id, version });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(error.code === "brand_has_problems" ? tx("Some fields need a look first. They are marked below.") : failureText(error));
      if (error.code === "brand_has_problems") focusFirstProblem(formRef.current, (error as { problems?: Record<string, unknown> }).problems ?? edit.problems);
    }
  }

  async function onCancel() {
    if (busy) return;
    const result = await cancel({ id: edit.id, version: edit.version });
    if ("error" in result && result.error) setFailure(failureText(result.error));
  }

  const changed = (Object.keys(values) as BrandField[]).filter((name) => values[name] !== edit.before[name]).length + edit.replaced.length;

  return (
    <form ref={formRef} onSubmit={(event) => void onSave(event)} aria-label={tx("Brand")} className="grid min-w-0 gap-5 min-[1100px]:grid-cols-[minmax(0,1fr)_300px]">
      <div className="flex min-w-0 flex-col gap-5">
        <p className="m-0 rounded-xl bg-soft p-4 text-[13.5px] leading-[1.65] text-t2">
          {fill("This is {name}'s brand as it is on the platform now. Change what you need, then review the change. The client's short name and the address its apps call stay as they are.", { name: edit.client.name })}
        </p>
        <BrandFields values={values} problems={problems} onChange={set} assetTile={(spec, problem) => <PictureTile edit={edit} spec={spec} problem={problem} />} />
        <div className="sticky bottom-0 z-10 flex flex-col gap-2 border-t border-line bg-surface py-3.5">
          <FormError message={failure} />
          <BrandClashes clashes={form.clashes} />
          {!failure && <ProblemCount count={Object.keys(edit.problems).length} onShow={() => focusFirstProblem(formRef.current, edit.problems)} />}
          {notice && !failure && <p role="status" className="m-0 text-[13px] text-ok-text">{notice}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" disabled={busy || changed === 0} onClick={() => void onReview()}>{tx("Review the change")}</Button>
            <Button type="submit" variant="secondary" disabled={busy || !dirty}>{tx("Save and come back later")}</Button>
            <Button type="button" variant="ghost" disabled={busy} onClick={() => void onCancel()}>{tx("Stop editing")}</Button>
            <span className="text-[12.5px] text-t3">
              {changed === 0 ? tx("Nothing changed yet.") : changed === 1 ? tx("1 change.") : fill("{n} changes.", { n: changed })}
              {dirty ? ` ${tx("Not saved yet.")}` : ""}
            </span>
          </div>
        </div>
      </div>
      <aside className="min-w-0 min-[1100px]:sticky min-[1100px]:top-4 min-[1100px]:self-start">
        <BrandPreview heading="After this change" primary={values.color_primary} accent={values.color_accent} namePrimary={values.name_primary} nameAccent={values.name_accent}
          fontDisplay={values.font_display} surfaces={edit.preview} logoUrl={logoOf(edit, "after")} />
      </aside>
    </form>
  );
}

const CHANGE_WORDS = { added: "New file", changed: "Changed", removed: "Removed" } as const;

/** The before and after, side by side, the fields that change, and the one action: confirm (with step-up). */
function Review({ edit }: { edit: BrandEditDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const failureText = useFailureText();
  const words = useBrandProblem();
  const [confirm, confirming] = useConfirmBrandEditMutation();
  const [save, saving] = useSaveBrandEditMutation();
  const [failure, setFailure] = useState<string | null>(null);
  const busy = confirming.isLoading || saving.isLoading;

  async function onConfirm() {
    if (busy) return;
    setFailure(null);
    const result = await confirm({ id: edit.id, version: edit.version });
    if ("error" in result && result.error) setFailure(failureText(result.error));
  }

  async function onBack() {
    if (busy) return;
    // saving the same values opens the form again (a new version: the preview no longer counts)
    const result = await save({ id: edit.id, version: edit.version, values: {} });
    if ("error" in result && result.error) setFailure(failureText(result.error));
  }

  const side = (which: "before" | "after", heading: string) => {
    const v = which === "before" ? edit.before : edit.brand;
    return (
      <BrandPreview heading={heading} primary={v.color_primary} accent={v.color_accent} namePrimary={v.name_primary} nameAccent={v.name_accent}
        fontDisplay={v.font_display} surfaces={edit.preview} logoUrl={logoOf(edit, which)} />
    );
  };

  const refusal = failure ?? (edit.refusal ? words(edit.refusal.message) : null);
  const rows = [
    ...edit.diff.map((row) => ({ key: row.field, name: tx(row.label), before: row.before || tx("(empty)"), after: row.after || tx("(empty)") })),
    ...edit.replaced.map((role) => ({ key: role, name: tx(edit.labels[role] ?? role), before: tx("The current picture"), after: tx("A new picture") })),
  ];
  return (
    <div className="flex min-w-0 flex-col gap-5">
      <div className="grid gap-5 min-[820px]:grid-cols-2">
        {side("before", "Now")}
        {side("after", "After this change")}
      </div>
      <section aria-labelledby="diff-title" className={CARD}>
        <h2 id="diff-title" className="m-0 text-[16px] font-semibold text-t1">{tx("What changes")}</h2>
        <div className="overflow-x-auto">
          <table className="border-collapse text-[13px]" style={{ width: "100%", minWidth: 520 }}>
            <thead>
              <tr className="border-b border-line">{["Field", "Now", "After"].map((name) => <th key={name} scope="col" className="pb-2.5 pe-4 text-start text-[12.5px] font-medium text-t3">{tx(name)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key} className="border-b border-line last:border-b-0">
                  <th scope="row" className="w-[28%] py-2.5 pe-4 text-start align-top font-medium text-t1">{row.name}</th>
                  <td className="py-2.5 pe-4 text-start align-top text-t3 [overflow-wrap:anywhere]"><span dir="auto">{row.before}</span></td>
                  <td className="py-2.5 text-start align-top text-t1 [overflow-wrap:anywhere]"><span dir="auto">{row.after}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <details className="text-[13px]">
          <summary className="cursor-pointer text-t2">{fill("Files on the platform ({n})", { n: edit.files.length })}</summary>
          <ul className="m-0 mt-2.5 flex list-none flex-col gap-1.5 p-0">
            {edit.files.map((file) => <li key={file.path} className="flex flex-wrap items-baseline gap-x-2"><span className="text-t3">{tx(CHANGE_WORDS[file.change])}</span><code dir="ltr" className="break-all font-mono text-[12.5px] text-t1">{file.path}</code></li>)}
          </ul>
        </details>
      </section>
      <div className={CARD}>
        <p className="m-0 text-[13.5px] leading-[1.65] text-t2">
          {tx("When you confirm, the panel sends this change to the platform. The platform checks it, and the panel merges it on its own once every check passes. You will be asked for a code from your authenticator app.")}
        </p>
        {!edit.switch.enabled && <p className="m-0 text-[13px] text-t3">{tx(edit.switch.reason)}</p>}
        <FormError message={refusal} />
        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={busy || !edit.switch.enabled || Boolean(edit.refusal)} onClick={() => void onConfirm()}>{tx("Confirm and send")}</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={() => void onBack()}>{tx("Back to editing")}</Button>
        </div>
      </div>
    </div>
  );
}

function Step({ done, current, children }: { done: boolean; current: boolean; children: ReactNode }) {
  return (
    <li className="flex items-start gap-3">
      <span aria-hidden="true" className={cn("mt-px flex size-5 flex-none items-center justify-center rounded-full", done ? "bg-primary text-primary-foreground" : current ? "text-primary" : "border-[1.5px] border-line-panel")}>
        {done ? <Check strokeWidth={2.6} className="size-3" /> : current && <Loader2 className="size-4 animate-spin motion-reduce:animate-none" />}
      </span>
      <span className={current ? "font-medium text-t1" : done ? "text-t1" : "text-t3"}>{children}</span>
    </li>
  );
}

function PrLink({ edit }: { edit: BrandEditSummary }) {
  const fill = useFilledBoardText();
  if (!edit.pr) return null;
  return (
    <a href={edit.pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-primary-text hover:underline">
      {fill("Pull request #{n}", { n: edit.pr.number })}<ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:-scale-x-100" />
    </a>
  );
}

/** After the confirm: where the change is, until it is merged or a person must look. */
function Progress({ edit }: { edit: BrandEditDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const sent = ["waiting", "merged"].includes(edit.state) || Boolean(edit.pr);
  return (
    <div className={CARD} role="status" aria-live="polite">
      <h2 className="m-0 text-[16px] font-semibold text-t1">{tx(edit.state === "waiting" ? "Waiting for the platform's checks" : "Sending the change to the platform")}</h2>
      <ol className="m-0 flex list-none flex-col gap-3 p-0 text-[13.5px] leading-[1.6]">
        <Step done current={false}>{edit.confirmed_by ? fill("Confirmed by {name}", { name: edit.confirmed_by }) : tx("Confirmed · brand")}</Step>
        <Step done={sent} current={!sent}><span className="flex flex-wrap items-center gap-x-2">{tx("Sent to the platform")}<PrLink edit={edit} /></span></Step>
        <Step done={false} current={edit.state === "waiting"}>{tx("The platform checks it: only this client's folder, exactly as generated, every check green")}</Step>
        <Step done={false} current={false}>{tx("Merged by the panel")}</Step>
      </ol>
      <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{tx("You can leave this page. The panel merges the change on its own when the checks pass, or tells you here if a person must look.")}</p>
    </div>
  );
}

function Outcome({ edit }: { edit: BrandEditSummary }) {
  const tx = useBoardText();
  const words = useBrandProblem();
  if (edit.state === "merged") {
    return <Note tone="ok" role="status" title={tx("Merged into the platform.")}><p className="m-0">{tx("The new brand reaches the client's pages with the next deploy.")}</p><PrLink edit={edit} /></Note>;
  }
  if (edit.state === "needs_person") {
    return <Note tone="warn" role="status" title={tx("Waiting for a person")}><p className="m-0">{words(edit.reason)}</p><PrLink edit={edit} /></Note>;
  }
  if (edit.state === "refused") return <Note tone="bad" role="status" title={tx("Refused")}><p className="m-0">{words(edit.reason)}</p></Note>;
  return null;
}

function OpenEdit({ id }: { id: string }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [poll, setPoll] = useState(true);
  const query = useGetBrandEditQuery(id, { pollingInterval: poll ? POLL_MS : 0 });
  const edit = query.data;
  const working = edit ? WORKING.includes(edit.state) : true;
  if (poll !== working) setPoll(working);
  if (query.isError) return <QueryError title={tx("Could not load this brand edit")} error={query.error} retry={query.refetch} />;
  if (!edit) return <div className="flex flex-col gap-5" aria-busy="true"><Skeleton className="h-40 w-full rounded-xl" /><Skeleton className="h-64 w-full rounded-xl" /></div>;
  if (edit.state === "reading") {
    return (
      <div role="status" className="flex items-center gap-3 rounded-xl border border-line p-[22px] text-[13.5px] text-t2">
        <Loader2 aria-hidden="true" className="size-4 flex-none animate-spin text-primary motion-reduce:animate-none" />
        <span>{fill("Reading {name}'s current brand from the platform. This takes a few seconds.", { name: edit.client.name })}</span>
      </div>
    );
  }
  if (edit.state === "draft") return edit.previewed ? <Review key={`r${edit.version}`} edit={edit} /> : <EditForm key={`f${edit.id}`} edit={edit} />;
  if (["queued", "pushing", "waiting"].includes(edit.state)) return <Progress edit={edit} />;
  return null;
}

/**
 * A client's brand (W-2): edit an EXISTING client's name, colours, fonts, logo and contact details from its current
 * brand on the platform. One clear action per state: Edit brand, Review the change, Confirm and send. The panel merges
 * the change itself once the platform's guard and checks pass; otherwise the page says a person must look, and why.
 */
export function BrandEditPage() {
  const { clientId = "" } = useParams();
  const tx = useBoardText();
  const failureText = useFailureText();
  const me = useMe();
  // the client's name, when the reader may see the client (the edit names it too)
  const client = useGetClientQuery(clientId, { skip: !clientReaders.some((key) => hasPermission(me, key)) });
  const list = useGetBrandEditsQuery(clientId);
  const [start, starting] = useStartBrandEditMutation();
  const [failure, setFailure] = useState<string | null>(null);
  const latest = list.data?.results[0];
  const open = latest && (latest.state === "draft" || WORKING.includes(latest.state)) ? latest : null;
  const name = client.data?.name ?? latest?.client.name;
  const enabled = list.data?.switch.enabled ?? false;

  async function onStart() {
    if (starting.isLoading) return;
    setFailure(null);
    const result = await start({ client: clientId });
    if ("error" in result && result.error) setFailure(failureText(result.error));
  }

  return (
    <section className="container min-w-0">
      <DetailHeader
        crumbs={[{ label: tx("Clients"), to: "/clients" }, { label: name ?? "…", to: clientPagePath(clientId) }, { label: tx("Brand") }]}
        avatar={name ? initialsOf(name) : ""}
        title={name ? <span dir="auto">{name}</span> : list.isError ? tx("Brand") : <Skeleton aria-hidden className="h-7 w-56" />}
        meta={<StatusBadge>{tx("Brand")}</StatusBadge>}
      />
      <div className="mt-6 flex min-w-0 flex-col gap-5">
        {list.isError ? (
          <QueryError title={tx("Could not load this client's brand edits")} error={list.error} retry={list.refetch} />
        ) : !list.data ? (
          <Skeleton className="h-40 w-full rounded-xl" />
        ) : open ? (
          <OpenEdit id={open.id} />
        ) : (
          <>
            {latest && <Outcome edit={latest} />}
            <div className={CARD}>
              <div className="flex flex-col gap-1">
                <h2 className="m-0 text-[16px] font-semibold text-t1">{tx("Edit the brand")}</h2>
                <p className="m-0 text-[13.5px] leading-[1.65] text-t2">{tx("The form opens with the client's brand as it is on the platform now. You see the before and after before anything is sent.")}</p>
              </div>
              {!enabled && <p className="m-0 text-[13px] text-t3">{tx(list.data.switch.reason)}</p>}
              <FormError message={failure} />
              <div><Button type="button" disabled={!enabled || starting.isLoading} onClick={() => void onStart()}>{tx(latest && latest.state !== "cancelled" ? "Start a new edit" : "Edit brand")}</Button></div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** The client's sheet: a line about a brand edit in progress or waiting for a person, for holders of clients.brand.edit. */
export function BrandEditNote({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const problem = useBrandProblem();
  const list = useGetBrandEditsQuery(clientId);
  const latest = list.data?.results[0];
  const text = latest && NOTE_WORDS[latest.state];
  if (!latest || !text) return null;
  const waits = latest.state === "needs_person";
  return (
    <p role="note" className={cn("m-0 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] text-t1", waits ? "bg-warn-tint" : "bg-soft")}>
      {tx(text)}{waits && ` ${problem(latest.reason)}`}
    </p>
  );
}

const NOTE_WORDS: Partial<Record<BrandEditSummary["state"], string>> = {
  reading: "Brand edit: reading the current brand.",
  draft: "Brand edit in progress (not sent yet).",
  queued: "Brand edit: being sent to the platform.",
  pushing: "Brand edit: being sent to the platform.",
  waiting: "Brand edit: waiting for the platform's checks.",
  needs_person: "Brand edit: waiting for a person.",
};
