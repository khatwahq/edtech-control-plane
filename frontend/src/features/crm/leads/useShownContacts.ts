import { useCallback, useRef, useState } from "react";

import type { ApiError } from "@/lib/api/errors";

import { crmErrorText } from "../codes";
import { type ContactField, type Prospect, useRevealContactMutation } from "../crmApi";

export interface ShownContact { value?: string; error?: string }

/**
 * The numbers this person asked to see on the list. Each one is its own request, which the server records in the audit
 * log; it is kept here only while the page is open, never in the store or the address.
 */
export function useShownContacts() {
  const [reveal] = useRevealContactMutation();
  const [shown, setShown] = useState<Record<string, ShownContact>>({});
  // what is on screen or being asked for: pressing again asks (and records) nothing
  const asked = useRef(new Map<string, ContactField>());
  const show = useCallback(async (prospect: Pick<Prospect, "id" | "has_whatsapp">, field: ContactField) => {
    const ask = async (which: ContactField) => {
      const request = reveal({ prospectId: prospect.id, field: which });
      const result = await request;
      request.reset(); // the answer is not kept in the store
      return result;
    };
    if (asked.current.get(prospect.id) === field) return;
    asked.current.set(prospect.id, field);
    let which = field;
    let result = await ask(field);
    // the masked number of a lead without a phone is its WhatsApp number: the row does not say which one it is
    if (field === "phone" && prospect.has_whatsapp && (result.error as ApiError | undefined)?.code === "contact_not_set") { which = "whatsapp"; result = await ask(which); }
    if (result.error) asked.current.delete(prospect.id);
    else asked.current.set(prospect.id, which);
    setShown((current) => ({ ...current, [prospect.id]: result.error ? { error: crmErrorText(result.error) } : { value: result.data.value } }));
  }, [reveal]);
  return { shown, show };
}
