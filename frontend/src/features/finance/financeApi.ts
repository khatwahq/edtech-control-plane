import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import type { PeriodParams } from "@/lib/period";

import type { Receipt } from "./expenses/expensesApi";

/**
 * The finance API the F5b screens use (backend finance/views.py, finance/invoice_views.py): a client's contracts with
 * their versions and commission terms, a new contract or version (append-only, never edited), and the finance
 * Settings. Read with finance.view or finance.manage; every write needs finance.manage and a fresh step-up
 * (finance.contract, finance.settings), which the base query asks for. Amounts are whole minor units and rates whole
 * basis points, as the API sends them; nothing here has a default rate (design/finance.md §3.3).
 */

/** A student band (§11.1): from this many students, the whole base at this rate; a null rate is negotiated per contract. */
export interface Band {
  from_students: number;
  rate_bp: number | null;
}

export type CommissionModel = "student_band" | "flat" | "hybrid" | "percent" | "tiered" | "per_order";

/** A contract version's commission terms, as stored (tiered: retired, still readable). */
export interface CommissionTerms {
  model: CommissionModel;
  rate_bp: number | null;
  tiers: { from_minor: number; rate_bp: number }[] | null;
  bands: Band[] | null;
  minimum_minor: number | null;
  cap_minor: number | null;
  /** The fixed amount for each paid order; only the per_order model has one. */
  per_order_minor?: number | null;
  base: string;
  currency: string;
  /** Every number the model needs is set; without it there is no commission line. */
  has_rate: boolean;
}

/** A commission term's numbers: the API sends them only to a holder of clients.business_metrics too (15 Dec 21:55). */
export type CommissionNumbers = "rate_bp" | "tiers" | "bands" | "minimum_minor" | "cap_minor" | "per_order_minor";

/** Commission terms as a reader gets them: the numbers are absent without clients.business_metrics. */
export type VisibleTerms = Omit<CommissionTerms, CommissionNumbers> & Partial<Pick<CommissionTerms, CommissionNumbers>>;

export interface ContractVersion {
  id: string;
  version: number;
  starts_on: string;
  /** Derived: the day before the next version starts, else the contract's end; null: open-ended. */
  ends_on: string | null;
  plan: string;
  package: string | null;
  base_fee_minor: number | null;
  /** The upfront value this version states (null: it states none and the earlier one stands). Never derived from the base fee. */
  upfront_minor?: number | null;
  currency: string;
  billing_period: string;
  payment_terms_days: number | null;
  signed_on: string | null;
  created_at: string;
  /** Without clients.business_metrics the API leaves out the numbers (CommissionNumbers): the contract says "hidden". */
  commission_terms: VisibleTerms | null;
}

export interface Contract {
  id: string;
  client: { id: string; name: string; slug: string };
  number: string;
  ends_on: string | null;
  end_reason: string;
  ended_at: string | null;
  version: number;
  created_at: string;
  /** "hidden": the reader lacks clients.business_metrics, and the versions' terms carry no rate, band, minimum or cap. */
  commission: "shown" | "hidden";
  versions: ContractVersion[];
}

/** The Settings' default commission terms: a model and any of its numbers (what is not set stays null). */
export interface DefaultTerms {
  model: Exclude<CommissionModel, "tiered">;
  /** The numbers are absent without clients.business_metrics (the Settings say `commission: "hidden"`). */
  rate_bp?: number | null;
  minimum_minor?: number | null;
  bands?: Band[] | null;
  currency: string | null;
}

export type CountSource = "active_30d" | "students_total";

export interface FinanceSettings {
  /** "hidden": the reader lacks clients.business_metrics, so the default terms carry the model and currency only. */
  commission: "shown" | "hidden";
  commission_terms: DefaultTerms | null;
  student_count_source: CountSource | null;
  payment_terms_days: number;
  overdue_proposal_days: number;
  /** The seller an emailed invoice names (PR F9); null until set, and nothing is emailed meanwhile. */
  company_name: string | null;
  /** One line at the foot of every invoice issued from now on; null when there is none. */
  invoice_footer: string | null;
  version: number;
  updated_at: string;
}

export type SettingsChange = Partial<
  Pick<FinanceSettings, "commission_terms" | "student_count_source" | "payment_terms_days" | "overdue_proposal_days" | "company_name" | "invoice_footer">
>;

/** The commission terms a new version is given: the body (custom), or none. */
export interface TermsInput {
  model: Exclude<CommissionModel, "tiered">;
  rate_bp: number | null;
  minimum_minor: number | null;
  bands: Band[] | null;
  /** Sent only with the per_order model. */
  per_order_minor?: number | null;
  cap_minor?: number | null;
  base: "paid_orders";
  currency: string;
}

export interface VersionInput {
  starts_on: string;
  plan: string;
  /** The Settings package the plan was picked from; shown only: finance never changes a client's package. */
  package?: string;
  base_fee_minor: number | null;
  currency: string;
  billing_period: "month";
  signed_on: string | null;
}

/** How a new version's commission terms are chosen: copied from the Settings, given here, or none. */
export interface TermsChoice {
  commission_from_settings?: true;
  commission_terms?: TermsInput;
}

const write = <T extends "Contracts" | "FinanceSettings">(tag: T) => ({
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) => (error ? [] : [tag]),
});

export const financeApi = api.injectEndpoints({
  endpoints: (build) => ({
    getContracts: build.query<{ results: Contract[] }, { client?: string }>({
      query: ({ client }) => ({ url: "finance/contracts/", params: client ? { client } : undefined }),
      providesTags: ["Contracts"],
      extraOptions: { silent: true },
    }),
    createContract: build.mutation<Contract, { client: string; number: string; first_version: VersionInput } & TermsChoice>({
      query: (body) => ({ url: "finance/contracts/", method: "POST", body }),
      ...write("Contracts"),
    }),
    addContractVersion: build.mutation<Contract, { id: string; version: number } & VersionInput & TermsChoice>({
      query: ({ id, ...body }) => ({ url: `finance/contracts/${encodeURIComponent(id)}/versions/`, method: "POST", body }),
      ...write("Contracts"),
    }),
    getFinanceSettings: build.query<FinanceSettings, void>({
      query: () => "finance/settings/",
      providesTags: ["FinanceSettings"],
      extraOptions: { silent: true },
    }),
    updateFinanceSettings: build.mutation<FinanceSettings, { version: number } & SettingsChange>({
      query: (body) => ({ url: "finance/settings/", method: "PATCH", body }),
      ...write("FinanceSettings"),
    }),
  }),
});

export const {
  useGetContractsQuery, useCreateContractMutation, useAddContractVersionMutation, useGetFinanceSettingsQuery,
  useLazyGetFinanceSettingsQuery, useUpdateFinanceSettingsMutation,
} = financeApi;

/** A client's finance page (Finance > Contracts > the client): its Contract tab. */
export function clientContractsPath(clientId: string): string {
  return `/finance/contracts/${encodeURIComponent(clientId)}`;
}

export type FinanceTab = "contract" | "plan" | "servers" | "releases" | "transactions" | "invoices" | "payments";

/** A client's finance page on one of its tabs (the tab lives in the address, never in browser storage). */
export function clientFinancePath(clientId: string, tab: FinanceTab = "contract"): string {
  return tab === "contract" ? clientContractsPath(clientId) : `${clientContractsPath(clientId)}?tab=${tab}`;
}

/**
 * Invoices and credit notes (PR F5a; backend finance/invoice_views.py). Read with finance.view or finance.manage. A
 * commission line's amount and basis, the totals that would reveal it, the credit notes' amounts and the issued
 * snapshot come only with clients.business_metrics too: without it they are null and `commission` says "hidden"
 * (design/finance.md §7.1). The screen shows what the API gives and never computes a hidden value. Every write needs
 * finance.manage, a fresh step-up (finance.invoice, which the base query asks for) and the invoice's version.
 */
export type InvoiceStatus = "draft" | "issued" | "overdue" | "void";
export type LineKind = "base_fee" | "commission" | "adjustment" | "charge" | "order_credit";
export type VoidReason = "issued_in_error" | "wrong_client" | "wrong_amount" | "other";

export interface InvoiceLine {
  position: number;
  kind: LineKind;
  description: string;
  /** null: a commission line read without clients.business_metrics. */
  amount_minor: number | null;
  basis: Record<string, unknown> | null;
  adjustment: string | null;
}

export interface CreditNote {
  id: string;
  number: string;
  issued_on: string;
  /** null when the invoice's totals are hidden (a full credit note equals the total, which reveals the commission). */
  amount_minor: number | null;
  currency: string;
  reason: string;
  snapshot_sha256: string;
  /** It gives back orders that were reversed: an automatic credit of its own, so it settles no correction. */
  for_reversed_orders?: boolean;
}

export type CorrectionState = "open" | "settled" | "dismissed" | "cleared";

/** What the month's data says now against what was issued (backend finance/corrections.py). */
interface CorrectionFigures {
  /** null: no line is a share of the sales. */
  sales_minor: number | null;
  /** null: no line is an amount per order. */
  orders: number | null;
  commission_minor: number;
}

/**
 * An issued invoice whose month was corrected after it went out. A difference is a state, never a document: the invoice
 * does not change, and a person settles it with a credit note or an adjustment, or dismisses it. Every figure is null
 * without clients.business_metrics (`figures: "hidden"`).
 */
export interface Correction {
  id: string;
  /** The correction's own version, named by a decision; not the invoice's. */
  version: number;
  state: CorrectionState;
  since: string;
  found_at: string;
  currency: string;
  exponent: number;
  figures: "shown" | "hidden";
  invoiced: CorrectionFigures | null;
  now: CorrectionFigures | null;
  order_credits_minor: number | null;
  settled_minor: number | null;
  /** Above zero: too little was invoiced. */
  difference_minor: number | null;
  closed: {
    outcome: "settled" | "dismissed";
    at: string;
    by: string;
    credit_note: { id: string; number: string; amount_minor: number } | null;
    adjustment: { id: string; amount_minor: number } | null;
    reason: string | null;
  } | null;
}

export interface ListedCorrection extends Correction {
  client: { id: string; name: string; slug: string };
  invoice: { id: string; number: string; status: InvoiceStatus };
  period: string;
}

/** Paid, or not, by the payments a person linked to it (backend finance/settlement.py). Read it before `status`: an invoice paid late keeps the status `overdue`. */
export type Settlement = "unpaid" | "partly_paid" | "paid" | "credited";

/** A payment linked to an invoice it pays. Append only: a link is cancelled by a new row. */
export interface Allocation {
  id: string;
  payment: string;
  invoice: { id: string; number: string | null };
  amount_minor: number;
  currency: string;
  state: "counted" | "cancelled" | "payment_reversed";
  recorded_by: string;
  recorded_at: string;
  cancelled: { by: string; at: string; reason: string } | null;
}

export interface Invoice {
  id: string;
  client: { id: string; name: string; slug: string };
  contract_version: string;
  period: string;
  period_start: string;
  period_end: string;
  /** null while a draft: a number is given at issue. */
  number: string | null;
  status: InvoiceStatus;
  currency: string;
  exponent: number;
  subtotal_minor: number | null;
  total_minor: number | null;
  /** "none": no commission line; "shown"; "hidden": the reader lacks clients.business_metrics. */
  commission: "none" | "shown" | "hidden";
  commission_notes: { code: string; text: string }[];
  report: { id: string; version: number } | null;
  newer_data: boolean;
  edited_at: string | null;
  built_at: string | null;
  issued_on: string | null;
  due_on: string | null;
  payment_terms_days: number | null;
  days_overdue: number;
  /** null: a draft or a void invoice. */
  settlement?: Settlement | null;
  /** null when the invoice's total is hidden. */
  paid_minor?: number | null;
  open_minor?: number | null;
  overpaid_minor?: number | null;
  snapshot_sha256: string | null;
  voided_at: string | null;
  void_reason: string | null;
  void_reason_code: VoidReason | null;
  version: number;
  lines: InvoiceLine[];
  credit_notes: CreditNote[];
  /** Only on one invoice's answer: the issued content as issued (canonical JSON text); null without business metrics. */
  snapshot?: string | null;
  /** Only on one invoice's answer: each email of it or of a credit note of it (PR F9), newest first. */
  sends?: InvoiceSend[];
  /** Only on one invoice's answer, with business metrics: the orders it billed that were reversed later, and their credit. */
  order_credits?: { billed_count: number; reversed_count: number; credited_minor: number; /** given back by credit notes for the reversed orders */ credit_notes_minor?: number; open_minor: number } | null;
  /** Only on one invoice's answer: its newest correction. */
  correction?: Correction | null;
}

/**
 * One email of an invoice or of one of its credit notes (PR F9; backend finance/delivery.py): a record, never changed.
 * It names the contact by id only: the address is never sent back (decision 20). `sending`: written before the email
 * goes out and not settled yet; with a `message` (after a few minutes), cut short, so the result is unknown. `failed`:
 * the mail server refused it or could not be reached, and `message` says so in plain words.
 */
export interface InvoiceSend {
  id: string;
  /** null: the invoice itself was sent. */
  credit_note: string | null;
  contact: string;
  sent_by: string | null;
  sent_at: string;
  outcome: "sending" | "sent" | "failed";
  message: string | null;
}

/** A contact of the invoice's client that has an email address, masked as the panel masks contacts (`a•••@•••`). */
export interface Recipient {
  id: string;
  name: string;
  role_label: string;
  email: string;
}

/**
 * Payments, refunds and reversals (PR F4; backend finance/payment_views.py). Read with finance.view or
 * finance.record_payment; recording or reversing needs finance.record_payment and a fresh step-up (finance.payment).
 * Which invoices a payment pays is said by a person (`allocations`), never matched by itself.
 */
export type PaymentKind = "payment" | "refund" | "reversal";
export type PaymentMethod = "bank_transfer" | "instapay" | "wallet" | "cash" | "other";
export type DuplicateReason = "separate_payment" | "other";

/** What a payment is for. Only "upfront" reduces the balance of the client's upfront order. */
export type PaymentPurpose = "upfront" | "revenue_share" | "other";
/** Which service the money is for. Upfront orders and the revenue share are the LMS unless someone says otherwise. */
export type PaymentService = "lms" | "khatwa_ai" | "vstream";

export interface Payment {
  id: string;
  client: { id: string; name: string; slug: string };
  kind: PaymentKind;
  /** The one that counts: the newest correction, else what was recorded. null: "not classified". */
  purpose: PaymentPurpose | null;
  purpose_from: "tag" | "row" | null;
  /** Sent back when it is corrected; 0 when it never was. */
  purpose_version: number;
  /** null: no service is known for it. */
  service: PaymentService | null;
  /** "tag": someone said it; "purpose": it follows from the purpose. */
  service_from: "tag" | "purpose" | null;
  service_version: number;
  method: PaymentMethod;
  amount_minor: number;
  currency: string;
  exponent: number;
  /** What one unit of the currency was worth in EGP that day, as entered; null: none was given, or the payment is in EGP. */
  fx_rate?: string | null;
  /** The amount in EGP, worked out by the server; null without a rate. */
  converted?: { currency: string; amount_minor: number; exponent: number } | null;
  received_on: string;
  reference: string | null;
  note: string;
  /** A reversal: the row it cancels. */
  reverses: string | null;
  /** A reversed row: its reversal. */
  reversed_by: string | null;
  /** A reversal's reason. */
  reason: string;
  duplicate_confirmed: boolean;
  duplicate_reason: DuplicateReason | null;
  recorded_by: string;
  recorded_at: string;
  /** The invoices it pays; `allocations_hidden` when one of them is not this reader's to see. */
  allocations?: Allocation[];
  allocations_hidden?: boolean;
  unallocated_minor?: number | null;
  /** Its receipts, the withdrawn ones marked; never the files themselves. */
  receipts?: Receipt[];
}

export interface PaymentInput {
  kind: "payment" | "refund";
  purpose: PaymentPurpose;
  service?: PaymentService;
  method: PaymentMethod;
  amount_minor: number;
  currency: string;
  /** A decimal string, only when the currency is not EGP. */
  fx_rate?: string;
  received_on: string;
  reference: string | null;
  note: string;
  confirm_duplicate?: true;
  duplicate_reason?: DuplicateReason;
  /** "Mark paid": the invoice it pays, with its whole amount or `allocate_minor` of it. */
  invoice?: string;
  allocate_minor?: number;
}

/** Refusals that say the invoice on the screen is not the one on the server any more. */
const reloads = (error: ApiError) => ["stale_version", "stale_draft", "order_credit_open", "no_order_credit", "credit_exceeds_order_credit", "correction_not_open"].includes(error.code) || Boolean(error.missing_commission);

const invoiceWrite = {
  extraOptions: { silent: true },
  // a stale version reloads the invoice too, so the next try names its new version
  invalidatesTags: (_result: unknown, error: ApiError | undefined): ("Invoices" | "Alerts")[] =>
    error && !reloads(error) ? [] : ["Invoices", "Alerts"],
};

const invoicePath = (id: string) => `finance/invoices/${encodeURIComponent(id)}/`;

export const invoiceApi = api.injectEndpoints({
  endpoints: (build) => ({
    getInvoices: build.query<{ results: Invoice[]; more: boolean }, { client: string }>({
      query: ({ client }) => ({ url: "finance/invoices/", params: { client } }),
      providesTags: ["Invoices"],
      extraOptions: { silent: true },
    }),
    getInvoice: build.query<Invoice, string>({
      query: (id) => invoicePath(id),
      providesTags: ["Invoices"],
      extraOptions: { silent: true },
    }),
    issueInvoice: build.mutation<Invoice, { id: string; version: number; confirm_missing_commission?: string[] }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}issue/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    /** Builds a draft again from the newest data; its adjustments stay. */
    rebuildInvoice: build.mutation<Invoice, { id: string; version: number }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}rebuild/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    voidInvoice: build.mutation<Invoice, { id: string; version: number; reason_code: VoidReason; reason: string }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}void/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    /** for_reversed_orders: asked while an automatic credit for reversed orders is open; true takes the amount off it. */
    creditInvoice: build.mutation<Invoice, { id: string; version: number; amount_minor: number; reason: string; for_reversed_orders?: boolean }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}credit-notes/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    /** A signed amount added to a draft (positive adds, negative takes off). */
    adjustInvoice: build.mutation<Invoice, { id: string; version: number; amount_minor: number; reason: string }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}adjustments/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    /** The issued invoices whose correction waits for a decision, the newest first. */
    getOpenCorrections: build.query<{ results: ListedCorrection[]; more: boolean }, void>({
      query: () => "finance/corrections/",
      providesTags: ["Invoices"],
      extraOptions: { silent: true },
    }),
    /** Settles a correction with one document, or dismisses it with a reason. `version` is the correction's. */
    closeCorrection: build.mutation<Invoice, { id: string; version: number; outcome: "settled"; credit_note?: string; adjustment?: string } | { id: string; version: number; outcome: "dismissed"; reason: string }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}correction/close/`, method: "POST", body }),
      ...invoiceWrite,
    }),
    /** PR F9: finance.manage and the client's contact permission (else 403 contacts_hidden). */
    getInvoiceRecipients: build.query<{ results: Recipient[] }, string>({
      query: (id) => `${invoicePath(id)}recipients/`,
      providesTags: ["Invoices"],
      extraOptions: { silent: true },
    }),
    /**
     * PR F9: emails the invoice (or that credit note of it) to the contact; finance.manage and a fresh step-up
     * (finance.send), which the base query asks for. No version: a send changes nothing on the invoice. A 201 whose
     * outcome is `failed` is still a record, so the invoice is reloaded either way.
     */
    sendInvoice: build.mutation<InvoiceSend, { id: string; contact: string; credit_note: string | null }>({
      query: ({ id, ...body }) => ({ url: `${invoicePath(id)}send/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["Invoices"]),
    }),
    getClientPayments: build.query<{ results: Payment[]; more: boolean }, string>({
      query: (clientId) => `finance/clients/${encodeURIComponent(clientId)}/payments/`,
      providesTags: ["Payments"],
      extraOptions: { silent: true },
    }),
    /** Every currency the client already deals in (backend finance/payment_views.py), for whoever reads or records its payments: codes only. */
    getClientCurrencies: build.query<{ currencies: string[] }, string>({
      query: (clientId) => `finance/clients/${encodeURIComponent(clientId)}/currencies/`,
      providesTags: ["Contracts", "Invoices", "Payments"],
      extraOptions: { silent: true },
    }),
    recordPayment: build.mutation<Payment, { clientId: string } & PaymentInput>({
      query: ({ clientId, ...body }) => ({ url: `finance/clients/${encodeURIComponent(clientId)}/payments/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error, { invoice }) => (error ? [] : invoice ? ["Payments", "Invoices", "Alerts"] : ["Payments"]),
    }),
    /** A receipt has its own code: the payment is recorded already, whatever happens to the file. */
    addPaymentReceipt: build.mutation<Receipt, { id: string; file: File }>({
      query: ({ id, file }) => {
        const body = new FormData();
        body.append("file", file);
        return { url: `finance/payments/${encodeURIComponent(id)}/receipts/`, method: "POST", body };
      },
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "receipt_repeated" && error.code !== "too_many_receipts" ? [] : ["Payments"]),
    }),
    withdrawPaymentReceipt: build.mutation<Receipt, { id: string; receipt: string; reason: string }>({
      query: ({ id, receipt, reason }) => ({ url: `finance/payments/${encodeURIComponent(id)}/receipts/${encodeURIComponent(receipt)}/withdraw/`, method: "POST", body: { reason } }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "already_withdrawn" ? [] : ["Payments"]),
    }),
    /** Corrects what a payment is for (null takes the last correction back); its row and its money never change. */
    tagPaymentPurpose: build.mutation<Payment, { id: string; purpose: PaymentPurpose | null; version: number }>({
      query: ({ id, ...body }) => ({ url: `finance/payments/${encodeURIComponent(id)}/purpose/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "stale_version" ? [] : ["Payments"]),
    }),
    tagPaymentService: build.mutation<Payment, { id: string; service: PaymentService | null; version: number }>({
      query: ({ id, ...body }) => ({ url: `finance/payments/${encodeURIComponent(id)}/service/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error && error.code !== "stale_version" ? [] : ["Payments"]),
    }),
    reversePayment: build.mutation<Payment, { id: string; reason: string }>({
      query: ({ id, reason }) => ({ url: `finance/payments/${encodeURIComponent(id)}/reverse/`, method: "POST", body: { reason } }),
      extraOptions: { silent: true },
      // already reversed by someone else: the list is reloaded too, so it shows the reversal
      invalidatesTags: (_result, error) => (error && error.code !== "already_reversed" ? [] : ["Payments", "Invoices"]), // an invoice it paid is open again
    }),
  }),
});

/**
 * One contract version on the Plan tab (PR F7b; backend finance/views.py ClientPlanView): read with finance.view or
 * finance.manage. Without clients.business_metrics the answer leaves the commission numbers out (the keys are
 * absent, never null) and says `commission: "hidden"`: the screen then says so and shows the model only.
 */
export interface PlanVersion extends ContractVersion {
  contract: { id: string; number: string; ends_on: string | null };
  in_force: boolean;
}

export interface ClientPlan {
  commission: "shown" | "hidden";
  /** The Settings' payment terms, which a version without its own takes. */
  default_payment_terms_days: number;
  /** The one in force first, then the newest first. */
  results: PlanVersion[];
}

export const planApi = api.injectEndpoints({
  endpoints: (build) => ({
    getClientPlan: build.query<ClientPlan, string>({
      query: (clientId) => `finance/clients/${encodeURIComponent(clientId)}/plan/`,
      providesTags: ["Contracts"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetClientPlanQuery } = planApi;

/**
 * The client hub's two money cards (backend finance/hub_money_views.py): read with finance.view at scope all. The revenue
 * share is this Cairo month's, never part of the balance; without sales.view and clients.business_metrics it says only
 * `amounts: "hidden"`. `due_minor` is null when no amount can be told (`reasons` says why); unknown is never zero.
 */
export interface HubMoney {
  balance: { state: string; currencies: { currency: string; exponent: number; upfront_minor: number | null; paid_minor: number; balance_minor: number | null;
    /** payments whose purpose nobody gave: never taken off the balance, so it may be too high */
    unclassified_count?: number; unclassified_net_minor?: number }[] };
  revenue_share: { amounts: "hidden" } | {
    amounts: "shown"; period: string; reconciliation: string; received_at: string | null; model: string | null; rate_bp: number | null;
    /** Only for a fixed amount per order: the amount, and the orders paid so far this month. */
    per_order_minor?: number | null; order_count?: number | null;
    currency: string | null; exponent: number | null; due_minor: number | null; reasons: string[];
    sales: { currency: string; exponent: number; paid_minor: number; reversed_minor: number }[];
  };
}

export const hubMoneyApi = api.injectEndpoints({
  endpoints: (build) => ({
    getHubMoney: build.query<HubMoney, string>({
      query: (clientId) => `finance/clients/${encodeURIComponent(clientId)}/hub-money/`,
      providesTags: ["Payments", "Contracts"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetHubMoneyQuery } = hubMoneyApi;

export const {
  useGetInvoicesQuery, useGetInvoiceQuery, useIssueInvoiceMutation, useRebuildInvoiceMutation, useVoidInvoiceMutation, useCloseCorrectionMutation, useCreditInvoiceMutation, useGetOpenCorrectionsQuery,
  useAdjustInvoiceMutation, useGetInvoiceRecipientsQuery, useSendInvoiceMutation, useGetClientPaymentsQuery, useGetClientCurrenciesQuery, useRecordPaymentMutation, useAddPaymentReceiptMutation, useWithdrawPaymentReceiptMutation, useReversePaymentMutation, useTagPaymentPurposeMutation, useTagPaymentServiceMutation,
} = invoiceApi;

/**
 * Conflicting monthly reports (FQ12, decision 44; backend finance/conflicts.py). Read with `finance.view`; the totals
 * are a client's sales and come only with `clients.business_metrics` too (`totals_visible`). Resolving needs
 * `finance.manage` and a fresh step-up (`finance.report_resolve`), which the base query asks for on its 403.
 */

/** One total of a report: integers of minor units per currency and method, never a float. */
export interface ReportTotal {
  currency: string;
  method: string;
  paid_count: number;
  paid_minor: number;
  exponent: number;
}

export interface ConflictSide {
  id: string;
  state: string;
  server: string;
  received_at: string;
  signed_by: string;
  payload_sha256: string;
  totals?: ReportTotal[];
}

export interface Conflict {
  /** The id of the report kept for the version: the screen's id. */
  id: string;
  client: { id: string; name: string; slug: string };
  period: string;
  report_version: number;
  state: "open" | "resolved";
  /** The conflict's version, for the optimistic check of a resolution. */
  version: number;
  /** A higher version of the month is held: only "keep" is left. */
  newer_version: number | null;
  /** The kept report was rejected for a candidate: the report that now counts. */
  replaced_by: string | null;
  /** An issued invoice of the month exists: a resolution never changes it. */
  invoiced: boolean;
  totals_visible: boolean;
  kept: ConflictSide;
  candidates: ConflictSide[];
}

export const KEPT = "kept";

const conflictPathId = (value: string) => encodeURIComponent(value);

export const conflictApi = api.injectEndpoints({
  endpoints: (build) => ({
    getConflict: build.query<Conflict, string>({
      query: (conflictId) => `finance/conflicts/${conflictPathId(conflictId)}/`,
      providesTags: ["FinanceConflicts"],
    }),
    /** `choice`: "kept" or a candidate's id; on the conflict's version (409 `stale_version` if it moved). */
    resolveConflict: build.mutation<Conflict, { id: string; choice: string; version: number }>({
      query: ({ id: conflictId, ...body }) => ({ url: `finance/conflicts/${conflictPathId(conflictId)}/resolve/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) =>
        error && error.code !== "stale_version" && error.code !== "conflict_closed" ? [] : ["FinanceConflicts", "Alerts"],
    }),
  }),
});

export const { useGetConflictQuery, useResolveConflictMutation } = conflictApi;

/**
 * The revenue dashboard (design/finance.md §6; backend finance/revenue.py). Read with `finance.revenue` AND
 * `clients.business_metrics`. The cost, the margin and the per-provider cost come only with `servers.costs` as well:
 * without it the answer has no such field at all (`columns` is `["revenue"]`), so the page never hides a number it
 * was given. Amounts are integers of minor units per currency; two currencies are never added.
 */
export interface Amount {
  currency: string;
  amount_minor: number;
  exponent: number;
}

/** A month's margin: in the client's revenue currency, converted with the month's rate entered by hand when needed. */
export type Margin =
  | { state: "ok"; currency: string; amount_minor: number; cost_minor: number; converted: boolean }
  | { state: "no_rate"; currency: string; missing: string[] }
  | { state: "several_currencies" };

export interface RevenueCell {
  month: string;
  revenue: Amount[];
  /** With ?period=: false for a month that is open or not wholly inside the period (cost and margin are then null). */
  complete?: boolean;
  cost?: Amount[] | null;
  margin?: Margin | null;
}

export interface RevenueRow {
  /** null: the unassigned row (inventory servers' cost; only with servers.costs). */
  client: { id: string; name: string } | null;
  months: RevenueCell[];
  revenue_total: Amount[];
  cost_total?: Amount[];
}

export interface MonthAmounts {
  month: string;
  amounts: Amount[];
}

export interface Revenue {
  months: string[];
  columns: ("revenue" | "cost" | "margin")[];
  /** Always false until payments are linked to invoices: paid and outstanding are not shown apart. */
  payments_linked: boolean;
  clients: RevenueRow[];
  fleet: { revenue: MonthAmounts[]; cost?: MonthAmounts[] };
  providers?: { provider: string; months: MonthAmounts[]; total: Amount[] }[];
  /** Only with ?period=: the days the answer covers (Cairo days) and whether the month series was cut to the newest 120. */
  period?: { name: string; from: string; to: string };
  series_truncated?: boolean;
}

/** A month's exchange rate (backend finance/fx.py): how many `to_currency` one `from_currency` buys, a decimal string. */
export interface FxRate {
  id: string;
  month: string;
  from_currency: string;
  to_currency: string;
  rate: string;
  source_note: string;
  entered_by: { id: string; name: string };
  entered_at: string;
  /** The newest rate of its month and pair: the one the dashboard uses. */
  current: boolean;
}

export interface FxRateInput {
  month: string;
  from_currency: string;
  to_currency: string;
  rate: string;
  source_note: string;
  /** The id of the current rate of the month and pair this one replaces; null when there is none. */
  replaces: string | null;
}

export const revenueApi = api.injectEndpoints({
  endpoints: (build) => ({
    getRevenue: build.query<Revenue, PeriodParams | void>({
      query: (params) => ({ url: "finance/revenue/", params: params || undefined }),
      providesTags: ["FxRates"],
      extraOptions: { silent: true },
    }),
    getFxRates: build.query<{ results: FxRate[]; more: boolean; /** What the money in the books is in, hidden or not: a rate may be for it. Absent from an older server. */ currencies_in_use?: string[] }, void>({
      query: () => "finance/fx-rates/",
      providesTags: ["FxRates"],
      extraOptions: { silent: true },
    }),
    /** finance.manage, with a fresh step-up (finance.fx) the base query asks for on its 403. */
    createFxRate: build.mutation<FxRate, FxRateInput>({
      query: (body) => ({ url: "finance/fx-rates/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) => (error && error.code !== "stale_version" ? [] : ["FxRates"]),
    }),
  }),
});

export const { useGetRevenueQuery, useGetFxRatesQuery, useCreateFxRateMutation } = revenueApi;
