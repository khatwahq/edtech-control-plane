import type { ReactNode } from "react";
import { ShieldOff } from "lucide-react";

import { EmptyState } from "@/components/ui/empty-state";
import type { Me, PermissionScope } from "@/lib/api/api";

import { hasPermission } from "./permissions";

interface RequirePermissionProps {
  me: Me;
  permission: string;
  scope?: PermissionScope;
  children: ReactNode;
}

/** Shows `children` only if the server granted `permission`; otherwise a "not allowed" state. UI only. */
export function RequirePermission({ me, permission, scope, children }: RequirePermissionProps) {
  if (hasPermission(me, permission, scope)) return <>{children}</>;
  return (
    <EmptyState
      icon={ShieldOff}
      title="You don't have access to this page"
      description="Ask an Owner if you need it. Access is checked by the server on every request."
    />
  );
}
