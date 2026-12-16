import { FilePlus2, SquarePlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { useGetClientsQuery } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";
import { fieldErrors } from "@/lib/api/errorMessages";

import { financeErrorText, isStale } from "./codes";
import {
  type Contract, type TermsChoice, type VersionInput, clientContractsPath, useAddContractVersionMutation, useCreateContractMutation,
  useGetFinanceSettingsQuery,
} from "./financeApi";
import { BILLING_PERIOD_TEXT, CURRENCY_RE, MODEL_TEXT, amountText, parseAmount } from "./format";
import { TermsFields, TermsSummary } from "./Terms";
import { type TermsDraft, readTerms, toTermsDraft } from "./termsDraft";

type Commission = "" | "settings" | "custom" | "none";

interface Draft {
  client: string;
  number: string;
  starts_on: string;
  plan: string;
  fee: string;
  currency: string;
  signed_on: string;
  commission: Commission;
  terms: TermsDraft;
}

/** A new version starts from the newest one's plan, fee and currency (the person changes what changed); its commission
 * terms are chosen anew: copied from the Settings, typed here, or none. */
function toDraft(contract?: Contract, client = ""): Draft {
  const newest = contract?.versions.at(-1);
  const currency = newest?.currency ?? "";
  return {
    client,
    number: "",
    starts_on: "",
    plan: newest?.plan ?? "",
    fee: amountText(newest?.base_fee_minor, currency),
    currency,
    signed_on: "",
    commission: "",
    terms: toTermsDraft(null),
  };
}

function readDraft(draft: Draft, needsClient: boolean, needsNumber: boolean) {
  const errors: Record<string, string> = {};
  if (needsClient && !draft.client) errors.client = "Choose the client.";
  if (needsNumber && !draft.number.trim()) errors.number = "Give the contract's number.";
  if (!draft.starts_on) errors.starts_on = "Choose the day this version starts.";
  if (!draft.plan.trim()) errors.plan = "Give the plan's name.";
  const currency = draft.currency.trim();
  if (!CURRENCY_RE.test(currency)) errors.currency = "Give a currency as its three-letter ISO code, in capitals.";
  const fee = CURRENCY_RE.test(currency) ? parseAmount(draft.fee, currency) : { minor: null };
  if (fee.error) errors.fee = fee.error;
  let choice: TermsChoice = {};
  if (!draft.commission) errors.commission = "Choose the commission terms.";
  else if (draft.commission === "settings") choice = { commission_from_settings: true };
  else if (draft.commission === "custom") {
    const read = readTerms(draft.terms, currency);
    Object.assign(errors, read.errors);
    if (read.terms) choice = { commission_terms: { ...read.terms, base: "paid_orders", currency } };
  }
  const version: VersionInput = {
    starts_on: draft.starts_on,
    plan: draft.plan.trim(),
    base_fee_minor: fee.minor,
    currency,
    billing_period: "month",
    signed_on: draft.signed_on || null,
  };
  return { errors, version, choice };
}

function DefaultPreview() {
  const { currentData: settings, error } = useGetFinanceSettingsQuery();
  if (error) return <FormError message={`Could not load the finance settings: ${financeErrorText(error)}`} />;
  if (!settings) return null;
  const terms = settings.commission_terms;
  if (!terms) return <FormError message="The finance settings have no default commission terms yet. Give this version its own terms, or none." />;
  return (
    <div className="rounded-lg border border-gray-200 bg-gray-50 p-4" aria-label="The default terms to copy" role="group">
      <p className="mb-2 text-sm font-medium">The default to copy</p>
      {settings.commission === "hidden" ? (
        <dl className="divide-y divide-border text-sm">
          <div className="grid grid-cols-3 gap-2 py-2">
            <dt className="text-muted-foreground">Model</dt>
            <dd className="col-span-2">{MODEL_TEXT[terms.model] ?? terms.model}</dd>
          </div>
          <div className="grid grid-cols-3 gap-2 py-2">
            <dt className="text-muted-foreground">Rates and amounts</dt>
            <dd className="col-span-2 break-words text-muted-foreground">the default terms (hidden: needs clients.business_metrics)</dd>
          </div>
        </dl>
      ) : (
        <TermsSummary terms={{ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null }} currency={terms.currency} />
      )}
      {!terms.currency && <p className="mt-2 text-sm text-muted-foreground">Its amounts take this version's currency.</p>}
    </div>
  );
}

function ClientPicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const clients = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 200 });
  const rows = clients.currentData?.results ?? [];
  return (
    <LabeledSelect label="Client" value={value} onValueChange={onChange}
      options={[
        { value: "", label: clients.currentData ? "Choose a client" : "Loading clients…", disabled: true },
        ...rows.map((client) => ({ value: client.id, label: client.name })),
      ]} />
  );
}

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
  const [draft, setDraft] = useState(() => toDraft(contract, clientId));
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [create, creating] = useCreateContractMutation();
  const [addVersion, adding] = useAddContractVersionMutation();
  const dispatch = useAppDispatch();
  const saving = creating.isLoading || adding.isLoading;
  const fields = fieldErrors(error);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setError(null);
    const { errors, version, choice } = readDraft(draft, !contract && Boolean(pickClient), !contract);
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
    toast.success(contract ? "New version recorded." : "Contract recorded.");
    onDone(result.data);
  }

  const errorFor = (name: string) => <FormError message={shown[name] ?? fields[name]?.join(" ")} />;
  return (
    <form onSubmit={submit} className="grid gap-4">
      {!contract && pickClient && <><ClientPicker value={draft.client} onChange={(client) => set({ client })} />{errorFor("client")}</>}
      {!contract && (
        <>
          <Field label="Contract number" hint="As written on the signed contract; unique for this client.">
            <Input maxLength={40} value={draft.number} onChange={(event) => set({ number: event.target.value })} />
          </Field>
          {errorFor("number")}
        </>
      )}
      <Field label={contract ? "Starts on" : "First version starts on"}
        hint={contract ? "After the newest version's start. The newest version ends the day before." : undefined}>
        <DatePicker value={draft.starts_on} onChange={(starts_on) => set({ starts_on })} />
      </Field>
      {errorFor("starts_on")}
      <Field label="Plan" hint="The commercial name of what the client signed for.">
        <Input maxLength={100} value={draft.plan} onChange={(event) => set({ plan: event.target.value })} />
      </Field>
      {errorFor("plan")}
      <Field label="Currency" hint="Its three-letter code, in capitals.">
        <Input maxLength={3} autoCapitalize="characters" value={draft.currency}
          onChange={(event) => set({ currency: event.target.value.toUpperCase() })} />
      </Field>
      {errorFor("currency")}
      <Field label="Base fee per month" hint="Leave empty for no base fee.">
        <Input inputMode="decimal" value={draft.fee} onChange={(event) => set({ fee: event.target.value })} />
      </Field>
      {errorFor("fee")}{errorFor("base_fee_minor")}
      <div className="flex flex-col gap-2 text-sm">
        <span className="font-medium">Billing</span>
        <span>{BILLING_PERIOD_TEXT.month}</span>
      </div>
      <Field label="Signed on" hint="Leave empty if it is not signed yet.">
        <DatePicker value={draft.signed_on} onChange={(signed_on) => set({ signed_on })} />
      </Field>
      {errorFor("signed_on")}
      <LabeledSelect label="Commission terms" value={draft.commission}
        onValueChange={(commission) => set({ commission: commission as Commission })}
        options={[
          { value: "", label: "Choose", disabled: true },
          { value: "settings", label: "Copy the default from the finance settings" },
          { value: "custom", label: "Give this version its own terms" },
          { value: "none", label: "No commission terms" },
        ]} />
      {errorFor("commission")}
      {draft.commission === "settings" && <DefaultPreview />}
      {draft.commission === "custom" && (
        <fieldset className="grid gap-4 rounded-lg border border-gray-200 p-4">
          <legend className="px-1 text-sm font-medium">This version's commission terms</legend>
          <TermsFields draft={draft.terms} onChange={(terms) => set({ terms })} errors={shown} />
          <p className="text-sm text-muted-foreground">Amounts are in the version's currency, on the month's paid orders.</p>
        </fieldset>
      )}
      {draft.commission === "none" && (
        <p className="text-sm text-muted-foreground">Without commission terms, this version gives no commission line.</p>
      )}
      <FormError message={error && !Object.keys(fields).length ? financeErrorText(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving}>{contract ? "Record version" : "Record contract"}</Button>
      </DialogFooter>
    </form>
  );
}

/** Record a new version of a contract (finance.manage). The versions before it never change. */
export function NewVersionDialog({ contract }: { contract: Contract }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="sm" className="gap-2">
          <FilePlus2 className="h-4 w-4" aria-hidden="true" />New version
        </Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{`New version of contract ${contract.number}`}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            A contract is never edited: new terms are a new version from a later day. Saving asks for a code from your
            authenticator.
          </DialogDescription>
          <ContractForm contract={contract} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * Record a client's contract with its first version (finance.manage). From a client's page the client is known; from
 * the contracts list it is chosen, which needs a client reader too (the client list is theirs).
 */
export function NewContractDialog({ clientId, clientName }: { clientId?: string; clientName?: string }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" size="lg"><SquarePlus className="mr-2 h-4 w-4" aria-hidden="true" /><span>New contract</span></Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{clientName ? `New contract for ${clientName}` : "New contract"}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            A client's contracts never overlap: an earlier one must have ended before this one starts. Saving asks for a code
            from your authenticator.
          </DialogDescription>
          <ContractForm clientId={clientId} pickClient={!clientId}
            onDone={(saved) => { setOpen(false); if (!clientId) navigate(clientContractsPath(saved.client.id)); }} />
        </DialogContent>
      )}
    </Dialog>
  );
}
