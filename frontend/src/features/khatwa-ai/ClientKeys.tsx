import { Check, Copy, Plus } from "lucide-react";
import { useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatInstantDayShort } from "@/lib/datetime";

import { dayWords } from "./format";
import { AI_KEYS, type AiClientRef, type AiIssuedKey, type AiKey, useGetAiKeysQuery, useIssueAiKeyMutation, useRevokeAiKeyMutation } from "./khatwaAiApi";
import { refusal, useAiText } from "./text";
import { Card, Cell, FieldLabel, ManageButton, Modal, Mono, Note, Picker, Problem, Quiet, ReadState, Row, Table, UnitInput } from "./ui";

const COLS = "grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,.8fr)_minmax(0,.8fr)_120px_110px]";

/** The keys a client's platform uses to send recordings to the AI service. A key is shown once, when it is made. */
export function ClientKeys({ clients }: { clients: AiClientRef[] }) {
  const { tx, language } = useAiText();
  const allowed = hasPermission(useMe(), AI_KEYS);
  const [picked, setPicked] = useState("");
  const [adding, setAdding] = useState(false);
  const [revoking, setRevoking] = useState<AiKey | null>(null);
  const client = clients.find((row) => row.id === picked) ?? clients[0];
  const keys = useGetAiKeysQuery(client?.id ?? "", { skip: !client });
  if (!client) return null;
  const rows = keys.currentData && [...keys.currentData.results].sort((a, b) => Number(Boolean(a.revoked_at)) - Number(Boolean(b.revoked_at)) || b.created_at.localeCompare(a.created_at));
  const live = rows?.filter((row) => !row.revoked_at).length ?? 0;
  const day = (instant: string | null) => (instant ? dayWords(formatInstantDayShort(instant), language) : tx("Never"));
  const small = "font-mono text-[12.5px] text-t2 ar:font-sans";

  return (
    <Card title={tx("Client platform keys")}
      action={<ManageButton allowed={allowed} variant="secondary" onClick={() => setAdding(true)}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("New key")}</ManageButton>}>
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex w-[260px] flex-none flex-col gap-1.5">
          <FieldLabel>{tx("Client")}</FieldLabel>
          <Picker label={tx("Client of the keys")} value={client.id} onValueChange={setPicked} options={clients.map((row) => ({ value: row.id, label: row.name }))} />
        </div>
        <span className="min-w-[220px] flex-1 text-meta leading-[1.6] text-t3">{tx("The client's platform needs one key to send recordings. It goes on the client's server and nowhere else.")}</span>
      </div>
      {!rows ? <ReadState error={keys.error} retry={() => void keys.refetch()} /> : (
        <Table label={tx("Client platform keys")} cols={COLS} width="min-w-[760px]" heads={[tx("Key"), tx("Name"), tx("Made on"), tx("Last used"), tx("Status"), ""]}>
          {rows.length === 0 && <Quiet>{tx("This client has no key yet, so its platform cannot send recordings.")}</Quiet>}
          {rows.map((row) => (
            <Row key={row.id} cols={COLS} className="min-h-14">
              <Cell><Mono className="text-[13px] text-t1">{`${row.prefix}…`}</Mono></Cell>
              <Cell><span className="truncate text-[13px] text-t2">{row.label || "—"}</span></Cell>
              <Cell><span className={small}>{day(row.created_at)}</span></Cell>
              <Cell><span className={small}>{day(row.last_used_at)}</span></Cell>
              <Cell><StatusBadge dot tone={row.revoked_at ? "neutral" : "ok"}>{tx(row.revoked_at ? "Revoked" : "Working")}</StatusBadge></Cell>
              <Cell className="justify-end">{!row.revoked_at && <ManageButton allowed={allowed} variant="ghost" onClick={() => setRevoking(row)}>{tx("Revoke")}</ManageButton>}</Cell>
            </Row>
          ))}
        </Table>
      )}
      <Note>{tx("To change a key without a stop: make a new one, put it on the client's server, check that it is used, then revoke the old one.")}</Note>
      {adding && <NewKey client={client} onClose={() => setAdding(false)} />}
      {revoking && <RevokeKey client={client} row={revoking} last={live === 1} onClose={() => setRevoking(null)} />}
    </Card>
  );
}

function NewKey({ client, onClose }: { client: AiClientRef; onClose: () => void }) {
  const { tx } = useAiText();
  const [issue, state] = useIssueAiKeyMutation();
  const [label, setLabel] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const field = useId();

  async function make() {
    setProblem(null);
    const result = await issue({ client: client.id, label: label.trim() });
    if (result.error) setProblem((result.error as { code?: string }).code === "outcome_unknown" ? "The answer was lost. If a new key shows in the list, revoke it and make another." : refusal(result.error));
  }

  if (state.data) return <ShowKey client={client} issued={state.data} onDone={() => { state.reset(); onClose(); }} />;
  return (
    <Modal open onClose={onClose} title={tx("New key for {name}", { name: client.name })} description={tx("The key is shown once, right after you type your code. Have the client's server settings open before you start.")}>
      <div className="flex flex-col gap-1.5"><FieldLabel htmlFor={field}>{tx("A name for the key (optional)")}</FieldLabel><UnitInput id={field} unit="" maxLength={100} value={label} onChange={(event) => setLabel(event.target.value)} /></div>
      <Problem>{problem && tx(problem)}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
        <Button size="large" loading={state.isLoading} onClick={() => void make()}>{tx("Make the key")}</Button>
      </div>
    </Modal>
  );
}

/** The only time the whole key is on a screen. A click beside the dialog does not lose it. */
function ShowKey({ client, issued, onDone }: { client: AiClientRef; issued: AiIssuedKey; onDone: () => void }) {
  const { tx } = useAiText();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(issued.key);
      setCopied(true);
    } catch {
      toast.error(tx("Could not copy. Select the key and copy it by hand."));
    }
  }

  return (
    <Modal open mustChoose onClose={onDone} title={tx("The key of {name}", { name: client.name })} description={tx("Copy it now: it cannot be shown again. Put it on the client's server as AISR_API_KEY. Do not send it in a chat or an email.")}>
      <code dir="ltr" aria-label={tx("New key")} className="block select-all break-all rounded-lg border border-line bg-track px-3.5 py-3 font-mono text-[13px] leading-[1.6] text-t1">{issued.key}</code>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={() => void copy()}>{copied ? <Check aria-hidden="true" strokeWidth={1.75} className="size-3.5" /> : <Copy aria-hidden="true" strokeWidth={1.75} className="size-3.5" />}{tx(copied ? "Copied" : "Copy")}</Button>
        <Button size="large" onClick={onDone}>{tx("I have put it on the server")}</Button>
      </div>
    </Modal>
  );
}

function RevokeKey({ client, row, last, onClose }: { client: AiClientRef; row: AiKey; last: boolean; onClose: () => void }) {
  const { tx } = useAiText();
  const [revoke, state] = useRevokeAiKeyMutation();
  const [problem, setProblem] = useState<string | null>(null);

  async function run() {
    const result = await revoke({ client: client.id, key: row.id });
    if (result.error) return setProblem(refusal(result.error));
    toast.success(tx("Key revoked."));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={tx("Revoke this key?")} description={tx(last ? "This is the only working key of {name}. Its platform stops sending recordings at once, until you put a new key on its server." : "If the server of {name} still uses this key, its platform stops sending recordings at once.", { name: client.name })}>
      <Mono className="text-[13px] text-t2">{`${row.prefix}…${row.label ? ` · ${row.label}` : ""}`}</Mono>
      <Problem>{problem && tx(problem)}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
        <Button variant="dangerConfirm" size="large" loading={state.isLoading} onClick={() => void run()}>{tx("Revoke key")}</Button>
      </div>
    </Modal>
  );
}
