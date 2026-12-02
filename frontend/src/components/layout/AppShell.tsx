import { Outlet } from "react-router";

import { useMe } from "@/features/auth/useMe";

import { Header } from "./Header";
import { Sidebar } from "./Sidebar";

/** The protected layout: sidebar, header and the page. Rendered only inside RequireAuth. */
export function AppShell() {
  const me = useMe();
  return (
    <div className="flex h-screen bg-surface-muted text-ink">
      <Sidebar me={me} />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header me={me} />
        <main className="flex-1 overflow-y-auto p-6">
          <Outlet context={me} />
        </main>
      </div>
    </div>
  );
}
