import { KeyRound, Plus, TriangleAlert } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { SERVER_ACCESS_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { QueryError } from "@/components/ui/query-error";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Mono } from "@/features/finance/expenses/bits";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { NewKeyFields } from "./KeyField";
import { failure, keyError } from "./keyText";
import { LostNote } from "./LostNote";
import { RemoveWindow } from "./RemovePerson";
import { type AccessKey, type KeyServer, useGetServerAccessQuery } from "./serverAccessApi";
import { ARCHIVED_WAY, NO_WAY_IN, namesIn } from "./serverKeysText";
import { type ListAdd, useListAdd } from "./useListAdd";
import { useNewKey } from "./useNewKey";

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)_90px] min-[1180px]:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)_minmax(0,1fr)_minmax(0,1fr)_90px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]!";
const MID = "min-w-0 max-[760px]:hidden";
const WIDE = "min-w-0 max-[1180px]:hidden";
const META = "text-[12px] leading-[1.6] text-t3";

function AddKey({ adding, open, setOpen }: { adding: ListAdd; open: boolean; setOpen: (open: boolean) => void }) {
  const fill = useFilledBoardText();
  return (
    <Dialog open={open} onOpenChange={(next) => { adding.clear(); setOpen(next); }}>
      <DialogTrigger asChild><Button type="button"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{fill("Add a key")}</Button></DialogTrigger>
      {open && <SheetFrame title={fill("Add a person's key")} description={fill("The person's public key goes on every server prepared from now on.")}><AddForm adding={adding} done={() => setOpen(false)} /></SheetFrame>}
    </Dialog>
  );
}

/** What is known of an adding whose answer never came. */
function AddLost({ adding, done }: { adding: ListAdd; done?: () => void }) {
  return adding.lost && (
    <LostNote read={adding.lost} seen={adding.seen} busy={adding.busy} stuck="The list could not be read again either. Until it is read, nothing more can be sent from here."
      lookAgain={() => void adding.lookAgain().then((there) => { if (there) done?.(); })} />
  );
}

function AddForm({ adding, done }: { adding: ListAdd; done: () => void }) {
  const fill = useFilledBoardText();
  const fresh = useNewKey();
  const [asked, setAsked] = useState(false);
  const { refused } = adding;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setAsked(true);
    if (fresh.ready && await adding.send(fresh.body)) done();
  };
  return (
    <SheetForm onSubmit={(event) => void submit(event)} busy={adding.busy || adding.notKnown} submit={fill("Add the key")}
      error={refused && !keyError(refused) ? fill(failure(refused)) : null}
      note={fill("Saving asks for a code from your authenticator, and tells every Owner.")}>
      <NewKeyFields value={fresh} asked={asked} refused={refused ? keyError(refused) : null} onType={adding.clear} />
      <AddLost adding={adding} done={done} />
    </SheetForm>
  );
}

/** The servers of one key. `links`: each opens its page. */
function Servers({ servers, links = false }: { servers: KeyServer[]; links?: boolean }) {
  const fill = useFilledBoardText();
  return servers.map((server) => {
    const label = <Mono className="max-w-full truncate align-bottom text-[12.5px]">{server.label}</Mono>;
    return (
      <span key={server.id} className="flex max-w-full flex-wrap gap-x-1.5 text-t2">
        {links ? <Link to={`/servers?server=${encodeURIComponent(server.id)}`} className="max-w-full font-medium text-primary-text hover:underline">{label}</Link> : label}
        {server.archived && <span className="text-[12px] leading-[1.6] text-warn-text">{fill(NO_WAY_IN)}</span>}
      </span>
    );
  });
}

function Row({ row, onRemove }: { row: AccessKey; onRemove: (row: AccessKey) => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const added = fill("{day}, by {person}", { day: formatInstantDayIn(row.added_at, language), person: row.added_by });
  const on = row.servers.length ? <Servers servers={row.servers} /> : <span className="text-[12.5px] text-t3">{fill("On no server yet")}</span>;
  return (
    <ListRow tall cols={COLS}>
      <span role="rowheader" className="flex min-w-0 flex-col items-start gap-1 py-2">
        <span dir="auto" className="max-w-full truncate text-[13.5px] font-semibold text-t1">{row.name}</span>
        <span className={`${META} min-[1180px]:hidden`}>{added}</span>
        <Mono className="max-w-full whitespace-normal break-all ar:text-end text-[12px] text-t3 min-[760px]:hidden">{row.fingerprint}</Mono>
        <span className="flex max-w-full flex-wrap gap-x-3 min-[1180px]:hidden">{on}</span>
      </span>
      <span role="cell" className={`${MID} flex flex-col items-start gap-0.5 py-2`}>
        <Mono className="max-w-full select-all whitespace-normal break-all ar:text-end text-[12.5px] text-t2">{row.fingerprint}</Mono>
        <Mono className="text-[12px] text-t3">{row.type}</Mono>
      </span>
      <span role="cell" className={`${WIDE} text-[13px] leading-[1.6] text-t2`}>{added}</span>
      <span role="cell" className={`${WIDE} flex flex-col items-start gap-0.5`}>{on}</span>
      <span role="cell">
        <Button type="button" variant="danger" size="sm" onClick={() => onRemove(row)}>{fill("Remove · section")}</Button>
      </span>
    </ListRow>
  );
}

/** Keys off the list that still open a server. They come off all of them here, or off one on that server's page. */
type Started = Record<string, KeyServer[]>;
function StillThere({ rows, started, onRemove }: { rows: AccessKey[]; /** By person: the servers where a removal was started from this page. */ started: Started; onRemove: (row: AccessKey) => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const opensServers = hasPermission(useMe(), "servers.view");
  return (
    <section aria-label={fill("Removed, but still on a server")} className="flex flex-col gap-3 rounded-xl bg-warn-tint p-4">
      <div className="flex items-start gap-2.5">
        <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-0.5 size-4 flex-none text-warn-text" />
        <div className="flex min-w-0 flex-col gap-1">
          <h2 className="m-0 text-[14px] font-semibold text-t1">{fill("Removed, but still on a server")}</h2>
          <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("These people can still log in to the servers below. Take the key off all of them here, or off one on its own page.")}</p>
          {rows.some((row) => row.servers.some((server) => server.archived)) && <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill(ARCHIVED_WAY)}</p>}
        </div>
      </div>
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {rows.map((row) => (
          <li key={row.id} className="flex min-w-0 items-start gap-3 rounded-lg bg-surface px-3.5 py-2.5 max-[560px]:flex-col"><div className="flex min-w-0 flex-1 flex-col items-start gap-1">
            <span dir="auto" className="max-w-full truncate text-[13.5px] font-semibold text-t1">{row.name}</span>
            <span className={META}>{fill("Removed on {day} by {person}", { day: formatInstantDayIn(row.removed_at, language), person: row.removed_by ?? "—" })}</span>
            <Mono className="max-w-full whitespace-normal break-all ar:text-end text-[12px] text-t3">{row.fingerprint}</Mono>
            <span className="flex max-w-full flex-wrap gap-x-3 text-[12.5px] text-t2">{fill("Still on:")} <Servers servers={row.servers} links={opensServers} /></span>
            {started[row.id]?.length ? <span role="status" className="text-[12.5px] leading-[1.65] text-t2">{fill("Taking the key off has started on: {servers}. Each server's page shows how it ends.", { servers: namesIn(started[row.id]!.map((server) => server.label), language) })}</span> : null}
            </div>
            {row.servers.some((server) => !server.archived) && <Button type="button" variant="danger" size="sm" className="flex-none" onClick={() => onRemove(row)}>{fill("Take off all servers")}</Button>}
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
  // a person who leaves: the servers take the key off one by one, and the page follows until none has it
  const [leaving, setLeaving] = useState(false);
  const [started, setStarted] = useState<Started>({});
  const onLeaving = (id: string, still: KeyServer[] | null) => { setLeaving(true); if (still) setStarted((before) => ({ ...before, [id]: still.filter((server) => !server.archived) })); };
  const [poll, setPoll] = useState(0);
  const { currentData: data, error, refetch, fulfilledTimeStamp } = useGetServerAccessQuery(undefined, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true, refetchOnFocus: true });
  const [removing, setRemoving] = useState<{ row: AccessKey; turn: number } | null>(null);
  const turn = useRef(0);
  const onRemove = (row: AccessKey) => setRemoving({ row, turn: ++turn.current }); // a new window for each press
  const adding = useListAdd();
  const [addOpen, setAddOpen] = useState(false);
  const addKey = <AddKey adding={adding} open={addOpen} setOpen={setAddOpen} />;
  const follows = leaving && Boolean(data?.removed.some((row) => row.servers.some((server) => !server.archived)));
  useEffect(() => setPoll(follows ? 5_000 : 0), [follows]);
  return (
    <SettingsFrame at={SERVER_ACCESS_PATH} title={fill("Server access (SSH)")} sub={data && <Mono>{data.keys.length}</Mono>} action={data && data.keys.length > 0 && addKey}>
      <div className="flex flex-col gap-1 rounded-xl bg-soft px-4 py-3.5 text-[13px] leading-[1.65] text-t2">
        <p className="m-0 font-semibold text-t1">{fill("For emergencies only. Daily work is done with the panel's buttons.")}</p>
        <p className="m-0">{fill("Each server prepared from now on lets these people in. At least one key must be here, or Prepare does not start. To put somebody on a server that runs already, open that server's page.")}</p>
      </div>
      {!addOpen && <AddLost adding={adding} />}
      {error && !data ? <QueryError title={fill("Could not load the list")} error={error} retry={refetch} /> : !data ? <LoadingLine>{fill("Loading")}</LoadingLine> : (
        <>
          {data.keys.length === 0 ? (
            <EmptyBlock icon={KeyRound} title={fill("No one is on the list yet")} text={fill("Add at least one person, so that a new server can be prepared.")}>{addKey}</EmptyBlock>
          ) : (
            <ListTable label={fill("People who can log in")} cols={COLS} head={<><Head>{fill("Person")}</Head><Head>{fill("Key fingerprint")}</Head><Head className={WIDE}>{fill("Added")}</Head><Head className={WIDE}>{fill("Servers it is on")}</Head><Head /></>}>
              {data.keys.map((row) => <Row key={row.id} row={row} onRemove={onRemove} />)}
            </ListTable>
          )}
          {data.removed.length > 0 && <StillThere rows={data.removed} started={started} onRemove={onRemove} />}
        </>
      )}
      {removing && (
        <RemoveWindow key={removing.turn} row={removing.row} page={{ data, readAt: fulfilledTimeStamp }} onLeaving={(still) => onLeaving(removing.row.id, still)}
          onClose={() => setRemoving((open) => (open?.turn === removing.turn ? null : open))} />
      )}
    </SettingsFrame>
  );
}
