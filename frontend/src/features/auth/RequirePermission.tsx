import type { ReactNode } from "react";
import { ShieldOff } from "lucide-react";

import { EmptyState } from "@/components/ui/empty-state";
import type { Me, PermissionScope } from "@/lib/api/api";

import { hasPermission } from "./permissions";
import { useMe } from "./useMe";

type RequirePermissionProps = ({ permission: string; anyOf?: never } | { anyOf: string[]; permission?: never }) & {
  me?: Me;
  scope?: PermissionScope;
  children: ReactNode;
};

/** Shows `children` only if the server granted `permission`; otherwise a "not allowed" state. UI only. */
export function RequirePermission({ me, permission, anyOf, scope, children }: RequirePermissionProps) {
  const current = useMe();
  const allowed = (anyOf ?? [permission]).some((key) => hasPermission(me ?? current, key, scope));
  if (allowed) return <>{children}</>;
  return (
    <EmptyState
      icon={ShieldOff}
      title="You don't have access to this page"
      description="Ask an Owner if you need it. Access is checked by the server on every request."
    />
  );
}
