import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { Kbd } from "./Kbd";

/** The line under a keyboard list: "J K to move, Enter to open". */
export function KeyHints({ className }: { className?: string }) {
  const { t } = useT();
  return (
    <p className={cn("flex flex-wrap items-center gap-1.5 px-4 py-2.5 text-section text-t3", className)}>
      <span className="flex gap-1"><Kbd>J</Kbd><Kbd>K</Kbd></span> {t("keys.move")} · <Kbd>Enter</Kbd> {t("keys.open")}
    </p>
  );
}
