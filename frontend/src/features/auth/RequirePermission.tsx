import type { ReactNode } from "react";
import { ShieldOff } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import type { Me, PermissionScope } from "@/lib/api/api";
import { PageMessage } from "@/pages/PageMessage";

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
 */
export function RequirePermission({ me, permission, anyOf, allOf, scope, children }: RequirePermissionProps) {
  const current = useMe();
  const { t } = useT();
  const holds = (key: string | undefined) => key !== undefined && hasPermission(me ?? current, key, scope);
  const allowed = allOf ? allOf.every(holds) : (anyOf ?? [permission]).some(holds);
  if (allowed) return <>{children}</>;
  return (
    <PageMessage icon={ShieldOff} title={t("page.noAccess.title")} text={t("page.noAccess.text")}>
      <Button asChild className="mt-2"><Link to="/">{t("page.backToToday")}</Link></Button>
    </PageMessage>
  );
}
