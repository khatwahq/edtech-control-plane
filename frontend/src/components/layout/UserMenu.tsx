import { Button } from "@/components/ui/button";
import { LogOut, ShieldCheck } from "lucide-react";
import { Link } from "react-router";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Me } from "@/lib/api/api";

function initials(me: Me): string {
  const source = (me.name || me.email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  const first = parts[0] ?? "?";
  const last = parts.length > 1 ? parts[parts.length - 1] ?? "" : "";
  return (last ? `${first.charAt(0)}${last.charAt(0)}` : first.slice(0, 2)).toUpperCase();
}

export function UserMenu({ me, onLogout, signingOut }: { me: Me; onLogout: () => void; signingOut: boolean }) {
  return (
    <div className="relative">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button type="button" variant="ghost" className="h-auto p-0 rounded-full" aria-label={`User menu: ${me.name || me.email}`}>
            <Avatar className="rounded-full">
              <AvatarFallback>{initials(me)}</AvatarFallback>
            </Avatar>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={8} className="w-[260px] min-w-[260px] rounded-lg bg-white p-0 py-1 shadow-xl">
          <DropdownMenuLabel className="px-4 py-3 font-normal">
            <span className="block text-sm font-medium text-primary capitalize">{me.name || me.email}</span>
            <span className="block truncate text-sm text-gray-500">{me.email}</span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator className="mx-0" />
          <DropdownMenuItem asChild className="cursor-pointer rounded-none px-4 py-2 hover:bg-brand-soft focus:bg-brand-soft focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
            <Link to="/account">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                My account and security
              </div>
            </Link>
          </DropdownMenuItem>
          <DropdownMenuSeparator className="mx-0" />
          <DropdownMenuItem disabled={signingOut} onSelect={onLogout}
            className="cursor-pointer rounded-none bg-brand-soft px-4 py-2 text-red-600 focus:bg-red-50 focus:text-red-600 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
            <div className="flex items-center gap-2">
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Sign out
            </div>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
