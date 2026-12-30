import { Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";

import { amountDigits, minutes, parseAmount, parseMinutes } from "./format";
import { type AiClientRef, type AiPack, type AiPackInput, type AiPacks, useGetAiPacksQuery, useSaveAiPacksMutation } from "./khatwaAiApi";
import { refusal, useAiText } from "./text";
import { Card, Cell, FieldLabel, ManageButton, Modal, MoneyAmount, Mono, Note, Picker, Problem, Quiet, ReadState, Row, Table, UnitInput } from "./ui";

const COLS = "grid-cols-[minmax(0,1fr)_minmax(0,1fr)_230px]";

/** The list as the API takes it back; null when a price is hidden, since saving without it would lose it. */
function asInput(packs: AiPack[]): AiPackInput[] | null {
  const rows = packs.map((pack) => pack.price && { id: pack.id, minutes: Math.round(pack.duration_ms / 60_000), price_micro: pack.price.amount_micro });
  return rows.every((row) => row !== null) ? rows : null;
}

/** The extra-minute packs a client can ask for. */
export function Packs({ clients, manages: allowed }: { clients: AiClientRef[]; manages: boolean }) {
  const { tx } = useAiText();
  const [picked, setPicked] = useState("");
  // a pack's id, or "new"
  const [editing, setEditing] = useState<string | null>(null);
  const [removing, setRemoving] = useState<AiPack | null>(null);
  const client = clients.find((row) => row.id === picked) ?? clients[0];
  const packs = useGetAiPacksQuery(client?.id ?? "", { skip: !client });
  if (!client) return null;
  const list = packs.currentData;
  const rows = list?.results;
  const manages = allowed && Boolean(rows && asInput(rows));
  const done = () => setEditing(null);

  return (
    <Card title={tx("Extra-minute packs")}
      action={<ManageButton allowed={manages} variant="secondary" onClick={() => setEditing("new")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add pack")}</ManageButton>}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex w-[260px] flex-none flex-col gap-1.5">
          <FieldLabel>{tx("Client")}</FieldLabel>
          <Picker label={tx("Client")} value={client.id} onValueChange={(next) => { setPicked(next); setEditing(null); }} options={clients.map((row) => ({ value: row.id, label: row.name }))} />
        </div>
        <span className="min-w-[220px] flex-1 text-meta leading-[1.6] text-t3">{tx("Each client has its own packs and prices. These are the packs the client sees in Request more minutes.")}</span>
      </div>
      {!list || !rows ? <ReadState error={packs.error} retry={() => void packs.refetch()} /> : (
        <Table label={tx("Extra-minute packs")} cols={COLS} width="min-w-[660px]" heads={[tx("Minutes"), tx("Price (USD)"), ""]}>
          {rows.length === 0 && editing !== "new" && <Quiet>{tx("This client has no packs yet.")}</Quiet>}
          {rows.map((pack) => editing === pack.id ? <PackForm key={pack.id} client={client.id} list={list} pack={pack} onDone={done} /> : (
            <Row key={pack.id} cols={COLS} className="min-h-14">
              <Cell className="items-baseline gap-1.5"><Mono className="text-[14px] font-semibold text-t1">{minutes(pack.duration_ms)}</Mono><span className="text-[12px] text-t3 ar:text-[12.5px]">{tx("min")}</span></Cell>
              <Cell><MoneyAmount money={pack.price} className="text-[14px] font-semibold text-t1" unitClassName="text-[11px] font-medium" /></Cell>
              <Cell className="justify-end gap-2">
                <ManageButton allowed={manages} variant="ghost" onClick={() => setEditing(pack.id)}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Edit")}</ManageButton>
                <ManageButton allowed={manages} variant="ghost" onClick={() => setRemoving(pack)}>{tx("Remove · control")}</ManageButton>
              </Cell>
            </Row>
          ))}
          {editing === "new" && <PackForm client={client.id} list={list} onDone={done} />}
        </Table>
      )}
      <Note>{tx("Removing a pack asks you to confirm first. A request already sent keeps the pack and price the client saw.")}</Note>
      {removing && list && <RemovePack client={client} list={list} pack={removing} onClose={() => setRemoving(null)} />}
    </Card>
  );
}

/** A row being written: a new pack, or one being changed. */
function PackForm({ client, list, pack, onDone }: { client: string; list: AiPacks; pack?: AiPack; onDone: () => void }) {
  const { tx } = useAiText();
  const [length, setLength] = useState(pack ? minutes(pack.duration_ms) : "");
  const [price, setPrice] = useState(pack?.price ? amountDigits(pack.price.amount_micro) : "");
  const [problem, setProblem] = useState<{ text: string; field?: "length" | "price" } | null>(null);
  const [send, sending] = useSaveAiPacksMutation();

  async function save() {
    const parsed = parseMinutes(length);
    const micro = parseAmount(price);
    if (!parsed) return setProblem({ text: "Write whole minutes, above zero.", field: "length" });
    if (micro === null) return setProblem({ text: "Write a price, like 30 or 30.50.", field: "price" });
    setProblem(null);
    const values = { minutes: parsed, price_micro: micro };
    const others = asInput(list.results) ?? [];
    const packs = pack ? others.map((row) => (row.id === pack.id ? { ...values, id: pack.id } : row)) : [...others, values];
    const result = await send({ client, version: list.version, packs });
    if (result.error) return setProblem({ text: refusal(result.error) });
    toast.success(tx("Pack saved."));
    onDone();
  }

  return (
    <>
      <Row cols={COLS} className="min-h-14">
        <Cell><UnitInput autoFocus aria-label={tx("Minutes")} inputMode="numeric" unit={tx("min")} className="w-[170px]" value={length} invalid={problem?.field === "length"} onChange={(event) => setLength(event.target.value)} /></Cell>
        <Cell><UnitInput aria-label={tx("Price in USD")} inputMode="decimal" unit="USD" className="w-[150px]" value={price} invalid={problem?.field === "price"} onChange={(event) => setPrice(event.target.value)} /></Cell>
        <Cell className="justify-end gap-2">
          <Button size="compact" variant="ghost" onClick={onDone}>{tx("Cancel")}</Button>
          <Button size="compact" loading={sending.isLoading} onClick={() => void save()}>{tx("Save pack")}</Button>
        </Cell>
      </Row>
      {problem && <div className="px-4 pb-2"><Problem>{tx(problem.text)}</Problem></div>}
    </>
  );
}

function RemovePack({ client, list, pack, onClose }: { client: AiClientRef; list: AiPacks; pack: AiPack; onClose: () => void }) {
  const { tx } = useAiText();
  const [send, state] = useSaveAiPacksMutation();
  const [problem, setProblem] = useState<string | null>(null);

  async function remove() {
    const result = await send({ client: client.id, version: list.version, packs: (asInput(list.results) ?? []).filter((row) => row.id !== pack.id) });
    if (result.error) return setProblem(refusal(result.error));
    toast.success(tx("Pack removed."));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={tx("Remove this pack?")} description={tx("{client} stops seeing the {n} min pack. The record of it stays.", { client: client.name, n: minutes(pack.duration_ms) })}>
      <Problem>{problem && tx(problem)}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Keep it · control")}</Button>
        <Button variant="dangerConfirm" size="large" loading={state.isLoading} onClick={() => void remove()}>{tx("Remove pack")}</Button>
      </div>
    </Modal>
  );
}
