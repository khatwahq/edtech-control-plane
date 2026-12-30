import { LogOut, ShieldCheck } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useLogoutMutation } from "@/features/auth/authApi";
import { usePreferences, useT, type Language, type Theme } from "@/i18n";
import type { Me } from "@/lib/api/api";
import { announceSignedOut } from "@/lib/api/signOutBroadcast";

function initials(me: Me): string {
  const source = (me.name || me.email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  const first = parts[0] ?? "?";
  const last = parts.length > 1 ? parts[parts.length - 1] ?? "" : "";
  return (last ? `${first.charAt(0)}${last.charAt(0)}` : first.slice(0, 2)).toUpperCase();
}

const AUTO = "auto";

/**
 * The avatar and name at the bottom of the sidebar, and the menu they open: the account page, the language, the theme and
 * sign out. The language and the theme are the user's own settings, kept on the server and applied at once.
 */
export function UserMenu({ me, rail }: { me: Me; /** The closed sidebar: the avatar alone. */ rail?: boolean }) {
  const { t } = useT();
  const { preferences, setLanguage, setTheme } = usePreferences();
  const [logout, state] = useLogoutMutation();
  const navigate = useNavigate();

  async function signOut() {
    await logout(); // the server destroys the session record; whatever it answers, nothing is kept here
    announceSignedOut(); // the other tabs of the panel leave their pages and empty their caches too
    // The login page empties the API cache when it mounts, once these pages are gone: emptying it here, while they are
    // still mounted, would make them fetch their data (client contacts included) again.
    navigate("/login", { replace: true });
  }

  const name = me.name || me.email;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" aria-label={t("userMenu.open", { name })}
          className={rail ? "size-9 justify-center rounded-full border-0 p-0 hover:bg-soft" : "h-auto w-full justify-start gap-2.5 border-0 px-2.5 py-2 text-start font-normal hover:bg-soft"}>
          <Avatar className={rail ? "size-[26px] rounded-full" : "size-6 rounded-full"}>
            <AvatarFallback className="rounded-full bg-blue-tint text-[11px] font-semibold text-primary-text">{initials(me)}</AvatarFallback>
          </Avatar>
          {!rail && <bdi className="truncate font-sans text-[13.5px] font-medium text-t2">{name.split(/\s+/)[0]}</bdi>}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" sideOffset={6} className="w-[260px] min-w-[260px] rounded-xl border-line-panel bg-surface p-1 shadow-float">
        <DropdownMenuLabel className="px-3 py-2.5 font-normal">
          <bdi className="block truncate font-sans text-nav font-medium text-t1">{name}</bdi>
          <bdi className="block truncate font-sans text-meta text-t3">{me.email}</bdi>
        </DropdownMenuLabel>
        <DropdownMenuSeparator className="bg-line" />
        <DropdownMenuItem asChild className="cursor-pointer rounded-md px-3 py-2 text-nav">
          <Link to="/account">
            <ShieldCheck className="size-4" aria-hidden="true" />
            {t("userMenu.account")}
          </Link>
        </DropdownMenuItem>
        <DropdownMenuSeparator className="bg-line" />
        <DropdownMenuLabel className="px-3 pb-1 pt-2 text-chip font-medium text-t3">{t("userMenu.language")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={preferences.language ?? AUTO} onValueChange={(value) => setLanguage(value === AUTO ? null : (value as Language))}>
          <DropdownMenuRadioItem value="en" className="rounded-md text-nav">{t("language.en")}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="ar" className="rounded-md text-nav">{t("language.ar")}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value={AUTO} className="rounded-md text-nav">{t("userMenu.followBrowser")}</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator className="bg-line" />
        <DropdownMenuLabel className="px-3 pb-1 pt-2 text-chip font-medium text-t3">{t("userMenu.theme")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={preferences.theme ?? AUTO} onValueChange={(value) => setTheme(value === AUTO ? null : (value as Theme))}>
          <DropdownMenuRadioItem value="light" className="rounded-md text-nav">{t("theme.light")}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark" className="rounded-md text-nav">{t("theme.dark")}</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value={AUTO} className="rounded-md text-nav">{t("userMenu.followSystem")}</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator className="bg-line" />
        <DropdownMenuItem disabled={state.isLoading} onSelect={() => void signOut()} className="cursor-pointer rounded-md px-3 py-2 text-nav text-danger focus:bg-soft focus:text-danger">
          <LogOut className="size-4" aria-hidden="true" />
          {t("userMenu.signOut")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
