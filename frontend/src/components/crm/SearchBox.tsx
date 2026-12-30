import { useEffect, useRef, useState } from "react";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

/** A list's search field: it asks 300 ms after the last key, and follows the value when it is cleared from elsewhere. */
export function SearchBox({ label, value, onChange, maxLength, className }: { label: string; value: string; onChange: (value: string) => void; maxLength?: number; className?: string }) {
  const [text, setText] = useState(value);
  const [seen, setSeen] = useState(value);
  const latest = useRef(onChange);
  latest.current = onChange;
  if (seen !== value) {
    setSeen(value);
    if (text.trim() !== value) setText(value);
  }
  useEffect(() => {
    if (text.trim() === value) return;
    const timer = window.setTimeout(() => latest.current(text.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [text, value]);
  return <Input type="search" aria-label={label} placeholder={label} value={text} maxLength={maxLength} onChange={(event) => setText(event.target.value)} className={cn("h-8 w-[300px] max-w-full max-[760px]:w-full", className)} />;
}
