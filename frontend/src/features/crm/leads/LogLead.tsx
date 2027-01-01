import { FormError } from "@/components/ui/field";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText } from "../codes";
import { useGetProspectQuery } from "../crmApi";
import { LogSheet } from "./LogSheet";

/** The action's sheet for a row: it needs the whole lead (its version, which contacts it has), asked for when the button is pressed. */
export function LogLead({ id, completes, onClose, onNext }: { id: string; completes?: string; onClose: () => void; onNext?: () => void }) {
  const tx = useBoardText();
  const query = useGetProspectQuery(id);
  if (query.isError) return <FormError message={tx(crmErrorText(query.error))} />;
  return query.currentData ? <LogSheet prospect={query.currentData} completes={completes} onClose={onClose} onNext={onNext} /> : null;
}
