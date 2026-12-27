import { Menu } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Outlet } from "react-router";

import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { useUpdatePreferencesMutation } from "@/features/account/preferencesApi";
import { useMe } from "@/features/auth/useMe";
import { useFollowUpReminders } from "@/features/crm/useFollowUpReminders";
import { usePreferences, useT } from "@/i18n";
import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { CommandSearch } from "./CommandSearch";
import { FOLLOW_UPS_PATH, visibleNavItems } from "./navigation";
import { useNavCounts } from "./useNavCounts";
import { RailContext } from "./rail";
import { SidebarContent } from "./Sidebar";

/** The user's own language and theme, from /api/me/, into the screen; after sign-out the browser's and the system's apply again. */
function useAdoptPreferences(me: Me) {
  const { adopt } = usePreferences();
  const { language = null, theme = null } = me;
  useEffect(() => {
    adopt({ language, theme });
    return () => adopt({ language: null, theme: null });
  }, [adopt, language, theme]);
}

/**
 * The shell (DS v3): the sidebar sits on the warm-grey background, and the page is ONE white floating panel beside it
 * (8 px margin, none on the sidebar side, radius 14, a 1 px line, 40 px / 32 px of padding, no top bar). An optional 320 px right rail sits inside the
 * panel. Below 1024 px the sidebar is a drawer, opened from the small menu button inside the panel.
 */
export function AppShell() {
  const me = useMe();
  const { t, tc } = useT();
  useAdoptPreferences(me);
  // the in-app reminders poll only while "My follow-ups" is shown to this user; they also show each due one's toast
  const followUps = visibleNavItems(me).some((item) => item.to === FOLLOW_UPS_PATH);
  const attention = useFollowUpReminders(followUps);
  const [drawer, setDrawer] = useState(false);
  const [searching, setSearching] = useState(false);
  // open or closed to its icons: the user's own setting on the server, shown at once and undone if it is refused
  const [savePreferences] = useUpdatePreferencesMutation();
  const closed = me.sidebar === "closed";
  const [railNode, setRailNode] = useState<HTMLElement | null>(null);
  const [railUsers, setRailUsers] = useState(0);
  const register = useCallback(() => {
    setRailUsers((count) => count + 1);
    return () => setRailUsers((count) => count - 1);
  }, []);
  const rail = useMemo(() => ({ node: railNode, register }), [railNode, register]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearching((open) => !open);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const totals = useNavCounts(me);
  const counts: Record<string, { value: number; label: string } | undefined> = { [FOLLOW_UPS_PATH]: { value: attention, label: tc("nav.followUpsDue", attention) } };
  for (const [path, value] of Object.entries(totals)) if (value) counts[path] = { value, label: String(value) };
  const openSearch = () => { setDrawer(false); setSearching(true); };
  return (
    <div className="flex min-h-screen bg-canvas text-t1">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-nav">{t("shell.skip")}</a>
      <aside className={cn("sticky top-0 hidden h-screen shrink-0 lg:block", closed ? "w-[60px]" : "w-[232px]")}>
        <SidebarContent me={me} counts={counts} onSearch={openSearch} rail={closed} onRail={(rail) => void savePreferences({ sidebar: rail ? "closed" : "open" })} />
      </aside>
      <Sheet open={drawer} onOpenChange={setDrawer}>
        <SheetContent side="left" className="w-[260px] max-w-[85vw] border-line-panel bg-canvas p-0 sm:max-w-[260px] lg:hidden">
          <SheetTitle className="sr-only">{t("shell.menu")}</SheetTitle>
          <SheetDescription className="sr-only">{t("shell.menuDescription")}</SheetDescription>
          <SidebarContent me={me} counts={counts} onSearch={openSearch} onNavigate={() => setDrawer(false)} />
        </SheetContent>
      </Sheet>
      <div id="shell-card" className="relative m-2 flex min-h-[calc(100vh-16px)] min-w-0 flex-1 rounded-2xl border border-line-panel bg-surface lg:ms-0">
        <Button type="button" variant="ghost" size="icon" onClick={() => setDrawer(true)} aria-label={t("shell.menu")} aria-expanded={drawer} aria-controls="main-nav"
          className="absolute start-3 top-3 z-10 size-9 lg:hidden">
          <Menu aria-hidden="true" className="size-5" strokeWidth={1.75} />
        </Button>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 px-5 pb-8 pt-16 outline-none sm:px-8 lg:px-10 lg:py-8">
          <RailContext.Provider value={rail}>
            <Outlet context={me} />
          </RailContext.Provider>
        </main>
        <aside ref={setRailNode} aria-label={t("shell.rail")} className={cn("w-[320px] shrink-0 flex-col gap-9 border-s border-line px-7 py-9", railUsers > 0 ? "hidden xl:flex" : "hidden")} />
      </div>
      <CommandSearch me={me} open={searching} onOpenChange={setSearching} />
    </div>
  );
}
