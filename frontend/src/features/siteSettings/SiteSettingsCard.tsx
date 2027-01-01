import { useEffect, useRef, useState } from "react";
import { Lock } from "lucide-react";

import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { useMe } from "@/features/auth/useMe";
import type { ClientDetail } from "@/features/fleet/fleetApi";
import { Card, NotAvailable } from "@/features/fleet/hub/parts";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { JobLine, SiteValue } from "./parts";
import { type SiteServer, type SiteSettings, useGetSiteSettingsQuery, useRefreshSiteSettingsMutation } from "./siteSettingsApi";
import { CONTACT_FIELDS, DIGITS_HINT, PAYMENT_FIELDS, type SiteField, WHO_FINISHES, failedReadOf, hasArabicDigits, isWorking, mayStillRun, paceOf, takesEdits, valueOf, valuesOn } from "./siteSettingsRules";
import { SiteSettingsSheet } from "./SiteSettingsSheet";
import { namesOf, useWhen } from "./text";

function Fields({ title, fields, server }: { title: string; fields: SiteField[]; server: SiteServer }) {
  const fill = useFilledBoardText();
  return (
    <div className="min-w-0">
      <h3 className="m-0 mb-1 text-[12.5px] font-semibold text-t2">{title}</h3>
      <dl className="m-0 flex flex-col">
        {fields.map((field, index) => (
          <div key={field.key} className={cn("flex min-h-[38px] items-center gap-3 py-2", index > 0 && "border-t border-line")}>
            <dt className="w-[112px] flex-none text-[12.5px] text-t3">{fill(field.label)}</dt>
            <dd className="m-0 flex min-w-0 flex-1 flex-col items-start">
              <SiteValue field={field} value={valueOf(server, field.key)} />
              {hasArabicDigits(field, valueOf(server, field.key)) && <span className="text-[12px] leading-[1.6] text-warn-text">{fill(DIGITS_HINT)}</span>}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** The sheet that is open: the normal form, or one of the two ways on for a server whose last change was cut off. */
type Open = { way: "edit" } | { way: "finish" | "correct"; server: string };

/** An earlier change was cut off: what that means for the values below, and the two ways on, or who has them. */
function CutOff({ server, mayFinish, open }: { server: SiteServer; /** null: nobody, since the client is archived. */ mayFinish: boolean | null; open: (sheet: Open) => void }) {
  const fill = useFilledBoardText();
  const waits = server.state !== "known" || isWorking(server.job) || mayStillRun(server, Date.now());
  return (
    <div className="flex flex-col items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.7] text-warn-text">
      <p className="m-0">{fill("An earlier change on this server was cut off. The values here are those in its file. The site may still run with the ones before.")}</p>
      {mayFinish ? (
        <span className="flex flex-wrap gap-2">
          <Button type="button" size="compact" disabled={waits} aria-label={fill("Finish the change: {server}", { server: server.name })} onClick={() => open({ way: "finish", server: server.server })}>{fill("Finish the change")}</Button>
          <Button type="button" variant="secondary" size="compact" disabled={waits} aria-label={fill("Correct the change: {server}", { server: server.name })} onClick={() => open({ way: "correct", server: server.server })}>{fill("Correct it")}</Button>
        </span>
      ) : mayFinish === false && <p className="m-0 flex items-start gap-2"><Lock aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3 flex-none" />{fill(WHO_FINISHES)}</p>}
    </div>
  );
}

/** One server: where its values stand, then the values it had when it was last read. */
function ServerPart({ server, seesPayment, seesState, mayRead, mayFinish, open, first }: {
  server: SiteServer; seesPayment: boolean; seesState: boolean; mayRead: boolean; mayFinish: boolean | null; open: (sheet: Open) => void; first: boolean;
}) {
  const fill = useFilledBoardText();
  const when = useWhen();
  // a change that went well is said until the next read: from then on the values and "Last changed" say it
  const change = server.last_change && (server.last_change.state !== "done" || server.job?.id === server.last_change.id) ? server.last_change : null;
  const hasValues = server.contact !== null || server.payment !== null;
  return (
    <section aria-label={server.name} className={cn("flex min-w-0 flex-col gap-3", !first && "border-t border-line pt-4")}>
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
        <Mono className="min-w-0 text-[13px] font-medium text-t1 [overflow-wrap:anywhere]">{server.name}</Mono>
        <StatusBadge>{fill(server.stage === "live" ? "Live" : "UAT")}</StatusBadge>
        {server.state === "never_read" && <StatusBadge>{fill("Not read yet")}</StatusBadge>}
        {server.state === "not_offered" && <StatusBadge tone="warn" dot>{fill("Not on this server yet")}</StatusBadge>}
        {server.state === "unreachable" && !failedReadOf(server) && <StatusBadge tone="warn" dot>{fill("Could not be read · state")}</StatusBadge>}
        {server.read_at && <span className="text-[12px] text-t3">{fill("Read: {when}", { when: when(server.read_at) })}</span>}
        {server.changed_at && <span className="text-[12px] text-t3">{server.changed_by
          ? fill("Last changed from here: {when}, {name}", { when: when(server.changed_at), name: server.changed_by })
          : fill("Last changed from here: {when}", { when: when(server.changed_at) })}</span>}
      </div>
      {change && <JobLine job={change} server={server} seesState={seesState} />}
      {server.job?.action === "show" && <JobLine job={server.job} server={server} />}
      {server.unfinished_change === true && <CutOff server={server} mayFinish={mayFinish} open={open} />}
      {server.state === "never_read" && !isWorking(server.job) && <NotAvailable>{fill(mayRead ? "Nobody has read this server yet, so what students see is not known here. Press Read again." : "Nobody has read this server yet, so what students see is not known here.")}</NotAvailable>}
      {server.state === "not_offered" && <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill("It needs a newer release, and its server scripts refreshed once after it. Until then these values are changed on the server itself.")}</p>}
      {(server.state === "unreachable" || server.state === "not_offered") && hasValues && <p className="m-0 text-[12.5px] leading-[1.7] text-warn-text">{fill("These are the values of the last read. They may have changed since.")}</p>}
      {hasValues && (
        <div className="grid grid-cols-1 items-start gap-x-10 gap-y-4 min-[1100px]:grid-cols-2">
          {server.contact && <Fields title={fill("Contact details")} fields={CONTACT_FIELDS} server={server} />}
          {seesPayment ? server.payment && <Fields title={fill("Payment details · section")} fields={PAYMENT_FIELDS} server={server} /> : (
            <div className="min-w-0">
              <h3 className="m-0 mb-1 text-[12.5px] font-semibold text-t2">{fill("Payment details · section")}</h3>
              <p className="m-0 flex items-start gap-2 py-2 text-[12.5px] leading-[1.7] text-t3">
                <Lock aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3 flex-none" />{fill("Not visible to you: they need a permission of their own. This does not mean that they are empty.")}
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

/** Which fields differ between the client's servers, and which server has another value than the first. */
function Differences({ data, seesPayment }: { data: SiteSettings; seesPayment: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const known = data.servers.filter((server) => server.state === "known");
  const lines = [...CONTACT_FIELDS, ...(seesPayment ? PAYMENT_FIELDS : [])].flatMap((field) => {
    const others = valuesOn(known.filter((server) => valueOf(server, field.key) !== undefined), field.key).slice(1).flatMap((group) => group.servers);
    return others.length > 0 ? [fill("{field}: another value on {servers}.", { field: fill(field.label), servers: namesOf(others, language) })] : [];
  });
  if (lines.length === 0) return null;
  return (
    <div role="note" className="rounded-lg bg-warn-tint px-3.5 py-2.5 text-[12.5px] leading-[1.7] text-warn-text">
      <span className="font-medium">{fill("The servers of this client do not show the same.")}</span>
      <ul className="m-0 list-disc ps-4">{lines.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>
  );
}

/**
 * What the client's students see of its contact details and payment numbers, as each server has it, and the sheet that
 * changes it. A panel whose API does not have it yet (404) shows no card.
 */
export function SiteSettingsCard(props: CardProps) {
  // what was typed, refused or asked for belongs to this client and this person: with another one it starts new
  return <ClientCard key={`${props.client.id} ${useMe().id}`} {...props} />;
}

interface CardProps { client: ClientDetail; /** Whether the person sees the servers' state on Overview. */ seesState: boolean }
function ClientCard({ client, seesState }: CardProps) {
  const fill = useFilledBoardText();
  const [poll, setPoll] = useState(0);
  const settings = useGetSiteSettingsQuery(client.id, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true });
  const [refresh, refreshing] = useRefreshSiteSettingsMutation();
  const [refused, setRefused] = useState<unknown>(null);
  const asking = useRef(false);
  const [sheet, setSheet] = useState<Open | null>(null);
  const data = settings.currentData;
  // an unclear change is read again by the panel itself and settled there: the card follows, calmly
  const pace = settings.isError || !data ? 0 : paceOf(data.servers, Date.now());
  useEffect(() => setPoll(pace), [pace]);

  const title = fill("Contact and payment: what students see");
  if ((settings.error as { status?: number } | undefined)?.status === 404) return null;
  if (!data) return <Card title={title}>{settings.isError ? <QueryError compact title={fill("Could not load")} error={settings.error} retry={settings.refetch} /> : <NotAvailable>…</NotAvailable>}</Card>;

  // a read opens connections to the servers: the API takes it from the same people, and this card never asks for it by itself
  const mayEdit = client.status !== "archived" && (data.can_edit.contact || data.can_edit.payment);
  const seesPayment = data.can_edit.payment || data.servers.some((server) => server.payment !== null);
  const reading = refreshing.isLoading || data.servers.some((server) => isWorking(server.job) && server.job?.action === "show");
  const changing = data.servers.some((server) => isWorking(server.last_change));
  const mayFinish = client.status === "archived" ? null : data.can_edit.contact && data.can_edit.payment;
  const anyOpen = data.servers.some(takesEdits);
  async function readAgain() {
    if (asking.current) return; // several presses may come before the button is off
    asking.current = true;
    const result = await refresh(client.id);
    asking.current = false;
    setRefused(result.error ?? null);
  }
  return (
    <Card title={title} action={mayEdit && data.servers.length > 0 && (
      <span className="flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" size="compact" disabled={reading || changing} onClick={() => void readAgain()}>{fill(reading ? "Reading…" : "Read again")}</Button>
        <Button type="button" size="compact" disabled={changing || !anyOpen} onClick={() => setSheet({ way: "edit" })}>{fill("Edit")}</Button>
      </span>
    )}>
      <p className="m-0 text-[12.5px] leading-[1.7] text-t3">{fill("Contact details stand at the foot of the site and on its legal pages. Payment numbers stand on the page of an order that is not paid yet.")}</p>
      <FormError message={refused ? describeApiError(refused) : settings.isError ? describeApiError(settings.error) : null} />
      {data.servers.length === 0 && <NotAvailable>{fill("No server of this client is set up yet, so there is nothing to show. Its values appear here once one is.")}</NotAvailable>}
      <Differences data={data} seesPayment={seesPayment} />
      {data.servers.map((server, index) => <ServerPart key={server.server} server={server} seesPayment={seesPayment} seesState={seesState} mayRead={mayEdit} mayFinish={mayFinish} open={setSheet} first={index === 0} />)}
      {sheet && <SiteSettingsSheet key={`${sheet.way} ${sheet.way === "edit" ? "" : sheet.server}`} clientId={client.id} clientName={client.name} data={data} start={sheet.way} only={sheet.way === "edit" ? undefined : sheet.server} close={() => setSheet(null)} />}
    </Card>
  );
}
