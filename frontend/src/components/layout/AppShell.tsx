import { useState } from "react";
import { Outlet } from "react-router";

import { useMe } from "@/features/auth/useMe";

import { Header } from "./Header";
import { Sidebar } from "./Sidebar";

/** The protected layout: sidebar, header and the page. Rendered only inside RequireAuth. */
export function AppShell() {
  const me = useMe();
  // A view preference: in memory only (never browser storage); a reload opens the sidebar again.
  const [collapsed, setCollapsed] = useState(false);
  return (
    <div className="flex h-screen flex-col bg-surface-soft text-ink">
      <Header me={me} collapsed={collapsed} onToggleSidebar={() => setCollapsed((value) => !value)} />
      <div className="flex min-h-0 flex-1">
        <Sidebar me={me} collapsed={collapsed} />
        <main className="min-w-0 flex-1 overflow-y-auto p-6">
          <Outlet context={me} />
        </main>
      </div>
    </div>
  );
}
