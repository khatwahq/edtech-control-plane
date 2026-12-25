import { Lock } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";

import { amountDigits, parseAmount } from "./format";
import { AI_COSTS, AI_MANAGE, type AiProvider, type AiProviderId, type AiWallets, useGetAiProvidersQuery, useGetAiWalletsQuery, useSetAiBudgetMutation, useTestAiProviderMutation } from "./khatwaAiApi";
import { refusal, useAiText } from "./text";
import { Amount, Card, FieldLabel, ManageButton, Mono, NotConnected, Note, Problem, ReadState, ShownValue, UnitInput } from "./ui";
import { BalanceStrip, CashCard, WalletBlock } from "./Wallets";

const NAME: Record<AiProviderId, string> = { azure_speech: "Azure Speech", anthropic: "Claude (Anthropic)", deepseek: "DeepSeek", openai: "OpenAI" };
/** The board's order; a provider that is not in it comes after, as the service lists it. */
const ORDER: AiProviderId[] = ["azure_speech", "anthropic", "deepseek", "openai"];
const place = (id: AiProviderId) => (ORDER.includes(id) ? ORDER.indexOf(id) : ORDER.length);
const STATUS: Record<AiProvider["status"], { tone: BadgeTone; label: string }> = {
  connected: { tone: "ok", label: "Connected" },
  failing: { tone: "bad", label: "Not connected" },
  not_configured: { tone: "neutral", label: "Not set up" },
  unknown: { tone: "neutral", label: "Unknown" },
};
const ROLE = { primary: "Primary", fallback: "Fallback", off: "Not in use" } as const;
const NO_COST = {
  unsplit: "some attempts have no split by provider",
  not_reported: "the AI service does not report it yet",
  unavailable: "it could not be read now",
} as const;
const SERVER_STATUS = { healthy: { tone: "ok", label: "Healthy" }, failing: { tone: "bad", label: "Needs attention" }, unknown: { tone: "neutral", label: "Unknown" } } as const;
/** The names people use; anything else is shown as the service gives it. */
const REGION: Record<string, string> = { southafricanorth: "South Africa North" };
const MODEL: Record<string, string> = { "claude-haiku-5-5": "Haiku 5.5" };

export function ProvidersTab() {
  const { tx } = useAiText();
  const query = useGetAiProvidersQuery();
  const wallets = useGetAiWalletsQuery(undefined, { skip: !hasPermission(useMe(), AI_COSTS) });
  if (!query.data) return <ReadState error={query.error} retry={() => void query.refetch()} />;
  if (!query.data.enabled) return <NotConnected />;
  const { providers, server } = query.data;
  const health = SERVER_STATUS[server.status];
  return (
    <>
    {wallets.data?.enabled && <BalanceStrip wallets={wallets.data} names={NAME} />}
    <div className="grid grid-cols-1 items-start gap-6 min-[1400px]:grid-cols-[minmax(0,1fr)_380px]">
      <div className="flex min-w-0 flex-col gap-5">
        {wallets.error && !wallets.data && <WalletsProblem retry={() => void wallets.refetch()} />}
        {[...providers].sort((a, b) => place(a.id) - place(b.id)).map((provider) => <ProviderCard key={provider.id} provider={provider} wallets={wallets.data} />)}
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <OrderCard providers={providers} />
        <CashCard />
        <Card title={tx("Khatwa AI server")}>
          <dl className="m-0 flex flex-col">
            <Line first label={tx("Status")}><StatusBadge dot tone={health.tone}>{tx(health.label)}</StatusBadge></Line>
            <Line label={tx("Hosting")}><Strong>{tx("Own separate VPS")}</Strong></Line>
            <Line label={tx("Cost")}><Amount micro={server.month_cost_micro} currency="USD" suffix={tx("/ mo")} className="text-[13px] font-medium text-t1" /></Line>
            <Line label={tx("Recordings")}><Strong>{tx("Stored on this server")}</Strong></Line>
          </dl>
        </Card>
        <Card title={tx("Budget alerts")}>
          <span className="text-[12.5px] leading-[1.7] text-t2 ar:text-[13px]">{tx("The panel warns you in the Inbox when this month cost at a provider passes its budget. It does not stop the service.")}</span>
        </Card>
        <Note>{tx("The service can add another provider later, for example our own GPU engine, without changing the LMS.")}</Note>
      </div>
    </div>
    </>
  );
}

function Line({ label, first, children }: { label: string; first?: boolean; children: ReactNode }) {
  return (
    <div className={`flex items-center gap-3 ${first ? "min-h-[38px]" : "min-h-[39px] border-t border-line"}`}>
      <dt className="w-[120px] flex-none text-[12.5px] text-t3 ar:text-[13px]">{label}</dt>
      <dd className="m-0 inline-flex min-w-0 items-center">{children}</dd>
    </div>
  );
}

function Strong({ children }: { children: ReactNode }) {
  return <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{children}</span>;
}

/** Who writes the feedback text first, and who takes over when it fails. Changing it waits for the API. */
function OrderCard({ providers }: { providers: AiProvider[] }) {
  const { tx } = useAiText();
  const writers = (["primary", "fallback"] as const).flatMap((role) => providers.filter((row) => row.role === role));
  if (writers[0]?.role !== "primary") return null; // the service did not say: no order is claimed
  const names = [...writers.map((row) => ({ name: NAME[row.id], role: tx(ROLE[row.role!]) })), { name: tx("Ready-made text"), role: tx(writers.length === 1 ? "When it fails" : writers.length === 2 ? "When both fail" : "When all fail") }];
  return (
    <Card title={tx("Primary provider")} action={<TooltipProvider delayDuration={150}><Tooltip content={tx("Soon")}><span tabIndex={0} className="inline-flex items-center gap-2"><StatusBadge className="h-[22px]">{tx("Soon")}</StatusBadge><Button size="compact" variant="secondary" disabled>{tx("Change")}</Button></span></Tooltip></TooltipProvider>}>
      <ol aria-label={tx("Order for the feedback text")} className="m-0 flex list-none flex-col p-0">
        {names.map((row, index) => (
          <li key={row.name} className={`flex min-h-[38px] items-center gap-2.5 ${index ? "border-t border-line" : ""}`}>
            <Mono className="w-4 text-[12.5px] text-t3">{index + 1}</Mono><Strong>{row.name}</Strong><span className="ms-auto text-[12.5px] text-t3">{row.role}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}

/** The balances failed to load; the cards under it still work. */
function WalletsProblem({ retry }: { retry: () => void }) {
  const { tx } = useAiText();
  return <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] text-t2">{tx("The balances could not be loaded.")}<Button size="compact" variant="secondary" className="ms-auto" onClick={retry}>{tx("Try again")}</Button></div>;
}

function ProviderCard({ provider, wallets }: { provider: AiProvider; wallets?: AiWallets }) {
  const { tx } = useAiText();
  const me = useMe();
  const manages = hasPermission(me, AI_MANAGE);
  const [test, testing] = useTestAiProviderMutation();
  const speech = provider.id === "azure_speech";
  const status = STATUS[provider.status];
  const wallet = wallets?.enabled ? wallets.providers.find((row) => row.id === provider.id) : undefined;
  const code = "text-[12.5px] text-t2";

  async function run() {
    const result = await test(provider.id);
    if (result.error) toast.error(tx(refusal(result.error)));
    else if (result.data.code === "waiting") toast.info(tx("Azure's free tier has no place or minutes now. This is not a fault."));
    else if (result.data.status === "connected") toast.success(tx("The connection works."));
    else toast.error(tx("The connection failed."));
  }

  return (
    <Card title={NAME[provider.id]} action={(
      <>
        {provider.role && <StatusBadge className="h-[22px]" tone={provider.role === "primary" ? "blue" : "neutral"}>{tx(ROLE[provider.role])}</StatusBadge>}
        <StatusBadge className="h-[22px]"><Lock aria-hidden="true" strokeWidth={1.75} className="size-[11px]" />{tx("Owners only")}</StatusBadge>
      </>
    )}>
      <dl className="m-0 flex flex-col">
        <Line first label={tx("Status")}><StatusBadge dot tone={status.tone}>{tx(status.label)}</StatusBadge></Line>
        <Line label={tx("Used for")}><Strong>{tx(speech ? "Pronunciation scores" : "Arabic feedback text")}</Strong></Line>
        <Line label={tx("Region")}>{provider.region ? <Mono className={code}>{REGION[provider.region] ?? provider.region}</Mono> : "—"}</Line>
        {speech
          ? <Line label={tx("Service")}><Mono className={code}>{provider.prosody ? "Speech to Text + prosody" : "Speech to Text"}</Mono></Line>
          : <Line label={tx("Model")}>{provider.model ? <Mono className={code}>{MODEL[provider.model] ?? provider.model}</Mono> : "—"}</Line>}
      </dl>
      {wallet && wallets && <WalletBlock wallet={wallet} wallets={wallets} name={NAME[provider.id]} />}
      <div className="flex flex-col gap-3 border-t border-line pt-3.5">
        <div className="flex flex-col gap-1.5">
          <span className="text-[12.5px] font-medium text-t2">{tx("API key")}</span>
          <ShownValue icon={<Lock aria-hidden="true" strokeWidth={1.75} className="size-[13px] text-t3" />}>
            {tx(provider.key.configured === null ? "Unknown" : provider.key.configured ? "Set on the AI server" : "Not set on the AI server")}{provider.key.configured && provider.key.last4 && <Mono className="ms-2 text-t3">•••• {provider.key.last4}</Mono>}
          </ShownValue>
          <span className="text-[12px] leading-[1.5] text-t3">{tx("The owner sets keys on the AI server. The panel never shows or stores them.")}</span>
        </div>
        <div className="flex gap-2"><ManageButton allowed={manages} variant="secondary" loading={testing.isLoading} onClick={() => void run()}>{tx("Test connection")}</ManageButton></div>
        {/* a new version means the budget was saved here or changed elsewhere: the field starts again from it */}
        <Budget key={provider.version} provider={provider} manages={manages} shown={hasPermission(me, AI_COSTS)} spendShown={Boolean(wallet) && wallet?.spend_month_micro !== null} />
      </div>
    </Card>
  );
}

function Budget({ provider, manages, shown, spendShown }: { provider: AiProvider; manages: boolean; shown: boolean; /** the month's spend is already on the card */ spendShown: boolean }) {
  const { tx } = useAiText();
  const field = useId();
  const saved = provider.budget_micro === null ? "" : amountDigits(provider.budget_micro);
  const [value, setValue] = useState(saved);
  const [problem, setProblem] = useState<string | null>(null);
  const [save, state] = useSetAiBudgetMutation();

  async function submit() {
    const budget = value.trim() ? parseAmount(value) : null;
    if (value.trim() && !budget) return setProblem("Write an amount, like 300, or leave it empty for no alert.");
    setProblem(null);
    const result = await save({ provider: provider.id, budget_micro: budget, version: provider.version });
    if (result.error) return setProblem(refusal(result.error));
    toast.success(tx("Budget saved."));
  }

  return (
    <div className="flex flex-col gap-1.5">
      <FieldLabel htmlFor={field}>{tx("Monthly budget alert")}</FieldLabel>
      {!shown ? <span className="text-[12.5px] text-t3">{tx("Hidden for your role")}</span> : (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
          <UnitInput id={field} inputMode="decimal" unit="USD" className="w-[180px]" value={value} readOnly={!manages} invalid={Boolean(problem)} onChange={(event) => setValue(event.target.value)} />
          {manages && value !== saved && <ManageButton allowed type="submit" loading={state.isLoading}>{tx("Save")}</ManageButton>}
          {!spendShown && <span className="ms-1 inline-flex items-center gap-1.5 text-[12.5px] text-t3">
            {tx("This month:")} <Amount micro={provider.month_cost_micro} currency="USD" className="text-[12.5px] text-t2" />
            {provider.month_cost_micro === null && provider.month_cost_reason && <span>({tx(NO_COST[provider.month_cost_reason])})</span>}
          </span>}
          {provider.over_budget && <StatusBadge dot className="h-[22px]" tone="bad">{tx("Over budget")}</StatusBadge>}
        </form>
      )}
      <Problem>{problem && tx(problem)}</Problem>
    </div>
  );
}
