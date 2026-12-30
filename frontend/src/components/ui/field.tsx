import { TriangleAlert } from "lucide-react";
import { Children, cloneElement, isValidElement, type ReactElement, type ReactNode, useId } from "react";

import { Label, LabelRow } from "./label";

/**
 * A form field as the design system draws it (panel-v2 "Controls", Forms): the label (12.5 px, 500) above the control, the
 * help (12 px) below. The label names the control through htmlFor: the single child gets the id, or the caller passes
 * htmlFor and sets the id itself.
 */
export function Field({ label, children, hint, htmlFor, error, required, manage }: {
  label: string; children: ReactNode; hint?: string; htmlFor?: string;
  /** What is wrong with this field: it takes the place of the help, right under the control. */
  error?: string | null;
  required?: boolean;
  /** At the end of the label's row: the link to the list the choices are kept in. */
  manage?: ReactNode;
}) {
  const generated = useId();
  const id = htmlFor ?? generated;
  const hintId = hint || error ? `${id}-hint` : undefined;
  const only = Children.only(children);
  const control = htmlFor || !isValidElement(only)
    ? only
    : cloneElement(only as ReactElement<{ id?: string; "aria-describedby"?: string }>, {
      id,
      "aria-describedby": [(only.props as { "aria-describedby"?: string })["aria-describedby"], hintId].filter(Boolean).join(" ") || undefined,
    });
  return (
    <div className="flex w-full min-w-0 flex-col items-start gap-1.5 [&>input]:w-full [&>textarea]:w-full [&>button]:w-full">
      <LabelRow end={manage}><Label htmlFor={id} required={required}>{label}</Label></LabelRow>
      {control}
      <FormError id={hintId} message={error} />
      {hint && !error && <p id={hintId} className="m-0 text-[12px] leading-normal text-t3">{hint}</p>}
    </div>
  );
}

/** A form or field error: red text with a warning icon, so colour is never the only signal. */
export function FormError({ message, id }: { message?: string | null; id?: string }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" className="m-0 flex items-start gap-[5px] text-[12px] leading-normal text-bad">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[2.5px] size-[13px] shrink-0" /><span className="min-w-0">{message}</span>
    </p>
  );
}
