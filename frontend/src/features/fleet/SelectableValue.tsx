import { useT } from "@/i18n";
import { useBoardText } from "@/pages/designV2/useBoardText";

/**
 * One public value (an address or a host-key fingerprint) in full, monospace. A single click selects the whole value
 * (`select-all`), ready to copy with the keyboard or the context menu. There is no copy button: the panel makes no
 * clipboard call and offers no export of any kind (decision 22; tests/guards, the export guard). "—" when empty.
 */
export function SelectableValue({ value, label }: { value: string; label: string }) {
  const { language } = useT();
  const tx = useBoardText();
  if (!value) return <span>—</span>;
  return (
    <code dir="ltr" title={language === "ar" ? tx("Click to select all of it") : `Click to select the whole ${label.toLowerCase()}`}
      className="select-all break-all rounded bg-soft px-1 font-mono text-[13px] text-t1">
      {value}
    </code>
  );
}
