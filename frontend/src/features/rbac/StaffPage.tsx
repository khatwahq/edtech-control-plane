import { ServerCrash, Users } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, Input } from "@/components/ui/input";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { InviteStaffDialog } from "./InviteStaffDialog";
import { useGetPermissionsQuery, useGetRolesQuery, useGetUserQuery, useGetUsersQuery } from "./rbacApi";
import { RoleNames, StaffDate, StaffDetails, StatusBadge } from "./StaffDetails";
import type { RoleOptions } from "./StaffRolePicker";

function QueryError({ title, error, retry }: { title: string; error: unknown; retry: () => void }) {
  return <EmptyState icon={ServerCrash} title={title} description={describeApiError(error)} action={<Button onClick={retry}>Try again</Button>} />;
}

function StaffSheet({ id, close, returnFocus, ...options }: RoleOptions & { id: string; close: () => void; returnFocus: () => void }) {
  const { currentData: user, error, refetch } = useGetUserQuery(id);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent variant="sheet" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <DialogTitle className="break-words pe-8">{user?.name || user?.email || "Staff details"}</DialogTitle>
        <DialogDescription>{user?.email || "Staff account details"}</DialogDescription>
        {error ? <QueryError title="Could not load staff details" error={error} retry={refetch} />
          : user ? <StaffDetails user={user} {...options} /> : <Spinner />}
      </DialogContent>
    </Dialog>
  );
}

const selectStyle = "h-10 w-full rounded-control border border-border-input bg-surface px-3 text-label text-ink";

export function StaffPage() {
  const me = useMe();
  const canManage = hasPermission(me, "users.manage");
  const users = useGetUsersQuery();
  const roles = useGetRolesQuery();
  const permissions = useGetPermissionsQuery(undefined, { skip: !canManage });
  const [search, setSearch] = useUrlFilter("q", "");
  const [status, setStatus] = useUrlFilter("status", "all");
  const [roleId, setRoleId] = useUrlFilter("role", "");
  const [selected, setSelected] = useUrlFilter("user", "");
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  const failed = [users, roles, permissions].find((query) => query.isError);
  if (failed) return <QueryError title="Could not load staff" error={failed.error} retry={failed.refetch} />;
  if (!users.data || !roles.data || (canManage && !permissions.data)) return <TableSkeleton label="Loading staff" />;

  const options = {
    roles: roles.data,
    dangerousKeys: new Set(permissions.data?.filter((permission) => permission.dangerous).map((permission) => permission.key)),
  };
  const query = search.trim().toLowerCase();
  const currentStatus = ["invited", "active", "inactive"].includes(status) ? status : "all";
  const filtered = users.data.filter((user) =>
    (currentStatus === "all" || user.status === currentStatus) &&
    (!roleId || user.roles.some((role) => role.id === roleId)) &&
    (user.name.toLowerCase().includes(query) || user.email.toLowerCase().includes(query))
  );

  return (
    <section className="space-y-5">
      <header className="flex items-center justify-between gap-3">
        <h1 ref={heading} tabIndex={-1} className="text-h3 font-semibold">Staff</h1>
        {canManage && <InviteStaffDialog {...options} />}
      </header>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Search"><Input type="search" placeholder="Name or email" value={search} onChange={(event) => setSearch(event.target.value)} /></Field>
        <Field label="Status"><select className={selectStyle} value={currentStatus} onChange={(event) => setStatus(event.target.value)}>
          <option value="all">All statuses</option><option value="invited">Invited</option>
          <option value="active">Active</option><option value="inactive">Deactivated</option>
        </select></Field>
        <Field label="Role"><select className={selectStyle} value={roleId} onChange={(event) => setRoleId(event.target.value)}>
          <option value="">All roles</option>
          {roles.data.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
        </select></Field>
      </div>
      {filtered.length ? (
        <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table aria-label="Staff" className="w-full text-start text-label">
            <thead className="bg-surface-soft"><tr>
              {["Name and email", "Status", "Roles", "Invited", "Activated"].map((label) => <th key={label} scope="col" className="px-4 py-3 text-start">{label}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-border">{filtered.map((user) => (
              <tr key={user.id}>
                <td className="px-4 py-3">
                  <button type="button" className="text-start font-medium text-primary hover:underline" onClick={(event) => {
                    opener.current = event.currentTarget;
                    setSelected(user.id);
                  }}>{user.name || user.email}</button>
                  {user.name && <span className="block text-caption text-ink-muted">{user.email}</span>}
                </td>
                <td className="px-4 py-3"><StatusBadge status={user.status} /></td>
                <td className="px-4 py-3"><RoleNames roles={user.roles} /></td>
                <td className="px-4 py-3"><StaffDate value={user.invited_at} /></td>
                <td className="px-4 py-3"><StaffDate value={user.activated_at} /></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ) : <EmptyState icon={Users} title={users.data.length ? "No matching staff" : "No staff yet"} />}
      {selected && <StaffSheet key={selected} id={selected} close={() => setSelected("")} {...options}
        returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />}
    </section>
  );
}
