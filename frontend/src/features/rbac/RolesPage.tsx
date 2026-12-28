import { useCallback, useState } from "react";
import { useBlocker } from "react-router";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Mono } from "@/features/finance/expenses/bits";
import { LoadingLine } from "@/features/finance/expenses/states";
import { PlusMark } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { beyondReach } from "./permissionRules";
import { type Role, useGetPermissionsQuery, useGetRolesQuery } from "./rbacApi";
import { RoleEditor } from "./RoleEditor";
import { holdersText, permissionsText, useRoleNames } from "./staffWords";

const NEW = "new";

/**
 * Roles (Screen 41), in Settings: the list of roles beside the chosen one, whose permissions are switched in place and
 * saved together. The chosen role is in the address.
 */
export function RolesPage() {
  const fill = useFilledBoardText();
  const names = useRoleNames();
  const { language } = useT();
  const me = useMe();
  const canManage = hasPermission(me, "roles.manage");
  const roles = useGetRolesQuery();
  const catalog = useGetPermissionsQuery();
  const [chosen, setChosen] = useUrlFilter("role", "");
  const [dirty, setDirty] = useState(false);
  const [next, setNext] = useState<string | null>(null);
  // the role just made, until the list that holds it has loaded
  const [created, setCreated] = useState<Role | null>(null);

  const list = roles.data ?? [];
  const adding = chosen === NEW && canManage;
  const role = adding ? undefined : list.find((one) => one.id === chosen) ?? (created?.id === chosen ? created : undefined) ?? list.find((one) => !one.is_system) ?? list[0];
  const own = Boolean(role && me.roles?.some((one) => one.id === role.id));

  const beyond = Boolean(role && catalog.data && beyondReach(catalog.data, role.permissions, me.permissions));
  // another page, by a link or the browser's Back: asked about first, as another role is
  const leaving = useBlocker(({ currentLocation, nextLocation }) => dirty && nextLocation.pathname !== currentLocation.pathname);

  const go = useCallback((id: string) => {
    setDirty(false);
    setNext(null);
    setChosen(id);
  }, [setChosen]);
  const choose = (id: string) => {
    if (id === (adding ? NEW : role?.id)) return;
    if (dirty) setNext(id);
    else go(id);
  };

  const failed = [roles, catalog].find((query) => query.isError && !query.data);
  return (
    <SettingsFrame at="/roles" title={fill("Roles")} sub={roles.data && <Mono>{list.length}</Mono>}>
      {failed ? <QueryError title={fill("Could not load the roles")} error={failed.error} retry={failed.refetch} />
        : !roles.data || !catalog.data ? <LoadingLine>{fill("Loading")}</LoadingLine> : (
          <div className="grid grid-cols-1 items-start gap-6 min-[1240px]:grid-cols-[minmax(0,1fr)_340px]">
            <section aria-label={fill("Roles")} className="flex min-w-0 flex-col gap-2 rounded-xl border border-line p-[18px] min-[1240px]:order-last">
              <div className="flex items-center gap-2.5">
                <h2 className="m-0 text-[15px] font-semibold text-t1">{fill("Roles")}</h2>
                {canManage && <Button size="compact" className="ms-auto" onClick={() => choose(NEW)}><PlusMark />{fill("Add role")}</Button>}
              </div>
              <ul className="m-0 list-none p-0">
                {list.map((one) => {
                  const current = !adding && one.id === role?.id;
                  const holders = holdersText(one.holders, language);
                  const count = permissionsText(one.permissions.length, language);
                  return (
                    <li key={one.id} className="border-b border-line last:border-0">
                      <Button type="button" variant="ghost" size="bare" aria-current={current || undefined} onClick={() => choose(one.id)}
                        className="flex min-h-[58px] w-full items-center justify-start gap-3 whitespace-normal rounded-md py-2 text-start font-normal hover:bg-transparent">
                        <span className="flex min-w-0 flex-1 flex-col gap-1">
                          <span dir="auto" className={cn("block w-fit max-w-full truncate text-[13.5px]", current ? "font-semibold text-primary-text" : "font-medium text-t1")}>{names([one])}</span>
                          {one.is_system && <span className="text-[12px] text-t3">{fill("System role · read only")}</span>}
                          <span className="sr-only">{`${holders} · ${count}`}</span>
                        </span>
                        <span aria-hidden="true" className="flex flex-none items-center gap-2.5 text-[13px]"><span title={holders}><Mono className="text-t1">{one.holders}</Mono></span><span title={count}><Mono className="text-t3">{one.permissions.length}</Mono></span></span>
                      </Button>
                    </li>
                  );
                })}
              </ul>
            </section>
            {(adding || role) && (
              <RoleEditor key={role?.id ?? NEW} role={role} canEdit={canManage && !role?.is_system && !own && !beyond} catalog={catalog.data} actorPermissions={me.permissions}
                note={role?.is_system ? fill("The Owner role can do everything. It is given only on the panel's own server, not from here.") : canManage && own ? fill("You hold this role, so someone else has to change it.")
                  : canManage && beyond ? fill("This role has permissions you do not hold, so someone who holds them has to change it.") : undefined}
                onDirty={setDirty} onSaved={(saved) => { if (adding) setCreated(saved); setChosen(saved.id); }} onDeleted={() => go("")} />
            )}
          </div>
        )}
      {(next !== null || leaving.state === "blocked") && (
        <AlertDialog open onOpenChange={(open) => { if (!open) { setNext(null); leaving.reset?.(); } }}>
          <AlertDialogContent>
            <AlertDialogTitle>{fill("Leave without saving?")}</AlertDialogTitle>
            <AlertDialogDescription>{fill("Your changes to this role are not saved.")}</AlertDialogDescription>
            <AlertDialogFooter>
              <AlertDialogCancel asChild><Button variant="ghost">{fill("Keep editing")}</Button></AlertDialogCancel>
              <Button variant="dangerConfirm" onClick={() => { if (leaving.state === "blocked") leaving.proceed(); else if (next !== null) go(next); }}>{fill("Leave without saving")}</Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </SettingsFrame>
  );
}
