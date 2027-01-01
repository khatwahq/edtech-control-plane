import { packageManagers } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetPackagesQuery } from "@/features/packages/packagesApi";

/**
 * The packages a contract's plan is picked from, and whether the form may be saved. `off`: nothing to pick (`none`), or the
 * list is not here (`failed`, `loading`). Someone who may not read packages types the plan's name instead (`typed`), and is
 * never held back.
 */
export function usePlanPackages(recorded?: { plan: string }) {
  const me = useMe();
  const typed = !packageManagers.some((key) => hasPermission(me, key));
  // read again when the form opens and when the person comes back from Settings, so a package just added is offered
  const list = useGetPackagesQuery("false", { skip: typed, refetchOnFocus: true, refetchOnMountOrArgChange: true });
  const packages = list.currentData?.results ?? [];
  const empty = Boolean(list.currentData) && packages.length === 0;
  const off = typed ? null
    : !list.currentData ? (list.isError ? "failed" as const : "loading" as const)
      // the plan a contract already has can still be recorded again
      : empty && !recorded?.plan ? "none" as const : null;
  return { typed, packages, empty, off, error: list.error, retry: list.refetch };
}

export type PlanPackages = ReturnType<typeof usePlanPackages>;
