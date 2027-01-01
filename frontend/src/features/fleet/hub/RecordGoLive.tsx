import { type FormEvent, type ReactNode, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DatePicker } from "@/components/ui/date-picker";
import { DialogFooter } from "@/components/ui/dialog";
import { FormField, TextAreaControl, TextControl } from "@/components/ui/form-field";
import { REFUSAL_TEXT } from "@/features/deployments/codes";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors, messages } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cairoDayOf, cairoToday, formatDayIn, formatInstantDayIn } from "@/lib/datetime";
import { type FilledText, useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { type GoLiveRecordInput, type GoLiveState, useGetGoLiveQuery, useRecordGoLiveMutation } from "./goLiveApi";
import { Row } from "./parts";

/** What a field says when the server refuses it. The server's own sentence is English only. */
const FIELD_TEXT: Record<keyof GoLiveRecordInput, string> = {
  confirm: REFUSAL_TEXT.confirmation_mismatch!,
  went_live_on: "Choose a day from the day the client was added to the panel until today.",
  signed_off_on: "The sign-off date cannot be after the go-live date.",
  signoff_note: "Write who signed off and how, in 500 characters at most.",
  reason: "Write why it was done by hand and by whom, in 500 characters at most.",
  demo_data_removed: "Without this the go-live cannot be recorded.",
};
const FIELDS = Object.keys(FIELD_TEXT) as (keyof GoLiveRecordInput)[];

/** The refusals that belong to no field, above the buttons. */
const REFUSED: Record<string, string> = {
  permission_denied: "You do not hold the permission to record a go-live.",
  owner_required: "Only an Owner can record a go-live that was done by hand.",
  reader_required: "You also need to be able to see clients and servers to record a go-live.",
  already_live: REFUSAL_TEXT.already_live!,
  golive_running: "Go live is running for this client now, so nothing was recorded. Wait for it to end.",
  golive_client_not_active: "Only the go-live of an active client can be recorded.",
  client_busy: "A deployment of this client is unfinished or unclear. Settle it before you record the go-live.",
  golive_no_server: "The client has no server in service, so there is no go-live to record.",
  golive_server_not_live: "A server has not said in the last 24 hours that it is live. Press “Check the servers”, then try again.",
};

/** No network, a timeout or a 5xx: the request may have been carried out. */
const isLost = (error: ApiError) => error.status === 0 || error.status >= 500;

function refusedFields(error: ApiError): (keyof GoLiveRecordInput)[] {
  if (error.code === "confirmation_mismatch") return ["confirm"];
  const named = fieldErrors(error);
  return FIELDS.filter((field) => Object.hasOwn(named, field));
}

function refusal(error: ApiError, fresh: boolean, tx: FilledText): string {
  if (isLost(error)) return tx(fresh ? "The go-live is not recorded yet. You can send it again." : "No answer came back, so it is not known whether the go-live was recorded.");
  if (Object.hasOwn(REFUSED, error.code)) return tx(REFUSED[error.code]!);
  // the step-up, the session, too many requests: the panel's own sentences. Any other code has the server's English only.
  return Object.hasOwn(messages, error.code) ? describeApiError(error) : tx("The go-live was not recorded. Reload the page and try again.");
}

/**
 * Write down a go-live that an Owner already did by hand on the client's servers (backend deployments.golive
 * record_by_hand). Nothing runs on a server. Offered when every server itself says it is live; the server decides all of
 * it again and asks for a fresh code (step-up clients.go_live). `typed`: what the go-live form already had. The children
 * are the servers' own check.
 */
export function RecordGoLive({ client, state, typed, onClose, children }: {
  client: ClientDetail;
  state: { fresh: boolean; currentData?: GoLiveState; isError: boolean; readAgain: () => void };
  typed: Pick<GoLiveRecordInput, "confirm" | "signed_off_on" | "signoff_note">;
  onClose: () => void;
  children: ReactNode;
}) {
  const tx = useFilledBoardText();
  const { language } = useT();
  const [record, saving] = useRecordGoLiveMutation();
  const [values, setValues] = useState<GoLiveRecordInput>({ ...typed, went_live_on: "", reason: "", demo_data_removed: false });
  const [error, setError] = useState<ApiError | null>(null);
  const [refused, setRefused] = useState<(keyof GoLiveRecordInput)[]>([]); // until that field is changed
  const sending = useRef(false); // a second press before the button turns off
  const demoId = useId();

  function change<K extends keyof GoLiveRecordInput>(field: K, value: GoLiveRecordInput[K]) {
    setValues((now) => ({ ...now, [field]: value }));
    setRefused((now) => now.filter((name) => name !== field));
  }

  const { went_live_on: went, signed_off_on: signed } = values;
  const added = cairoDayOf(client.created_at);
  const dayError = !went ? undefined : went > cairoToday() ? tx("The go-live date cannot be in the future.")
    : went < added ? tx("The go-live date cannot be before the client was added to the panel: {day}.", { day: formatDayIn(added, language) }) : undefined;
  const signedError = !signed ? undefined : signed > cairoToday() ? tx("The sign-off date cannot be in the future.")
    : went && signed > went ? tx(FIELD_TEXT.signed_off_on) : undefined;
  const wrong = (field: keyof GoLiveRecordInput) => (refused.includes(field) ? tx(FIELD_TEXT[field]) : undefined);

  const offered = state.currentData?.can_record_by_hand === true;
  // not refused here: the server records it, and the client keeps the mark
  const noBackup = state.currentData?.checklist.some((check) => check.code === "offsite_backup_missing" && !check.ok);
  const ready = state.fresh && offered && values.confirm === client.slug && Boolean(went && signed) && !dayError && !signedError
    && Boolean(values.signoff_note.trim() && values.reason.trim()) && values.demo_data_removed;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || sending.current) return;
    sending.current = true;
    setError(null);
    setRefused([]);
    const result = await record({ clientId: client.id, ...values, signoff_note: values.signoff_note.trim(), reason: values.reason.trim() });
    sending.current = false;
    if (!result.error) return; // the record is in the answer: GoLiveButton tells it and closes the window
    const failed = result.error as ApiError;
    const fields = isLost(failed) ? [] : refusedFields(failed);
    setRefused(fields);
    setError(fields.length ? null : failed);
    // it may be recorded after all, or what the window shows is old: no second request before a new read
    if (isLost(failed) || failed.status === 409) state.readAgain();
  }

  return (
    <form onSubmit={submit} className="flex min-w-0 flex-col gap-4">
      {offered && <p className="m-0 rounded-lg bg-warn-tint p-3 text-[13px] leading-[1.6] text-warn-text">{tx("The client's servers say they are live, but the client is still in UAT here.")}</p>}
      {children}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <FormField label={tx("Go-live date")} required help={tx("The real day it happened.")} error={dayError ?? wrong("went_live_on")}>
          <DatePicker placeholder={tx("Pick a date")} value={went} onChange={(day) => change("went_live_on", day)} aria-label={tx("Go-live date")} />
        </FormField>
        <FormField label={tx("UAT sign-off date")} required error={signedError ?? wrong("signed_off_on")}>
          <DatePicker placeholder={tx("Pick a date")} value={signed} onChange={(day) => change("signed_off_on", day)} aria-label={tx("UAT sign-off date")} />
        </FormField>
      </div>
      <FormField label={tx("Sign-off note")} required help={tx("Who signed off and how.")} error={wrong("signoff_note")}>
        <TextControl maxLength={500} value={values.signoff_note} onChange={(event) => change("signoff_note", event.target.value)} />
      </FormField>
      <FormField label={tx("Reason")} required help={tx("Why it was done by hand, and by whom.")} error={wrong("reason")}>
        <TextAreaControl rows={2} maxLength={500} value={values.reason} onChange={(event) => change("reason", event.target.value)} />
      </FormField>
      <div className="flex flex-col gap-1.5">
        <label className="flex items-start gap-2 text-[13px] leading-[1.6] text-t1">
          <Checkbox className="mt-0.5" checked={values.demo_data_removed} aria-describedby={wrong("demo_data_removed") && demoId} onCheckedChange={(value) => change("demo_data_removed", value === true)} />
          {tx("The demo data was removed from the client's servers. The panel cannot see this: it is your own word.")}
        </label>
        {wrong("demo_data_removed") && <p id={demoId} role="alert" className="m-0 text-[12px] text-bad">{wrong("demo_data_removed")}</p>}
      </div>
      {noBackup && <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("No recent off-site backup on every server, so the client gets the mark “Live without off-site backup”.")}</p>}
      <FormField label={`${tx("Type the client's slug to confirm")}: ${client.slug}`} required error={wrong("confirm")}>
        <TextControl mono dir="ltr" autoComplete="off" maxLength={63} value={values.confirm} onChange={(event) => change("confirm", event.target.value)} />
      </FormField>
      {error && <p role="alert" className="m-0 text-[13px] leading-[1.6] text-bad">{refusal(error, state.fresh, tx)}</p>}
      {state.isError ? (
        <p role="alert" className="m-0 flex flex-wrap items-center gap-2 text-[13px] text-bad">
          {tx("The checks could not be loaded")}<Button type="button" variant="ghost" size="compact" onClick={state.readAgain}>{tx("Try again")}</Button>
        </p>
      )
        : !state.fresh ? <p role="status" className="m-0 text-[13px] text-t3">{tx("Reading the checks again…")}</p>
          : !offered && !error && <p className="m-0 text-[13px] leading-[1.6] text-t3">{tx("If the go-live was done by hand, you can record it here once every server says it is live.")}</p>}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>{tx("Cancel")}</Button>
        <Button type="submit" disabled={!ready} loading={saving.isLoading}>{tx("Record the go-live")}</Button>
      </DialogFooter>
    </form>
  );
}

/** The Details rows of a live client: the real day, and for a go-live recorded by hand, that and its reason. */
export function LiveSince({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const record = useGetGoLiveQuery(client.id).currentData?.record;
  return (
    <>
      {client.went_live_at && <Row label={tx("Live since")}><span className="text-[12.5px] text-t3">{formatInstantDayIn(client.went_live_at, language)}</span></Row>}
      {record?.by_hand && <Row label={tx("Recorded by hand")}><span className="py-2 text-[12.5px] leading-[1.6] text-t2 [overflow-wrap:anywhere]"><span dir="auto">{record.override_reason}</span></span></Row>}
    </>
  );
}
