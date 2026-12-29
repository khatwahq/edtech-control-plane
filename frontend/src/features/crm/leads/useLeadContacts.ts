import { useCallback, useRef, useState } from "react";

import { crmErrorText } from "../codes";
import { type ContactField, useRevealContactMutation } from "../crmApi";

type Shown = Partial<Record<ContactField, { value?: string; error?: string }>>;

/**
 * The contacts of one lead that this person asked to see. Each is its own request, which the server records on the lead;
 * a value lives here only while the page is open, never in the store or the address, and is gone on Hide.
 */
export function useLeadContacts(prospectId: string) {
  const [reveal] = useRevealContactMutation();
  const [shown, setShown] = useState<Shown>({});
  // what is on screen or being asked for: pressing again asks (and records) nothing
  const asked = useRef(new Set<ContactField>());
  const show = useCallback(async (field: ContactField) => {
    if (asked.current.has(field)) return;
    asked.current.add(field);
    const request = reveal({ prospectId, field });
    const result = await request;
    request.reset(); // the answer is not kept in the store
    if (result.error) asked.current.delete(field);
    setShown((current) => ({ ...current, [field]: result.error ? { error: crmErrorText(result.error) } : { value: result.data.value } }));
  }, [prospectId, reveal]);
  const hide = useCallback((field: ContactField) => {
    asked.current.delete(field);
    setShown((current) => ({ ...current, [field]: undefined }));
  }, []);
  return { shown, show, hide };
}
