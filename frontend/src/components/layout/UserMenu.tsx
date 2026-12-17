import { LogOut, ShieldCheck } from "lucide-react";
import { Link } from "react-router";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { FOCUS } from "./styles";

function initials(me: Me): string {
  const source = (me.name || me.email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  const first = parts[0] ?? "?";
  const last = parts.length > 1 ? parts[parts.length - 1] ?? "" : "";
  return (last ? `${first.charAt(0)}${last.charAt(0)}` : first.slice(0, 2)).toUpperCase();
}

const item = cn("cursor-pointer gap-2 rounded-lg px-3 py-2 text-[13.5px] text-ui-ink-soft focus:bg-ui-sunken focus:text-ui-ink", FOCUS);

export function UserMenu({ me, onLogout, signingOut }: { me: Me; onLogout: () => void; signingOut: boolean }) {
  return (
    <div className="relative">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="ghost" className={cn("h-auto rounded-xl p-0 hover:bg-transparent", FOCUS)} aria-label={`User menu: ${me.name || me.email}`}>
            <Avatar className="size-9 rounded-xl">
              <AvatarFallback className="rounded-xl bg-ui-primary text-xs font-bold text-ui-on-primary">{initials(me)}</AvatarFallback>
            </Avatar>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={8}
          className="w-[260px] min-w-[260px] rounded-xl border-ui-line bg-ui-card p-1.5 text-ui-ink shadow-ui">
          <DropdownMenuLabel className="px-3 py-2.5 font-normal">
            <span className="block text-sm font-semibold capitalize text-ui-ink">{me.name || me.email}</span>
            <span className="block truncate text-[13px] text-ui-ink-muted">{me.email}</span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator className="mx-0 bg-ui-line" />
          <DropdownMenuItem asChild className={item}>
            <Link to="/account">
              <ShieldCheck className="size-4" aria-hidden="true" />
              My account and security
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem disabled={signingOut} onSelect={onLogout} className={cn(item, "text-ui-bad focus:bg-ui-bad-bg focus:text-ui-bad")}>
            <LogOut className="size-4" aria-hidden="true" />
            Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
