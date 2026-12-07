import { formatDay } from "@/lib/datetime";

/** A date the server sent as YYYY-MM-DD, as "7 Mar 2027" (that calendar day, not shifted by any time zone). */
export function Day({ value }: { value: string | null }) {
  const text = formatDay(value);
  return value && text !== "—" ? <time dateTime={value}>{text}</time> : <>—</>;
}
