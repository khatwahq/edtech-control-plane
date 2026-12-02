import { LayoutDashboard } from "lucide-react";

import { EmptyState } from "@/components/ui/empty-state";

export function OverviewPage() {
  return (
    <EmptyState
      icon={LayoutDashboard}
      title="Nothing here yet"
      description="Clients, servers, releases and deploys appear here as later phases add them."
    />
  );
}
