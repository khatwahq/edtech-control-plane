import { KeyRound, Plus, TriangleAlert } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { Textarea } from "@/components/ui/textarea";
import { Mono } from "@/features/finance/expenses/bits";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { failure, keyError, pastedProblem } from "./keyText";
import { type AccessKey, useAddAccessKeyMutation, useGetServerAccessQuery, useRemoveAccessKeyMutation } from "./serverAccessApi";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)_90px] min-[1180px]:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)_minmax(0,1fr)_minmax(0,1fr)_90px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]!";
const MID = "min-w-0 max-[760px]:hidden";
const WIDE = "min-w-0 max-[1180px]:hidden";
const META = "text-[12px] leading-[1.6] text-t3";

function AddKey() {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{fill("Add a key")}</Button></DialogTrigger>
      {open && <SheetFrame title={fill("Add a person's key")} description={fill("The person's public key goes on every server prepared from now on.")}><AddForm done={() => setOpen(false)} /></SheetFrame>}
    </Dialog>
  );
}

function AddForm({ done }: { done: () => void }) {
  const fill = useFilledBoardText();
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [asked, setAsked] = useState(false);
  const [refused, setRefused] = useState<unknown>(null);
  const [add, adding] = useAddAccessKeyMutation();
  const wrong = pastedProblem(key) ?? (refused ? keyError(refused) : null) ?? (asked && !key.trim() ? "Paste the key." : null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setAsked(true);
    setRefused(null);
    if (adding.isLoading || !name.trim() || !key.trim() || pastedProblem(key)) return;
    const result = await add({ name: name.trim(), public_key: key.trim() });
    if (result.error) return setRefused(result.error);
    toast.success(fill("{name} is on the list.", { name: name.trim() }));
    done();
  };
  return (
    <SheetForm onSubmit={(event) => void submit(event)} busy={adding.isLoading} submit={fill("Add the key")}
      error={refused && !keyError(refused) ? fill(failure(refused)) : null}
      note={fill("Saving asks for a code from your authenticator, and tells every Owner.")}>
      <Field label={fill("Whose key is it?")} required error={asked && !name.trim() ? fill("Write the person's name.") : null}>
        <Input dir="auto" maxLength={80} autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label={fill("The public key")} required error={wrong && fill(wrong)} hint={fill("One line that starts with ssh-ed25519. The person makes it on their own computer and sends you only the file that ends in .pub.")}>
        <Textarea dir="ltr" rows={5} spellCheck={false} autoComplete="off" value={key} onChange={(event) => { setKey(event.target.value); setRefused(null); }} className="break-all font-mono text-[12.5px]" />
      </Field>
    </SheetForm>
  );
}

const Servers = ({ servers }: { servers: AccessKey["servers"] }) => servers.map((server) => <Mono key={server.id} className="max-w-full truncate text-[12.5px] text-t2">{server.label}</Mono>);

function Row({ row }: { row: AccessKey }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [remove] = useRemoveAccessKeyMutation();
  const left = row.servers.map((server) => server.label).join(language === "ar" ? "، " : ", ");
  const added = fill("{day}, by {person}", { day: formatInstantDayIn(row.added_at, language), person: row.added_by });
  const on = row.servers.length ? <Servers servers={row.servers} /> : <span className="text-[12.5px] text-t3">{fill("On no server yet")}</span>;
  return (
    <ListRow tall cols={COLS}>
      <span role="rowheader" className="flex min-w-0 flex-col items-start gap-1 py-2">
        <span dir="auto" className="max-w-full truncate text-[13.5px] font-semibold text-t1">{row.name}</span>
        <span className={`${META} min-[1180px]:hidden`}>{added}</span>
        <Mono className="max-w-full whitespace-normal break-all text-[12px] text-t3 min-[760px]:hidden">{row.fingerprint}</Mono>
        <span className="flex max-w-full flex-wrap gap-x-3 min-[1180px]:hidden">{on}</span>
      </span>
      <span role="cell" className={`${MID} flex flex-col items-start gap-0.5 py-2`}>
        <Mono className="max-w-full select-all whitespace-normal break-all text-[12.5px] text-t2">{row.fingerprint}</Mono>
        <Mono className="text-[12px] text-t3">{row.type}</Mono>
      </span>
      <span role="cell" className={`${WIDE} text-[13px] leading-[1.6] text-t2`}>{added}</span>
      <span role="cell" className={`${WIDE} flex flex-col items-start gap-0.5`}>{on}</span>
      <span role="cell">
        <ConfirmAction trigger={fill("Remove · control")} danger title={fill("Remove the key of {name}?", { name: row.name })} confirmLabel={fill("Remove the key")} version={0} describe={(error) => fill(failure(error))}
          success={fill("{name}'s key is off the list.", { name: row.name })} run={() => remove(row.id)}
          description={row.servers.length
            ? fill("Servers prepared from now on will not have it. But it STAYS on these servers until someone deletes it there by hand: {servers}.", { servers: left })
            : fill("Servers prepared from now on will not have it. It is on no server.")} />
      </span>
    </ListRow>
  );
}

/** Keys off the list that still open a server: the panel cannot take a key off a running server, so it says where it is. */
function StillThere({ rows }: { rows: AccessKey[] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  return (
    <section aria-label={fill("Removed, but still on a server")} className="flex flex-col gap-3 rounded-xl bg-warn-tint p-4">
      <div className="flex items-start gap-2.5">
        <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-4 flex-none text-warn-text" />
        <div className="flex min-w-0 flex-col gap-1">
          <h2 className="m-0 text-[14px] font-semibold text-t1">{fill("Removed, but still on a server")}</h2>
          <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("These people can still log in to the servers below. The panel cannot take a key off a running server yet: a technical person deletes it there by hand.")}</p>
        </div>
      </div>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {rows.map((row) => (
          <li key={row.id} className="flex min-w-0 flex-col items-start gap-1 rounded-lg bg-surface px-3.5 py-2.5">
            <span dir="auto" className="max-w-full truncate text-[13.5px] font-semibold text-t1">{row.name}</span>
            <span className={META}>{fill("Removed on {day} by {person}", { day: formatInstantDayIn(row.removed_at, language), person: row.removed_by ?? "—" })}</span>
            <Mono className="max-w-full whitespace-normal break-all text-[12px] text-t3">{row.fingerprint}</Mono>
            <span className="flex max-w-full flex-wrap gap-x-3 text-[12.5px] text-t2">{fill("Still on:")} <Servers servers={row.servers} /></span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * Server access (owner decision O4): the people who may log in to client servers over SSH, by their public keys. Every
 * server prepared from now on gets the listed keys; Prepare refuses to start while there is none.
 */
export function ServerAccessPage() {
  const fill = useFilledBoardText();
  const { currentData: data, error, refetch } = useGetServerAccessQuery();
  return (
    <section className="container flex min-w-0 flex-col gap-6 [line-height:normal]">
      <div className="flex flex-wrap items-center gap-3.5">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{fill("Server access (SSH)")}</h1>
        {data && <Mono className="text-[14px] text-t3">{data.keys.length}</Mono>}
        {data && data.keys.length > 0 && <span className="ms-auto"><AddKey /></span>}
      </div>
      <div className="flex flex-col gap-1 rounded-xl bg-soft px-4 py-3.5 text-[13px] leading-[1.65] text-t2">
        <p className="m-0 font-semibold text-t1">{fill("For emergencies only. Daily work is done with the panel's buttons.")}</p>
        <p className="m-0">{fill("Each server prepared from now on lets these people in. At least one key must be here, or Prepare does not start. A server prepared earlier does not change.")}</p>
      </div>
      {error && !data ? <QueryError title={fill("Could not load the list")} error={error} retry={refetch} /> : !data ? <LoadingLine>{fill("Loading")}</LoadingLine> : (
        <>
          {data.keys.length === 0 ? (
            <EmptyBlock icon={KeyRound} title={fill("No one is on the list yet")} text={fill("Add at least one person, so that a new server can be prepared.")}><AddKey /></EmptyBlock>
          ) : (
            <ListTable label={fill("People who can log in")} cols={COLS} head={<><Head>{fill("Person")}</Head><Head>{fill("Key fingerprint")}</Head><Head className={WIDE}>{fill("Added")}</Head><Head className={WIDE}>{fill("Servers it is on")}</Head><Head /></>}>
              {data.keys.map((row) => <Row key={row.id} row={row} />)}
            </ListTable>
          )}
          {data.removed.length > 0 && <StillThere rows={data.removed} />}
        </>
      )}
    </section>
  );
}
