import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { useT } from "@/i18n";

/**
 * Recovery codes, shown once (SECURITY_AND_PERMISSIONS.md §5.2). They live only in this component's memory. The panel
 * offers no download or copy button (the no-export rule): the person writes them down or copies them by hand.
 * Nothing is written to browser storage.
 */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const { t } = useT();
  const storedId = useId();
  const [stored, setStored] = useState(false);

  return (
    <div className="flex flex-col gap-[18px]">
      <p className="m-0 text-[13.5px] leading-[1.65] text-t2 ar:text-[14px]">
        {t("auth.recovery.intro")}
      </p>
      <ol className="m-0 grid list-none grid-cols-2 gap-2 rounded-[10px] bg-soft px-3.5 py-3 font-mono text-[13.5px] text-t1" aria-label={t("auth.recovery.listLabel")}>
        {codes.map((code) => (
          <li key={code}><bdi dir="ltr">{code}</bdi></li>
        ))}
      </ol>
      <div className="flex items-center gap-2.5">
        <Checkbox id={storedId} checked={stored} onCheckedChange={(checked) => setStored(checked === true)} />
        <label htmlFor={storedId} className="text-[13.5px] text-t1 ar:text-[14px]">{t("auth.recovery.stored")}</label>
      </div>
      <Button className="w-full" disabled={!stored} onClick={onDone}>
        {t("common.continue")}
      </Button>
    </div>
  );
}
