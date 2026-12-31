import { useT } from "@/i18n";
import { formatClock, formatInstantDayShortIn } from "@/lib/datetime";

import type { SiteServer } from "./siteSettingsApi";

/** "31 Dec · 14:55", on Cairo's clock. */
export function useWhen() {
  const { language } = useT();
  return (value: string) => `${formatInstantDayShortIn(value, language)} · ${formatClock(value)}`;
}

/** Names in a sentence, in the language's own list form. */
export const namesOf = (servers: SiteServer[], language: "en" | "ar") => servers.map((server) => server.name).join(language === "ar" ? "، " : ", ");
