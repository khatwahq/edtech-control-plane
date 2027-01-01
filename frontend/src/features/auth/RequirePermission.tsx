import { Fragment, type ReactNode } from "react";
import { ShieldOff } from "lucide-react";
import { useParams } from "react-router";

import { EmptyState } from "@/components/ui/empty-state";
import type { Me, PermissionScope } from "@/lib/api/api";

import { hasPermission } from "./permissions";
import { useMe } from "./useMe";

type RequirePermissionProps = (
  | { permission: string; anyOf?: never; allOf?: never }
  | { anyOf: string[]; permission?: never; allOf?: never }
  | { allOf: string[]; permission?: never; anyOf?: never }
) & {
  me?: Me;
  scope?: PermissionScope;
  children: ReactNode;
};

/**
 * Shows `children` only if the server granted `permission` (or any of `anyOf`, or every one of `allOf`); otherwise a
 * "not allowed" state. UI only.
 *
 * A page that the address opens for one record (`clients/:clientId`) starts anew for another one. Without it, browser Back
 * to a client already in the cache keeps the open window and its typed text, and sends them to that other client.
 */
export function RequirePermission({ me, permission, anyOf, allOf, scope, children }: RequirePermissionProps) {
  const current = useMe();
  const record = Object.values(useParams()).join("/");
  const holds = (key: string | undefined) => key !== undefined && hasPermission(me ?? current, key, scope);
  const allowed = allOf ? allOf.every(holds) : (anyOf ?? [permission]).some(holds);
  if (allowed) return <Fragment key={record}>{children}</Fragment>;
  return (
    <EmptyState
      icon={ShieldOff}
      title="You don't have access to this page"
      description="Ask an Owner if you need it. Access is checked by the server on every request."
    />
  );
}
