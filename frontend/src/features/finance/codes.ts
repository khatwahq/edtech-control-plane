import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import type { PaymentState } from "./financeApi";

/**
 * Every code finance's contract and Settings writes refuse a request with (backend finance/services.py,
 * finance/finance_settings.py, finance/exceptions.py), in plain words. A test (codes.test.ts) reads those files and fails
 * when a code there has no sentence here. None repeats a value the person typed.
 */
export const FINANCE_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission for this.",
  not_found: "This client or contract no longer exists. Reload the page.",
  invalid_number: "Give the contract's number.",
  number_taken: "This client already has a contract with this number.",
  archived: "This client is archived. Restore it before giving it a contract.",
  contract_overlap: "The client's earlier contract is still in force on this start date. End it first.",
  support_before_contract: "The client's support ends before this contract starts. Change the support end first.",
  unknown_package: "That features package does not exist.",
  contract_ended: "This contract has ended, so it takes no new version. Record a new contract instead.",
  version_overlap: "A new version must start after the newest one: versions never overlap and are never changed.",
  already_ended: "This contract has already ended.",
  ends_before_version: "A contract ends on or after its newest version's start.",
  reason_required: "Give the reason the contract ends.",
  commission_model_retired: "The tiered model is retired. Choose student bands, a flat monthly fee, minimum or percent, or percent.",
  invalid_model: "Choose a commission model.",
  tiers_not_tiered: "Tiers belong only to the retired tiered model.",
  bands_not_student_band: "Bands are only for the student bands model.",
  invalid_bands: "Check the bands: at most 10, the first from 1 student, each from more students than the one before, and each rate at most 100 %.",
  cap_below_minimum: "The cap cannot be below the minimum.",
  no_default_terms: "The finance settings have no default commission terms yet. Set them first, or give this version its own terms.",
  invalid_currency: "Give a currency as its three-letter ISO code, in capitals.",
  invalid_count_source: "Choose which student count picks the band.",
  invalid_days: "Give a whole number of days from 1 to 365.",
  invalid_name: "Give the company's name on one line, at most 200 characters.",
  stale_version: "Someone else changed this meanwhile, so nothing was saved. It has been reloaded: review it and save again.",
  version_required: "This page is out of date. Reload it and try again.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

/** The sentence for a refused finance request: finance's own words first, then the panel's usual ones. */
export function financeErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(FINANCE_REFUSAL_TEXT, code) ? FINANCE_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function isStale(error: unknown): boolean {
  return (error as Partial<ApiError> | null)?.code === "stale_version";
}

/**
 * Every code a conflict resolution is refused with (backend finance/conflicts.py, finance/exceptions.py), in plain
 * words. A test (codes.test.ts) reads those files and fails when a code there has no sentence here.
 */
export const CONFLICT_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need both finance permissions, finance.view and finance.manage, to resolve a conflict.",
  not_found: "This report does not exist any more. Go back to the alerts.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version:
    "Someone else resolved this conflict, or another conflicting report came in, while you were deciding. Nothing was changed. The page shows it as it is now: look again before you choose.",
  conflict_closed: "This conflict is already resolved. Nothing was changed.",
  unknown_choice: "That report is not one of this conflict's open choices any more. Reload the page.",
  conflict_outdated:
    "A newer version of this month's report has already settled the numbers, so another report of this version cannot be used. Keep the first report: that closes the conflict.",
  candidate_key_revoked: "The key that signed this report has been revoked since, so it cannot be used.",
};

export function conflictErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(CONFLICT_REFUSAL_TEXT, code) ? CONFLICT_REFUSAL_TEXT[code]! : describeApiError(error);
}

/**
 * Every code a month's exchange rate is refused with (backend finance/fx.py, finance/exceptions.py), in plain words. A
 * test (codes.test.ts) reads those files and fails when a code there has no sentence here.
 */
export const FX_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission to enter a rate.",
  invalid_month: "Give the month as YYYY-MM.",
  month_in_future: "A rate is entered for this month or an earlier one.",
  invalid_currency: "Give each currency as its three-letter ISO code, in capitals.",
  same_currency: "A rate converts between two different currencies.",
  invalid_rate: "Write the rate in digits with at most one dot: above zero, at most 10 significant digits and 10 decimals.",
  note_too_long: "The source note is at most 100 characters.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version: "Someone else entered a rate for this month and pair meanwhile, so nothing was saved. The list is reloaded: check it and enter yours again if it is still needed.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

export function fxErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(FX_REFUSAL_TEXT, code) ? FX_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function errorCode(error: unknown): string | undefined {
  return (error as Partial<ApiError> | null)?.code;
}

/**
 * Every code an invoice write is refused with (backend finance/invoices.py, finance/exceptions.py), in plain words. A
 * test (codes.test.ts) reads those files and fails when a code there has no sentence here. None repeats an amount.
 */
export const INVOICE_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission for this.",
  business_numbers_hidden:
    "This invoice carries a commission line, which shows the client's sales: you also need the clients.business_metrics permission.",
  not_found: "This invoice no longer exists. Reload the page.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version: "Someone else changed this invoice meanwhile, so nothing was saved. It has been reloaded: review it and try again.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
  reason_required: "Give the reason.",
  too_long: "The reason is too long: at most 500 characters.",
  invalid_amount: "Give an amount above zero.",
  invalid_reason_code: "Choose why the invoice is void.",
  issuing_disabled: "Issuing invoices is switched off on this panel, so nothing was issued.",
  not_a_draft: "This invoice has been issued already: it no longer takes this change.",
  empty_invoice: "This draft has no line, so there is nothing to issue.",
  negative_total: "The draft's total is below zero. Change its adjustments first.",
  stale_draft: "An adjustment on this draft is now on another invoice. Rebuild the draft first.",
  already_void: "This invoice is void already.",
  not_issued: "Only an issued invoice takes this. A draft is rebuilt instead.",
  has_payments: "A payment is linked to this invoice: unlink it first.",
  has_credit_notes: "This invoice has a credit note, so it is not voided. Credit the rest instead.",
  credit_exceeds_total: "The credit notes would add up to more than the invoice's total.",
  invoice_exists: "This month already has an invoice for the client.",
  draft_exists: "This month already has a draft for the client.",
  already_issued: "This month already has an issued invoice for the client.",
  invalid_period: "Choose a month.",
  period_open: "Only a closed month is invoiced.",
  no_contract: "No contract version was in force in this month.",
};

export function invoiceErrorText(error: unknown): string {
  const code = errorCode(error);
  return code && Object.hasOwn(INVOICE_REFUSAL_TEXT, code) ? INVOICE_REFUSAL_TEXT[code]! : describeApiError(error);
}

/**
 * Every code an invoice's email is refused with (PR F9; backend finance/delivery.py, and the invoice lookups it shares
 * with finance/invoices.py), in plain words. A test (codes.test.ts) reads delivery.py and fails when a code there has no
 * sentence here. None repeats an amount or an address.
 */
export const SEND_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.manage permission to email an invoice.",
  contacts_hidden: "You need the clients.view permission to see this client's contacts, so you cannot choose who receives it.",
  business_numbers_hidden:
    "This invoice carries a commission line, which shows the client's sales: you also need the clients.business_metrics permission.",
  not_found: "This invoice or credit note no longer exists. Reload the page.",
  not_issued: "Only an issued invoice is emailed. Issue this draft first.",
  invoice_void: "This invoice is void, so it is not emailed.",
  invalid_contact: "Choose one of this client's contacts that has an email address.",
  company_name_missing: "Set the company name in the finance settings first: the email names who it is from.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

export function sendErrorText(error: unknown): string {
  const code = errorCode(error);
  return code && Object.hasOwn(SEND_REFUSAL_TEXT, code) ? SEND_REFUSAL_TEXT[code]! : describeApiError(error);
}

/**
 * Every code a payment write is refused with (backend finance/payments.py, finance/exceptions.py), in plain words. A
 * test (codes.test.ts) reads those files and fails when a code there has no sentence here. The two duplicate warnings
 * are not refusals: the dialog shows them with the server's words (the first match's day) and asks for a reason.
 */
export const PAYMENT_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.record_payment permission for this.",
  not_found: "This client or payment no longer exists. Reload the page.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
  invalid_kind: "Record a payment or a refund.",
  invalid_method: "Choose how the money came.",
  invalid_amount: "Give the amount above zero.",
  invalid_currency: "Give a currency as its three-letter ISO code, in capitals.",
  invalid_date: "Choose the day the money was received.",
  received_in_future: "The day received cannot be in the future.",
  too_long: "A field is too long: the reference takes at most 100 characters, a note or reason 500.",
  invalid_confirmation: "Confirm the duplicate warning again.",
  invalid_duplicate_reason: "Choose why this is not a duplicate.",
  duplicate_reason_required: "Say why this is not a duplicate.",
  note_required: "Explain the reason in the note.",
  duplicate_reference: "Another row of this client has the same reference. Check it; if this one is separate, confirm with a reason.",
  possible_duplicate: "A matching row of this client was received within 7 days. Check it; if this one is separate, confirm with a reason.",
  reason_required: "Give the reason for the reversal.",
  already_reversed: "This payment has already been reversed. The list has been reloaded.",
  cannot_reverse_reversal: "A reversal cannot be reversed. Record the payment again instead.",
};

export function paymentErrorText(error: unknown): string {
  const code = errorCode(error);
  return code && Object.hasOwn(PAYMENT_REFUSAL_TEXT, code) ? PAYMENT_REFUSAL_TEXT[code]! : describeApiError(error);
}

/** The link and unlink refusals from finance/payment_links.py, and the payment step-up. */
export const LINK_REFUSAL_TEXT: Record<string, string> = {
  different_client: "The payment and invoice belong to different clients.",
  different_currency: "The payment and invoice are in different currencies.",
  invoice_not_issued: "Issue this invoice before linking a payment.",
  invoice_void: "This invoice is void and cannot be paid.",
  not_a_payment: "Only a payment received can be linked to an invoice.",
  payment_reversed: "This payment was reversed and cannot be linked.",
  already_linked: "This payment is already linked to an invoice.",
  would_overpay: "This payment is more than what is still owed on the invoice.",
  not_linked: "This payment is already unlinked.",
  link_changed: "This payment was linked to another invoice meanwhile. Reload and look again.",
  link_refused: "This payment could not be linked to this invoice.",
  reason_required: "Give the reason for unlinking.",
  too_long: "Keep the reason to 500 characters or fewer.",
  not_found: "This payment or invoice could not be found. Reload the page.",
  permission_denied: "You need permission to record payments and see invoices.",
  business_numbers_hidden: "Needs the business numbers permission.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

export function linkErrorText(error: unknown): string {
  const code = errorCode(error);
  return code && Object.hasOwn(LINK_REFUSAL_TEXT, code) ? LINK_REFUSAL_TEXT[code]! : "The request could not be completed. Try again.";
}

export const PAYMENT_STATE_TEXT: Record<PaymentState, string> = {
  unpaid: "Unpaid", partly_paid: "Partly paid", paid: "Paid", credited: "Credited",
};

/** The duplicate warnings of a payment (design/finance.md §9.3, decision 45): confirmed with a reason, never a block. */
export function isDuplicateWarning(error: unknown): boolean {
  const code = errorCode(error);
  return code === "duplicate_reference" || code === "possible_duplicate";
}

/** The words of finance's fixed lists (backend finance/models.py), each checked against the backend by codes.test.ts. */
export const INVOICE_STATUS_TEXT: Record<string, string> = { draft: "Draft", issued: "Issued", overdue: "Overdue", void: "Void" };
export const VOID_REASON_TEXT: Record<string, string> = {
  issued_in_error: "Issued in error",
  wrong_client: "Wrong client",
  wrong_amount: "Wrong amount",
  other: "Other",
};
export const LINE_KIND_TEXT: Record<string, string> = { base_fee: "Base fee", commission: "Commission", adjustment: "Adjustment" };
export const PAYMENT_KIND_TEXT: Record<string, string> = { payment: "Payment", refund: "Refund", reversal: "Reversal" };
export const METHOD_TEXT: Record<string, string> = {
  bank_transfer: "Bank transfer",
  instapay: "InstaPay",
  wallet: "Mobile wallet",
  cash: "Cash",
  other: "Other",
};
export const DUPLICATE_REASON_TEXT: Record<string, string> = {
  separate_payment: "It is a separate payment",
  other: "Other (explain in the note)",
};

/** A fixed list's words for a code, or the code itself when the panel does not know it yet. */
export function labelOf(labels: Record<string, string>, code: string | null | undefined): string {
  if (!code) return "—";
  return Object.hasOwn(labels, code) ? labels[code]! : code;
}
