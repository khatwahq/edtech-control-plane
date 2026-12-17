import type { ReactNode } from "react";
import { Link } from "react-router";

/** The CRM's four card colours (a soft surface and a stronger icon tile), the first in the Khatwa palette. */
const TONES = {
  primary: { card: "bg-ui-tint-primary", icon: "bg-ui-primary text-ui-on-primary" },
  yellow: { card: "bg-ui-warn-bg", icon: "bg-ui-warn text-ui-card" },
  red: { card: "bg-ui-bad-bg", icon: "bg-ui-bad text-ui-card" },
  green: { card: "bg-ui-good-bg", icon: "bg-ui-good text-ui-card" },
} as const;

interface InfoCardProps {
  icon: ReactNode;
  tone: keyof typeof TONES;
  name: string;
  value: number | undefined;
  detail?: string;
  to?: string;
}

export default function InfoCard({ icon, tone, name, value, detail, to }: InfoCardProps) {
  const content = (
    <>
      <div className={`icon w-fit p-2 rounded-lg ${TONES[tone].icon}`}>
        {icon}
      </div>
      {value === undefined ? (
        <div role="status" aria-label={`Loading ${name}`} className="mt-4 h-8 w-16 rounded bg-ui-sunken animate-pulse" />
      ) : (
        <h2 className="text-2xl font-semibold mt-4 text-ui-ink">{value.toLocaleString()}</h2>
      )}
      <h3 className="text-base font-medium mb-1 text-ui-ink">{name}</h3>
      {detail && <p className="text-sm text-ui-ink-soft">{detail}</p>}
    </>
  );
  const props = { className: `w-full p-5 rounded-2xl ${TONES[tone].card}` };
  return to
    ? <Link {...props} to={to} aria-label={value === undefined ? name : `${name}: ${value}`}>{content}</Link>
    : <div {...props}>{content}</div>;
}
