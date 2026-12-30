import { Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";
import { formatInstantDayShort } from "@/lib/datetime";

import { AddClientDialog } from "./AddClientDialog";
import { AI_COSTS, AI_MANAGE, type AiClient, type AiProvider, type AiProviders, type AiRequest, useDecideAiRequestMutation, useGetAiOverviewQuery, useGetAiProvidersQuery, useGetAiRequestsQuery, useSetAiProsodyMutation } from "./khatwaAiApi";
import { ClientKeys } from "./ClientKeys";
import { EditClientDialog } from "./EditClientDialog";
import { dayWords, minutes, usedPercent } from "./format";
import { Packs } from "./Packs";
import { refusal, type Tx, useAiText, useAmountText } from "./text";
import { Card, Cell, ClientName, Kpis, ManageButton, Meter, Modal, MoneyAmount, Mono, NotConnected, Note, Quiet, ReadState, Row, Table } from "./ui";

/** In a narrow place a request is a small block: client and pack, date and pool, then its buttons on a line of their own. */
const REQUEST_COLS = "grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,.9fr)_minmax(0,1.1fr)_190px] @max-[720px]:grid-cols-2";
const REQUEST_ROW = "min-h-[50px] @max-[720px]:gap-y-2 @max-[720px]:py-3";
const REQUEST_ACTIONS = "justify-end @max-[720px]:col-span-2";
const CLIENT_COLS = "grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_100px_minmax(0,1.3fr)_90px_150px_96px]";

/** A client's one status: what needs a person first. */
function statusOf(row: AiClient): { tone: BadgeTone; label: string } {
  const percent = usedPercent(row.used_ms, row.limit_ms);
  if (row.status === "suspended") return { tone: "neutral", label: "Suspended" };
  if (row.pending_requests) return { tone: "warn", label: "Request pending" };
  if (percent === null || row.status === null) return { tone: "neutral", label: "Unknown" };
  if (percent >= 100) return { tone: "bad", label: "Pool used up" };
  if (percent >= 80) return { tone: "warn", label: "Running low" };
  return { tone: "ok", label: "Healthy" };
}

/** Healthy only when every provider in use answered well; unknown when the AI service cannot say. */
function health(data: AiProviders | undefined): boolean | null {
  const used = data?.providers.filter((row) => row.role !== "off") ?? [];
  if (!used.length) return null;
  if (used.some((row) => row.status === "failing" || row.status === "not_configured")) return false;
  return used.every((row) => row.status === "connected") ? true : null;
}

function providersWord(healthy: boolean | null): string {
  return healthy === null ? "Unknown" : healthy ? "Healthy · all" : "Needs attention";
}

export function ClientsTab() {
  const { tx, language } = useAiText();
  const manages = hasPermission(useMe(), AI_MANAGE);
  const overview = useGetAiOverviewQuery();
  const requests = useGetAiRequestsQuery("pending");
  const approved = useGetAiRequestsQuery("approved");
  const providers = useGetAiProvidersQuery();
  const [adding, setAdding] = useState(false);

  if (!overview.data) return <ReadState error={overview.error} retry={() => void overview.refetch()} />;
  if (!overview.data.enabled) return <NotConnected />;
  const { clients, totals } = overview.data;
  const healthy = health(providers.data);
  const waiting = requests.data?.results;
  const unbilled = (approved.data?.results ?? []).filter((row) => row.invoice_item === "missing" || row.invoice_item === "waiting_contract");

  return (
    <>
      <Kpis items={[
        { label: tx("Active clients"), value: totals.active_clients ?? "—", sub: tx("all on Azure + Claude") },
        { label: tx("Minutes used"), value: totals.used_ms === null ? "—" : minutes(totals.used_ms), sub: tx("of {n} in pools this month", { n: totals.pool_ms === null ? "—" : minutes(totals.pool_ms) }) },
        { label: tx("Pending requests"), value: waiting ? waiting.length : "—", sub: waiting?.length ? tx("need your approval") : waiting ? tx("nothing waiting") : "—", tone: waiting?.length ? "warn" : undefined },
        { label: tx("Providers"), value: tx(providersWord(healthy)), sub: "Azure · Claude · DeepSeek", tone: healthy ? "ok" : healthy === false ? "warn" : undefined },
      ]} />

      <Card title={tx("Pending minute requests")}>
        {!waiting ? <ReadState error={requests.error} retry={() => void requests.refetch()} /> : (
          <Table label={tx("Pending minute requests")} cols={REQUEST_COLS} heads={[tx("Client"), tx("Pack"), tx("Requested"), tx("Pool now"), ""]}>
            {waiting.length === 0 && <Quiet>{tx("No requests are waiting.")}</Quiet>}
            {waiting.map((row) => <RequestRow key={row.id} row={row} manages={manages} tx={tx} language={language} />)}
            {unbilled.length > 0 && <p className="m-0 border-t border-line px-4 pb-1 pt-3 text-[12px] font-medium text-t3">{tx("Already approved, price not invoiced yet")}</p>}
            {unbilled.map((row) => <UnbilledRow key={row.id} row={row} manages={manages} />)}
          </Table>
        )}
        <Note>{tx("Approving adds the minutes to the pool right away and puts the pack price on the client's next invoice. Nobody is charged automatically.")}</Note>
      </Card>

      <Card title={tx("Clients: subscription, pool and usage")}
        action={<ManageButton allowed={manages} variant="secondary" onClick={() => setAdding(true)}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add client")}</ManageButton>}>
        <Table label={tx("Clients: subscription, pool and usage")} cols={CLIENT_COLS} width="min-w-[920px]" heads={[tx("Client"), tx("Subscription"), tx("Pool (min)"), tx("Used this month"), tx("Renews"), tx("Status"), ""]}>
          {clients.length === 0 && <Quiet>{tx("No client uses the AI Speaking Reviewer yet.")}</Quiet>}
          {clients.map((row) => <ClientRow key={row.client.id} row={row} manages={manages} />)}
        </Table>
      </Card>

      <Prosody clients={clients} azure={providers.data?.providers.find((row) => row.id === "azure_speech")} manages={manages} />
      <Packs clients={clients.map((row) => row.client)} manages={manages} />
      <ClientKeys clients={clients.map((row) => row.client)} />
      {adding && <AddClientDialog clients={clients} onClose={() => setAdding(false)} />}
    </>
  );
}

function RequestRow({ row, manages, tx, language }: { row: AiRequest; manages: boolean; tx: Tx; language: "en" | "ar" }) {
  const [decide, state] = useDecideAiRequestMutation();
  const [chosen, setChosen] = useState<"approve" | "reject" | null>(null);
  const [asking, setAsking] = useState(false);
  const percent = usedPercent(row.used_ms, row.limit_ms);
  const small = "text-[12px] text-t3 ar:font-sans ar:text-[12.5px]";

  async function run(decision: "approve" | "reject") {
    setAsking(false);
    setChosen(decision);
    const result = await decide({ id: row.id, decision });
    if (result.error) toast.error(tx(refusal(result.error)));
    else if (decision === "reject") toast.success(tx("Request declined."));
    else if (result.data?.invoice_item === "failed") toast.error(tx("The minutes are in the pool, but the price did not reach the invoice. Use “Add to the invoice” in this list."));
    else if (result.data?.invoice_item === "added") toast.success(tx("Request approved. The minutes are in the pool and the price is on the next invoice."));
    else if (result.data?.invoice_item === "waiting_contract") toast.success(tx("The minutes are in the pool. The price will be invoiced once the client has a contract."));
    else if (result.data?.invoice_item === "reversed") toast.error(tx("Finance cancelled this charge, so it is not invoiced again."));
    else if (result.data?.invoice_item === "no_price") toast.success(tx("The minutes are in the pool. The pack has no price, so nothing went on the invoice."));
    else toast.success(tx("The minutes are in the pool. We could not tell whether the price is on an invoice, so check before you bill it."));
  }

  return (
    <Row cols={REQUEST_COLS} className={REQUEST_ROW}>
      <Cell><ClientName>{row.client?.name ?? tx("Unknown")}</ClientName></Cell>
      <PackCell row={row} />
      <Cell><span className={`font-mono ${small}`}>{dayWords(formatInstantDayShort(row.created_at), language)}</span></Cell>
      <Cell><span className={`font-mono ${small}`}>{percent === null ? "—" : tx("pool {p} used", { p: language === "ar" ? `\u2066${percent}%\u2069` : `${percent}%` })}</span></Cell>
      <Cell className={`gap-2 ${REQUEST_ACTIONS}`}>
        <ManageButton allowed={manages} variant="ghost" loading={state.isLoading && chosen === "reject"} disabled={state.isLoading} onClick={() => void run("reject")}>{tx("Decline")}</ManageButton>
        <ManageButton allowed={manages} loading={state.isLoading && chosen === "approve"} disabled={state.isLoading} onClick={() => setAsking(true)}>{tx("Approve")}</ManageButton>
      </Cell>
      {asking && <ConfirmCharge row={row} title={tx("Approve the extra minutes?")} action={tx("Approve")} onClose={() => setAsking(false)} onConfirm={() => void run("approve")}
        text={tx(row.price ? "The minutes go into the pool right away, and this price goes on the client's next invoice. Without a contract in force, it waits for one." : "The minutes go into the pool right away.")} />}
    </Row>
  );
}

/** The price of a request in words, when there is no amount to show: hidden from this person, or the pack has none. */
function usePriceWords() {
  const { tx } = useAiText();
  const me = useMe();
  return tx(hasPermission(me, AI_MANAGE) || hasPermission(me, AI_COSTS) ? "no price" : "price hidden for your role");
}

function PackCell({ row }: { row: AiRequest }) {
  const { tx } = useAiText();
  const none = usePriceWords();
  return (
    <Cell className="flex-wrap items-baseline gap-x-[5px]">
      <Mono className="text-[13px] font-medium text-t1">+{minutes(row.duration_ms)}</Mono><span className="text-[12px] text-t3 ar:text-[12.5px]">{tx("min")}</span>
      <span className="text-[12px] text-t3 ar:text-[12.5px]">· {row.price ? <MoneyAmount money={row.price} className="text-[12px] text-t2" /> : none}</span>
    </Cell>
  );
}

/** Asks before a client is charged: who, how many minutes, and how much. The authenticator code comes after it. */
function ConfirmCharge({ row, title, text, action, onClose, onConfirm }: { row: AiRequest; title: string; text: string; action: string; onClose: () => void; onConfirm: () => void }) {
  const { tx } = useAiText();
  const none = usePriceWords();
  const line = "flex items-center justify-between gap-3 py-2 text-[13px]";
  return (
    <Modal open onClose={onClose} title={title} description={text}>
      <dl className="m-0 divide-y divide-line border-y border-line">
        <div className={line}><dt className="text-t3">{tx("Client")}</dt><dd className="m-0 font-medium text-t1">{row.client?.name ?? tx("Unknown")}</dd></div>
        <div className={line}><dt className="text-t3">{tx("Minutes")}</dt><dd className="m-0 text-t1"><Mono>{minutes(row.duration_ms)}</Mono></dd></div>
        <div className={line}><dt className="text-t3">{tx("Price")}</dt><dd className="m-0 text-t1">{row.price ? <MoneyAmount money={row.price} className="text-[14px] font-semibold" /> : none}</dd></div>
      </dl>
      <div className="flex justify-end gap-2"><Button variant="ghost" size="compact" onClick={onClose}>{tx("Cancel")}</Button><Button size="compact" onClick={onConfirm}>{action}</Button></div>
    </Modal>
  );
}

/** An approved request whose price is not invoiced: it never reached the invoice (add it), or it waits for a contract. */
function UnbilledRow({ row, manages }: { row: AiRequest; manages: boolean }) {
  const { tx, language } = useAiText();
  const [decide, state] = useDecideAiRequestMutation();
  const [asking, setAsking] = useState(false);

  async function add() {
    setAsking(false);
    const result = await decide({ id: row.id, decision: "approve" });
    if (result.error) toast.error(tx(refusal(result.error)));
    else if (result.data?.invoice_item === "added") toast.success(tx("The price is on the client's next invoice."));
    else if (result.data?.invoice_item === "waiting_contract") toast.success(tx("The price will be invoiced once the client has a contract."));
    else if (result.data?.invoice_item === "reversed") toast.error(tx("Finance cancelled this charge, so it is not invoiced again."));
    else if (result.data?.invoice_item === "failed") toast.error(tx("The price did not reach the invoice. Try again."));
    else toast.error(tx("We could not tell whether the price is on an invoice, so check before you bill it."));
  }

  return (
    <Row cols={REQUEST_COLS} className={REQUEST_ROW}>
      <Cell><ClientName>{row.client?.name ?? tx("Unknown")}</ClientName></Cell>
      <PackCell row={row} />
      <Cell><span className="font-mono text-[12px] text-t3 ar:font-sans ar:text-[12.5px]">{dayWords(formatInstantDayShort(row.created_at), language)}</span></Cell>
      <Cell className="@max-[720px]:col-span-2"><StatusBadge dot tone="warn">{tx(row.invoice_item === "missing" ? "Approved, not on the invoice" : "Approved, waiting for a contract")}</StatusBadge></Cell>
      <Cell className={row.invoice_item === "missing" ? REQUEST_ACTIONS : "@max-[720px]:hidden"}>{row.invoice_item === "missing" && <ManageButton allowed={manages} variant="secondary" loading={state.isLoading} onClick={() => setAsking(true)}>{tx("Add to the invoice")}</ManageButton>}</Cell>
      {asking && <ConfirmCharge row={row} title={tx("Add the price to the invoice?")} action={tx("Add to the invoice")} onClose={() => setAsking(false)} onConfirm={() => void add()}
        text={tx("The client already has the minutes. If you billed them by hand, do not add the price: they would pay twice.")} />}
    </Row>
  );
}

const PROSODY = "Pronunciation + rhythm and intonation (Prosody)";

/** Which clients also get rhythm and intonation scored, with what it costs us and what it does to their scores. */
function Prosody({ clients, azure, manages }: { clients: AiClient[]; azure: AiProvider | undefined; manages: boolean }) {
  const { tx, language } = useAiText();
  const amount = useAmountText();
  const extra = azure?.prosody_extra_micro_per_hour;
  const accents = new Intl.DisplayNames([language === "ar" ? "ar" : "en"], { type: "language" });
  const list = (azure?.prosody_locales ?? []).map((code) => accents.of(code) ?? code).join(language === "ar" ? "، " : ", ");
  if (!clients.length) return null;
  return (
    <Card title={tx(PROSODY)}>
      <ul className="m-0 list-none divide-y divide-line rounded-xl border border-line p-0">
        {clients.map((row) => <ProsodyRow key={row.client.id} row={row} manages={manages} />)}
      </ul>
      <Note>
        {[tx("With prosody, the overall score includes rhythm and intonation, so scores from before and after are not comparable. It applies to new attempts only."),
          typeof extra === "number" && tx("It adds {n} to our cost for each hour of audio.", { n: amount(extra, "USD") }), list && tx("Azure scores it only for: {list}.", { list })].filter(Boolean).join(" ")}
      </Note>
    </Card>
  );
}

function ProsodyRow({ row, manages }: { row: AiClient; manages: boolean }) {
  const { tx } = useAiText();
  const [save, state] = useSetAiProsodyMutation();
  const on = row.prosody_enabled ?? null;

  async function set(next: boolean) {
    const result = await save({ client: row.client.id, prosody_enabled: next });
    if (result.error) toast.error(tx(refusal(result.error)));
    else toast.success(tx(next ? "Prosody is on for {name}." : "Prosody is off for {name}.", { name: row.client.name }));
  }

  return (
    <li className="flex min-h-[50px] items-center gap-3 px-4 py-2.5">
      <div className="flex min-w-0 flex-1 flex-col gap-0.5 sm:flex-row sm:items-center sm:gap-3">
        <ClientName>{row.client.name}</ClientName>
        <span className="text-[12.5px] text-t3 sm:ms-auto">{tx(on === null ? "Not on this AI server yet" : on ? "On: rhythm and intonation too" : "Off: pronunciation only")}</span>
      </div>
      <Switch aria-label={`${tx(PROSODY)}: ${row.client.name}`} checked={on === true} disabled={on === null || !manages || state.isLoading} title={manages ? undefined : tx("Not allowed for your role")}
        onCheckedChange={(next) => void set(next)} />
    </li>
  );
}

function ClientRow({ row, manages }: { row: AiClient; manages: boolean }) {
  const { tx } = useAiText();
  const [editing, setEditing] = useState(false);
  const percent = usedPercent(row.used_ms, row.limit_ms);
  const status = statusOf(row);
  return (
    <Row cols={CLIENT_COLS} className="min-h-[62px]">
      <Cell><ClientName>{row.client.name}</ClientName></Cell>
      <Cell className="flex-col !items-start gap-px">
        <span className="text-[13.5px] text-t2 ar:text-[14px]">{tx(row.plan.kind === null ? "No plan yet · control" : row.plan.kind === "standard" ? "Teacher" : "Custom")}</span>
        {row.plan.kind && <MoneyAmount money={row.plan.price} suffix={tx("/ mo")} className="text-[12px] text-t3" />}
      </Cell>
      <Cell><Mono className="text-[13px] text-t2">{row.limit_ms === null ? "—" : minutes(row.limit_ms)}</Mono></Cell>
      <Cell className="flex-col !items-stretch gap-[5px]">
        <Meter percent={percent ?? 0} label={tx("Used this month")} />
        <span><Mono className="text-[12px] text-t2">{row.used_ms === null ? "—" : minutes(row.used_ms)}</Mono>{percent !== null && <span className="text-[12px] text-t3 ar:text-[12.5px]"> · {percent}%</span>}</span>
      </Cell>
      <Cell><span className="font-mono text-[12.5px] text-t2 ar:font-sans">{row.renews_on ? tx("day {n}", { n: Number(row.renews_on.slice(8, 10)) }) : "—"}</span></Cell>
      <Cell><StatusBadge tone={status.tone} dot>{tx(status.label)}</StatusBadge></Cell>
      <Cell className="justify-end">
        <ManageButton allowed={manages} variant="ghost" aria-label={`${tx("Edit")}: ${row.client.name}`} onClick={() => setEditing(true)}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Edit")}</ManageButton>
      </Cell>
      {editing && <EditClientDialog row={row} onClose={() => setEditing(false)} />}
    </Row>
  );
}
