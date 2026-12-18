import { AlertTriangle, ArrowLeft, Check, CircleDot, ExternalLink, ImageUp, Loader2, Undo2, XCircle } from "lucide-react";
import { type ChangeEvent, type FormEvent, type ReactNode, useRef, useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { clientReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { clientPagePath } from "@/features/fleet/clientPath";
import { useGetClientQuery } from "@/features/fleet/fleetApi";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { type AssetSpec, type BrandValues, BrandFields, ProblemCount } from "./BrandForm";
import { focusFirstProblem } from "./brandFields";
import { BrandPreview } from "./BrandPreview";
import {
  type BrandEditDetail, type BrandEditSummary, WORKING, brandEditAssetUrl, useCancelBrandEditMutation, useConfirmBrandEditMutation,
  useGetBrandEditQuery, useGetBrandEditsQuery, useKeepBrandEditAssetMutation, usePreviewBrandEditMutation,
  useReplaceBrandEditAssetMutation, useSaveBrandEditMutation, useStartBrandEditMutation,
} from "./brandEditApi";
import type { BrandField } from "./onboardingApi";

const POLL_MS = 4000;

function failureText(error: unknown): string {
  const apiError = error as ApiError;
  if (apiError?.code === "stale_version") return "Someone else changed this edit meanwhile. Reload the page to see their changes.";
  return describeApiError(apiError);
}

/** The picture of a role as the client has it now, and its replacement if one was uploaded. */
function PictureTile({ edit, spec, problem }: { edit: BrandEditDetail; spec: AssetSpec; problem?: string }) {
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

  return (
    <div className="flex w-full flex-col gap-3 rounded-lg border p-4">
      <div>
        <p className="text-sm font-medium">{spec.label}</p>
        <p className="text-sm text-muted-foreground">{asset.after.present ? "Replaced. It goes out with this change." : "The client's current file."}</p>
      </div>
      <div className="flex h-24 items-center justify-center rounded-md border border-dashed bg-gray-50">
        {shown
          ? <img src={brandEditAssetUrl(edit.id, spec.role, shown, bust)} alt={`${spec.label}: ${shown === "after" ? "the replacement" : "the current one"}`} className="max-h-20 max-w-full object-contain" />
          : <span className="text-sm text-muted-foreground">Not shown here</span>}
      </div>
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-label={`${spec.label} file`} accept=".png,.jpg,.jpeg,.webp,.ico,.svg" onChange={(event) => void pick(event)} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={replacing.isLoading} className="space-x-2" onClick={() => input.current?.click()}>
          <ImageUp className="h-4 w-4" aria-hidden="true" /><span>Replace</span>
        </Button>
        {asset.after.present && (
          <Button type="button" variant="ghost" disabled={keeping.isLoading} className="space-x-2" onClick={() => void undo()}>
            <Undo2 className="h-4 w-4" aria-hidden="true" /><span>Keep the current one</span>
          </Button>
        )}
      </div>
      <FormError message={refusal ?? problem} />
    </div>
  );
}

function logoOf(edit: BrandEditDetail, side: "before" | "after"): string | null {
  const logo = edit.assets.logo;
  if (side === "after" && logo.after.present) return brandEditAssetUrl(edit.id, "logo", "after");
  return logo.before.present ? brandEditAssetUrl(edit.id, "logo", "before") : null;
}

/** The Brand form, prefilled with the client's current brand. "Review the change" saves and shows the before/after. */
function EditForm({ edit }: { edit: BrandEditDetail }) {
  const [values, setValues] = useState<BrandValues>(edit.brand);
  const [save, saving] = useSaveBrandEditMutation();
  const [review, reviewing] = usePreviewBrandEditMutation();
  const [cancel, cancelling] = useCancelBrandEditMutation();
  const [failure, setFailure] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const dirty = (Object.keys(values) as BrandField[]).some((name) => values[name] !== edit.brand[name]);
  const problems: Record<string, string[] | undefined> = {};
  for (const [name, list] of Object.entries(edit.problems)) {
    if (!(name in values) || values[name as BrandField] === edit.brand[name as BrandField]) problems[name] = list;
  }
  const busy = saving.isLoading || reviewing.isLoading || cancelling.isLoading;
  const set = (name: BrandField) => (value: string) => { setNotice(null); setValues((current) => ({ ...current, [name]: value })); };

  async function persist(): Promise<number | null> {
    setFailure(null);
    const result = await save({ id: edit.id, version: edit.version, values });
    if ("error" in result && result.error) {
      setFailure(failureText(result.error));
      return null;
    }
    return result.data.version;
  }

  async function onSave(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (await persist() !== null) setNotice("Saved. You can leave and come back later.");
  }

  async function onReview() {
    if (busy) return;
    const version = dirty ? await persist() : edit.version;
    if (version === null) return;
    const result = await review({ id: edit.id, version });
    if ("error" in result && result.error) {
      const error = result.error as ApiError;
      setFailure(error.code === "brand_has_problems" ? "Some fields need a look first. They are marked below." : failureText(error));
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
    <form ref={formRef} onSubmit={(event) => void onSave(event)} aria-label="Brand" className="grid gap-6 lg:grid-cols-3">
      <div className="min-w-0 space-y-6 lg:col-span-2">
        <p className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm">
          This is {edit.client.name}'s brand as it is on the platform now. Change what you need, then review the change.
          The client's short name and the address its apps call stay as they are.
        </p>
        <BrandFields values={values} problems={problems} onChange={set} assetTile={(spec, problem) => <PictureTile edit={edit} spec={spec} problem={problem} />} />
        <div className="sticky bottom-0 z-10 -mx-1 space-y-2 border-t bg-white/95 px-1 py-4 backdrop-blur">
          {failure && <FormError message={failure} />}
          {!failure && <ProblemCount count={Object.keys(edit.problems).length} onShow={() => focusFirstProblem(formRef.current, edit.problems)} />}
          {notice && !failure && <p role="status" className="text-sm text-green-700">{notice}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" disabled={busy || changed === 0} onClick={() => void onReview()}>Review the change</Button>
            <Button type="submit" variant="outline" disabled={busy || !dirty}>Save and come back later</Button>
            <Button type="button" variant="ghost" disabled={busy} onClick={() => void onCancel()}>Stop editing</Button>
            <span className="text-sm text-muted-foreground">
              {changed === 0 ? "Nothing changed yet." : changed === 1 ? "1 change." : `${changed} changes.`}
              {dirty ? " Not saved yet." : ""}
            </span>
          </div>
        </div>
      </div>
      <aside className="min-w-0 lg:sticky lg:top-4 lg:self-start">
        <BrandPreview heading="After this change" primary={values.color_primary} accent={values.color_accent} namePrimary={values.name_primary} nameAccent={values.name_accent}
          fontDisplay={values.font_display} surfaces={edit.preview} logoUrl={logoOf(edit, "after")} />
      </aside>
    </form>
  );
}

const CHANGE_WORDS = { added: "New file", changed: "Changed", removed: "Removed" } as const;

/** The before and after, side by side, the fields that change, and the one action: confirm (with step-up). */
function Review({ edit }: { edit: BrandEditDetail }) {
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

  return (
    <div className="space-y-6">
      <div className="grid gap-4 md:grid-cols-2">
        {side("before", "Now")}
        {side("after", "After this change")}
      </div>
      <section aria-labelledby="diff-title" className="rounded-lg border bg-white p-5">
        <h3 id="diff-title" className="text-lg font-semibold">What changes</h3>
        <table className="mt-3 w-full text-sm">
          <thead className="text-left text-muted-foreground">
            <tr><th className="py-2 pe-4 font-medium">Field</th><th className="py-2 pe-4 font-medium">Now</th><th className="py-2 font-medium">After</th></tr>
          </thead>
          <tbody className="divide-y">
            {edit.diff.map((row) => (
              <tr key={row.field}>
                <th scope="row" className="py-2 pe-4 text-left font-medium">{row.label}</th>
                <td className="py-2 pe-4 break-all text-muted-foreground line-through decoration-gray-400">{row.before || "(empty)"}</td>
                <td className="py-2 break-all">{row.after || "(empty)"}</td>
              </tr>
            ))}
            {edit.replaced.map((role) => (
              <tr key={role}>
                <th scope="row" className="py-2 pe-4 text-left font-medium">{edit.labels[role] ?? role}</th>
                <td className="py-2 pe-4 text-muted-foreground">The current picture</td>
                <td className="py-2">A new picture</td>
              </tr>
            ))}
          </tbody>
        </table>
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer text-muted-foreground">Files on the platform ({edit.files.length})</summary>
          <ul className="mt-2 space-y-1">
            {edit.files.map((file) => <li key={file.path}><span className="text-muted-foreground">{CHANGE_WORDS[file.change]}:</span> <code dir="ltr">{file.path}</code></li>)}
          </ul>
        </details>
      </section>
      <div className="space-y-3 rounded-lg border bg-white p-5">
        <p className="text-sm">
          When you confirm, the panel sends this change to the platform. The platform checks it, and the panel merges it on its
          own once every check passes. You will be asked for a code from your authenticator app.
        </p>
        {!edit.switch.enabled && <p className="text-sm text-muted-foreground">{edit.switch.reason}</p>}
        <FormError message={failure ?? edit.refusal?.message} />
        <div className="flex flex-wrap gap-3">
          <Button type="button" disabled={busy || !edit.switch.enabled || Boolean(edit.refusal)} onClick={() => void onConfirm()}>Confirm and send</Button>
          <Button type="button" variant="outline" disabled={busy} onClick={() => void onBack()}>Back to editing</Button>
        </div>
      </div>
    </div>
  );
}

function Step({ done, current, children }: { done: boolean; current: boolean; children: ReactNode }) {
  return (
    <li className="flex items-start gap-3">
      {done ? <Check className="mt-0.5 h-4 w-4 text-green-600" aria-hidden="true" />
        : current ? <Loader2 className="mt-0.5 h-4 w-4 animate-spin text-primary-text" aria-hidden="true" />
          : <CircleDot className="mt-0.5 h-4 w-4 text-muted-foreground" aria-hidden="true" />}
      <span className={current ? "font-medium" : done ? "" : "text-muted-foreground"}>{children}</span>
    </li>
  );
}

function PrLink({ edit }: { edit: BrandEditSummary }) {
  if (!edit.pr) return null;
  return (
    <a href={edit.pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-primary-text hover:underline">
      Pull request #{edit.pr.number}<ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
    </a>
  );
}

/** After the confirm: where the change is, until it is merged or a person must look. */
function Progress({ edit }: { edit: BrandEditDetail }) {
  const sent = ["waiting", "merged"].includes(edit.state) || Boolean(edit.pr);
  return (
    <div className="space-y-4 rounded-lg border bg-white p-5" role="status" aria-live="polite">
      <h3 className="text-lg font-semibold">{edit.state === "waiting" ? "Waiting for the platform's checks" : "Sending the change to the platform"}</h3>
      <ol className="space-y-3 text-sm">
        <Step done current={false}>Confirmed{edit.confirmed_by ? ` by ${edit.confirmed_by}` : ""}</Step>
        <Step done={sent} current={!sent}>Sent to the platform {edit.pr && <>(<PrLink edit={edit} />)</>}</Step>
        <Step done={false} current={edit.state === "waiting"}>The platform checks it: only this client's folder, exactly as generated, every check green</Step>
        <Step done={false} current={false}>Merged by the panel</Step>
      </ol>
      <p className="text-sm text-muted-foreground">You can leave this page. The panel merges the change on its own when the checks pass, or tells you here if a person must look.</p>
    </div>
  );
}

function Outcome({ edit, children }: { edit: BrandEditSummary; children?: ReactNode }) {
  if (edit.state === "merged") {
    return (
      <div role="status" className="flex items-start gap-3 rounded-lg border border-green-200 bg-green-50 p-4 text-sm">
        <Check className="mt-0.5 h-5 w-5 shrink-0 text-green-600" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-medium">Merged into the platform.</p>
          <p>The new brand reaches the client's pages with the next deploy. <PrLink edit={edit} /></p>
          {children}
        </div>
      </div>
    );
  }
  if (edit.state === "needs_person") {
    return (
      <div role="status" className="flex items-start gap-3 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-medium">Waiting for a person</p>
          <p>{edit.reason}</p>
          <p><PrLink edit={edit} /></p>
          {children}
        </div>
      </div>
    );
  }
  if (edit.state === "refused") {
    return (
      <div role="status" className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm">
        <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-medium">Refused</p>
          <p>{edit.reason}</p>
          {children}
        </div>
      </div>
    );
  }
  return null;
}

function OpenEdit({ id }: { id: string }) {
  const [poll, setPoll] = useState(true);
  const query = useGetBrandEditQuery(id, { pollingInterval: poll ? POLL_MS : 0 });
  const edit = query.data;
  const working = edit ? WORKING.includes(edit.state) : true;
  if (poll !== working) setPoll(working);
  if (query.isError) return <QueryError title="Could not load this brand edit" error={query.error} retry={query.refetch} />;
  if (!edit) return <div className="space-y-4" aria-busy="true"><Skeleton className="h-40 w-full" /><Skeleton className="h-64 w-full" /></div>;
  if (edit.state === "reading") {
    return (
      <div role="status" className="flex items-center gap-3 rounded-lg border bg-white p-5 text-sm">
        <Loader2 className="h-5 w-5 animate-spin text-primary-text" aria-hidden="true" />
        Reading {edit.client.name}'s current brand from the platform. This takes a few seconds.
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

  const startButton = (label: string) => (
    <div className="space-y-2">
      <Button type="button" disabled={!enabled || starting.isLoading} onClick={() => void onStart()}>{label}</Button>
      {!enabled && list.data && <p className="text-sm text-muted-foreground">{list.data.switch.reason}</p>}
      <FormError message={failure} />
    </div>
  );

  return (
    <section className="container min-w-0">
      <PageHeader title={name ? `${name}: brand` : "Client brand"}
        subtitle="Change the client's name, colours, fonts, logo and contact details. The platform checks every change before it goes live." />
      <div className="mt-4">
        <Button asChild variant="ghost" className="space-x-2"><Link to={clientPagePath(clientId)}><ArrowLeft className="h-4 w-4" aria-hidden="true" /><span>Back to the client</span></Link></Button>
      </div>
      <div className="mt-4 space-y-6">
        {list.isError ? (
          <QueryError title="Could not load this client's brand edits" error={list.error} retry={list.refetch} />
        ) : !list.data ? (
          <Skeleton className="h-40 w-full" />
        ) : open ? (
          <OpenEdit id={open.id} />
        ) : (
          <>
            {latest && <Outcome edit={latest} />}
            <div className="space-y-3 rounded-lg border bg-white p-5">
              <h3 className="text-lg font-semibold">Edit the brand</h3>
              <p className="text-sm text-muted-foreground">
                The form opens with the client's brand as it is on the platform now. You see the before and after before anything is sent.
              </p>
              {startButton(latest && latest.state !== "cancelled" ? "Start a new edit" : "Edit brand")}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** The client's sheet: a line about a brand edit in progress or waiting for a person, for holders of clients.brand.edit. */
export function BrandEditNote({ clientId }: { clientId: string }) {
  const list = useGetBrandEditsQuery(clientId);
  const latest = list.data?.results[0];
  if (!latest) return null;
  const words: Partial<Record<BrandEditSummary["state"], string>> = {
    reading: "Brand edit: reading the current brand.",
    draft: "Brand edit in progress (not sent yet).",
    queued: "Brand edit: being sent to the platform.",
    pushing: "Brand edit: being sent to the platform.",
    waiting: "Brand edit: waiting for the platform's checks.",
    needs_person: `Brand edit: waiting for a person. ${latest.reason}`,
  };
  const text = words[latest.state];
  if (!text) return null;
  return (
    <p role="note" className={`rounded-md border p-3 text-sm ${latest.state === "needs_person" ? "border-amber-300 bg-amber-50" : "border-blue-200 bg-blue-50"}`}>
      {text}
    </p>
  );
}

