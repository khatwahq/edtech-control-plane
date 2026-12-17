import { Menu, PanelLeft } from "lucide-react";
import { useLocation, useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { useLogoutMutation } from "@/features/auth/authApi";
import type { Me } from "@/lib/api/api";
import { announceSignedOut } from "@/lib/api/signOutBroadcast";
import { cn } from "@/lib/utils";

import { pageContext } from "./navigation";
import { FOCUS } from "./styles";
import { ThemeToggle } from "./ThemeToggle";
import { UserMenu } from "./UserMenu";

interface HeaderProps {
  me: Me;
  /** The docked sidebar is wide (true) or collapsed to icons (false). */
  isSidebarOpen: boolean;
  onToggleSidebar: () => void;
  /** Below md: opens the drawer. */
  onOpenDrawer: () => void;
}

const menuButton = cn("h-9 w-9 rounded-xl p-0 text-ui-ink-soft hover:bg-ui-sunken hover:text-ui-ink", FOCUS);

export function Header({ me, onToggleSidebar, isSidebarOpen, onOpenDrawer }: HeaderProps) {
  const [logout, state] = useLogoutMutation();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const context = pageContext(pathname);

  async function signOut() {
    await logout(); // the server destroys the session record; whatever it answers, nothing is kept here
    announceSignedOut(); // the other tabs of the panel leave their pages and empty their caches too
    // The login page empties the API cache when it mounts, once these pages are gone: emptying it here, while they are
    // still mounted, would make them fetch their data (client contacts included) again.
    navigate("/login", { replace: true });
  }

  return (
    <header
      className={cn(
        "fixed inset-x-0 top-0 z-30 flex h-16 items-center gap-3 border-b border-ui-line bg-ui-card px-4 text-ui-ink transition-all duration-300 md:px-6",
        isSidebarOpen ? "md:left-64" : "md:left-20",
      )}
    >
      {/* below md the menu is a drawer; from md up it folds the docked sidebar to icons and back */}
      <Button type="button" variant="ghost" onClick={onOpenDrawer} className={cn(menuButton, "md:hidden")} aria-label="Open menu" aria-haspopup="dialog">
        <Menu aria-hidden="true" className="size-5" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        onClick={onToggleSidebar}
        className={cn(menuButton, "max-md:hidden")}
        aria-label={isSidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
        aria-controls="main-nav"
        aria-expanded={isSidebarOpen}
      >
        <PanelLeft aria-hidden="true" className="size-5" />
      </Button>
      <p className="m-0 min-w-0 flex-1 truncate text-[13px] text-ui-ink-muted max-sm:hidden" data-testid="page-context">
        {context?.group && <>{context.group}<span aria-hidden="true" className="px-1.5">/</span></>}
        {context && <span className="font-semibold text-ui-ink">{context.label}</span>}
      </p>
      <div className="ms-auto flex items-center gap-2">
        <ThemeToggle />
        <UserMenu me={me} onLogout={signOut} signingOut={state.isLoading} />
      </div>
    </header>
  );
}
