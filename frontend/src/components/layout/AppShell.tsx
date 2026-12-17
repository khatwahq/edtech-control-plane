import { useCallback, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation } from "react-router";

import { useMe } from "@/features/auth/useMe";
import { useFollowUpReminders } from "@/features/crm/useFollowUpReminders";
import { cn } from "@/lib/utils";

import { Header } from "./Header";
import { FOLLOW_UPS_PATH, visibleNavItems } from "./navigation";
import { Sidebar, SidebarDrawer } from "./Sidebar";
import { FOCUS } from "./styles";
import { systemPrefersDark, ThemeContext } from "./theme";

/**
 * The panel's shell, in the platform's staff-dashboard v2 look (UI v2 step 1): the docked sidebar (a drawer below md),
 * the header with the menu button, the page's place, the dark-mode switch and the user menu, and the page area.
 * The dark choice starts from the system's and lasts for the visit: the panel keeps nothing in browser storage.
 */
export function AppShell() {
  const me = useMe();
  // the in-app reminders poll only while "My follow-ups" is shown to this user; they also show each due one's toast
  const followUps = visibleNavItems(me).some((item) => item.to === FOLLOW_UPS_PATH);
  const attention = useFollowUpReminders(followUps);
  const [isSidebarOpen, setIsSidebarOpen] = useState(
    () => !window.matchMedia?.("(max-width: 1024px)").matches,
  );
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [dark, setDark] = useState(systemPrefersDark);
  const { pathname } = useLocation();

  useEffect(() => {
    const tablet = window.matchMedia?.("(max-width: 1024px)");
    if (!tablet) return;
    const onChange = (event: MediaQueryListEvent) => setIsSidebarOpen(!event.matches);
    tablet.addEventListener("change", onChange);
    return () => tablet.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey && event.key === "o") {
        event.preventDefault();
        setIsSidebarOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  // `dark` on <html> is what the tokens and the dark rules key on (styles/tokens.css, styles/dark.css), so dialogs, menus
  // and toasts, which are drawn outside this tree, follow the theme too. The sign-in pages never get it.
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    return () => document.documentElement.classList.remove("dark");
  }, [dark]);

  // a link in the drawer closes it; so does any other move to a new page
  useEffect(() => setDrawerOpen(false), [pathname]);

  const toggle = useCallback(() => setDark((d) => !d), []);
  const theme = useMemo(() => ({ dark, toggle }), [dark, toggle]);
  const counts = { [FOLLOW_UPS_PATH]: { value: attention, label: `${attention} due or overdue` } };

  return (
    <ThemeContext.Provider value={theme}>
      <section className="min-h-screen bg-ui-page text-ui-ink">
        <a href="#main" onClick={(event) => { event.preventDefault(); document.getElementById("main")?.focus(); }}
          className={cn("sr-only rounded-xl bg-ui-card px-4 py-2 text-sm font-semibold text-ui-ink shadow-ui focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-50", FOCUS)}>
          Skip to content
        </a>
        <Sidebar me={me} collapsed={!isSidebarOpen} counts={counts} />
        <SidebarDrawer me={me} open={drawerOpen} onOpenChange={setDrawerOpen} counts={counts} />
        <Header me={me} isSidebarOpen={isSidebarOpen} onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)} onOpenDrawer={() => setDrawerOpen(true)} />
        <main id="main" tabIndex={-1}
          className={cn("py-16 outline-none transition-all duration-300", isSidebarOpen ? "md:pl-64" : "md:pl-20")}>
          <Outlet context={me} />
        </main>
      </section>
    </ThemeContext.Provider>
  );
}
