import type { ReactNode } from "react";

/** A number of an invoice, a server's label, a version: parts of Latin letters and digits held together by hyphens. A label may have no digit ("demo-staging"), so a hyphenated word stays whole too. */
const CODE = /([A-Za-z0-9._]+(?:-[A-Za-z0-9._]+)+)/;

/** A sentence whose codes stay on one line: "DEMO-SEED-H01-12" never ends one line and begins the next. */
export function unbroken(text: ReactNode): ReactNode {
  if (typeof text !== "string" || !CODE.test(text)) return text;
  return text.split(CODE).map((part, index) => (index % 2 ? <span key={index} className="whitespace-nowrap">{part}</span> : part));
}
