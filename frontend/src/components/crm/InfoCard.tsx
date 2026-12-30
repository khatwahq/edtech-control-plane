import type { ReactNode } from "react";
import { Link } from "react-router";

import { useBoardText } from "@/pages/designV2/useBoardText";

/** The CRM's four card colours (a soft surface and a stronger icon tile), the first in the Khatwa palette. */
const TONES = {
  primary: { card: "bg-brand-soft", icon: "bg-primary" },
  yellow: { card: "bg-yellow_card_soft", icon: "bg-yellow_card" },
  red: { card: "bg-red_card_soft", icon: "bg-red_card" },
  green: { card: "bg-green_card_soft", icon: "bg-green_card" },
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
  const tx = useBoardText();
  const content = (
    <>
      <div className={`icon w-fit p-2 rounded-lg text-white ${TONES[tone].icon}`}>
        {icon}
      </div>
      {value === undefined ? (
        <div role="status" aria-label={tx("Loading {name}").replace("{name}", name)} className="mt-4 h-8 w-16 rounded bg-gray-200 animate-pulse" />
      ) : (
        <h2 className="text-2xl font-semibold mt-4">{value.toLocaleString()}</h2>
      )}
      <h3 className="text-base font-medium mb-1 text-gray-800">{name}</h3>
      {detail && <p className="text-sm text-gray-700">{detail}</p>}
    </>
  );
  const props = { className: `w-full p-5 rounded-lg ${TONES[tone].card}` };
  return to
    ? <Link {...props} to={to} aria-label={value === undefined ? name : `${name}: ${value}`}>{content}</Link>
    : <div {...props}>{content}</div>;
}
