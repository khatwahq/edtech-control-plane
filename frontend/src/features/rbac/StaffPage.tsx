import { StatusPills } from "@/components/crm/StatusPills";
import { SheetContent } from "@/components/ui/sheet";
import { Search, ServerCrash } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { InviteStaffDialog } from "./InviteStaffDialog";
import {
  useGetPermissionsQuery,
  useGetRolesQuery,
  useGetUserQuery,
  useGetUsersQuery,
} from "./rbacApi";
import {
  RoleNames,
  StaffDate,
  StaffDetails,
  StatusBadge,
} from "./StaffDetails";
import type { RoleOptions } from "./StaffRolePicker";

function QueryError({
  title,
  error,
  retry,
}: {
  title: string;
  error: unknown;
  retry: () => void;
}) {
  return (
    <EmptyState
      icon={ServerCrash}
      title={title}
      description={describeApiError(error)}
      action={<Button onClick={retry}>Try again</Button>}
    />
  );
}

function StaffSheet({
  id,
  close,
  returnFocus,
  ...options
}: RoleOptions & { id: string; close: () => void; returnFocus: () => void }) {
  const { currentData: user, error, refetch } = useGetUserQuery(id);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <SheetContent
        className="overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <DialogTitle className="break-words pe-8">
          {user?.name || user?.email || "Staff details"}
        </DialogTitle>
        <DialogDescription>
          {user?.email || "Staff account details"}
        </DialogDescription>
        {error ? (
          <QueryError
            title="Could not load staff details"
            error={error}
            retry={refetch}
          />
        ) : user ? (
          <StaffDetails user={user} {...options} />
        ) : (
          <Spinner />
        )}
      </SheetContent>
    </Dialog>
  );
}

const STATUS_PILLS = [
  { value: "all", name: "All" },
  { value: "invited", name: "Invited" },
  { value: "active", name: "Active" },
  { value: "inactive", name: "Deactivated" },
] as const;

/** Staff, in the Settings area: status pills with counts, search and a role filter (all in the URL), the staff table. */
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
  if (failed)
    return (
      <QueryError
        title="Could not load staff"
        error={failed.error}
        retry={failed.refetch}
      />
    );
  if (!users.data || !roles.data || (canManage && !permissions.data))
    return <TableSkeleton label="Loading staff" />;

  const options = {
    roles: roles.data,
    dangerousKeys: new Set(
      permissions.data
        ?.filter((permission) => permission.dangerous)
        .map((permission) => permission.key),
    ),
  };
  const query = search.trim().toLowerCase();
  const currentStatus = ["invited", "active", "inactive"].includes(status)
    ? status
    : "all";
  const matches = users.data.filter(
    (user) =>
      (!roleId || user.roles.some((role) => role.id === roleId)) &&
      (user.name.toLowerCase().includes(query) ||
        user.email.toLowerCase().includes(query)),
  );
  const filtered = matches.filter(
    (user) => currentStatus === "all" || user.status === currentStatus,
  );

  return (
    <section className="space-y-6">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-medium">
        Staff
      </h1>
      <StatusPills
        aria-label="Status"
        selectedStage={currentStatus}
        onStageChange={setStatus}
        stages={STATUS_PILLS.map((pill) => ({
          ...pill,
          count:
            pill.value === "all"
              ? matches.length
              : matches.filter((user) => user.status === pill.value).length,
        }))}
      />
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-2 flex-1 flex-wrap">
          <div className="relative flex-1 max-w-md min-w-60">
            <Search
              className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400 w-4 h-4"
              aria-hidden="true"
            />
            <Input
              type="search"
              aria-label="Search"
              placeholder="Name or email"
              value={search}
              maxLength={100}
              onChange={(event) => setSearch(event.target.value)}
              className="pl-10 bg-white"
            />
          </div>
          <div className="w-56">
            <SelectField
              aria-label="Role"
              value={roleId}
              onValueChange={setRoleId}
              className="h-12 w-full bg-white"
              options={[
                { value: "", label: "All roles" },
                ...roles.data.map((role) => ({
                  value: role.id,
                  label: role.name,
                })),
              ]}
            />
          </div>
        </div>
        {canManage && <InviteStaffDialog {...options} />}
      </div>
      <div className="rounded-md border bg-white">
        <Table aria-label="Staff">
          <TableHeader className="bg-gray-50">
            <TableRow>
              {[
                "Name and email",
                "Status",
                "Roles",
                "Invited",
                "Activated",
              ].map((label) => (
                <TableHead key={label} scope="col">
                  {label}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {!filtered.length ? (
              <TableRow>
                <TableCell colSpan={5} className="h-24 text-center">
                  {users.data.length ? "No matching staff." : "No staff yet."}
                </TableCell>
              </TableRow>
            ) : (
              filtered.map((user) => (
                <TableRow key={user.id}>
                  <TableCell>
                    <Button
                      type="button"
                      variant="link"
                      className="h-auto p-0 text-start font-medium whitespace-normal"
                      onClick={(event) => {
                        opener.current = event.currentTarget;
                        setSelected(user.id);
                      }}
                    >
                      {user.name || user.email}
                    </Button>
                    {user.name && (
                      <span className="block text-sm text-gray-500">
                        {user.email}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={user.status} />
                  </TableCell>
                  <TableCell>
                    <RoleNames roles={user.roles} />
                  </TableCell>
                  <TableCell>
                    <StaffDate value={user.invited_at} />
                  </TableCell>
                  <TableCell>
                    <StaffDate value={user.activated_at} />
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>
      {selected && (
        <StaffSheet
          key={selected}
          id={selected}
          close={() => setSelected("")}
          {...options}
          returnFocus={() =>
            (opener.current?.isConnected
              ? opener.current
              : heading.current
            )?.focus()
          }
        />
      )}
    </section>
  );
}
