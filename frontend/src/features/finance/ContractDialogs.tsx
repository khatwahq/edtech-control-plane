import { FilePlus2, SquarePlus, TriangleAlert } from "lucide-react";
import { type FormEvent, useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { FieldPair, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { ASK_CURRENCY, useAmountCurrency } from "@/features/catalogs/amountCurrency";
import { useCurrencies } from "@/features/catalogs/currencies";
import { StatusBadge } from "@/components/ui/status-badge";
import { useGetClientsQuery } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { ContractPlanField, type PlanChoice } from "./ContractPlanField";
import { ClientCurrenciesNote } from "./ClientCurrenciesNote";
import { useClientCurrencies } from "./clientCurrencies";
import { CurrencyField } from "./CurrencyField";
import { financeErrorText, isStale } from "./codes";
import {
  type Contract, type TermsChoice, type VersionInput, clientContractsPath, useAddContractVersionMutation, useCreateContractMutation,
  useGetFinanceSettingsQuery,
} from "./financeApi";
import { BILLING_PERIOD_TEXT, CONTRACT_MODELS, CURRENCY_RE, MODEL_TEXT, amountText, parseAmount } from "./format";
import { TermsFields, TermsSummary } from "./Terms";
import { usePlanPackages } from "./planPackages";
import { type TermsDraft, readTerms, toTermsDraft } from "./termsDraft";
import { useFinanceText } from "./text";

type Commission = "" | "settings" | "custom" | "none";

interface Draft extends PlanChoice {
  client: string;
  number: string;
  starts_on: string;
  fee: string;
  currency: string;
  signed_on: string;
  commission: Commission;
  terms: TermsDraft;
}

/** A new version starts from the newest one's plan, fee and currency (the person changes what changed); its commission
 * terms are chosen anew: copied from the Settings, typed here, or none. A fixed amount per order is kept as the typed
 * terms' start, since it stands only in the contract and would else be lost. */
function toDraft(contract?: Contract, client = ""): Draft {
  const newest = contract?.versions.at(-1);
  const currency = newest?.currency ?? ""; // a first version: the company's default, until one is picked
  const before = newest?.commission_terms;
  return {
    client,
    number: "",
    starts_on: "",
    plan: newest?.plan ?? "",
    package: newest?.package ?? null,
    fee: amountText(newest?.base_fee_minor, currency),
    currency,
    signed_on: "",
    commission: "",
    terms: toTermsDraft(before?.model === "per_order" ? { ...before, model: "per_order" } : null),
  };
}

function readDraft(draft: Draft, needsClient: boolean, needsNumber: boolean, typesPlan: boolean) {
  const errors: Record<string, string> = {};
  if (needsClient && !draft.client) errors.client = "Choose the client.";
  if (needsNumber && !draft.number.trim()) errors.number = "Give the contract's number.";
  if (!draft.starts_on) errors.starts_on = "Choose the day this version starts.";
  if (!draft.plan.trim()) errors.plan = typesPlan ? "Write the plan's name." : "Choose the plan";
  const currency = draft.currency.trim();
  if (!currency) errors.currency = "Choose a currency.";
  else if (!CURRENCY_RE.test(currency)) errors.currency = "Give a currency as its three-letter ISO code, in capitals.";
  const fee = CURRENCY_RE.test(currency) ? parseAmount(draft.fee, currency) : { minor: null };
  if (fee.error) errors.fee = fee.error;
  let choice: TermsChoice = {};
  if (!draft.commission) errors.commission = "Choose the commission terms.";
  else if (draft.commission === "settings") choice = { commission_from_settings: true };
  else if (draft.commission === "custom") {
    const read = readTerms(draft.terms, currency, CONTRACT_MODELS);
    Object.assign(errors, read.errors);
    if (read.terms) choice = { commission_terms: { ...read.terms, base: "paid_orders", currency } };
  }
  const version: VersionInput = {
    starts_on: draft.starts_on,
    plan: draft.plan.trim(),
    ...(draft.package && { package: draft.package }),
    base_fee_minor: fee.minor,
    currency,
    billing_period: "month",
    signed_on: draft.signed_on || null,
  };
  return { errors, version, choice };
}

/** What a contract with a fixed amount per order has now (the amount, its minimum and cap) and the new version, as chosen, leaves out. */
function DroppedTerms({ contract, draft }: { contract?: Contract; draft: Draft }) {
  const { tx, money } = useFinanceText();
  const before = contract?.versions.at(-1)?.commission_terms;
  if (!draft.commission || before?.model !== "per_order") return null;
  let words: string;
  if (contract!.commission === "hidden") {
    // said even after a new amount is typed: a minimum or a cap this person cannot see may be lost with it
    words = tx("The version before takes a fixed amount for each paid order, and may have a minimum and a cap per month (hidden for your role). None of them is copied: this version has only what you give it here.");
  } else {
    const next = draft.commission === "custom" ? draft.terms : null;
    const perOrder = next?.model === "per_order";
    const kept = { fee: perOrder && next.perOrder.trim(), minimum: (perOrder || next?.model === "hybrid") && next.minimum.trim(), cap: perOrder && next.cap.trim() };
    const lost = [
      { label: "Amount per order", minor: before.per_order_minor, kept: kept.fee },
      { label: "Minimum per month", minor: before.minimum_minor, kept: kept.minimum },
      { label: "Cap per month", minor: before.cap_minor, kept: kept.cap },
    ].filter((term) => term.minor != null && !term.kept);
    if (!lost.length) return null;
    words = tx("The version before has these terms, and as chosen here this version will not: {list}.", { list: lost.map((term) => `${tx(term.label)} ${money(term.minor, before.currency)}`).join(" · ") });
  }
  return (
    <p role="status" className="m-0 flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" /><span>{words}</span>
    </p>
  );
}

function DefaultPreview() {
  const { tx } = useFinanceText();
  const { currentData: settings, error } = useGetFinanceSettingsQuery();
  if (error) return <FormError message={`${tx("Could not load the finance settings:")} ${tx(financeErrorText(error))}`} />;
  if (!settings) return null;
  const terms = settings.commission_terms;
  if (!terms) return <FormError message={tx("The finance settings have no default commission terms yet. Give this version its own terms, or none.")} />;
  return (
    <div className="rounded-lg border border-line bg-soft p-4" aria-label={tx("The default terms to copy")} role="group">
      <p className="mb-2 text-sm font-medium">{tx("The default to copy")}</p>
      {settings.commission === "hidden" ? (
        <dl className="divide-y divide-border text-sm">
          <div className="grid grid-cols-3 gap-2 py-2">
            <dt className="text-t3">{tx("Model")}</dt>
            <dd className="col-span-2">{tx(MODEL_TEXT[terms.model] ?? terms.model)}</dd>
          </div>
          <div className="grid grid-cols-3 gap-2 py-2">
            <dt className="text-t3">{tx("Rates and amounts")}</dt>
            <dd className="col-span-2 break-words text-t3">{tx("the default terms (hidden: needs clients.business_metrics)")}</dd>
          </div>
        </dl>
      ) : (
        <TermsSummary terms={{ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null }} currency={terms.currency} />
      )}
      {!terms.currency && <p className="mt-2 text-[12.5px] leading-[1.65] text-t3">{tx("Its amounts take this version's currency.")}</p>}
    </div>
  );
}

/** The client a new contract, invoice or payment is for (client readers only: the list is the client list). */
export function ClientPicker({ value, onChange, error }: { value: string; onChange: (value: string) => void; error?: string }) {
  const { tx } = useFinanceText();
  const clients = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 200 });
  const rows = clients.currentData?.results ?? [];
  return (
    <LabeledSelect required label={tx("Client")} value={value} onValueChange={onChange} error={error}
      options={[
        { value: "", label: clients.currentData ? tx("Choose a client") : tx("Loading clients…"), disabled: true },
        ...rows.map((client) => ({ value: client.id, label: client.name })),
      ]} />
  );
}

/** The fields the form shows a refusal under. */
const MARKED = ["client", "number", "starts_on", "plan", "base_fee_minor", "currency", "signed_on"];

/**
 * The contract form (design/finance.md §1.1): a new contract with its first version, or a new version of a contract.
 * Nothing recorded is ever edited: a change of terms is a new version from a later day. Saving asks for a fresh code
 * (step-up finance.contract); a version names the contract's version (409 stale_version: reloaded, try again).
 */
function ContractForm({ contract, clientId, pickClient, onDone }: {
  contract?: Contract;
  clientId?: string;
  pickClient?: boolean;
  onDone: (saved: Contract) => void;
}) {
  const { tx } = useFinanceText();
  const [typed, setDraft] = useState(() => toDraft(contract, clientId));
  // a client may have a contract in a currency it already deals in, hidden or not (its contracts' own among them)
  const dealtIn = useClientCurrencies(contract?.client.id ?? typed.client);
  const own = [...(contract?.versions.map((version) => version.currency) ?? []), ...dealtIn.codes];
  const list = useCurrencies(...own);
  const { terms } = typed;
  const inCurrency = useAmountCurrency({ list, amount: `${typed.fee}${terms.minimum}${terms.perOrder}${terms.cap}`, automatic: list.preselect, starts: typed.currency, pending: dealtIn.loading });
  const draft = { ...typed, currency: inCurrency.currency };
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [create, creating] = useCreateContractMutation();
  const [addVersion, adding] = useAddContractVersionMutation();
  const dispatch = useAppDispatch();
  const saving = creating.isLoading || adding.isLoading;
  const recorded = contract?.versions.at(-1);
  const packages = usePlanPackages(recorded);
  const fields = fieldErrors(error);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving || packages.off) return;
    setError(null);
    const { errors, version, choice } = readDraft(draft, !contract && Boolean(pickClient), !contract, packages.typed);
    setShown(errors);
    if (Object.keys(errors).length) return;
    const result = contract
      ? await addVersion({ id: contract.id, version: contract.version, ...version, ...choice })
      : await create({ client: draft.client, number: draft.number.trim(), first_version: version, ...choice });
    if (result.error) {
      setError(result.error);
      // someone else changed the contract meanwhile: reload it, so the next try names its new version
      if (isStale(result.error)) dispatch(api.util.invalidateTags(["Contracts"]));
      return;
    }
    toast.success(tx(contract ? "New version recorded." : "Contract recorded."));
    onDone(result.data);
  }

  // a refusal of a field this form does not mark (the API packs those of a first version and of its terms into one) is said at the foot
  // a currency the list does not offer names its one field: the version's, or the terms copied from the Settings
  const unlisted = (error as Partial<ApiError> | null)?.code === "currency_not_listed";
  const unmarked = !unlisted && Object.keys(fields).some((name) => !MARKED.includes(name));
  const errorFor = (name: string) => (shown[name] ? tx(shown[name]) : fields[name]?.map((message) => tx(message)).join(" "));
  return (
    <SheetForm onSubmit={submit} busy={saving || packages.off === "loading"} disabled={inCurrency.blocked}
      blocked={packages.off === "none" ? tx("It cannot be saved: there is no package to choose.") : packages.off === "failed" ? tx("It cannot be saved until the packages load.") : undefined}
      submit={tx(contract ? "Record version" : "Record contract")} error={!error ? null : unmarked ? tx("The server refused part of this contract. Check the plan, the dates, the amounts and the terms.") : Object.keys(fields).length ? null : tx(financeErrorText(error))}
      note={tx(contract ? "A contract is never edited: new terms are a new version from a later day. Saving asks for a code from your authenticator." : "A client's contracts never overlap: an earlier one must have ended before this one starts. Saving asks for a code from your authenticator.")}>
      {!contract && pickClient && <><ClientPicker value={draft.client} onChange={(client) => set({ client })} error={errorFor("client")} /></>}
      {!contract && (
        <>
          <Field required label={tx("Contract number")} hint={tx("As written on the signed contract; unique for this client.")} error={errorFor("number")}>
            <Input maxLength={40} value={draft.number} onChange={(event) => set({ number: event.target.value })} />
          </Field>
        </>
      )}
      <Field required label={tx(contract ? "Starts on" : "First version starts on")}
        hint={contract ? tx("After the newest version's start. The newest version ends the day before.") : undefined} error={errorFor("starts_on")}>
        <DatePicker placeholder={tx("Pick a date")} value={draft.starts_on} onChange={(starts_on) => set({ starts_on })} />
      </Field>
      <ContractPlanField value={draft} recorded={recorded} packages={packages} onChange={set} error={errorFor("plan")} />
      <FieldPair>
        <Field label={tx("Base fee per month")} hint={tx("Leave empty for no base fee.")} error={errorFor("fee") ?? errorFor("base_fee_minor")}>
          <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={draft.fee} onChange={(event) => set({ fee: event.target.value })} />
        </Field>
        <div className="flex min-w-0 flex-col gap-1.5">
          <CurrencyField value={draft.currency} own={own} pending={dealtIn.loading} onChange={inCurrency.choose}
            error={inCurrency.asks ? tx(ASK_CURRENCY) : errorFor("currency") ?? errorFor("first_version.currency") ?? errorFor("commission_terms.currency")} />
          <ClientCurrenciesNote from={dealtIn} />
        </div>
      </FieldPair>
      {/* one allowed value: a badge, not a field (panel-v2 "Smart forms") */}
      <div className="flex flex-col items-start gap-1.5">
        <span className="text-[12.5px] font-medium text-t2">{tx("Billing · section")}</span>
        <StatusBadge>{tx(BILLING_PERIOD_TEXT.month!)}</StatusBadge>
      </div>
      <Field label={tx("Signed on")} hint={tx("Leave empty if it is not signed yet.")} error={errorFor("signed_on")}>
        <DatePicker placeholder={tx("Pick a date")} value={draft.signed_on} onChange={(signed_on) => set({ signed_on })} />
      </Field>
      <LabeledSelect required label={tx("Commission terms")} value={draft.commission}
        onValueChange={(commission) => set({ commission: commission as Commission })}
        options={[
          { value: "", label: tx("Choose"), disabled: true },
          { value: "settings", label: tx("Copy the default from the finance settings") },
          { value: "custom", label: tx("Give this version its own terms") },
          { value: "none", label: tx("No commission terms") },
        ]}
        error={errorFor("commission") ?? (unlisted ? errorFor("commission_from_settings") : undefined)} />
      <DroppedTerms contract={contract} draft={draft} />
      {draft.commission === "settings" && <DefaultPreview />}
      {draft.commission === "custom" && (
        <fieldset className="grid gap-4 rounded-lg border border-line p-4">
          <legend className="px-1 text-sm font-medium">{tx("This version's commission terms")}</legend>
          <TermsFields draft={draft.terms} onChange={(terms) => set({ terms })} errors={shown} models={CONTRACT_MODELS} />
          <p className="text-[12.5px] leading-[1.65] text-t3">{tx("Amounts are in the version's currency, on the month's paid orders.")}</p>
        </fieldset>
      )}
      {draft.commission === "none" && (
        <p className="text-[12.5px] leading-[1.65] text-t3">{tx("Without commission terms, this version gives no commission line.")}</p>
      )}
    </SheetForm>
  );
}

/** Record a new version of a contract (finance.manage). The versions before it never change. */
export function NewVersionDialog({ contract, trigger }: { contract: Contract; trigger?: ReactNode }) {
  const { tx } = useFinanceText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? <Button type="button" variant="outline" size="sm" className="gap-2">
          <FilePlus2 className="h-4 w-4" aria-hidden="true" />{tx("New version")}
        </Button>}
      </DialogTrigger>
      {open && (
        <SheetFrame title={tx("New version of contract {number}", { number: contract.number })} description={tx("Contract")}>
          <ContractForm contract={contract} onDone={() => setOpen(false)} />
        </SheetFrame>
      )}
    </Dialog>
  );
}

/**
 * Record a client's contract with its first version (finance.manage). From a client's page the client is known; from
 * the contracts list it is chosen, which needs a client reader too (the client list is theirs).
 */
export function NewContractDialog({ clientId, clientName, trigger }: { clientId?: string; clientName?: string; trigger?: ReactNode }) {
  const { tx } = useFinanceText();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? <Button type="button" ><SquarePlus className="size-3.5" aria-hidden="true" /><span>{tx("New contract")}</span></Button>}
      </DialogTrigger>
      {open && (
        <SheetFrame title={clientName ? tx("New contract for {client}", { client: clientName }) : tx("New contract")} description={tx("Contract")}>
          <ContractForm clientId={clientId} pickClient={!clientId}
            onDone={(saved) => { setOpen(false); if (!clientId) navigate(clientContractsPath(saved.client.id)); }} />
        </SheetFrame>
      )}
    </Dialog>
  );
}
