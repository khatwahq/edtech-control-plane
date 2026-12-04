/** A date the server sent as YYYY-MM-DD, shown in the reader's locale (as that calendar day, not shifted by time zone). */
export function Day({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{new Date(`${value}T00:00:00`).toLocaleDateString()}</time> : <>—</>;
}
