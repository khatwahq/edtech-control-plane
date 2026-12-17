import { useEffect, useState } from "react";
import { Outlet } from "react-router";

import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";
import { DueFollowUpsPopup } from "@/features/crm/DueFollowUpsPopup";
import { LeadSubLists } from "@/features/crm/LeadSubLists";
import { ReminderBell } from "@/features/crm/ReminderBell";
import { useFollowUpReminders } from "@/features/crm/useFollowUpReminders";

import { Header } from "./Header";
import { FOLLOW_UPS_PATH, visibleNavItems } from "./navigation";
import { Sidebar } from "./Sidebar";

export function AppShell() {
  const me = useMe();
  // the in-app reminders poll only while "My follow-ups" is shown to this user; they also show each due one's toast
  const followUps = visibleNavItems(me).some((item) => item.to === FOLLOW_UPS_PATH);
  const reminders = useFollowUpReminders(followUps);
  const { attention } = reminders;
  const canManage = hasPermission(me, "crm.manage");
  const [isSidebarOpen, setIsSidebarOpen] = useState(
    () => !window.matchMedia?.("(max-width: 1024px)").matches,
  );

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

  return (
    <section className="min-h-screen">
      <Sidebar me={me} collapsed={!isSidebarOpen}
        counts={{ [FOLLOW_UPS_PATH]: { value: attention, label: `${attention} due or overdue` } }}
        extras={{ "/crm/leads": <LeadSubLists /> }} />
      <Header me={me} bell={followUps ? <ReminderBell reminders={reminders} canManage={canManage} /> : null} isSidebarOpen={isSidebarOpen} onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)} />
      <main className={`transition-all duration-300 ${isSidebarOpen ? "pl-64" : "pl-20"} py-16`}>
        <Outlet context={me} />
      </main>
      {followUps && <DueFollowUpsPopup reminders={reminders} canManage={canManage} />}
    </section>
  );
}
