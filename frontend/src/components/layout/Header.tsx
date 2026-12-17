import { Button } from "@/components/ui/button";
import { Menu } from "lucide-react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router";

import { useLogoutMutation } from "@/features/auth/authApi";
import type { Me } from "@/lib/api/api";
import { announceSignedOut } from "@/lib/api/signOutBroadcast";

import { UserMenu } from "./UserMenu";

interface HeaderProps {
  me: Me;
  /** The follow-ups bell, for those who may see follow-ups (PR C-B). */
  bell?: ReactNode;
  onToggleSidebar: () => void;
  isSidebarOpen: boolean;
}

export function Header({ me, bell, onToggleSidebar, isSidebarOpen }: HeaderProps) {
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
    <header
      className={`fixed z-30 top-0 right-0 ${
        isSidebarOpen ? "left-64" : "left-20"
      } transition-all duration-300 h-16 bg-white border-b border-gray-200 px-6 flex items-center justify-between`}
    >
      <Button
        type="button"
        variant="ghost"
        onClick={onToggleSidebar}
        className="h-auto p-2 rounded-lg font-normal hover:bg-gray-100 transition-colors"
        aria-label={isSidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
        aria-controls="main-nav"
        aria-expanded={isSidebarOpen}
      >
        <Menu aria-hidden="true" className="h-5 w-5 text-gray-500" />
      </Button>
      <div className="flex items-center space-x-2">
        {bell}
        <UserMenu me={me} onLogout={signOut} signingOut={state.isLoading} />
      </div>
    </header>
  );
}
