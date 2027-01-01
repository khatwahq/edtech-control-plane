import { useEffect, useRef } from "react";

/** L and W act on the row in focus. The handler says whether it did something; typing, a dialog or a held modifier is never a shortcut. */
export function useLeadKeys(typing: (target: EventTarget | null) => boolean, act: (key: "l" | "w") => boolean) {
  const latest = useRef(act);
  latest.current = act;
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || typing(event.target)) return;
      // by the key's place too, so the shortcuts work with an Arabic keyboard
      const key = event.code === "KeyL" ? "l" : event.code === "KeyW" ? "w" : event.key.toLowerCase();
      if ((key === "l" || key === "w") && latest.current(key)) event.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [typing]);
}
