import { ChevronDown, LogOut, PanelLeftClose, PanelLeftOpen, ShieldCheck } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { BrandMark } from "@/components/brand/BrandMark";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useLogoutMutation } from "@/features/auth/authApi";
import type { Me } from "@/lib/api/api";
import { announceSignedOut } from "@/lib/api/signOutBroadcast";

function initials(me: Me): string {
  const source = (me.name || me.email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  const first = parts[0] ?? "?";
  const last = parts.length > 1 ? parts[parts.length - 1] ?? "" : "";
  return (last ? `${first.charAt(0)}${last.charAt(0)}` : first.slice(0, 2)).toUpperCase();
}

/** Top bar: the sidebar toggle, the brand, and the user menu (who is signed in, account security, sign out). */
export function Header({ me, collapsed, onToggleSidebar }: { me: Me; collapsed?: boolean; onToggleSidebar?: () => void }) {
  const [logout, state] = useLogoutMutation();
  const navigate = useNavigate();

  async function signOut() {
    await logout(); // the server destroys the session record; whatever it answers, nothing is kept here
    announceSignedOut(); // the other tabs of the panel leave their pages and empty their caches too
    // The login page empties the API cache when it mounts, once these pages are gone: emptying it here, while they are
    // still mounted, would make them fetch their data (client contacts included) again.
    navigate("/login", { replace: true });
  }

  return (
    <header className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-surface px-3">
      {onToggleSidebar && (
        <Button variant="ghost" size="icon" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-controls="main-nav" aria-expanded={!collapsed} onClick={onToggleSidebar}>
          {collapsed ? <PanelLeftOpen aria-hidden="true" className="h-4 w-4 rtl:-scale-x-100" />
            : <PanelLeftClose aria-hidden="true" className="h-4 w-4 rtl:-scale-x-100" />}
        </Button>
      )}
      <BrandMark size="sm" />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" aria-label={`User menu: ${me.name || me.email}`}
            className="ms-auto flex items-center gap-2 rounded-control px-2 py-1 hover:bg-surface-soft">
            <span aria-hidden="true" className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-caption font-semibold text-on-primary">
              {initials(me)}
            </span>
            <span className="hidden text-start sm:block">
              <span className="block text-label font-medium text-ink">{me.name}</span>
              <span className="block text-caption text-ink-muted">{me.email}</span>
            </span>
            <ChevronDown aria-hidden="true" className="h-4 w-4 text-ink-muted" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-60">
          <DropdownMenuLabel className="font-normal">
            <span className="block text-label font-medium text-ink">{me.name || me.email}</span>
            <span className="block truncate text-caption text-ink-muted">{me.email}</span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link to="/account"><ShieldCheck aria-hidden="true" className="h-4 w-4" />My account and security</Link>
          </DropdownMenuItem>
          <DropdownMenuItem disabled={state.isLoading} onSelect={() => void signOut()}>
            <LogOut aria-hidden="true" className="h-4 w-4" />Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </header>
  );
}
