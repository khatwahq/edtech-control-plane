import { Info, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { firstDeployPath } from "@/features/fleet/prepareApi";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Deployment, useApproveDeploymentMutation, useConfirmDeploymentMutation } from "./deploymentsApi";
import { liveErrorText, timeLeft } from "./logic";

/** Said wherever a live site is about to change. */
export function LiveSiteNote({ children }: { children: ReactNode }) {
  const tx = useBoardText();
  return (
    <div role="note" className="flex items-start gap-2 rounded-lg bg-warn-tint p-3 text-sm text-t1">
      <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warn-text" />
      <p><span className="font-semibold">{tx("This is a live site.")}</span> {children}</p>
    </div>
  );
}

/** An approval that stopped counting (somebody became eligible, the approver signed out): not a fault, ask again. */
export function AskAgain({ row, text }: { row: Deployment; text: string }) {
  const tx = useFilledBoardText();
  return (
    <div role="status" className="flex items-start gap-2 rounded-lg bg-soft p-3 text-sm text-t1">
      <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-t2" />
      <p>{tx(text)} <Link className="text-primary-text hover:underline" to={firstDeployPath(row.client)}>{tx("Open {client}'s deployments", { client: row.client_name })}</Link></p>
    </div>
  );
}

function Choice({ checked, onChoose, title, text }: { checked: boolean; onChoose: () => void; title: string; text: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-line px-3 py-2.5">
      <input type="radio" name="live-approval" checked={checked} onChange={onChoose} aria-label={title} className="mt-1 accent-primary" />
      <span className="grid gap-0.5 text-sm">
        <span className="font-medium text-t1">{title}</span>
        <span className="text-t3">{text}</span>
      </span>
    </label>
  );
}

/**
 * The requester's confirmation for a live client (rule 11; backend deployments.services._choose_rule). The API does not
 * say beforehand whether somebody else could approve: it answers when the confirmation is sent. So an Owner chooses to
 * wait (the default) or to go alone with a written reason; if nobody else can approve, the API asks for the reason
 * before any code is spent, and only that way is left. Anybody else can only wait.
 */
export function LiveConfirmForm({ row, now, countdown }: { row: Deployment; now: Date; countdown: ReactNode }) {
  const tx = useFilledBoardText();
  const owner = isOwner(useMe());
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [alone, setAlone] = useState(false);
  const [nobody, setNobody] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [confirm, confirming] = useConfirmDeploymentMutation();
  const expired = !timeLeft(row.confirm_until, now);
  const ready = typed.trim() === row.client_slug && !expired && (!alone || Boolean(reason.trim()));
  const wrongReason = alone ? fieldErrors(error).reason?.join(" ") : undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || confirming.isLoading) return;
    setError(null);
    const result = await confirm({ id: row.id, confirm: typed.trim(), ...(alone && { reason: reason.trim() }) });
    if (!result.error) {
      toast.success(tx(result.data.approval_rule === "second_person"
        ? "Confirmed. Another person must approve it before you can start the run."
        : "Confirmed. Start the run when you are ready."));
    } else if (owner && !alone && fieldErrors(result.error).reason) {
      setNobody(true);
      setAlone(true);
    } else setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid max-w-lg gap-4">
      {countdown}
      {!owner ? (
        <p className="text-sm text-t1">{tx("Another person must approve it after you confirm. Only an Owner may deploy to a live client alone.")}</p>
      ) : nobody ? (
        <p role="status" className="text-sm text-t1">{tx("Nobody else can approve this now, so it can only go without a second person. Write why.")}</p>
      ) : (
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium">{tx("Who approves it?")}</legend>
          <Choice checked={!alone} onChoose={() => { setAlone(false); setError(null); }} title={tx("Wait for a second person")}
            text={tx("Another person who may approve live deployments checks it first. Then you start the run.")} />
          <Choice checked={alone} onChoose={() => { setAlone(true); setError(null); }} title={tx("Deploy alone, as an Owner")}
            text={tx("Nobody else checks it. You write why, and a critical alert is raised.")} />
        </fieldset>
      )}
      {alone && (
        <Field label={tx("Why without a second person")} required error={wrongReason}
          hint={tx("Kept with the deployment. A critical alert says that an Owner deployed alone.")}>
          <Textarea required maxLength={500} value={reason} disabled={expired} onChange={(event) => setReason(event.target.value)} />
        </Field>
      )}
      <Field label={tx("Type {slug} to confirm", { slug: row.client_slug })} hint={tx("The client's slug, exactly. Confirming asks for a fresh code.")}>
        <Input value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      <FormError message={wrongReason || !error ? null : tx(liveErrorText(error, "confirm"))} />
      <div>
        <Button type="submit" disabled={!ready || confirming.isLoading}>
          {tx(alone ? "Confirm without a second person" : "Confirm and wait for approval")}
        </Button>
      </div>
    </form>
  );
}

function ApproveForm({ row, now, countdown }: { row: Deployment; now: Date; countdown: ReactNode }) {
  const tx = useFilledBoardText();
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [seen] = useState(row.dry_run_digest ?? ""); // the plan shown when the form opened, never a later one
  const [approve, approving] = useApproveDeploymentMutation();
  const expired = !timeLeft(row.confirm_until, now);
  const ready = typed.trim() === row.client_slug && !expired;
  const facts: [string, string][] = [
    ["Asked by · section", row.requested_by_name ? `${row.requested_by_name} (${row.requested_by})` : row.requested_by],
    ["Release", row.kind === "first" || !row.from_version ? row.tag : `${row.from_version} → ${row.tag}`],
    ["Live client · section", `${row.client_name} (${row.client_slug})`],
    ["Server", row.server_label],
    ["Reason", row.reason],
  ];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || approving.isLoading) return;
    setError(null);
    const result = await approve({ id: row.id, confirm: typed.trim(), dry_run_digest: seen });
    if (result.error) setError(result.error);
    else toast.success(tx("Approved. The person who asked can start the run now."));
  }

  return (
    <form onSubmit={submit} className="grid max-w-lg gap-4">
      <dl aria-label={tx("What you approve")} className="m-0 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
        {facts.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-t3">{tx(label)}</dt>
            <dd className="m-0 break-words text-t1"><bdi className="font-sans">{value || "—"}</bdi></dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-t1">{tx("Read the dry-run above first: you approve that plan and this version only.")}</p>
      {countdown}
      <Field label={tx("Type {slug} to approve", { slug: row.client_slug })} hint={tx("The client's slug, exactly. Approving asks for a fresh code.")}>
        <Input value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      <FormError message={error ? tx(liveErrorText(error, "approve")) : null} />
      <div><Button type="submit" disabled={!ready || approving.isLoading}>{tx("Approve this deployment")}</Button></div>
    </form>
  );
}

/** The second person's step: the form for somebody who may approve (never the requester), and what it waits for otherwise. */
export function SecondPerson({ row, now, isRequester, countdown }: { row: Deployment; now: Date; isRequester: boolean; countdown: ReactNode }) {
  const tx = useFilledBoardText();
  const me = useMe();
  if (!isRequester && hasPermission(me, "deploy.approve")) return <ApproveForm row={row} now={now} countdown={countdown} />;
  return (
    <div className="grid max-w-lg gap-3 text-sm text-t1">
      <p className="font-medium text-t1">{tx("Confirmed. It waits for a second person.")}</p>
      {countdown}
      {isRequester ? (
        <>
          <p>{tx("Anybody else who may approve live deployments can do it, unless one of you invited the other, or you gave them that permission, in the last 30 days.")}</p>
          <p>{tx("The panel does not tell them: send them the link of this page. After the approval, you start the run here.")}</p>
          {isOwner(me) && <p>{tx("To deploy alone instead, cancel this one and request it again.")}</p>}
        </>
      ) : (
        <p>{tx("You do not hold the permission to approve live deployments. After the approval, {name} starts the run.", { name: row.requested_by })}</p>
      )}
    </div>
  );
}

/** The approver's session is checked again when the SSH worker picks up the run (backend approval.refusal). */
export function ApproverSessionNote() {
  const tx = useBoardText();
  return (
    <div role="note" className="flex items-start gap-2 rounded-lg bg-soft p-3 text-sm text-t1">
      <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-t2" />
      <p>{tx("The person who approves must stay signed in too, until the run starts. Keep the panel open until then.")}</p>
    </div>
  );
}
