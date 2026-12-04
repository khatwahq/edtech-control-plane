import { LogOut, ShieldCheck } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { BrandMark } from "@/components/brand/BrandMark";
import { Button } from "@/components/ui/button";
import { useLogoutMutation } from "@/features/auth/authApi";
import type { Me } from "@/lib/api/api";
import { announceSignedOut } from "@/lib/api/signOutBroadcast";

/** Top bar: who is signed in, their account security page, and sign-out. */
export function Header({ me }: { me: Me }) {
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
    <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface px-4">
      <BrandMark size="sm" />
      <div className="ms-auto text-end">
        <div className="text-label font-medium text-ink">{me.name}</div>
        <div className="text-caption text-ink-muted">{me.email}</div>
      </div>
      <Button asChild variant="ghost" size="icon" aria-label="My account and security">
        <Link to="/account">
          <ShieldCheck className="h-4 w-4" />
        </Link>
      </Button>
      <Button variant="ghost" size="sm" onClick={() => void signOut()} disabled={state.isLoading}>
        <LogOut className="h-4 w-4" aria-hidden="true" />
        Sign out
      </Button>
    </header>
  );
}
