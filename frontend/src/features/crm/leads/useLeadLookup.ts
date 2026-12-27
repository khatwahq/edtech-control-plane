import { useState } from "react";

import { type Prospect, useLookupProspectsMutation } from "../crmApi";
import { looksLikeContact } from "../format";

/**
 * The search box of the leads. A name or a brand is the list's own search, in the address; a phone number or an email is
 * looked up with a POST. The number and what it found stay in this component: never in the address or the store.
 */
export function useLeadLookup(search: string, onSearch: (text: string) => void) {
  const [lookup, setLookup] = useState<string | null>(null);
  const [found, setFound] = useState<Prospect[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [run, state] = useLookupProspectsMutation();
  const clear = () => { setLookup(null); setFound(null); setError(null); };
  async function submit(text: string) {
    clear();
    if (!looksLikeContact(text)) { onSearch(text); return; }
    setLookup(text);
    if (search) onSearch("");
    const request = run(text.includes("@") ? { email: text } : { phone: text });
    const result = await request;
    request.reset(); // neither the number nor the answer is kept in the store
    if (result.error) setError(result.error);
    else setFound(result.data.results);
  }
  return { lookup, found, error, loading: state.isLoading, submit, clear };
}
