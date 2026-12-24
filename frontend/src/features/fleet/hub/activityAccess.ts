import { auditReaders, businessReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";

/** Whether the person may open the Activity tab at all: the changes (audit readers) or the business numbers. */
export function useActivityAccess() {
  const me = useMe();
  const changes = auditReaders.some((key) => hasPermission(me, key));
  const business = businessReaders.some((key) => hasPermission(me, key));
  return { changes, business, any: changes || business };
}
