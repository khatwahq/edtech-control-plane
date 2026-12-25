import { clientReaders, financeReaders, paymentReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { cairoToday, formatDayIn, formatDayShortIn } from "@/lib/datetime";

import type { Payment } from "../financeApi";

/** What this person may do on the Finance page (UI only: the API checks again). */
export function useFinanceAccess() {
  const me = useMe();
  const any = (keys: string[]) => keys.some((key) => hasPermission(me, key));
  return {
    readsFinance: any(financeReaders), readsPayments: any(paymentReaders), readsAll: hasPermission(me, "finance.view"), readsClients: any(clientReaders),
    canManage: hasPermission(me, "finance.manage"), canRecord: hasPermission(me, "finance.record_payment"),
  };
}

/** A day without its year while it is this year, as the board writes it. */
export function useDayText() {
  const { language } = useT();
  return (day: string) => (day.slice(0, 4) === cairoToday().slice(0, 4) ? formatDayShortIn(day, language) : formatDayIn(day, language));
}

/** A count and its word, as Arabic counts: one, two, 3 to 10, then the rest. */
export function useCount() {
  const { language } = useT();
  return (n: number, word: "contract" | "invoice" | "client" | "day" | "mismatch") => {
    if (language !== "ar") return `${n} ${n === 1 ? word : word === "mismatch" ? "mismatches" : `${word}s`}`;
    const [one, two, few, many] = COUNTED[word];
    return n === 1 ? one : n === 2 ? two : `${n} ${n >= 3 && n <= 10 ? few : many}`;
  };
}

const COUNTED = {
  contract: ["عقد واحد", "عقدين", "عقود", "عقد"],
  invoice: ["فاتورة", "فاتورتين", "فواتير", "فاتورة"],
  client: ["عميل واحد", "عميلين", "عملاء", "عميل"],
  day: ["يوم", "يومين", "أيام", "يوم"],
  mismatch: ["عدم تطابق واحد", "عدم تطابق لعميلين", "عملاء مش متطابقين", "عميل مش متطابق"],
} as const;

/** Whether the payment or refund still counts. */
export const standing = (row: Payment) => row.kind !== "reversal" && !row.reversed_by;
/** The invoice links of a payment that still count. */
export const counted = (row: Payment) => (row.allocations ?? []).filter((link) => link.state === "counted");
