import { ChevronDown, Search, Users } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Link } from "react-router";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { settingsPages } from "@/components/layout/navigation";
import { useListKeys } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { SelectField } from "@/components/ui/select-field";
import { SheetContent } from "@/components/ui/sheet";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Mono, Soon } from "@/features/finance/expenses/bits";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { Head, ListRow, ListTable, RowMenu } from "@/features/finance/page/parts";
import { useT } from "@/i18n";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { InviteStaffDialog } from "./InviteStaffDialog";
import { type StaffUser, useGetPermissionsQuery, useGetRolesQuery, useGetUserQuery, useGetUsersQuery } from "./rbacApi";
import { availableActions } from "./staffActions";
import { LifecycleDialog, PersonStatus, StaffDetails } from "./StaffDetails";
import type { RoleOptions } from "./StaffRolePicker";
import { LIFECYCLE, type LifecycleAction, permissionsText, useRoleNames } from "./staffWords";

/** An address in a narrow column: never cut, it goes on to a second line, before its @ where that is enough. */
function EmailText({ email, className }: { email: string; className?: string }) {
  const at = email.lastIndexOf("@");
  return <span dir="ltr" title={email} className={cn("block w-fit max-w-full wrap-anywhere", className)}>{email.slice(0, at)}<wbr />{email.slice(at)}</span>;
}

const COLS = "min-[760px]:grid-cols-[minmax(0,1fr)_130px_120px_90px_28px] max-[760px]:grid-cols-[minmax(0,1fr)_auto]";
const MID = "min-w-0 max-[760px]:hidden";
const STATUSES = ["active", "invited", "inactive"] as const;
const FILTER_LABELS = { all: "Everyone", active: "Active · rule", invited: "Invited · rule", inactive: "Stopped · rule" } as const;

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((word) => [...word][0]).join("").toUpperCase();

function PersonSheet({ id, close, onAct, returnFocus, ...options }: RoleOptions & { id: string; close: () => void; returnFocus: () => void; onAct: (user: StaffUser, action: LifecycleAction) => void }) {
  const fill = useFilledBoardText();
  const { currentData: user, error, refetch } = useGetUserQuery(id);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetContent className="overflow-y-auto sm:max-w-lg" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <DialogTitle className="break-words pe-8"><span dir="auto">{user?.name || user?.email || fill("Person")}</span></DialogTitle>
        <DialogDescription>{user?.name ? <span dir="ltr">{user.email}</span> : fill("Their account in this panel")}</DialogDescription>
        {error && !user ? <QueryError title={fill("Could not load this person")} error={error} retry={refetch} />
          : user ? <StaffDetails user={user} {...options} onAct={(action) => onAct(user, action)} /> : <LoadingLine>{fill("Loading")}</LoadingLine>}
      </SheetContent>
    </Dialog>
  );
}

function Card({ title, badge, action, children }: { title: string; badge?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex flex-wrap items-center gap-2.5"><h2 className="m-0 text-[15px] font-semibold text-t1">{title}</h2>{badge}{action && <span className="ms-auto">{action}</span>}</div>
      {children}
    </section>
  );
}

/**
 * Team (Screen 28), in Settings: the people of the panel, their roles and state, and the actions the server allows on
 * each. Filters stay in the address. The panel keeps no access keys of people, so the board's "Servers" is "Soon".
 */
export function StaffPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const names = useRoleNames();
  const me = useMe();
  const canManage = hasPermission(me, "users.manage");
  const users = useGetUsersQuery();
  const roles = useGetRolesQuery();
  const permissions = useGetPermissionsQuery(undefined, { skip: !canManage });
  const [search, setSearch] = useUrlFilter("q", "");
  const [status, setStatus] = useUrlFilter("status", "all");
  const [roleId, setRoleId] = useUrlFilter("role", "");
  const [selected, setSelected] = useUrlFilter("user", "");
  const [acting, setActing] = useState<{ user: StaffUser; action: LifecycleAction } | null>(null);

  const opener = useRef<Element | null>(null);
  const people = useRef<HTMLDivElement>(null);
  const open = (user: StaffUser) => { opener.current = document.activeElement; setSelected(user.id); };

  const text = search.trim().toLowerCase();
  const current = STATUSES.find((value) => value === status) ?? "all";
  const matches = (users.data ?? []).filter((user) => (!roleId || user.roles.some((role) => role.id === roleId)) && `${user.name}\n${user.email}`.toLowerCase().includes(text));
  const rows = matches.filter((user) => current === "all" || user.status === current);
  const keys = useListKeys({ count: rows.length, onOpen: (index) => { const user = rows[index]; if (user) open(user); } });

  const failed = [users, roles, permissions].find((query) => query.isError && !query.data);
  const options = {
    roles: roles.data ?? [],
    dangerousKeys: new Set(permissions.data?.filter((permission) => permission.dangerous).map((permission) => permission.key)),
  };
  const loaded = users.data && roles.data && (!canManage || permissions.data);

  return (
    <SettingsFrame at="/staff" title={fill("Settings")}>
      {failed ? <QueryError title={fill("Could not load the team")} error={failed.error} retry={failed.refetch} />
        : !loaded ? <LoadingLine>{fill("Loading")}</LoadingLine> : (
          <div ref={people} tabIndex={-1} className="grid grid-cols-1 items-start gap-6 focus:outline-none min-[1240px]:grid-cols-[minmax(0,1fr)_340px]">
            <Card title={fill("People")} badge={<Mono className="text-[13px] text-t3">{users.data!.length}</Mono>} action={canManage && <InviteStaffDialog {...options} />}>
              <div className="flex flex-wrap items-center gap-2.5">
                <SegmentedControl label={fill("Status")} value={current} onValueChange={setStatus} className="max-w-full flex-wrap"
                  options={(["all", ...STATUSES] as const).map((value) => ({ value, label: `${fill(FILTER_LABELS[value])} ${value === "all" ? matches.length : matches.filter((user) => user.status === value).length}` }))} />
                <div className="relative min-w-[180px] flex-1">
                  <Search aria-hidden="true" strokeWidth={1.75} className="pointer-events-none absolute start-2.5 top-1/2 size-3.5 -translate-y-1/2 text-t3" />
                  <Input type="search" aria-label={fill("Search")} placeholder={fill("Name or email")} value={search} maxLength={100} onChange={(event) => setSearch(event.target.value)} className="ps-8" />
                </div>
                <div className="w-[150px]">
                  <SelectField aria-label={fill("Role")} value={roleId} onValueChange={setRoleId}
                    options={[{ value: "", label: fill("All roles") }, ...roles.data!.map((role) => ({ value: role.id, label: names([role]) }))]} />
                </div>
              </div>
              {!rows.length ? <EmptyBlock icon={Users} title={fill("No one matches")} text={fill("Change the search or the filters.")} /> : (
                <ListTable label={fill("People")} cols={COLS} head={<><Head>{fill("Person")}</Head><Head>{fill("Role")}</Head><Head>{fill("Servers")}</Head><Head>{fill("Status")}</Head><Head /></>}>
                  {rows.map((user, index) => {
                    const props = keys.rowProps(index);
                    const name = user.name || user.email;
                    const actions = availableActions(me, user);
                    return (
                      <ListRow key={user.id} tall cols={COLS} active={props.selected} rowRef={props.rowRef} onOpen={() => open(user)}>
                        <span role="rowheader" className="flex min-w-0 items-center gap-2.5">
                          <span aria-hidden="true" className="flex size-7 flex-none items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initials(name)}</span>
                          <span className="flex min-w-0 flex-col items-start gap-1">
                            <Button variant="link" size="bare" onClick={(event) => { event.stopPropagation(); open(user); }} className="max-w-full whitespace-normal text-start text-[13.5px] font-semibold text-t1">{user.name ? <span dir="auto" className="truncate">{name}</span> : <EmailText email={name} />}</Button>
                            {user.name && <EmailText email={user.email} className="text-[12px] text-t3" />}
                            <span className="flex flex-wrap items-center gap-2 min-[760px]:hidden"><PersonStatus status={user.status} /><span dir="auto" className="text-[12px] text-t3">{names(user.roles)}</span></span>
                          </span>
                        </span>
                        <span role="cell" className={MID} onClick={(event) => event.stopPropagation()}>
                          {actions.includes("assign") ? (
                            <Button variant="secondary" aria-label={fill("Change the role of {name}", { name })} onClick={() => open(user)} className="w-full justify-between font-normal"><span dir="auto" className="truncate">{names(user.roles)}</span><ChevronDown aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none text-t3" /></Button>
                          ) : <span dir="auto" className="block w-fit max-w-full truncate text-[13px] text-t1">{names(user.roles)}</span>}
                        </span>
                        <span role="cell" className={MID}>
                          <Soon><span className="flex items-center gap-2 opacity-60"><Switch checked={false} disabled aria-label={fill("{name} can work on servers", { name })} /><span className="text-[12px] leading-[1.35] text-t3">{fill("Can work on servers")}</span></span></Soon>
                        </span>
                        <span role="cell" className={MID}><PersonStatus status={user.status} /></span>
                        <RowMenu of={name}>
                          <DropdownMenuItem onSelect={() => open(user)}>{fill(actions.includes("assign") ? "Details and roles" : "Details · state")}</DropdownMenuItem>
                          {actions.map((action) => action !== "assign" && <DropdownMenuItem key={action} onSelect={() => setActing({ user, action })}>{fill(LIFECYCLE[action].label)}</DropdownMenuItem>)}
                        </RowMenu>
                      </ListRow>
                    );
                  })}
                </ListTable>
              )}
            </Card>
            <div className="flex min-w-0 flex-col gap-5">
              <Card title={fill("Server access per person")} badge={<StatusBadge>{fill("Soon")}</StatusBadge>}>
                <p className="m-0 text-[13px] leading-[1.7] text-t2">{fill("Not built yet. Each person will make their own access key on their own device, and the panel will keep only its public half. Turning the switch off will take them off every server.")}</p>
              </Card>
              <Card title={fill("Roles")} action={settingsPages(me).some((page) => page.to === "/roles") ? <Link to="/roles" className="text-[13px] font-medium text-primary-text hover:underline">{fill("Open roles")}</Link> : undefined}>
                <ul className="m-0 flex list-none flex-col p-0">
                  {roles.data!.map((role) => (
                    <li key={role.id} className="flex min-h-11 items-center gap-3 border-b border-line py-2 last:border-0">
                      <StatusBadge>{names([role])}</StatusBadge>
                      <span dir="auto" className="ms-auto text-end text-[12.5px] leading-[1.5] text-t3">{role.is_system ? fill("Everything, including Settings.") : role.description || permissionsText(role.permissions.length, language)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>
          </div>
        )}
      {selected && loaded && <PersonSheet key={selected} id={selected} close={() => setSelected("")} returnFocus={() => { const from = opener.current; (from instanceof HTMLElement && from.isConnected ? from : people.current)?.focus(); }} {...options} onAct={(user, action) => setActing({ user, action })} />}
      {acting && <LifecycleDialog {...acting} {...options} onClose={() => setActing(null)} />}
    </SettingsFrame>
  );
}
