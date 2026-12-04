import { Children, cloneElement, isValidElement, type ReactElement, type ReactNode, useId } from "react";

import { Label } from "./label";

/**
 * The colon the CRM's form labels end with ("Client Name:", "Budget:"). It is drawn by CSS, so a field's accessible
 * name stays the plain label ("Client name", not "Client name:"). The CRM's filter labels and sign-in pages have none.
 */
export const LABEL_COLON = "after:content-[':']";

/**
 * A form field laid out as in the CRM's Add Lead modal (components/leads/AddLead.tsx): a column with gap-4 between the
 * label, the control (h-12, full width) and the helper text (the CRM's text-sm text-muted-foreground). The label names the
 * control through htmlFor: the single child gets the id, or the caller passes htmlFor and sets the id itself.
 */
export function Field({ label, children, hint, htmlFor, colon = true }: {
  label: string; children: ReactNode; hint?: string; htmlFor?: string;
  /** The CRM's form colon; off on the sign-in pages, whose CRM page shows no labels at all. */
  colon?: boolean;
}) {
  const generated = useId();
  const id = htmlFor ?? generated;
  const hintId = hint ? `${id}-hint` : undefined;
  const only = Children.only(children);
  const control = htmlFor || !isValidElement(only)
    ? only
    : cloneElement(only as ReactElement<{ id?: string; "aria-describedby"?: string }>, {
      id,
      "aria-describedby": [(only.props as { "aria-describedby"?: string })["aria-describedby"], hintId].filter(Boolean).join(" ") || undefined,
    });
  return (
    <div className="flex flex-col items-start gap-4 [&>input]:h-12 [&>input]:w-full [&>textarea]:w-full [&>button]:w-full">
      <Label htmlFor={id} className={colon ? LABEL_COLON : undefined}>{label}</Label>
      {control}
      {hint && <p id={hintId} className="text-sm text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** A form or field error, as the CRM's Add Lead modal prints one: red text under the field. */
export function FormError({ message }: { message?: string | null }) {
  if (!message) return null;
  return <p role="alert" className="text-sm text-red-600">{message}</p>;
}
