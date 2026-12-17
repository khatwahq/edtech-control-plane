import { Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { FOCUS } from "./styles";
import { useTheme } from "./theme";

/** The header's dark-mode switch: pressed while the panel is dark. */
export function ThemeToggle() {
  const { dark, toggle } = useTheme();
  return (
    <Button type="button" variant="ghost" onClick={toggle} aria-pressed={dark} aria-label="Dark mode" title="Dark mode"
      className={cn("h-9 w-9 rounded-xl p-0 text-ui-ink-soft hover:bg-ui-sunken hover:text-ui-ink", FOCUS)}>
      {dark ? <Sun className="size-[18px]" aria-hidden="true" /> : <Moon className="size-[18px]" aria-hidden="true" />}
    </Button>
  );
}
