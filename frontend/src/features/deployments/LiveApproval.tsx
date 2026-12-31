import { Info, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { firstDeployPath } from "@/features/fleet/prepareApi";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type Deployment, useApproveDeploymentMutation, useConfirmDeploymentMutation } from "./deploymentsApi";
import { timeLeft, useLiveErrorText, useSendOnce } from "./logic";
import { Note } from "./parts";

/** Said wherever a live site is about to change. */
export function LiveSiteNote({ children }: { children: ReactNode }) {
  const tx = useBoardText();
  return <Note icon={TriangleAlert}><strong className="font-semibold">{tx("This is a live site.")}</strong> {children}</Note>;
}

/** An approval that stopped counting (somebody became eligible, the approver signed out): not a fault, ask again. */
export function AskAgain({ row, text }: { row: Deployment; text: string }) {
  const tx = useFilledBoardText();
  return (
    <Note icon={Info} tone="plain" role="status">
      {text} <Link className="font-medium text-primary-text hover:underline" to={firstDeployPath(row.client)}>{tx("Open {client}'s deployments", { client: row.client_name })}</Link>
    </Note>
  );
}

function Choice({ checked, onChoose, title, text }: { checked: boolean; onChoose: () => void; title: string; text: string }) {
  return (
    <label className={cn("flex cursor-pointer items-start gap-3 rounded-lg border px-3.5 py-2.5", checked ? "border-primary bg-brand-soft" : "border-line")}>
      <input type="radio" name="live-approval" checked={checked} onChange={onChoose} aria-label={title} className="mt-1 accent-primary" />
      <span className="grid gap-0.5">
        <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{title}</span>
        <span className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{text}</span>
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
export function LiveConfirmForm({ row, now, countdown, cancel }: { row: Deployment; now: Date; countdown: ReactNode; cancel: ReactNode }) {
  const tx = useFilledBoardText();
  const errorText = useLiveErrorText("confirm");
  const owner = isOwner(useMe());
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [alone, setAlone] = useState(false);
  const [nobody, setNobody] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [confirm] = useConfirmDeploymentMutation();
  const [busy, send] = useSendOnce();
  const expired = !timeLeft(row.confirm_until, now);
  const ready = typed.trim() === row.client_slug && !expired && (!alone || Boolean(reason.trim()));
  const wrongReason = alone ? fieldErrors(error).reason?.join(" ") : undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setError(null);
    const result = await send(() => confirm({ id: row.id, confirm: typed.trim(), ...(alone && { reason: reason.trim() }) }));
    if (!result) return;
    if (result.data) {
      toast.success(tx(result.data.approval_rule === "second_person"
        ? "Confirmed. Another person must approve it before you can start the run."
        : "Confirmed. Start the run when you are ready."));
    } else if (owner && !alone && fieldErrors(result.error).reason) {
      setNobody(true);
      setAlone(true);
    } else setError(result.error);
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      {!owner ? (
        <p className="m-0 text-[13px] leading-[1.65] text-t2">{tx("Another person must approve it after you confirm. Only an Owner may deploy to a live client alone.")}</p>
      ) : nobody ? (
        <p role="status" className="m-0 text-[13px] leading-[1.65] text-t2">{tx("Nobody else can approve this now, so it can only go without a second person. Write why.")}</p>
      ) : (
        <fieldset className="m-0 grid gap-2 border-0 p-0">
          <legend className="mb-2 p-0 text-[13px] font-medium text-t1">{tx("Who approves it?")}</legend>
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
      <Field label={tx("Type {slug} to confirm", { slug: row.client_slug })} hint={tx("The client's short name, exactly. It then asks for a new code.")}>
        <Input dir="ltr" className="font-mono rtl:text-end" value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      {countdown}
      <FormError message={wrongReason || !error ? null : errorText(error)} />
      <div className="flex flex-wrap items-center justify-end gap-2.5">{cancel}
        <Button type="submit" variant="dangerConfirm" loading={busy} disabled={!ready}>
          {tx(alone ? "Confirm without a second person" : "Confirm and wait for approval")}
        </Button>
      </div>
    </form>
  );
}

function ApproveForm({ row, now, countdown, cancel }: { row: Deployment; now: Date; countdown: ReactNode; cancel: ReactNode }) {
  const tx = useFilledBoardText();
  const errorText = useLiveErrorText("approve");
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [seen] = useState(row.dry_run_digest ?? ""); // the plan shown when the form opened, never a later one
  const [approve] = useApproveDeploymentMutation();
  const [busy, send] = useSendOnce();
  const expired = !timeLeft(row.confirm_until, now);
  const ready = typed.trim() === row.client_slug && !expired;
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setError(null);
    const result = await send(() => approve({ id: row.id, confirm: typed.trim(), dry_run_digest: seen }));
    if (!result) return;
    if (result.error) setError(result.error);
    else toast.success(tx("Approved. The person who asked can start the run now."));
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <p className="m-0 text-[13px] leading-[1.65] text-t2">{tx("Read the dry-run under Technical details first: you approve that plan and this version only.")}</p>
      <Field label={tx("Type {slug} to approve", { slug: row.client_slug })} hint={tx("The client's short name, exactly. It then asks for a new code.")}>
        <Input dir="ltr" className="font-mono rtl:text-end" value={typed} autoComplete="off" spellCheck={false} disabled={expired} onChange={(event) => setTyped(event.target.value)} />
      </Field>
      {countdown}
      <FormError message={error ? errorText(error) : null} />
      <div className="flex flex-wrap items-center justify-end gap-2.5">{cancel}<Button type="submit" variant="dangerConfirm" loading={busy} disabled={!ready}>{tx("Approve this deployment")}</Button></div>
    </form>
  );
}

/** The second person's step: the form for somebody who may approve (never the requester), and what it waits for otherwise. */
export function SecondPerson({ row, now, approves, countdown, cancel }: { row: Deployment; now: Date; approves: boolean; countdown: ReactNode; cancel: ReactNode }) {
  const tx = useFilledBoardText();
  const me = useMe();
  if (approves) return <ApproveForm row={row} now={now} countdown={countdown} cancel={cancel} />;
  return (
    <div className="grid gap-3 text-[13px] leading-[1.65] text-t2 [&_p]:m-0">
      <p className="font-medium text-t1">{tx("Confirmed. It waits for a second person.")}</p>
      {countdown}
      {me?.email === row.requested_by ? (
        <>
          <p>{tx("Anybody else who may approve live deployments can do it, unless one of you invited the other, or you gave them that permission, in the last 30 days.")}</p>
          <p>{tx("The panel does not tell them: send them the link of this page. After the approval, you start the run here.")}</p>
          {isOwner(me) && <p>{tx("To deploy alone instead, cancel this one and request it again.")}</p>}
        </>
      ) : (
        <p>{tx("You do not hold the permission to approve live deployments. After the approval, {name} starts the run.", { name: row.requested_by })}</p>
      )}
      {cancel && <div className="flex justify-end">{cancel}</div>}
    </div>
  );
}

/** The approver's session is checked again when the SSH worker picks up the run (backend approval.refusal). */
export function ApproverSessionNote() {
  const tx = useBoardText();
  return <Note icon={Info} tone="plain">{tx("The person who approves must stay signed in too, until the run starts. Keep the panel open until then.")}</Note>;
}
