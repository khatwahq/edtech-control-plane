import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/**
 * Every code the expense, vendor and category writes refuse a request with (backend expenses/services.py, ledger.py,
 * exceptions.py), in plain words. The Arabic of each sentence is in designBoardsExpenses.ts under the English text; none
 * repeats a value the person typed.
 */
export const EXPENSE_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the finance.expenses.manage permission for this.",
  not_found: "This no longer exists. Reload the page.",
  allocation_sum: "The parts counted on clients and services must add up to the amount.",
  already_reversed: "This expense has already been reversed.",
  cannot_reverse_reversal: "A reversal cannot be reversed: add the expense again.",
  invalid_billing: "Choose how the vendor bills.",
  due_day_not_used: "This way of billing has no due day.",
  due_month_not_used: "Only a yearly vendor has a due month.",
  incomplete_due_date: "Give the due day and its month together, or neither.",
  invalid_owner: "Choose an active staff member.",
  category_required: "Choose a category.",
  cycle_without_recurring: "Say it repeats, or leave the cycle out.",
  empty_line: "Each part names a client, a service, or both.",
  inactive_category: "This category is switched off. Choose another.",
  inactive_vendor: "This vendor is switched off. Choose another.",
  incomplete_fx: "Give the exchange rate and its currency together, or neither.",
  invalid_amount: "Write how much you paid, above zero.",
  invalid_currency: "Choose a currency.",
  invalid_cycle: "Say how often it repeats: monthly or yearly.",
  invalid_date: "Choose the day the money was spent.",
  invalid_fx_rate: "Write the exchange rate as a number above zero.",
  invalid_service: "Choose a service from the list.",
  label_has_number: "Give the card or account a name, never its number.",
  name_required: "Write a name.",
  name_taken: "This name is already used. Choose another.",
  reason_required: "Say why you are reversing it.",
  repeated_line: "Each client and service is counted once.",
  same_currency: "An exchange rate is between two different currencies.",
  spent_in_future: "The day cannot be in the future.",
  too_long: "This is too long. Shorten it.",
  too_many_lines: "Too many parts: at most 50.",
  unknown_category: "This category does not exist. Reload the page.",
  unknown_client: "A client you chose does not exist. Reload the page.",
  unknown_vendor: "This vendor does not exist. Reload the page.",
  stale_version: "Someone else changed this meanwhile. It has been reloaded: review it and save again.",
  version_required: "This page is out of date. Reload it and try again.",
  file_required: "Choose one file.",
  receipt_empty: "This file is empty.",
  receipt_too_big: "This file is too big. A receipt can be up to 5 MB.",
  receipt_type: "Use a PDF, PNG, JPG or WebP file.",
  receipt_mismatch: "The file is not the type its name says. Export it again.",
  receipt_mixed: "This file holds more than one format. Export it again.",
  receipt_repeated: "This file is already a receipt of this expense.",
  receipt_on_reversal: "A receipt goes with the expense, not with its reversal.",
  too_many_receipts: "This expense cannot take more receipts.",
  already_withdrawn: "This receipt has already been withdrawn.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
};

export const isStale = (error: unknown) => (error as Partial<ApiError> | undefined)?.code === "stale_version";

/** The English sentence for a refused request (the caller passes it through `tx`); the panel's usual words for the rest. */
export function expenseErrorKey(error: unknown): string {
  const code = (error as Partial<ApiError> | undefined)?.code;
  return (code && EXPENSE_REFUSAL_TEXT[code]) || describeApiError(error);
}
